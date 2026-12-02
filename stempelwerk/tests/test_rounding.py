"""The rounding rule of the billing page, checked without a bench: one pure function decides the billed duration of
an entry, so the preview and the invoice draft can never disagree. Durations stay whole seconds throughout and
become hours only as a Decimal, never through a float."""

import dataclasses
import decimal
from decimal import Decimal

import pytest

from stempelwerk.billing.rounding import (
	DISPLAY_STEP,
	RoundedDuration,
	RoundingRule,
	clock,
	hours,
	hours_for_display,
	parse_rule,
	round_entry,
	signed_clock,
	total,
)

MINUTE = 60
HOUR = 3600

# Every duration from zero up to ten hours, second by second, so that every position relative to a step is met for
# every rule, not only the handful an example list happens to name.
ALL_DURATIONS = range(0, 10 * HOUR + 1)


def hm(hours_part: int, minutes: int, seconds: int = 0) -> int:
	return hours_part * HOUR + minutes * MINUTE + seconds


# --- the rule as a closed set ---------------------------------------------------------------------------------


def test_rule_is_exactly_none_six_and_fifteen_minutes():
	assert [rule.value for rule in RoundingRule] == ["none", "6", "15"]


@pytest.mark.parametrize(
	("rule", "step"),
	[(RoundingRule.NONE, 1), (RoundingRule.SIX, 6 * MINUTE), (RoundingRule.FIFTEEN, 15 * MINUTE)],
)
def test_each_rule_has_its_step_in_seconds(rule, step):
	# "none" bills to the second, which is a step of one second: the same arithmetic then serves all three rules.
	assert rule.step_seconds == step


@pytest.mark.parametrize("rule", list(RoundingRule))
def test_parse_rule_reads_the_stored_value_back(rule):
	assert parse_rule(rule.value) is rule


@pytest.mark.parametrize("rule", list(RoundingRule))
def test_parse_rule_accepts_the_member_itself(rule):
	# A member is a str, so a value read back from a field that already holds the member passes unchanged.
	assert parse_rule(rule) is rule


@pytest.mark.parametrize(
	"value", ["", "NONE", "None", " 15", "15 ", "6min", "15 min", "30", "0", "5", "06", "1", "keine"]
)
def test_parse_rule_refuses_every_other_string(value):
	# A stored value that is not exactly one of the three is a broken setting; guessing a rule would bill wrongly.
	with pytest.raises(ValueError, match="rounding rule"):
		parse_rule(value)


@pytest.mark.parametrize("value", [None, 15, 6, 0, 15.0, True, b"15"])
def test_parse_rule_refuses_what_is_not_a_string(value):
	with pytest.raises(TypeError, match="rounding rule"):
		parse_rule(value)


# --- one entry: the examples of the design ----------------------------------------------------------------------


def test_fifteen_minutes_bills_1_08_as_1_15_with_seven_minutes_difference():
	result = round_entry(hm(1, 8), RoundingRule.FIFTEEN)
	assert result == RoundedDuration(recorded=hm(1, 8), billed=hm(1, 15))
	assert result.difference == 7 * MINUTE
	assert signed_clock(result.difference) == "+0:07"


def test_fifteen_minutes_bills_1_47_as_2_00_with_thirteen_minutes_difference():
	result = round_entry(hm(1, 47), RoundingRule.FIFTEEN)
	assert (clock(result.recorded), clock(result.billed), signed_clock(result.difference)) == (
		"1:47",
		"2:00",
		"+0:13",
	)


@pytest.mark.parametrize(
	("recorded", "rule", "billed"),
	[
		(hm(1, 8), RoundingRule.SIX, hm(1, 12)),
		(hm(1, 12), RoundingRule.SIX, hm(1, 12)),
		(hm(1, 12, 1), RoundingRule.SIX, hm(1, 18)),
		(1, RoundingRule.SIX, 6 * MINUTE),
		(1, RoundingRule.FIFTEEN, 15 * MINUTE),
		(hm(0, 15), RoundingRule.FIFTEEN, hm(0, 15)),
		(hm(0, 15, 1), RoundingRule.FIFTEEN, hm(0, 30)),
		(hm(0, 59, 59), RoundingRule.FIFTEEN, hm(1, 0)),
		(hm(1, 8, 30), RoundingRule.NONE, hm(1, 8, 30)),
	],
)
def test_rounding_goes_up_to_the_next_full_step(recorded, rule, billed):
	assert round_entry(recorded, rule).billed == billed


@pytest.mark.parametrize("rule", list(RoundingRule))
def test_zero_stays_zero(rule):
	assert round_entry(0, rule) == RoundedDuration(recorded=0, billed=0)


@pytest.mark.parametrize("rule", list(RoundingRule))
def test_a_duration_on_a_step_stays(rule):
	assert round_entry(8 * rule.step_seconds, rule).difference == 0


