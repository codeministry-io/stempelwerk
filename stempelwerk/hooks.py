app_name = "stempelwerk"
app_title = "Stempelwerk"
# A neutral publisher: the repository is public, so no person, company or address appears here.
app_publisher = "Stempelwerk contributors"
app_description = "Keeps time tracked in Kimai in ERPNext: finished Kimai time entries become Timesheets"
# No app_email on purpose: Frappe 16 reads it only to fill the header of a translation catalog and falls back to
# None there; installing and removing the app never look at it.
app_license = "AGPL-3.0-or-later"

# Timesheets, Projects, Activity Types and Customers are ERPNext DocTypes, so the app cannot run without it.
required_apps = ["frappe/erpnext"]

# The sprite of the module icon: the desk inserts it into every page and draws the icon `stempelwerk` that the
# workspace, the sidebar and the entry on the rail name (dock/stempelwerk) from it.
app_include_icons = ["/assets/stempelwerk/icons/module-icons.svg"]

# What the app adds to stock DocTypes is created on install, brought up to date on every migrate and removed on
# uninstall, all in one module.
after_install = "stempelwerk.install.after_install"
after_migrate = "stempelwerk.install.after_migrate"
after_uninstall = "stempelwerk.install.after_uninstall"

# One entry at the shortest fetch interval; the method itself decides from the settings whether a fetch is due, so
# changing the interval needs no migrate. Frappe turns the entry into a Scheduled Job Type on install and migrate
# (sync_jobs in frappe/core/doctype/scheduled_job_type/scheduled_job_type.py at v16.61.0).
#
# The master data sync runs in the same cadence: its entry works off what the saves noted and a run did not get
# to, or could not send because Kimai did not answer (stempelwerk.sync.run.scheduled). It does nothing while every
# kind is switched off or nothing is noted.
scheduler_events = {
	"cron": {"*/15 * * * *": ["stempelwerk.kimai.fetch.scheduled", "stempelwerk.sync.run.scheduled"]}
}

# What a job of the app writes down is in the language of the site, whoever started it.
before_job = ["stempelwerk.jobs.before_job"]

# The export mark in Kimai follows the Timesheet: the fetch sets it once the Timesheet is stored
# (stempelwerk.kimai.export), and deleting the Timesheet takes it back or is refused (stempelwerk.timesheet_events).
#
# The master data sync follows Customer, Project and Activity Type: saving or renaming one notes it for Kimai
# when its kind is switched on in the settings, deleting one that has a mapping removes the mapping and notes the
# record of Kimai to be hidden, and each does nothing when the kind is not switched on (stempelwerk.sync.hooks). No
# hook calls Kimai.
#
# Kimai Mapping is deliberately not in `ignore_links_on_delete`: the hook removes the rows of a deleted record
# itself, before Frappe looks for links (stempelwerk.sync.hooks.on_trash), and while the kind of a record is
# switched off its row keeps the delete from leaving a row without a target, as it did before the sync.
_SYNC_EVENTS = {
	"on_update": "stempelwerk.sync.hooks.on_update",
	"after_rename": "stempelwerk.sync.hooks.after_rename",
	"on_trash": "stempelwerk.sync.hooks.on_trash",
}
_CONNECTION = "stempelwerk.stempelwerk.doctype.kimai_connection.kimai_connection"
# The release for Kimai in the lists and forms of the three kinds of master data. Frappe adds these scripts to the ones
# of ERPNext (frappe/desk/form/meta.py at v16.61.0); release.js comes first, the others use it.
_RELEASE = "public/js/release/release.js"
_RELEASE_LIST = [_RELEASE, "public/js/release/list.js"]
_RELEASE_FORM = [_RELEASE, "public/js/release/record.js"]
doctype_list_js = {"Customer": _RELEASE_LIST, "Project": _RELEASE_LIST, "Activity Type": _RELEASE_LIST}
doctype_js = {"Customer": _RELEASE_FORM, "Project": _RELEASE_FORM, "Activity Type": _RELEASE_FORM}

