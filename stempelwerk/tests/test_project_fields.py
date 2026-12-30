"""The rules for the period, the hours and the numbers of a project, without a bench: what Kimai should hold for a
project of ERPNext, whether that changed since it was sent, what cannot go and why, and what differs from what Kimai
holds. All data is invented."""

import json
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from stempelwerk.kimai.client import KimaiClient
from stempelwerk.kimai.records import KimaiProjectRecord
from stempelwerk.sync import project_fields
from stempelwerk.sync.project_fields import (
	Blocked,
	Change,
	Field,
	Group,
	Order,
	Sent,
	Source,
	digests,
	next_step,
	numbers_held,
	plan,
	plans,
	still_due,
	wanted,
)
from stempelwerk.sync.rules import SyncRuleError
from stempelwerk.tests.fake_kimai import BASE_URL, DEFAULT_PERMISSIONS, SYNC_PERMISSIONS, TOKEN, FakeKimai

APP = Path(project_fields.__file__).parents[1]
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


# --- the numbers --------------------------------------------------------------------------------------------------

ORDERED = date(2026, 2, 14)
ORDER = Order(docstatus=1, po_no="PO 4711", po_date=ORDERED)


def ordered(order: Order | None = ORDER, name: str = "PROJ-0001") -> Source:
	return Source(name=name, order=order)


def test_the_name_is_the_number_and_a_submitted_order_gives_its_own():
	assert values(ordered(), Group.NUMBERS) == {
		Field.NUMBER: "PROJ-0001",
		Field.ORDER_NUMBER: "PO 4711",
		Field.ORDER_DATE: ORDERED,
	}


@pytest.mark.parametrize(
	"order",
	[
		None,
		Order(0, "PO 4711", ORDERED),
		Order(2, "PO 4711", ORDERED),
		Order(1),
		Order(1, " \u00a0\u200b\n", None),
	],
)
def test_without_a_submitted_order_its_fields_are_empty_and_clear_those_of_kimai(order):
	target = wanted(ordered(order), [Group.NUMBERS])

	outcome = plan(target, held(number="PROJ-0001", order_number="PO 1", order_date=ORDERED), {})

	assert outcome.changes == (
		Change(Field.ORDER_NUMBER, "PO 1", None),
		Change(Field.ORDER_DATE, ORDERED, None),
	)
	assert outcome.send == {Field.NUMBER: "PROJ-0001", Field.ORDER_NUMBER: None, Field.ORDER_DATE: None}


@pytest.mark.parametrize("docstatus", [0, 1, 2])
def test_the_order_of_another_company_is_named_as_the_reason_and_touches_nothing_in_kimai(docstatus):
	target = wanted(ordered(Order(docstatus, foreign=True)), [Group.NUMBERS])

	outcome = plan(target, held(order_number="PO 1", order_date=ORDERED), {})

	assert outcome.send == {Field.NUMBER: "PROJ-0001"}
	assert outcome.blocked == (
		Blocked(Field.ORDER_NUMBER, None, project_fields.ORDER_OF_OTHER_COMPANY),
		Blocked(Field.ORDER_DATE, None, project_fields.ORDER_OF_OTHER_COMPANY),
	)
	# Taking the order off the project is a change, and clears the fields then.
	assert target.fingerprint != wanted(ordered(None), [Group.NUMBERS]).fingerprint


