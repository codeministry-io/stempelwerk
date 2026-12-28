"""Checks of the CI job around `bench uninstall-app`, which the app's own test run cannot do.

Two steps read one list of the kinds of things the app puts on a site, KINDS. `check_the_site_with_the_app` runs
after the tests and before the removal: it first makes and commits one invented example of each kind that only exists
once someone used the app, then asserts that every kind is on the site. `check_the_site_without_the_app` runs after
`bench --site <site> uninstall-app stempelwerk --yes --no-backup` and asserts that every kind is gone, or, for the
one kind kept on purpose, still there. Since both steps read the same definitions, no kind is checked on one side
only, and the check after the removal cannot pass merely because the thing was never on the site.

bench execute only runs methods of installed apps, so a step runs from the directory sites of the bench as
`../env/bin/python -m stempelwerk.tests.ci <site> <step>`; the app stays importable there, as it is still part of
the bench. A step fails with an AssertionError that names the kind and what is missing or left."""

import sys
from collections.abc import Callable
from datetime import UTC, datetime
from typing import NamedTuple

import frappe
from frappe.query_builder import Table
from frappe.utils import now_datetime

from stempelwerk import hooks, install
from stempelwerk.tests import site_data


class Kind(NamedTuple):
	"""One kind of thing the app puts on a site.

	`found` lists what of the kind the site holds, `expected` what an installed app, with the examples made, must
	hold. Present means every expected item is found, or, with `exact`, that the two are equal. `used` marks a kind
	that only exists once someone used the app, so the presence step makes an example of it first. `kept` marks the
	kind that stays after the removal on purpose; the check after the removal asserts it is still there."""

	name: str
	found: Callable[[], list[str]]
	expected: Callable[[], list[str]]
	exact: bool = False
	used: bool = False
	kept: bool = False


# The invented examples of the presence step.
EXAMPLE_CUSTOMER = "Stempelwerk Removal Check Customer"
EXAMPLE_KIMAI_ID = 990001
EXAMPLE_FIELD = "invented_note"
# For each DocType in install.TRACES, the DocTypes of the app its examples name. The copy of the settings appears
# only at the removal, when Frappe deletes the single document, so the check after it covers that one.
EXAMPLE_TRACES = {
	"Deleted Document": [install.FETCH_LOG, install.SYNC_ITEM, install.SYNC_LOG],
	"Version": [install.MAPPING],
	"Comment": [install.MAPPING],
	"DocShare": [install.MAPPING],
	"Property Setter": [install.MAPPING],
	"Custom Field": [install.MAPPING],
	"Custom DocPerm": [install.MAPPING],
}


def _installed_app() -> list[str]:
	return [app for app in frappe.get_installed_apps() if app == install.APP]


def _module_defs() -> list[str]:
	return sorted(
		set(frappe.get_all("Module Def", filters={"name": install.MODULE}, pluck="name"))
		| set(frappe.get_all("Module Def", filters={"app_name": install.APP}, pluck="name"))
	)


def _doctypes() -> list[str]:
	return frappe.get_all("DocType", filters={"module": install.MODULE}, pluck="name")


def _tables() -> list[str]:
	return [doctype for doctype in install.DOCTYPES if frappe.db.table_exists(doctype)]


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


def _module_records() -> list[str]:
	"""Workspace, Sidebar, Page, Report, Custom Field, Property Setter and every other record that names the module,
	found the way Frappe finds them when it removes an app, so a new kind of record is checked as well."""
	return [
		f"{doctype} {name}"
		for doctype, fieldname in _module_links()
		for name in frappe.get_all(doctype, filters={fieldname: install.MODULE}, pluck="name")
	]


def _expected_module_records() -> list[str]:
	return [
		f"Workspace {install.WORKSPACE}",
		f"Sidebar {install.SIDEBAR}",
		f"Page {install.PAGE}",
		f"Page {install.DASHBOARD_PAGE}",
		*(f"Custom Field {name}" for name in _registered_names()),
	]


def _registered_names() -> list[str]:
	return [f"{doctype}-{fieldname}" for doctype, fieldname in install.owned_fields()]


def _registered_columns() -> list[str]:
	"""The registered fields that have a column: a section, column or tab break is layout and stores nothing."""
	return [
		f"{doctype}-{field['fieldname']}"
		for doctype, fields in install.CUSTOM_FIELDS.items()
		for field in fields
		if field["fieldtype"] not in frappe.model.no_value_fields
	]


def _prefixed_fields() -> list[str]:
	return frappe.get_all(
		"Custom Field", filters={"fieldname": ["like", f"{install.PREFIX}%"]}, pluck="name", order_by="name"
	)


