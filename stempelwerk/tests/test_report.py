"""The rows and totals of the activity report, checked without a bench.

The report lists every billed entry of an invoice draft. Its billed total is summed from its own rows and stated
in hours by the same `hours` the invoice quantity comes from, so a report built from the same entries as the invoice
can never show a different number of hours. All names and descriptions here are invented.
"""

import dataclasses
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from stempelwerk.billing.grouping import erpnext_quantity
from stempelwerk.billing.report import (
	ActivityReport,
	BilledEntry,
	InvoiceDifferences,
	LineComparison,
	LineDifference,
	ProjectSubtotal,
	ReportRow,
	ReportTotals,
	build_report,
	compare_lines,
	hours_places,
	invoice_differences,
	report_view,
)
from stempelwerk.billing.rounding import RoundedDuration, RoundingRule, hours, round_entry, total

MINUTE = 60
HOUR = 3600
BERLIN = ZoneInfo("Europe/Berlin")


def at(year: int, month: int, day: int, hour: int = 9, minute: int = 0) -> datetime:
	return datetime(year, month, day, hour, minute, tzinfo=UTC)


def entry(
	reference: str = "TS-0001",
	begin: datetime | None = None,
	*,
	person: str = "Ada Example",
	project: str = "Lighthouse Portal",
	activity: str = "Development",
	description: str = "Built the login form",
	recorded: int = 68 * MINUTE,
	rule: RoundingRule = RoundingRule.FIFTEEN,
) -> BilledEntry:
	return BilledEntry(
		reference=reference,
		begin=begin if begin is not None else at(2026, 11, 2),
		person=person,
		project=project,
		activity=activity,
		description=description,
		duration=round_entry(recorded, rule),
	)


# A small month of work across two projects and two people, deliberately not in chronological order.
MONTH = (
	entry("TS-0004", at(2026, 11, 5, 13), project="Harbour App", recorded=47 * MINUTE, description="Review"),
	entry("TS-0001", at(2026, 11, 2, 8), recorded=68 * MINUTE),
	entry("TS-0003", at(2026, 11, 4, 9), person="Ben Sample", recorded=107 * MINUTE, activity="Meeting"),
	entry("TS-0002", at(2026, 11, 3, 10), project="Harbour App", recorded=30 * MINUTE),
	entry("TS-0005", at(2026, 11, 6, 15), recorded=6 * MINUTE + 1, rule=RoundingRule.SIX),
)


# --- the input value -------------------------------------------------------------------------------------------


def test_billed_entry_is_immutable():
	value = entry()
	with pytest.raises(dataclasses.FrozenInstanceError):
		value.project = "Other"


def test_billed_entry_accepts_any_aware_datetime():
	begin = datetime(2026, 11, 2, 9, 0, tzinfo=timezone(timedelta(hours=2)))
	assert entry(begin=begin).begin == begin


def test_billed_entry_refuses_a_naive_datetime():
	# A naive begin has no instant; its calendar date would depend on whoever reads it.
	with pytest.raises(ValueError, match="time zone"):
		entry(begin=datetime(2026, 11, 2, 9, 0))


class _Unknown(tzinfo):
	# A tzinfo that does not know its offset makes a datetime just as naive as no tzinfo at all.
	def utcoffset(self, dt):
		return None

	def dst(self, dt):
		return None

	def tzname(self, dt):
		return None


def test_billed_entry_refuses_a_datetime_whose_zone_has_no_offset():
	with pytest.raises(ValueError, match="time zone"):
		entry(begin=datetime(2026, 11, 2, 9, 0, tzinfo=_Unknown()))


@pytest.mark.parametrize("begin", ["2026-11-02T09:00:00Z", date(2026, 11, 2), 1793955600])
def test_billed_entry_refuses_a_begin_that_is_not_a_datetime(begin):
	with pytest.raises(TypeError, match="begin"):
		BilledEntry(
			reference="TS-0001",
			begin=begin,
			person="Ada Example",
			project="Lighthouse Portal",
			activity="Development",
			description="",
			duration=RoundedDuration(recorded=0, billed=0),
		)


