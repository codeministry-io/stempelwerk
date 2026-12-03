"""What the app does when a customer, a project or an activity type of ERPNext is saved: it notes the record for
Kimai, when the settings send its kind and, in the mode "Released only", the record's own field "Sync to Kimai" is
ticked (stempelwerk.sync.fields), and does nothing at all when they do not.

A hook never calls Kimai. A slow or unreachable Kimai would hold up every save, and a save that failed after Kimai
took the record would leave it there without a trace in ERPNext. So the hook only writes a Kimai Sync Item, in the
transaction of the save: the note exists exactly when the save does. Sending is the matter of a run outside any
save (stempelwerk.sync.run), which the hook queues for the moment the save is committed.

Frappe calls `on_update` after every save and after an insert as well (Document.run_post_save_methods, called by
insert and save, frappe/model/document.py:1723-1739 at v16.61.0), so the one event covers a new record and a changed
one.

Frappe is imported inside the functions, so the package stays importable without a bench."""

from stempelwerk.mapping.rules import TARGET_DOCTYPES, MappingKind

# The kind a note carries, by the DocType of ERPNext: the kinds of the Kimai Mapping, without the user, which the app
# never writes to Kimai.
KINDS = {doctype: kind.value for kind, doctype in TARGET_DOCTYPES.items() if kind is not MappingKind.USER}


def on_update(doc, method=None):
	"""Customer, Project and Activity Type on_update: note the record when the mode of its kind lets it go to
	Kimai, and queue the run that sends it for after the commit of the save (stempelwerk.sync.run.queue)."""
	from stempelwerk.kimai import site
	from stempelwerk.sync import fields, run

	if not site.syncs(doc.doctype, doc.get(fields.FIELD)):
		return
	note(KINDS[doc.doctype], doc.name)
	run.queue()


def note(kind: str, record: str) -> None:
	"""Write the note of a record, or count this save on the note it has already: a record saved twice before a run
	waits once. A note a run refused, a project without a customer for instance, is set back to pending as well:
	the save may be the change it waited for, and the run asks again.

	The count is what keeps a save from being lost to a run that is sending the record at that moment
	(stempelwerk.sync.run, `_forget_note`). The note is read with a lock on its row, so the save and the run that
	wants to take the note away come one after the other: a run that comes second finds the higher number and
	leaves the note, and a save that comes second finds no note and writes a new one.

	Two saves of a new record at the same moment, each in a transaction that does not see the other's note, would
	both insert; the second insert then meets the primary key of the first, which the insert is told to pass over
	(Document.db_insert, frappe/model/document.py:2827-2838 at v16.61.0)."""
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import (
		DOCTYPE,
		PENDING,
		REFUSED,
		UPSERT,
		name_of,
	)

	name = name_of(kind, record)
	noted = frappe.db.get_value(DOCTYPE, name, ["state", "changes"], as_dict=True, for_update=True)
	if noted:
		values = {"changes": (noted.changes or 0) + 1}
		if noted.state == REFUSED:
			values.update({"state": PENDING, "error_code": None, "sent_fingerprint": None})
		frappe.db.set_value(DOCTYPE, name, values, update_modified=False)
		return
	frappe.get_doc(
		{"doctype": DOCTYPE, "kind": kind, "record": record, "action": UPSERT, "state": PENDING}
	).insert(ignore_permissions=True, ignore_if_duplicate=True)
