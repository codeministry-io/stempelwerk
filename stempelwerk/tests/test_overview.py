"""The overview of the billing page and its period, checked without a bench.

The page lists every customer for a period with its open hours, amount, entry count and status. Each row is
`build_preview` of that customer, so the list and the preview a user opens from it can never disagree; the tests
below check exactly that over generated customers, together with the totals of the KPI bar and the order.
"""

import dataclasses
import datetime
import json
import random
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import (
	MAX_UNREADABLE,
	CustomerRow,
	CustomerStatus,
	LeftOutReason,
	OpenEntry,
	Overview,
	OverviewTotals,
	Period,
	UnassignedRow,
	UnreadableTimesheet,
	build_overview,
	build_preview,
	calendar_month,
	overview_as_json,
	period_as_json,
	preview_as_json,
	previous_month,
)
from stempelwerk.billing.rounding import RoundedDuration, RoundingRule
from stempelwerk.mapping.rules import MappingKind
from stempelwerk.tests.test_preview import (
	BERLIN,
	CENT,
	HOUR,
	MINUTE,
	MONDAY,
	excluded,
	generated,
	open_entry,
	unmapped,
)

UTC = datetime.UTC
ALPHA = "Customer Alpha"
BETA = "customer beta"
GAMMA = "Customer Gamma"


def no_customer(reference: str, **values) -> OpenEntry:
	# An entry whose Kimai customer has no ERPNext customer yet: unmapped, with the customer named as missing.
	values.setdefault("missing", (MappingKind.CUSTOMER,))
	return unmapped(reference, **values)


def overview(
	by_customer,
	unassigned=(),
	*,
	rule=RoundingRule.FIFTEEN,
	grouping=Grouping.PROJECT,
	unit=CENT,
	zone=BERLIN,
) -> Overview:
	return build_overview(by_customer, unassigned, rule=rule, grouping=grouping, unit=unit, zone=zone)


# --- the period -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
	("today", "first", "last"),
	[
		(datetime.date(2026, 12, 1), datetime.date(2026, 11, 1), datetime.date(2026, 11, 30)),
		(datetime.date(2026, 12, 31), datetime.date(2026, 11, 1), datetime.date(2026, 11, 30)),
		# January looks back into December of the year before.
		(datetime.date(2027, 1, 15), datetime.date(2026, 12, 1), datetime.date(2026, 12, 31)),
		# March looks back to the end of February, in a leap year one day later.
		(datetime.date(2026, 3, 31), datetime.date(2026, 2, 1), datetime.date(2026, 2, 28)),
		(datetime.date(2028, 3, 1), datetime.date(2028, 2, 1), datetime.date(2028, 2, 29)),
	],
)
def test_the_page_opens_on_the_previous_calendar_month(today, first, last):
	assert previous_month(today) == Period(first, last)


def test_the_previous_month_takes_a_date_not_a_datetime():
	# A datetime would leave open in which zone "today" was read; the caller takes the date in the site's zone.
	with pytest.raises(TypeError, match="date"):
		previous_month(datetime.datetime(2026, 12, 1, 9, 0, tzinfo=BERLIN))
	with pytest.raises(TypeError, match="date"):
		previous_month("2026-12-01")


@pytest.mark.parametrize(
	("year", "number", "last"),
	[(2026, 1, 31), (2026, 2, 28), (2028, 2, 29), (2026, 4, 30), (2026, 12, 31)],
)
def test_a_calendar_month_runs_from_its_first_to_its_last_day(year, number, last):
	assert calendar_month(year, number) == Period(
		datetime.date(year, number, 1), datetime.date(year, number, last)
	)


@pytest.mark.parametrize("number", [0, 13, -1])
def test_a_month_number_outside_one_to_twelve_is_refused(number):
	with pytest.raises(ValueError, match="month"):
		calendar_month(2026, number)


@pytest.mark.parametrize(("year", "number"), [(True, 1), (2026, True), (2026.0, 1), (2026, "11")])
def test_year_and_month_must_be_ints(year, number):
	with pytest.raises(TypeError):
		calendar_month(year, number)


