"""The grouping of billable entries into invoice lines.

The billing page's preview and the invoice draft both call `group_entries`, so the lines a user sees are the lines
the draft gets. Four groupings are offered, and every one of them yields the same invoice total for the same entries.
That holds by construction, not by luck:

1. The amount of an entry is rate x seconds / 3600, computed exactly and quantised ONCE, per entry, to the
   currency's smallest unit with AMOUNT_ROUNDING (`entry_amount`).
2. The amount of a line is the sum of the amounts of its entries; nothing is rounded again.
3. The total is the sum of the lines.

A grouping therefore only decides which line an entry lands on; it can never change what the entry costs. Money is
`Decimal` throughout and never passes through a float.

Consequence for the invoice draft (decided there, not here): ERPNext computes a line's amount itself as quantity x
rate. For durations on a 6- or 15-minute step the quantity is exact and the two agree up to the quantisation of
each entry; for an unrounded duration, or a line of several entries whose amounts were each rounded, quantity x rate
may differ from the sum of the per-entry amounts by a unit or more. The draft must decide how to carry the amount.

No Frappe import, so it is tested completely without a bench.
"""

import datetime
import decimal
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction

from stempelwerk.billing.rounding import SECONDS_PER_HOUR, hours

# Commercial rounding, half a unit goes up, as invoices are rounded. The amount is non-negative, so "up" is away
# from zero and there is no question of how a negative half behaves. `_amount` carries it out in exact integers.
AMOUNT_ROUNDING = decimal.ROUND_HALF_UP

# Digits for the arithmetic on amounts. Inexact is trapped, so an amount that would not fit is an error, never a
# silently cut one; amounts are whole multiples of the unit, so within this precision nothing is ever inexact.
_AMOUNT_PRECISION = 50


def _context() -> decimal.Context:
	# A fresh context of its own, so a caller that narrowed the precision of its thread's context gets the same
	# amounts as every other caller, and no flags are shared between threads.
	return decimal.Context(
		prec=_AMOUNT_PRECISION,
		traps=[decimal.InvalidOperation, decimal.Overflow, decimal.Inexact],
	)


def _sum(amounts: Iterable[Decimal], unit: Decimal) -> Decimal:
	# Starting from zero in the unit's exponent, so an empty sum still prints with the currency's decimals.
	context = _context()
	result = context.multiply(unit, Decimal(0))
	for amount in amounts:
		result = context.add(result, amount)
	return result


class Grouping(StrEnum):
	"""The closed set of groupings. The values are what a settings field and the page store, so they never change.

	A line always has exactly one item and one rate: entries with a different item or a different rate never share
	a line, whatever the grouping. A grouping may therefore yield more lines than its name suggests, for example
	two lines for one project when its entries were billed at two rates.
	"""

	PROJECT = "project"
	ACTIVITY = "activity"
	PROJECT_ACTIVITY = "project_activity"
	ENTRY = "entry"


def parse_grouping(value: str) -> Grouping:
	"""The grouping a stored value names. Anything but one of the four exact values is refused rather than guessed:
	a broken setting must stop the billing, not lay out an invoice nobody chose."""
	if not isinstance(value, str):
		raise TypeError(f"a grouping is stored as a string, not {type(value).__name__}")
	try:
		return Grouping(value)
	except ValueError:
		allowed = ", ".join(repr(mode.value) for mode in Grouping)
		raise ValueError(f"unknown grouping {value!r}; expected one of {allowed}") from None


def _text(name: str, value: object) -> str:
	if not isinstance(value, str):
		raise TypeError(f"the {name} of an entry is a string, not {type(value).__name__}")
	return value


def _required_text(name: str, value: object) -> str:
	if not _text(name, value).strip():
		raise ValueError(f"the {name} of an entry cannot be empty")
	return value


def _finite_decimal(name: str, value: object) -> Decimal:
	# An int would be exact, but a rate or unit that is not a Decimal means the caller skipped the conversion from
	# the stored currency field; refusing it keeps that conversion in one place, in the Frappe layer.
	if not isinstance(value, Decimal):
		raise TypeError(f"the {name} is a Decimal, not {type(value).__name__}")
	if not value.is_finite():
		raise ValueError(f"the {name} must be finite, got {value}")
	return value


def _unit(value: object) -> Decimal:
	unit = _finite_decimal("currency unit", value)
	if unit <= 0:
		raise ValueError(f"the currency unit must be positive, got {unit}")
	return unit


@dataclass(frozen=True, slots=True)
class BillableEntry:
	"""One billable entry as the Frappe layer hands it over: already rounded, so `seconds` is the billed duration.

	`reference` is the Timesheet name and identifies the entry on the invoice. Project, activity and description may
	be empty, as an ERPNext Timesheet allows; the item may not, because a Sales Invoice line needs one.
	"""

	reference: str
	date: datetime.date
	project: str
	activity: str
	item: str
	description: str
	seconds: int
	rate: Decimal

	def __post_init__(self) -> None:
		_required_text("reference", self.reference)
		# A datetime is a date too, but it does not compare with a date, so mixed input would break the ordering.
		if not isinstance(self.date, datetime.date) or isinstance(self.date, datetime.datetime):
			raise TypeError(f"the date of an entry is a datetime.date, not {type(self.date).__name__}")
		_text("project", self.project)
		_text("activity", self.activity)
		_required_text("item", self.item)
		_text("description", self.description)
		# bool is a subclass of int, but True reaching here is a bug upstream, never one second of work.
		if isinstance(self.seconds, bool) or not isinstance(self.seconds, int):
			raise TypeError(f"the seconds of an entry are an int, not {type(self.seconds).__name__}")
		if self.seconds < 0:
			raise ValueError(f"the seconds of an entry cannot be negative, got {self.seconds}")
		if _finite_decimal("rate", self.rate) < 0:
			raise ValueError(f"the rate of an entry cannot be negative, got {self.rate}")