def _meta_fields() -> list[str]:
	"""The fields of the app the stock DocTypes it extends load with; clearing the cache first makes the meta come
	from the database of this moment."""
	found = []
	for doctype in install.CUSTOM_FIELDS:
		frappe.clear_cache(doctype=doctype)
		found += [
			f"{doctype}-{field.fieldname}"
			for field in frappe.get_meta(doctype).fields
			if field.fieldname.startswith(install.PREFIX)
		]
	return found


def _columns() -> list[str]:
	return [
		f"{doctype}-{fieldname}"
		for doctype, fieldname in install.owned_fields()
		if frappe.db.has_column(doctype, fieldname)
	]


def _field_property_setters() -> list[str]:
	return frappe.get_all(
		"Property Setter",
		filters={"field_name": ["like", f"{install.PREFIX}%"]},
		pluck="name",
		order_by="name",
	)


def _example_property_setter() -> list[str]:
	doctype, fieldname = install.owned_fields()[0]
	return [f"{doctype}-{fieldname}-hidden"]


def _trace(doctype: str, fieldname: str) -> Kind:
	"""The records of a stock DocType that name a DocType of the app, as the DocTypes they name."""
	return Kind(
		f"{doctype} records of the app's DocTypes",
		lambda: sorted(
			set(frappe.get_all(doctype, filters={fieldname: ["in", install.DOCTYPES]}, pluck=fieldname))
		),
		lambda: EXAMPLE_TRACES[doctype],
		used=True,
	)


def _singles() -> list[str]:
	return [
		f"{doctype} {fieldname}"
		for doctype in install.SINGLES
		for fieldname in sorted(frappe.db.get_singles_dict(doctype))
	]


def _passwords() -> list[str]:
	auth = Table("__Auth")
	rows = (
		frappe.qb.from_(auth)
		.select(auth.doctype, auth.fieldname)
		.where(auth.doctype.isin(install.DOCTYPES))
		.run()
	)
	return sorted(f"{doctype} {fieldname}" for doctype, fieldname in rows)


def found_user_settings() -> list[str]:
	"""The users' settings under a key of the app, in the table and in the cache that Frappe writes back to it."""
	keys = install.user_settings_keys()
	table = Table("__UserSettings")
	rows = frappe.qb.from_(table).select(table.doctype, table.user).where(table.doctype.isin(keys)).run()
	cached = [
		key
		for key in (frappe.safe_decode(raw) for raw in frappe.cache.hkeys("_user_settings"))
		if key.split("::")[0] in keys
	]
	return sorted({f"table {doctype}::{user}" for doctype, user in rows} | {f"cache {key}" for key in cached})


def _series(prefix: str) -> Callable[[], list[str]]:
	"""The counters of a naming series in the table Series, by the fixed start of the series."""

	def found() -> list[str]:
		series = frappe.qb.DocType("Series")
		return (
			frappe.qb.from_(series).select(series.name).where(series.name.like(f"{prefix}%")).run(pluck=True)
		)

	return found


def _settings_tabs() -> list[str]:
	"""The tabs of the form of a connection, by the name of their field."""
	return frappe.get_all(
		"DocField", filters={"parent": install.CONNECTION, "fieldtype": "Tab Break"}, pluck="fieldname"
	)


def _sidebar_items() -> list[str]:
	"""Where the items of the sidebar of the app lead. They are rows of a child table, so they name no module."""
	items = frappe.get_all(
		"Sidebar Item",
		filters={"parenttype": "Sidebar", "parent": install.SIDEBAR},
		fields=["link_type", "link_to"],
	)
	return [f"{item.link_type} {item.link_to}" for item in items]


def _roles() -> list[str]:
	return frappe.get_all("Role", filters={"name": ["like", f"%{install.APP}%"]}, pluck="name")


def _scheduled_jobs() -> list[str]:
	return sorted(
		f"{job.method} {job.cron_format or job.frequency}"
		for job in frappe.get_all(
			"Scheduled Job Type",
			filters={"method": ["like", f"{install.APP}.%"]},
			fields=["method", "frequency", "cron_format"],
		)
	)


def _expected_scheduled_jobs() -> list[str]:
	"""One Scheduled Job Type per entry of the app's scheduler_events, as sync_jobs makes them: a cron entry with its
	expression, any other with its event as the frequency (scheduled_job_type.py at v16.61.0)."""
	expected = []
	for event, entries in hooks.scheduler_events.items():
		if event == "cron":
			expected += [f"{method} {cron}" for cron, methods in entries.items() for method in methods]
		else:
			expected += [f"{method} {event.replace('_', ' ').title()}" for method in entries]
	return sorted(expected)


def _has_dock() -> bool:
	# Dock arrived during Frappe 16, so a site of an earlier minor version has none.
	return bool(frappe.db.exists("DocType", "Dock"))


