"""The rounding rule of an entry and the way its durations are shown.

The billing page's preview and the invoice draft both call `round_entry`, so the two can never disagree about what
an entry is billed. Durations are whole seconds from start to end, as Kimai records them, and stay integers through
every step: rounding, summing and the difference are integer arithmetic. They become hours only at the very end, as
a `Decimal`, never through a float, because a float cannot hold 0.1 h and its error would surface in an amount.

Rounding always goes up to the next full step: billed time never falls below recorded time, and the difference is
what the page shows next to the entry.

No Frappe import, so it is tested completely without a bench.
"""

import decimal
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

SECONDS_PER_MINUTE = 60
SECONDS_PER_HOUR = 3600

# Significant digits of an hours value. A duration on a 6- or 15-minute step is a whole number of tenths or
# quarters of an hour and comes out exact with any precision. Only an unrounded duration whose seconds are not a
# multiple of nine (one minute is 1/60 h) has no finite decimal; fifty digits then keep the error some forty
# orders of magnitude below a cent, far beyond any quantity precision ERPNext stores.
HOURS_PRECISION = 50

# The step that hours are cut to for display, and only for display: a hundredth of an hour, the two decimals the
# design shows for a quantity. The exact value from `hours` is what a computation goes on with.
DISPLAY_STEP = Decimal("0.01")


class RoundingRule(StrEnum):
	"""The closed set of rules. The values are what a settings field and the page store, so they never change."""

	NONE = "none"
	SIX = "6"
	FIFTEEN = "15"

	@property
	def step_seconds(self) -> int:
		"""The step in seconds. "none" bills to the second, which is a step of one second: the same arithmetic then
		serves all three rules and there is no special case to keep in line with the others."""
		return _STEPS[self]


_STEPS = {
	RoundingRule.NONE: 1,
	RoundingRule.SIX: 6 * SECONDS_PER_MINUTE,
	RoundingRule.FIFTEEN: 15 * SECONDS_PER_MINUTE,
}


def parse_rule(value: str) -> RoundingRule:
	"""The rule a stored value names. Anything but one of the three exact values is refused rather than guessed:
	a broken setting must stop the billing, not bill with a rule nobody chose."""
	if not isinstance(value, str):
		raise TypeError(f"a rounding rule is stored as a string, not {type(value).__name__}")
	try:
		return RoundingRule(value)
	except ValueError:
		allowed = ", ".join(repr(rule.value) for rule in RoundingRule)
		raise ValueError(f"unknown rounding rule {value!r}; expected one of {allowed}") from None


def _whole_seconds(value: object) -> int:
	# bool is a subclass of int, but True reaching here is a bug upstream, never one second of work.
	if isinstance(value, bool) or not isinstance(value, int):
		raise TypeError(f"a duration is whole seconds as an int, not {type(value).__name__}")
	return value


def _duration(value: object) -> int:
	seconds = _whole_seconds(value)
	if seconds < 0:
		raise ValueError(f"a duration cannot be negative, got {seconds} seconds")
	return seconds


@dataclass(frozen=True, slots=True)
class RoundedDuration:
	"""What an entry, or a sum of entries, was recorded and is billed, in whole seconds.

	The difference is derived, not stored, so it can never disagree with the two durations it comes from.
	"""

	recorded: int
	billed: int

	def __post_init__(self) -> None:
		_duration(self.recorded)
		_duration(self.billed)
		if self.billed < self.recorded:
			raise ValueError(
				f"billed {self.billed} s is less than recorded {self.recorded} s; rounding only ever adds time"
			)

	@property
	def difference(self) -> int:
		return self.billed - self.recorded


def round_entry(recorded: int, rule: RoundingRule) -> RoundedDuration:
	"""The billed duration of one entry: up to the next full step of the rule. A duration on a step, zero among
	them, stays as it is."""
	seconds = _duration(recorded)
	# Only a parsed rule is taken, so a raw stored string is checked in one place, by parse_rule.
	if not isinstance(rule, RoundingRule):
		raise TypeError(f"a rule must be a RoundingRule, not {type(rule).__name__}; use parse_rule")
	step = rule.step_seconds
	# Ceiling division in integers: exact at any size, where a float would lose the last seconds of a long sum.
	billed = -(-seconds // step) * step
	return RoundedDuration(recorded=seconds, billed=billed)


def total(results: Iterable[RoundedDuration]) -> RoundedDuration:
	"""The sum of rounded entries. The totals are summed from the rounded entries, never rounded again, so the
	footer of the page always equals the lines above it."""
	recorded = 0
	billed = 0
	for result in results:
		if not isinstance(result, RoundedDuration):
			raise TypeError(f"total adds RoundedDuration results, not {type(result).__name__}")
		recorded += result.recorded
		billed += result.billed
	return RoundedDuration(recorded=recorded, billed=billed)


def _context() -> decimal.Context:
	# A fresh context of its own, so a caller that narrowed the precision or trapped Inexact in its thread's context
	# gets the same quantity as every other caller, and no flags are shared between threads.
	return decimal.Context(
		prec=HOURS_PRECISION,
		rounding=decimal.ROUND_HALF_EVEN,
		traps=[decimal.InvalidOperation, decimal.DivisionByZero, decimal.Overflow],
	)


def hours(seconds: int) -> Decimal:
	"""Seconds as hours for an invoice quantity.

	Exact whenever the result has a finite decimal, which is every duration on a 6- or 15-minute step. Otherwise
	it carries HOURS_PRECISION significant digits; whoever stores it decides the cut, deliberately, in one place.
	"""
	return _context().divide(Decimal(_duration(seconds)), Decimal(SECONDS_PER_HOUR))


def hours_for_display(seconds: int) -> Decimal:
	"""Seconds as hours cut to DISPLAY_STEP, half up, for showing only; a computation goes on with `hours`.

	Cutting the fifty-digit value cannot land on the wrong side of a half: a duration that is exactly half a step
	(18 seconds and its odd multiples) has a finite decimal and is held exactly, and any other one lies further
	from a half than fifty digits could blur.
	"""
	return hours(seconds).quantize(DISPLAY_STEP, rounding=decimal.ROUND_HALF_UP, context=_context())


def clock(seconds: int) -> str:
	"""A duration as "h:mm" for the entry list, hours not wrapped at a day.

	Leftover seconds are shown as "h:mm:ss" rather than dropped. Only the rule "none" leaves them, and there they
	are billed: "1:08" for 1:08:30 would hide half a minute of billed time, and the lines would no longer add up to
	the total shown beneath them.
	"""
	whole_hours, rest = divmod(_duration(seconds), SECONDS_PER_HOUR)
	minutes, leftover = divmod(rest, SECONDS_PER_MINUTE)
	if leftover:
		return f"{whole_hours}:{minutes:02d}:{leftover:02d}"
	return f"{whole_hours}:{minutes:02d}"


def signed_clock(seconds: int) -> str:
	"""A difference as "+h:mm", always with its sign, so that "+0:07" reads as added time at a glance. Zero is
	"+0:00": rounding added nothing."""
	value = _whole_seconds(seconds)
	sign = "-" if value < 0 else "+"
	return sign + clock(abs(value))
