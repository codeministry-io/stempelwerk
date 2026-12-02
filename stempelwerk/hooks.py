app_name = "stempelwerk"
app_title = "Stempelwerk"
# A neutral publisher: the repository is public, so no person, company or address appears here.
app_publisher = "Stempelwerk contributors"
app_description = (
	"Bills time tracked in Kimai from ERPNext: finished Kimai time entries become Timesheets "
	"and Sales Invoice drafts"
)
# No app_email on purpose: Frappe 16 reads it only to fill the header of a translation catalog and falls back to
# None there; installing and removing the app never look at it.
app_license = "AGPL-3.0-or-later"

# Timesheets, Sales Invoices, Items and Customers are ERPNext DocTypes, so the app cannot run without it.
required_apps = ["frappe/erpnext"]

# The sprite of the module icon: the desk inserts it into every page and draws the icon `stempelwerk` that the
# workspace, the sidebar and the entry on the rail name (dock/stempelwerk) from it.
app_include_icons = ["/assets/stempelwerk/icons/module-icons.svg"]

# What the app adds to stock DocTypes is created on install, brought up to date on every migrate and removed on
# uninstall, all in one module.
after_install = "stempelwerk.install.after_install"
after_migrate = "stempelwerk.install.after_migrate"
after_uninstall = "stempelwerk.install.after_uninstall"

# A billing run names the Sales Invoice drafts it created, and a bookkeeper must still be able to delete such a
# draft. Frappe refuses to delete a document a Link points at, unless the linking DocType, or for a child table its
# parent, is listed here (get_linked_docs in frappe/model/delete_doc.py at v16.61.0).
ignore_links_on_delete = ["Billing Run", "Billing Run Customer"]

# One entry at the shortest fetch interval; the method itself decides from the settings whether a fetch is due, so
# changing the interval needs no migrate. Frappe turns the entry into a Scheduled Job Type on install and migrate
# (sync_jobs in frappe/core/doctype/scheduled_job_type/scheduled_job_type.py at v16.61.0).
# The second method of the entry closes billing runs whose worker died (stempelwerk.billing.batch.close_stale_runs):
# the page's reads are GET requests, which Frappe rolls back, so they cannot close such a run themselves.
scheduler_events = {
	"cron": {
		"*/15 * * * *": ["stempelwerk.kimai.fetch.scheduled", "stempelwerk.billing.batch.close_stale_runs"]
	}
}

# The export mark in Kimai follows the invoice: set on submit, taken back on cancel (stempelwerk.billing.export).
# On submit the activity report is made again first (stempelwerk.billing.report_submit); that hook never raises, so
# it never stands in the export's way, and neither depends on the other's success.
doc_events = {
	"Sales Invoice": {
		"on_submit": [
			"stempelwerk.billing.report_submit.on_submit",
			"stempelwerk.billing.export.on_submit",
		],
		"on_cancel": "stempelwerk.billing.export.on_cancel",
	}
}

# `bench run-tests --app stempelwerk` runs the before_tests hooks of this app alone, not those of ERPNext
# (_run_before_test_hooks in frappe/testing/environment.py at v16.61.0), and a fresh test site has no Company. The
# hook makes the records the tests stand on once per run and keeps them; it is a dotted path that only the test
# runner resolves, so the app itself never imports its tests.
before_tests = ["stempelwerk.tests.site_data.before_tests"]

# The one function the Print Format "Activity Report" calls for its data (frappe/utils/jinja.py get_jinja_hooks at
# v16.61.0 takes a path to a function under its own name).
jinja = {"methods": ["stempelwerk.billing.report_site.stempelwerk_activity_report"]}
