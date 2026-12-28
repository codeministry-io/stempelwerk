"""What the app does when a Timesheet is deleted: it takes the export mark of the Kimai entry back first.

The fetch marks every entry whose Timesheet it stored as exported in Kimai, which takes the entry out of the set the
fetch reads. A Timesheet deleted without that mark taken back would leave an entry that is in neither system's open
work: locked in Kimai and gone in ERPNext. So `on_trash` asks Kimai to take the mark back, after which the next fetch
imports the entry again, and it refuses the delete with the reason when Kimai does not (stempelwerk.kimai.export,
`release_for_delete`).

Frappe calls the hook from `frappe.delete_doc` once the row is locked and the delete is permitted, before the links
to the document are checked and before anything is deleted (frappe/model/delete_doc.py:169-190 at v16.61.0). A
submitted Timesheet never gets here: Frappe refuses it first (`check_permission_and_not_submitted`). Every delete
through the desk, the list view's bulk delete (`delete_bulk` in frappe/desk/reportview.py, one `delete_doc` and one
commit per document) and the REST API passes it. A delete that goes around `delete_doc`, such as ERPNext's deletion
of all transactions of a company, which deletes by SQL, passes no hook of any app and leaves the marks in Kimai.
Once the app is uninstalled, the hook is gone with it, and the marks stay as the uninstall leaves them.
"""

# The flag on a Timesheet the fetch itself deletes: the draft of an entry that left Kimai's open set while it was
# expected there carries no mark of the app, and the fetch must not ask Kimai about each draft it removes. A flag
# of the document is set by server code only (`flags` of frappe.delete_doc); no request can carry it.
FETCH_REMOVES = "stempelwerk_fetch_removes"
# The flag on a Timesheet the app itself writes. Set by server code only as well.
APP_WRITES = "stempelwerk_app_writes"
# The flag Frappe sets on a document it restores from the Deleted Documents, which hold what the database held (restore
# in frappe/core/doctype/deleted_document/deleted_document.py at v16.68.0; for a System Manager only).
RESTORES = "from_restore"


def keep_own_fields(doc, method=None):
	"""Timesheet before every write: the fields of the app are taken back to what the database holds, or emptied on a
	new Timesheet, unless the app writes them.

	They are read only, but that is a property of the form: Frappe stores what an insert or a save over the API names
	(Document._validate, frappe/model/document.py at v16.68.0, looks at no `read_only`). They decide which connection
	a Timesheet belongs to and whether its entry is marked in Kimai, so a Timesheet that named an entry of another
	company would have that company's token take the mark back when it is deleted."""
	if doc.flags.get(APP_WRITES):
		return
	import frappe

	from stempelwerk.timesheet_fields import ENTRY_KEY, NAMES, SECTION

	if doc.flags.get(RESTORES) and doc.get(ENTRY_KEY):
		# A deleted Timesheet that comes back is the one of its entry again, or refused by the unique key when the
		# entry was imported anew. One of version 0.3.0 has no key and would wait for a migration that is over.
		return
	fields = [name for name in NAMES if name != SECTION]
	stored = None if doc.is_new() else frappe.db.get_value("Timesheet", doc.name, fields, as_dict=True)
	doc.update(stored or dict.fromkeys(fields))


def on_trash(doc, method=None):
	"""Timesheet on_trash: take the export mark of its Kimai entry back, or refuse the delete with the reason."""
	if doc.flags.get(FETCH_REMOVES):
		return
	from stempelwerk.kimai import export

	export.release_for_delete(doc)
