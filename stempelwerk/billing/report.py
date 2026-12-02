"""The rows and totals of the activity report attached to an invoice draft.

The report lists every entry the draft bills. Its totals are summed from its own rows with `rounding.total` and
stated in hours with `rounding.hours`, the very functions the invoice quantity comes from, so a report built from
the same entries as the invoice states exactly the invoice's hours: no second rounding, no float on the way.

This module holds data only. It has no sentence for a reader and no column title: those belong to the Print Format
and its translations. It escapes nothing either: values reach the template as plain text and the template escapes
them, because escaping here as well would show the reader "&amp;amp;" for every "&".

No Frappe import, so it is tested completely without a bench.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from stempelwerk.billing.rounding import RoundedDuration, clock, hours, signed_clock, total


def _text(name: str, value: object) -> str:
	if not isinstance(value, str):
		raise TypeError(f"{name} must be a string, not {type(value).__name__}")
	return value


def _name(name: str, value: object) -> str:
	# A row without a reference cannot be traced back to its Timesheet, and one without a person, project or
	# activity tells the customer nothing; a blank value is a mapping that went wrong upstream.
	if not _text(name, value).strip():
		raise ValueError(f"{name} must not be blank")
	return value


@dataclass(frozen=True, slots=True)
class BilledEntry:
	"""One billed entry as the Frappe layer hands it over: the Timesheet it is kept as, when it began, who did what
	for which project, and its rounded duration.

	`begin` must be timezone-aware: a naive datetime is no instant, and its calendar date would depend on whoever
	happens to read it. The description may be empty, since Kimai does not require one.
	"""

	reference: str
	begin: datetime
	person: str
	project: str
	activity: str
	description: str
	duration: RoundedDuration

	def __post_init__(self) -> None:
		_name("reference", self.reference)
		if not isinstance(self.begin, datetime):
			raise TypeError(f"begin must be a datetime, not {type(self.begin).__name__}")
		# A tzinfo that cannot tell its offset leaves the datetime just as naive as no tzinfo at all.
		if self.begin.tzinfo is None or self.begin.utcoffset() is None:
			raise ValueError(
				f"begin of {self.reference} has no time zone; a naive datetime is not an instant"
			)
		_name("person", self.person)
		_name("project", self.project)
		_name("activity", self.activity)
		_text("description", self.description)
		if not isinstance(self.duration, RoundedDuration):
			raise TypeError(f"duration must be a RoundedDuration, not {type(self.duration).__name__}")


@dataclass(frozen=True, slots=True)
class ReportTotals:
	"""A sum of rows in seconds, as exact hours and as text.

	Only the summed duration is stored; everything else is derived from it, so the seconds, the hours and the text
	can never disagree with one another.
	"""

	duration: RoundedDuration

	@property
	def recorded(self) -> int:
		return self.duration.recorded

	@property
	def billed(self) -> int:
		return self.duration.billed

	@property
	def difference(self) -> int:
		return self.duration.difference

	@property
	def recorded_hours(self) -> Decimal:
		return hours(self.recorded)

	@property
	def billed_hours(self) -> Decimal:
		"""The hours the invoice quantity states for the same entries: the same `hours` of the same sum."""
		return hours(self.billed)

	@property
	def difference_hours(self) -> Decimal:
		return hours(self.difference)

	@property
	def recorded_text(self) -> str:
		return clock(self.recorded)

	@property
	def billed_text(self) -> str:
		return clock(self.billed)

	@property
	def difference_text(self) -> str:
		return signed_clock(self.difference)


@dataclass(frozen=True, slots=True)
class ReportRow:
	"""One line of the report. `begin` is in the site's time zone and `date` is its calendar date there; the
	description is the full text with its line endings normalised to "\\n", never cut and never escaped."""

	reference: str
	begin: datetime
	date: date
	person: str
	project: str
	activity: str
	description: str
	duration: RoundedDuration

	@property
	def recorded(self) -> int:
		return self.duration.recorded

	@property
	def billed(self) -> int:
		return self.duration.billed

	@property
	def recorded_text(self) -> str:
		return clock(self.recorded)

	@property
	def billed_text(self) -> str:
		return clock(self.billed)


@dataclass(frozen=True, slots=True)
class ProjectSubtotal:
	project: str
	entries: int
	totals: ReportTotals


@dataclass(frozen=True, slots=True)
class ActivityReport:
	"""The whole report: the rows in chronological order, the subtotals per project in the order the projects first
	appear among them, the grand totals and the period the rows actually cover."""

	rows: tuple[ReportRow, ...]
	subtotals: tuple[ProjectSubtotal, ...]
	totals: ReportTotals
	first_date: date
	last_date: date

	@property
	def entries(self) -> int:
		return len(self.rows)


def _normalise_line_endings(text: str) -> str:
	# Kimai's web form sends "\r\n"; a stray old "\r" is a line break too. The order matters: "\r\n" first, so a
	# Windows line ending becomes one break and not two.
	return text.replace("\r\n", "\n").replace("\r", "\n")


def _row(entry: BilledEntry, zone: ZoneInfo) -> ReportRow:
	begin = entry.begin.astimezone(zone)
	return ReportRow(
		reference=entry.reference,
		begin=begin,
		date=begin.date(),
		person=entry.person,
		project=entry.project,
		activity=entry.activity,
		description=_normalise_line_endings(entry.description),
		duration=entry.duration,
	)


def build_report(entries: Iterable[BilledEntry], zone: ZoneInfo) -> ActivityReport:
	"""The report of the given billed entries, with each date taken in `zone`, the site's time zone.

	The rows are ordered by their instant and then by reference, so the report is the same whatever order the
	entries arrive in. The billed total is `total` of the rows' durations and its hours are `hours` of that sum,
	which is how the invoice quantity of the same entries is computed.

	Refused: an empty list, because a report of nothing must never be attached to an invoice; a reference that
	appears twice, because it would bill one Timesheet's hours twice; and anything but a `BilledEntry`.
	"""
	# Only a real zone with its daylight-saving rules; a fixed offset would put entries near midnight on the wrong
	# day for half of the year.
	if not isinstance(zone, ZoneInfo):
		raise TypeError(f"zone must be a zoneinfo.ZoneInfo, not {type(zone).__name__}")
	values = tuple(entries)
	if not values:
		raise ValueError("an activity report of an empty list of entries is never attached")
	seen: set[str] = set()
	for value in values:
		if not isinstance(value, BilledEntry):
			raise TypeError(f"an activity report lists BilledEntry values, not {type(value).__name__}")
		if value.reference in seen:
			raise ValueError(f"entry {value.reference} appears twice; its hours would be billed twice")
		seen.add(value.reference)

	# Aware datetimes compare by instant, so entries written in different offsets still sort correctly.
	rows = tuple(
		_row(value, zone) for value in sorted(values, key=lambda value: (value.begin, value.reference))
	)

	# A dict keeps insertion order, which over the sorted rows is the order of first appearance.
	by_project: dict[str, list[ReportRow]] = {}
	for row in rows:
		by_project.setdefault(row.project, []).append(row)
	subtotals = tuple(
		ProjectSubtotal(
			project=project,
			entries=len(project_rows),
			totals=ReportTotals(total(row.duration for row in project_rows)),
		)
		for project, project_rows in by_project.items()
	)

	dates = [row.date for row in rows]
	return ActivityReport(
		rows=rows,
		subtotals=subtotals,
		totals=ReportTotals(total(row.duration for row in rows)),
		first_date=min(dates),
		last_date=max(dates),
	)


@dataclass(frozen=True, slots=True)
class InvoiceDifferences:
	"""Where a report and the item lines of its invoice disagree: the numbers (from 1) of the lines whose quantity is
	not the hours of the report's rows on them, and the Timesheets on the report but on no line, on a line but not on
	the report, or on two lines. Falsy when they agree."""

	lines: tuple[int, ...]
	references: tuple[str, ...]

	def __bool__(self) -> bool:
		return bool(self.lines or self.references)


@dataclass(frozen=True, slots=True)
class LineDifference:
	"""An item line whose stored quantity is not the quantity of the report's rows it bills: its number (from 1),
	the hours the invoice states and the hours the report's rows on it come to, both as ERPNext stores them."""

	number: int
	invoice: Decimal
	report: Decimal