def test_a_date_that_is_held_back_goes_along_as_kimai_holds_it_so_that_it_does_not_move():
	"""Kimai gives all dates of a project the zone of the request, which moves the day of one that is not named."""
	foreign = wanted(replace(SOURCE, order=Order(1, foreign=True)), [Group.PERIOD, Group.NUMBERS])
	backwards = wanted(replace(SOURCE, start=LAST, end=FIRST, order=ORDER), [Group.PERIOD, Group.NUMBERS])

	first = plan(foreign, held(number="PROJ-0001", order_date=ORDERED), {})
	second = plan(backwards, held(number="PROJ-0001", start=FIRST), {})

	assert first.send == {
		Field.START: FIRST,
		Field.END: LAST,
		Field.NUMBER: "PROJ-0001",
		Field.ORDER_DATE: ORDERED,
	}
	assert first.parts == ({Field.START: FIRST, Field.END: LAST, Field.ORDER_DATE: ORDERED},)
	assert [change.field for change in first.changes] == [Field.START, Field.END]
	assert (second.send[Field.START], second.send[Field.END]) == (FIRST, None)
	assert [change.field for change in second.changes] == [Field.ORDER_NUMBER, Field.ORDER_DATE]


def test_the_plans_of_a_run_know_a_number_that_another_project_of_it_gives_away():
	"""Whichever project the run takes first: the later one, or the next run, finds the number free."""
	names = {1: ("PROJ-0001", "proj-0002"), 2: ("PROJ-0002", "PROJ-0003"), 3: ("PROJ-0003", "0815")}
	targets = {
		number: (wanted(Source(name), [Group.NUMBERS]), held(id=number, number=number_held))
		for number, (name, number_held) in names.items()
	}
	records = [record for _target, record in targets.values()]
	swapped = {
		1: (wanted(Source("PROJ-0001"), [Group.NUMBERS]), held(id=1, number="PROJ-0002")),
		2: (wanted(Source("PROJ-0002"), [Group.NUMBERS]), held(id=2, number="PROJ-0001")),
	}

	free = plans(targets, records)
	kept = plans(targets, [*records, held(id=4, number="PROJ-0003")])
	both = plans(swapped, [record for _target, record in swapped.values()])

	assert [[(one.old, one.new) for one in free[number].changes] for number in free] == [
		[("proj-0002", "PROJ-0001")],
		[("PROJ-0003", "PROJ-0002")],
		[("0815", "PROJ-0003")],
	]
	assert [bool(kept[number].blocked) for number in kept] == [False, False, True]
	assert [one.reason for number in both for one in both[number].blocked] == [
		project_fields.NUMBER_TAKEN
	] * 2


def test_the_plans_of_a_run_leave_everything_but_the_numbers_to_each_project():
	target, record = wanted(FULL, Group), held(end=FIRST)

	assert plans({"one": (target, record)}, [record]) == {"one": plan(target, record, {})}


def test_a_number_a_waiting_project_would_give_away_is_not_free_yet():
	first, second = held(id=1, number="PROJ-0002"), held(id=2)
	targets = {
		"first": (wanted(Source("PROJ-0001"), [Group.NUMBERS]), first),
		"second": (wanted(Source("PROJ-0002"), [Group.NUMBERS]), second),
	}

	found = plans(targets, [first, second], goes=lambda key, _change: key != "first")

	assert [one.reason for one in found["second"].blocked] == [project_fields.NUMBER_TAKEN]
	assert plans(targets, [first, second])["second"].blocked == ()


@pytest.mark.parametrize("group", Group)
def test_each_field_names_the_group_it_is_switched_on_with(group):
	fields = dict(wanted(FULL, [group]).values)

	assert fields
	assert {one.group for one in fields} == {group}


def test_no_date_is_named_while_none_of_them_changes():
	"""Naming one gives all of them the zone of the request, also one of a group that is off."""
	target = wanted(replace(SOURCE, order=ORDER), [Group.NUMBERS])

	outcome = plan(target, held(end=LAST, order_date=ORDERED), {})

	assert outcome.send == {Field.NUMBER: "PROJ-0001", Field.ORDER_NUMBER: "PO 4711"}
	assert outcome.parts == ({Field.NUMBER: "PROJ-0001"}, {Field.ORDER_NUMBER: "PO 4711"})
	assert not outcome.beside