def _docks() -> list[str]:
	return frappe.get_all("Dock", filters={"app": install.APP}, pluck="name") if _has_dock() else []


def _dock_rows() -> list[str]:
	"""The docks that hold an entry opening the sidebar of the app, the app's own and those of users."""
	if not _has_dock():
		return []
	return frappe.get_all(
		"Dock Item",
		filters={"parenttype": "Dock", "link_type": "Sidebar", "link_to": install.SIDEBAR},
		pluck="parent",
		order_by="parent",
	)


def _expected_docks() -> list[str]:
	return [install.APP] if _has_dock() else []


KINDS = (
	Kind("installed app", _installed_app, lambda: [install.APP], exact=True),
	Kind("Module Def", _module_defs, lambda: [install.MODULE], exact=True),
	Kind("DocTypes of the module", _doctypes, lambda: list(install.DOCTYPES), exact=True),
	Kind(
		"tables of the DocTypes",
		_tables,
		lambda: [doctype for doctype in install.DOCTYPES if doctype not in install.SINGLES],
		exact=True,
	),
	Kind("records that name the module", _module_records, _expected_module_records),
	Kind(
		"tabs of the form of a connection",
		_settings_tabs,
		lambda: ["tab_connection", "tab_timesheets", "tab_master_data_sync"],
		exact=True,
	),
	Kind(
		"items of the sidebar",
		_sidebar_items,
		lambda: ["Page stempelwerk-dashboard", f"Page {install.PAGE}", f"DocType {install.CONNECTION}"],
		exact=True,
	),
	Kind("registered custom fields", install.remaining, _registered_names, exact=True),
	Kind("custom fields under the prefix", _prefixed_fields, _registered_names, exact=True),
	Kind("fields of the app in the meta of stock DocTypes", _meta_fields, _registered_names, exact=True),
	# Frappe keeps the column of a deleted custom field, and with it the Kimai ids in the Timesheets; the check after
	# the removal asserts this, so that a change of that behaviour shows.
	Kind("columns of the registered fields", _columns, _registered_columns, exact=True, kept=True),
	Kind(
		"Property Setters of the fields of the app",
		_field_property_setters,
		_example_property_setter,
		used=True,
	),
	*(_trace(doctype, fieldname) for doctype, fieldname in install.TRACES),
	Kind(
		"values of the single DocTypes",
		_singles,
		lambda: [f"{install.SETTINGS} kimai_url", f"{install.SETTINGS} fetch_interval"],
		used=True,
	),
	Kind(
		"encrypted passwords", _passwords, lambda: [f"{install.CONNECTION} api_token"], exact=True, used=True
	),
	Kind(
		"user settings",
		found_user_settings,
		lambda: [
			f"table {key}::Administrator" for key in (install.MAPPING, install.PAGE, install.DASHBOARD_PAGE)
		],
		used=True,
	),
	Kind(
		"counters of the fetch log's naming series",
		_series(install.FETCH_LOG_SERIES),
		lambda: [f"{install.FETCH_LOG_SERIES}{now_datetime():%Y}-"],
		used=True,
	),
	# The app brings no role: its workspace and its page are for roles of ERPNext (api_contract.PAGE_ROLES).
	Kind("roles", _roles, lambda: [], exact=True),
	Kind("Scheduled Job Types", _scheduled_jobs, _expected_scheduled_jobs, exact=True),
	Kind("Dock of the app", _docks, _expected_docks, exact=True),
	Kind("Dock entries that open the sidebar", _dock_rows, _expected_docks),
)


def _missing(kind: Kind) -> list[str]:
	found = kind.found()
	expected = kind.expected()
	if kind.exact:
		return (
			[]
			if sorted(found) == sorted(expected)
			else [f"found {sorted(found)}, expected {sorted(expected)}"]
		)
	return [item for item in expected if item not in found]


def assert_present(kinds=KINDS):
	"""Every kind is on the site as an installed app has it. The tests of the app call this with the kinds an
	installed app has without being used, to show that no test took one of them off the site for good."""
	for kind in kinds:
		missing = _missing(kind)
		assert not missing, (kind.name, missing)


def installed_kinds() -> tuple[Kind, ...]:
	return tuple(kind for kind in KINDS if not kind.used)


