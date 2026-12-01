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
