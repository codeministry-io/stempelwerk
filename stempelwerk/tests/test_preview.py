"""The preview of a customer's invoice, checked without a bench. The billing page shows it and the invoice draft is
created from it, so both come from the one pure function `build_preview`: whatever it puts on a line is exactly what
the draft bills, and whatever it leaves out is counted with a stable reason code instead of being billed.
"""

import dataclasses
import datetime
import json
import random
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from stempelwerk.billing.grouping import Grouping, InvoiceLines, entry_amount
from stempelwerk.billing.preview import (
	CustomerStatus,
	EntryState,
	LeftOutEntry,
	LeftOutReason,
	OpenEntry,
	Preview,
	PreviewEntry,
	StaleReason,
	billed_entries,
	build_preview,
	preview_as_json,
)
from stempelwerk.billing.report import ActivityReport, build_report
from stempelwerk.billing.rounding import RoundedDuration, RoundingRule, hours
from stempelwerk.mapping.rules import MappingKind, MissingPart

CENT = Decimal("0.01")
MINUTE = 60
HOUR = 3600
BERLIN = ZoneInfo("Europe/Berlin")
UTC = datetime.UTC
MONDAY = datetime.datetime(2026, 3, 2, 9, 0, tzinfo=BERLIN)


def open_entry(
	reference: str = "TS-0001",
	*,
	begin: datetime.datetime = MONDAY,
	person: str = "Invented Person",
	project: str = "PROJ-ALPHA",
	activity: str = "Development",
	item: str = "CONSULTING",
	description: str = "Invented work",
	seconds: int = HOUR,
	rate: Decimal | None = Decimal("100.00"),
	state: EntryState = EntryState.READY,
	missing: tuple[MappingKind, ...] = (),
	exclusion_reason: str = "",
	other_company: bool = False,
	stale: StaleReason | None = None,
) -> OpenEntry:
	return OpenEntry(
		reference=reference,
		begin=begin,
		person=person,
		project=project,
		activity=activity,
		item=item,
		description=description,
		seconds=seconds,
		rate=rate,
		state=state,
		missing=missing,
		exclusion_reason=exclusion_reason,
		other_company=other_company,
		stale=stale,
	)


def unmapped(reference: str, **values) -> OpenEntry:
	# An unmapped entry typically lacks the very part that is missing, so it is built with that part blank.
	values.setdefault("activity", "")
	values.setdefault("missing", (MappingKind.ACTIVITY,))
	return open_entry(reference, state=EntryState.UNMAPPED, **values)


def excluded(reference: str, **values) -> OpenEntry:
	values.setdefault("exclusion_reason", "Internal meeting, not billed")
	return open_entry(reference, state=EntryState.EXCLUDED, **values)


def preview(
	entries, *, rule=RoundingRule.FIFTEEN, grouping=Grouping.PROJECT, unit=CENT, zone=BERLIN
) -> Preview:
	return build_preview(entries, rule=rule, grouping=grouping, unit=unit, zone=zone)


# --- the closed sets --------------------------------------------------------------------------------------------


def test_the_states_match_the_stored_select_values():
	# The values are what the Timesheet field stores; the Frappe layer builds the state straight from it.
	assert [state.value for state in EntryState] == ["Ready", "Unmapped", "Excluded"]


def test_reasons_and_statuses_are_stable_codes_not_sentences():
	assert [reason.value for reason in LeftOutReason] == [
		"unmapped",
		"excluded",
		"zero_duration",
		"no_rate",
		"other_company",
		"stale",
	]
	assert [stale.value for stale in StaleReason] == ["gone", "changed"]
	assert [status.value for status in CustomerStatus] == ["ready", "blocked", "nothing_open"]


# --- the input value --------------------------------------------------------------------------------------------


def test_an_open_entry_is_immutable():
	value = open_entry()
	with pytest.raises(dataclasses.FrozenInstanceError):
		value.seconds = 0


@pytest.mark.parametrize("reference", ["", "   "])
def test_a_blank_reference_is_refused(reference):
	with pytest.raises(ValueError, match="reference"):
		open_entry(reference)


def test_a_reference_that_is_not_a_string_is_refused():
	with pytest.raises(TypeError, match="reference"):
		open_entry(17)


def test_begin_must_be_a_datetime():
	with pytest.raises(TypeError, match="begin"):
		open_entry(begin=datetime.date(2026, 3, 2))


def test_a_naive_begin_is_refused():
	with pytest.raises(ValueError, match="time zone"):
		open_entry(begin=datetime.datetime(2026, 3, 2, 9, 0))


@pytest.mark.parametrize("name", ["person", "project", "activity", "item", "description", "exclusion_reason"])
def test_every_text_must_be_a_string(name):
	with pytest.raises(TypeError, match=name):
		open_entry(**{name: None})


@pytest.mark.parametrize("seconds", [1.5, True, "3600", None])
def test_seconds_must_be_an_int(seconds):
	with pytest.raises(TypeError, match="seconds"):
		open_entry(seconds=seconds)