def make_examples():
	"""Make one invented example of each kind that only exists once someone used the app, as a user would, and
	commit them, so that the real removal has them to remove and the check after it proves it did."""
	traces = {doctype for doctype, _ in install.TRACES}
	assert set(EXAMPLE_TRACES) == traces, (
		"an example per DocType in install.TRACES",
		set(EXAMPLE_TRACES),
		traces,
	)

	from frappe.custom.doctype.custom_field.custom_field import create_custom_field
	from frappe.custom.doctype.property_setter.property_setter import make_property_setter
	from frappe.model.utils.user_settings import sync_user_settings, update_user_settings
	from frappe.permissions import setup_custom_perms
	from frappe.share import add_docshare

	from stempelwerk.kimai.fetch_result import FetchResult
	from stempelwerk.stempelwerk.doctype.kimai_fetch_log import kimai_fetch_log
	from stempelwerk.stempelwerk.doctype.kimai_sync_log import kimai_sync_log
	from stempelwerk.sync.result import CREATED, Outcome, Result

	frappe.set_user("Administrator")

	# A connection with an address and a token, which stands in __Auth, and the values of the settings of 0.3.0, which
	# the migration leaves in Singles; at the removal, the copy Frappe keeps when it deletes the single document.
	company = site_data.company()
	site_data.connection(
		company,
		enabled=0,
		kimai_url="https://kimai.example.com",
		api_token="invented-token-of-the-removal-check",
		fetch_interval="Hourly",
	)
	for name, value in (("kimai_url", "https://kimai.example.com"), ("fetch_interval", "Hourly")):
		frappe.db.set_single_value(install.SETTINGS, name, value)

	# A mapping that is changed, commented on, shared and customized.
	mapping = frappe.get_doc(
		{
			"doctype": install.MAPPING,
			"company": company,
			"kind": "Customer",
			"kimai_id": EXAMPLE_KIMAI_ID,
			"kimai_name": "Invented Customer",
			"target": site_data.customer(EXAMPLE_CUSTOMER),
		}
	).insert(ignore_permissions=True)
	mapping.kimai_name = "Invented Customer, renamed"
	mapping.save(ignore_permissions=True)
	mapping.add_comment("Comment", "An invented remark.")
	add_docshare(install.MAPPING, mapping.name, everyone=1, flags={"ignore_share_permission": True})
	make_property_setter(install.MAPPING, "kimai_name", "bold", "1", "Check")
	create_custom_field(
		install.MAPPING,
		{
			"fieldname": EXAMPLE_FIELD,
			"label": "Invented Note",
			"fieldtype": "Data",
			"insert_after": "kimai_name",
		},
	)
	setup_custom_perms(install.MAPPING)

	# A registered field hidden in Customize Form, which keeps no module on the Property Setter.
	doctype, fieldname = install.owned_fields()[0]
	make_property_setter(doctype, fieldname, "hidden", "1", "Check")

	# A fetch log record that someone deleted, which leaves a copy and a counter.
	moment = datetime.now(UTC)
	log = kimai_fetch_log.store(FetchResult(started=moment, finished=moment), company)
	frappe.delete_doc(install.FETCH_LOG, log, ignore_permissions=True)

	# A note of the master data sync that was deleted as a document, which leaves a copy with the name of its record.
	note = frappe.get_doc(
		{"doctype": install.SYNC_ITEM, "company": company, "kind": "Customer", "record": EXAMPLE_CUSTOMER}
	)
	note.insert(ignore_permissions=True)
	frappe.delete_doc(install.SYNC_ITEM, note.name, ignore_permissions=True)

	# A record of the sync log that someone deleted, which leaves a copy with the names of the records of its run.
	sync_log = kimai_sync_log.store(
		Result(outcomes=(Outcome("Customer", EXAMPLE_CUSTOMER, CREATED),), started=moment, finished=moment),
		company,
	)
	frappe.delete_doc(install.SYNC_LOG, sync_log, ignore_permissions=True)

	# What the list of a DocType and a page save for their user, written from the cache to the table as Frappe does.
	update_user_settings(install.MAPPING, {"invented": 1})
	update_user_settings(install.PAGE, {"invented": 1})
	update_user_settings(install.DASHBOARD_PAGE, {"invented": 1})
	sync_user_settings()

	# The removal runs in another process, so the examples must be in the database before it starts.
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the next step of the job reads these rows


def check_the_site_with_the_app():
	"""After the tests and before `bench uninstall-app`: with an example of each used kind made, every kind is on
	the site."""
	make_examples()
	assert_present()


def check_the_site_without_the_app():
	"""After `bench --site <site> uninstall-app stempelwerk --yes --no-backup`: no kind is left but the one kept on
	purpose, which is still there, and the stock DocTypes the app extended load without its fields."""
	for kind in KINDS:
		if kind.kept:
			missing = _missing(kind)
			assert not missing, (kind.name, "kept on purpose, but missing", missing)
		else:
			left = kind.found()
			assert not left, (kind.name, left)


STEPS = {
	"check_the_site_with_the_app": check_the_site_with_the_app,
	"check_the_site_without_the_app": check_the_site_without_the_app,
}


def main(site: str, step: str):
	frappe.init(site)
	frappe.connect()
	try:
		STEPS[step]()
	finally:
		frappe.destroy()


if __name__ == "__main__":
	main(*sys.argv[1:])
