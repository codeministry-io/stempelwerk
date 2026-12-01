"""The rows and totals of the activity report attached to an invoice draft.

The report lists every entry the draft bills. Its totals are summed from its own rows with `rounding.total` and
stated in hours with `rounding.hours`, the very functions the invoice quantity comes from, so a report built from
the same entries as the invoice states exactly the invoice's hours: no second rounding, no float on the way.

This module holds data only. It has no sentence for a reader and no column title: those belong to the Print Format
and its translations. It escapes nothing either: values reach the template as plain text and the template escapes
them, because escaping here as well would show the reader "&amp;amp;" for every "&".

No Frappe import, so it is tested completely without a bench.
"""

from collections.abc import Iterable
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
