"""The mapping as the site keeps it, read into the pure table of stempelwerk.mapping.rules, and applied to the open
drafts the moment a row is saved, changed or deleted.

Frappe is imported inside each function, as in stempelwerk.install, so the pure modules of the package stay
importable without a bench.

What "applied" means: every open draft whose stored Kimai references name the Kimai thing of the row is resolved
again from those references, by the same pure decisions the fetch makes (stempelwerk.kimai.fetch_rules), and
written with the same function (stempelwerk.kimai.fetch.write_resolution). Kimai is not asked. Open is a draft
Timesheet with a Kimai id that is on no Sales Invoice that is not cancelled; a submitted or cancelled Timesheet is
never touched. A person's exclusion stays with its reason, while the targets of the excluded draft still follow the
mapping, so taking it back in later finds them current. Kimai Mapping calls apply_mapping itself after a row is
inserted, after its target changed and after it is deleted, so a row edited in the desk behaves as one saved from
the billing page.

Transactions: nothing here commits. Each draft is written inside a savepoint of its own, as in the fetch, so one
Timesheet ERPNext refuses stays as it was and is counted, and the others are kept."""

from dataclasses import dataclass

from stempelwerk.api_contract import MappingRequest, MapResult
from stempelwerk.mapping.rules import MappingKind, MappingTable, document_name, read_kimai_id

DOCTYPE = "Kimai Mapping"
# The flag on a Kimai Mapping record that holds what applying it did, set by its controller for save_mapping.
APPLIED_FLAG = "stempelwerk_applied"
_SAVEPOINT = "stempelwerk_apply_mapping"


@dataclass(frozen=True, slots=True)
class Applied:
	"""What applying one mapping row did to the open drafts whose references name its Kimai thing: how many became
	Ready by it, how many are Unmapped after it, and how many ERPNext refused to save, which stay as they were."""

	ready: int
	unmapped: int
	not_saved: int


def mapping_table() -> MappingTable:
	"""Every Kimai Mapping row of the site. Each fetch reads the table anew, so a row saved now applies to every
	later fetch, and a row that breaks the rules of the table stops the fetch rather than being skipped."""
	import frappe

	rows = frappe.get_all(DOCTYPE, fields=["kind", "kimai_id", "target"], order_by="name asc")
	return MappingTable.from_rows((row.kind, row.kimai_id, row.target) for row in rows)


def apply_mapping(kind: MappingKind | str, kimai_id: int | str) -> Applied:
	"""Resolve again every open draft that the mapping row of this kind and Kimai id concerns, against the table as
	the site holds it now: with the row after it was saved or changed, without it after it was deleted."""
	import frappe

	from stempelwerk.kimai import fetch, fetch_rules
	from stempelwerk.kimai.site import SETTINGS
	from stempelwerk.timesheet_fields import (
		KIMAI_ID,
		REFERENCES,
		STALE,
		STATE,
		Stale,
		State,
		load_references,
		parse_kimai_id,
	)

	kind = MappingKind(kind)
	kimai_id = read_kimai_id(kimai_id)
	settings = frappe.get_single(SETTINGS)
	employee_required = bool(settings.require_employee_mapping)
	table = mapping_table()
	# The drafts and the submitted Timesheets that no invoice lists any more ("freed", see kimai.fetch): ERPNext
	# lets no one edit a submitted Timesheet, so a freed one whose resolution changes is marked stale instead.
	drafts = frappe.get_all(
		"Timesheet",
		filters={"docstatus": ["<", 2], KIMAI_ID: ["is", "set"], REFERENCES: ["is", "set"]},
		fields=["name", "docstatus", KIMAI_ID, REFERENCES],
		order_by="name asc",
	)
	invoiced = on_invoice([row.name for row in drafts])
	ready = unmapped = not_saved = 0
	for row in drafts:
		if row.name in invoiced:
			continue
		try:
			entry_id = parse_kimai_id(row[KIMAI_ID])
			references = load_references(row[REFERENCES])
		except ValueError:
			# Not what the app writes: left as it is for the next fetch, which rewrites or reports it.
			continue
		if not fetch_rules.concerns(references, kind, kimai_id):
			continue
		doc = frappe.get_doc("Timesheet", row.name)
		if len(doc.time_logs) != 1:
			# Not the one row the app writes; the next fetch rewrites the whole draft from Kimai.
			continue
		result = fetch_rules.resolve_stored(entry_id, references, table, employee_required=employee_required)
		project_customer, project_company = fetch.project_values(result.project)
		before = doc.get(STATE)
		resolution = fetch_rules.resolution_for(
			result,
			settings_company=settings.company,
			project_company=project_company,
			project_customer=project_customer,
			kept_state=before,
		)
		if row.docstatus == 1:
			if fetch_rules.resolution_changed(resolution, fetch.stored_values(doc)):
				frappe.db.set_value("Timesheet", row.name, STALE, Stale.CHANGED.value, update_modified=False)
				not_saved += 1
			continue
		if fetch_rules.resolution_changed(resolution, fetch.stored_values(doc)):
			frappe.db.savepoint(_SAVEPOINT)
			try:
				fetch.write_resolution(doc, resolution)
				# The fields are the app's, not a person's: the mapping that changes them is checked by its own
				# permissions, and the Timesheets follow it whoever saved it.
				doc.save(ignore_permissions=True)
			except Exception:
				frappe.db.rollback(save_point=_SAVEPOINT)
				# A refused save leaves its messages behind; they may name people and must not reach a response.
				frappe.clear_messages()
				not_saved += 1
				continue
			frappe.db.release_savepoint(_SAVEPOINT)
		if resolution.state is State.READY and before != State.READY:
			ready += 1
		elif resolution.state is State.UNMAPPED:
			unmapped += 1
	return Applied(ready=ready, unmapped=unmapped, not_saved=not_saved)