def test_a_plan_says_when_a_date_beside_it_may_move():
	"""The dates share one zone, and a field of a group that is off is not named."""
	numbers = wanted(replace(SOURCE, order=ORDER), [Group.NUMBERS])
	period = wanted(SOURCE, [Group.PERIOD])

	assert plan(numbers, held(end=LAST), {}).beside
	assert plan(period, held(order_date=ORDERED), {}).beside
	assert not plan(numbers, held(), {}).beside
	assert not plan(period, held(start=FIRST, end=LAST, order_date=ORDERED), {}).beside
	assert not plan(wanted(replace(SOURCE, hours=2), [Group.HOURS]), held(end=LAST), {}).beside
	assert not plan(
		wanted(replace(SOURCE, order=ORDER), Group), held(end=LAST, order_date=ORDERED), {}
	).beside


def test_what_is_still_due_names_the_dates_that_were_sent_before_as_kimai_holds_them():
	found = plan(wanted(FULL, Group), held(end=FIRST, order_date=ORDERED), {})

	due = still_due(found, {Field.START})

	assert due.parts == ({Field.START: FIRST, Field.END: FIRST, Field.ORDER_DATE: ORDERED},)
	assert [change.field for change in due.changes] == [Field.START]
	assert still_due(found, {Field.NUMBER}).send == {Field.NUMBER: "PROJ-0001"}


def test_the_order_of_another_company_is_nothing_to_the_other_groups():
	foreign = ordered(Order(1, foreign=True))

	assert wanted(foreign, [Group.PERIOD]) == wanted(ordered(None), [Group.PERIOD])


def test_the_space_around_a_number_counts_no_more_than_in_kimai():
	target = wanted(ordered(Order(1, "\u00a0PO  4711\u200b\t", ORDERED), " PROJ-0001 "), [Group.NUMBERS])

	assert dict(target.values)[Field.ORDER_NUMBER] == "PO  4711"
	trimmed = ordered(Order(1, "PO  4711", ORDERED))
	assert target.fingerprint == wanted(trimmed, [Group.NUMBERS]).fingerprint


def test_an_empty_text_of_kimai_is_no_number():
	target = wanted(ordered(None), [Group.NUMBERS])

	assert plan(target, held(number="PROJ-0001", order_number=""), {}).changes == ()


@pytest.mark.parametrize(
	("name", "reason"),
	[
		("PROJ-00001", None),
		("PROJ-000001", project_fields.NUMBER_TOO_LONG),
		("ÄÖÜ-000001", None),
		("P<1", project_fields.NUMBER_CHARACTERS),
		("P>1", project_fields.NUMBER_CHARACTERS),
		('P"1', project_fields.NUMBER_CHARACTERS),
		("P=1", project_fields.NUMBER_CHARACTERS),
		("P'1&/", None),
	],
)
def test_a_name_kimai_takes_as_no_number_cannot_go(name, reason):
	outcome = plan(wanted(ordered(name=name), [Group.NUMBERS]), held(), {})

	assert outcome.blocked == (() if reason is None else (Blocked(Field.NUMBER, name, reason),))
	# The two fields of the order go all the same.
	assert outcome.send.keys() >= {Field.ORDER_NUMBER, Field.ORDER_DATE}
	assert (Field.NUMBER in outcome.send) is (reason is None)


def test_an_order_number_beyond_fifty_characters_cannot_go_and_is_not_cut():
	fits = wanted(ordered(Order(1, "<" * 50)), [Group.NUMBERS])
	long = wanted(ordered(Order(1, "X" * 51)), [Group.NUMBERS])

	assert plan(fits, held(), {}).blocked == ()
	assert plan(long, held(), {}).blocked == (
		Blocked(Field.ORDER_NUMBER, "X" * 51, project_fields.ORDER_NUMBER_TOO_LONG),
	)