@pytest.mark.parametrize("field", ["reference", "person", "project", "activity"])
@pytest.mark.parametrize("value", ["", "   ", "\t\n"])
def test_billed_entry_refuses_a_blank_name(field, value):
	# A row without a reference, person, project or activity cannot be traced back or understood by the customer.
	with pytest.raises(ValueError, match=field):
		entry(**{field: value})


@pytest.mark.parametrize("field", ["reference", "person", "project", "activity", "description"])
@pytest.mark.parametrize("value", [None, 1, b"TS-0001"])
def test_billed_entry_refuses_a_text_that_is_not_a_string(field, value):
	with pytest.raises(TypeError, match=field):
		entry(**{field: value})


def test_billed_entry_accepts_an_empty_description():
	# Kimai does not require a description; the row then simply has none.
	assert entry(description="").description == ""


@pytest.mark.parametrize("duration", [None, 3600, (3600, 3600)])
def test_billed_entry_refuses_a_duration_that_is_not_rounded(duration):
	with pytest.raises(TypeError, match="RoundedDuration"):
		BilledEntry(
			reference="TS-0001",
			begin=at(2026, 11, 2),
			person="Ada Example",
			project="Lighthouse Portal",
			activity="Development",
			description="",
			duration=duration,
		)


# --- refusals of the whole list --------------------------------------------------------------------------------


@pytest.mark.parametrize("entries", [[], (), iter(())])
def test_build_report_refuses_an_empty_list(entries):
	# A report of nothing must never be attached to an invoice.
	with pytest.raises(ValueError, match="empty"):
		build_report(entries, BERLIN)


def test_build_report_refuses_duplicate_references():
	# The same Timesheet twice would bill its hours twice.
	with pytest.raises(ValueError, match="TS-0002"):
		build_report([entry("TS-0001"), entry("TS-0002"), entry("TS-0002", at(2026, 11, 9))], BERLIN)


@pytest.mark.parametrize("item", [None, "TS-0001", {"reference": "TS-0001"}, RoundedDuration(0, 0)])
def test_build_report_refuses_what_is_not_a_billed_entry(item):
	with pytest.raises(TypeError, match="BilledEntry"):
		build_report([entry(), item], BERLIN)


@pytest.mark.parametrize("zone", [None, "Europe/Berlin", UTC, timezone(timedelta(hours=1))])
def test_build_report_takes_the_site_time_zone_only_as_a_zoneinfo(zone):
	# A fixed offset would put every entry of the summer half or the winter half on a wrong date near midnight.
	with pytest.raises(TypeError, match="ZoneInfo"):
		build_report([entry()], zone)


# --- rows ------------------------------------------------------------------------------------------------------


def test_one_entry_becomes_one_row_with_every_column():
	report = build_report([entry()], BERLIN)
	assert report.rows == (
		ReportRow(
			reference="TS-0001",
			begin=datetime(2026, 11, 2, 10, 0, tzinfo=BERLIN),
			date=date(2026, 11, 2),
			person="Ada Example",
			project="Lighthouse Portal",
			activity="Development",
			description="Built the login form",
			duration=RoundedDuration(recorded=68 * MINUTE, billed=75 * MINUTE),
		),
	)
	row = report.rows[0]
	assert (row.recorded, row.billed) == (68 * MINUTE, 75 * MINUTE)
	assert (row.recorded_text, row.billed_text) == ("1:08", "1:15")


def test_a_rows_begin_is_shown_in_the_site_time_zone():
	row = build_report([entry(begin=at(2026, 7, 1, 7, 15))], BERLIN).rows[0]
	assert row.begin.tzinfo is BERLIN
	assert (row.begin.hour, row.begin.minute) == (9, 15)


def test_leftover_seconds_stay_visible_in_a_rows_text():
	row = build_report([entry(recorded=68 * MINUTE + 30, rule=RoundingRule.NONE)], BERLIN).rows[0]
	assert (row.recorded_text, row.billed_text) == ("1:08:30", "1:08:30")


def test_rows_are_in_chronological_order():
	report = build_report(MONTH, BERLIN)
	assert [row.reference for row in report.rows] == ["TS-0001", "TS-0002", "TS-0003", "TS-0004", "TS-0005"]


