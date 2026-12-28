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

import dataclasses
from collections.abc import Iterable, Mapping, Set
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from enum import StrEnum
from types import MappingProxyType

from stempelwerk import settings_rules
from stempelwerk.kimai.client import TimesheetQuery
from stempelwerk.kimai.fetch_result import Detail, Reason
from stempelwerk.kimai.records import KimaiCustomer, KimaiEntry, KimaiPage, KimaiRecordError
from stempelwerk.mapping.rules import (
	CUSTOMER_OF_OTHER_COMPANY,
	EMPLOYEE_OF_OTHER_COMPANY,
	PROJECT_OF_OTHER_COMPANY,
	PROJECT_OF_OTHER_CUSTOMER,
	MappingKind,
	MappingResult,
	MappingTable,
	of_other_company,
	project_conflicts,
	resolve_parts,
)
from stempelwerk.timesheet_fields import (
	KimaiReferences,
	Stale,
	State,
	dump_references,
	kimai_id_value,
	load_references,
	parse_kimai_id,
	references_of,
)

SECONDS_PER_HOUR = 3600

# The fewest entries of a clean read that let one user stand for "the token sees only its own entries". Below it, a
# quiet week of a team may well be one person's work; from a handful on, one name is worth the one request to
# /api/users/me that tells whether it is the token's own.
OWN_ONLY_MINIMUM = 5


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


