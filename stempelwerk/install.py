"""What the app adds to the stock DocTypes of a site, and what installing, migrating and removing the app do with it.

This module is the one place that writes outside the app's own DocTypes. Those DocTypes and everything linked to
the module Stempelwerk are Frappe's to remove: `bench uninstall-app` deletes the records of every DocType that links
to the module, Custom Field and Property Setter among them. The fields created here therefore carry the module, and
the removal below takes them once more by name, for a field an administrator moved out of the module on the site.
The menu of the app comes from its files (workspace, sidebar, dock); Frappe imports it on install and migrate, and
the removal below takes away the part of it that Frappe's module cleanup leaves behind.

The app creates no role: its workspace and its pages are meant for the accounting and the project roles of ERPNext
(api_contract.PAGE_ROLES)."""

from collections.abc import Mapping

import frappe

from stempelwerk import timesheet_fields
from stempelwerk.sync import fields as sync_fields

APP = "stempelwerk"
MODULE = "Stempelwerk"
# Every field the app adds to a stock DocType begins with this, so it cannot collide with a field of another app.
PREFIX = "stempelwerk_"
# The sidebar of the module, which the entry of the app on the rail of the desk opens.
SIDEBAR = "Stempelwerk"
# The single DocType of the settings, which holds the Kimai address and the API token.
SETTINGS = "Stempelwerk Settings"
# The connection of each company to Kimai with its child table, and the releases of records for a connection.
CONNECTION = "Kimai Connection"
CONNECTION_CUSTOMER = "Kimai Connection Customer"
RELEASE = "Stempelwerk Release"
# The log of the fetch runs and its child table of details.
FETCH_LOG = "Kimai Fetch Log"
FETCH_LOG_DETAIL = "Kimai Fetch Log Detail"
# The fixed start of the naming series in kimai_fetch_log.json; Frappe keeps one counter per year under it.
FETCH_LOG_SERIES = "KIMAI-FETCH-"
# The rows that tie a Kimai customer, project, activity or user to a record in ERPNext.
MAPPING = "Kimai Mapping"
# The notes of the master data sync: the records of ERPNext that wait to be sent to Kimai. Their names are checksums,
# so they leave no counter of a naming series.
SYNC_ITEM = "Kimai Sync Item"
# The log of the runs of the master data sync and its child table of details. Their names are hashes, so they leave
# no counter of a naming series either.
SYNC_LOG = "Kimai Sync Log"
SYNC_LOG_DETAIL = "Kimai Sync Log Detail"
# Every DocType of the app. The records that other DocTypes keep about them name them, not the module, so the
# removal needs the names after Frappe has deleted the DocTypes; a bench test compares the list with the module.
DOCTYPES = (
	SETTINGS,
	CONNECTION,
	CONNECTION_CUSTOMER,
	RELEASE,
	MAPPING,
	FETCH_LOG,
	FETCH_LOG_DETAIL,
	SYNC_ITEM,
	SYNC_LOG,
	SYNC_LOG_DETAIL,
)
# The DocTypes among them that keep their values in the table Singles instead of a table of their own.
SINGLES = (SETTINGS,)
# The workspace of the module and its two pages, "Import overview" and "Dashboard". Frappe removes them with the
# module; the name of a page is also the key a user's settings of a page are kept under.
WORKSPACE = "Stempelwerk"
PAGE = "stempelwerk-import"
DASHBOARD_PAGE = "stempelwerk-dashboard"
ABOUT_PAGE = "stempelwerk-about"
# The stock DocTypes whose records name a DocType of the app in a link to DocType, with the field of that link: the
# copy of a deleted document, the changes of a tracked one, comments and shares on a record, and what Customize Form
# and Role Permissions Manager keep for a DocType. None of them names the module, so bench uninstall-app leaves them
# all (frappe/installer.py at v16.61.0); the copies of deleted documents come first, the order of removal.
TRACES = (
	("Deleted Document", "deleted_doctype"),
	("Version", "ref_doctype"),
	("Comment", "reference_doctype"),
	("DocShare", "share_doctype"),
	("Property Setter", "doc_type"),
	("Custom Field", "dt"),
	("Custom DocPerm", "parent"),
)

# The custom fields of the app per stock DocType, in the form Frappe's create_custom_fields takes, without the
# module, which ensure_fields sets. Each DocType's definitions live in a module of their own without a Frappe import,
# so they are tested without a bench.
CUSTOM_FIELDS: dict[str, tuple[Mapping, ...]] = {
	timesheet_fields.DOCTYPE: timesheet_fields.FIELDS,
	# The check field "Sync to Kimai" on Customer, Project and Activity Type.
	**sync_fields.FIELDS,
}


def after_install():
	ensure_fields()