def on_invoice(names: list[str]) -> set[str]:
	"""The Timesheets among `names` that a draft or submitted Sales Invoice lists, or whose time log names an
	invoice (ERPNext sets it on submit and clears it on cancel, sales_invoice.py:940-990, update_time_sheet, at
	v16.61.0). A child row carries the docstatus of its invoice, so a cancelled invoice lists none. The app submits a
	Timesheet when it puts it on an invoice, so a draft should never be one of them; if one is, it is left alone."""
	import frappe

	if not names:
		return set()
	rows = frappe.get_all(
		"Sales Invoice Timesheet",
		filters={"time_sheet": ["in", names], "docstatus": ["<", 2]},
		pluck="time_sheet",
	)
	logs = frappe.get_all(
		"Timesheet Detail",
		filters={"parent": ["in", names], "parenttype": "Timesheet", "sales_invoice": ["is", "set"]},
		pluck="parent",
	)
	return set(rows) | set(logs)


def save_mapping(request: MappingRequest) -> MapResult:
	"""Save the Kimai Mapping record of the request and apply it to every open entry of the same Kimai thing, so
	those entries become billable without a new fetch; answer the record and how many entries became Ready by it.

	A row for the kind and Kimai id that exists already gets the new target. That is a change of the record, so it
	asks for the right to write, which the DocType gives Accounts Manager and System Manager but not Accounts User:
	a user who may only create rows cannot move the entries of a Kimai thing that someone mapped before, and gets
	Frappe's PermissionError. A request that names the target the row already has changes nothing and needs only
	the right to read it."""
	import frappe

	name = document_name(request.kind, request.kimai_id)
	if frappe.db.exists(DOCTYPE, name):
		doc = frappe.get_doc(DOCTYPE, name)
		if doc.target != request.target:
			doc.target = request.target
			doc.save()
		else:
			doc.check_permission("read")
	else:
		doc = frappe.get_doc(
			{
				"doctype": DOCTYPE,
				"kind": request.kind.value,
				"kimai_id": request.kimai_id,
				"target": request.target,
			}
		).insert()
	# The controller applied the row when its target was set; an unchanged row is applied here, which also heals a
	# draft a fetch wrote while the row was being saved.
	applied = doc.flags.get(APPLIED_FLAG) or apply_mapping(request.kind, request.kimai_id)
	return MapResult(mapping=doc.name, mapped=applied.ready)