def test_negative_seconds_are_refused():
	with pytest.raises(ValueError, match="negative"):
		open_entry(seconds=-1)


@pytest.mark.parametrize("rate", [100.0, 100, "100.00"])
def test_a_rate_that_is_not_a_decimal_is_refused(rate):
	with pytest.raises(TypeError, match="rate"):
		open_entry(rate=rate)


@pytest.mark.parametrize("rate", [Decimal("NaN"), Decimal("Infinity"), Decimal("-0.01")])
def test_a_rate_that_is_not_finite_or_negative_is_refused(rate):
	with pytest.raises(ValueError, match="rate"):
		open_entry(rate=rate)


def test_a_missing_rate_is_accepted_on_input():
	# A rate that is not set is a fact about the entry, reported later as a reason, never a crash of the page.
	assert open_entry(rate=None).rate is None


def test_the_state_must_be_an_entry_state():
	with pytest.raises(TypeError, match="state"):
		open_entry(state="Ready")


@pytest.mark.parametrize("missing", [["Activity"], ("Activity",), [MappingKind.ACTIVITY]])
def test_the_missing_parts_must_be_a_tuple_of_kinds(missing):
	with pytest.raises(TypeError, match="missing"):
		unmapped("TS-0001", missing=missing)


def test_an_unmapped_entry_must_name_what_is_missing():
	with pytest.raises(ValueError, match="missing"):
		unmapped("TS-0001", missing=())


@pytest.mark.parametrize("state", [EntryState.READY, EntryState.EXCLUDED])
def test_only_an_unmapped_entry_has_missing_parts(state):
	with pytest.raises(ValueError, match="missing"):
		open_entry(state=state, missing=(MappingKind.PROJECT,), exclusion_reason="Invented reason")


@pytest.mark.parametrize("reason", ["", "  "])
def test_an_excluded_entry_must_carry_its_reason(reason):
	with pytest.raises(ValueError, match="reason"):
		excluded("TS-0001", exclusion_reason=reason)


@pytest.mark.parametrize("state", [EntryState.READY, EntryState.UNMAPPED])
def test_only_an_excluded_entry_has_an_exclusion_reason(state):
	with pytest.raises(ValueError, match="reason"):
		open_entry(
			state=state, missing=(MappingKind.PROJECT,) * (state is EntryState.UNMAPPED), exclusion_reason="x"
		)


@pytest.mark.parametrize("name", ["person", "project", "activity", "item"])
@pytest.mark.parametrize("value", ["", "  "])
def test_a_ready_entry_has_every_part_the_invoice_and_the_report_need(name, value):
	# "Ready" is only stored once the mapping resolved everything; a ready entry without a project is an
	# inconsistent record and is refused before it could reach an invoice line.
	with pytest.raises(ValueError, match=name):
		open_entry(**{name: value})


def test_an_unmapped_or_excluded_entry_may_lack_those_parts():
	value = unmapped("TS-0001", project="", item="", person="", rate=None, missing=(MappingKind.PROJECT,))
	assert value.project == ""
	assert excluded("TS-0002", item="", activity="").item == ""


# --- the arguments ----------------------------------------------------------------------------------------------


def test_the_rule_must_be_parsed():
	with pytest.raises(TypeError, match="parse_rule"):
		preview([], rule="15")


def test_the_grouping_must_be_parsed():
	with pytest.raises(TypeError, match="parse_grouping"):
		preview([open_entry()], grouping="project")


def test_the_unit_must_be_a_positive_decimal():
	with pytest.raises(ValueError, match="unit"):
		preview([], unit=Decimal(0))


def test_the_zone_must_be_a_real_zone():
	with pytest.raises(TypeError, match="zone"):
		preview([], zone=datetime.timezone(datetime.timedelta(hours=1)))


def test_anything_but_an_open_entry_is_refused():
	with pytest.raises(TypeError, match="OpenEntry"):
		preview([{"reference": "TS-0001"}])


def test_the_same_reference_twice_is_refused_whatever_its_state():
	with pytest.raises(ValueError, match="TS-0001"):
		preview([open_entry("TS-0001"), excluded("TS-0001")])


# --- a worked example -------------------------------------------------------------------------------------------


def example() -> list[OpenEntry]:
	day = datetime.timedelta(days=1)
	return [
		# 50 min, 80 min and 10 min, billed on the 15-minute step as 60, 90 and 15 minutes.
		open_entry("TS-0001", begin=MONDAY, seconds=50 * MINUTE),
		open_entry("TS-0002", begin=MONDAY + day, activity="Review", seconds=80 * MINUTE),
		open_entry("TS-0003", begin=MONDAY + 2 * day, project="PROJ-BETA", seconds=10 * MINUTE),
		unmapped("TS-0004", begin=MONDAY + 3 * day, seconds=2 * HOUR),
		excluded("TS-0005", begin=MONDAY + 4 * day),
		open_entry("TS-0006", begin=MONDAY + 5 * day, seconds=0),
		open_entry("TS-0007", begin=MONDAY + 6 * day, rate=None),
	]


