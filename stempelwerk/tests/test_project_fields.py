"""The rules for the period, the hours and the numbers of a project, without a bench: what Kimai should hold for a
project of ERPNext, whether that changed since it was sent, what cannot go and why, and what differs from what Kimai
holds. All data is invented."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from stempelwerk.kimai.records import KimaiProjectRecord
from stempelwerk.sync import project_fields
from stempelwerk.sync.project_fields import Blocked, Change, Field, Group, Source, plan, wanted
from stempelwerk.sync.rules import SyncRuleError

FIRST, LAST = date(2026, 3, 1), date(2026, 9, 30)
SOURCE = Source(name="PROJ-0001", start=FIRST, end=LAST)


def held(**fields) -> KimaiProjectRecord:
	"""The project as Kimai holds it, empty but for `fields`, with the hours named."""
	return KimaiProjectRecord(
		**{
			"id": 200,
			"name": "Invented Project",
			"visible": True,
			"customer": 100,
			"time_budget": 0,
			**fields,
		}
	)


def values(source: Source, *groups: Group) -> dict:
	return dict(wanted(source, groups).values)


# --- the groups ---------------------------------------------------------------------------------------------------


def test_each_group_has_the_name_of_its_switch():
	assert [group.switch for group in Group] == [f"sync_project_{group.value}" for group in Group]
	assert Group.PERIOD.switch == "sync_project_period"


def test_without_a_group_nothing_is_wanted_and_nothing_is_sent():
	nothing = wanted(SOURCE, [])

	assert (nothing.values, nothing.fingerprint) == ((), "")
	outcome = plan(nothing, held(start=LAST), {})
	assert (outcome.changes, outcome.blocked, outcome.send, outcome.parts) == ((), (), {}, ())


def test_a_fingerprint_is_the_same_for_the_same_values_whatever_the_order_of_the_groups():
	one = wanted(SOURCE, [Group.PERIOD]).fingerprint

	assert len(one) == 64 and set(one) <= set("0123456789abcdef")
	assert one == wanted(Source(name="PROJ-0001", start=FIRST, end=LAST), {Group.PERIOD}).fingerprint
	assert wanted(SOURCE, list(Group)).fingerprint == wanted(SOURCE, reversed(Group)).fingerprint


# --- the period ---------------------------------------------------------------------------------------------------


def test_the_expected_dates_are_the_period():
	assert values(SOURCE, Group.PERIOD) == {Field.START: FIRST, Field.END: LAST}
	assert values(Source(name="PROJ-0001"), Group.PERIOD) == {Field.START: None, Field.END: None}


def test_another_date_gives_another_fingerprint():
	prints = {
		wanted(source, [Group.PERIOD]).fingerprint
		for source in (
			SOURCE,
			Source(name="PROJ-0001", start=FIRST),
			Source(name="PROJ-0001", end=FIRST),
			Source(name="PROJ-0001"),
		)
	}

	assert len(prints) == 4


def test_a_period_kimai_holds_already_needs_no_request():
	outcome = plan(wanted(SOURCE, [Group.PERIOD]), held(start=FIRST, end=LAST), {})

	assert (outcome.changes, outcome.send, outcome.parts) == ((), {}, ())


def test_a_date_that_differs_is_named_with_the_old_and_the_new_value():
	outcome = plan(wanted(SOURCE, [Group.PERIOD]), held(start=LAST, end=LAST), {})

	assert outcome.changes == (Change(Field.START, LAST, FIRST),)
	assert not outcome.changes[0].clears


def test_an_empty_date_of_erpnext_clears_the_one_of_kimai():
	outcome = plan(wanted(Source(name="PROJ-0001", start=FIRST), [Group.PERIOD]), held(end=LAST), {})

	assert outcome.changes == (Change(Field.START, None, FIRST), Change(Field.END, LAST, None))
	assert [change.clears for change in outcome.changes] == [False, True]


def test_a_request_names_every_date_as_soon_as_one_of_them_differs():
	"""Kimai keeps one time zone for all dates of a project, that of the one set last (docs/kimai.md): a date left out
	could move by a day."""
	outcome = plan(wanted(SOURCE, [Group.PERIOD]), held(start=LAST, end=LAST), {})

	assert outcome.send == {Field.START: FIRST, Field.END: LAST}
	assert outcome.parts == (outcome.send,)


def test_an_end_before_the_start_keeps_both_dates_from_kimai():
	turned = wanted(Source(name="PROJ-0001", start=LAST, end=FIRST), [Group.PERIOD])

	outcome = plan(turned, held(), {})

	assert outcome.blocked == (
		Blocked(Field.START, LAST, project_fields.END_BEFORE_START),
		Blocked(Field.END, FIRST, project_fields.END_BEFORE_START),
	)
	assert (outcome.changes, outcome.send) == ((), {})
	one_day = wanted(Source(name="PROJ-0001", start=FIRST, end=FIRST), [Group.PERIOD])
	assert plan(one_day, held(), {}).blocked == ()


@pytest.mark.parametrize("value", ["2026-03-01", datetime(2026, 3, 1), 20260301, ""])
def test_a_date_that_is_none_is_refused_and_not_shown(value):
	for source in (Source(name="PROJ-0001", start=value), Source(name="PROJ-0001", end=value)):
		with pytest.raises(SyncRuleError) as refused:
			wanted(source, [Group.PERIOD])
		assert refused.value.code == project_fields.VALUE_UNREADABLE


def test_what_a_group_that_is_off_holds_is_not_even_read():
	assert values(Source(name="PROJ-0001", start="soon")) == {}


# --- the hours ----------------------------------------------------------------------------------------------------


def hours(budget: object, *, monthly: bool = False) -> Source:
	return Source(name="PROJ-0001", hours=budget, monthly=monthly)


@pytest.mark.parametrize(
	("budget", "seconds"),
	[
		(12.5, 45000),
		(8.2, 29520),
		(0.1, 360),
		(1, 3600),
		(Decimal("0.25"), 900),
		# To the minute, half a minute up: 20 seconds down, 40 up, and a third of an hour with three decimals.
		(1.005555, 3600),
		(1.0112, 3660),
		(0.333, 1200),
		(Decimal("0.0083333"), 0),
		(Decimal("0.025"), 120),
		(596000, 2145600000),
	],
)
def test_hours_become_seconds_to_the_minute(budget, seconds):
	assert values(hours(budget), Group.HOURS)[Field.TIME_BUDGET] == seconds


def test_the_budget_counts_for_the_whole_project_or_per_month():
	assert values(hours(10), Group.HOURS) == {Field.TIME_BUDGET: 36000, Field.BUDGET_TYPE: None}
	assert values(hours(10, monthly=True), Group.HOURS) == {
		Field.TIME_BUDGET: 36000,
		Field.BUDGET_TYPE: "month",
	}


@pytest.mark.parametrize("budget", [None, 0, 0.0, 0.001])
@pytest.mark.parametrize("monthly", [False, True])
def test_no_hours_are_zero_and_leave_the_type_alone(budget, monthly):
	"""The type counts for a budget of money as well, which a person may keep in Kimai by hand."""
	empty = wanted(hours(budget, monthly=monthly), [Group.HOURS])

	outcome = plan(empty, held(time_budget=3600, budget_type="month"), {})

	assert dict(empty.values) == {Field.TIME_BUDGET: 0}
	assert outcome.send == {Field.TIME_BUDGET: 0}
	assert outcome.changes == (Change(Field.TIME_BUDGET, 3600, 0),)
	assert outcome.changes[0].clears
	assert plan(empty, held(budget_type="month"), {}).changes == ()


def test_another_type_is_a_change_that_clears_nothing():
	target = wanted(hours(1), [Group.HOURS])

	outcome = plan(target, held(time_budget=3600, budget_type="month"), {})

	assert outcome.changes == (Change(Field.BUDGET_TYPE, "month", None),)
	assert not outcome.changes[0].clears
	assert outcome.send == {Field.TIME_BUDGET: 3600, Field.BUDGET_TYPE: None}


def test_hours_that_differ_by_seconds_are_a_change():
	outcome = plan(wanted(hours(1), [Group.HOURS]), held(time_budget=3601), {})

	assert outcome.changes == (Change(Field.TIME_BUDGET, 3601, 3600),)


def test_hours_kimai_does_not_name_cannot_go_and_keep_nothing_else():
	"""Kimai leaves the hours out when the token's user may not change them, and would refuse the whole request."""
	both = Source(name="PROJ-0001", start=FIRST, hours=1)

	outcome = plan(wanted(both, [Group.PERIOD, Group.HOURS]), held(time_budget=None), {})

	assert outcome.blocked == (
		Blocked(Field.TIME_BUDGET, 3600, project_fields.TIME_RIGHT_MISSING),
		Blocked(Field.BUDGET_TYPE, None, project_fields.TIME_RIGHT_MISSING),
	)
	assert outcome.send == {Field.START: FIRST, Field.END: None}
	assert plan(wanted(both, [Group.PERIOD]), held(time_budget=None), {}).blocked == ()


