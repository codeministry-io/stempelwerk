"""The activity report of a Sales Invoice draft on the site: read back from its Timesheets, shown by the Print Format
"Activity Report", made into a PDF and attached to the draft privately.

Where the data comes from: the invoice's own Timesheet table names the billed Timesheets; each is read with the
reader the preview uses (stempelwerk.billing.open_entries.read_entry: the recorded seconds from its stored Kimai
references, person, project, activity and description), billed with the rule the draft kept on the invoice
(stempelwerk.invoice_fields) and built into the report by the pure build_report. That survives as long as the draft:
a Timesheet on an invoice is submitted and no longer changed by a fetch, and the rule is stored with the invoice.

What Frappe does, from its source at v16.61.0:

- The Print Format ships as <module>/print_format/activity_report/activity_report.json, imported on install and
  migrate (frappe/model/sync.py:27, IMPORTABLE_DOCTYPES) and deleted with the module on uninstall
  (_delete_linked_documents, frappe/installer.py:535). Its template is the html file beside it, which
  get_print_format reads for a standard format of an app module (frappe/www/printview.py:679-695).
- The template is rendered in Frappe's sandboxed Jinja environment (frappe/utils/jinja.py:52-66), which knows only
  the safe globals and the functions an app names under the hook `jinja` (get_jinja_hooks, :234-264); this module's
  stempelwerk_activity_report is that one function. The environment does not escape, so the template does.
- The PDF comes from frappe.utils.pdf.get_pdf (frappe/utils/pdf.py:110-160), which runs wkhtmltopdf through pdfkit
  with JavaScript and local file access off. frappe.get_print would choose the engine from the format and Print
  Settings (resolve_pdf_generator, frappe/utils/print_utils.py:39-65; "chrome" needs a downloaded browser) and
  wrap the format in printview.html, which links the print stylesheet by URL (include_style,
  frappe/utils/jinja_globals.py:132-144). The report renders the format alone (get_rendered_template,
  printview.py:226) and hands get_pdf a complete page with its own styles, so no network is needed at all.
  frappe.attach_print saves no File (print_utils.py:247), so the File is made here.
- get_rendered_template checks the user's right to print or read the invoice (validate_print_permission,
  printview.py:599-613) and refuses a draft when Print Settings forbid printing drafts (:244-246; allowed by
  default, print_settings.json:87).
- A private File is readable by its owner, by whom it is shared with, and by whoever may read the document it is
  attached to (File.has_permission, frappe/core/doctype/file/file.py:1116-1153).
"""

PRINT_FORMAT = "Activity Report"
DOCTYPE = "Sales Invoice"


def stempelwerk_activity_report(invoice: str) -> dict | None:
	"""The view of the activity report of the Sales Invoice named `invoice`, for the print format; None for an invoice
	that Stempelwerk did not create. Named in the hook `jinja`, so a template can call it; it therefore reads the
	invoice by its name from the database, never from a value a template hands over, and only for a user who may
	read or print the invoice."""
	import frappe

	if not frappe.flags.ignore_print_permissions and not (
		frappe.has_permission(DOCTYPE, "read", invoice) or frappe.has_permission(DOCTYPE, "print", invoice)
	):
		raise frappe.PermissionError(invoice)
	return view_of(invoice)


def view_of(invoice: str) -> dict | None:
	import frappe
	from frappe.utils import formatdate, getdate

	from stempelwerk.billing.report import report_view

	report = invoice_report(invoice)
	if report is None:
		return None
	first, last = frappe.db.get_value(DOCTYPE, invoice, ["from_date", "to_date"])
	return report_view(
		report,
		first=getdate(first or report.first_date),
		last=getdate(last or report.last_date),
		invoice_hours=_invoice_hours(invoice),
		format_date=formatdate,
		format_hours=hours_text,
	)


def hours_text(value) -> str:
	"""Hours in the site's number format, with the places hours_places gives them."""
	from frappe.utils import fmt_money

	from stempelwerk.billing.report import hours_places

	return fmt_money(value, precision=hours_places(value))


def _invoice_hours(invoice: str):
	from decimal import Decimal

	import frappe

	return sum(
		(
			Decimal(str(qty))
			for qty in frappe.get_all(
				"Sales Invoice Item", filters={"parent": invoice, "parenttype": DOCTYPE}, pluck="qty"
			)
		),
		Decimal(0),
	)