def test_none_bills_the_recorded_duration_to_the_second():
	result = round_entry(hm(7, 59, 59), RoundingRule.NONE)
	assert (result.billed, result.difference) == (hm(7, 59, 59), 0)


def test_a_very_long_duration_stays_exact():
	# Far beyond any float mantissa: integer arithmetic must not lose the last second.
	recorded = 10**20 + 1
	result = round_entry(recorded, RoundingRule.FIFTEEN)
	assert result.billed % 900 == 0
	assert 0 < result.difference < 900


def test_the_result_is_immutable():
	result = round_entry(hm(1, 8), RoundingRule.FIFTEEN)
	with pytest.raises(dataclasses.FrozenInstanceError):
		result.billed = 0


# --- one entry: fail closed -------------------------------------------------------------------------------------


@pytest.mark.parametrize("seconds", [-1, -900])
def test_round_entry_refuses_a_negative_duration(seconds):
	with pytest.raises(ValueError, match="negative"):
		round_entry(seconds, RoundingRule.FIFTEEN)


@pytest.mark.parametrize("seconds", [True, False, 60.0, Decimal(60), "60", None])
def test_round_entry_refuses_what_is_not_a_whole_number_of_seconds(seconds):
	# A bool is an int to Python, but True as a duration is a bug upstream, not one second of work.
	with pytest.raises(TypeError, match="whole seconds"):
		round_entry(seconds, RoundingRule.FIFTEEN)


@pytest.mark.parametrize("rule", ["15", "none", None, 15])
def test_round_entry_refuses_a_rule_that_is_not_parsed(rule):
	# A raw stored string must pass parse_rule first, so a broken setting is caught at one place.
	with pytest.raises(TypeError, match="RoundingRule"):
		round_entry(60, rule)


@pytest.mark.parametrize(("recorded", "billed"), [(-1, 0), (0, -1), (True, 1), (1, 1.0), (60, 59)], ids=str)
def test_a_result_cannot_be_built_inconsistent(recorded, billed):
	# Rounding only ever adds time; a result that claims otherwise, or holds no whole seconds, is refused.
	with pytest.raises((TypeError, ValueError)):
		RoundedDuration(recorded=recorded, billed=billed)


# --- one entry: the properties over every duration --------------------------------------------------------------


@pytest.mark.parametrize("rule", list(RoundingRule))
def test_billed_is_never_less_than_recorded(rule):
	assert all(round_entry(seconds, rule).billed >= seconds for seconds in ALL_DURATIONS)


@pytest.mark.parametrize("rule", list(RoundingRule))
def test_difference_is_less_than_one_step(rule):
	assert all(0 <= round_entry(seconds, rule).difference < rule.step_seconds for seconds in ALL_DURATIONS)


@pytest.mark.parametrize("rule", list(RoundingRule))
def test_billed_is_a_multiple_of_the_step(rule):
	assert all(round_entry(seconds, rule).billed % rule.step_seconds == 0 for seconds in ALL_DURATIONS)


@pytest.mark.parametrize("rule", list(RoundingRule))
def test_difference_is_billed_minus_recorded(rule):
	assert all(
		(result := round_entry(seconds, rule)).difference == result.billed - result.recorded
		and result.recorded == seconds
		for seconds in ALL_DURATIONS
	)


@pytest.mark.parametrize("rule", list(RoundingRule))
def test_rounding_is_idempotent(rule):
	# Rounding a billed duration again changes nothing, so preview and draft agree even if one rounds twice.
	assert all(
		round_entry(round_entry(seconds, rule).billed, rule).difference == 0 for seconds in ALL_DURATIONS
	)


# --- totals -----------------------------------------------------------------------------------------------------


def test_total_of_nothing_is_zero():
	assert total([]) == RoundedDuration(recorded=0, billed=0)


def test_total_adds_recorded_billed_and_difference():
	results = [round_entry(hm(1, 8), RoundingRule.FIFTEEN), round_entry(hm(1, 47), RoundingRule.FIFTEEN)]
	assert total(results) == RoundedDuration(recorded=hm(2, 55), billed=hm(3, 15))
	assert total(results).difference == 20 * MINUTE


def test_total_takes_any_iterable_once():
	results = (round_entry(seconds, RoundingRule.SIX) for seconds in (1, 2, 3))
	assert total(results) == RoundedDuration(recorded=6, billed=3 * 6 * MINUTE)


@pytest.mark.parametrize("item", [60, None, (60, 60), "1:00"])
def test_total_refuses_anything_but_rounded_durations(item):
	with pytest.raises(TypeError, match="RoundedDuration"):
		total([round_entry(60, RoundingRule.NONE), item])