def _amount(seconds: int, rate: Decimal, unit: Decimal) -> Decimal:
	# Exact rational arithmetic up to the one rounding: rate x seconds / 3600 counted in units. Going through a
	# pre-cut hours value would round twice and could tip a half.
	units = Fraction(rate) * seconds / (SECONDS_PER_HOUR * Fraction(unit))
	# Half up for a non-negative value: floor(units + 1/2), in integers.
	whole = (2 * units.numerator + units.denominator) // (2 * units.denominator)
	# The product carries the unit's exponent, so 0.01 x 11250 prints as 112.50.
	return _context().multiply(unit, Decimal(whole))


def entry_amount(entry: BillableEntry, unit: Decimal) -> Decimal:
	"""The amount of one entry: rate x seconds / 3600, quantised once to `unit` with AMOUNT_ROUNDING.

	The preview shows this per entry, and every line and the total are sums of it, which is why the four groupings
	agree on the total.
	"""
	if not isinstance(entry, BillableEntry):
		raise TypeError(f"an amount is computed for a BillableEntry, not {type(entry).__name__}")
	return _amount(entry.seconds, entry.rate, _unit(unit))


@dataclass(frozen=True, slots=True)
class InvoiceLine:
	"""One invoice line. The label parts the grouping does not use are None: a per-project line has a project but no
	activity, date or description, a per-entry line has its entry's date and description but no project or activity.

	`entries` are the references of the entries on the line, in date order and then by reference. `quantity` is
	derived from `seconds`, so it can never disagree with them.
	"""

	project: str | None
	activity: str | None
	date: datetime.date | None
	description: str | None
	item: str
	rate: Decimal
	seconds: int
	amount: Decimal
	entries: tuple[str, ...]

	@property
	def quantity(self) -> Decimal:
		"""The billed hours, exact as far as a finite decimal allows; see `rounding.hours`."""
		return hours(self.seconds)


@dataclass(frozen=True, slots=True)
class InvoiceLines:
	"""The ordered lines of an invoice, the total amount and the total billed seconds."""

	lines: tuple[InvoiceLine, ...]
	total: Decimal
	seconds: int


def _entry_order(entry: BillableEntry) -> tuple:
	return (entry.date, entry.reference)


def _key(entry: BillableEntry, mode: Grouping) -> tuple:
	# What puts two entries on the same line, in the order the lines are sorted. Item and rate are always part of
	# it, so a line has exactly one of each. Strings compare by code point: the order is stable, not a collation for
	# reading, which the page applies if it wants one.
	match mode:
		case Grouping.PROJECT:
			return (entry.project, entry.item, entry.rate)
		case Grouping.ACTIVITY:
			return (entry.activity, entry.item, entry.rate)
		case Grouping.PROJECT_ACTIVITY:
			return (entry.project, entry.activity, entry.item, entry.rate)
	# Grouping.ENTRY: references are unique, so each entry is a line of its own, in date order.
	return (entry.date, entry.reference)


def _line(members: list[BillableEntry], mode: Grouping, unit: Decimal) -> InvoiceLine:
	# The first member by date and reference speaks for the line, so equal rates written differently (100 and
	# 100.00) show the same way however the input was ordered.
	first = members[0]
	by_project = mode in (Grouping.PROJECT, Grouping.PROJECT_ACTIVITY)
	by_activity = mode in (Grouping.ACTIVITY, Grouping.PROJECT_ACTIVITY)
	by_entry = mode is Grouping.ENTRY
	return InvoiceLine(
		project=first.project if by_project else None,
		activity=first.activity if by_activity else None,
		date=first.date if by_entry else None,
		description=first.description if by_entry else None,
		item=first.item,
		rate=first.rate,
		seconds=sum(member.seconds for member in members),
		amount=_sum((_amount(member.seconds, member.rate, unit) for member in members), unit),
		entries=tuple(member.reference for member in members),
	)


def group_entries(entries: Iterable[BillableEntry], mode: Grouping, unit: Decimal) -> InvoiceLines:
	"""The invoice lines of `entries` under `mode`, with amounts in multiples of `unit` (such as Decimal("0.01")).

	Lines are ordered by their grouping key: project, activity, or project and activity, then item, then rate; per
	entry by date, then reference. Within a line, entries are ordered by date, then reference. The result is
	therefore the same for any order of the input. Entries with a different item or rate never share a line.

	The same reference twice is refused: one Timesheet billed twice is a bug upstream, not something to add up.
	"""
	# Only a parsed mode is taken, so a raw stored string is checked in one place, by parse_grouping.
	if not isinstance(mode, Grouping):
		raise TypeError(f"a mode must be a Grouping, not {type(mode).__name__}; use parse_grouping")
	unit = _unit(unit)

	groups: dict[tuple, list[BillableEntry]] = {}
	seen: set[str] = set()
	for entry in entries:
		if not isinstance(entry, BillableEntry):
			raise TypeError(f"group_entries groups BillableEntry values, not {type(entry).__name__}")
		if entry.reference in seen:
			raise ValueError(f"entry {entry.reference!r} appears twice")
		seen.add(entry.reference)
		groups.setdefault(_key(entry, mode), []).append(entry)

	lines = tuple(
		_line(sorted(groups[key], key=_entry_order), mode, unit)
		for key in sorted(groups)  # unique keys, so the sort never has to break a tie by the input order
	)
	return InvoiceLines(
		lines=lines,
		total=_sum((line.amount for line in lines), unit),
		seconds=sum(line.seconds for line in lines),
	)
