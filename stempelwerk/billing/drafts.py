"""Sales Invoice drafts for a customer and a period, and excluding entries from billing and taking them back in.

The app creates drafts and never submits one. Whether an entry may be excluded or included is decided in the pure
stempelwerk.billing.draft_plan; this module locks, writes and answers. Frappe is imported inside each function, so
the pure modules of the package stay importable without a bench.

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
CHANGE_SAVEPOINT = "stempelwerk_exclude_include"


def create_draft(customer: str, period: Period, rule: RoundingRule, grouping: Grouping) -> Draft:
	"""Create the Sales Invoice draft of the customer's preview for the period and link its Timesheets; refuse with a
	stable code (DraftRefusal, in the attribute `refusal` of the raised error) and create nothing while the customer
	is blocked, has nothing to bill, has an entry without a rate, or the site lacks what an invoice needs.

	The answer carries the URL of the activity report, a private PDF attached to the draft in the same savepoint."""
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
	# The draft submits each Timesheet and links it to the invoice, so the user must be able to write every one of
	# them in ERPNext; the preview above holds only those they may read.
	_refuse_unwritable(sorted({row.timesheet for row in plan.timesheets}))
	company = frappe.get_cached_doc(site.SETTINGS).company
	money = _money(company, customer)

	frappe.db.savepoint(SAVEPOINT)
	try:
		logs = _lock([row.timesheet for row in plan.timesheets])
		_submit(sorted(logs))
		invoice = _insert(customer, company, period, plan, logs, money)
		_verify(invoice, plan)
		# The activity report hangs on the draft, or there is no draft.
		report = _attach_report(invoice, plan, preview)
	except FiscalYearError:
		frappe.db.rollback(save_point=SAVEPOINT)
		_refuse_fiscal_year()
	except Exception:
		# Nothing half made stays: no draft, no report, and no Timesheet submitted for nothing.
		frappe.db.rollback(save_point=SAVEPOINT)
		raise
	return Draft(invoice=invoice.name, report=report)


def _attach_report(invoice, plan, preview) -> str:
	"""Keep the rule on the draft, read its activity report back the way the print format reads it, check it against
	the preview and the stored quantities, render it to a PDF and attach that privately; answer the File's URL.

	Refused, inside the caller's savepoint so nothing stays: a report that is not the preview's or whose hours are not
	the invoice's line by line (REPORT_DIFFERS), and a report that cannot be made as a PDF (NO_REPORT), because the
	claim is a draft with its report, not a draft that may lack it."""
	from decimal import Decimal

	import frappe
	from frappe import _

	from stempelwerk.billing import report_site
	from stempelwerk.billing.draft_plan import DraftRefusal
	from stempelwerk.billing.report import invoice_differences

	report_site.keep_rule(invoice.name, preview.rule)
	try:
		report = report_site.invoice_report(invoice.name)
	except (TypeError, ValueError) as error:
		_refuse(
			DraftRefusal.REPORT_DIFFERS,
			_("The activity report cannot be read back from the draft, so no draft is created: {0}").format(
				str(error)
			),
		)
	if report is None or report != preview.report:
		_refuse(
			DraftRefusal.REPORT_DIFFERS,
			_("The activity report of the draft is not the one of the preview, so no draft is created."),
		)
	lines = [
		(Decimal(str(row.qty)), item.timesheets) for row, item in zip(invoice.items, plan.items, strict=True)
	]
	found = invoice_differences(report, lines, quantity_digits=preview.quantity_digits, method=preview.method)
	if found:
		_refuse(
			DraftRefusal.REPORT_DIFFERS,
			_(
				"The hours of the activity report are not the quantities of the invoice, so no draft is created: {0}"
			).format(", ".join([*(str(number) for number in found.lines), *found.references])),
		)
	try:
		content = report_site.render_pdf(invoice.name)
	except Exception as error:
		# Any failure of the engine or the template: a missing wkhtmltopdf, a rendering error, printing of drafts
		# switched off in Print Settings. The draft is not created without its report.
		frappe.clear_messages()
		_refuse(
			DraftRefusal.NO_REPORT,
			_("The activity report could not be made as a PDF, so no draft is created: {0}").format(
				str(error) or type(error).__name__
			),
		)
	return report_site.attach_pdf(invoice.name, content)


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

	from stempelwerk.billing.draft_plan import DraftRefusal, no_rate_references, other_company_references

	if code is DraftRefusal.HIDDEN_ENTRIES:
		_refuse(
			code,
			_(
				"The customer {0} has open entries in this period that your permissions in ERPNext hide from you, so no draft is created. Someone who may read all of them can create it."
			).format(customer),
		)
	if code is DraftRefusal.BLOCKED:
		_refuse(
			code,
			_(
				"The customer {0} has entries without a mapping in this period. Map them before creating a draft."
			).format(customer),
		)
	if code is DraftRefusal.OTHER_COMPANY:
		_refuse(
			code,
			_(
				"These Timesheets belong to another company than {0}, the company Stempelwerk bills, so no draft is created: {1}"
			).format(_settings_company(), _named(other_company_references(preview))),
		)
	if code is DraftRefusal.NO_RATE:
		_refuse(
			code,
			_(
				"These Timesheets have no rate in ERPNext, so no draft is created until they have one: {0}"
			).format(_named(no_rate_references(preview))),
		)
	_refuse(code, _("The customer {0} has nothing to bill in this period.").format(customer))


def _writable(names) -> list[str]:
	"""The Timesheets among `names` the session user may write, each asked of ERPNext with the document itself:
	frappe.has_permission with a doc applies the role's rights, the user's User Permissions on the document's Link
	fields and the site's has_permission hooks (frappe/__init__.py:606 at v16.61.0, frappe/permissions.py). Asked
	once per Timesheet, which the size of a selection and of one customer's month bounds."""
	import frappe

	return [name for name in names if frappe.has_permission("Timesheet", "write", doc=name)]


