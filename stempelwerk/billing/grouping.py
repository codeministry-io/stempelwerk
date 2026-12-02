"""The grouping of billable entries into invoice lines.

The billing page's preview and the invoice draft both call `group_entries`, so the lines a user sees are the lines
the draft gets, in quantity, rate and amount.

A line is priced exactly as ERPNext prices the item row the draft gives it (`priced_as_erpnext`): ERPNext rounds the
quantity to the precision it stores, the rate to the currency, and computes the amount itself as quantity x rate,
rounded to the currency (calculate_item_values, erpnext/controllers/taxes_and_totals.py:270-287 at v16.61.0, with
round_floats_in before it); the app cannot override that amount. The preview therefore always equals the draft.

The price of that promise is the promise that every grouping yields the same total. It still holds wherever every
billed quantity times the rate is a whole number of currency units: a 6- or 15-minute step gives exact quantities
(0.1 h or 0.25 h multiples), and a rate such as 120.00 makes 0.1 h x 120.00 = 12.00 and 0.25 h x 120.00 = 30.00
whole cents, so a line of several entries costs exactly the sum of the entries. It does not hold otherwise:

- Rule "none": two entries of 50 minutes at 120.00 are 0.833 h and 99.96 each, 199.92 per entry, but one line of
  6000 s is 1.667 h and 200.04 per project.
- A rate that does not fit the step: 0.25 h at 95.50 is 23.875, stored as 23.88 per entry, while 0.5 h on one line
  is 47.75.

`entry_amount` still states what one entry is worth, exactly, rounded once. Money is `Decimal` throughout and never
passes through a float.

No Frappe import, so it is tested completely without a bench.
"""

import datetime
import decimal
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction

from stempelwerk.billing.rounding import SECONDS_PER_HOUR

# Commercial rounding, half a unit goes up, as invoices are rounded. The amount is non-negative, so "up" is away
# from zero and there is no question of how a negative half behaves. `_amount` carries it out in exact integers.
AMOUNT_ROUNDING = decimal.ROUND_HALF_UP

# The precision ERPNext stores a Sales Invoice quantity with when the site sets none: a Float field without its own
# precision takes the site's float precision, else 3 (get_field_precision, frappe/model/meta.py:939-953 at v16.61.0).
QUANTITY_DIGITS = 3

# Frappe's rounding method when the System Settings name none (rounded, frappe/utils/data.py:1242-1260 at v16.61.0).
DEFAULT_ROUNDING_METHOD = "Banker's Rounding (legacy)"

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


def _digits(value: object) -> int:
	# bool is a subclass of int, but True reaching here is a bug upstream, never one digit.
	if isinstance(value, bool) or not isinstance(value, int):
		raise TypeError(f"a precision is a number of digits as an int, not {type(value).__name__}")
	if value < 0:
		raise ValueError(f"a precision cannot be negative, got {value}")
	return value


def frappe_rounding(method: str | None, digits: int) -> str:
	"""The decimal rounding mode with which Frappe's `rounded` rounds a non-negative value to `digits` under the
	site's rounding method (frappe/utils/data.py:1242-1330 at v16.61.0). None or "" is Frappe's default, the legacy
	banker's rounding, which rounds a half up except to zero digits, where it rounds a half to even (:1263-1279);
	"Commercial Rounding" rounds a half away from zero, which is up for a value that is never negative. Any other
	method is refused, as Frappe refuses it."""
	if method is None or method == "":
		method = DEFAULT_ROUNDING_METHOD
	if not isinstance(method, str):
		raise TypeError(f"a rounding method is a string, not {type(method).__name__}")
	digits = _digits(digits)
	if method == "Banker's Rounding":
		return decimal.ROUND_HALF_EVEN
	if method == "Commercial Rounding":
		return decimal.ROUND_HALF_UP
	if method == DEFAULT_ROUNDING_METHOD:
		return decimal.ROUND_HALF_EVEN if digits == 0 else decimal.ROUND_HALF_UP
	raise ValueError(f"unknown rounding method {method!r}")


def _steps(value: Fraction, step: Fraction, mode: str) -> int:
	# How many steps a non-negative value rounds to, in exact integers: half up is floor(x + 1/2); round() of a
	# Fraction rounds a half to even.
	units = value / step
	if mode == decimal.ROUND_HALF_EVEN:
		return round(units)
	return (2 * units.numerator + units.denominator) // (2 * units.denominator)


def erpnext_quantity(seconds: int, digits: int, method: str | None) -> Decimal:
	"""Seconds as the hours ERPNext stores for an item's quantity: rounded to `digits` with the site's method, the
	way round_floats_in rounds the row before it computes the amount (taxes_and_totals.py:271 at v16.61.0)."""
	if isinstance(seconds, bool) or not isinstance(seconds, int):
		raise TypeError(f"seconds are an int, not {type(seconds).__name__}")
	if seconds < 0:
		raise ValueError(f"seconds cannot be negative, got {seconds}")
	digits = _digits(digits)
	steps = _steps(
		Fraction(seconds, SECONDS_PER_HOUR), Fraction(1, 10**digits), frappe_rounding(method, digits)
	)
	context = _context()
	# Normalised, so an exact quantity reads as before: 1.5 and not 1.500.
	return context.normalize(Decimal(steps).scaleb(-digits, context))