def test_rows_at_the_same_instant_are_ordered_by_reference():
	begin = at(2026, 11, 2, 9)
	report = build_report([entry("TS-0009", begin), entry("TS-0002", begin), entry("TS-0005", begin)], BERLIN)
	assert [row.reference for row in report.rows] == ["TS-0002", "TS-0005", "TS-0009"]


def test_the_same_instant_in_another_offset_is_the_same_instant():
	# Ordered by the instant, not by the wall clock it happens to be written in.
	later = entry("TS-0001", datetime(2026, 11, 2, 10, 30, tzinfo=UTC))
	earlier = entry("TS-0002", datetime(2026, 11, 2, 11, 0, tzinfo=timezone(timedelta(hours=2))))
	report = build_report([later, earlier], BERLIN)
	assert [row.reference for row in report.rows] == ["TS-0002", "TS-0001"]


def test_the_report_does_not_depend_on_the_input_order():
	forward = build_report(MONTH, BERLIN)
	assert build_report(reversed(MONTH), BERLIN) == forward
	assert build_report(sorted(MONTH, key=lambda value: value.person), BERLIN) == forward


def test_the_report_accepts_any_iterable_once():
	# The Frappe layer may hand over a generator over a query; it is read exactly once.
	assert build_report((value for value in MONTH), BERLIN) == build_report(list(MONTH), BERLIN)


# --- dates in the site time zone -------------------------------------------------------------------------------


def test_an_entry_begun_at_23_30_utc_belongs_to_the_next_day_in_berlin():
	value = entry(begin=datetime(2026, 11, 30, 23, 30, tzinfo=UTC))
	assert build_report([value], BERLIN).rows[0].date == date(2026, 12, 1)
	assert build_report([value], ZoneInfo("UTC")).rows[0].date == date(2026, 11, 30)


@pytest.mark.parametrize(
	("begin", "expected"),
	[
		# Spring forward on 29 March 2026 at 01:00 UTC: before it Berlin is UTC+1, after it UTC+2.
		(datetime(2026, 3, 28, 22, 30, tzinfo=UTC), date(2026, 3, 28)),
		(datetime(2026, 3, 28, 23, 30, tzinfo=UTC), date(2026, 3, 29)),
		(datetime(2026, 3, 29, 21, 30, tzinfo=UTC), date(2026, 3, 29)),
		(datetime(2026, 3, 29, 22, 30, tzinfo=UTC), date(2026, 3, 30)),
		# Fall back on 25 October 2026 at 01:00 UTC: before it UTC+2, after it UTC+1 again.
		(datetime(2026, 10, 24, 21, 30, tzinfo=UTC), date(2026, 10, 24)),
		(datetime(2026, 10, 24, 22, 30, tzinfo=UTC), date(2026, 10, 25)),
		(datetime(2026, 10, 25, 22, 30, tzinfo=UTC), date(2026, 10, 25)),
		(datetime(2026, 10, 25, 23, 30, tzinfo=UTC), date(2026, 10, 26)),
	],
)
def test_the_date_follows_the_daylight_saving_change(begin, expected):
	# A fixed offset of one hour would get half of these wrong; only the zone's own rules get all of them right.
	assert build_report([entry(begin=begin)], BERLIN).rows[0].date == expected


def test_the_period_is_the_first_and_last_date_actually_covered():
	report = build_report(MONTH, BERLIN)
	assert (report.first_date, report.last_date) == (date(2026, 11, 2), date(2026, 11, 6))


def test_the_period_uses_the_site_dates():
	report = build_report(
		[entry("TS-0001", at(2026, 10, 31, 23, 30)), entry("TS-0002", at(2026, 11, 30, 23, 30))], BERLIN
	)
	assert (report.first_date, report.last_date) == (date(2026, 11, 1), date(2026, 12, 1))


def test_a_single_entry_covers_a_single_day():
	report = build_report([entry()], BERLIN)
	assert report.first_date == report.last_date == date(2026, 11, 2)


