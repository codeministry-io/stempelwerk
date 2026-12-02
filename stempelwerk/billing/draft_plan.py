"""The plan of a Sales Invoice draft: whether a customer's preview may become a draft, and the rows it gets.

The draft is built from exactly the preview the page shows. Every item row is one line of the preview, with its
item, quantity, rate and amount as the line carries them (priced as ERPNext prices an item row, see
stempelwerk.billing.grouping.priced_as_erpnext), and every billed entry gets one row in the invoice's table of
Timesheets with its own hours and amount, as ERPNext's own make_sales_invoice fills that table
(erpnext/projects/doctype/timesheet/timesheet.py:583-596 at v16.61.0). Nothing is computed a second time here.

It also decides what excluding an entry and taking it back in does to each Timesheet (see the section at the end),
so stempelwerk.billing.drafts only locks, writes and answers.

Refusals are stable codes; the sentences a person reads belong to the Frappe layer and its translations.

No Frappe import, so it is tested completely without a bench.
"""

import datetime
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from stempelwerk.api_contract import MAX_REASON
from stempelwerk.billing.grouping import InvoiceLine, priced_as_erpnext
from stempelwerk.billing.preview import CustomerStatus, LeftOutReason, Preview
from stempelwerk.kimai.fetch_rules import Resolution, resolution_changed
from stempelwerk.timesheet_fields import State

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
	# The activity report read back from the stored draft is not the preview's, or its hours are not the invoice's.
	REPORT_DIFFERS = "report_differs"
	# The activity report could not be made as a PDF; the draft is not created without it.
	NO_REPORT = "no_report"
	# An entry's Timesheet belongs to another company than the invoice; follows from the preview.
	OTHER_COMPANY = "other_company"
	# The user may not write a Timesheet of the draft in ERPNext; the same code as ChangeRefusal.NOT_PERMITTED.
	NOT_PERMITTED = "not_permitted"
	# Open entries of the customer the user may not read in ERPNext; follows from the preview (Preview.hidden).
	HIDDEN_ENTRIES = "hidden_entries"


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


def other_company_references(preview: Preview) -> tuple[str, ...]:
	"""The Timesheets of the entries that belong to another company than the invoice, by name."""
	return tuple(
		sorted(
			value.entry.reference
			for value in _preview(preview).left_out
			if value.reason is LeftOutReason.OTHER_COMPANY
		)
	)


def refusal(preview: Preview) -> DraftRefusal | None:
	"""Why the preview may not become a draft, or None.

	Open entries the user may not read refuse it first: the draft would be made of part of the customer's work, and
	nothing tells the user which part is missing. An entry of another company than the invoice's refuses it next. A
	blocked customer is refused then: something of its work still has no mapping, and the page disables its draft
	button. Then a ready entry without a rate refuses the whole draft, because billing the rest would let that work
	slip to a later invoice unnoticed. Last, a preview without a billed entry has nothing to put on an invoice.
	"""
	_preview(preview)
	if preview.hidden:
		return DraftRefusal.HIDDEN_ENTRIES
	# First of all: Stempelwerk bills the one company of its settings, and nothing of another company ever goes out.
	if preview.counts[LeftOutReason.OTHER_COMPANY]:
		return DraftRefusal.OTHER_COMPANY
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


# --- excluding entries and taking them back in ------------------------------------------------------------------
#
# A person sets an open entry aside with a reason, so it stays off every draft and keeps waiting for a later period,
# and takes it back in later. Only an open entry from Kimai can be set aside: on no draft or submitted invoice and
# not cancelled. A Timesheet whose draft invoice was deleted is submitted but open again (see
# stempelwerk.billing.drafts), so it may be set aside too.


class Change(StrEnum):
	"""What a person asks for."""

	EXCLUDE = "exclude"
	INCLUDE = "include"


class ChangeRefusal(StrEnum):
	"""Why entries were neither excluded nor included, as a stable code the page translates. The first two concern
	the reason of the request, the next four what is stored on a Timesheet, the next three taking it back in, the
	last the user's right to write it."""

	NO_REASON = "no_reason"
	REASON_TOO_LONG = "reason_too_long"
	NOT_FOUND = "not_found"
	NOT_FROM_KIMAI = "not_from_kimai"
	CANCELLED = "cancelled"
	ON_INVOICE = "on_invoice"
	UNKNOWN_STATE = "unknown_state"
	UNREADABLE = "unreadable"
	TARGETS_FIXED = "targets_fixed"
	NOT_SAVED = "not_saved"
	# The user may not write the Timesheet in ERPNext (a User Permission, or a rule of the site, keeps it from them).
	NOT_PERMITTED = "not_permitted"


class Step(StrEnum):
	"""What happens to one Timesheet. EXCLUDE sets it aside with the reason, which also replaces the reason of one
	already set aside. RESOLVE takes it back in, with the state the mapping gives it now. KEEP leaves an entry that is
	not set aside as it is: including it is a no-op rather than a refusal, so a selection that mixes both kinds, or a
	request sent twice, takes back what is set aside and answers the others as they stand."""

	EXCLUDE = "exclude"
	RESOLVE = "resolve"
	KEEP = "keep"


@dataclass(frozen=True, slots=True)
class StoredTimesheet:
	"""What the site holds of one Timesheet: its Kimai id as stored, its docstatus, its billing state as stored, and
	whether one of its time logs is on a draft or submitted Sales Invoice."""

	name: str
	kimai_id: str | None
	docstatus: int
	state: str | None
	on_invoice: bool


@dataclass(frozen=True, slots=True)
class Refused:
	"""One Timesheet that was refused, and why."""

	timesheet: str
	refusal: ChangeRefusal


