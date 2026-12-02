"""The plan of a Sales Invoice draft, checked without a bench: which preview may become a draft, and the item rows
and Timesheet rows it gets. The draft is built from exactly the preview the page shows, so every figure here is
taken from the preview and none is computed a second time. All data is invented."""

import dataclasses
import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from stempelwerk.api_contract import MAX_REASON
from stempelwerk.billing.draft_plan import (
	Change,
	ChangeRefusal,
	ChangeRefused,
	DraftPlan,
	DraftRefusal,
	ItemRow,
	Refused,
	Step,
	StoredItem,
	StoredTimesheet,
	TimesheetRow,
	decide,
	describe,
	differences,
	exclusion_reason,
	no_rate_references,
	other_company_references,
	permitted_rows,
	plan_change,
	plan_draft,
	refusal,
	refuse_unpermitted,
	take_back_refusal,
	targets_changed,
	unpermitted,
)
from stempelwerk.billing.grouping import Grouping, InvoiceLine, priced_as_erpnext
from stempelwerk.billing.preview import EntryState, OpenEntry, Preview, build_preview
from stempelwerk.billing.rounding import RoundingRule
from stempelwerk.kimai.fetch_rules import Resolution
from stempelwerk.mapping.rules import MappingKind
from stempelwerk.timesheet_fields import State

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
		"report_differs",
		"no_report",
		"other_company",
		"not_permitted",
		"hidden_entries",
	]


def test_entries_hidden_from_the_user_refuse_the_draft_before_anything_else():
	other_company = dataclasses.replace(READY[0], reference="TS-0009", other_company=True)
	assert refusal(preview(READY, hidden=1)) is DraftRefusal.HIDDEN_ENTRIES
	assert (
		refusal(preview([*READY, other_company, unmapped("TS-0010")], hidden=3))
		is DraftRefusal.HIDDEN_ENTRIES
	)
	assert refusal(preview([], hidden=1)) is DraftRefusal.HIDDEN_ENTRIES
	assert refusal(preview(READY, hidden=0)) is None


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


# --- excluding entries and taking them back in ------------------------------------------------------------------


def kept(name: str = "TS-0001", **values) -> StoredTimesheet:
	"""A Timesheet as the fetch keeps an open Kimai entry: a draft with a Kimai id, Ready, on no invoice."""
	return StoredTimesheet(
		**{"name": name, "kimai_id": "41", "docstatus": 0, "state": "Ready", "on_invoice": False, **values}
	)


@pytest.mark.parametrize("state", ["Ready", "Unmapped", "Excluded"])
@pytest.mark.parametrize("docstatus", [0, 1])
def test_every_open_entry_may_be_excluded_and_an_excluded_one_takes_the_new_reason(state, docstatus):
	# An Unmapped entry too: a bookkeeper sets aside an entry that will never be mapped. A submitted Timesheet whose
	# draft invoice was deleted is open again and may be set aside as well.
	assert decide(kept(state=state, docstatus=docstatus), Change.EXCLUDE) is Step.EXCLUDE


@pytest.mark.parametrize("docstatus", [0, 1])
def test_including_an_excluded_entry_resolves_it_again(docstatus):
	assert decide(kept(state="Excluded", docstatus=docstatus), Change.INCLUDE) is Step.RESOLVE


@pytest.mark.parametrize("state", ["Ready", "Unmapped"])
def test_including_an_entry_that_is_not_excluded_keeps_it_as_it_is(state):
	assert decide(kept(state=state), Change.INCLUDE) is Step.KEEP


@pytest.mark.parametrize("change", list(Change))
@pytest.mark.parametrize(
	("values", "code"),
	[
		({"kimai_id": None}, ChangeRefusal.NOT_FROM_KIMAI),
		({"kimai_id": ""}, ChangeRefusal.NOT_FROM_KIMAI),
		({"kimai_id": "  "}, ChangeRefusal.NOT_FROM_KIMAI),
		({"docstatus": 2}, ChangeRefusal.CANCELLED),
		({"docstatus": 2, "on_invoice": True}, ChangeRefusal.CANCELLED),
		({"on_invoice": True}, ChangeRefusal.ON_INVOICE),
		({"on_invoice": True, "docstatus": 1, "state": "Excluded"}, ChangeRefusal.ON_INVOICE),
		({"state": None}, ChangeRefusal.UNKNOWN_STATE),
		({"state": ""}, ChangeRefusal.UNKNOWN_STATE),
		({"state": "Billed"}, ChangeRefusal.UNKNOWN_STATE),
	],
)
def test_what_is_not_an_open_entry_from_kimai_is_refused_with_a_stable_code(values, code, change):
	assert decide(kept(**values), change) is code


