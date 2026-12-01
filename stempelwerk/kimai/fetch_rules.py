"""The decisions of the fetch from Kimai, without a Frappe import, so each one is tested without a bench.

stempelwerk.kimai.fetch reads the settings, Kimai and the site and writes the Timesheets; what it asks Kimai for,
what the one Timesheet of an entry holds, when a stored Timesheet counts as changed, which drafts go and what a run
reports is decided here.

The values a Timesheet takes follow ERPNext v16.61.0 (erpnext/projects/doctype/timesheet/ and timesheet_detail/):

- On save, `Timesheet.validate` recomputes `hours` from `to_time - from_time` whenever both are set
  (timesheet.py:105-110 calling timesheet_detail.py:60-63), and only then moves `to_time` to `from_time + hours`
  (timesheet.py:229 calling timesheet_detail.py:46-53). The row therefore gets `to_time = from_time + the seconds
  the app computed`, in naive wall-clock arithmetic, so the hours ERPNext derives are exactly those seconds even
  across a change of the clock; the break is not part of the row, which spans the working time only.
- `hours` and `billing_hours` are Float fields. The float of seconds / 3600 is exact for every whole number of
  minutes divisible into 3600 and otherwise off by far less than a microsecond; the exact seconds stay in the
  Kimai references, which every later calculation can read.
- `billing_hours` is only filled from `hours` while it is zero (timesheet_detail.py:65-72), so the app sets it
  itself on every save; a duration changed in Kimai would otherwise keep the old billed hours.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from enum import StrEnum
from types import MappingProxyType

from stempelwerk import settings_rules
from stempelwerk.kimai.client import TimesheetQuery
from stempelwerk.kimai.fetch_result import Detail, Reason
from stempelwerk.kimai.records import KimaiEntry, KimaiPage, KimaiRecordError
from stempelwerk.mapping.rules import PROJECT_OF_OTHER_CUSTOMER, MappingResult, project_conflicts
from stempelwerk.timesheet_fields import State, dump_references, kimai_id_value, parse_kimai_id, references_of

SECONDS_PER_HOUR = 3600


class Refusal(StrEnum):
	"""Why a run does not start; the error code of the fetch log."""

	DISABLED = "fetch_disabled"
	INCOMPLETE = "settings_incomplete"


def refusal(
	*,
	enabled: bool,
	address: str | None,
	token: str | None,
	start_date: object,
	company: str | None,
	default_item: str | None,
	interval: object,
) -> Refusal | None:
	"""Whether the saved settings let a run start. The settings form already refuses incomplete switched-on
	settings; this check repeats it, because a run must not trust that nothing changed the record since, and adds
	the company, which every Timesheet needs and the form does not require."""
	if not enabled:
		return Refusal.DISABLED
	checked = settings_rules.check(
		enabled=True,
		address=address,
		token=token,
		start_date=start_date,
		default_item=default_item,
		interval=interval,
	)
	if checked.problems or not (company or "").strip():
		return Refusal.INCOMPLETE
	return None


def query(start_date: date) -> TimesheetQuery:
	"""The complete open set: every stopped, billable, not exported entry of every user that begins on or after
	the start date. The begin is naive, the wall-clock midnight of the API user's zone, as the client requires."""
	return TimesheetQuery(
		begin=datetime.combine(start_date, time.min),
		user="all",
		active=False,
		exported=False,
		billable=True,
		full=True,
	)


def running_query(start_date: date) -> TimesheetQuery:
	"""The running entries of the same set, only to count them: one entry per page, whose X-Total-Count header
	gives the number without reading them."""
	return TimesheetQuery(
		begin=datetime.combine(start_date, time.min),
		user="all",
		active=True,
		exported=False,
		billable=True,
		full=False,
		size=1,
	)


def local_naive(moment: datetime, zone: tzinfo) -> datetime:
	"""An aware moment as the naive wall-clock time of the site's zone, the form of every Datetime in Frappe."""
	return moment.astimezone(zone).replace(tzinfo=None)


def hours_of(seconds: int) -> float:
	"""The hours ERPNext stores for a whole number of seconds."""
	if type(seconds) is not int or seconds < 0:
		raise ValueError(f"seconds must be a non-negative whole number, got {seconds!r}")
	return seconds / SECONDS_PER_HOUR


# The pages of a run


@dataclass(frozen=True, slots=True)
class Collected:
	"""What the pages of a run held: the finished entries in the order read, each id once, the refusals of the
	parser, and the running entries that turned up although the query excludes them."""

	entries: tuple[KimaiEntry, ...]
	refused: tuple[KimaiRecordError, ...]
	running: int

	@property
	def clean(self) -> bool:
		"""Whether every entry Kimai sent was read. Only a clean read may tell that an entry left the open set."""
		return not self.refused


def collect(pages: Iterable[KimaiPage]) -> Collected:
	"""The entries of every page. An entry may turn up on two pages when the set moves between two requests
	(see KimaiClient.timesheet_pages); it is the same entry, and the copy read last is the newer one."""
	entries: dict[int, KimaiEntry] = {}
	refused: list[KimaiRecordError] = []
	running = 0
	for page in pages:
		refused.extend(page.refused)
		for entry in page.entries:
			if entry.running:
				running += 1
				continue
			entries.pop(entry.id, None)
			entries[entry.id] = entry
	return Collected(entries=tuple(entries.values()), refused=tuple(refused), running=running)


