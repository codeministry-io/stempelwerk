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

Access: the methods of stempelwerk.api check the roles of the page and the right to read Timesheets as a DocType
before they call here. That right says nothing about a single document: a User Permission on Customer or Company
(both Link fields of Timesheet) hides other customers' or companies' Timesheets from the user everywhere in ERPNext,
and so does one on Employee, which ERPNext gives every user linked to an employee. You see what you may read: every
reader keeps in detail only the Timesheets the session user may read, learnt with one frappe.get_list over the
candidate names (_readable), which applies the user's User Permissions and the permission query conditions of the
site as the desk's list does. But nothing incomplete is billed: the open Timesheets dropped that way are counted by
the customer their record names (open_entries.count_hidden), and the count, all that is said of them, blocks that
customer (Preview.hidden), so a customer is billed only by someone who may read all of its open entries. Those of a
customer the user may not read as a Customer document are counted nowhere, since that customer is not theirs to see
or to bill. A user without any User Permission keeps every row, as before. A billing run's job runs as the person
who started or retried it, so it reads with their permissions too. Callers of stempelwerk.operations answer for who
they run as.
"""

from zoneinfo import ZoneInfo

from stempelwerk.api_contract import Currency, SelectionTotal, SetupStatus
from stempelwerk.billing.draft_plan import permitted_rows
from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import (
	Overview,
	Period,
	Preview,
	build_overview,
	build_preview,
	previous_month,
)
from stempelwerk.billing.rounding import RoundingRule

SETTINGS = "Stempelwerk Settings"
# How many Timesheet names a refusal lists; the rest are counted, so the message stays readable.
NAMED = 10


def default_period() -> Period:
	"""The period the billing page opens on: the calendar month before the site's today. frappe.utils.today is the
	date in the zone of the System Settings (frappe/utils/data.py at v16.61.0), so a browser in another zone, or with
	a wrong clock, never decides which month is billed."""
	from frappe.utils import getdate, today

	return previous_month(getdate(today()))


def overview(period: Period, rule: RoundingRule, grouping: Grouping) -> Overview:
	"""build_overview over every open entry of the period. A Timesheet that cannot be read does not stop it: the
	customer its record names is blocked and counts it, and every other customer's row is delivered; the entries and
	the preview of that customer still refuse, so nothing of it is ever billed (fail closed)."""
	from stempelwerk.billing.open_entries import sort_out

	reading, hidden, unit, zone = _read(period)
	found = sort_out(reading.entries)
	digits, method = pricing()
	return build_overview(
		found.customers,
		found.unassigned,
		rule=rule,
		grouping=grouping,
		unit=unit,
		zone=zone,
		quantity_digits=digits,
		method=method,
		excluded=found.excluded,
		conflicts=found.conflicts,
		unreadable=reading.problems,
		hidden=hidden,
	)


def entries(customer: str | None, period: Period, rule: RoundingRule) -> Preview:
	"""build_preview over the open entries of one customer in the period, laid out one line per entry; the page
	shows its entries and left-out entries, not its lines. For None, the entries without a customer: unmapped or
	excluded, so every one of them is left out and no line is billable."""
	if customer is None:
		return _without_customer(period, rule)
	return _preview(customer, period, rule, Grouping("entry"))


def _without_customer(period: Period, rule: RoundingRule) -> Preview:
	from stempelwerk.billing.open_entries import without_customer

	reading, hidden, unit, zone = _read(period)
	_refuse_unreadable([problem.timesheet for problem in reading.problems if problem.customer is None])
	digits, method = pricing()
	return build_preview(
		without_customer(reading.entries),
		rule=rule,
		grouping=Grouping("entry"),
		unit=unit,
		zone=zone,
		quantity_digits=digits,
		method=method,
		hidden=hidden.get(None, 0),
	)


def preview(customer: str, period: Period, rule: RoundingRule, grouping: Grouping) -> Preview:
	"""build_preview over the open entries of one customer in the period: the invoice create_draft would create."""
	return _preview(customer, period, rule, grouping)


def _preview(customer: str, period: Period, rule: RoundingRule, grouping: Grouping) -> Preview:
	import frappe
	from frappe import _

	from stempelwerk.billing.open_entries import for_customer

	if not frappe.db.exists("Customer", customer):
		frappe.throw(_("The customer {0} does not exist.").format(customer), frappe.DoesNotExistError)
	# The document-level right, with the user's User Permissions on Customer: the desk refuses this customer to them,
	# so the page does too, rather than answering an empty preview that looks like nothing is open.
	if not frappe.has_permission("Customer", "read", doc=customer):
		frappe.throw(
			_("You may not read the customer {0}, so its entries are not shown.").format(customer),
			frappe.PermissionError,
		)
	reading, hidden, unit, zone = _read(period, customer)
	# Every Timesheet read here names this customer: an answer without one of them would look complete, and a draft
	# made from it would leave work out unnoticed. So one that cannot be read refuses the answer, and one the user may
	# not read is counted in it and blocks the customer (Preview.hidden), shown in nothing but that count.
	_refuse_unreadable(reading.unreadable)
	digits, method = pricing()
	return build_preview(
		for_customer(reading.entries, customer),
		rule=rule,
		grouping=grouping,
		unit=unit,
		zone=zone,
		quantity_digits=digits,
		method=method,
		hidden=hidden.get(customer, 0),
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
	"""The open entries of the period, of one customer's Timesheets when given, the open Timesheets the user may
	not read counted by customer (_hidden), the unit of the currency and the site's zone. The Timesheets that cannot
	be read with certainty are in the reading; each caller decides whether they stop its answer (_refuse_unreadable)
	or are reported in it (the overview)."""
	from frappe.utils import get_system_timezone

	from stempelwerk.billing.open_entries import read_entries

	settings = _settings()
	zone = ZoneInfo(get_system_timezone())
	rows, dropped = _rows(period, customer)
	# Stempelwerk bills the one company of its settings; an entry of another company is read, shown and left out.
	reading = read_entries(
		rows,
		_invoiced(rows),
		period=period,
		zone=zone,
		item=settings.default_item,
		company=settings.company,
	)
	return reading, _hidden(dropped), _unit(settings.company), zone


def _hidden(dropped: list[dict]) -> dict[str | None, int]:
	"""The open Timesheets among the rows the user may not read, counted by the customer their record names, of the
	customers the user may read (open_entries.count_hidden). Two more queries, and only when a row was dropped."""
	from stempelwerk.billing.open_entries import count_hidden

	if not dropped:
		return {}
	customers = readable_customers({row["customer"] for row in dropped if row["customer"]})
	return count_hidden(dropped, _invoiced(dropped), (), customers)


def _settings():
	"""The settings, refused until they name what reading an entry needs: the company and the default item."""
	import frappe
	from frappe import _

	settings = frappe.get_cached_doc(SETTINGS)
	if not settings.default_item or not settings.company:
		frappe.throw(
			_("Set the company and the default item in the Stempelwerk Settings before billing."),
			title=_("Settings incomplete"),
		)
	return settings


def selection_total(timesheets: tuple[str, ...], rule: RoundingRule) -> SelectionTotal:
	"""The total of a selection of open entries, whatever period they fall into, read by the same rules as every
	other answer (open_entries.read_selection). A name that is no open Kimai Timesheet refuses the whole selection:
	a figure over part of it would not be the one the person asked for."""
	import frappe
	from frappe import _
	from frappe.utils import get_system_timezone

	from stempelwerk.billing.open_entries import NotOpen, read_selection

	settings = _settings()
	# A Timesheet the user may not read is no open entry to them, so the selection refuses it (NotOpen).
	rows, _dropped = _rows(None, None, timesheets)
	try:
		entries = read_selection(
			rows,
			_invoiced(rows),
			timesheets,
			zone=ZoneInfo(get_system_timezone()),
			item=settings.default_item,
		)
	except NotOpen as error:
		frappe.throw(
			_("These are no open entries from Kimai, so the selection cannot be added up: {0}").format(
				_listed(error.names)
			),
			title=_("Selection not accepted"),
		)
	return SelectionTotal.of((entry.seconds for entry in entries), rule)


def _listed(names) -> str:
	"""Timesheet names for a message: the first NAMED of them, and how many more."""
	from frappe import _

	names = sorted(names)
	named = ", ".join(names[:NAMED])
	if len(names) > NAMED:
		named = _("{0} and {1} more").format(named, len(names) - NAMED)
	return named


def _refuse_unreadable(names) -> None:
	"""Refuse an answer that holds Timesheets which cannot be read with certainty: without them it would look
	complete, and a draft made from it would leave work out unnoticed (fail closed)."""
	import frappe
	from frappe import _

	if not names:
		return
	named = _listed(names)
	frappe.throw(
		_(
			"These Timesheets from Kimai cannot be read with certainty, so nothing is billed until they are corrected or deleted: {0}"
		).format(named),
		title=_("Entries cannot be read"),
	)


def _rows(
	period: Period | None, customer: str | None, names: tuple[str, ...] = ()
) -> tuple[list[dict], list[dict]]:
	"""The Timesheets with a Kimai id that are not cancelled, joined with their time logs in the period and the
	project's own name; of the Timesheets `names` when given, and without a period for None, which a selection
	needs. Neither a period nor names would read every Timesheet of the site, so that reads none. Split into the rows
	the session user may read and those they may not (_readable), which the caller may only count."""
	import frappe

	if period is None and not names:
		return [], []

	from stempelwerk.billing.open_entries import period_bounds
	from stempelwerk.timesheet_fields import (
		EXCLUSION_REASON,
		KIMAI_ID,
		MISSING_PART,
		REFERENCES,
		STALE,
		STATE,
	)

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
			timesheet.company,
			timesheet.employee,
			timesheet.employee_name,
			timesheet[STATE].as_("state"),
			timesheet[MISSING_PART].as_("missing_part"),
			timesheet[EXCLUSION_REASON].as_("exclusion_reason"),
			timesheet[REFERENCES].as_("references"),
			# The fetch's mark on a freed Timesheet that no longer matches Kimai; such a row is never billed.
			timesheet[STALE].as_("stale_reason"),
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
	)
	if period is not None:
		start, end = period_bounds(period)
		query = query.where(log.from_time >= start).where(log.from_time < end)
	if customer is not None:
		query = query.where(timesheet.customer == customer)
	if names:
		query = query.where(timesheet.name.isin(list(names)))
	rows = query.run(as_dict=True)
	readable = set(_readable("Timesheet", {row["name"] for row in rows}))
	return permitted_rows(rows, readable), [row for row in rows if row["name"] not in readable]


def _readable(doctype: str, names) -> list[str]:
	"""The names among `names` the session user may read, in one query whatever their number. frappe.get_list runs
	frappe.model.qb_query.DatabaseQuery.execute (frappe/__init__.py:1362-1382 at v16.61.0) with ignore_permissions
	False and the session user (qb_query.py:40-41), which hands both to frappe.qb.get_query (:194-213); that query
	adds the user's User Permissions on the DocType's Link fields and the site's permission query conditions, as the
	desk's list view does. The limit is the number of names, so no default page length can cut the answer short."""
	import frappe

	names = sorted(names)
	if not names:
		return []
	return frappe.get_list(doctype, filters={"name": ["in", names]}, pluck="name", limit=len(names))