def after_migrate():
	ensure_fields()
	ensure_switches()
	remove_unregistered_fields()
	remove_orphaned_print_formats()


def after_uninstall():
	remove_fields()
	remove_menu()
	remove_traces()
	remove_fetch_log_traces()
	remove_user_settings()
	remove_scheduled_jobs()
	# bench uninstall-app commits before it calls this hook and closes the connection after it without a commit,
	# so what the hook deletes would be rolled back.
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- see above


def owned_fields() -> list[tuple[str, str]]:
	"""The registered fields as pairs of DocType and field name."""
	return [(doctype, field["fieldname"]) for doctype, fields in CUSTOM_FIELDS.items() for field in fields]


def ensure_fields():
	"""Create the registered fields, or bring them to their registered definition. create_custom_fields saves a
	field only when one of its values differs, so a second install or migrate writes nothing."""
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	create_custom_fields(
		{
			doctype: [{**field, "module": MODULE} for field in fields]
			for doctype, fields in CUSTOM_FIELDS.items()
		},
		update=True,
	)


def ensure_switches():
	"""Tick the switches of the settings that hold no value on a site whose settings were saved before the switch
	existed, so that the form shows them as the app reads them: on (settings_rules.switch_on). The form would
	otherwise show such a switch unticked, and the next save of anything else would switch it off.

	A switch someone saved, ticked or not, has its row and is left alone. Settings that were never saved are left
	alone as well: Frappe then fills the form with the defaults of every field (Document.load_from_db,
	frappe/model/document.py:497-502 at v16.61.0), and one row here would end that. Nothing else of the settings is
	written, not even their modified time."""
	from stempelwerk import settings_rules

	# The table has no creation time to order by, which get_all would add.
	stored = {
		row[0] for row in frappe.db.sql("select `field` from `tabSingles` where `doctype` = %s", SETTINGS)
	}
	if not stored:
		return
	for fieldname in (*settings_rules.SWITCHES, *settings_rules.SYNC_ACTIONS):
		if fieldname not in stored:
			frappe.db.set_single_value(SETTINGS, fieldname, 1, update_modified=False)


def remove_fields():
	"""Delete the registered fields and what Customize Form keeps about them. Frappe keeps the column of a deleted
	custom field, so the values stay in the table of the DocType, but no form, report or API shows them any more.

	A Property Setter of a registered field, for example one that hides it, goes with the field when the field is
	deleted as a document (on_trash in custom_field.py at v16.61.0). bench uninstall-app deletes the fields of the
	module first and without their on_trash (_delete_linked_documents in frappe/installer.py at v16.61.0), so by the
	time this runs the field is gone and its Property Setters are not; they are taken here by the registry."""
	for doctype, fieldname in owned_fields():
		name = frappe.db.get_value("Custom Field", {"dt": doctype, "fieldname": fieldname})
		if name:
			frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)
		frappe.db.delete("Property Setter", {"doc_type": doctype, "field_name": fieldname})
	for doctype in CUSTOM_FIELDS:
		frappe.clear_cache(doctype=doctype)


def remove_unregistered_fields():
	"""Delete the fields a former version of the app registered and this one no longer does, on every migrate. A
	field is the app's when it carries the module and the prefix, both set by ensure_fields alone; a field of the
	module that an administrator named otherwise, or a field under the prefix that another module owns, is left.
	Deleting the field as a document takes its Property Setters with it (on_trash in custom_field.py at v16.61.0);
	the column and its values stay in the table of the DocType, as after an uninstall."""
	registered = set(owned_fields())
	stale = [
		field
		for field in frappe.get_all(
			"Custom Field",
			filters={"module": MODULE, "fieldname": ["like", f"{PREFIX}%"]},
			fields=["name", "dt", "fieldname"],
			order_by="name asc",
		)
		if (field.dt, field.fieldname) not in registered
	]
	for field in stale:
		frappe.delete_doc("Custom Field", field.name, ignore_permissions=True, force=True)
		frappe.db.delete("Property Setter", {"doc_type": field.dt, "field_name": field.fieldname})
	for doctype in {field.dt for field in stale}:
		frappe.clear_cache(doctype=doctype)


def remove_orphaned_print_formats():
	"""Delete the standard Print Formats of the module, on every migrate. The app ships none, so one that is on the
	site came with a former version; a migrate removes the DocTypes, pages and workspaces whose file has gone, but
	leaves a print format (ORPHANABLE_ENTITIES in frappe/model/sync.py at v16.61.0). A print format a person made
	in the module is not standard and stays."""
	for name in frappe.get_all("Print Format", filters={"module": MODULE, "standard": "Yes"}, pluck="name"):
		frappe.delete_doc("Print Format", name, ignore_permissions=True, force=True)


