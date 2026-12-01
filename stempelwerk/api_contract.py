"""The contract between the billing page and the server: what each method accepts, and the shape of what it answers.

This is the one file the page is built against. Arguments arrive from `frappe.call` as text: a form-encoded request
carries strings only, a JSON body may carry a list or a number, and an argument the page leaves out arrives as None
or as an empty string. Every reader below takes exactly the forms written in its docstring and refuses anything
else with a ContractError, which carries a stable code and the name of the field, never a sentence: the Frappe layer
(stempelwerk/api.py) turns the pair into a translated message. Nothing is guessed: a value that could mean two
things is refused, because an invoice for the wrong period or customer costs more than a request sent again.

The answers are listed in METHODS as their top-level keys, and the small ones are built by the frozen values at the
end, so the server cannot answer in a shape the page does not know. The larger answers (overview, entries, preview)
are the plain values of stempelwerk.billing.preview with the period added, as the docstrings there describe.

No Frappe import, so it is tested completely without a bench.
"""

import datetime
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from stempelwerk.billing.grouping import Grouping, parse_grouping
from stempelwerk.billing.preview import EntryState, Period, calendar_month
from stempelwerk.billing.rounding import RoundingRule, parse_rule
from stempelwerk.mapping.rules import MappingError, MappingKind, read_kimai_id

# A Frappe document name is at most 140 characters, the length of the name column; a longer one names nothing.
MAX_NAME = 140
# The exclusion reason is kept in a Data field of the Timesheet, which holds 140 characters.
MAX_REASON = 140
# One request acts on at most this many Timesheets: the page selects within one customer and period, and a bound
# keeps one request from holding a lock on the whole table.
MAX_TIMESHEETS = 500
# A custom period covers at most a year, so a typo in a year cannot make one request read every entry ever kept.
MAX_PERIOD_DAYS = 366

_MONTH = re.compile(r"[1-9][0-9]{3}-(0[1-9]|1[0-2])")
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class Field(StrEnum):
	"""The fields the page sends. Each value is the parameter name of the whitelisted methods."""

	MONTH = "month"
	FIRST = "first"
	LAST = "last"
	CUSTOMER = "customer"
	RULE = "rule"
	GROUPING = "grouping"
	TIMESHEETS = "timesheets"
	REASON = "reason"
	KIND = "kind"
	KIMAI_ID = "kimai_id"
	TARGET = "target"
	RUN = "run"


class Code(StrEnum):
	"""Why a field was refused. The values are stable: the page and the translations key on them."""

	MISSING = "missing"
	NOT_TEXT = "not_text"
	BLANK = "blank"
	TOO_LONG = "too_long"
	NOT_A_MONTH = "not_a_month"
	NOT_A_DATE = "not_a_date"
	BOTH_PERIODS = "both_periods"
	REVERSED = "reversed"
	UNKNOWN_CHOICE = "unknown_choice"
	NOT_A_LIST = "not_a_list"
	EMPTY_LIST = "empty_list"
	TOO_MANY = "too_many"
	DUPLICATE = "duplicate"
	NOT_AN_ID = "not_an_id"


class ContractError(ValueError):
	"""A field the page sent that the contract refuses, with the code of the reason."""

	def __init__(self, code: Code, field: Field):
		super().__init__(f"{field}: {code}")
		self.code = code
		self.field = field


def _absent(value: object) -> bool:
	# A form sends an empty field as "", a JSON body leaves it out; both mean the page did not send it.
	return value is None or value == ""


def _text(field: Field, value: object, limit: int = MAX_NAME) -> str:
	if _absent(value):
		raise ContractError(Code.MISSING, field)
	if not isinstance(value, str):
		raise ContractError(Code.NOT_TEXT, field)
	text = value.strip()
	if not text:
		raise ContractError(Code.BLANK, field)
	if len(text) > limit:
		raise ContractError(Code.TOO_LONG, field)
	return text


def _day(field: Field, value: object) -> datetime.date:
	text = _text(field, value)
	# fromisoformat alone would also take "20261103" and week dates; the page sends one form only.
	if not _DAY.fullmatch(text):
		raise ContractError(Code.NOT_A_DATE, field)
	try:
		return datetime.date.fromisoformat(text)
	except ValueError:
		raise ContractError(Code.NOT_A_DATE, field) from None


def read_period(month: object = None, first: object = None, last: object = None) -> Period:
	"""The period of a request: either `month` as "YYYY-MM", the whole calendar month, or `first` and `last` as
	"YYYY-MM-DD", both days included and at most MAX_PERIOD_DAYS apart. A month together with a day is refused
	rather than one of them chosen, and so is a range that ends before it starts."""
	if not _absent(month):
		if not (_absent(first) and _absent(last)):
			raise ContractError(Code.BOTH_PERIODS, Field.MONTH)
		text = _text(Field.MONTH, month)
		if not _MONTH.fullmatch(text):
			raise ContractError(Code.NOT_A_MONTH, Field.MONTH)
		year, number = text.split("-")
		return calendar_month(int(year), int(number))
	if _absent(first) and _absent(last):
		raise ContractError(Code.MISSING, Field.MONTH)
	start = _day(Field.FIRST, first)
	end = _day(Field.LAST, last)
	if end < start:
		raise ContractError(Code.REVERSED, Field.LAST)
	if (end - start).days >= MAX_PERIOD_DAYS:
		raise ContractError(Code.TOO_LONG, Field.LAST)
	return Period(start, end)