def invoice_report(invoice: str):
	"""The activity report of the invoice, rebuilt from the Timesheets in its table and the rule it keeps; None
	without a rule. Raises UnreadableEntry for a Timesheet that cannot be read with certainty and ValueError for an
	invoice without Timesheets: no report is ever computed loosely."""
	from zoneinfo import ZoneInfo

	import frappe
	from frappe.utils import get_system_timezone

	from stempelwerk.billing.open_entries import read_entry
	from stempelwerk.billing.preview import billed_entries
	from stempelwerk.billing.report import build_report
	from stempelwerk.invoice_fields import ROUNDING_RULE, read_rule

	rule = read_rule(frappe.db.get_value(DOCTYPE, invoice, ROUNDING_RULE))
	if rule is None:
		return None
	names = frappe.get_all(
		"Sales Invoice Timesheet",
		filters={"parent": invoice, "parenttype": DOCTYPE},
		pluck="time_sheet",
		order_by="idx asc",
	)
	zone = ZoneInfo(get_system_timezone())
	item = frappe.get_cached_doc("Stempelwerk Settings").default_item or "-"
	entries = [read_entry(row, zone=zone, item=item).entry for row in _rows(names)]
	if len(entries) != len(names):
		raise ValueError(
			f"the invoice {invoice} names Timesheets that are not stored as Stempelwerk keeps them"
		)
	return build_report(billed_entries(entries, rule), zone)


def _rows(names: list[str]) -> list[dict]:
	"""The Timesheets with their time logs and the project's own name, in the columns read_entry takes; the same
	selection as stempelwerk.billing.site, by name instead of by period."""
	import frappe

	from stempelwerk.timesheet_fields import EXCLUSION_REASON, KIMAI_ID, MISSING_PART, REFERENCES, STATE

	if not names:
		return []
	timesheet = frappe.qb.DocType("Timesheet")
	log = frappe.qb.DocType("Timesheet Detail")
	project = frappe.qb.DocType("Project")
	return (
		frappe.qb.from_(timesheet)
		.join(log)
		.on(
			(log.parent == timesheet.name)
			& (log.parenttype == "Timesheet")
			& (log.parentfield == "time_logs")
		)
		.left_join(project)
		.on(project.name == log.project)
		.select(
			timesheet.name,
			log.name.as_("log"),
			timesheet.customer,
			timesheet.employee,
			timesheet.employee_name,
			timesheet[STATE].as_("state"),
			timesheet[MISSING_PART].as_("missing_part"),
			timesheet[EXCLUSION_REASON].as_("exclusion_reason"),
			timesheet[REFERENCES].as_("references"),
			log.from_time,
			log.billing_rate,
			log.project,
			project.project_name,
			log.activity_type,
			log.description,
			log.sales_invoice,
		)
		.where(timesheet.name.isin(sorted(set(names))))
		.where(timesheet[KIMAI_ID].isnotnull())
		.where(timesheet[KIMAI_ID] != "")
		.orderby(timesheet.name)
		.run(as_dict=True)
	)


def keep_rule(invoice: str, rule) -> None:
	"""Keep the draft's rounding rule on the invoice, without touching its modified time: it is part of creating it."""
	import frappe

	from stempelwerk.invoice_fields import ROUNDING_RULE

	frappe.db.set_value(DOCTYPE, invoice, ROUNDING_RULE, rule.value, update_modified=False)


def render_pdf(invoice: str) -> bytes:
	"""The PDF of the print format for the invoice, with the user's right to print it and without a letter head: the
	report is an attachment of the invoice, which carries the letter head, and a letter head's images would need the
	network."""
	import frappe
	from frappe.utils.pdf import get_pdf
	from frappe.www.printview import get_rendered_template

	# A fresh copy: rendering runs before_print and converts markdown on the document it is given.
	doc = frappe.get_doc(DOCTYPE, invoice)
	body = get_rendered_template(
		doc, print_format=frappe.get_doc("Print Format", PRINT_FORMAT), no_letterhead=1
	)
	page = f'<!DOCTYPE html><html><head><meta charset="utf-8"></head><body>{body}</body></html>'
	return get_pdf(page, options={"page-size": "A4"})


def attach_pdf(invoice: str, content: bytes) -> str:
	"""Attach the PDF to the invoice as a private File, remember the File's name on the invoice as the app's report
	and answer its URL. The name is written without touching the modified time, on a draft as on a submitted
	invoice: it is bookkeeping of the app, in a hidden field no person edits (stempelwerk.invoice_fields)."""
	import frappe
	from frappe import _

	from stempelwerk.invoice_fields import REPORT_FILE

	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"{_('Activity Report')} {invoice}.pdf",
			"attached_to_doctype": DOCTYPE,
			"attached_to_name": invoice,
			"is_private": 1,
			"content": content,
		}
	)
	# The app's own bookkeeping: the user's right to create the invoice was checked before it was made, and the File
	# is readable only by those who may read the invoice.
	file.insert(ignore_permissions=True)
	frappe.db.set_value(DOCTYPE, invoice, REPORT_FILE, file.name, update_modified=False)
	return file.file_url
