"""The grouping of billable entries into invoice lines, checked without a bench. The billing page's preview and the
invoice draft both call the same pure function, and whichever of the four groupings is chosen, the invoice total is
the same: an entry's amount is fixed once, before it is grouped, and a grouping only decides which line it lands on.
"""

import dataclasses
import datetime
import random
from decimal import Decimal

import pytest

from stempelwerk.billing.grouping import (
	AMOUNT_ROUNDING,
	BillableEntry,
	Grouping,
	InvoiceLine,
	InvoiceLines,
	entry_amount,
	group_entries,
	parse_grouping,
)
from stempelwerk.billing.rounding import RoundingRule, hours, round_entry

CENT = Decimal("0.01")
MINUTE = 60
HOUR = 3600
DAY = datetime.date(2026, 3, 2)


def entry(
	reference: str = "TS-0001",
	*,
	date: datetime.date = DAY,
	project: str = "PROJ-ALPHA",
	activity: str = "Development",
	item: str = "CONSULTING",
	description: str = "Invented work",
	seconds: int = HOUR,
	rate: Decimal = Decimal("100.00"),
) -> BillableEntry:
	return BillableEntry(
		reference=reference,
		date=date,
		project=project,
		activity=activity,
		item=item,
		description=description,
		seconds=seconds,
		rate=rate,
	)


# --- the modes as a closed set ----------------------------------------------------------------------------------


def test_grouping_is_exactly_the_four_modes_with_stable_values():
	# The values are what a settings field and the page store; changing one would orphan every stored choice.
	assert [mode.value for mode in Grouping] == ["project", "activity", "project_activity", "entry"]


@pytest.mark.parametrize("mode", list(Grouping))
def test_parse_grouping_reads_the_stored_value_back(mode):
	assert parse_grouping(mode.value) is mode


@pytest.mark.parametrize("mode", list(Grouping))
def test_parse_grouping_accepts_the_member_itself(mode):
	assert parse_grouping(mode) is mode


@pytest.mark.parametrize(
	"value",
	["", "Project", "PROJECT", " project", "project ", "projects", "project-activity", "activity_project"],
)
def test_parse_grouping_refuses_every_other_string(value):
	with pytest.raises(ValueError, match="grouping"):
		parse_grouping(value)


@pytest.mark.parametrize("value", [None, 0, 1.0, True, b"project"])
def test_parse_grouping_refuses_what_is_not_a_string(value):
	with pytest.raises(TypeError, match="grouping"):
		parse_grouping(value)


# --- one billable entry -----------------------------------------------------------------------------------------


def test_an_entry_keeps_what_it_was_given_and_is_immutable():
	value = entry()
	assert (value.reference, value.date, value.project, value.activity, value.item) == (
		"TS-0001",
		DAY,
		"PROJ-ALPHA",
		"Development",
		"CONSULTING",
	)
	assert (value.description, value.seconds, value.rate) == ("Invented work", HOUR, Decimal("100.00"))
	with pytest.raises(dataclasses.FrozenInstanceError):
		value.seconds = 0


def test_an_entry_may_have_no_project_activity_or_description():
	# An ERPNext Timesheet line may leave project and activity type empty; such entries still group together.
	value = entry(project="", activity="", description="")
	assert (value.project, value.activity, value.description) == ("", "", "")


def test_zero_seconds_and_a_zero_rate_are_allowed():
	assert entry_amount(entry(seconds=0, rate=Decimal(0)), CENT) == Decimal("0.00")