def test_the_example_bills_exactly_the_ready_billable_entries():
	result = preview(example())

	assert isinstance(result.invoice, InvoiceLines)
	assert [(line.project, line.seconds, line.amount, line.entries) for line in result.invoice.lines] == [
		("PROJ-ALPHA", 150 * MINUTE, Decimal("250.00"), ("TS-0001", "TS-0002")),
		("PROJ-BETA", 15 * MINUTE, Decimal("25.00"), ("TS-0003",)),
	]
	assert result.invoice.total == Decimal("275.00")
	assert [value.entry.reference for value in result.entries] == ["TS-0001", "TS-0002", "TS-0003"]
	assert all(isinstance(value, PreviewEntry) for value in result.entries)
	assert [value.duration for value in result.entries] == [
		RoundedDuration(recorded=50 * MINUTE, billed=HOUR),
		RoundedDuration(recorded=80 * MINUTE, billed=90 * MINUTE),
		RoundedDuration(recorded=10 * MINUTE, billed=15 * MINUTE),
	]
	assert [value.amount for value in result.entries] == [
		Decimal("100.00"),
		Decimal("150.00"),
		Decimal("25.00"),
	]


def test_the_example_states_the_rounding_totals_of_the_billed_entries_only():
	totals = preview(example()).totals
	assert (totals.recorded, totals.billed, totals.difference) == (140 * MINUTE, 165 * MINUTE, 25 * MINUTE)
	assert totals.billed_hours == Decimal("2.75")
	assert (totals.recorded_text, totals.billed_text, totals.difference_text) == ("2:20", "2:45", "+0:25")


def test_the_example_reports_what_was_left_out_and_why():
	result = preview(example())
	assert all(isinstance(value, LeftOutEntry) for value in result.left_out)
	assert [(value.entry.reference, value.reason) for value in result.left_out] == [
		("TS-0004", LeftOutReason.UNMAPPED),
		("TS-0005", LeftOutReason.EXCLUDED),
		("TS-0006", LeftOutReason.ZERO_DURATION),
		("TS-0007", LeftOutReason.NO_RATE),
	]
	assert result.left_out[0].entry.missing == (MappingKind.ACTIVITY,)
	assert result.left_out[1].entry.exclusion_reason == "Internal meeting, not billed"
	# A left-out entry still shows its rounded duration, so the page can say what it would have been.
	assert result.left_out[0].duration == RoundedDuration(recorded=2 * HOUR, billed=2 * HOUR)
	assert result.counts == {
		LeftOutReason.UNMAPPED: 1,
		LeftOutReason.EXCLUDED: 1,
		LeftOutReason.ZERO_DURATION: 1,
		LeftOutReason.NO_RATE: 1,
		LeftOutReason.OTHER_COMPANY: 0,
		LeftOutReason.STALE: 0,
	}


def test_the_example_attaches_a_report_over_exactly_the_billed_entries():
	result = preview(example())
	assert isinstance(result.report, ActivityReport)
	assert [row.reference for row in result.report.rows] == ["TS-0001", "TS-0002", "TS-0003"]
	assert result.report.totals.billed == result.invoice.seconds == 165 * MINUTE


@pytest.mark.parametrize("rule", list(RoundingRule))
def test_the_billed_entries_read_back_build_the_report_the_preview_attached(rule):
	"""The print format rebuilds the report from the stored Timesheets and the stored rule; it must be the very
	report the draft was made from."""
	ready = example()[:3]
	result = preview(ready, rule=rule)
	assert build_report(billed_entries(reversed(ready), rule), BERLIN) == result.report


def test_the_billed_entries_take_open_entries_and_a_parsed_rule():
	with pytest.raises(TypeError):
		billed_entries([open_entry()], "15")
	with pytest.raises(TypeError):
		billed_entries(["TS-0001"], RoundingRule.FIFTEEN)


def test_an_unmapped_entry_blocks_the_customer_but_never_reaches_a_line():
	result = preview(example())
	assert result.status is CustomerStatus.BLOCKED
	assert "TS-0004" not in {reference for line in result.invoice.lines for reference in line.entries}


def test_without_the_unmapped_entry_the_customer_is_ready():
	entries = [value for value in example() if value.state is not EntryState.UNMAPPED]
	assert preview(entries).status is CustomerStatus.READY


def test_entries_left_out_for_other_reasons_do_not_block():
	result = preview([open_entry("TS-0001"), excluded("TS-0002"), open_entry("TS-0003", rate=None)])
	assert result.status is CustomerStatus.READY


@pytest.mark.parametrize(
	"entries",
	[
		[],
		[excluded("TS-0001")],
		[open_entry("TS-0001", seconds=0), open_entry("TS-0002", rate=None)],
	],
	ids=["empty", "only-excluded", "nothing-billable"],
)
def test_nothing_billable_means_nothing_open_with_an_empty_invoice_and_no_report(entries):
	result = preview(entries)
	assert result.status is CustomerStatus.NOTHING_OPEN
	assert result.entries == ()
	assert result.invoice.lines == ()
	assert str(result.invoice.total) == "0.00"
	assert result.totals.billed == 0
	# A report of nothing is never attached to an invoice.
	assert result.report is None


