"""The open entries of the site, read from the Timesheets Stempelwerk keeps, and handed to the pure preview.

The overview, the entries of a customer and the preview all come from one reader, `_read`, so the page and the
invoice draft see the same entries. The reader only selects rows; every decision about them is made in the pure
module stempelwerk.billing.open_entries. Frappe is imported inside each function, so the pure modules of the
package stay importable without a bench.

Which entries are open, with the ERPNext source at v16.61.0 as evidence:

- A Timesheet with a Kimai id that is not cancelled (docstatus 0 or 1): the fetch keeps every open Kimai entry as
  one draft Timesheet with one time log (stempelwerk.kimai.fetch).
- Its time log is on no Sales Invoice that is a draft or submitted. An invoice links time logs in its child table
  Sales Invoice Timesheet by `time_sheet` and `timesheet_detail` (sales_invoice_timesheet.json). The time log's own
  `sales_invoice` is set only when the invoice is submitted and cleared again when it is cancelled
  (sales_invoice.py:596 in on_submit and :697 in before_cancel, both through update_time_sheet and
  update_time_sheet_detail, :940-990), so a draft invoice is found through its child table alone.
- Its from_time falls into the period, as a date in the site's zone: Frappe keeps a Datetime as the naive
  wall-clock time of the site's zone, so the query bounds of open_entries.period_bounds select exactly what
  Period.contains accepts.

Access: the methods of stempelwerk.api check the roles of the page and the right to read Timesheets before they call
here; the reader then reads every open entry of the site, since a bill that leaves out entries a user may not see
would be wrong for everyone. Callers of stempelwerk.operations answer for who they run as.
"""

from zoneinfo import ZoneInfo

from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import Overview, Period, Preview, build_overview, build_preview
from stempelwerk.billing.rounding import RoundingRule

SETTINGS = "Stempelwerk Settings"
# How many Timesheet names a refusal lists; the rest are counted, so the message stays readable.
NAMED = 10


def overview(period: Period, rule: RoundingRule, grouping: Grouping) -> Overview:
	"""build_overview over every open entry of the period."""
	from stempelwerk.billing.open_entries import by_customer

	reading, unit, zone = _read(period)
	customers, unassigned = by_customer(reading.entries)
	digits, method = pricing()
	return build_overview(
		customers,
		unassigned,
		rule=rule,
		grouping=grouping,
		unit=unit,
		zone=zone,
		quantity_digits=digits,
		method=method,
	)


def entries(customer: str, period: Period, rule: RoundingRule) -> Preview:
	"""build_preview over the open entries of one customer in the period, laid out one line per entry; the page
	shows its entries and left-out entries, not its lines."""
	return _preview(customer, period, rule, Grouping("entry"))


def preview(customer: str, period: Period, rule: RoundingRule, grouping: Grouping) -> Preview:
	"""build_preview over the open entries of one customer in the period: the invoice create_draft would create."""
	return _preview(customer, period, rule, grouping)


def _preview(customer: str, period: Period, rule: RoundingRule, grouping: Grouping) -> Preview:
	import frappe
	from frappe import _

	from stempelwerk.billing.open_entries import of_customer

	if not frappe.db.exists("Customer", customer):
		frappe.throw(_("The customer {0} does not exist.").format(customer), frappe.DoesNotExistError)
	reading, unit, zone = _read(period, customer)
	digits, method = pricing()
	return build_preview(
		of_customer(reading.entries, customer),
		rule=rule,
		grouping=grouping,
		unit=unit,
		zone=zone,
		quantity_digits=digits,
		method=method,
	)


def pricing() -> tuple[int, str | None]:
	"""The precision ERPNext stores a Sales Invoice item's quantity with on this site, and the site's rounding
	method: what the lines are priced with, so the preview equals the draft. The precision is the one
	`item.precision("qty")` gives in calculate_item_values (erpnext/controllers/taxes_and_totals.py:271 at v16.61.0),
	found the same way (get_field_precision, frappe/model/meta.py:939, with a Property Setter of the site applied
	through the meta); the method is the one frappe.utils.data.rounded reads (:1246)."""
	import frappe
	from frappe.model.meta import get_field_precision

	field = frappe.get_meta("Sales Invoice Item").get_field("qty")
	return get_field_precision(field), frappe.get_system_settings("rounding_method") or None


