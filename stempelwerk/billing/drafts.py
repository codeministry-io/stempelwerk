"""Sales Invoice drafts for a customer and a period, and excluding entries from billing and taking them back in.

The app creates drafts and never submits one. Excluding and including are not built yet; until they are, each
refuses with a translated message instead of answering something made up. Frappe is imported inside each function,
so the pure modules of the package stay importable without a bench.

What ERPNext does with the Timesheets of an invoice, from its source at v16.61.0:

- Every save of a Sales Invoice that is no return, a draft included, requires each Timesheet in its table to have
  the status Submitted, Payslip, Partially Billed or Billed, and its time log to be on no submitted invoice
  (validate_time_sheets_are_submitted, erpnext/accounts/doctype/sales_invoice/sales_invoice.py:403 and :1034-1063).
  A draft Timesheet is therefore submitted when it goes onto the draft, in the same savepoint, as the spec decides.
- Submitting a Timesheet requires from and to time, an activity type when an employee is set, and hours above zero
  (validate_mandatory_fields, erpnext/projects/doctype/timesheet/timesheet.py:183-196).
- Saving the draft keeps a Timesheet row that names its time log and has hours and an amount
  (set_billing_hours_and_amount, sales_invoice.py:1581-1600) and only sums the rows (:1693-1698); it never touches
  the item rows' quantity or rate. The item's amount is ERPNext's own: quantity x rate rounded to the currency
  (erpnext/controllers/taxes_and_totals.py:287).
- The time log's own `sales_invoice` is set only when the invoice is submitted and cleared on cancel
  (sales_invoice.py:596 and :697, update_time_sheet :940-990); deleting a draft has no hook for Timesheets
  (AccountsController.on_trash, erpnext/controllers/accounts_controller.py:603, touches ledgers only). A Timesheet
  of a deleted draft stays submitted, with no invoice on its time log, and stempelwerk.billing.site reads it as
  open again; ERPNext offers no way back to a draft for a submitted document but cancelling it, which this app
  never does to a Timesheet it still bills.
"""

from stempelwerk.api_contract import Draft, TimesheetState
from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import Period
from stempelwerk.billing.rounding import RoundingRule

SAVEPOINT = "stempelwerk_create_draft"


def _exclusion_not_available():
	import frappe
	from frappe import _

	frappe.throw(_("Excluding and including entries is not available yet."), title=_("Not available yet"))


def create_draft(customer: str, period: Period, rule: RoundingRule, grouping: Grouping) -> Draft:
	"""Create the Sales Invoice draft of the customer's preview for the period and link its Timesheets; refuse with a
	stable code (DraftRefusal, in the attribute `refusal` of the raised error) and create nothing while the customer
	is blocked, has nothing to bill, has an entry without a rate, or the site lacks what an invoice needs.

	The report URL of the answer stays None until the activity report is attached."""
	import frappe
	from erpnext.accounts.utils import FiscalYearError

	from stempelwerk.billing import site
	from stempelwerk.billing.draft_plan import plan_draft, refusal

	# Creating the invoice is the user's own act and needs the user's own right, checked before anything is written.
	frappe.has_permission("Sales Invoice", "create", throw=True)
	# The same preview the page shows, from the same reader; it refuses incomplete settings and unreadable entries.
	preview = site.preview(customer, period, rule, grouping)
	reason = refusal(preview)
	if reason is not None:
		_refuse_preview(reason, customer, preview)
	plan = plan_draft(preview)
	company = frappe.get_cached_doc(site.SETTINGS).company
	money = _money(company, customer)

	frappe.db.savepoint(SAVEPOINT)
	try:
		logs = _lock([row.timesheet for row in plan.timesheets])
		_submit(sorted(logs))
		invoice = _insert(customer, company, period, plan, logs, money)
		_verify(invoice, plan)
	except FiscalYearError:
		frappe.db.rollback(save_point=SAVEPOINT)
		_refuse_fiscal_year()
	except Exception:
		# Nothing half made stays: no draft, and no Timesheet submitted for nothing.
		frappe.db.rollback(save_point=SAVEPOINT)
		raise
	return Draft(invoice=invoice.name, report=None)


def _refuse(code, message: str):
	"""Raise the refusal: a translated message for the person and the stable code for the page and for callers."""
	import frappe
	from frappe import _

	frappe.msgprint(message, title=_("No draft created"), indicator="red")
	error = frappe.ValidationError(message)
	error.refusal = code.value
	raise error


def _named(names) -> str:
	from frappe import _

	from stempelwerk.billing.site import NAMED

	text = ", ".join(names[:NAMED])
	if len(names) > NAMED:
		text = _("{0} and {1} more").format(text, len(names) - NAMED)
	return text