def read_customer(value: object) -> str:
	"""The name of an ERPNext Customer, without surrounding space; whether it exists is the layer's to check."""
	return _text(Field.CUSTOMER, value)


def read_reason(value: object) -> str:
	"""Why entries are excluded: text of at most MAX_REASON characters that is not blank."""
	return _text(Field.REASON, value, MAX_REASON)


def read_run(value: object) -> str:
	"""The name of a billing run."""
	return _text(Field.RUN, value)


def read_rule(value: object) -> RoundingRule:
	"""The rounding rule by its stored value: "none", "6" or "15"."""
	text = _text(Field.RULE, value)
	try:
		return parse_rule(text)
	except ValueError:
		raise ContractError(Code.UNKNOWN_CHOICE, Field.RULE) from None


def read_grouping(value: object) -> Grouping:
	"""The grouping by its stored value: "project", "activity", "project_activity" or "entry"."""
	text = _text(Field.GROUPING, value)
	try:
		return parse_grouping(text)
	except ValueError:
		raise ContractError(Code.UNKNOWN_CHOICE, Field.GROUPING) from None


def read_timesheets(value: object) -> tuple[str, ...]:
	"""Timesheet names, as a JSON array of strings (what `frappe.call` sends for a list in a form) or as a list of
	strings (a JSON body). One to MAX_TIMESHEETS names, each once; a name sent twice means the page lost track of
	its selection, so it is refused rather than folded."""
	if _absent(value):
		raise ContractError(Code.MISSING, Field.TIMESHEETS)
	if isinstance(value, str):
		try:
			value = json.loads(value)
		# A deeply nested array makes the decoder recurse too far; that is no list of names either.
		except ValueError, RecursionError:
			raise ContractError(Code.NOT_A_LIST, Field.TIMESHEETS) from None
	if not isinstance(value, list | tuple):
		raise ContractError(Code.NOT_A_LIST, Field.TIMESHEETS)
	if not value:
		raise ContractError(Code.EMPTY_LIST, Field.TIMESHEETS)
	if len(value) > MAX_TIMESHEETS:
		raise ContractError(Code.TOO_MANY, Field.TIMESHEETS)
	names = tuple(_text(Field.TIMESHEETS, name) for name in value)
	if len(set(names)) != len(names):
		raise ContractError(Code.DUPLICATE, Field.TIMESHEETS)
	return names


@dataclass(frozen=True, slots=True)
class MappingRequest:
	"""A mapping the page asks for: the Kimai thing of a kind and id, and the ERPNext document it maps to."""

	kind: MappingKind
	kimai_id: int
	target: str


def read_mapping(kind: object, kimai_id: object, target: object) -> MappingRequest:
	"""A mapping: `kind` one of "Customer", "Project", "Activity", "User"; `kimai_id` a positive whole number or its
	ASCII digits without a leading zero; `target` the name of the ERPNext document of the kind's DocType."""
	kind_text = _text(Field.KIND, kind)
	try:
		mapped_kind = MappingKind(kind_text)
	except ValueError:
		raise ContractError(Code.UNKNOWN_CHOICE, Field.KIND) from None
	if _absent(kimai_id):
		raise ContractError(Code.MISSING, Field.KIMAI_ID)
	try:
		number = read_kimai_id(kimai_id)
	except MappingError:
		raise ContractError(Code.NOT_AN_ID, Field.KIMAI_ID) from None
	return MappingRequest(mapped_kind, number, _text(Field.TARGET, target))


# --- the answers ------------------------------------------------------------------------------------------------

# The realtime events the server publishes to the user who started the work (frappe.publish_realtime with user=).
# The fetch event carries the fetch_status answer of the run once it ends; the batch event carries
# {"run", "done", "total", "finished"} while the run goes and once it ends.
FETCH_EVENT = "stempelwerk_fetch"
BATCH_EVENT = "stempelwerk_batch"

PERIOD_ARGUMENTS = (Field.MONTH.value, Field.FIRST.value, Field.LAST.value)
# The last run of the fetch log, or None before the first run. "counts" holds the numbers the log keeps per run.
LAST_RUN_KEYS = ("name", "started", "finished", "status", "counts", "error")
TIMESHEET_KEYS = ("name", "state", "exclusion_reason")
# The code of the one reason an undo is refused: an invoice of the run has been submitted.
UNDO_BLOCKED_SUBMITTED = "submitted"


@dataclass(frozen=True, slots=True)
class Method:
	"""One method of the page: its verb, the parameters it takes in order, the top-level keys of its answer, the
	realtime event that follows it, if any, and what it does."""

	name: str
	verb: str
	arguments: tuple[str, ...]
	answer: tuple[str, ...]
	doc: str
	realtime: str | None = None


