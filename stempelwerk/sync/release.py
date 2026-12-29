"""Releasing records of ERPNext for the Kimai connection of a company, and taking a release back, one or many at once.

A release is given record by record and connection by connection (Stempelwerk Release). Releasing a project says
nothing about its customer: the answer names the customers a released project still waits for, and releases none of
them. Each record is judged for itself, so one that may not be released holds back no other.

The caller is checked where the call comes in (stempelwerk.api): the role and the company. What is asked here is the
right to change each record, since a release decides what of it another system gets.

Frappe is imported inside the functions, so the package stays importable without a bench."""

from stempelwerk.api_contract import (
	ReleaseConnection,
	ReleaseRecord,
	ReleaseRequest,
	ReleaseResult,
	Releases,
	ReleaseState,
)
from stempelwerk.sync.hooks import KINDS


def release(request: ReleaseRequest) -> ReleaseResult:
	"""Release each record for the connection of the company, note it for the next run, and answer what became of it."""
	import frappe

	from stempelwerk import company_restriction

	company, doctype = request.company, request.record_type
	states, waiting = {}, set()
	for name in request.records:
		record = _record(doctype, name)
		if record is None or not frappe.has_permission(doctype, "write", doc=name):
			# The same answer for both, so nobody learns here which records exist.
			states[name] = ReleaseState.NOT_PERMITTED
			continue
		if doctype == "Project" and record.company != company:
			states[name] = ReleaseState.OTHER_COMPANY
			continue
		if doctype == "Customer" and company_restriction.is_elsewhere(company, name):
			states[name] = ReleaseState.RESTRICTED
			continue
		states[name] = ReleaseState.ALREADY if _held(company, doctype, name) else ReleaseState.RELEASED
		if states[name] is ReleaseState.RELEASED:
			frappe.get_doc(
				{
					"doctype": _DOCTYPE,
					"company": company,
					"reference_doctype": doctype,
					"reference_name": name,
				}
			).insert(ignore_permissions=True)
		if doctype == "Project" and record.customer and _waits(company, record.customer):
			waiting.add(record.customer)
	return ReleaseResult(request, states, tuple(sorted(waiting)))


def withdraw(request: ReleaseRequest) -> ReleaseResult:
	"""Take the release of each record for the connection of the company back. One that was sent before is noted, so the
	next run hides it in Kimai; the mapping and everything imported stay."""
	import frappe

	company, doctype = request.company, request.record_type
	states = {}
	for name in request.records:
		if _record(doctype, name) is None or not frappe.has_permission(doctype, "write", doc=name):
			states[name] = ReleaseState.NOT_PERMITTED
			continue
		held = _held(company, doctype, name)
		if not held:
			states[name] = ReleaseState.NOT_RELEASED
			continue
		frappe.delete_doc(_DOCTYPE, held, ignore_permissions=True, delete_permanently=True)
		states[name] = ReleaseState.WITHDRAWN
	return ReleaseResult(request, states, ())


def releases(record_type: str, records: tuple[str, ...]) -> Releases:
	"""For the records the session user may read: the connections each is released for, as far as the user may see
	those, and what a project waits for. And the connections themselves, with how many of the records taking the
	release back would hide in Kimai."""
	import frappe

	from stempelwerk import companies, company_restriction, settings_rules
	from stempelwerk.kimai import site

	seen = companies.permitted()
	found, hides = [], dict.fromkeys(seen, 0)
	hiding = {
		company
		for company in seen
		if site.sync_on(company, record_type) and site.sync_action(company, settings_rules.SYNC_HIDE)
	}
	for name in records:
		record = _record(record_type, name)
		if record is None or not frappe.has_permission(record_type, "read", doc=name):
			continue
		own = record.get("company") if record_type == "Project" else None
		released = tuple(company for company in seen if _held(company, record_type, name))
		# A release the user may not take back hides nothing.
		if hiding.intersection(released) and frappe.has_permission(record_type, "write", doc=name):
			for company in hiding.intersection(released):
				hides[company] += _would_hide(company, KINDS[record_type], name)
		customer = record.get("customer")
		waits = bool(customer) and own in released and _waits(own, customer)
		unavailable = (
			tuple(company for company in seen if company_restriction.is_elsewhere(company, name))
			if record_type == "Customer"
			else ()
		)
		found.append(
			ReleaseRecord(
				name, own if own in seen else None, released, customer if waits else None, unavailable
			)
		)
	return Releases(
		record_type,
		tuple(
			ReleaseConnection(company, site.sync_on(company, record_type), hides[company]) for company in seen
		),
		tuple(found),
	)