@dataclass(frozen=True, slots=True)
class LineComparison:
	"""The item lines of an invoice compared with its report, each kind of disagreement apart, so a person can be
	told what differs: the lines with other hours, the Timesheets a line names that the invoice no longer lists (so
	the report leaves them out), the Timesheets on the report that no line bills, and those billed on two lines.
	Falsy when they agree."""

	changed: tuple[LineDifference, ...]
	unlisted: tuple[str, ...]
	unbilled: tuple[str, ...]
	twice: tuple[str, ...]

	def __bool__(self) -> bool:
		return bool(self.changed or self.unlisted or self.unbilled or self.twice)


def compare_lines(
	report: ActivityReport,
	lines: Iterable[tuple[Decimal, Iterable[str]]],
	*,
	quantity_digits: int,
	method: str | None,
) -> LineComparison:
	"""Compare the report with the item lines of the invoice, each given as its stored quantity and the Timesheets it
	bills. A line must state exactly the billed seconds of its rows as the quantity ERPNext stores
	(`grouping.erpnext_quantity`, the function the draft's lines come from). Lines are compared one by one and not
	the grand total: ERPNext cuts each line's quantity on its own, so under the rule "none" the lines may add up to
	a thousandth less or more than the exact total of the same rows, and both are right.

	A line that bills no Timesheet is left out: a person may add one for travel or a flat fee before submitting, and
	such a line is none of the report's business. A line that bills Timesheets is compared however it was changed."""
	# Imported here: grouping is a sibling of this module, and the report itself needs nothing of it.
	from stempelwerk.billing.grouping import erpnext_quantity

	if not isinstance(report, ActivityReport):
		raise TypeError(f"the differences compare an ActivityReport, not {type(report).__name__}")
	billed = {row.reference: row.billed for row in report.rows}
	seen: set[str] = set()
	twice: set[str] = set()
	changed: list[LineDifference] = []
	for number, (quantity, references) in enumerate(lines, start=1):
		# A float quantity would compare by its binary expansion and a stored 0.1 would never equal 0.1 h.
		if not isinstance(quantity, Decimal):
			raise TypeError(f"a stored quantity is compared as a Decimal, not {type(quantity).__name__}")
		names = tuple(references)
		if not names:
			continue
		twice.update(name for name in names if name in seen)
		seen.update(names)
		expected = erpnext_quantity(sum(billed.get(name, 0) for name in names), quantity_digits, method)
		if expected != quantity:
			changed.append(LineDifference(number=number, invoice=quantity, report=expected))
	return LineComparison(
		changed=tuple(changed),
		unlisted=tuple(sorted(seen - set(billed))),
		unbilled=tuple(sorted(set(billed) - seen)),
		twice=tuple(sorted(twice)),
	)