METHODS: tuple[Method, ...] = (
	Method(
		"fetch_now",
		"POST",
		(),
		("queued", "job"),
		"Queues a fetch from Kimai unless one is queued or running already; the result follows as FETCH_EVENT.",
		FETCH_EVENT,
	),
	Method("fetch_status", "GET", (), ("last_run",), "The last fetch run with LAST_RUN_KEYS, or None."),
	Method(
		"overview",
		"GET",
		(*PERIOD_ARGUMENTS, Field.RULE.value, Field.GROUPING.value),
		("period", "rule", "grouping", "unit", "customers", "unassigned", "totals"),
		"Every customer with open entries in the period: overview_as_json with the period as period_as_json.",
	),
	Method(
		"entries",
		"GET",
		(Field.CUSTOMER.value, *PERIOD_ARGUMENTS, Field.RULE.value),
		("period", "customer", "rule", "entries", "left_out", "counts"),
		"The open entries of one customer; the lists and counts have the shape of preview_as_json.",
	),
	Method(
		"preview",
		"GET",
		(Field.CUSTOMER.value, *PERIOD_ARGUMENTS, Field.RULE.value, Field.GROUPING.value),
		(
			"period",
			"customer",
			"status",
			"rule",
			"grouping",
			"unit",
			"entries",
			"lines",
			"total",
			"totals",
			"left_out",
			"counts",
		),
		"The invoice of one customer as the draft would get it: preview_as_json with period and customer.",
	),
	Method(
		"exclude",
		"POST",
		(Field.TIMESHEETS.value, Field.REASON.value),
		("timesheets",),
		"Excludes the entries with the reason; answers each Timesheet with TIMESHEET_KEYS.",
	),
	Method(
		"include",
		"POST",
		(Field.TIMESHEETS.value,),
		("timesheets",),
		"Takes excluded entries back in; answers each Timesheet with TIMESHEET_KEYS.",
	),
	Method(
		"map",
		"POST",
		(Field.KIND.value, Field.KIMAI_ID.value, Field.TARGET.value),
		("mapping", "mapped"),
		"Saves the mapping and applies it to the open entries; answers the record and how many entries it mapped.",
	),
	Method(
		"create_draft",
		"POST",
		(Field.CUSTOMER.value, *PERIOD_ARGUMENTS, Field.RULE.value, Field.GROUPING.value),
		("invoice", "report"),
		"Creates the Sales Invoice draft of one customer; answers its name and the URL of the attached report.",
	),
	Method(
		"create_batch",
		"POST",
		(*PERIOD_ARGUMENTS, Field.RULE.value, Field.GROUPING.value),
		("run",),
		"Starts a billing run over every ready customer; progress follows as BATCH_EVENT.",
		BATCH_EVENT,
	),
	Method(
		"undo_batch",
		"POST",
		(Field.RUN.value,),
		("run", "undone", "deleted", "blocked"),
		"Deletes the drafts of a run, or answers why it cannot: blocked is None or {reason, invoice}.",
	),
)


@dataclass(frozen=True, slots=True)
class FetchQueued:
	"""The answer of fetch_now: whether a fetch was queued now, and the id of the job that runs it."""

	queued: bool
	job: str | None

	def as_json(self) -> dict:
		return {"queued": self.queued, "job": self.job}


@dataclass(frozen=True, slots=True)
class TimesheetState:
	"""One Timesheet after exclude or include."""

	name: str
	state: EntryState
	exclusion_reason: str | None

	def as_json(self) -> dict:
		return {"name": self.name, "state": self.state.value, "exclusion_reason": self.exclusion_reason}


def timesheets_as_json(states: Iterable[TimesheetState]) -> dict:
	"""The answer of exclude and include."""
	return {"timesheets": [state.as_json() for state in states]}


@dataclass(frozen=True, slots=True)
class MapResult:
	"""The answer of map: the Kimai Mapping record and the number of open entries it made mapped."""

	mapping: str
	mapped: int

	def as_json(self) -> dict:
		return {"mapping": self.mapping, "mapped": self.mapped}


@dataclass(frozen=True, slots=True)
class Draft:
	"""The answer of create_draft: the Sales Invoice draft and the URL of its activity report, None until attached."""

	invoice: str
	report: str | None

	def as_json(self) -> dict:
		return {"invoice": self.invoice, "report": self.report}


@dataclass(frozen=True, slots=True)
class BatchStarted:
	"""The answer of create_batch: the billing run that was started."""

	run: str

	def as_json(self) -> dict:
		return {"run": self.run}


@dataclass(frozen=True, slots=True)
class UndoResult:
	"""The answer of undo_batch: the deleted drafts, or the submitted invoice that locks the run."""

	run: str
	deleted: tuple[str, ...]
	blocked_by: str | None

	def as_json(self) -> dict:
		blocked = (
			None
			if self.blocked_by is None
			else {"reason": UNDO_BLOCKED_SUBMITTED, "invoice": self.blocked_by}
		)
		return {
			"run": self.run,
			"undone": self.blocked_by is None,
			"deleted": list(self.deleted),
			"blocked": blocked,
		}