def test_an_unmapped_entry_alone_blocks_rather_than_shows_nothing_open():
	assert preview([unmapped("TS-0001")]).status is CustomerStatus.BLOCKED


def test_a_zero_duration_is_reported_before_a_missing_rate():
	# Nothing is billed whatever the rate would be, so the reason names the duration.
	(value,) = preview([open_entry(seconds=0, rate=None)]).left_out
	assert value.reason is LeftOutReason.ZERO_DURATION


def test_a_zero_rate_is_billed_at_zero_and_not_left_out():
	# A rate of zero was set on purpose, for example for goodwill; only a rate that is not set is refused.
	result = preview([open_entry(rate=Decimal(0))])
	assert result.left_out == ()
	assert result.invoice.total == Decimal("0.00")
	assert result.status is CustomerStatus.READY


def test_dates_are_taken_in_the_site_zone():
	# 23:30 UTC on 31 March is 01:30 on 1 April in Berlin, after the switch to summer time.
	late = datetime.datetime(2026, 3, 31, 23, 30, tzinfo=UTC)
	result = preview([open_entry(begin=late)], grouping=Grouping.ENTRY)
	(value,) = result.entries
	assert value.date == datetime.date(2026, 4, 1)
	assert value.begin == late
	assert value.begin.tzinfo == BERLIN
	assert result.invoice.lines[0].date == datetime.date(2026, 4, 1)
	assert result.report.rows[0].date == datetime.date(2026, 4, 1)


def test_entries_and_left_out_are_in_chronological_order_then_by_reference():
	at = datetime.datetime(2026, 3, 2, 8, 0, tzinfo=UTC)
	# The same instant written in another offset still sorts as that instant.
	same = at.astimezone(BERLIN)
	result = preview(
		[
			open_entry("TS-0003", begin=same),
			open_entry("TS-0002", begin=at + datetime.timedelta(minutes=1)),
			open_entry("TS-0001", begin=at),
			excluded("TS-0005", begin=at),
			excluded("TS-0004", begin=at - datetime.timedelta(minutes=1)),
		]
	)
	assert [value.entry.reference for value in result.entries] == ["TS-0001", "TS-0003", "TS-0002"]
	assert [value.entry.reference for value in result.left_out] == ["TS-0004", "TS-0005"]


def test_the_result_keeps_the_choices_it_was_built_with():
	result = preview([], rule=RoundingRule.SIX, grouping=Grouping.ACTIVITY, unit=Decimal("0.05"))
	assert (result.rule, result.grouping, result.unit) == (
		RoundingRule.SIX,
		Grouping.ACTIVITY,
		Decimal("0.05"),
	)


def test_the_result_is_immutable():
	result = preview(example())
	with pytest.raises(dataclasses.FrozenInstanceError):
		result.entries = ()


def test_an_iterator_is_read_once_and_completely():
	assert preview(iter(example())) == preview(example())


# --- the invariants over generated entries ----------------------------------------------------------------------

PROJECTS = ["PROJ-ALPHA", "PROJ-BETA", "PROJ-GAMMA"]
ACTIVITIES = ["Development", "Review", "Meeting"]
ITEMS = ["CONSULTING", "DEVELOPMENT"]
RATES = [Decimal("95.00"), Decimal("100.00"), Decimal("87.333"), Decimal(0), None]
ZONES = [UTC, BERLIN, datetime.timezone(datetime.timedelta(hours=-5))]
STATES = [EntryState.READY] * 6 + [EntryState.UNMAPPED, EntryState.EXCLUDED]
KINDS = list(MappingKind)
SEEDS = range(25)


def generated(seed: int) -> list[OpenEntry]:
	# Deterministic per seed, so a failure names a case that can be replayed; a seeded, non-cryptographic generator
	# is exactly what that needs. Begins are written in several offsets, durations carry leftover seconds and
	# include zero, and some rates are not set, so every reason to leave an entry out occurs.
	rng = random.Random(seed)  # noqa: S311
	result = []
	for n in range(rng.randint(0, 40)):
		state = rng.choice(STATES)
		begin = datetime.datetime(2026, 3, 1, tzinfo=UTC) + datetime.timedelta(
			minutes=rng.randint(0, 31 * 24 * 60)
		)
		values = {
			"begin": begin.astimezone(rng.choice(ZONES)),
			"project": rng.choice(PROJECTS),
			"activity": rng.choice(ACTIVITIES),
			"item": rng.choice(ITEMS),
			"description": rng.choice(["Invented work", "Other invented work", ""]),
			"seconds": rng.choice([0, rng.randint(1, 120), rng.randint(0, 10 * HOUR)]),
			"rate": rng.choice(RATES),
			"state": state,
		}
		if state is EntryState.UNMAPPED:
			values["missing"] = tuple(sorted(rng.sample(KINDS, rng.randint(1, len(KINDS))), key=KINDS.index))
		if state is EntryState.EXCLUDED:
			values["exclusion_reason"] = "Invented reason"
		result.append(open_entry(f"TS-{seed:02d}-{n:03d}", **values))
	return result