@pytest.mark.parametrize(
	("field", "value", "error", "message"),
	[
		("seconds", -1, ValueError, "negative"),
		("seconds", 3600.0, TypeError, "seconds"),
		("seconds", True, TypeError, "seconds"),
		("seconds", Decimal(3600), TypeError, "seconds"),
		("rate", Decimal("-0.01"), ValueError, "negative"),
		("rate", 100.0, TypeError, "rate"),
		("rate", 100, TypeError, "rate"),
		("rate", "100.00", TypeError, "rate"),
		("rate", Decimal("NaN"), ValueError, "finite"),
		("rate", Decimal("Infinity"), ValueError, "finite"),
		("item", "", ValueError, "item"),
		("item", "   ", ValueError, "item"),
		("item", 1.0, TypeError, "item"),
		("reference", "", ValueError, "reference"),
		("reference", 1.5, TypeError, "reference"),
		("project", 2.0, TypeError, "project"),
		("activity", 3.0, TypeError, "activity"),
		("description", 4.0, TypeError, "description"),
		("description", None, TypeError, "description"),
		("date", 20260302.0, TypeError, "date"),
		("date", "2026-03-02", TypeError, "date"),
		("date", datetime.datetime(2026, 3, 2, 9, 0), TypeError, "date"),
	],
)
def test_an_entry_refuses_what_cannot_be_billed_with_certainty(field, value, error, message):
	# Fail closed: an entry that is not exactly what the billing expects never reaches a line, and a float never
	# reaches an amount, because it cannot hold a cent exactly.
	with pytest.raises(error, match=message):
		entry(**{field: value})


# --- the amount of one entry ------------------------------------------------------------------------------------


def test_the_amount_rounding_is_commercial_half_up():
	assert AMOUNT_ROUNDING == "ROUND_HALF_UP"


@pytest.mark.parametrize(
	("seconds", "rate", "unit", "amount"),
	[
		(HOUR, Decimal("100.00"), CENT, Decimal("100.00")),
		(75 * MINUTE, Decimal("90"), CENT, Decimal("112.50")),
		(1, Decimal("100"), CENT, Decimal("0.03")),  # 0.02777...
		(18, Decimal("1"), CENT, Decimal("0.01")),  # exactly 0.005: a half goes up
		(17, Decimal("1"), CENT, Decimal("0.00")),  # 0.00472...
		(HOUR + 1, Decimal("95.50"), CENT, Decimal("95.53")),  # 95.52652...
		(1, Decimal("100"), Decimal("0.05"), Decimal("0.05")),  # 0.0277... is nearer 0.05 than 0.00
		(1, Decimal("80"), Decimal("0.05"), Decimal("0.00")),  # 0.0222...
		(HOUR, Decimal("100.004"), CENT, Decimal("100.00")),
		(7 * HOUR, Decimal("1234.5678"), Decimal(1), Decimal(8642)),  # 8641.9746
		(0, Decimal("100"), CENT, Decimal("0.00")),
	],
)
def test_entry_amount_is_rate_times_seconds_quantised_once(seconds, rate, unit, amount):
	result = entry_amount(entry(seconds=seconds, rate=rate), unit)
	assert result == amount
	# The amount carries the unit's exponent, so it prints with the currency's decimals.
	assert result.as_tuple().exponent == amount.as_tuple().exponent


def test_entry_amount_is_exact_for_a_very_long_duration_and_a_fine_rate():
	# A thousand hours plus one second at a rate with many decimals: no context precision cuts the product.
	seconds = 1000 * HOUR + 1
	rate = Decimal("123.456789123456789")
	assert entry_amount(entry(seconds=seconds, rate=rate), CENT) == Decimal("123456.82")


@pytest.mark.parametrize(
	("unit", "error"),
	[
		(0.01, TypeError),
		(1, TypeError),
		("0.01", TypeError),
		(Decimal(0), ValueError),
		(Decimal("-0.01"), ValueError),
		(Decimal("NaN"), ValueError),
		(Decimal("Infinity"), ValueError),
	],
)
def test_the_currency_unit_must_be_a_positive_decimal(unit, error):
	with pytest.raises(error, match="unit"):
		entry_amount(entry(), unit)
	with pytest.raises(error, match="unit"):
		group_entries([entry()], Grouping.PROJECT, unit)


def test_entry_amount_takes_only_an_entry():
	with pytest.raises(TypeError, match="BillableEntry"):
		entry_amount({"seconds": HOUR}, CENT)