# --- descriptions ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
	("description", "expected"),
	[
		("one\r\ntwo", "one\ntwo"),
		("one\rtwo", "one\ntwo"),
		("one\ntwo", "one\ntwo"),
		("one\r\n\r\ntwo\r", "one\n\ntwo\n"),
		("one\r\r\ntwo", "one\n\ntwo"),
	],
)
def test_line_endings_of_a_description_are_normalised(description, expected):
	assert build_report([entry(description=description)], BERLIN).rows[0].description == expected


def test_a_long_description_is_never_truncated():
	# The customer reads the whole text to check what was done; cutting it would hide billed work.
	description = "Migrated the archive of invoices, step by step. " * 200
	assert build_report([entry(description=description)], BERLIN).rows[0].description == description


@pytest.mark.parametrize(
	"description",
	[
		"<b>bold</b> & 'quoted' \"text\"",
		"  leading and trailing spaces  ",
		"Umlaute: äöü ß, emoji 🛠",
		"\ttab",
	],
)
def test_a_description_is_passed_through_unescaped_and_unchanged(description):
	# Escaping is the template's job: escaping here as well would show "&amp;amp;" on the report.
	assert build_report([entry(description=description)], BERLIN).rows[0].description == description


# --- totals ----------------------------------------------------------------------------------------------------


def test_the_grand_totals_in_seconds_hours_and_text():
	totals = build_report(MONTH, BERLIN).totals
	# 68, 30, 107, 47 and 6:01 minutes; billed 75, 30, 120, 60 on fifteen minutes and 12 on six.
	recorded = (68 + 30 + 107 + 47 + 6) * MINUTE + 1
	billed = (75 + 30 + 120 + 60 + 12) * MINUTE
	assert totals == ReportTotals(RoundedDuration(recorded=recorded, billed=billed))
	assert (totals.recorded, totals.billed, totals.difference) == (recorded, billed, billed - recorded)
	assert totals.billed_hours == Decimal("4.95")
	assert totals.recorded_hours == hours(recorded)
	assert totals.difference_hours == hours(billed - recorded)
	assert (totals.recorded_text, totals.billed_text, totals.difference_text) == (
		"4:18:01",
		"4:57",
		"+0:38:59",
	)


def test_the_totals_of_unchanged_durations_show_a_zero_difference():
	totals = build_report([entry(recorded=HOUR)], BERLIN).totals
	assert (totals.difference, totals.difference_hours, totals.difference_text) == (0, Decimal(0), "+0:00")


def test_subtotals_per_project_in_the_order_of_first_appearance():
	report = build_report(MONTH, BERLIN)
	assert report.subtotals == (
		ProjectSubtotal(
			project="Lighthouse Portal",
			entries=3,
			totals=ReportTotals(RoundedDuration(recorded=(68 + 107 + 6) * MINUTE + 1, billed=207 * MINUTE)),
		),
		ProjectSubtotal(
			project="Harbour App",
			entries=2,
			totals=ReportTotals(RoundedDuration(recorded=77 * MINUTE, billed=90 * MINUTE)),
		),
	)


def test_first_appearance_is_chronological_not_the_input_order():
	late = entry("TS-0001", at(2026, 11, 20), project="Zebra Works")
	early = entry("TS-0002", at(2026, 11, 3), project="Aster Shop")
	assert [value.project for value in build_report([late, early], BERLIN).subtotals] == [
		"Aster Shop",
		"Zebra Works",
	]


def test_the_number_of_entries():
	assert build_report(MONTH, BERLIN).entries == len(MONTH)


# --- the claim: the report's hours equal the invoice quantity --------------------------------------------------


def _assert_invariant(report: ActivityReport) -> None:
	assert report.totals.billed == sum(row.billed for row in report.rows)
	assert report.totals.recorded == sum(row.recorded for row in report.rows)
	assert report.totals.billed_hours == hours(report.totals.billed)
	assert report.totals.billed == sum(value.totals.billed for value in report.subtotals)
	assert report.totals.recorded == sum(value.totals.recorded for value in report.subtotals)
	assert report.entries == len(report.rows) == sum(value.entries for value in report.subtotals)