# Rates whose product with any multiple of 0.1 h or 0.25 h is a whole number of cents.
FITTING_RATES = {Decimal("95.00"), Decimal("100.00"), Decimal(0)}


def billable(value: OpenEntry) -> bool:
	return value.state is EntryState.READY and value.seconds > 0 and value.rate is not None


@pytest.mark.parametrize("grouping", list(Grouping))
@pytest.mark.parametrize("rule", list(RoundingRule))
@pytest.mark.parametrize("seed", SEEDS)
def test_the_invariants_hold_for_every_rule_and_grouping(seed, rule, grouping):
	entries = generated(seed)
	result = preview(entries, rule=rule, grouping=grouping)
	on_lines = [reference for line in result.invoice.lines for reference in line.entries]

	# The lines carry exactly the ready, billable entries, each once.
	assert sorted(on_lines) == sorted(value.reference for value in entries if billable(value))
	assert sorted(on_lines) == sorted(value.entry.reference for value in result.entries)
	# Nothing unmapped or excluded is ever on a line.
	assert not {value.reference for value in entries if value.state is not EntryState.READY} & set(on_lines)
	# Every entry is either billed or left out, never both and never lost.
	left = [value.entry.reference for value in result.left_out]
	assert sorted(on_lines + left) == sorted(value.reference for value in entries)
	assert sum(result.counts.values()) == len(result.left_out)

	# The seconds of the lines are the billed total, and the report states the same total.
	assert (
		sum(line.seconds for line in result.invoice.lines) == result.invoice.seconds == result.totals.billed
	)
	assert result.totals.recorded == sum(value.duration.recorded for value in result.entries)
	if result.entries:
		assert result.report.totals.billed == result.invoice.seconds
		assert result.report.totals.billed_hours == hours(result.invoice.seconds)
		assert [row.reference for row in result.report.rows] == [
			value.entry.reference for value in result.entries
		]
	else:
		assert result.report is None

	# Changed with the invoice draft (T36): the per-entry amounts summed to the total for every rule and rate. The total
	# is now the sum of the lines as ERPNext prices them (quantity x rate), so the per-entry sum is pinned only where
	# every billed quantity times the rate is a whole number of cents: a 6- or 15-minute step and a fitting rate.
	assert result.invoice.total == sum((line.amount for line in result.invoice.lines), Decimal("0.00"))
	if rule is not RoundingRule.NONE and all(value.entry.rate in FITTING_RATES for value in result.entries):
		assert sum((value.amount for value in result.entries), Decimal("0.00")) == result.invoice.total
	for value in result.entries:
		assert value.amount == entry_amount_of(value)

	expected = (
		CustomerStatus.BLOCKED
		if any(value.state is EntryState.UNMAPPED for value in entries)
		else CustomerStatus.READY
		if result.entries
		else CustomerStatus.NOTHING_OPEN
	)
	assert result.status is expected


def entry_amount_of(value: PreviewEntry) -> Decimal:
	# Recomputed independently from grouping's own per-entry amount, from the billed seconds and the rate.
	from stempelwerk.billing.grouping import BillableEntry

	return entry_amount(
		BillableEntry(
			reference=value.entry.reference,
			date=value.date,
			project=value.entry.project,
			activity=value.entry.activity,
			item=value.entry.item,
			description=value.entry.description,
			seconds=value.duration.billed,
			rate=value.entry.rate,
		),
		CENT,
	)


@pytest.mark.parametrize("grouping", list(Grouping))
@pytest.mark.parametrize("seed", SEEDS)
def test_the_same_entries_in_any_order_give_an_equal_result(seed, grouping):
	entries = generated(seed)
	expected = preview(entries, grouping=grouping)
	shuffled = list(entries)
	random.Random(1000 + seed).shuffle(shuffled)  # noqa: S311 - a replayable shuffle, not a secret
	assert preview(shuffled, grouping=grouping) == expected
	assert preview(reversed(entries), grouping=grouping) == expected
	assert preview_as_json(preview(shuffled, grouping=grouping)) == preview_as_json(expected)


# --- the plain projection for the page --------------------------------------------------------------------------