# --- the four groupings on a worked example ---------------------------------------------------------------------

EXAMPLE = [
	entry(
		"TS-0003",
		date=datetime.date(2026, 3, 3),
		project="PROJ-ALPHA",
		activity="Review",
		seconds=30 * MINUTE,
	),
	entry(
		"TS-0001", date=datetime.date(2026, 3, 2), project="PROJ-ALPHA", activity="Development", seconds=HOUR
	),
	entry(
		"TS-0002",
		date=datetime.date(2026, 3, 2),
		project="PROJ-BETA",
		activity="Development",
		seconds=2 * HOUR,
	),
	entry(
		"TS-0004",
		date=datetime.date(2026, 3, 4),
		project="PROJ-BETA",
		activity="Development",
		seconds=HOUR,
		rate=Decimal("120.00"),
	),
]


def labels(result: InvoiceLines) -> list[tuple]:
	return [(line.project, line.activity, line.date, line.description, line.rate) for line in result.lines]


def test_per_project_makes_one_line_per_project_and_rate():
	result = group_entries(EXAMPLE, Grouping.PROJECT, CENT)
	assert labels(result) == [
		("PROJ-ALPHA", None, None, None, Decimal("100.00")),
		("PROJ-BETA", None, None, None, Decimal("100.00")),
		("PROJ-BETA", None, None, None, Decimal("120.00")),
	]
	assert [line.entries for line in result.lines] == [("TS-0001", "TS-0003"), ("TS-0002",), ("TS-0004",)]
	assert [line.seconds for line in result.lines] == [90 * MINUTE, 2 * HOUR, HOUR]
	assert [line.quantity for line in result.lines] == [Decimal("1.5"), Decimal(2), Decimal(1)]
	assert [line.amount for line in result.lines] == [Decimal("150.00"), Decimal("200.00"), Decimal("120.00")]
	assert result.total == Decimal("470.00")
	assert result.seconds == 4 * HOUR + 30 * MINUTE


def test_per_activity_makes_one_line_per_activity_and_rate():
	result = group_entries(EXAMPLE, Grouping.ACTIVITY, CENT)
	assert labels(result) == [
		(None, "Development", None, None, Decimal("100.00")),
		(None, "Development", None, None, Decimal("120.00")),
		(None, "Review", None, None, Decimal("100.00")),
	]
	assert [line.entries for line in result.lines] == [("TS-0001", "TS-0002"), ("TS-0004",), ("TS-0003",)]
	assert result.total == Decimal("470.00")


def test_per_project_and_activity_makes_one_line_per_pair_and_rate():
	result = group_entries(EXAMPLE, Grouping.PROJECT_ACTIVITY, CENT)
	assert labels(result) == [
		("PROJ-ALPHA", "Development", None, None, Decimal("100.00")),
		("PROJ-ALPHA", "Review", None, None, Decimal("100.00")),
		("PROJ-BETA", "Development", None, None, Decimal("100.00")),
		("PROJ-BETA", "Development", None, None, Decimal("120.00")),
	]
	assert result.total == Decimal("470.00")


def test_per_entry_makes_one_line_per_entry_in_date_order():
	result = group_entries(EXAMPLE, Grouping.ENTRY, CENT)
	assert [(line.date, line.description, line.entries) for line in result.lines] == [
		(datetime.date(2026, 3, 2), "Invented work", ("TS-0001",)),
		(datetime.date(2026, 3, 2), "Invented work", ("TS-0002",)),
		(datetime.date(2026, 3, 3), "Invented work", ("TS-0003",)),
		(datetime.date(2026, 3, 4), "Invented work", ("TS-0004",)),
	]
	assert all(line.project is None and line.activity is None for line in result.lines)
	assert result.total == Decimal("470.00")