@pytest.mark.parametrize("budget", [-1, 596000.02])
def test_hours_below_none_and_beyond_the_range_of_kimai_cannot_go(budget):
	outcome = plan(wanted(hours(budget), [Group.HOURS]), held(), {})

	assert {blocked.reason for blocked in outcome.blocked} == {project_fields.HOURS_OUT_OF_RANGE}
	assert [blocked.field for blocked in outcome.blocked] == [Field.TIME_BUDGET, Field.BUDGET_TYPE]
	assert outcome.send == {}


@pytest.mark.parametrize("budget", ["12", True, float("nan"), float("inf"), Decimal("NaN"), [1]])
def test_hours_that_are_no_number_are_refused(budget):
	with pytest.raises(SyncRuleError) as refused:
		wanted(hours(budget), [Group.HOURS])

	assert refused.value.code == project_fields.VALUE_UNREADABLE


def test_each_group_changes_the_fingerprint_and_a_group_that_is_off_never_does():
	full = Source(name="PROJ-0001", start=FIRST, hours=5)

	assert (
		wanted(full, [Group.PERIOD]).fingerprint
		== wanted(Source(name="PROJ-0001", start=FIRST, hours=9, monthly=True), [Group.PERIOD]).fingerprint
	)
	assert len({wanted(full, on).fingerprint for on in ([], [Group.PERIOD], [Group.HOURS], list(Group))}) == 4
	# Switching a group on counts even when the project has nothing for it: Kimai may hold something to clear.
	bare = Source(name="PROJ-0001")
	assert wanted(bare, [Group.PERIOD]).fingerprint != wanted(bare, [Group.PERIOD, Group.HOURS]).fingerprint


def test_a_refused_request_is_split_into_the_dates_and_the_hours():
	target = wanted(Source(name="PROJ-0001", start=FIRST, end=LAST, hours=1), [Group.PERIOD, Group.HOURS])

	assert plan(target, held(), {}).parts == (
		{Field.START: FIRST, Field.END: LAST},
		{Field.TIME_BUDGET: 3600, Field.BUDGET_TYPE: None},
	)
	assert plan(target, held(start=FIRST, end=LAST), {}).parts == (
		{Field.TIME_BUDGET: 3600, Field.BUDGET_TYPE: None},
	)