def test_the_billed_total_equals_the_sum_of_the_rows_and_the_invoice_quantity():
	report = build_report(MONTH, BERLIN)
	_assert_invariant(report)
	# The invoice quantity is the same entries summed by `total` and turned into hours by `hours`.
	invoice_quantity = hours(total(value.duration for value in MONTH).billed)
	assert report.totals.billed_hours == invoice_quantity


@pytest.mark.parametrize("rule", list(RoundingRule))
def test_the_invariant_holds_for_many_entries_under_every_rule(rule):
	# Durations that hit, miss and straddle every step, spread over a month and three projects, so that any
	# rounding of a sum instead of summing the rounded rows would show up as a difference.
	entries = [
		entry(
			f"TS-{number:04d}",
			at(2026, 11, 1) + timedelta(hours=7 * number, seconds=number),
			project=("Lighthouse Portal", "Harbour App", "Aster Shop")[number % 3],
			recorded=(number * 997) % (3 * HOUR) + number % 7,
			rule=rule,
		)
		for number in range(1, 101)
	]
	report = build_report(entries, BERLIN)
	_assert_invariant(report)
	assert report.totals.billed_hours == hours(total(value.duration for value in entries).billed)


def test_the_hours_of_a_total_to_the_second_stay_exact():
	# Under "none" a total need not be a finite decimal; the report states the very same Decimal as the invoice.
	report = build_report([entry(recorded=1, rule=RoundingRule.NONE)], BERLIN)
	assert report.totals.billed_hours == hours(1)


# --- immutability of the result --------------------------------------------------------------------------------


def test_the_report_and_its_parts_are_immutable():
	report = build_report(MONTH, BERLIN)
	assert isinstance(report.rows, tuple)
	assert isinstance(report.subtotals, tuple)
	for value, name in [
		(report, "first_date"),
		(report.rows[0], "description"),
		(report.subtotals[0], "project"),
		(report.totals, "duration"),
	]:
		with pytest.raises(dataclasses.FrozenInstanceError):
			setattr(value, name, None)


# --- the report against the invoice ----------------------------------------------------------------------------
#
# The draft keeps the report only when every item line of the invoice states exactly the hours of the report's rows
# on that line, cut as ERPNext cuts a quantity. A line is compared, not the grand total, because ERPNext rounds each
# line's quantity on its own: two unrounded entries of 50 minutes are 0.833 h each, 1.666 h on two lines, while the
# exact total of 6000 s is 1.667 h.


def line_of(
	report: ActivityReport, references: list[str], places: int = 3
) -> tuple[Decimal, tuple[str, ...]]:
	"""The quantity ERPNext stores for a line of these rows, as the invoice carries it."""
	seconds = sum(row.billed for row in report.rows if row.reference in references)
	return erpnext_quantity(seconds, places, None), tuple(references)


def test_a_report_whose_lines_equal_the_invoice_has_no_differences():
	report = build_report(MONTH, BERLIN)
	lines = [line_of(report, ["TS-0001", "TS-0003", "TS-0005"]), line_of(report, ["TS-0002", "TS-0004"])]
	found = invoice_differences(report, lines, quantity_digits=3, method=None)
	assert found == InvoiceDifferences(lines=(), references=())
	assert not found


@pytest.mark.parametrize("rule", list(RoundingRule))
def test_one_line_per_entry_or_one_line_for_all_has_no_differences_under_every_rule(rule):
	values = [entry(f"TS-{n:04d}", at(2026, 11, n + 1), recorded=50 * MINUTE, rule=rule) for n in range(3)]
	report = build_report(values, BERLIN)
	per_entry = [line_of(report, [value.reference]) for value in values]
	one_line = [line_of(report, [value.reference for value in values])]
	assert not invoice_differences(report, per_entry, quantity_digits=3, method=None)
	assert not invoice_differences(report, one_line, quantity_digits=3, method=None)


def test_the_unrounded_rule_is_compared_line_by_line_and_not_by_the_exact_total():
	values = [
		entry(f"TS-{n:04d}", at(2026, 11, n), recorded=50 * MINUTE, rule=RoundingRule.NONE) for n in (1, 2)
	]
	report = build_report(values, BERLIN)
	lines = [(Decimal("0.833"), ("TS-0001",)), (Decimal("0.833"), ("TS-0002",))]
	assert not invoice_differences(report, lines, quantity_digits=3, method=None)
	assert report.totals.billed_hours != sum(quantity for quantity, _references in lines)