def test_the_projection_of_the_example():
	result = preview_as_json(preview(example()))

	assert result["status"] == "blocked"
	assert (result["rule"], result["grouping"], result["unit"]) == ("15", "project", "0.01")
	assert result["total"] == "275.00"
	assert result["lines"][0] == {
		"project": "PROJ-ALPHA",
		"activity": None,
		"date": None,
		"description": None,
		"item": "CONSULTING",
		"rate": "100.00",
		"seconds": 9000,
		"quantity": "2.5",
		"quantity_display": "2.50",
		"amount": "250.00",
		"entries": ["TS-0001", "TS-0002"],
	}
	assert result["entries"][0] == {
		"reference": "TS-0001",
		"begin": "2026-03-02T09:00:00+01:00",
		"date": "2026-03-02",
		"person": "Invented Person",
		"project": "PROJ-ALPHA",
		"activity": "Development",
		"item": "CONSULTING",
		"description": "Invented work",
		"rate": "100.00",
		"amount": "100.00",
		"duration": {
			"recorded": 3000,
			"billed": 3600,
			"difference": 600,
			"recorded_text": "0:50",
			"billed_text": "1:00",
			"difference_text": "+0:10",
			"recorded_hours": format(hours(3000), "f"),
			"billed_hours": "1",
			"difference_hours": format(hours(600), "f"),
			"recorded_hours_display": "0.83",
			"billed_hours_display": "1.00",
			"difference_hours_display": "0.17",
		},
	}
	assert result["totals"]["billed"] == 9900
	assert result["totals"]["billed_hours"] == "2.75"
	assert result["totals"]["difference_text"] == "+0:25"
	assert result["counts"] == {
		"billed": 3,
		"left_out": 4,
		"unmapped": 1,
		"excluded": 1,
		"zero_duration": 1,
		"no_rate": 1,
		"other_company": 0,
		"stale": 0,
		"hidden": 0,
	}


def test_the_projection_of_what_was_left_out():
	left_out = preview_as_json(preview(example()))["left_out"]
	assert [(value["reference"], value["reason"], value["state"]) for value in left_out] == [
		("TS-0004", "unmapped", "Unmapped"),
		("TS-0005", "excluded", "Excluded"),
		("TS-0006", "zero_duration", "Ready"),
		("TS-0007", "no_rate", "Ready"),
	]
	assert left_out[0]["missing"] == ["Activity"]
	assert left_out[1]["exclusion_reason"] == "Internal meeting, not billed"
	assert left_out[3]["rate"] is None
	assert left_out[0]["duration"]["billed"] == 7200
	assert left_out[0]["date"] == "2026-03-05"
	# Only a stale entry names how it went stale.
	assert {value["stale"] for value in left_out} == {None}


def test_the_projection_writes_decimals_without_an_exponent():
	result = preview_as_json(preview([open_entry(rate=Decimal("1E+2"))], grouping=Grouping.ENTRY))
	# Changed with the invoice draft (T36): the line's rate was the entry's raw rate, "100". It is now the rate as
	# ERPNext stores it, rounded to the unit, so the exponent case is checked on the entry, which keeps its own rate.
	assert result["entries"][0]["rate"] == "100"
	assert result["lines"][0]["rate"] == "100.00"
	assert result["lines"][0]["date"] == "2026-03-02"
	assert result["lines"][0]["description"] == "Invented work"


def test_the_projection_of_nothing_open():
	result = preview_as_json(preview([]))
	assert result["status"] == "nothing_open"
	assert result["lines"] == result["entries"] == result["left_out"] == []
	assert result["total"] == "0.00"


@pytest.mark.parametrize("grouping", list(Grouping))
@pytest.mark.parametrize("seed", SEEDS)
def test_the_projection_loses_no_line_amount_or_reference(seed, grouping):
	typed = preview(generated(seed), grouping=grouping)
	plain = preview_as_json(typed)

	# It survives JSON unchanged, so the page receives exactly this.
	assert json.loads(json.dumps(plain)) == plain

	assert len(plain["lines"]) == len(typed.invoice.lines)
	for line, value in zip(plain["lines"], typed.invoice.lines, strict=True):
		assert Decimal(line["amount"]) == value.amount
		assert Decimal(line["rate"]) == value.rate
		assert Decimal(line["quantity"]) == value.quantity
		assert line["seconds"] == value.seconds
		assert tuple(line["entries"]) == value.entries
	assert Decimal(plain["total"]) == typed.invoice.total
	assert [value["reference"] for value in plain["entries"]] == [
		value.entry.reference for value in typed.entries
	]
	assert [Decimal(value["amount"]) for value in plain["entries"]] == [
		value.amount for value in typed.entries
	]
	assert [value["reference"] for value in plain["left_out"]] == [
		value.entry.reference for value in typed.left_out
	]
	assert plain["totals"]["billed"] == typed.totals.billed
	assert plain["status"] == typed.status.value


# --- the Kimai values of the missing parts ----------------------------------------------------------------------

WEBSITE = MissingPart(MappingKind.PROJECT, 200, "Invented Website")
WORKSHOP = MissingPart(MappingKind.ACTIVITY, 300, "Invented Workshop")


def test_an_open_entry_names_its_missing_parts_with_their_kimai_values_only_among_its_missing_kinds():
	entry = unmapped("TS-0001", missing=(MappingKind.PROJECT, MappingKind.ACTIVITY))
	assert entry.missing_parts == ()
	assert dataclasses.replace(entry, missing_parts=(WEBSITE, WORKSHOP)).missing_parts == (WEBSITE, WORKSHOP)
	# A part of a kind the entry does not miss, or one kind twice, was not read from what the fetch stored.
	with pytest.raises(ValueError, match="missing part"):
		dataclasses.replace(unmapped("TS-0001"), missing_parts=(WEBSITE,))
	with pytest.raises(ValueError, match="missing part"):
		dataclasses.replace(unmapped("TS-0001"), missing_parts=(WORKSHOP, WORKSHOP))