def _read(period: Period, customer: str | None = None):
	"""The open entries of the period, of one customer's Timesheets when given, with the unit of the currency and
	the site's zone. Refuses when a Timesheet among them cannot be read with certainty: an answer without it would
	look complete, and a draft made from it would leave work out unnoticed (fail closed)."""
	import frappe
	from frappe import _
	from frappe.utils import get_system_timezone

	from stempelwerk.billing.open_entries import read_entries

	settings = frappe.get_cached_doc(SETTINGS)
	if not settings.default_item or not settings.company:
		frappe.throw(
			_("Set the company and the default item in the Stempelwerk Settings before billing."),
			title=_("Settings incomplete"),
		)
	zone = ZoneInfo(get_system_timezone())
	rows = _rows(period, customer)
	reading = read_entries(rows, _invoiced(rows), period=period, zone=zone, item=settings.default_item)
	if reading.unreadable:
		named = ", ".join(reading.unreadable[:NAMED])
		if len(reading.unreadable) > NAMED:
			named = _("{0} and {1} more").format(named, len(reading.unreadable) - NAMED)
		frappe.throw(
			_(
				"These Timesheets from Kimai cannot be read with certainty, so nothing is billed until they are corrected or deleted: {0}"
			).format(named),
			title=_("Entries cannot be read"),
		)
	return reading, _unit(settings.company), zone


def _rows(period: Period, customer: str | None) -> list[dict]:
	"""The Timesheets with a Kimai id that are not cancelled, joined with their time logs in the period and the
	project's own name."""
	import frappe

	from stempelwerk.billing.open_entries import period_bounds
	from stempelwerk.timesheet_fields import EXCLUSION_REASON, KIMAI_ID, MISSING_PART, REFERENCES, STATE

	start, end = period_bounds(period)
	timesheet = frappe.qb.DocType("Timesheet")
	log = frappe.qb.DocType("Timesheet Detail")
	project = frappe.qb.DocType("Project")
	query = (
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
		.where(timesheet[KIMAI_ID].isnotnull())
		.where(timesheet[KIMAI_ID] != "")
		.where(timesheet.docstatus < 2)
		.where(log.from_time >= start)
		.where(log.from_time < end)
	)
	if customer is not None:
		query = query.where(timesheet.customer == customer)
	return query.run(as_dict=True)


def _invoiced(rows: list[dict]) -> list[dict]:
	"""The rows of the Timesheet tables of every draft or submitted Sales Invoice that name one of these Timesheets.
	A cancelled invoice keeps its table, but its time logs are open again."""
	import frappe

	names = sorted({row["name"] for row in rows})
	if not names:
		return []
	line = frappe.qb.DocType("Sales Invoice Timesheet")
	invoice = frappe.qb.DocType("Sales Invoice")
	return (
		frappe.qb.from_(line)
		.join(invoice)
		.on(invoice.name == line.parent)
		.select(line.time_sheet, line.timesheet_detail)
		.where(line.parenttype == "Sales Invoice")
		.where(invoice.docstatus < 2)
		.where(line.time_sheet.isin(names))
		.run(as_dict=True)
	)


def _unit(company: str):
	"""The smallest amount of the company's currency: the site's currency precision when one is set, else the
	precision of the currency's number format, else of the site's, which is what Frappe rounds a Currency field to
	(fmt_money and get_currency_precision in frappe/utils/data.py at v16.61.0)."""
	import frappe
	from frappe.utils.data import NumberFormat, get_currency_precision, get_number_format

	from stempelwerk.billing.open_entries import unit_of

	precision = get_currency_precision()
	if precision is None:
		currency = frappe.get_cached_value("Company", company, "default_currency")
		number_format = frappe.db.get_value("Currency", currency, "number_format") if currency else None
		precision = (
			NumberFormat.from_string(number_format) if number_format else get_number_format()
		).precision
	return unit_of(precision)