def test_a_number_another_project_of_kimai_has_cannot_go():
	target = wanted(ordered(), [Group.NUMBERS])
	mine, other = held(), held(id=201, number="proj-0001")

	taken = plan(target, mine, numbers_held([mine, other]))
	own = plan(target, held(number="PROJ-0001"), numbers_held([held(number="PROJ-0001"), held(id=202)]))

	assert taken.blocked == (Blocked(Field.NUMBER, "PROJ-0001", project_fields.NUMBER_TAKEN),)
	assert Field.NUMBER not in taken.send
	assert (own.blocked, [change.field for change in own.changes]) == (
		(),
		[Field.ORDER_NUMBER, Field.ORDER_DATE],
	)


def test_a_number_that_is_taken_goes_in_a_request_of_its_own_when_kimai_is_to_decide():
	"""Kimai does not say whether it allows duplicate numbers, and refuses every field of a request for one."""
	target = wanted(FULL, Group)
	numbers = numbers_held([held(id=201, number="PROJ-0001")])

	outcome = plan(target, held(), numbers, ask_taken=True)

	assert outcome.blocked == ()
	assert outcome.apart == {Field.NUMBER: "PROJ-0001"}
	assert set(outcome.send) == set(Field) - {Field.NUMBER}
	assert {Field.NUMBER: "PROJ-0001"} not in outcome.parts
	assert still_due(outcome, {Field.NUMBER}).apart == outcome.apart
	assert still_due(outcome, {Field.START}).apart == {}
	assert plan(target, held(), {}, ask_taken=True).apart == {}
	alone = plan(wanted(ordered(None), [Group.NUMBERS]), held(), numbers, ask_taken=True)
	assert (alone.send, alone.parts, alone.apart) == ({}, (), {Field.NUMBER: "PROJ-0001"})


def test_a_number_two_projects_share_already_is_left_alone():
	"""Kimai allows it with project.allow_duplicate_number; there is nothing to change and nothing to report."""
	mine, other = held(number="PROJ-0001"), held(id=201, number="PROJ-0001")

	outcome = plan(wanted(ordered(None), [Group.NUMBERS]), mine, numbers_held([mine, other]))

	assert (outcome.blocked, outcome.changes) == ((), ())


def test_the_numbers_held_leave_out_projects_without_one():
	assert numbers_held(
		[held(number="A"), held(id=201, number="a"), held(id=202), held(id=203, number="")]
	) == {"a": {200, 201}}


@pytest.mark.parametrize(
	"order", [Order("1"), Order(True), Order(None), Order(1, 4711), Order(1, None, "2026-02-14")]
)
def test_an_order_that_cannot_be_read_is_refused(order):
	with pytest.raises(SyncRuleError) as refused:
		wanted(ordered(order), [Group.NUMBERS])

	assert refused.value.code == project_fields.VALUE_UNREADABLE


@pytest.mark.parametrize("name", ["", " ", None, 12])
def test_a_project_without_a_readable_name_is_refused_and_clears_no_number(name):
	with pytest.raises(SyncRuleError) as refused:
		wanted(ordered(name=name), [Group.NUMBERS])

	assert refused.value.code == project_fields.VALUE_UNREADABLE


# --- all groups ---------------------------------------------------------------------------------------------------

FULL = Source(name="PROJ-0001", start=FIRST, end=LAST, hours=12.5, monthly=True, order=ORDER)


def test_every_date_goes_along_as_soon_as_one_differs():
	target = wanted(FULL, Group)
	there = held(start=FIRST, end=LAST, number="PROJ-0001", order_number="PO 4711", time_budget=45000)
	there = replace(there, budget_type="month")

	outcome = plan(target, there, {})

	assert outcome.changes == (Change(Field.ORDER_DATE, None, ORDERED),)
	assert outcome.send == dict(target.values)
	assert outcome.parts == ({Field.START: FIRST, Field.END: LAST, Field.ORDER_DATE: ORDERED},)


def test_a_refused_request_is_split_so_that_one_field_does_not_keep_the_others():
	assert plan(wanted(FULL, Group), held(), {}).parts == (
		{Field.START: FIRST, Field.END: LAST, Field.ORDER_DATE: ORDERED},
		{Field.TIME_BUDGET: 45000, Field.BUDGET_TYPE: "month"},
		{Field.NUMBER: "PROJ-0001"},
		{Field.ORDER_NUMBER: "PO 4711"},
	)