def test_the_change_is_taken_by_its_value():
	assert decide(kept(), "exclude") is Step.EXCLUDE
	assert decide(kept(state="Excluded"), "include") is Step.RESOLVE
	with pytest.raises(ValueError):
		decide(kept(), "delete")


def test_decide_takes_only_a_stored_timesheet_with_a_known_docstatus():
	with pytest.raises(TypeError, match="StoredTimesheet"):
		decide({"name": "TS-0001"}, Change.EXCLUDE)
	with pytest.raises(ValueError, match="docstatus"):
		decide(kept(docstatus=3), Change.EXCLUDE)


def test_the_plan_answers_each_name_once_in_the_order_asked():
	rows = [kept("TS-0002", state="Excluded"), kept("TS-0001"), kept("TS-0003", state="Unmapped")]
	assert plan_change(("TS-0002", "TS-0001"), rows, Change.INCLUDE) == (
		("TS-0002", Step.RESOLVE),
		("TS-0001", Step.KEEP),
	)
	assert plan_change(["TS-0003"], rows, "exclude") == (("TS-0003", Step.EXCLUDE),)


def test_one_refused_name_refuses_the_whole_list_and_each_refused_name_is_named_with_its_code():
	rows = [kept("TS-0001"), kept("TS-0002", docstatus=2), kept("TS-0003", on_invoice=True)]
	with pytest.raises(ChangeRefused) as caught:
		plan_change(("TS-0004", "TS-0003", "TS-0001", "TS-0002"), rows, Change.EXCLUDE)
	assert caught.value.refused == (
		Refused("TS-0002", ChangeRefusal.CANCELLED),
		Refused("TS-0003", ChangeRefusal.ON_INVOICE),
		Refused("TS-0004", ChangeRefusal.NOT_FOUND),
	)
	# The code of the error is the one of the first refused name, so a caller with room for one code gets a stable one.
	assert caught.value.refusal is ChangeRefusal.CANCELLED
	assert "TS-0004: not_found" in str(caught.value)
	assert "TS-0001" not in str(caught.value)


def test_the_plan_takes_only_stored_timesheets():
	with pytest.raises(TypeError, match="StoredTimesheet"):
		plan_change(("TS-0001",), [("TS-0001", "41", 0, "Ready", False)], Change.EXCLUDE)


def test_a_refusal_of_names_needs_at_least_one_name():
	with pytest.raises(ValueError, match="at least one"):
		ChangeRefused.of([])


def test_a_refusal_of_the_request_names_no_timesheet():
	error = ChangeRefused(ChangeRefusal.NO_REASON)
	assert (error.refusal, error.refused) == (ChangeRefusal.NO_REASON, ())
	assert str(error) == "no_reason"


def test_the_reason_is_kept_trimmed():
	assert exclusion_reason("  Invented goodwill: second visit not billed \n") == (
		"Invented goodwill: second visit not billed"
	)
	assert exclusion_reason("x" * MAX_REASON) == "x" * MAX_REASON


@pytest.mark.parametrize("value", [None, "", "   ", "\n\t", 7, ["Invented reason"]])
def test_without_a_reason_nothing_is_excluded(value):
	with pytest.raises(ChangeRefused) as caught:
		exclusion_reason(value)
	assert caught.value.refusal is ChangeRefusal.NO_REASON


def test_a_reason_longer_than_its_field_is_refused():
	with pytest.raises(ChangeRefused) as caught:
		exclusion_reason(" " + "x" * (MAX_REASON + 1))
	assert caught.value.refusal is ChangeRefusal.REASON_TOO_LONG


def resolution(**values) -> Resolution:
	return Resolution(
		**{
			"employee": "HR-EMP-00001",
			"customer": "Invented Customer",
			"company": "Invented Company",
			"state": State.READY,
			"missing_part": "",
			"activity_type": "Invented Consulting",
			"project": "PROJ-0001",
			**values,
		}
	)


def stored_values(**values) -> dict:
	"""The values fetch.stored_values reads from an excluded Timesheet; the database gives None for empty text."""
	return {
		"employee": "HR-EMP-00001",
		"customer": "Invented Customer",
		"company": "Invented Company",
		"state": "Excluded",
		"missing_part": None,
		"activity_type": "Invented Consulting",
		"project": "PROJ-0001",
		**values,
	}


def test_only_the_state_and_the_missing_part_changing_is_no_change_of_targets():
	assert not targets_changed(resolution(), stored_values())
	assert not targets_changed(
		resolution(state=State.UNMAPPED, missing_part="User", employee=None), stored_values(employee="")
	)


