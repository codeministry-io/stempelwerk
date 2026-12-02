"""The plan of a Sales Invoice draft: whether a customer's preview may become a draft, and the rows it gets.

The draft is built from exactly the preview the page shows. Every item row is one line of the preview, with its
item, quantity, rate and amount as the line carries them (priced as ERPNext prices an item row, see
stempelwerk.billing.grouping.priced_as_erpnext), and every billed entry gets one row in the invoice's table of
Timesheets with its own hours and amount, as ERPNext's own make_sales_invoice fills that table
(erpnext/projects/doctype/timesheet/timesheet.py:583-596 at v16.61.0). Nothing is computed a second time here.

Refusals are stable codes; the sentences a person reads belong to the Frappe layer and its translations.

No Frappe import, so it is tested completely without a bench.
"""

import datetime
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from stempelwerk.billing.grouping import InvoiceLine, priced_as_erpnext
from stempelwerk.billing.preview import CustomerStatus, LeftOutReason, Preview

# Between the label parts of an item row's description.
SEPARATOR = " · "


class DraftRefusal(StrEnum):
	"""Why no draft was created, as a stable code the page translates. The first three follow from the preview, the
	others from the site while the draft is made."""

	BLOCKED = "blocked"
	NOTHING_BILLABLE = "nothing_billable"
	NO_RATE = "no_rate"
	SETTINGS_INCOMPLETE = "settings_incomplete"
	ALREADY_BILLED = "already_billed"
	TIMESHEET_NOT_SUBMITTABLE = "timesheet_not_submittable"
	NO_FISCAL_YEAR = "no_fiscal_year"
	NO_PRICE_LIST = "no_price_list"
	PRICE_LIST_CURRENCY = "price_list_currency"
	INVOICE_REFUSED = "invoice_refused"
	DRAFT_DIFFERS = "draft_differs"


def _preview(value: object) -> Preview:
	if not isinstance(value, Preview):
		raise TypeError(f"a draft is planned from a Preview, not {type(value).__name__}")
	return value


def no_rate_references(preview: Preview) -> tuple[str, ...]:
	"""The Timesheets of the ready entries that have no rate, by name."""
	return tuple(
		sorted(
			value.entry.reference
			for value in _preview(preview).left_out
			if value.reason is LeftOutReason.NO_RATE
		)
	)


def refusal(preview: Preview) -> DraftRefusal | None:
	"""Why the preview may not become a draft, or None.

	A blocked customer is refused first: something of its work still has no mapping, and the page disables its draft
	button. Then a ready entry without a rate refuses the whole draft, because billing the rest would let that work
	slip to a later invoice unnoticed. Last, a preview without a billed entry has nothing to put on an invoice.
	"""
	_preview(preview)
	if preview.status is CustomerStatus.BLOCKED:
		return DraftRefusal.BLOCKED
	if no_rate_references(preview):
		return DraftRefusal.NO_RATE
	if not preview.entries:
		return DraftRefusal.NOTHING_BILLABLE
	return None


def describe(line: InvoiceLine) -> str:
	"""The description of the item row of a line: the label parts its grouping uses, joined; the item when the line
	has none, so no row goes out without a text."""
	parts = (
		line.project,
		line.activity,
		None if line.date is None else line.date.isoformat(),
		line.description,
	)
	text = SEPARATOR.join(part.strip() for part in parts if part is not None and part.strip())
	return text or line.item


@dataclass(frozen=True, slots=True)
class ItemRow:
	"""One item row of the draft: one line of the preview. `timesheets` are the Timesheets the line bills."""

	item: str
	quantity: Decimal
	rate: Decimal
	amount: Decimal
	description: str
	timesheets: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TimesheetRow:
	"""One row of the draft's table of Timesheets: a billed entry with its billed hours, as ERPNext stores an hours
	value, and its exact amount."""

	timesheet: str
	date: datetime.date
	hours: Decimal
	amount: Decimal


@dataclass(frozen=True, slots=True)
class DraftPlan:
	"""The rows of a draft and its total, which is the preview's total."""

	items: tuple[ItemRow, ...]
	timesheets: tuple[TimesheetRow, ...]
	total: Decimal


def plan_draft(preview: Preview) -> DraftPlan:
	"""The rows of the draft of `preview`. A preview that `refusal` refuses has no plan."""
	reason = refusal(preview)
	if reason is not None:
		raise ValueError(f"no draft for this preview: {reason.value}")
	items = tuple(
		ItemRow(
			item=line.item,
			quantity=line.quantity,
			rate=line.rate,
			amount=line.amount,
			description=describe(line),
			timesheets=line.entries,
		)
		for line in preview.invoice.lines
	)
	timesheets = tuple(
		TimesheetRow(
			timesheet=value.entry.reference,
			date=value.date,
			hours=priced_as_erpnext(
				value.duration.billed,
				value.entry.rate,
				unit=preview.unit,
				quantity_digits=preview.quantity_digits,
				method=preview.method,
			).quantity,
			amount=value.amount,
		)
		for value in preview.entries
	)
	return DraftPlan(items=items, timesheets=timesheets, total=preview.invoice.total)


@dataclass(frozen=True, slots=True)
class StoredItem:
	"""An item row as ERPNext stored it, read back from the saved draft, its numbers as Decimals."""

	item: str
	quantity: Decimal
	rate: Decimal
	amount: Decimal


def differences(plan: DraftPlan, stored: Iterable[StoredItem]) -> tuple[int, ...]:
	"""The numbers, counted from one, of the item rows where what ERPNext stored is not what was planned: another
	item, quantity, rate or amount, or a row missing on either side. Numbers compare by value, so 1.5 equals 1.500.
	"""
	rows = list(stored)
	for row in rows:
		if not isinstance(row, StoredItem):
			raise TypeError(f"stored rows are StoredItem values, not {type(row).__name__}")
	planned = [(row.item, row.quantity, row.rate, row.amount) for row in plan.items]
	found = [(row.item, row.quantity, row.rate, row.amount) for row in rows]
	return tuple(
		number
		for number in range(1, max(len(planned), len(found)) + 1)
		if number > len(planned) or number > len(found) or planned[number - 1] != found[number - 1]
	)