class ChangeRefused(ValueError):
	"""Nothing was changed. `refusal` is the code of the request, or of the first refused Timesheet by name; `refused`
	names every refused Timesheet with its own code, so the person learns all of them at once."""

	def __init__(self, refusal: ChangeRefusal, refused: tuple[Refused, ...] = ()):
		text = "; ".join(f"{value.timesheet}: {value.refusal.value}" for value in refused)
		super().__init__(text or refusal.value)
		self.refusal = refusal
		self.refused = refused

	@classmethod
	def of(cls, refused: Iterable[Refused]) -> ChangeRefused:
		ordered = tuple(sorted(refused, key=lambda value: (value.timesheet, value.refusal.value)))
		if not ordered:
			raise ValueError("a refusal of Timesheets names at least one")
		return cls(ordered[0].refusal, ordered)


def exclusion_reason(value: object) -> str:
	"""The reason as it is stored: trimmed, not blank and at most MAX_REASON characters, the limit the contract gives
	the page. It is checked here again because callers without the page call stempelwerk.operations directly."""
	text = value.strip() if isinstance(value, str) else ""
	if not text:
		raise ChangeRefused(ChangeRefusal.NO_REASON)
	if len(text) > MAX_REASON:
		raise ChangeRefused(ChangeRefusal.REASON_TOO_LONG)
	return text


def decide(stored: StoredTimesheet, change: Change | str) -> Step | ChangeRefusal:
	"""What `change` does to one Timesheet, or why it is refused. Cancelled comes before on an invoice, because a
	cancelled Timesheet is history whatever lists it."""
	if not isinstance(stored, StoredTimesheet):
		raise TypeError(f"a decision is made on a StoredTimesheet, not {type(stored).__name__}")
	if stored.docstatus not in (0, 1, 2):
		raise ValueError(f"a docstatus is 0, 1 or 2, got {stored.docstatus!r}")
	change = Change(change)
	if not (stored.kimai_id or "").strip():
		return ChangeRefusal.NOT_FROM_KIMAI
	if stored.docstatus == 2:
		return ChangeRefusal.CANCELLED
	if stored.on_invoice:
		return ChangeRefusal.ON_INVOICE
	try:
		state = State(stored.state)
	except ValueError:
		return ChangeRefusal.UNKNOWN_STATE
	if change is Change.EXCLUDE:
		return Step.EXCLUDE
	return Step.RESOLVE if state is State.EXCLUDED else Step.KEEP


def plan_change(
	names: Iterable[str], stored: Iterable[StoredTimesheet], change: Change | str
) -> tuple[tuple[str, Step], ...]:
	"""The step of each named Timesheet, in the order asked; all or nothing: one refused name raises ChangeRefused
	naming every refused one, and a name the site does not hold is refused as not found."""
	found = {}
	for row in stored:
		if not isinstance(row, StoredTimesheet):
			raise TypeError(f"stored rows are StoredTimesheet values, not {type(row).__name__}")
		found[row.name] = row
	decided = {
		name: decide(found[name], change) if name in found else ChangeRefusal.NOT_FOUND for name in names
	}
	refused = [Refused(name, step) for name, step in decided.items() if isinstance(step, ChangeRefusal)]
	if refused:
		raise ChangeRefused.of(refused)
	return tuple(decided.items())


def targets_changed(resolution: Resolution, stored: Mapping[str, object]) -> bool:
	"""Whether the resolution names other targets or another company than the stored values, keyed as
	stempelwerk.kimai.fetch_rules.RESOLVED names them. The state and the missing part are left out: taking an entry
	back in changes them by design. Compared the way the mapping compares, so empty text equals NULL."""
	return resolution_changed(
		resolution, {**stored, "state": resolution.state, "missing_part": resolution.missing_part}
	)


def take_back_refusal(
	*, submitted: bool, logs: int, resolution: Resolution, stored: Mapping[str, object]
) -> ChangeRefusal | None:
	"""Why a Timesheet set aside cannot be taken back in with `resolution`, the mapping's word on it now, or None.

	It needs exactly the one time log the app writes (`logs`); anything else is not what the app wrote. A draft takes
	the resolution whole. A submitted Timesheet cannot take new targets, as ERPNext allows no change to its time log
	after submit, so it is taken back only while the mapping still names the targets it holds; billing it with
	others than the mapping names would be a guess."""
	if logs != 1:
		return ChangeRefusal.UNREADABLE
	if submitted and targets_changed(resolution, stored):
		return ChangeRefusal.TARGETS_FIXED
	return None


# --- what the calling user may read and write --------------------------------------------------------------------


def permitted_rows(rows: Iterable[Mapping], permitted: Iterable[str], key: str = "name") -> list:
	"""The rows whose `key` the user may read, in their order; every other row is dropped before any figure is made
	of them, so neither a row nor a count nor a total says anything about a document the user may not see."""
	allowed = set(permitted)
	return [row for row in rows if row[key] in allowed]


def unpermitted(names: Iterable[str], permitted: Iterable[str]) -> tuple[str, ...]:
	"""The names, each once and sorted, that are not among the permitted ones."""
	allowed = set(permitted)
	return tuple(sorted({name for name in names if name not in allowed}))


def refuse_unpermitted(names: Iterable[str], permitted: Iterable[str]) -> None:
	"""Refuse a change to Timesheets the user may not write, all or nothing: ChangeRefused naming every one of them
	with NOT_PERMITTED, or None when the user may write them all."""
	refused = unpermitted(names, permitted)
	if refused:
		raise ChangeRefused.of(Refused(name, ChangeRefusal.NOT_PERMITTED) for name in refused)
