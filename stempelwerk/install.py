"""What the app adds to the stock DocTypes of a site, and what installing, migrating and removing the app do with it.

This module is the one place that writes outside the app's own DocTypes. Those DocTypes and everything linked to
the module Stempelwerk are Frappe's to remove: `bench uninstall-app` deletes the records of every DocType that links
to the module, Custom Field and Property Setter among them. The fields created here therefore carry the module, and
the removal below takes them once more by name, for a field an administrator moved out of the module on the site.
The menu of the app comes from its files (workspace, sidebar, dock); Frappe imports it on install and migrate, and
the removal below takes away the part of it that Frappe's module cleanup leaves behind.

The app creates no role: the billing page is meant for the Accounts Manager and the Accounts User of ERPNext."""

import frappe

APP = "stempelwerk"
MODULE = "Stempelwerk"
# Every field the app adds to a stock DocType begins with this, so it cannot collide with a field of another app.
PREFIX = "stempelwerk_"
# The sidebar of the module, which the entry of the app on the rail of the desk opens.
SIDEBAR = "Stempelwerk"

# The custom fields of the app per stock DocType, in the form Frappe's create_custom_fields takes, without the
# module, which ensure_fields sets. Empty while the app keeps all of its data in DocTypes of its own.
CUSTOM_FIELDS: dict[str, tuple[dict, ...]] = {}


def after_install():
	ensure_fields()


def after_migrate():
	ensure_fields()


def after_uninstall():
	remove_fields()
	remove_menu()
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


def remaining() -> list[str]:
	"""The names of the registered fields the site still holds, in the order of the registry."""
	names = []
	for doctype, fieldname in owned_fields():
		name = frappe.db.get_value("Custom Field", {"dt": doctype, "fieldname": fieldname})
		if name:
			names.append(name)
	return names