def test_a_custom_range_is_inclusive_and_may_be_a_single_day():
	day = datetime.date(2026, 11, 4)
	assert Period(day, day).first == Period(day, day).last == day
	assert Period(datetime.date(2026, 10, 20), datetime.date(2026, 11, 9)).last == datetime.date(2026, 11, 9)


def test_a_range_ending_before_it_starts_is_refused():
	with pytest.raises(ValueError, match="before"):
		Period(datetime.date(2026, 11, 2), datetime.date(2026, 11, 1))


@pytest.mark.parametrize(
	"value",
	[datetime.datetime(2026, 11, 1, tzinfo=BERLIN), "2026-11-01", None],
	ids=["datetime", "text", "none"],
)
def test_the_ends_of_a_period_are_dates(value):
	with pytest.raises(TypeError, match="date"):
		Period(value, datetime.date(2026, 11, 30))
	with pytest.raises(TypeError, match="date"):
		Period(datetime.date(2026, 11, 1), value)


def test_a_period_is_immutable():
	period = calendar_month(2026, 11)
	with pytest.raises(dataclasses.FrozenInstanceError):
		period.first = datetime.date(2026, 10, 1)


def test_an_entry_begun_late_on_the_last_utc_day_belongs_to_the_next_month_in_berlin():
	# 23:30 UTC on 31 October is 00:30 on 1 November in Berlin, after the end of summer time.
	late = datetime.datetime(2026, 10, 31, 23, 30, tzinfo=UTC)
	assert calendar_month(2026, 11).contains(late, BERLIN)
	assert not calendar_month(2026, 10).contains(late, BERLIN)
	# Seen in UTC it is still October: the zone decides, not the offset the instant was written in.
	assert calendar_month(2026, 10).contains(late, ZoneInfo("UTC"))


def test_both_ends_of_a_period_are_included_and_nothing_beyond():
	period = calendar_month(2026, 11)
	first = datetime.datetime(2026, 11, 1, 0, 0, tzinfo=BERLIN)
	after = datetime.datetime(2026, 12, 1, 0, 0, tzinfo=BERLIN)
	tick = datetime.timedelta(microseconds=1)
	assert period.contains(first, BERLIN)
	assert not period.contains(first - tick, BERLIN)
	assert period.contains(after - tick, BERLIN)
	assert not period.contains(after, BERLIN)
	# The same instants written in UTC give the same answers.
	assert period.contains(first.astimezone(UTC), BERLIN)
	assert not period.contains(after.astimezone(UTC), BERLIN)


def test_a_naive_begin_is_refused_by_the_period():
	with pytest.raises(ValueError, match="time zone"):
		calendar_month(2026, 11).contains(datetime.datetime(2026, 11, 3, 9, 0), BERLIN)


def test_the_period_compares_only_a_datetime():
	with pytest.raises(TypeError, match="datetime"):
		calendar_month(2026, 11).contains(datetime.date(2026, 11, 3), BERLIN)


def test_the_period_needs_a_real_zone():
	with pytest.raises(TypeError, match="zone"):
		calendar_month(2026, 11).contains(MONDAY, datetime.timezone(datetime.timedelta(hours=1)))


def test_the_projection_of_a_period_names_its_month_when_it_is_one():
	assert period_as_json(calendar_month(2026, 11)) == {
		"first": "2026-11-01",
		"last": "2026-11-30",
		"month": {"year": 2026, "number": 11},
	}
	custom = Period(datetime.date(2026, 11, 1), datetime.date(2026, 11, 29))
	assert period_as_json(custom) == {"first": "2026-11-01", "last": "2026-11-29", "month": None}
	shifted = Period(datetime.date(2026, 10, 31), datetime.date(2026, 11, 30))
	assert period_as_json(shifted)["month"] is None


# --- the arguments of the overview ------------------------------------------------------------------------------