# A migration that failed is not skipped: the app would go on without the keys of its own rows.
never_skip_patches = ["stempelwerk.patches.v0_4.connections"]

doc_events = {
	"Company": {
		"before_rename": f"{_CONNECTION}.company_merging",
		"after_rename": f"{_CONNECTION}.company_renamed",
	},
	# What the app keeps on a Timesheet is taken from the app alone, on each way Frappe writes a document.
	"Timesheet": {
		"before_validate": "stempelwerk.timesheet_events.keep_own_fields",
		"before_update_after_submit": "stempelwerk.timesheet_events.keep_own_fields",
		"before_cancel": "stempelwerk.timesheet_events.keep_own_fields",
		"on_trash": "stempelwerk.timesheet_events.on_trash",
	},
	# A customer that is restricted to other companies loses its release for the rest before the save is noted.
	"Customer": {
		**_SYNC_EVENTS,
		"on_update": ["stempelwerk.sync.release.restricted", "stempelwerk.sync.hooks.on_update"],
	},
	# A project that went to another company loses its release before the save is noted.
	"Project": {
		**_SYNC_EVENTS,
		"on_update": ["stempelwerk.sync.release.moved", "stempelwerk.sync.hooks.on_update"],
	},
	"Activity Type": _SYNC_EVENTS,
	# An order never goes to Kimai; its number and its date go with the projects linked to it, once it is submitted. A
	# draft and a cancelled one count as none, so neither a save nor a delete of one changes anything.
	"Sales Order": {
		"on_submit": "stempelwerk.sync.hooks.order_changed",
		"on_update_after_submit": "stempelwerk.sync.hooks.order_changed",
		"on_cancel": "stempelwerk.sync.hooks.order_changed",
	},
	# An employee never goes to Kimai; only the open drafts follow one who went to another company.
	"Employee": {"on_update": "stempelwerk.mapping.site.employee_moved"},
}

# The documents of a connection are judged by the company they are stored with, whatever a request names.
has_permission = {
	"Kimai Connection": "stempelwerk.companies.has_permission",
	"Kimai Mapping": "stempelwerk.companies.has_permission",
	"Kimai Fetch Log": "stempelwerk.companies.has_permission",
	"Kimai Sync Log": "stempelwerk.companies.has_permission",
	"Kimai Sync Item": "stempelwerk.companies.has_permission",
	"Stempelwerk Release": "stempelwerk.companies.has_permission",
}
# ERPNext's deletion of all transactions of a company takes every DocType with a link to it and deletes the rows by SQL,
# past `on_trash` (get_doctypes_to_be_ignored in
# erpnext/setup/doctype/transaction_deletion_record/transaction_deletion_record.py at v16.64.1). A connection, its
# mappings and releases are settings and no transactions.
company_data_to_be_ignored = [
	"Kimai Connection",
	"Kimai Mapping",
	"Kimai Fetch Log",
	"Kimai Sync Log",
	"Kimai Sync Item",
	"Stempelwerk Release",
]

permission_query_conditions = {
	"Kimai Connection": "stempelwerk.companies.query_conditions",
	"Kimai Mapping": "stempelwerk.companies.query_conditions",
	"Kimai Fetch Log": "stempelwerk.companies.query_conditions",
	"Kimai Sync Log": "stempelwerk.companies.query_conditions",
	"Kimai Sync Item": "stempelwerk.companies.query_conditions",
	"Stempelwerk Release": "stempelwerk.companies.query_conditions",
}

# `bench run-tests --app stempelwerk` runs the before_tests hooks of this app alone, not those of ERPNext
# (_run_before_test_hooks in frappe/testing/environment.py at v16.61.0), and a fresh test site has no Company. The
# hook makes the records the tests stand on once per run and keeps them; it is a dotted path that only the test
# runner resolves, so the app itself never imports its tests.
before_tests = ["stempelwerk.tests.site_data.before_tests"]
