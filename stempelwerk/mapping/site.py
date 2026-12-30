"""The mapping of each connection as the site keeps it, read into the pure table of stempelwerk.mapping.rules, and applied to the open
drafts the moment a row is saved, changed or deleted.

Frappe is imported inside each function, as in stempelwerk.install, so the pure modules of the package stay
importable without a bench.

What "applied" means: every open draft whose stored Kimai references name the Kimai thing of the row is resolved
again from those references, by the same pure decisions the fetch makes (stempelwerk.kimai.fetch_rules), and
written with the same function (stempelwerk.kimai.fetch.write_resolution). Kimai is not asked. Open is a draft
Timesheet with a Kimai id; a submitted Timesheet is never edited, only marked stale when the mapping no longer
gives what it holds, and a cancelled one is never touched. Kimai Mapping calls apply_mapping itself after a row is
inserted, after its target changed and after it is deleted, so a row edited in the desk behaves as one saved from
the page.

Transactions: nothing here commits. Each draft is written inside a savepoint of its own, as in the fetch, so one
Timesheet ERPNext refuses stays as it was and is counted, and the others are kept. The timeout of the queue is not
such a refusal and passes (stempelwerk.kimai.site.queue_timeout)."""

from dataclasses import dataclass

from stempelwerk.api_contract import Affected, MappingRequest, MapResult, StaleReason
from stempelwerk.keys import KIMAI
from stempelwerk.mapping.rules import (
	MappingError,
	MappingKind,
	MappingTable,
	parse_missing_reason,
	read_kimai_id,
)

DOCTYPE = "Kimai Mapping"
# The flag on a Kimai Mapping record that holds what applying it did, set by its controller for save_mapping.
APPLIED_FLAG = "stempelwerk_applied"
# The flag on one the master data sync writes, whose Kimai project it holds under a customer of its own already.
SYNC_WRITES = "stempelwerk_sync_writes"
_SAVEPOINT = "stempelwerk_apply_mapping"
_MOVED_SAVEPOINT = "stempelwerk_employee_moved"
_MOVED_TITLE = "Stempelwerk employee moved"


@dataclass(frozen=True, slots=True)
class Applied:
	"""What applying one mapping row did to the Timesheets whose references name its Kimai thing: how many drafts
	became Mapped by it, how many are Unmapped after it, how many Timesheets it could not change (a submitted one,
	marked stale instead, or a draft ERPNext refused to save, which stays as it was), and each Timesheet it reached,
	in the order of the names, as the answer of the page names them (stempelwerk.api_contract.MapResult)."""

	mapped: int
	unmapped: int
	not_saved: int
	affected: tuple[Affected, ...] = ()


def mapping_table(company: str) -> MappingTable:
	"""Every Kimai Mapping row of the connection of a company. Each fetch reads the table anew, so a row saved now applies to every
	later fetch, and a row that breaks the rules of the table stops the fetch rather than being skipped."""
	import frappe

	rows = frappe.get_all(
		DOCTYPE,
		filters={"company": company},
		fields=["kind", "kimai_id", "target"],
		order_by="name asc",
	)
	return MappingTable.from_rows((row.kind, row.kimai_id, row.target) for row in rows)


def name_of(company: str, kind: MappingKind | str, kimai_id: int) -> str | None:
	"""The name of the row of a Kimai thing in the connection of a company, or None when it is not mapped."""
	import frappe

	return frappe.db.get_value(
		DOCTYPE, {"company": company, "kind": MappingKind(kind).value, "kimai_id": kimai_id}, "name"
	)