def test_different_items_never_share_a_line():
	entries = [entry("TS-0001", item="CONSULTING"), entry("TS-0002", item="TRAINING")]
	for mode in Grouping:
		result = group_entries(entries, mode, CENT)
		assert [line.item for line in result.lines] == ["CONSULTING", "TRAINING"]


def test_equal_rates_written_differently_share_a_line_with_the_first_entrys_rate():
	# 100 and 100.00 are the same rate; splitting them into two lines would surprise the customer.
	entries = [entry("TS-0002", rate=Decimal("100")), entry("TS-0001", rate=Decimal("100.00"))]
	result = group_entries(entries, Grouping.PROJECT, CENT)
	assert len(result.lines) == 1
	assert str(result.lines[0].rate) == "100.00"


def test_no_entries_give_no_lines_and_a_zero_total_in_the_unit():
	result = group_entries([], Grouping.PROJECT, CENT)
	assert result.lines == ()
	assert (str(result.total), result.seconds) == ("0.00", 0)


def test_a_line_and_the_result_are_immutable():
	result = group_entries(EXAMPLE, Grouping.PROJECT, CENT)
	assert isinstance(result.lines, tuple)
	assert isinstance(result.lines[0], InvoiceLine)
	with pytest.raises(dataclasses.FrozenInstanceError):
		result.total = Decimal(0)
	with pytest.raises(dataclasses.FrozenInstanceError):
		result.lines[0].amount = Decimal(0)


def test_a_line_amount_is_the_sum_of_its_entries_not_quantity_times_rate():
	# Three single seconds at 100 an hour are 0.03 each; quantity times rate would give 0.0833..., or 0.08. The
	# invoice bills each entry as the preview showed it, so the line says 0.09. The draft task decides how ERPNext,
	# which multiplies quantity by rate itself, carries this.
	entries = [entry(f"TS-000{n}", seconds=1) for n in range(1, 4)]
	result = group_entries(entries, Grouping.PROJECT, CENT)
	(line,) = result.lines
	assert line.amount == Decimal("0.09")
	assert (line.quantity * line.rate).quantize(CENT) == Decimal("0.08")


def test_group_entries_refuses_what_is_not_an_entry():
	with pytest.raises(TypeError, match="BillableEntry"):
		group_entries([entry(), {"reference": "TS-0002"}], Grouping.PROJECT, CENT)


def test_group_entries_refuses_a_raw_mode_string():
	# Only a parsed mode is taken, so a stored string is checked in one place, by parse_grouping.
	with pytest.raises(TypeError, match="parse_grouping"):
		group_entries([entry()], "project", CENT)


def test_group_entries_refuses_the_same_entry_twice():
	# Billing one Timesheet twice on one invoice is a bug upstream, never a reason to add it up.
	with pytest.raises(ValueError, match="TS-0001"):
		group_entries([entry("TS-0001"), entry("TS-0001", seconds=60)], Grouping.ENTRY, CENT)


# --- the invariant, over generated entries ----------------------------------------------------------------------

PROJECTS = ["PROJ-ALPHA", "PROJ-BETA", "PROJ-GAMMA", ""]
ACTIVITIES = ["Development", "Review", "Meeting", ""]
ITEMS = ["CONSULTING", "TRAINING", "SUPPORT"]
RATES = [
	Decimal("95.50"),
	Decimal("100"),
	Decimal("100.00"),
	Decimal("120.00"),
	Decimal("87.333"),
	Decimal(0),
]
SEEDS = range(25)
UNITS = [CENT, Decimal("0.05"), Decimal(1)]