def test_the_choices_are_checked_even_without_a_customer():
	with pytest.raises(TypeError, match="parse_rule"):
		overview({}, rule="15")
	with pytest.raises(TypeError, match="parse_grouping"):
		overview({}, grouping="project")
	with pytest.raises(ValueError, match="unit"):
		overview({}, unit=Decimal(0))
	with pytest.raises(TypeError, match="zone"):
		overview({}, zone=datetime.UTC)


def test_the_customers_come_as_a_mapping():
	with pytest.raises(TypeError, match="mapping"):
		overview([(ALPHA, [open_entry()])])


@pytest.mark.parametrize("name", ["", "   ", 17, None])
def test_a_customer_name_is_a_non_blank_string(name):
	with pytest.raises((TypeError, ValueError), match="customer"):
		overview({name: []})


def test_an_entry_twice_across_customers_is_refused():
	with pytest.raises(ValueError, match="TS-0001"):
		overview({ALPHA: [open_entry("TS-0001")], BETA: [excluded("TS-0001")]})


def test_an_entry_both_with_a_customer_and_without_one_is_refused():
	with pytest.raises(ValueError, match="TS-0001"):
		overview({ALPHA: [unmapped("TS-0001")]}, [no_customer("TS-0001")])


def test_the_same_entry_twice_without_a_customer_is_refused():
	with pytest.raises(ValueError, match="TS-0001"):
		overview({}, [no_customer("TS-0001"), no_customer("TS-0001")])


def test_anything_but_an_open_entry_without_a_customer_is_refused():
	with pytest.raises(TypeError, match="OpenEntry"):
		overview({}, [{"reference": "TS-0001"}])


@pytest.mark.parametrize(
	"entry",
	[open_entry("TS-0001"), excluded("TS-0001"), unmapped("TS-0001", missing=(MappingKind.PROJECT,))],
	ids=["ready", "excluded", "unmapped-project"],
)
def test_only_an_entry_missing_its_customer_is_taken_as_one_without_a_customer(entry):
	# Filed there by mistake it would vanish from its customer's row and hide that the customer is blocked.
	with pytest.raises(ValueError, match="customer"):
		overview({}, [entry])


def test_an_entry_missing_its_customer_is_refused_under_a_customer():
	# The record says it has no customer, yet it was filed under one: the two cannot both be true.
	with pytest.raises(ValueError, match="customer"):
		overview({ALPHA: [no_customer("TS-0001")]})


# --- a worked example -------------------------------------------------------------------------------------------


def example() -> tuple[dict[str, list[OpenEntry]], list[OpenEntry]]:
	day = datetime.timedelta(days=1)
	by_customer = {
		# Ready: 50 and 80 minutes billed on the 15-minute step as 60 and 90, one excluded, one at zero, one unrated.
		ALPHA: [
			open_entry("TS-0001", begin=MONDAY, seconds=50 * MINUTE),
			open_entry("TS-0002", begin=MONDAY + day, seconds=80 * MINUTE),
			excluded("TS-0003", begin=MONDAY + day),
			open_entry("TS-0004", begin=MONDAY + 2 * day, seconds=0),
			open_entry("TS-0005", begin=MONDAY + 2 * day, rate=None),
		],
		# Blocked: an unmapped entry, though another one would be billable.
		BETA: [
			open_entry("TS-0011", seconds=2 * HOUR, rate=Decimal("90.00")),
			unmapped("TS-0012", begin=MONDAY + day, seconds=30 * MINUTE),
		],
		# Nothing open: only an excluded entry.
		GAMMA: [excluded("TS-0021")],
		"Customer Delta": [],
	}
	unassigned = [
		no_customer("TS-0031", seconds=45 * MINUTE),
		no_customer("TS-0032", seconds=10 * MINUTE + 30, missing=(MappingKind.CUSTOMER, MappingKind.USER)),
	]
	return by_customer, unassigned