def test_what_is_planned_arrives_in_kimai_and_leaves_nothing_to_change():
	"""The rule, the client and the fake Kimai together: a second plan finds nothing to send."""
	kimai = FakeKimai(permissions=DEFAULT_PERMISSIONS | SYNC_PERMISSIONS | {"time_project"})
	client = KimaiClient(BASE_URL, TOKEN, transport=kimai.transport())
	kimai.add_project("Invented Other Project", number="0001")
	project = kimai.add_project("Invented Project", number="0002", order_number="old")
	target = wanted(FULL, Group)
	listed = client.projects()

	stored = client.change_project_fields(
		project, plan(target, next(row for row in listed if row.id == project), numbers_held(listed)).send
	)

	assert plan(target, stored, numbers_held(listed)).changes == ()
	again = client.projects()
	assert plan(target, next(row for row in again if row.id == project), numbers_held(again)).send == {}
	for part in plan(wanted(Source(name="PROJ-0001"), Group), stored, {}).parts:
		stored = client.change_project_fields(project, part)
	assert (stored.start, stored.end, stored.order_date, stored.order_number) == (None, None, None, None)
	assert (stored.number, stored.time_budget, stored.budget_type) == ("PROJ-0001", 0, "month")


# --- what waited for Kimai ----------------------------------------------------------------------------------------


def test_of_a_project_that_was_sent_only_the_fields_that_waited_go_later():
	source = Source("PROJ-0001", end=LAST, hours=2, order=Order(1, "X" * 51))
	target = wanted(source, Group)
	theirs = held(end=FIRST, time_budget=None)

	outcome = still_due(plan(target, theirs, {}), {Field.NUMBER})

	assert outcome.send == {Field.NUMBER: "PROJ-0001"}
	assert outcome.parts == ({Field.NUMBER: "PROJ-0001"},)
	# The order number is held back as before; the hours went when the right was there, and nothing waits for them.
	assert [(one.field, one.reason) for one in outcome.blocked] == [
		(Field.ORDER_NUMBER, project_fields.ORDER_NUMBER_TOO_LONG)
	]


# --- what goes next, with "Change in Kimai" on or off ---------------------------------------------------------------

LONG = replace(FULL, order=Order(1, "X" * 51, ORDERED))
FIXED = replace(FULL, order=Order(1, "PO 4711", LAST))


def step(source: Source, sent: Sent, theirs, *, may_change: bool = False, groups=Group):
	target = wanted(source, groups)
	return next_step(plan(target, theirs, {}), target, digests(source, groups), sent, may_change)


def fields_of(changes) -> list[Field]:
	return [change.field for change in changes]


def test_a_project_that_was_there_before_waits_for_the_switch_with_every_value():
	after = step(FULL, Sent(), held())

	assert (after.plan.changes, after.plan.send) == ((), {})
	assert fields_of(after.waits) == [
		change.field for change in plan(wanted(FULL, Group), held(), {}).changes
	]
	on = step(FULL, Sent(), held(), may_change=True)
	assert (on.plan, on.waits) == (plan(wanted(FULL, Group), held(), {}), ())


def test_a_created_project_gets_what_it_never_got_whatever_the_switch_says():
	new = step(FULL, Sent(created=True), held())
	assert (new.waits, set(new.plan.send)) == ((), set(Field))

	# The order number was too long; it is shorter now, and the date of the order, which went, is another one.
	sent = Sent(digests(LONG, Group), created=True, owed=frozenset({Field.ORDER_NUMBER}))
	after = step(FIXED, sent, held(start=LAST, end=LAST, number="PROJ-0001", order_date=ORDERED))
	assert after.plan.send == {Field.ORDER_NUMBER: "PO 4711"}
	assert fields_of(after.waits) == [Field.ORDER_DATE]
	# The period was sent as it is; what Kimai holds of it now is what a person made of it there.
	assert after.looked == {Field.NUMBER, Field.ORDER_NUMBER, Field.ORDER_DATE}