def running_query(start_date: date, *, read: bool = False) -> TimesheetQuery:
	"""The running entries of the same set, only to count them: one entry per page, whose X-Total-Count header
	gives the number without reading them. With `read` whole pages, for a shared Kimai, where only the entries of
	the own customers count and the header knows no customer."""
	return TimesheetQuery(
		begin=datetime.combine(start_date, time.min),
		user="all",
		active=True,
		exported=False,
		billable=True,
		full=read,
		**({} if read else {"size": 1}),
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
	parser, and the running entries that turned up although the query leaves them out."""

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


@dataclass(frozen=True, slots=True)
class Split:
	"""The entries of one read as they concern a connection: its own, the ids of the ones that belong to another
	connection to the same Kimai, and the ones whose customer no connection names, by that customer."""

	own: tuple[KimaiEntry, ...]
	foreign: frozenset[int] = frozenset()
	undistributed: tuple[tuple[KimaiCustomer, int], ...] = ()


def split(entries: Iterable[KimaiEntry], own: Set[int] | None, others: Set[int] = frozenset()) -> Split:
	"""Divide the open set of a Kimai that several connections share by the Kimai customer of each entry. `own` are
	the customers the connection names, `others` those the other connections name; None for `own` says that no other
	connection leads to this Kimai, and then every entry is the connection's own.

	A customer that no connection names is nobody's: its entries are neither imported nor marked, only counted per
	customer, until a person says whose they are. One that both lists held would be decided for neither; the
	connection refuses to be saved like that."""
	entries = tuple(entries)
	if own is None:
		return Split(entries)
	mine, foreign, nobodys = [], set(), {}
	for entry in entries:
		customer = entry.project.customer
		if customer.id in own and customer.id not in others:
			mine.append(entry)
		elif customer.id in others and customer.id not in own:
			foreign.add(entry.id)
		else:
			_, count = nobodys.get(customer.id, (customer, 0))
			nobodys[customer.id] = (customer, count + 1)
	return Split(tuple(mine), frozenset(foreign), tuple(nobodys[key] for key in sorted(nobodys)))


def users_of(entries: Iterable[KimaiEntry]) -> frozenset[int]:
	"""The ids of the Kimai users the entries belong to, each once."""
	return frozenset(entry.user.id for entry in entries)


def sole_user(collected: Collected) -> int | None:
	"""The one Kimai user of a clean read of at least OWN_ONLY_MINIMUM entries, else None.

	Kimai 2.74.0 lists only the API user's own entries for `user=all` when its role lacks view_other_timesheet, and
	says nothing about it (src/API/TimesheetController.php:141-166). When the one user named here is the token's own
	(KimaiClient.me), the run warns. A read that refused entries is left alone: a refused entry may belong to anyone."""
	if not collected.clean or len(collected.entries) < OWN_ONLY_MINIMUM:
		return None
	users = users_of(collected.entries)
	return next(iter(users)) if len(users) == 1 else None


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
# references, and ERPNext rounds the hours it derives, so comparing them would find a change that is none. The
# description is compared through the digest in the references (see `changed`), as Frappe stores it sanitised.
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


@dataclass(frozen=True, slots=True)
class Resolution:
	"""What the mapping decides for one Timesheet: its targets, its company and its state. The fetch writes it with
	the rest of the entry; a saved, changed or deleted mapping row writes it alone onto the open drafts it concerns,
	from their stored references. The names are those of Draft, so one function writes either onto a Timesheet."""

	employee: str | None
	customer: str | None
	company: str | None
	state: State
	missing_part: str
	activity_type: str | None
	project: str | None


# The values of a stored Timesheet that a Resolution decides, keyed as COMPARED names them.
RESOLVED = ("employee", "customer", "company", "state", "missing_part", "activity_type", "project")


def resolution_for(
	result: MappingResult,
	*,
	company: str,
	project_company: str | None,
	employee_company: str | None,
	project_customer: str | None,
	customer_elsewhere: bool,
) -> Resolution:
	"""The resolution of a mapping result: the state is decided anew from the mapping every time.

	The company is always the one of the connection. A project or an employee of another company would carry the
	hours over to it, so it is left off the Timesheet, and the entry stays unmapped with that as its reason. So is a
	customer that is restricted to other companies (`customer_elsewhere`): ERPNext would refuse the Timesheet."""
	foreign_project = of_other_company(company, project_company)
	foreign_employee = of_other_company(company, employee_company)
	conflict = ""
	if foreign_project:
		conflict = PROJECT_OF_OTHER_COMPANY
	elif foreign_employee:
		conflict = EMPLOYEE_OF_OTHER_COMPANY
	elif customer_elsewhere:
		conflict = CUSTOMER_OF_OTHER_COMPANY
	elif project_conflicts(result, project_customer):
		conflict = PROJECT_OF_OTHER_CUSTOMER
	missing_part = result.reason or conflict
	return Resolution(
		employee=None if foreign_employee else result.employee,
		customer=None if customer_elsewhere else result.customer,
		company=company,
		state=State.UNMAPPED if missing_part else State.MAPPED,
		missing_part=missing_part,
		activity_type=result.activity_type,
		project=None if foreign_project else result.project,
	)


def draft_for(
	entry: KimaiEntry,
	result: MappingResult,
	*,
	zone: tzinfo,
	company: str,
	project_company: str | None,
	employee_company: str | None,
	project_customer: str | None,
	customer_elsewhere: bool,
) -> Draft:
	"""The Timesheet of a finished entry: its resolution (see resolution_for) and what Kimai says of the entry."""
	references = references_of(entry)
	resolved = resolution_for(
		result,
		company=company,
		project_company=project_company,
		employee_company=employee_company,
		project_customer=project_customer,
		customer_elsewhere=customer_elsewhere,
	)
	from_time = local_naive(entry.begin, zone)
	return Draft(
		kimai_id=kimai_id_value(entry.id),
		employee=resolved.employee,
		customer=resolved.customer,
		company=resolved.company,
		state=resolved.state,
		missing_part=resolved.missing_part,
		references=dump_references(references),
		from_time=from_time,
		to_time=from_time + timedelta(seconds=references.seconds),
		hours=hours_of(references.seconds),
		activity_type=resolved.activity_type,
		project=resolved.project,
		description=entry.description,
		is_billable=1,
	)


def resolve_stored(
	entry_id: int, references: KimaiReferences, table: MappingTable, *, employee_required: bool
) -> MappingResult:
	"""Where a kept entry belongs, from the references stored on its Timesheet instead of a fresh read of Kimai; the
	same decision as mapping.rules.resolve on the entry the references were taken from."""
	parts = {kind: (references.of(kind).id, references.of(kind).name) for kind in MappingKind}
	return resolve_parts(entry_id, parts, table, employee_required=employee_required)


def concerns(references: KimaiReferences, kind: MappingKind | str, kimai_id: int) -> bool:
	"""Whether a mapping row of this kind and Kimai id decides part of the entry the references belong to. Only
	those Timesheets are resolved again when the row is saved, changed or deleted."""
	return references.of(kind).id == kimai_id


def _plain(value: object) -> object:
	# The database gives NULL where the app wrote an empty text, and a Check comes back as 0 or 1.
	if value is None:
		return ""
	if isinstance(value, bool):
		return int(value)
	return value


# Compared by _kimai_changed, from what Kimai sent last time.
_FROM_KIMAI = ("references", "description")


def changed(draft: Draft, stored: Mapping[str, object]) -> bool:
	"""Whether the stored values, keyed by the names of COMPARED, differ from the draft.

	The description is judged by what Kimai sent last time, not by what Frappe stored: on save Frappe sanitises a
	text field with markup (frappe/model/document.py:3355-3391, _sanitize_content, at v16.61.0), so "&" comes back as
	"&amp;" and a tag may be gone, and comparing the stored text would find a change on every run."""
	if any(
		_plain(getattr(draft, name)) != _plain(stored.get(name))
		for name in COMPARED
		if name not in _FROM_KIMAI
	):
		return True
	return _kimai_changed(draft, stored.get("references"), stored.get("description"))


def _kimai_changed(draft: Draft, references: object, description: object) -> bool:
	"""Whether the references and the description Kimai sends now differ from those stored. References with the
	digest of the description answer it alone; references without one (version 1) compare the stored text once, and
	the next save stores the digest."""
	if _plain(references) == draft.references:
		return False
	try:
		kept = load_references(references)
	except ValueError:
		return True
	if kept.description_digest is not None:
		return True
	fresh = dataclasses.replace(load_references(draft.references), description_digest=None)
	return fresh != kept or _plain(draft.description) != _plain(description)


def resolution_changed(resolution: Resolution, stored: Mapping[str, object]) -> bool:
	"""Whether the stored values, keyed by the names of RESOLVED, differ from the resolution. A Timesheet that
	already holds it is not saved again, so it keeps its modified time and gets no new version."""
	return any(_plain(getattr(resolution, name)) != _plain(stored.get(name)) for name in RESOLVED)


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
	CANCELLED = "timesheet_cancelled"
	NOT_REMOVED = "not_removed"
	HELD_ELSEWHERE = "held_elsewhere"
	STALE_GONE = "stale_gone"
	STALE_MOVED = "stale_moved"
	STALE_CHANGED = "stale_changed"


PROBLEM_TEXTS: Mapping[Problem, str] = MappingProxyType(
	{
		Problem.OVERLAP: "overlaps another Timesheet of the same person (Projects Settings)",
		Problem.MISSING_LINK: "a mapped ERPNext record no longer exists",
		Problem.MANDATORY: "ERPNext requires a value the entry does not give",
		Problem.VALIDATION: "ERPNext refused the Timesheet",
		Problem.ERROR: "unexpected error while saving the Timesheet",
		Problem.CANCELLED: "its Timesheet is cancelled and holds the Kimai id",
		Problem.NOT_REMOVED: "left Kimai's open set, but ERPNext refused to delete its draft",
		Problem.HELD_ELSEWHERE: (
			"another connection holds its Timesheet from the time the customer was its own; it is imported here once that one is gone"
		),
		Problem.STALE_MOVED: (
			"its Kimai customer belongs to another connection now, after its Timesheet was submitted; the Timesheet stays as it is"
		),
		Problem.STALE_GONE: "left Kimai's open set after its Timesheet was submitted; the Timesheet stays as it is",
		Problem.STALE_CHANGED: (
			"changed in Kimai or in its mapping after its Timesheet was submitted; the change was not applied"
		),
	}
)

# An entry whose customer moved to another connection is gone from what this one reads.
_STALE = MappingProxyType(
	{
		Problem.STALE_GONE: Stale.GONE,
		Problem.STALE_MOVED: Stale.GONE,
		Problem.STALE_CHANGED: Stale.CHANGED,
	}
)


def stale_reason(problem: Problem) -> Stale | None:
	"""The stale reason a problem leaves on a submitted Timesheet, or None."""
	return _STALE.get(problem)


def marked(*, exported_at: object, pending: object) -> bool:
	"""Whether the absence of a stored Timesheet's entry from Kimai's open set may be the app's own doing, so that it
	says nothing about the entry: such a Timesheet is neither removed nor marked stale.

	Kimai took the app's mark at some time (`exported_at`, the time kept on the Timesheet), or the mark is still
	pending after the catch-up of the run (`pending`): Kimai may have taken it while the flag could not be written,
	or another round may be setting it at this moment. An entry that was deleted in Kimai before its mark is neither:
	the catch-up clears its flag without a time. Only the Timesheet is asked; what lists it elsewhere in ERPNext is
	no concern of the fetch."""
	return bool(exported_at) or bool(pending)


class Seen(StrEnum):
	"""What a run does about the mark of a stored Timesheet whose entry it read in Kimai's open set."""

	FLAG = "flag"
	FORGET = "forget"
	KEEP = "keep"


def seen_open(*, marks: bool, pending: object, exported_at: object) -> Seen:
	"""What becomes of the mark of a Timesheet whose entry the run has just read in Kimai's open set, where Kimai
	shows it without the mark, whatever the Timesheet says.

	With the mark switched on (`marks`) the Timesheet is flagged as pending and its entry marked after the run's
	commit, unless it is flagged already: the catch-up at the start of the same run tried that one. This is also
	what marks, once the mark is switched on, the entries imported while it was off.

	With the mark switched off, a flag or the time of a mark left from the days it was on is forgotten: nothing is
	going to set the mark, and the entry is shown open, so it is expected in the open set from now on like every
	other, updated when it changes and removed when it vanishes (`marked`). A Timesheet whose entry is not read
	in the open set is never asked here and keeps both: Kimai may well hold its mark."""
	if marks:
		return Seen.KEEP if pending else Seen.FLAG
	return Seen.FORGET if pending or exported_at else Seen.KEEP


def undistributed(text: str) -> Detail:
	"""One Kimai customer of a shared Kimai that no connection names; `text` is messages.undistributed_text."""
	return Detail(None, Reason.UNDISTRIBUTED, text)


def not_saved(entry_id: int, problem: Problem) -> Detail:
	return Detail(entry_id, Reason.NOT_SAVED, f"{problem.value}: {PROBLEM_TEXTS[problem]}")


def own_only(text: str) -> Detail:
	"""The warning that every entry read is the token's own; `text` is the translated sentence of
	messages.own_entries_text, which names the permission and never the token."""
	return Detail(None, Reason.OWN_ONLY, text)


def unreadable(error: KimaiRecordError) -> Detail:
	"""The detail of a refused entry: its id and the path of the field, never the value, which may be personal."""
	return Detail(error.entry_id, Reason.UNREADABLE, f"unreadable: field {error.field} could not be read")