def test_conflicts_excluded_entries_and_unreadable_timesheets_are_shown_and_never_priced():
	by_customer, unassigned = example()
	conflict = no_customer(
		"TS-0033", seconds=20 * MINUTE, missing=(MappingKind.CUSTOMER, MappingKind.PROJECT)
	)
	kept_apart = excluded("TS-0041")
	unreadable = [
		UnreadableTimesheet("TS-0052", ALPHA, "references"),
		UnreadableTimesheet("TS-0051", None, "state"),
		UnreadableTimesheet("TS-0053", "Customer Epsilon", "several_time_logs"),
	]
	result = build_overview(
		by_customer,
		[*unassigned, conflict],
		rule=RoundingRule.FIFTEEN,
		grouping=Grouping.PROJECT,
		unit=CENT,
		zone=BERLIN,
		excluded=[kept_apart],
		conflicts={GAMMA: ["TS-0033"]},
		unreadable=unreadable,
	)
	rows = {row.customer: row for row in result.rows}
	# A conflict and an unreadable Timesheet block the customer they name, which keeps its own figures.
	assert (rows[ALPHA].status, rows[ALPHA].unreadable, rows[ALPHA].amount) == (
		CustomerStatus.BLOCKED,
		1,
		Decimal("250.00"),
	)
	assert (rows[GAMMA].status, rows[GAMMA].conflicts) == (CustomerStatus.BLOCKED, 1)
	# A customer named only by an unreadable Timesheet gets a row of its own.
	assert (rows["Customer Epsilon"].status, rows["Customer Epsilon"].entries) == (CustomerStatus.BLOCKED, 0)
	assert result.unassigned == UnassignedRow(
		entries=3, recorded=3330 + 20 * MINUTE, conflicts=1, excluded=1, unreadable=1
	)
	assert [value.timesheet for value in result.unreadable] == ["TS-0051", "TS-0052", "TS-0053"]
	plain = overview_as_json(result)
	assert plain["unassigned_counts"] == {
		"unmapped": 2,
		"conflict": 1,
		"excluded": 1,
		"unreadable": 1,
		"hidden": 0,
	}
	assert plain["unreadable"][0] == {"timesheet": "TS-0051", "customer": None, "reason": "state"}
	assert plain["totals"]["unreadable"] == 3
	assert plain["totals"]["unmapped"] == 4
	row = next(value for value in plain["customers"] if value["customer"] == GAMMA)
	assert row["blocks"] == {"conflict": 1, "unreadable": 0}
	assert "amount" not in plain["unassigned"]


def test_the_overview_names_at_most_a_bounded_number_of_unreadable_timesheets():
	many = [UnreadableTimesheet(f"TS-{number:05}", None, "state") for number in range(MAX_UNREADABLE + 5)]
	plain = overview_as_json(build_overview({}, [], **CHOICES, unreadable=many))
	assert len(plain["unreadable"]) == MAX_UNREADABLE
	assert plain["totals"]["unreadable"] == MAX_UNREADABLE + 5


CHOICES = {"rule": RoundingRule.FIFTEEN, "grouping": Grouping.PROJECT, "unit": CENT, "zone": BERLIN}


@pytest.mark.parametrize(
	("values", "error"),
	[
		({"excluded": ["TS-0041"]}, TypeError),
		({"excluded": [open_entry("TS-0041")]}, ValueError),
		({"excluded": [excluded("TS-0031")]}, ValueError),
		({"conflicts": {GAMMA: ["TS-0099"]}}, ValueError),
		({"conflicts": {GAMMA: ["TS-0031"], ALPHA: ["TS-0031"]}}, ValueError),
		({"conflicts": {" ": ["TS-0031"]}}, ValueError),
		({"unreadable": ["TS-0051"]}, TypeError),
		({"unreadable": [UnreadableTimesheet("TS-0051", None, "state")] * 2}, ValueError),
	],
)
def test_what_the_overview_shows_besides_the_entries_is_checked(values, error):
	by_customer, unassigned = example()
	with pytest.raises(error):
		build_overview(by_customer, unassigned, **CHOICES, **values)


@pytest.mark.parametrize(
	("timesheet", "customer", "reason"), [("", None, "state"), ("TS-1", " ", "state"), ("TS-1", None, "")]
)
def test_an_unreadable_timesheet_names_itself_and_its_reason(timesheet, customer, reason):
	with pytest.raises(ValueError):
		UnreadableTimesheet(timesheet, customer, reason)