def readable_customers(customers) -> list[str]:
	"""The customers among `customers` the session user may read, by _readable."""
	return _readable("Customer", customers)


def existing_customers(customers) -> list[str]:
	"""The customers among `customers` that still exist, in one query and whatever the user may read: a run's rows
	keep the name of a customer deleted since (run_rules.hidden_customers)."""
	import frappe

	wanted = sorted(set(customers))
	if not wanted:
		return []
	return frappe.get_all("Customer", filters={"name": ["in", wanted]}, pluck="name")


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
	"""The smallest amount of the company's currency, from _precision."""
	import frappe

	from stempelwerk.billing.open_entries import unit_of

	return unit_of(_precision(frappe.get_cached_value("Company", company, "default_currency")))


def _precision(currency: str | None) -> int:
	"""The decimal places of a currency: the site's currency precision when one is set, else the precision of the
	currency's number format, else of the site's, which is what Frappe rounds a Currency field to (fmt_money and
	get_currency_precision in frappe/utils/data.py at v16.61.0)."""
	import frappe
	from frappe.utils.data import NumberFormat, get_currency_precision, get_number_format

	precision = get_currency_precision()
	if precision is None:
		number_format = frappe.db.get_value("Currency", currency, "number_format") if currency else None
		precision = (
			NumberFormat.from_string(number_format) if number_format else get_number_format()
		).precision
	return precision