def apply_mapping(company: str, kind: MappingKind | str, kimai_id: int | str) -> Applied:
	"""Resolve again every open draft of the connection of a company that the mapping row of this kind and Kimai id concerns, against the table as
	the site holds it now: with the row after it was saved or changed, without it after it was deleted."""
	import frappe

	from stempelwerk.kimai import fetch, fetch_rules
	from stempelwerk.kimai import site as kimai_site
	from stempelwerk.timesheet_events import APP_WRITES
	from stempelwerk.timesheet_fields import (
		COMPANY,
		KIMAI_ID,
		MISSING_PART,
		PROVIDER,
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
	employee_required = bool(kimai_site.connection(company).require_employee_mapping)
	table = mapping_table(company)
	# The drafts and the submitted Timesheets: ERPNext lets no one edit a submitted Timesheet, so one whose
	# resolution changes is marked stale instead.
	drafts = frappe.get_all(
		"Timesheet",
		filters={
			"docstatus": ["<", 2],
			PROVIDER: KIMAI,
			COMPANY: company,
			KIMAI_ID: ["is", "set"],
			REFERENCES: ["is", "set"],
		},
		fields=["name", "docstatus", KIMAI_ID, REFERENCES],
		order_by="name asc",
	)
	mapped = unmapped = not_saved = 0
	affected: list[Affected] = []
	for row in drafts:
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
			company=company,
			project_company=project_company,
			# A submitted Timesheet that names the employee stays right, as one that names the customer does.
			employee_company=None
			if row.docstatus == 1 and doc.employee == result.employee
			else fetch.employee_company(result.employee),
			project_customer=project_customer,
			customer_elsewhere=fetch.customer_elsewhere(company, result.customer)
			and not (row.docstatus == 1 and doc.customer == result.customer),
		)
		if row.docstatus == 1:
			if fetch_rules.resolution_changed(resolution, fetch.stored_values(doc)):
				frappe.db.set_value("Timesheet", row.name, STALE, Stale.CHANGED.value, update_modified=False)
				not_saved += 1
				# It keeps the state it was submitted with; only the stale reason is new on its row.
				stored = _affected(row.name, doc.get(STATE), doc.get(MISSING_PART), StaleReason.CHANGED)
				if stored is not None:
					affected.append(stored)
			continue
		if fetch_rules.resolution_changed(resolution, fetch.stored_values(doc)):
			frappe.db.savepoint(_SAVEPOINT)
			try:
				fetch.write_resolution(doc, resolution)
				# The fields are the app's, not a person's: the mapping that changes them is checked by its own
				# permissions, and the Timesheets follow it whoever saved it.
				doc.flags[APP_WRITES] = True
				doc.save(ignore_permissions=True)
			except kimai_site.queue_timeout():
				# A row the master data sync writes is applied inside its job (write_synced): the timeout of the
				# queue is no Timesheet ERPNext refused, and the job ends here.
				frappe.db.rollback(save_point=_SAVEPOINT)
				raise
			except Exception:
				frappe.db.rollback(save_point=_SAVEPOINT)
				# A refused save leaves its messages behind; they may name people and must not reach a response.
				frappe.clear_messages()
				not_saved += 1
				continue
			frappe.db.release_savepoint(_SAVEPOINT)
		if resolution.state is State.MAPPED and before != State.MAPPED:
			mapped += 1
		elif resolution.state is State.UNMAPPED:
			unmapped += 1
		affected.append(
			Affected(
				row.name, resolution.state.value.lower(), parse_missing_reason(resolution.missing_part), None
			)
		)
	return Applied(mapped=mapped, unmapped=unmapped, not_saved=not_saved, affected=tuple(affected))


def employee_moved(doc, method=None) -> None:
	"""Employee on_update: the open drafts of an employee who went to another company are resolved again, as those of a
	project are (stempelwerk.sync.release.moved), so they say at once that they are unmapped and why. No fetch reads the
	entry of a draft again once it is marked in Kimai.

	The save of an employee is not the app's, so nothing that goes wrong here refuses it: it goes to the Error Log, and
	the timeout of the queue passes. A draft that could not be saved without its employee gets its state alone. ERPNext
	refuses one whose time overlaps another draft without an employee, as when two colleagues move."""
	import frappe

	from stempelwerk.kimai import site as kimai_site
	from stempelwerk.mapping.rules import EMPLOYEE_OF_OTHER_COMPANY
	from stempelwerk.timesheet_fields import COMPANY, KIMAI_ID, MISSING_PART, PROVIDER, STATE, State

	before = doc.get_doc_before_save()
	if before is None or before.company == doc.company:
		return
	try:
		# Those of the new company too: an employee who comes back maps the drafts there again.
		connected = [connection.company for connection in kimai_site.connections()]
		rows = frappe.get_all(
			DOCTYPE,
			filters={"company": ["in", connected], "kind": MappingKind.USER.value, "target": doc.name},
			fields=["company", "kimai_id"],
			order_by="company asc, kimai_id asc",
		)
	except kimai_site.queue_timeout():
		raise
	except Exception:
		frappe.log_error(title=_MOVED_TITLE)
		return
	for row in rows:
		_beside_the_save(lambda row=row: apply_mapping(row.company, MappingKind.USER, row.kimai_id))
	left = {row.company for row in rows} - {doc.company}
	if left:
		_beside_the_save(
			lambda: frappe.db.set_value(
				"Timesheet",
				{
					"docstatus": 0,
					PROVIDER: KIMAI,
					COMPANY: ["in", sorted(left)],
					KIMAI_ID: ["is", "set"],
					"employee": doc.name,
					STATE: State.MAPPED.value,
				},
				{STATE: State.UNMAPPED.value, MISSING_PART: EMPLOYEE_OF_OTHER_COMPANY},
				update_modified=False,
			)
		)


