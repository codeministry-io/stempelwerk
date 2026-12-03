"""What the app does when a customer, a project or an activity type of ERPNext is saved: it notes the record for
Kimai, when the settings send its kind and, in the mode "Released only", the record's own field "Sync to Kimai" is
ticked (stempelwerk.sync.fields), and does nothing at all when they do not. One record is noted without its
release: one the sync sent before, whose release was taken away since, so that the run hides it in Kimai (`_goes`).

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


def on_update(doc, method=None):
	"""Customer, Project and Activity Type on_update: note the record when the mode of its kind lets it go to
	Kimai, and queue the run that sends it for after the commit of the save (stempelwerk.sync.run.queue)."""
	from stempelwerk.sync import run

	if _goes(doc):
		note(KINDS[doc.doctype], doc.name)
		run.queue()
	_note_customers(doc)


def _goes(doc) -> bool:
	"""Whether a saved, renamed or deleted record is the sync's matter: the settings send it (site.syncs), or only
	released records of its kind go and this one, though not released, was sent before. A release that is taken
	away is itself something to tell Kimai, which then hides the record (rules.shown). A record that was never
	released and never sent, one a person only mapped by hand among them, stays out of it."""
	from stempelwerk import settings_rules
	from stempelwerk.kimai import site
	from stempelwerk.sync import fields

	if site.syncs(doc.doctype, doc.get(fields.FIELD)):
		return True
	released_only = site.sync_mode(doc.doctype) is settings_rules.SyncMode.RELEASED_ONLY
	return released_only and synced(KINDS[doc.doctype], doc.name)


def synced(kind: str, record: str) -> bool:
	"""Whether the master data sync has sent this record to Kimai or taken it over there: a mapping of the record
	holds the fingerprint only the sync writes."""
	import frappe

	from stempelwerk.mapping import site as mapping_site

	return bool(
		frappe.db.exists(
			mapping_site.DOCTYPE, {"kind": kind, "target": record, "sent_fingerprint": ["is", "set"]}
		)
	)


def _note_customers(doc) -> None:
	"""Note the customer of a saved or deleted project, and the one it had before the save, where only released
	customers go to Kimai and the customer was sent before: whether Kimai shows a customer that is not released
	itself hangs on its projects (rules.shown), so a project that is released, taken out of use, moved or deleted
	may show or hide its customer. The run finds out which, and sends nothing when nothing changed."""
	from stempelwerk import settings_rules
	from stempelwerk.kimai import site
	from stempelwerk.mapping.rules import MappingKind
	from stempelwerk.sync import run

	customer_doctype = TARGET_DOCTYPES[MappingKind.CUSTOMER]
	if doc.doctype != TARGET_DOCTYPES[MappingKind.PROJECT]:
		return
	if site.sync_mode(customer_doctype) is not settings_rules.SyncMode.RELEASED_ONLY:
		return
	before = doc.get_doc_before_save()
	for customer in {doc.get("customer"), before.get("customer") if before else None}:
		if customer and synced(KINDS[customer_doctype], customer):
			note(KINDS[customer_doctype], customer)
			run.queue()


def after_rename(doc, method=None, old=None, new=None, merge=False):
	"""Customer, Project and Activity Type after_rename: the note of the old name is taken away, whatever the
	settings say by now, since no record of that name is left; the record is noted under its new name like a saved
	one, as a rename may change the name Kimai shows: the name of an Activity Type is its text, and that of a
	Customer may be its customer name. A record merged into another one hands its mappings to that one
	(rename_doc.py:178); the run then finds several and changes none (stempelwerk.sync.run)."""
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import DOCTYPE, name_of
	from stempelwerk.sync import run

	kind = KINDS[doc.doctype]
	frappe.db.delete(DOCTYPE, {"name": name_of(kind, old)})
	if not _goes(doc):
		return
	note(kind, new)
	run.queue()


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
	switched off, or the record is not released and was never sent while only released ones go, nothing happens
	here, and a mapping holds the delete up as before the sync."""
	import frappe

	from stempelwerk.mapping import site as mapping_site
	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import (
		DOCTYPE,
		HIDE,
		PENDING,
		name_of,
	)
	from stempelwerk.sync import run

	_note_customers(doc)
	if not _goes(doc):
		return
	kind = KINDS[doc.doctype]
	frappe.db.delete(DOCTYPE, {"name": name_of(kind, doc.name)})
	mappings = frappe.get_all(
		mapping_site.DOCTYPE,
		filters={"kind": kind, "target": doc.name},
		fields=["name", "kimai_id"],
		order_by="kimai_id asc",
	)
	for mapping in mappings:
		frappe.delete_doc(mapping_site.DOCTYPE, mapping.name, ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": DOCTYPE,
				"kind": kind,
				"record": doc.name,
				"kimai_id": mapping.kimai_id,
				"action": HIDE,
				"state": PENDING,
			}
		).insert(ignore_permissions=True, ignore_if_duplicate=True)
	if mappings:
		run.queue()


def note(kind: str, record: str) -> None:
	"""Write the note of a record, or count this save on the note it has already: a record saved twice before a run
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
	its name is the checksum of kind and record (kimai_sync_item.name_of)."""
	import frappe
	from frappe.utils import now

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import (
		DOCTYPE,
		PENDING,
		UPSERT,
		name_of,
	)

	table = frappe.qb.DocType(DOCTYPE)
	stamp, user = now(), frappe.session.user
	values = {
		"name": name_of(kind, record),
		"creation": stamp,
		"modified": stamp,
		"modified_by": user,
		"owner": user,
		"docstatus": 0,
		"idx": 0,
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