@pytest.mark.parametrize("parts", [[WORKSHOP], ("Activity",), ((MappingKind.ACTIVITY, 300, "x"),)])
def test_the_missing_parts_with_their_kimai_values_must_be_a_tuple_of_missing_parts(parts):
	with pytest.raises(TypeError, match="missing parts"):
		dataclasses.replace(unmapped("TS-0001"), missing_parts=parts)


def test_the_projection_names_each_missing_part_by_its_kimai_value_and_counts_the_entries_sharing_it():
	day = datetime.timedelta(days=1)
	renamed = MissingPart(MappingKind.ACTIVITY, 300, "Invented Workshop, renamed")
	entries = [
		dataclasses.replace(
			unmapped("TS-0001", missing=(MappingKind.PROJECT, MappingKind.ACTIVITY)),
			missing_parts=(WEBSITE, WORKSHOP),
		),
		dataclasses.replace(unmapped("TS-0002", begin=MONDAY + day), missing_parts=(renamed,)),
		# Its Kimai value could not be read: the kind stays named, the value is not guessed.
		unmapped("TS-0003", begin=MONDAY + 2 * day),
		excluded("TS-0004", begin=MONDAY + 3 * day),
		open_entry("TS-0005", begin=MONDAY + 4 * day),
	]
	result = preview_as_json(preview(entries))
	left_out = {value["reference"]: value for value in result["left_out"]}
	assert left_out["TS-0001"]["missing"] == ["Project", "Activity"]
	assert left_out["TS-0001"]["missing_parts"] == [
		{"kind": "Project", "kimai_id": 200, "kimai_name": "Invented Website"},
		{"kind": "Activity", "kimai_id": 300, "kimai_name": "Invented Workshop"},
	]
	assert left_out["TS-0003"]["missing"] == ["Activity"]
	assert left_out["TS-0003"]["missing_parts"] == []
	assert left_out["TS-0004"]["missing_parts"] == []
	# One row per Kimai value in the fixed order of the kinds, named as the newest entry names it.
	assert result["missing_values"] == [
		{"kind": "Project", "kimai_id": 200, "kimai_name": "Invented Website", "entries": 1},
		{"kind": "Activity", "kimai_id": 300, "kimai_name": "Invented Workshop, renamed", "entries": 2},
	]
	assert list(result).index("missing_values") == list(result).index("left_out") + 1
	assert preview_as_json(preview([]))["missing_values"] == []


def test_the_missing_values_are_ordered_by_kind_then_kimai_id_whatever_the_order_of_the_entries():
	other = MissingPart(MappingKind.ACTIVITY, 7, "Invented Review")
	day = datetime.timedelta(days=1)
	entries = [
		dataclasses.replace(unmapped("TS-0001"), missing_parts=(WORKSHOP,)),
		dataclasses.replace(unmapped("TS-0002", begin=MONDAY + day), missing_parts=(other,)),
	]
	values = preview_as_json(preview(entries))["missing_values"]
	assert [(value["kind"], value["kimai_id"]) for value in values] == [("Activity", 7), ("Activity", 300)]


# --- entries of another company ---------------------------------------------------------------------------------


def test_an_entry_of_another_company_is_left_out_and_blocks_the_customer():
	from stempelwerk.billing.preview import CustomerStatus, LeftOutReason, build_preview

	result = build_preview(
		[open_entry("TS-A"), open_entry("TS-B", other_company=True)],
		rule=RoundingRule("none"),
		grouping=Grouping("entry"),
		unit=CENT,
		zone=BERLIN,
	)
	assert [value.entry.reference for value in result.entries] == ["TS-A"]
	assert [(value.entry.reference, value.reason) for value in result.left_out] == [
		("TS-B", LeftOutReason.OTHER_COMPANY)
	]
	assert result.status is CustomerStatus.BLOCKED
	assert result.counts[LeftOutReason.OTHER_COMPANY] == 1


def test_an_unmapped_or_excluded_entry_keeps_its_own_reason_whatever_its_company():
	from stempelwerk.billing.preview import LeftOutReason, build_preview

	result = build_preview(
		[unmapped("TS-U", other_company=True), excluded("TS-X", other_company=True)],
		rule=RoundingRule("none"),
		grouping=Grouping("entry"),
		unit=CENT,
		zone=BERLIN,
	)
	assert {value.reason for value in result.left_out} == {LeftOutReason.UNMAPPED, LeftOutReason.EXCLUDED}


def test_the_company_mark_of_an_entry_is_a_bool():
	with pytest.raises(TypeError):
		open_entry("TS-A", other_company=1)