def _beside_the_save(step) -> None:
	"""Do one step of `employee_moved`. What goes wrong takes back this step alone and goes to the Error Log. After a
	deadlock the database has no savepoint left to go back to, as it took back the save as well, and that error passes:
	the save is lost, and whoever saved has to know."""
	import frappe

	from stempelwerk.kimai import site as kimai_site

	frappe.db.savepoint(_MOVED_SAVEPOINT)
	try:
		step()
	except kimai_site.queue_timeout():
		raise
	except Exception:
		frappe.db.rollback(save_point=_MOVED_SAVEPOINT)
		frappe.log_error(title=_MOVED_TITLE)
		return
	frappe.db.release_savepoint(_MOVED_SAVEPOINT)


def _affected(name: str, state: object, missing_part: object, stale: StaleReason | None) -> Affected | None:
	"""A Timesheet as the answer names it, from the state and the missing part it stores; None when they are not
	what the app writes, so the answer names nothing it cannot read with certainty."""
	from stempelwerk.timesheet_fields import State

	try:
		return Affected(name, State(state).value.lower(), parse_missing_reason(missing_part or ""), stale)
	except ValueError, MappingError:
		return None


def write_synced(
	company: str, kind: MappingKind | str, kimai_id: int, kimai_name: str, target: str
) -> Applied:
	"""Write the Kimai Mapping record of a record the master data sync created in Kimai or took over there, and
	answer what applying it did to the open entries of that Kimai thing.

	The row is the app's own statement that the two records are one, so it is written whoever saved the record of
	ERPNext: the run of the sync works in the name of that person, who may hold no right on Kimai Mapping at all.
	Everything else is the mapping's own way: the controller checks the row as it checks one from the desk, but asks
	Kimai nothing about the customer of a project, which the sync has just read or sent there (SYNC_WRITES). A second
	row for the same Kimai thing is refused, and saving the row applies it (KimaiMapping.on_update), so the
	Timesheets that waited for it are resolved without a new fetch."""
	import frappe

	doc = frappe.get_doc(
		{
			"doctype": DOCTYPE,
			"company": company,
			"kind": MappingKind(kind).value,
			"kimai_id": kimai_id,
			"kimai_name": kimai_name,
			"target": target,
		}
	)
	doc.flags[SYNC_WRITES] = True
	doc.insert(ignore_permissions=True)
	return doc.flags.get(APPLIED_FLAG)


def note_sent(
	company: str,
	kind: MappingKind | str,
	kimai_id: int,
	kimai_name: str,
	fingerprint: str | None,
	*,
	hidden: bool,
) -> None:
	"""Keep on the Kimai Mapping record of a Kimai thing what the master data sync knows Kimai to hold after it
	created, took over or changed the record there: the name as Kimai answered it and the checksum of the values
	(stempelwerk.sync.rules.fingerprint), by which a later save of the record sends a change only when there is
	one, and whether Kimai hides the record (`hidden`). None of them decides how an entry is resolved, so the row is written past its controller and no draft is
	resolved again."""
	import frappe

	from stempelwerk.kimai import site

	frappe.db.set_value(
		DOCTYPE,
		{"company": company, "kind": MappingKind(kind).value, "kimai_id": kimai_id},
		{"kimai_name": kimai_name, "sent_fingerprint": fingerprint, "hidden_in_kimai": int(hidden)},
		update_modified=False,
	)
	# Another connection to the same Kimai may map this very record, an activity as a rule. What Kimai holds is as
	# true for it, so its next change is compared with that and not with what it once sent itself.
	for other in site.siblings(company):
		theirs = {"company": other, "kind": MappingKind(kind).value, "kimai_id": kimai_id}
		frappe.db.set_value(DOCTYPE, theirs, "hidden_in_kimai", int(hidden), update_modified=False)
		if fingerprint:
			frappe.db.set_value(
				DOCTYPE,
				{**theirs, "sent_fingerprint": ["is", "set"]},
				"sent_fingerprint",
				fingerprint,
				update_modified=False,
			)