def test_the_example_has_one_row_per_customer_blocked_first_then_ready_then_nothing_open():
	result = overview(*example())
	assert all(isinstance(row, CustomerRow) for row in result.rows)
	assert [(row.customer, row.status) for row in result.rows] == [
		(BETA, CustomerStatus.BLOCKED),
		(ALPHA, CustomerStatus.READY),
		("Customer Delta", CustomerStatus.NOTHING_OPEN),
		(GAMMA, CustomerStatus.NOTHING_OPEN),
	]


def test_the_example_row_of_a_ready_customer():
	alpha = overview(*example()).rows[1]
	assert alpha.duration == RoundedDuration(recorded=130 * MINUTE, billed=150 * MINUTE)
	assert alpha.amount == Decimal("250.00")
	assert (alpha.entries, alpha.billed) == (5, 2)
	assert (alpha.unmapped, alpha.excluded, alpha.zero_duration, alpha.no_rate) == (0, 1, 1, 1)


def test_the_example_row_of_a_blocked_customer_still_shows_what_is_billable():
	beta = overview(*example()).rows[0]
	assert beta.status is CustomerStatus.BLOCKED
	assert beta.duration == RoundedDuration(recorded=2 * HOUR, billed=2 * HOUR)
	assert beta.amount == Decimal("180.00")
	assert (beta.entries, beta.billed, beta.unmapped) == (2, 1, 1)


def test_a_customer_without_open_entries_has_an_empty_row_in_the_currency_unit():
	delta = overview(*example()).rows[2]
	assert delta.customer == "Customer Delta"
	assert delta.duration == RoundedDuration(recorded=0, billed=0)
	assert str(delta.amount) == "0.00"
	assert delta.entries == delta.billed == 0


def test_the_entries_without_a_customer_are_counted_and_never_priced():
	result = overview(*example())
	assert isinstance(result.unassigned, UnassignedRow)
	assert result.unassigned.entries == 2
	assert result.unassigned.recorded == 55 * MINUTE + 30
	assert not hasattr(result.unassigned, "amount")


def test_the_example_totals_for_the_kpi_bar():
	totals = overview(*example()).totals
	assert isinstance(totals, OverviewTotals)
	assert totals.duration == RoundedDuration(recorded=250 * MINUTE, billed=270 * MINUTE)
	assert totals.amount == Decimal("430.00")
	assert (totals.ready, totals.blocked, totals.nothing_open) == (1, 1, 2)
	# The unmapped entries of the customers and those without a customer, as the KPI counts them.
	assert totals.unmapped == 3


def test_the_totals_of_nothing_are_zero_in_the_currency_unit():
	result = overview({})
	assert result.rows == ()
	assert result.unassigned == UnassignedRow(entries=0, recorded=0)
	assert str(result.totals.amount) == "0.00"
	assert result.totals.duration == RoundedDuration(recorded=0, billed=0)
	assert (
		result.totals.ready,
		result.totals.blocked,
		result.totals.nothing_open,
		result.totals.unmapped,
	) == (
		0,
		0,
		0,
		0,
	)


def test_customers_with_the_same_status_are_ordered_by_name_ignoring_case():
	result = overview({"beta": [], "Gamma": [], "ALPHA": [], "alpha": [], "Alpha": []})
	# Names equal but for case keep a fixed order of their own, so the list never jumps between two loads.
	assert [row.customer for row in result.rows] == ["ALPHA", "Alpha", "alpha", "beta", "Gamma"]


def test_the_overview_keeps_the_choices_it_was_built_with():
	result = overview({}, rule=RoundingRule.SIX, grouping=Grouping.ACTIVITY, unit=Decimal("0.05"))
	assert (result.rule, result.grouping, result.unit) == (
		RoundingRule.SIX,
		Grouping.ACTIVITY,
		Decimal("0.05"),
	)


def test_the_overview_is_immutable():
	result = overview(*example())
	with pytest.raises(dataclasses.FrozenInstanceError):
		result.rows = ()
	with pytest.raises(dataclasses.FrozenInstanceError):
		result.rows[0].amount = Decimal(0)


