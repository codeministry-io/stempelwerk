"""The plan of a Sales Invoice draft, checked without a bench: which preview may become a draft, and the item rows
and Timesheet rows it gets. The draft is built from exactly the preview the page shows, so every figure here is
taken from the preview and none is computed a second time. All data is invented."""

import dataclasses
import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from stempelwerk.billing.draft_plan import (
	DraftPlan,
	DraftRefusal,
	ItemRow,
	StoredItem,
	TimesheetRow,
	describe,
	differences,
	no_rate_references,
	plan_draft,
	refusal,
)
from stempelwerk.billing.grouping import Grouping, InvoiceLine, priced_as_erpnext
from stempelwerk.billing.preview import EntryState, OpenEntry, Preview, build_preview
from stempelwerk.billing.rounding import RoundingRule
from stempelwerk.mapping.rules import MappingKind

BERLIN = ZoneInfo("Europe/Berlin")
CENT = Decimal("0.01")
MINUTE = 60
HOUR = 3600


def open_entry(reference: str, **values) -> OpenEntry:
	day = values.pop("day", 2)
	return OpenEntry(
		**{
			"reference": reference,
			"begin": datetime.datetime(2026, 11, day, 9, 0, tzinfo=BERLIN),
			"person": "Invented Person",
			"project": "PROJ-ALPHA",
			"activity": "Development",
			"item": "CONSULTING",
			"description": "Invented work",
			"seconds": HOUR,
			"rate": Decimal("120.00"),
			"state": EntryState.READY,
			**values,
		}
	)


def unmapped(reference: str, **values) -> OpenEntry:
	return open_entry(
		reference, activity="", state=EntryState.UNMAPPED, missing=(MappingKind.ACTIVITY,), **values
	)


def excluded(reference: str, **values) -> OpenEntry:
	return open_entry(reference, state=EntryState.EXCLUDED, exclusion_reason="Invented reason", **values)


def preview(entries, *, rule=RoundingRule.FIFTEEN, grouping=Grouping.PROJECT, **values) -> Preview:
	return build_preview(entries, rule=rule, grouping=grouping, unit=CENT, zone=BERLIN, **values)


READY = [
	open_entry("TS-0001", day=2, seconds=50 * MINUTE),
	open_entry("TS-0002", day=3, seconds=70 * MINUTE, activity="Review"),
	open_entry("TS-0003", day=4, seconds=HOUR, project="PROJ-BETA", description=""),
]


# --- which preview may become a draft ---------------------------------------------------------------------------


def test_the_refusal_codes_are_stable():
	assert [code.value for code in DraftRefusal] == [
		"blocked",
		"nothing_billable",
		"no_rate",
		"settings_incomplete",
		"already_billed",
		"timesheet_not_submittable",
		"no_fiscal_year",
		"no_price_list",
		"price_list_currency",
		"invoice_refused",
		"draft_differs",
	]


def test_a_ready_customer_may_get_a_draft():
	assert refusal(preview(READY)) is None


def test_a_blocked_customer_is_refused_even_with_billable_entries():
	assert refusal(preview([*READY, unmapped("TS-0009")])) is DraftRefusal.BLOCKED


@pytest.mark.parametrize(
	"entries",
	[
		[],
		[excluded("TS-0001")],
		[open_entry("TS-0001", seconds=0)],
	],
)
def test_nothing_billable_is_refused(entries):
	assert refusal(preview(entries)) is DraftRefusal.NOTHING_BILLABLE


def test_a_ready_entry_without_a_rate_refuses_the_whole_draft():
	# Billing the rest would let that work slip to a later invoice unnoticed.
	result = preview([*READY, open_entry("TS-0008", rate=None), open_entry("TS-0007", rate=None)])
	assert refusal(result) is DraftRefusal.NO_RATE
	assert no_rate_references(result) == ("TS-0007", "TS-0008")


def test_a_blocked_customer_is_named_before_a_missing_rate():
	assert refusal(preview([unmapped("TS-0009"), open_entry("TS-0008", rate=None)])) is DraftRefusal.BLOCKED


def test_without_a_rate_and_without_anything_billable_the_missing_rate_is_named():
	assert refusal(preview([open_entry("TS-0008", rate=None)])) is DraftRefusal.NO_RATE


def test_refusal_takes_only_a_preview():
	with pytest.raises(TypeError, match="Preview"):
		refusal({"status": "ready"})


# --- the plan ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("grouping", list(Grouping))
@pytest.mark.parametrize("rule", list(RoundingRule))
def test_the_item_rows_are_the_lines_of_the_preview(rule, grouping):
	result = preview(READY, rule=rule, grouping=grouping)
	plan = plan_draft(result)
	assert isinstance(plan, DraftPlan)
	assert [(row.item, row.quantity, row.rate, row.amount, row.timesheets) for row in plan.items] == [
		(line.item, line.quantity, line.rate, line.amount, line.entries) for line in result.invoice.lines
	]
	assert plan.total == result.invoice.total == sum((row.amount for row in plan.items), Decimal("0.00"))