# The one Timesheet of an entry


@dataclass(frozen=True, slots=True)
class Draft:
	"""What the Timesheet of one entry holds after a run: the fields of the Timesheet and of its one row."""

	kimai_id: str
	employee: str | None
	customer: str | None
	company: str | None
	state: State
	missing_part: str
	references: str
	from_time: datetime
	to_time: datetime
	hours: float
	activity_type: str | None
	project: str | None
	description: str
	is_billable: int


# The values a stored Timesheet is compared on. Hours and the end follow from the begin and the seconds in the
# references, and ERPNext rounds the hours it derives, so comparing them would find a change that is none.
COMPARED = (
	"employee",
	"customer",
	"company",
	"state",
	"missing_part",
	"references",
	"from_time",
	"activity_type",
	"project",
	"description",
	"is_billable",
)


def draft_for(
	entry: KimaiEntry,
	result: MappingResult,
	*,
	zone: tzinfo,
	settings_company: str | None,
	project_company: str | None,
	project_customer: str | None,
	kept_state: str | None,
) -> Draft:
	"""The Timesheet of a finished entry. `kept_state` is the state stored on its Timesheet, if it has one: a
	person's exclusion stays, every other state is decided anew. The company is the project's, else the settings'
	(plan, open point "company of the invoice")."""
	references = references_of(entry)
	if kept_state == State.EXCLUDED:
		state = State.EXCLUDED
	elif not result.mapped or project_conflicts(result, project_customer):
		state = State.UNMAPPED
	else:
		state = State.READY
	if result.mapped and project_conflicts(result, project_customer):
		missing_part = PROJECT_OF_OTHER_CUSTOMER
	else:
		missing_part = result.reason
	from_time = local_naive(entry.begin, zone)
	return Draft(
		kimai_id=kimai_id_value(entry.id),
		employee=result.employee,
		customer=result.customer,
		company=project_company or settings_company,
		state=state,
		missing_part=missing_part,
		references=dump_references(references),
		from_time=from_time,
		to_time=from_time + timedelta(seconds=references.seconds),
		hours=hours_of(references.seconds),
		activity_type=result.activity_type,
		project=result.project,
		description=entry.description,
		is_billable=1,
	)


def _plain(value: object) -> object:
	# The database gives NULL where the app wrote an empty text, and a Check comes back as 0 or 1.
	if value is None:
		return ""
	if isinstance(value, bool):
		return int(value)
	return value


def changed(draft: Draft, stored: Mapping[str, object]) -> bool:
	"""Whether the stored values, keyed by the names of COMPARED, differ from the draft."""
	return any(_plain(getattr(draft, name)) != _plain(stored.get(name)) for name in COMPARED)


def vanished(stored: Iterable[str], fetched: Iterable[int], *, clean: bool) -> tuple[str, ...]:
	"""The stored Kimai ids of drafts whose entry the run did not read, in a stable order. After a read that was
	not clean nothing goes: a refused entry may well be one of them. A value the app would not have written is
	left alone, since it cannot be told apart from a Timesheet a person keyed."""
	if not clean:
		return ()
	seen = set(fetched)
	gone = []
	for value in stored:
		try:
			entry_id = parse_kimai_id(value)
		except ValueError:
			continue
		if entry_id not in seen:
			gone.append(value)
	return tuple(gone)


# The details of a run


class Problem(StrEnum):
	"""Why an entry's Timesheet was not saved, as a stable code at the start of the detail's text. The texts never
	carry ERPNext's own message, which may name a person, a customer or a project."""

	OVERLAP = "overlap"
	MISSING_LINK = "missing_link"
	MANDATORY = "mandatory"
	VALIDATION = "validation"
	ERROR = "error"
	BILLED_CHANGED = "billed_changed"
	CANCELLED = "timesheet_cancelled"
	NOT_REMOVED = "not_removed"


PROBLEM_TEXTS: Mapping[Problem, str] = MappingProxyType(
	{
		Problem.OVERLAP: "overlaps another Timesheet of the same person (Projects Settings)",
		Problem.MISSING_LINK: "a mapped ERPNext record no longer exists",
		Problem.MANDATORY: "ERPNext requires a value the entry does not give",
		Problem.VALIDATION: "ERPNext refused the Timesheet",
		Problem.ERROR: "unexpected error while saving the Timesheet",
		Problem.BILLED_CHANGED: "changed in Kimai after it went onto an invoice; the change was not applied",
		Problem.CANCELLED: "its Timesheet is cancelled and holds the Kimai id",
		Problem.NOT_REMOVED: "left Kimai's open set, but ERPNext refused to delete its draft",
	}
)


def not_saved(entry_id: int, problem: Problem) -> Detail:
	return Detail(entry_id, Reason.NOT_SAVED, f"{problem.value}: {PROBLEM_TEXTS[problem]}")


def unreadable(error: KimaiRecordError) -> Detail:
	"""The detail of a refused entry: its id and the path of the field, never the value, which may be personal."""
	return Detail(error.entry_id, Reason.UNREADABLE, f"unreadable: field {error.field} could not be read")
