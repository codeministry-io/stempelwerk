"""The rules for the period, the hours and the numbers of a project, without a bench: what Kimai should hold for a
project of ERPNext, whether that changed since it was sent, what cannot go and why, and what differs from what Kimai
holds. All data is invented."""

from datetime import date, datetime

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