@pytest.mark.parametrize("rule", list(RoundingRule))
def test_one_timesheet_row_per_billed_entry_with_its_own_hours_and_amount(rule):
	result = preview(READY, rule=rule)
	plan = plan_draft(result)
	assert [row.timesheet for row in plan.timesheets] == ["TS-0001", "TS-0002", "TS-0003"]
	for row, value in zip(plan.timesheets, result.entries, strict=True):
		assert isinstance(row, TimesheetRow)
		price = priced_as_erpnext(
			value.duration.billed,
			value.entry.rate,
			unit=CENT,
			quantity_digits=result.quantity_digits,
			method=result.method,
		)
		assert row.hours == price.quantity
		assert row.amount == value.amount


def test_unmapped_and_excluded_entries_are_never_in_the_plan():
	result = preview([*READY, excluded("TS-0006"), open_entry("TS-0005", seconds=0)])
	plan = plan_draft(result)
	planned = {row.timesheet for row in plan.timesheets} | {
		ref for row in plan.items for ref in row.timesheets
	}
	assert planned == {"TS-0001", "TS-0002", "TS-0003"}


def test_the_plan_follows_the_quantity_digits_of_the_preview():
	result = preview([open_entry("TS-0001", seconds=50 * MINUTE)], rule=RoundingRule.NONE, quantity_digits=2)
	(row,) = plan_draft(result).items
	assert (row.quantity, row.amount) == (Decimal("0.83"), Decimal("99.60"))
	(timesheet,) = plan_draft(result).timesheets
	assert timesheet.hours == Decimal("0.83")


@pytest.mark.parametrize(
	"entries",
	[[], [unmapped("TS-0009"), *READY], [open_entry("TS-0008", rate=None), *READY]],
)
def test_a_refused_preview_has_no_plan(entries):
	with pytest.raises(ValueError, match="no draft"):
		plan_draft(preview(entries))


def test_plan_draft_takes_only_a_preview():
	with pytest.raises(TypeError, match="Preview"):
		plan_draft(READY)


def test_the_plan_is_immutable():
	plan = plan_draft(preview(READY))
	assert isinstance(plan.items, tuple) and isinstance(plan.timesheets, tuple)
	with pytest.raises(dataclasses.FrozenInstanceError):
		plan.items[0].amount = Decimal(0)


# --- the description of an item row -----------------------------------------------------------------------------


def line(**values) -> InvoiceLine:
	return InvoiceLine(
		**{
			"project": None,
			"activity": None,
			"date": None,
			"description": None,
			"item": "CONSULTING",
			"rate": Decimal("120.00"),
			"seconds": HOUR,
			"amount": Decimal("120.00"),
			"entries": ("TS-0001",),
			**values,
		}
	)


@pytest.mark.parametrize(
	("values", "text"),
	[
		({"project": "PROJ-ALPHA"}, "PROJ-ALPHA"),
		({"activity": "Review"}, "Review"),
		({"project": "PROJ-ALPHA", "activity": "Review"}, "PROJ-ALPHA · Review"),
		({"date": datetime.date(2026, 11, 2), "description": "Invented work"}, "2026-11-02 · Invented work"),
		({"date": datetime.date(2026, 11, 2), "description": "  "}, "2026-11-02"),
		({"project": "", "activity": ""}, "CONSULTING"),
		({}, "CONSULTING"),
	],
)
def test_describe_joins_the_label_parts_of_the_line(values, text):
	assert describe(line(**values)) == text


def test_the_item_rows_carry_the_description():
	plan = plan_draft(preview(READY, grouping=Grouping.ENTRY))
	assert [row.description for row in plan.items] == [
		"2026-11-02 · Invented work",
		"2026-11-03 · Invented work",
		"2026-11-04",
	]
	assert all(isinstance(row, ItemRow) for row in plan.items)


# --- what ERPNext stored ----------------------------------------------------------------------------------------


def stored(plan: DraftPlan) -> list[StoredItem]:
	return [StoredItem(row.item, row.quantity, row.rate, row.amount) for row in plan.items]


def test_a_draft_stored_as_planned_has_no_differences():
	plan = plan_draft(preview(READY, grouping=Grouping.ENTRY))
	assert differences(plan, stored(plan)) == ()


def test_a_number_written_differently_is_no_difference():
	plan = plan_draft(preview(READY, grouping=Grouping.ENTRY))
	rows = [dataclasses.replace(row, quantity=row.quantity + Decimal("0.000")) for row in stored(plan)]
	assert differences(plan, rows) == ()


def test_differences_name_the_rows_that_differ_counted_from_one():
	plan = plan_draft(preview(READY, grouping=Grouping.ENTRY))
	rows = stored(plan)
	rows[1] = dataclasses.replace(rows[1], amount=rows[1].amount + CENT)
	assert differences(plan, rows) == (2,)
	rows[2] = dataclasses.replace(rows[2], item="TRAINING")
	assert differences(plan, rows) == (2, 3)


def test_a_missing_or_an_extra_row_is_a_difference():
	plan = plan_draft(preview(READY, grouping=Grouping.ENTRY))
	rows = stored(plan)
	assert differences(plan, rows[:2]) == (3,)
	assert differences(plan, [*rows, rows[0]]) == (4,)


def test_differences_take_only_stored_items():
	plan = plan_draft(preview(READY))
	with pytest.raises(TypeError, match="StoredItem"):
		differences(plan, [("CONSULTING", Decimal(1), Decimal(1), Decimal(1))])