def _would_hide(company: str, kind: str, name: str) -> bool:
	"""Whether the next run hides a released record in Kimai once its release is taken back, by the rules of the run
	(run._work, run._visibility_only): the sync sent it, one record of Kimai alone is mapped to it, Kimai still shows
	that one, and no other connection to the same Kimai needs it."""
	from stempelwerk.sync import run

	kimai_ids = run._kimai_ids_of(company, kind, name)
	if len(kimai_ids) != 1:
		return False
	known = run._known(company, kind, kimai_ids[0])
	return (
		bool(known.sent_fingerprint)
		and not known.hidden_in_kimai
		and not run._held_elsewhere(company, kind, kimai_ids[0])
	)


def moved(doc, method=None) -> None:
	"""Project on_update: a project that went to another company loses the release for the one it left, visibly, and
	gets none for the new one: that is for a person to decide. Runs before the note of the save, which then hides the
	project where it was sent."""
	import frappe

	from stempelwerk.kimai import site

	before = doc.get_doc_before_save()
	if before is None or before.company == doc.company:
		return
	stale = frappe.get_all(
		_DOCTYPE,
		filters={
			"reference_doctype": doc.doctype,
			"reference_name": doc.name,
			"company": ["!=", doc.company or ""],
		},
		fields=["name", "company"],
	)
	for row in stale:
		frappe.delete_doc(_DOCTYPE, row.name, ignore_permissions=True, delete_permanently=True)
	# No fetch reads the entry of a draft again once it is marked in Kimai, so the draft says so now.
	_resolve_again(site.connections(), KINDS[doc.doctype], doc.name)
	if stale:
		frappe.msgprint(
			frappe._(
				"The project belongs to another company now, so its release for Kimai was taken back. Release it for the new company if it should go to Kimai there."
			),
			indicator="orange",
			alert=True,
		)


def restricted(doc, method=None) -> None:
	"""Customer on_update: what a change of the companies ERPNext restricts the customer to means for the connections.
	The releases for companies it left are taken back, visibly; the end of a restriction gives none back, that is for
	a person to decide. The open drafts of the customer are resolved again, so they say at once why they are unmapped,
	or are mapped again. Runs before the note of the save, which then hides the customer where it was sent."""
	import frappe

	from stempelwerk import company_restriction
	from stempelwerk.kimai import site

	before = doc.get_doc_before_save()
	allowed = company_restriction.allowed_by(doc)
	if before is None or company_restriction.allowed_by(before) == allowed:
		return
	stale = (
		[]
		if allowed is None
		else frappe.get_all(
			_DOCTYPE,
			filters={
				"reference_doctype": doc.doctype,
				"reference_name": doc.name,
				"company": ["not in", sorted(allowed)],
			},
			fields=["name", "company"],
		)
	)
	for row in stale:
		frappe.delete_doc(_DOCTYPE, row.name, ignore_permissions=True, delete_permanently=True)
	_resolve_again(site.connections(), KINDS[doc.doctype], doc.name)
	if stale:
		frappe.msgprint(
			frappe._(
				"The customer is restricted to other companies now, so its release for the Kimai of the companies it left was taken back."
			),
			indicator="orange",
			alert=True,
		)


def _resolve_again(connections: list, kind: str, record: str) -> None:
	"""Resolve the open drafts of each connection that a mapping to this record decides once more."""
	import frappe

	from stempelwerk.mapping import site as mapping_site

	for connection in connections:
		for kimai_id in frappe.get_all(
			mapping_site.DOCTYPE,
			filters={"company": connection.company, "kind": kind, "target": record},
			pluck="kimai_id",
			order_by="kimai_id asc",
		):
			mapping_site.apply_mapping(connection.company, kind, kimai_id)


_DOCTYPE = "Stempelwerk Release"


def _record(doctype: str, name: str):
	import frappe

	fields = ["name", "company", "customer"] if doctype == "Project" else ["name"]
	return frappe.db.get_value(doctype, name, fields, as_dict=True)


def _held(company: str, doctype: str, name: str) -> str | None:
	import frappe

	return frappe.db.exists(
		_DOCTYPE, {"company": company, "reference_doctype": doctype, "reference_name": name}
	)


def _waits(company: str, customer: str) -> bool:
	"""Whether a project of this customer waits: the customer is not in this Kimai and not released for it."""
	import frappe

	return not _held(company, "Customer", customer) and not frappe.db.exists(
		"Kimai Mapping", {"company": company, "kind": KINDS["Customer"], "target": customer}
	)