def _refuse_unwritable(names) -> None:
	"""Refuse the draft, creating nothing, when the user may not write one of its Timesheets."""
	from frappe import _

	from stempelwerk.billing.draft_plan import DraftRefusal, unpermitted

	refused = unpermitted(names, _writable(names))
	if refused:
		_refuse(
			DraftRefusal.NOT_PERMITTED,
			_("You may not change these Timesheets in ERPNext, so no draft is created: {0}").format(
				_named(list(refused))
			),
		)


def _settings_company() -> str:
	import frappe

	from stempelwerk.billing import site

	return frappe.get_cached_doc(site.SETTINGS).company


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
	finds its rows.

	The stale mark is read again under the same lock: a fetch that marked a Timesheet after the preview was read
	changed what the preview showed, so the draft is refused as one whose preview no longer holds (DRAFT_DIFFERS),
	and the stored hours Kimai no longer has are never billed."""
	import frappe
	from frappe import _

	from stempelwerk.billing.draft_plan import DraftRefusal
	from stempelwerk.timesheet_fields import STALE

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
			timesheet[STALE].as_("stale_reason"),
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
	marked = sorted(name for name in names if logs[name]["stale_reason"])
	if marked:
		_refuse(
			DraftRefusal.DRAFT_DIFFERS,
			_(
				"These Timesheets no longer match Kimai since the preview was read, so no draft is created: {0}"
			).format(_named(marked)),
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
	from stempelwerk.invoice_fields import ITEM_TIMESHEETS, timesheets_text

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
					# What the line bills, so the submit can compare it with the report again
					# (stempelwerk.billing.report_submit).
					ITEM_TIMESHEETS: timesheets_text(row.timesheets),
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
	"""Exclude the open entries of these Timesheets with the reason, all or none, and answer their new state.

	Excluding an excluded entry gives it the new reason; an Unmapped entry may be excluded too, so an entry that will
	never be mapped can be set aside. Refusals carry a stable code (ChangeRefusal, in the attribute `refusal` of the
	raised error, every refused Timesheet with its code in `refused`) and change nothing."""
	import frappe

	from stempelwerk.billing.draft_plan import Change, ChangeRefused, exclusion_reason
	from stempelwerk.billing.preview import EntryState
	from stempelwerk.timesheet_fields import EXCLUSION_REASON, STATE, State

	# The user's own right to change Timesheets, also for callers without the page; the right on each document is
	# checked where the Timesheets are locked (_planned_change).
	frappe.has_permission("Timesheet", "write", throw=True)
	try:
		why = exclusion_reason(reason)
	except ChangeRefused as error:
		_refuse_change(error)
	frappe.db.savepoint(CHANGE_SAVEPOINT)
	try:
		steps = _planned_change(timesheets, Change.EXCLUDE)
		for name, _step in steps:
			_write_own_fields(
				frappe.get_doc("Timesheet", name), {STATE: State.EXCLUDED.value, EXCLUSION_REASON: why}
			)
	except Exception:
		frappe.db.rollback(save_point=CHANGE_SAVEPOINT)
		raise
	frappe.db.release_savepoint(CHANGE_SAVEPOINT)
	return tuple(TimesheetState(name, EntryState.EXCLUDED, why) for name, _step in steps)


def include(timesheets: tuple[str, ...]) -> tuple[TimesheetState, ...]:
	"""Take the excluded entries of these Timesheets back in, all or none, and answer their new state.

	The state is what the mapping says now, Ready or Unmapped: the entry is resolved again from its stored Kimai
	references by the functions a saved mapping row uses (stempelwerk.mapping.site.apply_mapping), never set to Ready
	blindly. An entry that is not excluded is left as it is and answered as it stands."""
	import frappe

	from stempelwerk.billing.draft_plan import Change, ChangeRefusal, ChangeRefused, Refused, Step
	from stempelwerk.billing.preview import EntryState
	from stempelwerk.kimai import fetch
	from stempelwerk.timesheet_fields import EXCLUSION_REASON, MISSING_PART, STATE

	frappe.has_permission("Timesheet", "write", throw=True)
	frappe.db.savepoint(CHANGE_SAVEPOINT)
	try:
		steps = _planned_change(timesheets, Change.INCLUDE)
		resolved = _resolved([name for name, step in steps if step is Step.RESOLVE])
		answers = []
		for name, step in steps:
			doc = frappe.get_doc("Timesheet", name)
			if step is Step.KEEP:
				answers.append(TimesheetState(name, EntryState(doc.get(STATE)), None))
				continue
			resolution = resolved[name]
			if doc.docstatus == 0:
				# A draft takes the resolution whole, written as the mapping writes it; ERPNext then fills the rates
				# anew. The fields are the app's, the user's right to change Timesheets was checked above.
				fetch.write_resolution(doc, resolution)
				doc.set(EXCLUSION_REASON, None)
				try:
					doc.save(ignore_permissions=True)
				except frappe.ValidationError:
					# The message may name people; the refusal names the Timesheet instead.
					frappe.clear_messages()
					raise ChangeRefused.of([Refused(name, ChangeRefusal.NOT_SAVED)]) from None
			else:
				# Submitted and open again: its targets are those of the mapping (take_back_refusal checked it), so
				# only the app's own fields change.
				_write_own_fields(
					doc,
					{
						STATE: resolution.state.value,
						MISSING_PART: resolution.missing_part,
						EXCLUSION_REASON: None,
					},
				)
			answers.append(TimesheetState(name, EntryState(resolution.state.value), None))
	except ChangeRefused as error:
		frappe.db.rollback(save_point=CHANGE_SAVEPOINT)
		_refuse_change(error)
	except Exception:
		frappe.db.rollback(save_point=CHANGE_SAVEPOINT)
		raise
	frappe.db.release_savepoint(CHANGE_SAVEPOINT)
	return tuple(answers)


def _planned_change(timesheets, change):
	"""Lock the named Timesheets and decide what `change` does to each, all or nothing (draft_plan.plan_change).

	The locks are taken in the order create_draft takes them, Timesheets by name first, then the invoices' rows, so a
	draft being created at the same time and this change never wait on each other crosswise, and neither sees the
	other half done."""
	import frappe

	from stempelwerk.billing.draft_plan import ChangeRefused, StoredTimesheet, plan_change, refuse_unpermitted
	from stempelwerk.timesheet_fields import KIMAI_ID, STATE

	names = sorted(set(timesheets))
	timesheet = frappe.qb.DocType("Timesheet")
	rows = (
		frappe.qb.from_(timesheet)
		.select(
			timesheet.name,
			timesheet.docstatus,
			timesheet[KIMAI_ID].as_("kimai_id"),
			timesheet[STATE].as_("state"),
		)
		.where(timesheet.name.isin(names))
		.orderby(timesheet.name)
		.for_update()
		.run(as_dict=True)
	)
	on_invoice = _on_invoice(names)
	stored = [
		StoredTimesheet(
			name=row.name,
			kimai_id=row.kimai_id,
			docstatus=row.docstatus,
			state=row.state,
			on_invoice=row.name in on_invoice,
		)
		for row in rows
	]
	try:
		# The writes are the app's own fields, but on documents ERPNext may keep from this user (a User Permission on
		# Customer or Company): each existing one must be writable by them, or nothing is changed. A name that does
		# not exist is left to plan_change, which refuses it as not found.
		found = [row.name for row in rows]
		refuse_unpermitted(found, _writable(found))
		return plan_change(timesheets, stored, change)
	except ChangeRefused as error:
		_refuse_change(error)


def _on_invoice(names: list[str]) -> set[str]:
	"""The Timesheets among `names` with a time log on a submitted invoice, or listed by a draft or submitted one: the
	same test as _lock and the reader in stempelwerk.billing.site, read with locks."""
	import frappe

	log = frappe.qb.DocType("Timesheet Detail")
	billed = {
		row["parent"]
		for row in (
			frappe.qb.from_(log)
			.select(log.parent)
			.where(log.parenttype == "Timesheet")
			.where(log.parent.isin(names))
			.where(log.sales_invoice.isnotnull())
			.where(log.sales_invoice != "")
			.for_update()
			.run(as_dict=True)
		)
	}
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
			.where(line.time_sheet.isin(names))
			.for_update()
			.run(as_dict=True)
		)
	}
	return billed | listed


def _resolved(names: list[str]) -> dict:
	"""The resolution of each excluded Timesheet as the mapping decides it now, without the kept exclusion; refuses
	all of them, naming each, when one cannot be taken back in (draft_plan.take_back_refusal)."""
	import frappe

	from stempelwerk.billing.draft_plan import ChangeRefusal, ChangeRefused, Refused, take_back_refusal
	from stempelwerk.kimai import fetch, fetch_rules
	from stempelwerk.kimai.site import SETTINGS
	from stempelwerk.mapping.site import mapping_table
	from stempelwerk.timesheet_fields import KIMAI_ID, REFERENCES, load_references, parse_kimai_id

	if not names:
		return {}
	settings = frappe.get_single(SETTINGS)
	employee_required = bool(settings.require_employee_mapping)
	table = mapping_table()
	resolved = {}
	refused = []
	for name in names:
		doc = frappe.get_doc("Timesheet", name)
		try:
			entry_id = parse_kimai_id(doc.get(KIMAI_ID))
			references = load_references(doc.get(REFERENCES))
		except ValueError:
			refused.append(Refused(name, ChangeRefusal.UNREADABLE))
			continue
		# The same three steps as stempelwerk.mapping.site.apply_mapping, with no kept state: the exclusion is what
		# is being lifted.
		result = fetch_rules.resolve_stored(entry_id, references, table, employee_required=employee_required)
		project_customer, project_company = fetch.project_values(result.project)
		resolution = fetch_rules.resolution_for(
			result,
			settings_company=settings.company,
			project_company=project_company,
			project_customer=project_customer,
			kept_state=None,
		)
		code = take_back_refusal(
			submitted=doc.docstatus == 1,
			logs=len(doc.time_logs),
			resolution=resolution,
			stored=fetch.stored_values(doc),
		)
		if code is not None:
			refused.append(Refused(name, code))
			continue
		resolved[name] = resolution
	if refused:
		raise ChangeRefused.of(refused)
	return resolved


def _write_own_fields(doc, values: dict) -> None:
	"""Write the app's own fields of a Timesheet, draft or submitted. They are no allow_on_submit fields
	(stempelwerk.timesheet_fields: only the last seen time, the export mark and the references are), so a save
	would refuse them on a submitted Timesheet (Document.validate_update_after_submit, frappe/model/document.py at
	v16.61.0); db_set writes them without that check and without validating the rest of the document, as befits
	fields no person edits, and still sets modified and modified_by and runs the document's on_change hooks."""
	doc.db_set(values)


