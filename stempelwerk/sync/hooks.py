"""What the app does when a customer, a project or an activity type of ERPNext is saved: it notes the record for
Kimai once per connection, where the connection sends its kind and the record is released for that company
(Stempelwerk Release), and does nothing at all where not. One record is noted without its release: one the sync sent
there before, whose release was taken away since, so that the run hides it in Kimai (`_concerned`).

A hook never calls Kimai. A slow or unreachable Kimai would hold up every save, and a save that failed after Kimai
took the record would leave it there without a trace in ERPNext. So the hook only writes a Kimai Sync Item, in the
transaction of the save: the note exists exactly when the save does. Sending is the matter of a run outside any
save (stempelwerk.sync.run), which the hook queues for the moment the save is committed.

Frappe calls `on_update` after every save and after an insert as well (Document.run_post_save_methods, called by
insert and save, frappe/model/document.py:1723-1739 at v16.61.0), so the one event covers a new record and a changed
one.

Renaming a record is no save: `rename_doc` writes the new name into the tables and calls `after_rename`, and no
`on_update` (frappe/model/rename_doc.py:108-232 at v16.61.0). It moves the `target` of every Kimai Mapping along,
as that is a Dynamic Link (rename_dynamic_links, rename_doc.py:651-670, called in line 178), so the record keeps its
mapping. A note names its record as plain text, which no rename follows; `after_rename` takes the note of the old
name away and notes the record under its new one.

Deleting a record that has a mapping: Frappe refuses to delete a document that another one links to, a Dynamic
Link among them, unless the linking DocType is named in the hook `ignore_links_on_delete`
(check_if_doc_is_dynamically_linked and get_dynamic_linked_docs, frappe/model/delete_doc.py:411-510 at v16.61.0, the
hook in line 421). It runs `on_trash` first and looks for links after it (delete_doc.py:178 and 183-186), so
`on_trash` here removes the Kimai Mapping rows of the record and Frappe then finds none: the mapping never holds a
delete up while the kind of the record is switched on, and the hook `ignore_links_on_delete` is not needed. It is
left out on purpose: with it a record of a kind that is switched off could be deleted from under its mapping, and
the row would point at nothing.

Frappe is imported inside the functions, so the package stays importable without a bench."""

from stempelwerk.mapping.rules import TARGET_DOCTYPES, MappingKind

# The kind a note carries, by the DocType of ERPNext: the kinds of the Kimai Mapping, without the user, which the app
# never writes to Kimai.
KINDS = {doctype: kind.value for kind, doctype in TARGET_DOCTYPES.items() if kind is not MappingKind.USER}
_ORDER_SAVEPOINT = "stempelwerk_order"


def on_update(doc, method=None):
	"""Customer, Project and Activity Type on_update: note the record for every connection whose sync it concerns, and
	queue the run of each for after the commit of the save (stempelwerk.sync.run.queue)."""
	for company in _concerned(doc.doctype, doc.name):
		note_for(company, doc.doctype, doc.name)


def order_changed(doc, method=None) -> None:
	"""Sales Order on_submit, on_update_after_submit and on_cancel: note the released projects linked to the order for
	every connection that sends the numbers of its projects, among them the number and the date of the order
	(stempelwerk.sync.project_fields). ERPNext saves no project for it. The run then finds out whether anything
	differs. A project of another company than the order is left alone, as nothing of the order goes to Kimai with it.

	An order is no business of the sync, so what fails here goes to the Error Log and the order is saved all the
	same; the comparison of the scheduled run brings its numbers later (stempelwerk.sync.run.note_drift). Only when
	the database took the whole transaction back, as it does at a deadlock, the error goes on: the order is not
	stored then."""
	import frappe

	from stempelwerk.kimai import site

	frappe.db.savepoint(_ORDER_SAVEPOINT)
	try:
		_note_projects_of(doc.name, doc.company)
	except site.queue_timeout():
		raise
	except Exception:
		frappe.db.rollback(save_point=_ORDER_SAVEPOINT)
		frappe.log_error(title="Stempelwerk master data sync")
		return
	frappe.db.release_savepoint(_ORDER_SAVEPOINT)