def test_a_line_with_other_hours_than_its_rows_is_named_by_its_number():
	report = build_report(MONTH, BERLIN)
	good = line_of(report, ["TS-0001", "TS-0003", "TS-0005"])
	quantity, references = line_of(report, ["TS-0002", "TS-0004"])
	found = invoice_differences(
		report, [good, (quantity + Decimal("0.25"), references)], quantity_digits=3, method=None
	)
	assert found == InvoiceDifferences(lines=(2,), references=())
	assert found


def test_an_entry_on_no_line_on_two_lines_or_only_on_a_line_is_named():
	report = build_report(MONTH, BERLIN)
	lines = [
		line_of(report, ["TS-0001", "TS-0003"]),
		line_of(report, ["TS-0003", "TS-0002", "TS-0004"]),
		(Decimal(0), ("TS-0099",)),
	]
	found = invoice_differences(report, lines, quantity_digits=3, method=None)
	# TS-0005 is on no line, TS-0003 on two, TS-0099 on a line but not on the report.
	assert found.references == ("TS-0003", "TS-0005", "TS-0099")
	assert found.lines == ()


def test_the_differences_take_a_report_and_quantities_as_decimals():
	report = build_report(MONTH, BERLIN)
	with pytest.raises(TypeError):
		invoice_differences(list(MONTH), [], quantity_digits=3, method=None)
	with pytest.raises(TypeError):
		invoice_differences(report, [(1.5, ("TS-0001",))], quantity_digits=3, method=None)
	with pytest.raises(TypeError):
		compare_lines(list(MONTH), [], quantity_digits=3, method=None)
	with pytest.raises(TypeError):
		compare_lines(report, [(1.5, ("TS-0001",))], quantity_digits=3, method=None)


# --- comparing a submitted invoice with its report ---------------------------------------------------------------


def test_a_line_that_bills_no_timesheet_is_no_difference():
	"""A line a person added for travel or a flat fee bills no Timesheet: it is not the report's business, so it is
	neither a wrong line nor a reason to warn. Before, its quantity was compared with no seconds and named."""
	report = build_report(MONTH, BERLIN)
	lines = [
		line_of(report, ["TS-0001", "TS-0003", "TS-0005"]),
		(Decimal("1.5"), ()),
		line_of(report, ["TS-0002", "TS-0004"]),
	]
	assert not invoice_differences(report, lines, quantity_digits=3, method=None)
	assert compare_lines(report, lines, quantity_digits=3, method=None) == LineComparison(
		changed=(), unlisted=(), unbilled=(), twice=()
	)


def test_a_changed_quantity_names_the_line_with_both_hours():
	report = build_report(MONTH, BERLIN)
	good = line_of(report, ["TS-0001", "TS-0003", "TS-0005"])
	quantity, references = line_of(report, ["TS-0002", "TS-0004"])
	found = compare_lines(
		report,
		[good, (Decimal("2"), ()), (quantity + Decimal("0.5"), references)],
		quantity_digits=3,
		method=None,
	)
	assert found.changed == (LineDifference(number=3, invoice=quantity + Decimal("0.5"), report=quantity),)
	assert (found.unlisted, found.unbilled, found.twice) == ((), (), ())
	assert found


def test_a_timesheet_row_removed_from_the_invoice_is_named_and_its_line_no_longer_adds_up():
	"""The report is built from the Timesheets the invoice still lists; a line that names a Timesheet that is gone
	from that table bills hours the report no longer carries."""
	values = [value for value in MONTH if value.reference != "TS-0004"]
	report = build_report(values, BERLIN)
	full = build_report(MONTH, BERLIN)
	kept = line_of(report, ["TS-0001", "TS-0003", "TS-0005"])
	quantity, references = line_of(full, ["TS-0002", "TS-0004"])
	found = compare_lines(report, [kept, (quantity, references)], quantity_digits=3, method=None)
	assert found.unlisted == ("TS-0004",)
	assert found.changed == (
		LineDifference(number=2, invoice=quantity, report=line_of(report, ["TS-0002"])[0]),
	)
	assert (found.unbilled, found.twice) == ((), ())