def test_a_group_that_went_on_since_belongs_to_the_create_while_something_of_it_is_owed():
	sent = Sent(digests(LONG, [Group.NUMBERS]), created=True, owed=frozenset({Field.ORDER_NUMBER}))

	assert sent.due(wanted(LONG, Group)) == {
		Field.START,
		Field.END,
		Field.TIME_BUDGET,
		Field.BUDGET_TYPE,
		Field.ORDER_NUMBER,
	}
	assert Sent(digests(LONG, [Group.NUMBERS])).due(wanted(LONG, Group)) == set()


def test_what_waited_in_a_mapping_of_an_earlier_version_is_owed_to_the_create():
	sent = Sent.read("created;waiting=number;numbers=" + digests(FULL, Group)[Group.NUMBERS])

	assert sent.due(wanted(FULL, [Group.NUMBERS])) == {Field.NUMBER}


def test_what_waited_and_was_sent_before_waits_for_the_switch_once_kimai_changed():
	"""The hours went with the create and were changed while the token had lost the right to them."""
	everything = digests(LONG, Group)
	sent = Sent(everything, frozenset({Field.TIME_BUDGET}), True, frozenset({Field.ORDER_NUMBER}))

	after = step(LONG, sent, held(start=FIRST, end=LAST, order_date=ORDERED, budget_type="month"))

	assert (after.plan.changes, fields_of(after.waits)) == ((), [Field.TIME_BUDGET])


def test_a_date_that_waits_is_named_as_kimai_holds_it_and_one_beside_it_is_announced():
	sent = Sent(digests(replace(FULL, end=FIRST), [Group.PERIOD]), created=True)
	source = replace(FULL, end=LAST)
	target = wanted(source, [Group.PERIOD, Group.NUMBERS])
	found = plan(target, held(start=FIRST, end=FIRST), {})

	after = next_step(found, target, digests(source, [Group.PERIOD, Group.NUMBERS]), sent, False)

	assert after.plan.send[Field.END] == FIRST
	assert fields_of(after.waits) == [Field.END]
	period = plan(wanted(FULL, [Group.PERIOD]), held(order_date=ORDERED), {})
	assert still_due(period, {Field.START}).beside
	assert not still_due(period, set()).beside


# --- what a mapping keeps -----------------------------------------------------------------------------------------


def test_what_was_sent_is_kept_for_each_group_and_fits_the_field():
	whole = digests(replace(SOURCE, hours=2, order=ORDER), Group)
	mapping = json.loads((APP / "stempelwerk/doctype/kimai_mapping/kimai_mapping.json").read_text())
	room = next(one for one in mapping["fields"] if one["fieldname"] == "sent_fields_fingerprint")["length"]
	for sent in (
		Sent(),
		Sent(created=True),
		Sent(digests(SOURCE, [Group.PERIOD])),
		Sent(whole, frozenset({Field.TIME_BUDGET, Field.BUDGET_TYPE, Field.NUMBER}), True),
		Sent(
			whole,
			frozenset({Field.TIME_BUDGET, Field.BUDGET_TYPE, Field.NUMBER}),
			True,
			frozenset(Field),
			"0" * 8,
		),
		Sent({}, frozenset(Field), True, frozenset(Field), "0" * 8, whole),
	):
		assert Sent.read(str(sent)) == sent
		assert len(str(sent)) <= room
	assert str(Sent()) == ""
	assert str(Sent(created=True)) == project_fields.CREATED