def currency() -> Currency:
	"""The currency of the billing page's amounts: the default currency of the company in the settings, the one
	stempelwerk.billing.drafts gives every draft (_money), not the site's default currency."""
	import frappe
	from frappe import _

	company = frappe.get_cached_doc(SETTINGS).company
	code = frappe.get_cached_value("Company", company, "default_currency") if company else None
	if not code:
		frappe.throw(
			_("The company in the Stempelwerk Settings has no default currency, so no amount can be shown."),
			title=_("Settings incomplete"),
		)
	return currency_of(code)


def currency_of(code: str) -> Currency:
	"""What the page needs to write amounts of a currency, from the Currency DocType at v16.61.0 (symbol,
	symbol_on_right, number_format), the decimal places by _precision, the same that round the amounts. A currency
	without a number format of its own is written in the site's, as frappe.boot's sysdefaults give it."""
	import frappe

	found = frappe.db.get_value(
		"Currency", code, ["symbol", "symbol_on_right", "number_format"], as_dict=True
	)
	found = found or frappe._dict()
	return Currency(
		code=code,
		symbol=found.symbol,
		symbol_on_right=bool(found.symbol_on_right),
		precision=_precision(code),
		number_format=found.number_format or frappe.db.get_default("number_format") or "#,###.##",
	)