def invoice_differences(
	report: ActivityReport,
	lines: Iterable[tuple[Decimal, Iterable[str]]],
	*,
	quantity_digits: int,
	method: str | None,
) -> InvoiceDifferences:
	"""compare_lines in short, as the draft refuses with it: the numbers of the lines with other hours and every
	Timesheet that is not on exactly one line and on the report."""
	found = compare_lines(report, lines, quantity_digits=quantity_digits, method=method)
	return InvoiceDifferences(
		lines=tuple(line.number for line in found.changed),
		references=tuple(sorted({*found.unlisted, *found.unbilled, *found.twice})),
	)


def hours_places(value: Decimal) -> int:
	"""The decimal places an hours value is shown with: two, as the billing page shows hours, or as many as the value
	carries beyond them, so a quantity ERPNext stored as 0.833 reads 0.833 and never a rounded 0.83."""
	if not isinstance(value, Decimal):
		raise TypeError(f"hours are a Decimal, not {type(value).__name__}")
	if not value.is_finite():
		raise ValueError(f"hours must be finite, got {value}")
	return max(2, -value.normalize().as_tuple().exponent)


def report_view(
	report: ActivityReport,
	*,
	first: date,
	last: date,
	invoice_hours: Decimal,
	format_date: Callable[[date], str],
	format_hours: Callable[[Decimal], str],
) -> dict:
	"""What the print format shows, as plain texts and numbers: the period billed, every row with its billed
	duration, the subtotals per project when there is more than one, and the total with the invoice's hours.

	Only the billed duration is shown, the one the customer pays for; the recorded duration and the difference stay
	on the billing page. The formatters are Frappe's, handed in by the caller, so dates and hours follow the site's
	formats. The texts are not escaped: the template escapes them."""
	if not isinstance(report, ActivityReport):
		raise TypeError(f"the view shows an ActivityReport, not {type(report).__name__}")
	return {
		"period": {"first": format_date(first), "last": format_date(last)},
		"rows": [
			{
				"reference": row.reference,
				"date": format_date(row.date),
				"person": row.person,
				"project": row.project,
				"activity": row.activity,
				"description": row.description,
				"duration": row.billed_text,
			}
			for row in report.rows
		],
		"subtotals": [
			{
				"project": subtotal.project,
				"entries": subtotal.entries,
				"duration": subtotal.totals.billed_text,
			}
			for subtotal in report.subtotals
		]
		if len(report.subtotals) > 1
		else [],
		"total": {
			"entries": report.entries,
			"duration": report.totals.billed_text,
			"hours": format_hours(invoice_hours),
		},
	}