def _refuse_preview(code, customer: str, preview):
	from frappe import _

	from stempelwerk.billing.draft_plan import DraftRefusal, no_rate_references

	if code is DraftRefusal.BLOCKED:
		_refuse(
			code,
			_(
				"The customer {0} has entries without a mapping in this period. Map them before creating a draft."
			).format(customer),
		)
	if code is DraftRefusal.NO_RATE:
		_refuse(
			code,
			_(
				"These Timesheets have no rate in ERPNext, so no draft is created until they have one: {0}"
			).format(_named(no_rate_references(preview))),
		)
	_refuse(code, _("The customer {0} has nothing to bill in this period.").format(customer))


def _refuse_fiscal_year():
	from frappe import _
	from frappe.utils import nowdate

	from stempelwerk.billing.draft_plan import DraftRefusal

	_refuse(
		DraftRefusal.NO_FISCAL_YEAR,
		_(
			"No fiscal year covers today, {0}, the posting date of the draft. Create the fiscal year in Accounting first."
		).format(nowdate()),
	)


def _money(company: str, customer: str) -> tuple[str, str]:
	"""The currency of the draft and its selling price list. The invoice is in the company's currency, set
	explicitly: left empty, ERPNext takes the price list's currency (AccountsController.set_price_list_currency,
	accounts_controller.py:1251-1253) and the party's defaults, which need not match the receivable account of the
	company. The price list is the customer's own, else the default of the Selling Settings, and must be in the same
	currency, so no exchange rate is ever guessed."""
	import frappe
	from frappe import _

	from stempelwerk.billing.draft_plan import DraftRefusal

	currency = frappe.get_cached_value("Company", company, "default_currency")
	if not currency:
		_refuse(
			DraftRefusal.SETTINGS_INCOMPLETE,
			_("The company {0} has no default currency. Set it before creating a draft.").format(company),
		)
	price_list = frappe.db.get_value(
		"Customer", customer, "default_price_list"
	) or frappe.db.get_single_value("Selling Settings", "selling_price_list")
	if not price_list or not frappe.db.exists("Price List", price_list):
		_refuse(
			DraftRefusal.NO_PRICE_LIST,
			_(
				"There is no selling price list. Set one in the Selling Settings or on the customer before creating a draft."
			),
		)
	price_list_currency = frappe.db.get_value("Price List", price_list, "currency")
	if price_list_currency != currency:
		_refuse(
			DraftRefusal.PRICE_LIST_CURRENCY,
			_("The selling price list {0} is in {1}, but the company {2} bills in {3}.").format(
				price_list, price_list_currency or "-", company, currency
			),
		)
	return currency, price_list


def _lock(names: list[str]) -> dict[str, dict]:
	"""Lock the Timesheets, in a fixed order so two requests never wait on each other crosswise, and answer the time
	log of each. Then check again, with locking reads that see what other requests have committed, that each is still
	open: not cancelled, its time log on no submitted invoice and on no other draft or submitted invoice. Two people
	pressing the button at once thus get one draft and one refusal: the second waits for the first to finish and then
	finds its rows."""
	import frappe
	from frappe import _

	from stempelwerk.billing.draft_plan import DraftRefusal

	timesheet = frappe.qb.DocType("Timesheet")
	log = frappe.qb.DocType("Timesheet Detail")
	rows = (
		frappe.qb.from_(timesheet)
		.join(log)
		.on(
			(log.parent == timesheet.name)
			& (log.parenttype == "Timesheet")
			& (log.parentfield == "time_logs")
		)
		.select(
			timesheet.name.as_("timesheet"),
			timesheet.docstatus,
			log.name.as_("log"),
			log.from_time,
			log.to_time,
			log.activity_type,
			log.description,
			log.project,
			log.sales_invoice,
		)
		.where(timesheet.name.isin(sorted(names)))
		.orderby(timesheet.name)
		.for_update()
		.run(as_dict=True)
	)
	logs = {row["timesheet"]: row for row in rows}
	line = frappe.qb.DocType("Sales Invoice Timesheet")
	invoice = frappe.qb.DocType("Sales Invoice")
	listed = {
		row["time_sheet"]
		for row in (
			frappe.qb.from_(line)
			.join(invoice)
			.on(invoice.name == line.parent)
			.select(line.time_sheet)
			.where(line.parenttype == "Sales Invoice")
			.where(invoice.docstatus < 2)
			.where(line.time_sheet.isin(sorted(names)))
			.for_update()
			.run(as_dict=True)
		)
	}
	taken = sorted(
		name
		for name in names
		if name not in logs or logs[name]["docstatus"] == 2 or logs[name]["sales_invoice"] or name in listed
	)
	if taken:
		_refuse(
			DraftRefusal.ALREADY_BILLED,
			_("These Timesheets are already on another invoice, so no draft is created: {0}").format(
				_named(taken)
			),
		)
	return logs