def remove_menu():
	"""Delete what the menu of the app leaves on the rail of the desk. Frappe removes the workspace and the sidebar
	with the module, but without the sidebar's on_trash, which would drop every dock row that leads to it; and a
	Dock names an app, not a module, so the app's own dock and the site's and the users' arrangements of it stay
	(frappe/installer.py and frappe/desk/doctype/dock/dock.py at v16.61.0)."""
	# Dock arrived during Frappe 16, so a site of an earlier minor version has none.
	if not frappe.db.exists("DocType", "Dock"):
		return
	from frappe.desk.doctype.dock.dock import remove_sidebar_rows

	remove_sidebar_rows(SIDEBAR)
	for dock in frappe.get_all("Dock", filters={"app": APP}, pluck="name"):
		frappe.delete_doc("Dock", dock, ignore_permissions=True, force=True)


def remove_traces():
	"""Delete every record of the stock DocTypes in TRACES that names a DocType of the app. Frappe drops the tables
	of the app's DocTypes and deletes the DocTypes, but not these records, which name a DocType and no module. They
	are deleted as rows, without the on_trash of their DocType: a Custom Field's would look for the DocType it
	extends, and that DocType is gone."""
	for doctype, fieldname in TRACES:
		frappe.db.delete(doctype, {fieldname: ["in", DOCTYPES]})


def remove_deleted_copies():
	"""Delete the copies Frappe keeps of deleted documents of the app, the first of the TRACES. bench uninstall-app
	deletes the single document of a single DocType without delete_permanently, so a Deleted Document with its
	values, the Kimai address among them, would outlive the app; its encrypted token Frappe removes itself. A mapping
	that someone deleted while the app was installed left such a copy too, and dropping the table of the DocType does
	not touch it (frappe/installer.py, frappe/model/delete_doc.py at v16.61.0)."""
	frappe.db.delete("Deleted Document", {"deleted_doctype": ["in", DOCTYPES]})


def remove_fetch_log_traces():
	"""Delete what the fetch log leaves outside its own tables. bench uninstall-app drops the tables of the log,
	but a record a person deleted in the desk lives on as a Deleted Document of the log's DocType, and the counters
	of its naming series stay in the table Series, which names neither the module nor the app
	(frappe/installer.py, frappe/model/delete_doc.py and frappe/model/naming.py at v16.61.0)."""
	frappe.db.delete("Deleted Document", {"deleted_doctype": ["in", [FETCH_LOG, FETCH_LOG_DETAIL]]})
	_remove_series(FETCH_LOG_SERIES)


def _remove_series(prefix: str) -> None:
	series = frappe.qb.DocType("Series")
	frappe.qb.from_(series).delete().where(series.name.like(f"{prefix}%")).run()


def user_settings_keys() -> tuple[str, ...]:
	"""The keys under which Frappe keeps a user's settings of the app: those of a list or report of each DocType,
	and those of each page under the page's name. The pages save none today; their keys are taken all the same, so
	that nothing of a later version stays."""
	return (*DOCTYPES, PAGE, DASHBOARD_PAGE, ABOUT_PAGE)


def remove_user_settings():
	"""Delete what users saved for the views of the app. Frappe keeps a user's settings per key in the table
	__UserSettings and in the cache, and writes the cache back to the table from time to time (sync_user_settings in
	frappe/model/utils/user_settings.py at v16.61.0); neither names a module, so bench uninstall-app leaves both. The
	cache goes too, so that no later sync writes a row back."""
	from frappe.model.utils.user_settings import clear_user_settings_cache

	frappe.db.delete("__UserSettings", {"doctype": ["in", user_settings_keys()]})
	for key in user_settings_keys():
		clear_user_settings_cache(key)


def remove_scheduled_jobs():
	"""Delete the Scheduled Job Types of the app's scheduler entries. They name a method, not a module, so bench
	uninstall-app leaves them, and only the next migrate would drop them; until then the scheduler would try to call
	a method that is gone (frappe/installer.py and sync_jobs in scheduled_job_type.py at v16.61.0). Deleting each as
	a document runs its on_trash, which takes its Scheduled Job Log records with it."""
	for name in frappe.get_all("Scheduled Job Type", filters={"method": ["like", f"{APP}.%"]}, pluck="name"):
		frappe.delete_doc("Scheduled Job Type", name, ignore_permissions=True, force=True)


def remaining() -> list[str]:
	"""The names of the registered fields the site still holds, in the order of the registry."""
	names = []
	for doctype, fieldname in owned_fields():
		name = frappe.db.get_value("Custom Field", {"dt": doctype, "fieldname": fieldname})
		if name:
			names.append(name)
	return names