@pytest.mark.parametrize("target", ["employee", "customer", "company", "activity_type", "project"])
def test_any_other_target_is_a_change(target):
	assert targets_changed(resolution(), stored_values(**{target: "Invented Other"}))


def test_a_draft_is_taken_back_with_whatever_the_mapping_says_now():
	assert take_back_refusal(submitted=False, logs=1, resolution=resolution(), stored=stored_values()) is None
	assert (
		take_back_refusal(
			submitted=False, logs=1, resolution=resolution(project="PROJ-0002"), stored=stored_values()
		)
		is None
	)


def test_a_submitted_timesheet_is_taken_back_only_while_the_mapping_still_names_its_targets():
	# A submitted Timesheet cannot take new targets; billing it with the old ones would contradict the mapping.
	assert take_back_refusal(submitted=True, logs=1, resolution=resolution(), stored=stored_values()) is None
	assert (
		take_back_refusal(
			submitted=True, logs=1, resolution=resolution(project="PROJ-0002"), stored=stored_values()
		)
		is ChangeRefusal.TARGETS_FIXED
	)
	assert (
		take_back_refusal(submitted=True, logs=1, resolution=resolution(), stored={})
		is ChangeRefusal.TARGETS_FIXED
	)


@pytest.mark.parametrize("submitted", [False, True])
@pytest.mark.parametrize("logs", [0, 2])
def test_a_timesheet_without_exactly_the_one_time_log_the_app_writes_is_not_taken_back(submitted, logs):
	assert (
		take_back_refusal(submitted=submitted, logs=logs, resolution=resolution(), stored=stored_values())
		is ChangeRefusal.UNREADABLE
	)


# --- another company ------------------------------------------------------------------------------------------


def test_a_preview_with_an_entry_of_another_company_is_refused_with_its_own_code():
	result = build_preview(
		[open_entry("TS-A"), open_entry("TS-B", other_company=True), unmapped("TS-C")],
		rule=RoundingRule("none"),
		grouping=Grouping("entry"),
		unit=CENT,
		zone=BERLIN,
	)
	assert refusal(result) is DraftRefusal.OTHER_COMPANY
	assert DraftRefusal.OTHER_COMPANY.value == "other_company"
	assert other_company_references(result) == ("TS-B",)


# --- what the calling user may read and write ------------------------------------------------------------------

PERMISSION_ROWS = [
	{"name": "TS-0001", "customer": "Invented Customer A"},
	{"name": "TS-0002", "customer": "Invented Customer B"},
	{"name": "TS-0001", "customer": "Invented Customer A"},
	{"name": "TS-0003", "customer": None},
]


def test_only_the_rows_of_permitted_names_are_kept_in_their_order():
	assert permitted_rows(PERMISSION_ROWS, ["TS-0003", "TS-0001"]) == [
		PERMISSION_ROWS[0],
		PERMISSION_ROWS[2],
		PERMISSION_ROWS[3],
	]


def test_every_row_is_kept_when_every_name_is_permitted():
	assert permitted_rows(PERMISSION_ROWS, ("TS-0001", "TS-0002", "TS-0003")) == PERMISSION_ROWS


def test_no_row_is_kept_when_nothing_is_permitted():
	assert permitted_rows(PERMISSION_ROWS, []) == []


def test_the_rows_may_be_keyed_by_another_column():
	rows = [{"customer": "Invented Customer A"}, {"customer": "Invented Customer B"}]
	assert permitted_rows(rows, {"Invented Customer B"}, key="customer") == [rows[1]]


def test_the_unpermitted_names_are_sorted_and_named_once():
	assert unpermitted(["TS-0003", "TS-0001", "TS-0003", "TS-0002"], ["TS-0002"]) == ("TS-0001", "TS-0003")


def test_nothing_is_unpermitted_when_every_name_is_permitted():
	assert unpermitted(["TS-0001"], ["TS-0001", "TS-0009"]) == ()


def test_the_refusal_names_every_unpermitted_timesheet_with_the_one_code():
	with pytest.raises(ChangeRefused) as caught:
		refuse_unpermitted(["TS-0002", "TS-0001", "TS-0003"], ["TS-0003"])
	assert caught.value.refusal is ChangeRefusal.NOT_PERMITTED
	assert caught.value.refused == (
		Refused("TS-0001", ChangeRefusal.NOT_PERMITTED),
		Refused("TS-0002", ChangeRefusal.NOT_PERMITTED),
	)


def test_no_refusal_when_every_timesheet_is_permitted():
	assert refuse_unpermitted(["TS-0001"], ["TS-0001"]) is None


def test_the_draft_and_the_change_refuse_with_the_same_stable_code():
	assert ChangeRefusal.NOT_PERMITTED.value == DraftRefusal.NOT_PERMITTED.value == "not_permitted"