def _note_projects_of(order: str, order_company: str) -> None:
	import frappe

	from stempelwerk.kimai import site
	from stempelwerk.sync import project_sources
	from stempelwerk.sync.project_fields import Group

	companies = [
		connection.company
		for connection in site.connections()
		if site.sync_on(connection.company, "Project")
		and Group.NUMBERS in site.project_field_groups(connection.company)
	]
	if not companies:
		return
	for project in frappe.get_all(
		"Project", filters={"sales_order": order}, fields=["name", "company"], order_by="name asc"
	):
		if project_sources.foreign(order_company, project.company):
			continue
		for company in companies:
			if site.released(company, "Project", project.name):
				note_for(company, "Project", project.name)


def note_for(company: str, doctype: str, record: str) -> None:
	"""Note a record for the connection of a company and queue the run that sends it."""
	from stempelwerk.sync import run

	note(company, KINDS[doctype], record)
	run.queue(company)


def note_released(company: str, doctype: str) -> int:
	"""Note every record of a kind that is released for the connection of a company, and answer how many there are. A
	record Kimai holds as it is sends nothing: the run compares it with what was sent last."""
	import frappe

	records = frappe.get_all(
		"Stempelwerk Release",
		filters={"company": company, "reference_doctype": doctype},
		pluck="reference_name",
		order_by="reference_name asc",
	)
	for record in records:
		note_for(company, doctype, record)
	return len(records)


def _concerned(doctype: str, record: str) -> list[str]:
	"""The companies whose sync a saved, renamed or deleted record concerns, each asked for itself: the kind is
	switched on there and the record is released for it (site.syncs), or it was sent there before. A release that is
	taken away is itself something to tell Kimai, which then hides the record (rules.shown). A record that was never
	released and never sent, one a person only mapped by hand among them, stays out of it."""
	from stempelwerk.kimai import site

	return [
		connection.company
		for connection in site.connections()
		if site.sync_on(connection.company, doctype)
		and (
			site.released(connection.company, doctype, record)
			or synced(connection.company, KINDS[doctype], record)
		)
	]


def synced(company: str, kind: str, record: str) -> bool:
	"""Whether the master data sync has sent this record to the Kimai of a company or taken it over there: a mapping
	of the connection holds the fingerprint only the sync writes."""
	import frappe

	from stempelwerk.mapping import site as mapping_site

	return bool(
		frappe.db.exists(
			mapping_site.DOCTYPE,
			{"company": company, "kind": kind, "target": record, "sent_fingerprint": ["is", "set"]},
		)
	)


def after_rename(doc, method=None, old=None, new=None, merge=False):
	"""Customer, Project and Activity Type after_rename: the note of the old name is taken away, whatever the
	settings say by now, since no record of that name is left; the record is noted under its new name like a saved
	one, as a rename may change the name Kimai shows: the name of an Activity Type is its text, and that of a
	Customer may be its customer name. A record merged into another one hands its mappings to that one
	(rename_doc.py:178); the run then finds several and changes none (stempelwerk.sync.run)."""
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import DOCTYPE, UPSERT
	from stempelwerk.stempelwerk.doctype.stempelwerk_release import stempelwerk_release

	stempelwerk_release.follow(doc.doctype, new)
	frappe.db.delete(DOCTYPE, {"kind": KINDS[doc.doctype], "record": old, "action": UPSERT})
	for company in _concerned(doc.doctype, new):
		note_for(company, doc.doctype, new)


