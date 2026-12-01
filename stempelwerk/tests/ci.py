"""Checks of the CI job that need the app removed from the site, which the app's own test run cannot do.

bench execute only runs methods of installed apps, so a step runs from the directory sites of the bench as
`../env/bin/python -m stempelwerk.tests.ci <site> <step>`; the app stays importable there, as it is still part of
the bench. A step fails with an AssertionError that names what is left."""

import sys

import frappe
from frappe.query_builder import Table

from stempelwerk import install


def check_the_site_without_the_app():
	"""After `bench --site <site> uninstall-app stempelwerk --yes --no-backup`: no module, DocType, role, field,
	property setter, job or other record of the app is left, and the stock DocTypes it extended load without it."""
	installed = frappe.get_installed_apps()
	assert install.APP not in installed, installed

	assert not frappe.db.exists("Module Def", install.MODULE)
	left = frappe.get_all("Module Def", filters={"app_name": install.APP}, pluck="name")
	assert not left, left
	left = frappe.get_all("DocType", filters={"module": install.MODULE}, pluck="name")
	assert not left, left
	# Workspace, Page, Report, Print Format, Custom Field, Property Setter and every other DocType that names a
	# module, found the way Frappe finds them when it removes an app, so a new kind of record is checked as well.
	for doctype, fieldname in _module_links():
		left = frappe.get_all(doctype, filters={fieldname: install.MODULE}, pluck="name")
		assert not left, (doctype, left)

	# The fields the app adds to stock DocTypes, by the registry and, for one that never made it there, by prefix.
	left = install.remaining()
	assert not left, left
	pattern = f"{install.PREFIX}%"
	left = frappe.get_all("Custom Field", filters={"fieldname": ["like", pattern]}, pluck="name")
	assert not left, left
	left = frappe.get_all("Property Setter", filters={"field_name": ["like", pattern]}, pluck="name")
	assert not left, left

	# The values of the single settings, their encrypted token, and the copy Frappe keeps of every deleted
	# document name a DocType of the app, not its module.
	assert not frappe.db.get_singles_dict(install.SETTINGS)
	auth = Table("__Auth")
	left = (
		frappe.qb.from_(auth).select(auth.fieldname).where(auth.doctype == install.SETTINGS).run(pluck=True)
	)
	assert not left, left
	left = frappe.get_all(
		"Deleted Document", filters={"deleted_doctype": ["in", install.DELETED_COPIES]}, pluck="name"
	)
	assert not left, left

	# The fetch log's tables go with its DocType, but not the copies of records deleted in the desk nor the
	# counters of its naming series.
	left = frappe.get_all(
		"Deleted Document",
		filters={"deleted_doctype": ["in", [install.FETCH_LOG, install.FETCH_LOG_DETAIL]]},
		pluck="name",
	)
	assert not left, left
	series = frappe.qb.DocType("Series")
	left = (
		frappe.qb.from_(series)
		.select(series.name)
		.where(series.name.like(f"{install.FETCH_LOG_SERIES}%"))
		.run(pluck=True)
	)
	assert not left, left
	assert not frappe.db.table_exists(install.FETCH_LOG), install.FETCH_LOG
	assert not frappe.db.table_exists(install.FETCH_LOG_DETAIL), install.FETCH_LOG_DETAIL

	# Roles, jobs and the entry on the dock name the app but no module, so Frappe does not remove them.
	left = frappe.get_all("Role", filters={"name": ["like", f"%{install.APP}%"]}, pluck="name")
	assert not left, left
	left = frappe.get_all(
		"Scheduled Job Type", filters={"method": ["like", f"{install.APP}.%"]}, pluck="name"
	)
	assert not left, left
	# Dock arrived during Frappe 16, so a site of an earlier minor version has none.
	if frappe.db.exists("DocType", "Dock"):
		left = frappe.get_all("Dock", filters={"app": install.APP}, pluck="name")
		assert not left, left

	for doctype in install.CUSTOM_FIELDS:
		frappe.clear_cache(doctype=doctype)
		left = [
			field.fieldname
			for field in frappe.get_meta(doctype).fields
			if field.fieldname.startswith(install.PREFIX)
		]
		assert not left, (doctype, left)


def _module_links() -> list[tuple[str, str]]:
	"""Every DocType with a link to Module Def and a table on the site, with the field of that link."""
	links = frappe.get_all(
		"DocField", filters={"fieldtype": "Link", "options": "Module Def"}, fields=["parent", "fieldname"]
	) + frappe.get_all(
		"Custom Field",
		filters={"fieldtype": "Link", "options": "Module Def"},
		fields=["dt as parent", "fieldname"],
	)
	return sorted(
		{
			(link.parent, link.fieldname)
			for link in links
			if link.parent != "DocType"
			and frappe.db.exists("DocType", link.parent)
			and frappe.db.table_exists(link.parent)
		}
	)


def main(site: str, step: str):
	frappe.init(site)
	frappe.connect()
	try:
		{"check_the_site_without_the_app": check_the_site_without_the_app}[step]()
	finally:
		frappe.destroy()


if __name__ == "__main__":
	main(*sys.argv[1:])