def setup_status() -> SetupStatus:
	"""Whether billing is set up: the settings switched on and holding what billing needs, a selling price list in
	the company's currency and a fiscal year for today, as drafts.create_draft needs them; and whether the user may
	open the settings. Cheap reads only. The token is never read: a saved Password field holds asterisks in its own
	column, the token itself stays in Frappe's encrypted store (__Auth), and only whether the column is empty counts."""
	import frappe
	from frappe.utils import today

	from stempelwerk.api_contract import SetupProblem

	settings = frappe.get_cached_doc(SETTINGS)
	problems: set[SetupProblem] = set()
	if not settings.enabled:
		problems.add(SetupProblem.DISABLED)
	for value, problem in (
		(settings.kimai_url, SetupProblem.ADDRESS_MISSING),
		(settings.api_token, SetupProblem.TOKEN_MISSING),
		(settings.start_date, SetupProblem.START_DATE_MISSING),
		(settings.company, SetupProblem.COMPANY_MISSING),
		(settings.default_item, SetupProblem.DEFAULT_ITEM_MISSING),
	):
		if not str(value or "").strip():
			problems.add(problem)
	company = settings.company
	code = frappe.get_cached_value("Company", company, "default_currency") if company else None
	price_list = frappe.db.get_single_value("Selling Settings", "selling_price_list")
	if not price_list or not frappe.db.exists("Price List", price_list):
		problems.add(SetupProblem.PRICE_LIST_MISSING)
	elif code and frappe.db.get_value("Price List", price_list, "currency") != code:
		problems.add(SetupProblem.PRICE_LIST_CURRENCY)
	if company and not _has_fiscal_year(today(), company):
		problems.add(SetupProblem.FISCAL_YEAR_MISSING)
	return SetupStatus(
		problems=frozenset(problems), can_open_settings=bool(frappe.has_permission(SETTINGS, "read"))
	)


def _has_fiscal_year(day: str, company: str) -> bool:
	"""Whether a fiscal year of the company covers the day, as ERPNext finds it when it posts the draft. verbose=0
	keeps get_fiscal_year from leaving a message for the page (erpnext/accounts/utils.py at v16)."""
	from erpnext.accounts.utils import FiscalYearError, get_fiscal_year

	try:
		get_fiscal_year(day, company=company, verbose=0)
	except FiscalYearError:
		return False
	return True