def test_iterators_are_read_once_and_completely():
	by_customer, unassigned = example()
	lazy = {name: iter(entries) for name, entries in by_customer.items()}
	assert overview(lazy, iter(unassigned)) == overview(*example())


# --- the invariants over generated customers --------------------------------------------------------------------

NAMES = [
	"Customer Alpha",
	"customer alpha",
	"CUSTOMER BETA",
	"Customer gamma",
	"customer Delta",
	"Customer Epsilon",
]
SEEDS = range(25)


def generated_customers(seed: int) -> tuple[dict[str, list[OpenEntry]], list[OpenEntry]]:
	# The entries of test_preview's generator, dealt out to customers chosen per seed. An entry missing its customer
	# goes where the Frappe layer puts it, among those without one; some customers get nothing at all.
	rng = random.Random(seed)  # noqa: S311 - a replayable case, not a secret
	names = rng.sample(NAMES, rng.randint(0, len(NAMES)))
	by_customer: dict[str, list[OpenEntry]] = {name: [] for name in names}
	unassigned = []
	for entry in generated(seed):
		if MappingKind.CUSTOMER in entry.missing or not names:
			if MappingKind.CUSTOMER not in entry.missing:
				entry = no_customer(entry.reference, begin=entry.begin, seconds=entry.seconds)
			unassigned.append(entry)
		else:
			by_customer[rng.choice(names)].append(entry)
	return by_customer, unassigned


@pytest.mark.parametrize("grouping", list(Grouping))
@pytest.mark.parametrize("rule", list(RoundingRule))
@pytest.mark.parametrize("seed", SEEDS)
def test_every_row_is_what_the_preview_of_that_customer_reports(seed, rule, grouping):
	by_customer, unassigned = generated_customers(seed)
	result = overview(by_customer, unassigned, rule=rule, grouping=grouping)

	assert sorted(row.customer for row in result.rows) == sorted(by_customer)
	for row in result.rows:
		expected = build_preview(
			by_customer[row.customer], rule=rule, grouping=grouping, unit=CENT, zone=BERLIN
		)
		assert row.status is expected.status
		assert row.duration == expected.totals.duration
		assert row.amount == expected.invoice.total
		assert row.billed == len(expected.entries)
		assert row.entries == len(by_customer[row.customer])
		counts = expected.counts
		assert (row.unmapped, row.excluded, row.zero_duration, row.no_rate) == (
			counts[LeftOutReason.UNMAPPED],
			counts[LeftOutReason.EXCLUDED],
			counts[LeftOutReason.ZERO_DURATION],
			counts[LeftOutReason.NO_RATE],
		)

	assert result.unassigned.entries == len(unassigned)
	assert result.unassigned.recorded == sum(entry.seconds for entry in unassigned)


@pytest.mark.parametrize("seed", SEEDS)
def test_the_totals_are_the_sums_of_the_rows(seed):
	result = overview(*generated_customers(seed))
	totals = result.totals
	assert totals.duration.recorded == sum(row.duration.recorded for row in result.rows)
	assert totals.duration.billed == sum(row.duration.billed for row in result.rows)
	assert totals.amount == sum((row.amount for row in result.rows), Decimal("0.00"))
	assert totals.ready == sum(row.status is CustomerStatus.READY for row in result.rows)
	assert totals.blocked == sum(row.status is CustomerStatus.BLOCKED for row in result.rows)
	assert totals.nothing_open == sum(row.status is CustomerStatus.NOTHING_OPEN for row in result.rows)
	assert totals.ready + totals.blocked + totals.nothing_open == len(result.rows)
	assert totals.unmapped == sum(row.unmapped for row in result.rows) + result.unassigned.entries


@pytest.mark.parametrize("seed", SEEDS)
def test_the_rows_are_ordered_by_status_then_name_ignoring_case(seed):
	rows = overview(*generated_customers(seed)).rows
	rank = {CustomerStatus.BLOCKED: 0, CustomerStatus.READY: 1, CustomerStatus.NOTHING_OPEN: 2}
	keys = [(rank[row.status], row.customer.casefold(), row.customer) for row in rows]
	assert keys == sorted(keys)