def _submit(names: list[str]):
	"""Submit each draft Timesheet, as ERPNext requires of a Timesheet on an invoice. One that cannot be submitted
	refuses the whole draft and is named. A Timesheet already submitted, freed by a deleted draft, stays as it is."""
	import frappe
	from frappe import _

	from stempelwerk.billing.draft_plan import DraftRefusal

	for name in names:
		timesheet = frappe.get_doc("Timesheet", name)
		if timesheet.docstatus == 1:
			continue
		# The app's own bookkeeping, not the user's act: the Timesheets were written by the fetch, and the person who
		# may create an invoice draft need not hold the right to submit Timesheets of others.
		timesheet.flags.ignore_permissions = True
		try:
			timesheet.submit()
		except frappe.ValidationError as error:
			frappe.clear_messages()
			_refuse(
				DraftRefusal.TIMESHEET_NOT_SUBMITTABLE,
				_("The Timesheet {0} cannot be submitted, so no draft is created: {1}").format(
					name, str(error)
				),
			)


def _insert(customer: str, company: str, period: Period, plan, logs: dict[str, dict], money: tuple[str, str]):
	"""Insert the draft with the user's permissions. The posting date is today, the day the invoice is written; the
	period billed goes into the invoice's from and to date and its remarks, and each Timesheet row carries its own
	times. Pricing rules are ignored, because the rate is ERPNext's own rate for the Timesheet and the preview showed
	it; a rule that changed it would make the draft differ from the preview."""
	import frappe
	from frappe import _
	from frappe.utils import nowdate

	from stempelwerk.billing.draft_plan import DraftRefusal

	currency, price_list = money
	invoice = frappe.get_doc(
		{
			"doctype": "Sales Invoice",
			"customer": customer,
			"company": company,
			"posting_date": nowdate(),
			"currency": currency,
			"conversion_rate": 1,
			"selling_price_list": price_list,
			"price_list_currency": currency,
			"plc_conversion_rate": 1,
			"ignore_pricing_rule": 1,
			"from_date": period.first,
			"to_date": period.last,
			"remarks": _("Time billed from {0} to {1}.").format(
				period.first.isoformat(), period.last.isoformat()
			),
			"items": [
				{
					"item_code": row.item,
					"qty": float(row.quantity),
					"rate": float(row.rate),
					"description": row.description,
				}
				for row in plan.items
			],
			"timesheets": [
				{
					"time_sheet": row.timesheet,
					"timesheet_detail": logs[row.timesheet]["log"],
					"from_time": logs[row.timesheet]["from_time"],
					"to_time": logs[row.timesheet]["to_time"],
					"billing_hours": float(row.hours),
					"billing_amount": float(row.amount),
					"activity_type": logs[row.timesheet]["activity_type"],
					"description": logs[row.timesheet]["description"],
				}
				for row in plan.timesheets
			],
		}
	)
	invoice.set_missing_values()
	try:
		invoice.insert()
	except frappe.PermissionError:
		raise
	except frappe.ValidationError as error:
		if type(error).__name__ == "FiscalYearError":
			raise
		frappe.clear_messages()
		_refuse(
			DraftRefusal.INVOICE_REFUSED,
			_("ERPNext did not accept the invoice draft: {0}").format(str(error)),
		)
	return invoice


def _verify(invoice, plan):
	"""Refuse a draft whose item rows ERPNext stored otherwise than the preview showed them: the preview equals the
	draft, or there is no draft."""
	from decimal import Decimal

	from frappe import _

	from stempelwerk.billing.draft_plan import DraftRefusal, StoredItem, differences

	stored = [
		StoredItem(row.item_code, Decimal(str(row.qty)), Decimal(str(row.rate)), Decimal(str(row.amount)))
		for row in invoice.items
	]
	found = differences(plan, stored)
	if found:
		_refuse(
			DraftRefusal.DRAFT_DIFFERS,
			_(
				"ERPNext would store these lines otherwise than the preview shows them, so no draft is created: {0}"
			).format(", ".join(str(number) for number in found)),
		)


def exclude(timesheets: tuple[str, ...], reason: str) -> tuple[TimesheetState, ...]:
	"""Exclude the open entries of these Timesheets with the reason, all or none, and answer their new state."""
	_exclusion_not_available()


def include(timesheets: tuple[str, ...]) -> tuple[TimesheetState, ...]:
	"""Take the excluded entries of these Timesheets back in, all or none, and answer their new state."""
	_exclusion_not_available()