def _refuse_change(error):
	"""Raise the refusal of a change: a translated message naming every refused Timesheet with its reason, the stable
	code of the first in `refusal` and every refused Timesheet with its code in `refused`."""
	import frappe
	from frappe import _

	sentences = [_("Nothing was changed.")]
	if not error.refused:
		sentences.append(_change_sentence(error.refusal))
	else:
		groups: dict = {}
		for value in error.refused:
			groups.setdefault(value.refusal, []).append(value.timesheet)
		sentences.extend(_change_sentence(code).format(_named(names)) for code, names in groups.items())
	message = " ".join(sentences)
	frappe.msgprint(message, title=_("Entries not changed"), indicator="red")
	raised = frappe.ValidationError(message)
	raised.refusal = error.refusal.value
	raised.refused = {value.timesheet: value.refusal.value for value in error.refused}
	raise raised


def _change_sentence(code) -> str:
	"""The translated sentence of a refusal code, with {0} for the Timesheets it names; LookupError for no code."""
	from frappe import _

	from stempelwerk.api_contract import MAX_REASON
	from stempelwerk.billing.draft_plan import ChangeRefusal

	match code:
		case ChangeRefusal.NO_REASON:
			return _("Give a reason for excluding the entries.")
		case ChangeRefusal.REASON_TOO_LONG:
			return _("The reason may have at most {0} characters.").format(MAX_REASON)
		case ChangeRefusal.NOT_FOUND:
			return _("These Timesheets do not exist: {0}")
		case ChangeRefusal.NOT_FROM_KIMAI:
			return _("These Timesheets do not come from Kimai: {0}")
		case ChangeRefusal.CANCELLED:
			return _("These Timesheets are cancelled: {0}")
		case ChangeRefusal.ON_INVOICE:
			return _("These Timesheets are on an invoice, so they can no longer be excluded or included: {0}")
		case ChangeRefusal.UNKNOWN_STATE:
			return _("These Timesheets have a billing state Stempelwerk does not know: {0}")
		case ChangeRefusal.UNREADABLE:
			return _("These Timesheets from Kimai cannot be read with certainty: {0}")
		case ChangeRefusal.TARGETS_FIXED:
			return _(
				"These Timesheets are submitted and the mapping has changed since, so they cannot be included again: {0}"
			)
		case ChangeRefusal.NOT_SAVED:
			return _("ERPNext refused to save these Timesheets: {0}")
		case ChangeRefusal.NOT_PERMITTED:
			return _("You may not change these Timesheets in ERPNext: {0}")
	raise LookupError(f"no message for the refusal {code!r}")