@pytest.mark.parametrize("seed", SEEDS)
def test_the_input_order_changes_nothing(seed):
	by_customer, unassigned = generated_customers(seed)
	expected = overview(by_customer, unassigned)
	rng = random.Random(2000 + seed)  # noqa: S311 - a replayable shuffle, not a secret
	names = list(by_customer)
	rng.shuffle(names)
	shuffled = {}
	for name in names:
		entries = list(by_customer[name])
		rng.shuffle(entries)
		shuffled[name] = entries
	others = list(unassigned)
	rng.shuffle(others)
	assert overview(shuffled, others) == expected
	assert overview_as_json(overview(shuffled, others)) == overview_as_json(expected)


# --- the plain projection for the page --------------------------------------------------------------------------


def test_the_projection_of_the_example():
	result = overview_as_json(overview(*example()))

	assert (result["rule"], result["grouping"], result["unit"]) == ("15", "project", "0.01")
	assert [row["customer"] for row in result["customers"]] == [BETA, ALPHA, "Customer Delta", GAMMA]
	alpha = result["customers"][1]
	assert alpha["status"] == "ready"
	assert alpha["amount"] == "250.00"
	assert alpha["counts"] == {
		"entries": 5,
		"billed": 2,
		"left_out": 3,
		"unmapped": 0,
		"excluded": 1,
		"zero_duration": 1,
		"no_rate": 1,
		"other_company": 0,
		"stale": 0,
		"hidden": 0,
	}
	assert alpha["duration"]["billed"] == 9000
	assert alpha["duration"]["billed_hours"] == "2.5"
	assert alpha["duration"]["billed_hours_display"] == "2.50"
	assert alpha["duration"]["billed_text"] == "2:30"
	assert alpha["duration"]["recorded_text"] == "2:10"
	assert result["unassigned"] == {
		"entries": 2,
		"recorded": 3330,
		"recorded_text": "0:55:30",
		"recorded_hours": "0.925",
		"recorded_hours_display": "0.93",
	}
	assert result["totals"]["amount"] == "430.00"
	assert result["totals"]["duration"]["billed_hours"] == "4.5"
	assert result["totals"]["customers"] == {"ready": 1, "blocked": 1, "nothing_open": 2}
	assert result["totals"]["unmapped"] == 3
	assert result["totals"]["stale"] == 0


def test_the_projection_of_nothing():
	result = overview_as_json(overview({}))
	assert result["customers"] == []
	assert result["totals"]["amount"] == "0.00"
	assert result["unassigned"]["entries"] == 0


@pytest.mark.parametrize("seed", SEEDS)
def test_the_projection_loses_no_customer_amount_or_count(seed):
	typed = overview(*generated_customers(seed))
	plain = overview_as_json(typed)

	# It survives JSON unchanged, so the page receives exactly this.
	assert json.loads(json.dumps(plain)) == plain
	assert len(plain["customers"]) == len(typed.rows)
	for value, row in zip(plain["customers"], typed.rows, strict=True):
		assert value["customer"] == row.customer
		assert value["status"] == row.status.value
		assert Decimal(value["amount"]) == row.amount
		assert value["duration"]["recorded"] == row.duration.recorded
		assert value["duration"]["billed"] == row.duration.billed
		assert value["counts"]["entries"] == row.entries
		assert value["counts"]["billed"] + value["counts"]["left_out"] == row.entries
	assert Decimal(plain["totals"]["amount"]) == typed.totals.amount
	assert plain["totals"]["duration"]["billed"] == typed.totals.duration.billed
	assert plain["unassigned"]["recorded"] == typed.unassigned.recorded


def test_the_projection_states_no_amount_for_entries_without_a_customer():
	# Nothing unmapped is ever priced, so there is no amount to show, not even zero.
	assert "amount" not in overview_as_json(overview(*example()))["unassigned"]


# --- entries hidden from the user -------------------------------------------------------------------------------