@pytest.mark.parametrize("rule", list(RoundingRule))
def test_the_sum_of_the_parts_equals_the_totals(rule):
	results = [round_entry(seconds, rule) for seconds in ALL_DURATIONS]
	totals = total(results)
	assert totals.recorded == sum(result.recorded for result in results)
	assert totals.billed == sum(result.billed for result in results)
	assert totals.difference == sum(result.difference for result in results)


# --- hours for the invoice quantity -----------------------------------------------------------------------------


@pytest.mark.parametrize(
	("seconds", "expected"),
	[
		(0, Decimal(0)),
		(hm(1, 15), Decimal("1.25")),
		(6 * MINUTE, Decimal("0.1")),
		(hm(36, 15), Decimal("36.25")),
		(hm(42, 30), Decimal("42.5")),
		(9, Decimal("0.0025")),
	],
)
def test_hours_are_exact_where_the_decimal_can_hold_them(seconds, expected):
	assert hours(seconds) == expected


@pytest.mark.parametrize("rule", [RoundingRule.SIX, RoundingRule.FIFTEEN])
def test_every_rounded_duration_is_an_exact_tenth_of_an_hour(rule):
	# 6 and 15 minutes are 0.1 h and 0.25 h, so a rounded quantity never needs a cut at all.
	for seconds in range(0, 4 * HOUR + 1, 7):
		quantity = hours(round_entry(seconds, rule).billed)
		assert quantity * HOUR == round_entry(seconds, rule).billed
		assert quantity == quantity.quantize(Decimal("0.01"))


def test_hours_of_one_minute_keep_far_more_digits_than_display():
	# One minute is 1/60 h, which no decimal ends; the exact value keeps the digits, display cuts once.
	assert str(hours(MINUTE)).startswith("0.01666666666666666666666666666666666666")
	assert hours_for_display(MINUTE) == Decimal("0.02")


def test_hours_do_not_depend_on_the_callers_decimal_context():
	# A caller that narrowed its own context must still get the same quantity as everyone else.
	expected = hours(hm(36, 15, 1))
	with decimal.localcontext(prec=3):
		assert hours(hm(36, 15, 1)) == expected
	assert str(expected).startswith("36.250277777777777777777777777777777777")


def test_hours_return_a_decimal_never_a_float():
	assert type(hours(hm(1, 8))) is Decimal
	assert type(hours_for_display(hm(1, 8))) is Decimal


def test_display_step_is_a_hundredth_of_an_hour():
	assert Decimal("0.01") == DISPLAY_STEP


@pytest.mark.parametrize(
	("seconds", "expected"),
	[
		(0, Decimal("0.00")),
		(hm(1, 8), Decimal("1.13")),
		(hm(1, 15), Decimal("1.25")),
		(18, Decimal("0.01")),
		(17, Decimal("0.00")),
		(hm(36, 15), Decimal("36.25")),
	],
)
def test_hours_for_display_round_half_up_to_the_display_step(seconds, expected):
	# 1:08 is 1.1333 h; 18 s is exactly 0.005 h, the half that goes up.
	shown = hours_for_display(seconds)
	assert shown == expected
	assert shown.as_tuple().exponent == -2


@pytest.mark.parametrize("function", [hours, hours_for_display, clock])
@pytest.mark.parametrize("seconds", [-1, True, 1.5, None])
def test_conversions_refuse_what_is_not_a_duration(function, seconds):
	with pytest.raises((TypeError, ValueError)):
		function(seconds)


# --- h:mm for the entry list ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
	("seconds", "text"),
	[
		(0, "0:00"),
		(hm(0, 7), "0:07"),
		(hm(1, 8), "1:08"),
		(hm(2, 0), "2:00"),
		(hm(36, 15), "36:15"),
		(hm(100, 59), "100:59"),
	],
)
def test_clock_shows_hours_and_minutes(seconds, text):
	assert clock(seconds) == text


@pytest.mark.parametrize(
	("seconds", "text"),
	[(hm(1, 8, 30), "1:08:30"), (1, "0:00:01"), (hm(0, 59, 59), "0:59:59")],
)
def test_clock_shows_leftover_seconds_instead_of_dropping_them(seconds, text):
	# Under the rule "none" a duration keeps its seconds; showing 1:08 for 1:08:30 would hide billed time.
	assert clock(seconds) == text


@pytest.mark.parametrize(
	("seconds", "text"),
	[
		(0, "+0:00"),
		(hm(0, 7), "+0:07"),
		(hm(1, 15), "+1:15"),
		(-hm(0, 7), "-0:07"),
		(hm(0, 7, 30), "+0:07:30"),
		(-1, "-0:00:01"),
	],
)
def test_signed_clock_always_carries_a_sign(seconds, text):
	assert signed_clock(seconds) == text


@pytest.mark.parametrize("seconds", [True, 7.0, None, "7"])
def test_signed_clock_refuses_what_is_not_whole_seconds(seconds):
	with pytest.raises(TypeError, match="whole seconds"):
		signed_clock(seconds)