def test_the_overview_blocks_and_counts_a_customer_with_entries_of_another_company():
	from stempelwerk.billing.preview import CustomerStatus, build_overview, overview_as_json

	overview = build_overview(
		{"Example Customer": [open_entry("TS-A"), open_entry("TS-B", other_company=True)]},
		[],
		rule=RoundingRule("none"),
		grouping=Grouping("entry"),
		unit=CENT,
		zone=BERLIN,
	)
	row = overview.rows[0]
	assert (row.status, row.other_company, row.billed, row.entries) == (CustomerStatus.BLOCKED, 1, 1, 2)
	counts = overview_as_json(overview)["customers"][0]["counts"]
	assert (counts["other_company"], counts["entries"], counts["left_out"]) == (1, 2, 1)


# --- stale entries ----------------------------------------------------------------------------------------------


def test_a_stale_entry_is_never_billed_and_does_not_block_the_rest_of_the_customer():
	result = preview(
		[
			open_entry("TS-A"),
			open_entry("TS-G", stale=StaleReason.GONE, begin=MONDAY + datetime.timedelta(days=1)),
			open_entry("TS-C", stale=StaleReason.CHANGED, begin=MONDAY + datetime.timedelta(days=2)),
		]
	)
	assert [value.entry.reference for value in result.entries] == ["TS-A"]
	assert [(value.entry.reference, value.reason) for value in result.left_out] == [
		("TS-G", LeftOutReason.STALE),
		("TS-C", LeftOutReason.STALE),
	]
	# The stored hours of a stale entry are not Kimai's: the rest of the customer is billed, the stale ones counted.
	assert result.status is CustomerStatus.READY
	assert result.counts[LeftOutReason.STALE] == 2
	assert result.totals.duration.billed == HOUR


def test_a_customer_with_only_stale_entries_has_nothing_open_to_bill():
	result = preview([open_entry("TS-G", stale=StaleReason.GONE)])
	assert (result.status, result.entries, result.report) == (CustomerStatus.NOTHING_OPEN, (), None)


def test_a_persons_exclusion_is_named_before_the_stale_mark():
	result = preview([excluded("TS-X", stale=StaleReason.CHANGED)])
	assert [value.reason for value in result.left_out] == [LeftOutReason.EXCLUDED]


@pytest.mark.parametrize(
	"entry",
	[
		unmapped("TS-U", stale=StaleReason.CHANGED),
		open_entry("TS-O", other_company=True, stale=StaleReason.GONE),
		open_entry("TS-Z", seconds=0, stale=StaleReason.GONE),
		open_entry("TS-R", rate=None, stale=StaleReason.CHANGED),
	],
)
def test_the_stale_mark_comes_before_every_reason_read_from_the_stored_record(entry):
	# What the record says about mapping, company, duration and rate is what Kimai no longer vouches for, so none of
	# it decides; and a stale entry never blocks its customer.
	result = preview([entry])
	assert [value.reason for value in result.left_out] == [LeftOutReason.STALE]
	assert result.status is CustomerStatus.NOTHING_OPEN


@pytest.mark.parametrize("value", ["gone", "Gone from Kimai", 1, True])
def test_the_stale_mark_of_an_entry_is_a_stale_reason_or_none(value):
	with pytest.raises(TypeError):
		open_entry("TS-A", stale=value)


def test_the_projection_names_how_a_left_out_entry_went_stale():
	result = preview_as_json(
		preview(
			[
				open_entry("TS-G", stale=StaleReason.GONE),
				open_entry("TS-C", stale=StaleReason.CHANGED, begin=MONDAY + datetime.timedelta(days=1)),
			]
		)
	)
	assert [(value["reference"], value["reason"], value["stale"]) for value in result["left_out"]] == [
		("TS-G", "stale", "gone"),
		("TS-C", "stale", "changed"),
	]
	assert (result["counts"]["stale"], result["counts"]["left_out"], result["status"]) == (
		2,
		2,
		"nothing_open",
	)


def test_the_overview_counts_stale_entries_per_customer_and_in_the_totals_without_blocking():
	from stempelwerk.billing.preview import build_overview, overview_as_json

	overview = build_overview(
		{
			"Example Customer": [open_entry("TS-A"), open_entry("TS-G", stale=StaleReason.GONE)],
			"Other Customer": [open_entry("TS-C", stale=StaleReason.CHANGED)],
		},
		[],
		rule=RoundingRule("none"),
		grouping=Grouping("entry"),
		unit=CENT,
		zone=BERLIN,
	)
	rows = {row.customer: row for row in overview.rows}
	row = rows["Example Customer"]
	assert (row.status, row.stale, row.billed, row.entries) == (CustomerStatus.READY, 1, 1, 2)
	assert (rows["Other Customer"].status, rows["Other Customer"].stale) == (CustomerStatus.NOTHING_OPEN, 1)
	assert overview.totals.stale == 2
	result = overview_as_json(overview)
	counts = {value["customer"]: value["counts"] for value in result["customers"]}
	assert (counts["Example Customer"]["stale"], counts["Example Customer"]["left_out"]) == (1, 1)
	assert result["totals"]["stale"] == 2
