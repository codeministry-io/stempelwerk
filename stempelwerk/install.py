"""What the app adds to the stock DocTypes of a site, and what installing, migrating and removing the app do with it.

This module is the one place that writes outside the app's own DocTypes. Those DocTypes and everything linked to
the module Stempelwerk are Frappe's to remove: `bench uninstall-app` deletes the records of every DocType that links
to the module, Custom Field and Property Setter among them. The fields created here therefore carry the module, and
the removal below takes them once more by name, for a field an administrator moved out of the module on the site.
The menu of the app comes from its files (workspace, sidebar, dock); Frappe imports it on install and migrate, and
the removal below takes away the part of it that Frappe's module cleanup leaves behind.

The app creates no role: the billing page is meant for the Accounts Manager and the Accounts User of ERPNext."""

from collections.abc import Mapping

import frappe

from stempelwerk import timesheet_fields

APP = "stempelwerk"
MODULE = "Stempelwerk"
# Every field the app adds to a stock DocType begins with this, so it cannot collide with a field of another app.
PREFIX = "stempelwerk_"
# The sidebar of the module, which the entry of the app on the rail of the desk opens.
SIDEBAR = "Stempelwerk"
# The single DocType of the settings, which holds the Kimai address and the API token.
SETTINGS = "Stempelwerk Settings"
# The log of the fetch runs and its child table of details.
FETCH_LOG = "Kimai Fetch Log"
FETCH_LOG_DETAIL = "Kimai Fetch Log Detail"
# The fixed start of the naming series in kimai_fetch_log.json; Frappe keeps one counter per year under it.
FETCH_LOG_SERIES = "KIMAI-FETCH-"
# The record of a batch run, which names customers, invoices and amounts.
BILLING_RUN = "Billing Run"
# The DocTypes whose deleted documents leave a copy that would outlive the app. The rows of a run are kept inside
# the copy of the run, never in one of their own.
DELETED_COPIES = (SETTINGS, BILLING_RUN)

# The custom fields of the app per stock DocType, in the form Frappe's create_custom_fields takes, without the
# module, which ensure_fields sets. Each DocType's definitions live in a module of their own without a Frappe import,
# so they are tested without a bench.
CUSTOM_FIELDS: dict[str, tuple[Mapping, ...]] = {timesheet_fields.DOCTYPE: timesheet_fields.FIELDS}


def after_install():
	ensure_fields()


def after_migrate():
	ensure_fields()


def after_uninstall():
	remove_fields()
	remove_menu()
	remove_deleted_copies()
	remove_fetch_log_traces()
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


def remove_fields():
	"""Delete the registered fields. Frappe keeps the column of a deleted custom field, so the values stay in the
	table of the DocType, but no form, report or API shows them any more."""
	for doctype, fieldname in owned_fields():
		name = frappe.db.get_value("Custom Field", {"dt": doctype, "fieldname": fieldname})
		if name:
			frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)
	for doctype in CUSTOM_FIELDS:
		frappe.clear_cache(doctype=doctype)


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


def remove_deleted_copies():
	"""Delete the copies Frappe keeps of deleted documents of the app. bench uninstall-app deletes the single
	document of a single DocType without delete_permanently, so a Deleted Document with its values, the Kimai
	address among them, would outlive the app; its encrypted token Frappe removes itself. A billing run that a
	manager deleted while the app was installed left such a copy too, with its customers and amounts, and dropping
	the table of the DocType does not touch it (frappe/installer.py, frappe/model/delete_doc.py at v16.61.0)."""
	frappe.db.delete("Deleted Document", {"deleted_doctype": ["in", DELETED_COPIES]})


def remove_fetch_log_traces():
	"""Delete what the fetch log leaves outside its own tables. bench uninstall-app drops the tables of the log,
	but a record a person deleted in the desk lives on as a Deleted Document of the log's DocType, and the counters
	of its naming series stay in the table Series, which names neither the module nor the app
	(frappe/installer.py, frappe/model/delete_doc.py and frappe/model/naming.py at v16.61.0)."""
	frappe.db.delete("Deleted Document", {"deleted_doctype": ["in", [FETCH_LOG, FETCH_LOG_DETAIL]]})
	series = frappe.qb.DocType("Series")
	frappe.qb.from_(series).delete().where(series.name.like(f"{FETCH_LOG_SERIES}%")).run()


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