def test_a_timesheet_on_no_line_and_one_on_two_lines_are_told_apart():
	report = build_report(MONTH, BERLIN)
	lines = [
		line_of(report, ["TS-0001", "TS-0003"]),
		line_of(report, ["TS-0003", "TS-0002", "TS-0004"]),
	]
	found = compare_lines(report, lines, quantity_digits=3, method=None)
	assert found.unbilled == ("TS-0005",)
	assert found.twice == ("TS-0003",)
	assert (found.changed, found.unlisted) == ((), ())
	assert found
	assert LineComparison(changed=(), unlisted=(), unbilled=(), twice=("TS-0003",))
	assert LineComparison(changed=(), unlisted=("TS-0003",), unbilled=(), twice=())


# --- what the print format shows ---------------------------------------------------------------------------------


def day_text(value: date) -> str:
	return value.strftime("%d.%m.%Y")


def hours_text(value: Decimal) -> str:
	return f"{value:.{hours_places(value)}f}".replace(".", ",")


def view_of(report, invoice_hours: Decimal = Decimal("6.25")) -> dict:
	return report_view(
		report,
		first=date(2026, 11, 1),
		last=date(2026, 11, 30),
		invoice_hours=invoice_hours,
		format_date=day_text,
		format_hours=hours_text,
	)


def test_the_view_lists_every_row_in_order_with_the_billed_duration_and_the_full_description():
	marked = entry("TS-0006", at(2026, 11, 9), description="<script>alert(1)</script>\r\nsecond line")
	report = build_report([*MONTH, marked], BERLIN)
	view = view_of(report)
	assert [row["reference"] for row in view["rows"]] == [row.reference for row in report.rows]
	first = view["rows"][0]
	assert first == {
		"reference": "TS-0001",
		"date": "02.11.2026",
		"person": "Ada Example",
		"project": "Lighthouse Portal",
		"activity": "Development",
		"description": "Built the login form",
		"duration": "1:15",
	}
	# The text reaches the template as it is, never escaped here and never cut; the template escapes it.
	assert view["rows"][-1]["description"] == "<script>alert(1)</script>\nsecond line"
	# Only what the customer pays for: the billed duration, no recorded one beside it.
	assert all(set(row) == set(first) for row in view["rows"])


def test_the_view_states_the_period_billed_and_the_total_with_the_hours_of_the_invoice():
	report = build_report(MONTH, BERLIN)
	view = view_of(report, invoice_hours=Decimal("4.6"))
	assert view["period"] == {"first": "01.11.2026", "last": "30.11.2026"}
	assert view["total"] == {"entries": 5, "duration": report.totals.billed_text, "hours": "4,60"}


def test_the_view_has_subtotals_only_for_more_than_one_project():
	report = build_report(MONTH, BERLIN)
	assert view_of(report)["subtotals"] == [
		{"project": subtotal.project, "entries": subtotal.entries, "duration": subtotal.totals.billed_text}
		for subtotal in report.subtotals
	]
	single = build_report([value for value in MONTH if value.project == "Lighthouse Portal"], BERLIN)
	assert view_of(single)["subtotals"] == []


def test_the_view_takes_a_report_only():
	with pytest.raises(TypeError):
		view_of(list(MONTH))


@pytest.mark.parametrize(
	("value", "places"),
	[
		(Decimal("2.25"), 2),
		(Decimal("2.250"), 2),
		(Decimal("0.833"), 3),
		(Decimal(4), 2),
		(Decimal(100), 2),
		(Decimal(0), 2),
	],
)
def test_hours_show_two_places_or_as_many_as_the_quantity_carries(value, places):
	assert hours_places(value) == places


@pytest.mark.parametrize("value", [2.25, "2.25", Decimal("NaN"), Decimal("Infinity")])
def test_hours_places_take_a_finite_decimal(value):
	with pytest.raises((TypeError, ValueError)):
		hours_places(value)