CHOICES = {"rule": RoundingRule.FIFTEEN, "grouping": Grouping.PROJECT, "unit": CENT, "zone": BERLIN}


def test_hidden_entries_block_a_preview_and_are_counted_without_a_word_about_them():
	value = build_preview([open_entry("TS-0001")], hidden=2, **CHOICES)
	assert value.hidden == 2
	assert value.status is CustomerStatus.BLOCKED
	answer = preview_as_json(value)
	assert answer["status"] == "blocked"
	assert answer["counts"]["hidden"] == 2
	# What the user may read is still shown and priced; only the draft is refused (draft_plan.refusal).
	assert answer["counts"]["billed"] == 1
	assert answer["entries"][0]["reference"] == "TS-0001"
	assert preview_as_json(build_preview([open_entry("TS-0001")], **CHOICES))["counts"]["hidden"] == 0
	assert build_preview([], hidden=1, **CHOICES).status is CustomerStatus.BLOCKED


@pytest.mark.parametrize("hidden", [-1, True, 1.0, "1", None])
def test_a_preview_takes_a_whole_number_of_hidden_entries_of_at_least_zero(hidden):
	with pytest.raises((TypeError, ValueError), match="hidden"):
		build_preview([], hidden=hidden, **CHOICES)


def test_a_customer_with_entries_hidden_from_the_user_is_blocked_and_counts_them():
	result = build_overview(
		{ALPHA: [open_entry("TS-0001")], BETA: [open_entry("TS-0002")]},
		[no_customer("TS-0003")],
		hidden={ALPHA: 2, GAMMA: 1, None: 3},
		**CHOICES,
	)
	rows = {row.customer: row for row in result.rows}
	assert (rows[ALPHA].status, rows[ALPHA].hidden, rows[ALPHA].entries) == (CustomerStatus.BLOCKED, 2, 1)
	assert (rows[BETA].status, rows[BETA].hidden) == (CustomerStatus.READY, 0)
	# A customer the user may read but none of whose entries: listed, blocked, nothing of it priced.
	assert (rows[GAMMA].status, rows[GAMMA].hidden, rows[GAMMA].entries) == (CustomerStatus.BLOCKED, 1, 0)
	assert rows[GAMMA].amount == 0
	assert result.unassigned.hidden == 3
	assert (result.totals.hidden, result.totals.blocked, result.totals.ready) == (6, 2, 1)
	answer = overview_as_json(result)
	by_name = {row["customer"]: row for row in answer["customers"]}
	assert (by_name[ALPHA]["status"], by_name[ALPHA]["counts"]["hidden"]) == ("blocked", 2)
	assert by_name[BETA]["counts"]["hidden"] == 0
	assert by_name[GAMMA]["counts"]["hidden"] == 1
	assert answer["totals"]["hidden"] == 6
	assert answer["unassigned_counts"]["hidden"] == 3
	# The amount of what is visible stays as it is: the hidden entries are counted, never priced.
	alone = overview_as_json(overview({ALPHA: [open_entry("TS-0001")]}))["customers"][0]
	assert by_name[ALPHA]["amount"] == alone["amount"]
	assert by_name[ALPHA]["counts"]["entries"] == alone["counts"]["entries"]


def test_without_hidden_entries_every_count_of_them_is_zero():
	answer = overview_as_json(overview({ALPHA: [open_entry("TS-0001")]}))
	assert answer["customers"][0]["counts"]["hidden"] == 0
	assert answer["totals"]["hidden"] == 0
	assert answer["unassigned_counts"]["hidden"] == 0
	assert answer["customers"][0]["status"] == "ready"


@pytest.mark.parametrize(
	"hidden", [{ALPHA: 0}, {ALPHA: -1}, {ALPHA: True}, {ALPHA: 1.0}, {" ": 1}, {None: 0}, [ALPHA]]
)
def test_hidden_entries_are_counted_by_customer_in_whole_numbers_above_zero(hidden):
	with pytest.raises((TypeError, ValueError)):
		build_overview({}, [], hidden=hidden, **CHOICES)