def fields_sent(company: str, kimai_id: int) -> str | None:
	"""The checksum of the period, the hours and the numbers the sync last sent for a project of Kimai
	(stempelwerk.sync.project_fields.Wanted.fingerprint), or None when it sent none."""
	import frappe

	return (
		frappe.db.get_value(
			DOCTYPE,
			{"company": company, "kind": MappingKind.PROJECT.value, "kimai_id": kimai_id},
			"sent_fields_fingerprint",
		)
		or None
	)


def note_fields_sent(company: str, kimai_id: int, fingerprint: str | None) -> None:
	"""Keep on the mapping of a project the checksum of the period, the hours and the numbers that were sent, apart from
	that of the record (`note_sent`), and past the controller like that one. A connection that maps the same project
	of the same Kimai keeps its own: made equal or taken away, each of the two would send its values after every run
	of the other."""
	import frappe

	frappe.db.set_value(
		DOCTYPE,
		{"company": company, "kind": MappingKind.PROJECT.value, "kimai_id": kimai_id},
		"sent_fields_fingerprint",
		fingerprint or None,
		update_modified=False,
	)


def forget_fields_sent(company: str) -> None:
	"""Take the checksum of the sent fields off every project of a connection, so that a run holds each against Kimai
	again. That the sync created a project and still owes it some of its fields stays: they belong to the create, and so
	does what is known of the groups that are off (project_fields.Sent.anew). With "Change in Kimai" off the whole text of
	such a project stays, since then only what is owed may go (run._fields)."""
	import frappe

	from stempelwerk.kimai import site as kimai_site
	from stempelwerk.settings_rules import SYNC_UPDATE
	from stempelwerk.sync.project_fields import CREATED, Sent

	projects = {"company": company, "kind": MappingKind.PROJECT.value}

	if kimai_site.sync_action(company, SYNC_UPDATE):
		on = kimai_site.project_field_groups(company)
		for row in frappe.get_all(
			DOCTYPE,
			filters={**projects, "sent_fields_fingerprint": ["like", f"{CREATED};%"]},
			fields=["kimai_id", "sent_fields_fingerprint"],
		):
			note_fields_sent(company, row.kimai_id, str(Sent.read(row.sent_fields_fingerprint).anew(on)))
	frappe.db.set_value(
		DOCTYPE,
		{**projects, "sent_fields_fingerprint": ["not like", f"{CREATED}%"]},
		"sent_fields_fingerprint",
		None,
		update_modified=False,
	)


def forget_former_kimai(company: str) -> None:
	"""Take everything that is known of the sent fields off the projects of a connection whose Kimai may be another one:
	neither what was sent nor what is owed says anything about that one, so each value waits for "Change in Kimai"."""
	import frappe

	frappe.db.set_value(
		DOCTYPE,
		{"company": company, "kind": MappingKind.PROJECT.value},
		"sent_fields_fingerprint",
		None,
		update_modified=False,
	)


def save_mapping(request: MappingRequest) -> MapResult:
	"""Save the Kimai Mapping record of the request and apply it to every open entry of the same Kimai thing, so
	those entries are resolved without a new fetch; answer the record, what applying it counted and each Timesheet
	it reached with its new state, so the page changes its rows without reading the list again.

	A row for the kind and Kimai id that exists already gets the new target. That is a change of the record, so it
	asks for the right to write, which the DocType gives Accounts Manager and System Manager but not Accounts User:
	a user who may only create rows cannot move the entries of a Kimai thing that someone mapped before, and gets
	Frappe's PermissionError. A request that names the target the row already has changes nothing and needs only
	the right to read it."""
	import frappe

	name = name_of(request.company, request.kind, request.kimai_id)
	if name:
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
				"company": request.company,
				"kind": request.kind.value,
				"kimai_id": request.kimai_id,
				"target": request.target,
			}
		).insert()
	# The controller applied the row when its target was set; an unchanged row is applied here, which also heals a
	# draft a fetch wrote while the row was being saved.
	applied = doc.flags.get(APPLIED_FLAG) or apply_mapping(request.company, request.kind, request.kimai_id)
	return MapResult(
		mapping=doc.name,
		mapped=applied.mapped,
		unmapped=applied.unmapped,
		not_saved=applied.not_saved,
		affected=applied.affected,
	)