@dataclass(frozen=True, slots=True)
class LinePrice:
	"""What ERPNext stores for one item row: quantity, rate and amount."""

	quantity: Decimal
	rate: Decimal
	amount: Decimal


def priced_as_erpnext(
	seconds: int, rate: Decimal, *, unit: Decimal, quantity_digits: int, method: str | None
) -> LinePrice:
	"""The item row ERPNext stores for `seconds` at `rate`: the quantity rounded to `quantity_digits`, the rate
	rounded to `unit`, and the amount quantity x rate rounded to `unit`, each with the site's rounding `method`
	(round_floats_in and calculate_item_values, erpnext/controllers/taxes_and_totals.py:270-287 at v16.61.0).

	ERPNext multiplies floats and Frappe rounds the product after cutting it to 8 or 12 digits; this is the same
	computation in exact decimals, so it agrees wherever the float product is within those digits of the exact one,
	which holds for every quantity and rate with a few decimals. Worked example: 50 minutes at 120.00 are 0.833 h
	and 99.96 (0.833 x 120.00), not the 100.00 the exact duration is worth."""
	rate = _finite_decimal("rate", rate)
	if rate < 0:
		raise ValueError(f"the rate cannot be negative, got {rate}")
	unit = _unit(unit)
	quantity = erpnext_quantity(seconds, quantity_digits, method)
	# A unit of one or more is a currency without decimals, where the legacy method rounds a half to even.
	mode = frappe_rounding(method, 0 if unit >= 1 else 1)
	context = _context()
	stored_rate = context.multiply(unit, Decimal(_steps(Fraction(rate), Fraction(unit), mode)))
	amount_steps = _steps(Fraction(quantity) * Fraction(stored_rate), Fraction(unit), mode)
	return LinePrice(
		quantity=quantity, rate=stored_rate, amount=context.multiply(unit, Decimal(amount_steps))
	)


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
	derived from `seconds` with the quantity digits and rounding method ERPNext stores it with, so it can never
	disagree with them; `rate` and `amount` are what ERPNext stores for the row (see `priced_as_erpnext`).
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
	quantity_digits: int = QUANTITY_DIGITS
	method: str | None = DEFAULT_ROUNDING_METHOD

	@property
	def quantity(self) -> Decimal:
		"""The billed hours as ERPNext stores them for the item row; see `erpnext_quantity`."""
		return erpnext_quantity(self.seconds, self.quantity_digits, self.method)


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


def _line(
	members: list[BillableEntry], mode: Grouping, unit: Decimal, quantity_digits: int, method: str | None
) -> InvoiceLine:
	# The first member by date and reference speaks for the line, so equal rates written differently (100 and
	# 100.00) show the same way however the input was ordered.
	first = members[0]
	by_project = mode in (Grouping.PROJECT, Grouping.PROJECT_ACTIVITY)
	by_activity = mode in (Grouping.ACTIVITY, Grouping.PROJECT_ACTIVITY)
	by_entry = mode is Grouping.ENTRY
	seconds = sum(member.seconds for member in members)
	price = priced_as_erpnext(seconds, first.rate, unit=unit, quantity_digits=quantity_digits, method=method)
	return InvoiceLine(
		project=first.project if by_project else None,
		activity=first.activity if by_activity else None,
		date=first.date if by_entry else None,
		description=first.description if by_entry else None,
		item=first.item,
		rate=price.rate,
		seconds=seconds,
		amount=price.amount,
		entries=tuple(member.reference for member in members),
		quantity_digits=quantity_digits,
		method=method,
	)


def group_entries(
	entries: Iterable[BillableEntry],
	mode: Grouping,
	unit: Decimal,
	*,
	quantity_digits: int = QUANTITY_DIGITS,
	method: str | None = DEFAULT_ROUNDING_METHOD,
) -> InvoiceLines:
	"""The invoice lines of `entries` under `mode`, with amounts in multiples of `unit` (such as Decimal("0.01")),
	each line priced as ERPNext prices it with `quantity_digits` and the rounding `method` of the site; the defaults
	are ERPNext's on a site that sets neither.

	Lines are ordered by their grouping key: project, activity, or project and activity, then item, then rate; per
	entry by date, then reference. Within a line, entries are ordered by date, then reference. The result is
	therefore the same for any order of the input. Entries with a different item or rate never share a line.

	The same reference twice is refused: one Timesheet billed twice is a bug upstream, not something to add up.
	"""
	# Only a parsed mode is taken, so a raw stored string is checked in one place, by parse_grouping.
	if not isinstance(mode, Grouping):
		raise TypeError(f"a mode must be a Grouping, not {type(mode).__name__}; use parse_grouping")
	unit = _unit(unit)
	# Checked up front, so a broken setting is refused even when there is nothing to group.
	frappe_rounding(method, quantity_digits)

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
		_line(sorted(groups[key], key=_entry_order), mode, unit, quantity_digits, method)
		for key in sorted(groups)  # unique keys, so the sort never has to break a tie by the input order
	)
	return InvoiceLines(
		lines=lines,
		total=_sum((line.amount for line in lines), unit),
		seconds=sum(line.seconds for line in lines),
	)