def test_a_group_that_is_off_keeps_what_was_sent_and_what_is_owed_of_it():
	whole = digests(LONG, Group)
	owed = frozenset({Field.START, Field.END, Field.ORDER_NUMBER})
	sent = Sent(whole, frozenset({Field.NUMBER}), True, owed, True)

	some = sent.for_groups([Group.HOURS])

	assert (some.groups, set(some.off)) == ({Group.HOURS: whole[Group.HOURS]}, {Group.PERIOD, Group.NUMBERS})
	assert some.due(wanted(LONG, [Group.HOURS])) == set()
	again = some.renewed(digests(LONG, [Group.HOURS]), set(), set(), taken="")
	assert Sent.read(str(again)) == again
	assert again.for_groups(Group) == sent
	assert sent.for_groups(Group) == sent
	# A mapping of an earlier version names no fields as owed; there the ones that wait are.
	legacy = Sent.read("created;waiting=number;numbers=1;period=2").for_groups([Group.PERIOD])
	kept = legacy.renewed({Group.PERIOD: "3"}, set(), set(), taken="")
	assert (kept.created, kept.owed, kept.waiting) == (True, {Field.NUMBER}, {Field.NUMBER})
	# What is on is judged anew.
	done = sent.renewed(whole, set(), set(), taken="1")
	assert done == Sent(whole)


def test_what_counts_anew_leaves_out_the_groups_that_are_off():
	whole = digests(LONG, Group)
	sent = Sent(whole, frozenset({Field.NUMBER}), True, frozenset({Field.START, Field.NUMBER}), True)

	assert str(sent.anew(Group)) == project_fields.CREATED
	hours = sent.anew([Group.HOURS])
	assert (hours.groups, set(hours.off)) == ({}, {Group.PERIOD, Group.NUMBERS})
	assert (hours.created, hours.owed, hours.taken) == (True, {Field.START, Field.NUMBER}, "1")
	assert hours.due(wanted(LONG, [Group.HOURS])) == {Field.TIME_BUDGET, Field.BUDGET_TYPE}


def test_what_waits_is_owed_only_where_the_mapping_says_so():
	"""The hours went with the create and changed while the token had lost the right to them."""
	hours = frozenset({Field.TIME_BUDGET, Field.BUDGET_TYPE})
	sent = Sent(digests(LONG, Group), hours, True, frozenset({Field.ORDER_NUMBER}))

	off = Sent.read(str(sent.anew([Group.NUMBERS])))
	assert (off.waiting, off.owed) == (hours, set())
	later = off.renewed(digests(LONG, [Group.NUMBERS]), set(), {Field.ORDER_NUMBER}, taken="")
	assert later.for_groups([Group.HOURS]).due(wanted(LONG, [Group.HOURS])) == set()


def test_a_refused_number_is_known_by_itself():
	mark = wanted(SOURCE, Group).number_mark

	assert len(mark) == 8
	assert mark != wanted(replace(SOURCE, name="PROJ-0002"), Group).number_mark
	assert wanted(SOURCE, [Group.PERIOD]).number_mark == ""


def test_the_type_of_the_hours_is_owed_with_them():
	sent = Sent(digests(SOURCE, [Group.HOURS]), created=True, owed=frozenset({Field.TIME_BUDGET}))

	assert sent.due(wanted(replace(SOURCE, hours=3, monthly=True), [Group.HOURS])) == {
		Field.TIME_BUDGET,
		Field.BUDGET_TYPE,
	}


@pytest.mark.parametrize("stored", [None, "", "a" * 64, "waiting=invented", "other=1;waiting="])
def test_what_no_version_of_the_app_wrote_says_that_nothing_was_sent(stored):
	assert Sent.read(stored) == Sent()


def test_a_group_is_judged_by_its_own_values_whatever_the_others_have():
	sent = Sent(digests(replace(SOURCE, hours=2), Group))
	later = replace(SOURCE, hours=3)

	assert sent.covers(digests(later, [Group.PERIOD, Group.NUMBERS]))
	assert not sent.covers(digests(later, [Group.PERIOD, Group.HOURS]))
	assert not Sent(digests(SOURCE, [Group.PERIOD])).covers(digests(SOURCE, [Group.PERIOD, Group.HOURS]))