def generated(seed: int, rule: RoundingRule) -> list[BillableEntry]:
	# Deterministic per seed, so a failure names a case that can be replayed. Recorded durations carry leftover
	# seconds on purpose; the rule then decides what is billed, as the Frappe layer will before grouping. A seeded,
	# non-cryptographic generator is exactly what a replayable test case needs.
	rng = random.Random(seed)  # noqa: S311
	result = []
	for n in range(rng.randint(1, 40)):
		recorded = rng.choice(
			[rng.randint(0, 10 * HOUR), rng.randint(1, 120), rng.randint(0, 59) * MINUTE + 1]
		)
		result.append(
			entry(
				f"TS-{seed:02d}-{n:03d}",
				date=DAY + datetime.timedelta(days=rng.randint(0, 27)),
				project=rng.choice(PROJECTS),
				activity=rng.choice(ACTIVITIES),
				item=rng.choice(ITEMS),
				description=rng.choice(["Invented work", "Other invented work", ""]),
				seconds=round_entry(recorded, rule).billed,
				rate=rng.choice(RATES),
			)
		)
	return result


@pytest.mark.parametrize("unit", UNITS)
@pytest.mark.parametrize("rule", list(RoundingRule))
@pytest.mark.parametrize("seed", SEEDS)
def test_every_grouping_yields_the_same_total(seed, rule, unit):
	entries = generated(seed, rule)
	expected = sum((entry_amount(value, unit) for value in entries), unit * 0)
	totals = {mode: group_entries(entries, mode, unit).total for mode in Grouping}
	assert set(totals.values()) == {expected}, totals


@pytest.mark.parametrize("mode", list(Grouping))
@pytest.mark.parametrize("rule", list(RoundingRule))
@pytest.mark.parametrize("seed", SEEDS)
def test_every_entry_lands_on_exactly_one_line_and_nothing_is_lost(seed, rule, mode):
	entries = generated(seed, rule)
	by_reference = {value.reference: value for value in entries}
	result = group_entries(entries, mode, CENT)

	references = [reference for line in result.lines for reference in line.entries]
	assert sorted(references) == sorted(by_reference)
	assert (
		sum(line.seconds for line in result.lines)
		== sum(value.seconds for value in entries)
		== result.seconds
	)
	assert sum((line.amount for line in result.lines), Decimal("0.00")) == result.total

	for line in result.lines:
		members = [by_reference[reference] for reference in line.entries]
		# One line, one rate and one item, whatever the mode.
		assert {value.item for value in members} == {line.item}
		assert {value.rate for value in members} == {line.rate}
		assert line.seconds == sum(value.seconds for value in members)
		assert line.quantity == hours(line.seconds)
		assert line.amount == sum((entry_amount(value, CENT) for value in members), Decimal("0.00"))
		# Entries within a line are in date order, then by reference.
		assert members == sorted(members, key=lambda value: (value.date, value.reference))
		if mode in (Grouping.PROJECT, Grouping.PROJECT_ACTIVITY):
			assert {value.project for value in members} == {line.project}
		if mode in (Grouping.ACTIVITY, Grouping.PROJECT_ACTIVITY):
			assert {value.activity for value in members} == {line.activity}
		if mode is Grouping.ENTRY:
			(only,) = members
			assert (line.date, line.description) == (only.date, only.description)


@pytest.mark.parametrize("mode", list(Grouping))
@pytest.mark.parametrize("seed", SEEDS)
def test_shuffling_the_input_changes_nothing(seed, mode):
	entries = generated(seed, RoundingRule.SIX)
	expected = group_entries(entries, mode, CENT)
	shuffled = list(entries)
	random.Random(1000 + seed).shuffle(shuffled)  # noqa: S311 - a replayable shuffle, not a secret
	assert group_entries(shuffled, mode, CENT) == expected
	assert group_entries(reversed(entries), mode, CENT) == expected


@pytest.mark.parametrize("seed", SEEDS)
def test_a_coarser_grouping_never_has_more_lines_than_a_finer_one(seed):
	entries = generated(seed, RoundingRule.FIFTEEN)
	count = {mode: len(group_entries(entries, mode, CENT).lines) for mode in Grouping}
	assert (
		count[Grouping.PROJECT] <= count[Grouping.PROJECT_ACTIVITY] <= count[Grouping.ENTRY] == len(entries)
	)
	assert count[Grouping.ACTIVITY] <= count[Grouping.PROJECT_ACTIVITY]