def on_trash(doc, method=None):
	"""Customer, Project and Activity Type on_trash, for a record whose kind goes to Kimai: every Kimai Mapping
	row that names the record is removed, and for each a note asks the run to hide that record of Kimai. The note
	holds the Kimai id and the name the record had, and outlives the record, as it names it as plain text. Nothing
	is ever deleted in Kimai.

	The rows are removed by the mapping's own delete (KimaiMapping.after_delete), which keeps what it always did
	to the Timesheets: every open draft that was resolved through the row is resolved again against the table
	without it and so becomes Unmapped in that part, and a submitted Timesheet that the row gave something is
	marked stale (stempelwerk.mapping.site.apply_mapping). That happens before Frappe looks for links, so a draft
	no longer names the record by then; a submitted Timesheet still does, and ERPNext refuses the delete as it
	would without the app. A refused delete raises, and the request takes back the removed rows and the notes
	with everything else.

	The note of a change the record still had is taken away: there is no record left to send. While the kind is
	switched off, or the record is not released and was never sent, only its releases go, and a mapping holds the delete up as before the sync."""
	import frappe

	from stempelwerk.keys import KIMAI
	from stempelwerk.kimai import site
	from stempelwerk.mapping import site as mapping_site
	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import (
		DOCTYPE,
		HIDE,
		PENDING,
		UPSERT,
	)
	from stempelwerk.stempelwerk.doctype.stempelwerk_release import stempelwerk_release
	from stempelwerk.sync import run

	kind = KINDS[doc.doctype]
	companies = _concerned(doc.doctype, doc.name)
	# A release names the record by a link, which would hold the delete up, whether its kind is on or not.
	stempelwerk_release.forget(doc.doctype, doc.name)
	for company in companies:
		connection_id = site.connection(company).connection_id
		frappe.db.delete(DOCTYPE, {"company": company, "kind": kind, "record": doc.name, "action": UPSERT})
		mappings = frappe.get_all(
			mapping_site.DOCTYPE,
			filters={"company": company, "kind": kind, "target": doc.name},
			fields=["name", "kimai_id"],
			order_by="kimai_id asc",
		)
		for mapping in mappings:
			frappe.delete_doc(mapping_site.DOCTYPE, mapping.name, ignore_permissions=True)
			frappe.get_doc(
				{
					"doctype": DOCTYPE,
					"company": company,
					"provider": KIMAI,
					"connection_id": connection_id,
					"kind": kind,
					"record": doc.name,
					"kimai_id": mapping.kimai_id,
					"action": HIDE,
					"state": PENDING,
				}
			).insert(ignore_permissions=True, ignore_if_duplicate=True)
		if mappings:
			run.queue(company)


def note(company: str, kind: str, record: str) -> None:
	"""Write the note of a record for the connection of a company, or count this save on the note it has already: a record saved twice before a run
	waits once. The state of a note is left as it is. A refused one is looked at by every run anyway and sent once
	what would be sent has changed (stempelwerk.sync.run), so a save that changes nothing sends nothing.

	The count is what keeps a save from being lost to a run that is sending the record at that moment
	(stempelwerk.sync.run, `_forget_note`). The run reads the note with a lock on its row before it takes it away,
	and the statement here locks the same row, so the two come one after the other: a run that comes second finds
	the higher number and leaves the note, and a save that comes second finds no note and writes a new one.

	It is one statement, INSERT ... ON DUPLICATE KEY UPDATE, and no read before it. The database of a site runs at
	REPEATABLE READ: MariaDB's default, which Frappe does not change for it (frappe/database/mariadb/database.py
	and mysqlclient.py at v16.61.0 set no isolation level; only the PostgreSQL connection does,
	frappe/database/postgres/database.py:196). There a read that asks for a lock on a row that does not exist locks
	the gap the row would stand in. Two saves of different records that each read so and then insert wait for
	each other, and the database ends one of them as a deadlock (error 1213), which would fail a person's save. An
	insert alone takes no such lock, and where the row exists the statement takes the lock on that row and counts,
	so two saves of the same record at the same moment come one after the other as well
	(stempelwerk/tests/test_sync_note_lock.py).

	The statement writes the columns Frappe gives every document; a Kimai Sync Item has no hook of its own and
	its name is the checksum of connection, kind and record (kimai_sync_item.name_of)."""
	import frappe
	from frappe.utils import now

	from stempelwerk.keys import KIMAI
	from stempelwerk.kimai import site
	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import (
		DOCTYPE,
		PENDING,
		UPSERT,
		name_of,
	)

	table = frappe.qb.DocType(DOCTYPE)
	connection_id = site.connection(company).connection_id
	stamp, user = now(), frappe.session.user
	values = {
		"name": name_of(connection_id, kind, record),
		"creation": stamp,
		"modified": stamp,
		"modified_by": user,
		"owner": user,
		"docstatus": 0,
		"idx": 0,
		"company": company,
		"provider": KIMAI,
		"connection_id": connection_id,
		"kind": kind,
		"record": record,
		"action": UPSERT,
		"state": PENDING,
		"changes": 0,
	}
	(
		frappe.qb.into(table)
		.columns(*values)
		.insert(*values.values())
		.on_duplicate_key_update(table.changes, table.changes + 1)
	).run()
