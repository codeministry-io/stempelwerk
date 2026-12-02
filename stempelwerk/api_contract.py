"""The contract between the billing page and the server: what each method accepts, and the shape of what it answers.

This is the one file the page is built against. Arguments arrive from `frappe.call` as text: a form-encoded request
carries strings only, a JSON body may carry a list or a number, and an argument the page leaves out arrives as None
or as an empty string. Every reader below takes exactly the forms written in its docstring and refuses anything
else with a ContractError, which carries a stable code and the name of the field, never a sentence: the Frappe layer
(stempelwerk/api.py) turns the pair into a translated message. Nothing is guessed: a value that could mean two
things is refused, because an invoice for the wrong period or customer costs more than a request sent again.

A call the server refuses fails as Frappe fails any call: HTTP 417 for a ValidationError, with `exc_type` and the
translated message in `_server_messages`. Where the refusal has a stable code, the error response also carries it
at its top level, as REFUSAL_KEYS: `refusal`, the code, and `refused`, each refused Timesheet with its code, when
there are any (stempelwerk.api.refusal_codes), so the page reacts to the code and shows the message as it is.

The answers are listed in METHODS as their top-level keys, and the small ones are built by the frozen values at the
end, so the server cannot answer in a shape the page does not know. The larger answers (overview, entries, preview)
are the plain values of stempelwerk.billing.preview with the period added, as the docstrings there describe.

No Frappe import, so it is tested completely without a bench.
"""

import datetime
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from stempelwerk.billing.grouping import Grouping, parse_grouping
from stempelwerk.billing.preview import EntryState, Period, calendar_month, period_as_json
from stempelwerk.billing.rounding import RoundedDuration, RoundingRule, clock, parse_rule, round_entry, total
from stempelwerk.billing.run_rules import (
	CustomerOutcome,
	RunState,
	UndoDecision,
	UndoRefusal,
	retry_refusal,
	totals,
)
from stempelwerk.mapping.rules import MappingError, MappingKind, read_kimai_id

# A Frappe document name is at most 140 characters, the length of the name column; a longer one names nothing.
MAX_NAME = 140
# The exclusion reason is kept in a Data field of the Timesheet, which holds 140 characters.
MAX_REASON = 140
# One request acts on at most this many Timesheets: the page selects within one customer and period, and a bound
# keeps one request from holding a lock on the whole table.
MAX_TIMESHEETS = 500
# A selection the page adds up is read with GET, so its names travel in the query string. 200 names of a Timesheet
# series, quoted and encoded as a JSON array, stay well below the 8 KiB a request line may take behind a common
# reverse proxy (nginx's large_client_header_buffers), where 500 would not.
MAX_SELECTION = 200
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

	def __init__(self, code: Code, field: Field, limit: int | None = None):
		super().__init__(f"{field}: {code}")
		self.code = code
		self.field = field
		# The bound a list went over, so the message names the bound of the method that refused it.
		self.limit = limit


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


def read_period_or_default(month: object = None, first: object = None, last: object = None) -> Period | None:
	"""The period as read_period reads it, or None when the page sent no part of one: the layer then takes the
	previous calendar month of the site's today, so no browser clock decides which month is billed. Half a period is
	still refused as read_period refuses it. Only the overview takes this; every other method needs its period."""
	if _absent(month) and _absent(first) and _absent(last):
		return None
	return read_period(month, first, last)


def read_customer(value: object) -> str:
	"""The name of an ERPNext Customer, without surrounding space; whether it exists is the layer's to check."""
	return _text(Field.CUSTOMER, value)


def read_customer_or_unassigned(value: object) -> str | None:
	"""A customer as read_customer reads it, or None when the page sent none: the entries whose Kimai customer has no
	ERPNext customer yet. Only `entries` takes this; a preview or a draft always names its customer, since nothing
	without a customer is ever priced."""
	return None if _absent(value) else read_customer(value)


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


def read_timesheets(value: object, limit: int = MAX_TIMESHEETS) -> tuple[str, ...]:
	"""Timesheet names, as a JSON array of strings (what `frappe.call` sends for a list in a form) or as a list of
	strings (a JSON body). One to `limit` names, MAX_TIMESHEETS unless a method bounds them lower, each once; a name
	sent twice means the page lost track of its selection, so it is refused rather than folded."""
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
	if len(value) > limit:
		raise ContractError(Code.TOO_MANY, Field.TIMESHEETS, limit)
	names = tuple(_text(Field.TIMESHEETS, name) for name in value)
	if len(set(names)) != len(names):
		raise ContractError(Code.DUPLICATE, Field.TIMESHEETS)
	return names


def read_selection(value: object) -> tuple[str, ...]:
	"""The Timesheet names of a selection to add up, as read_timesheets reads them, at most MAX_SELECTION."""
	return read_timesheets(value, MAX_SELECTION)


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

# The realtime events the server publishes, each to named users (frappe.publish_realtime with user=). The fetch event
# goes to the user who started the fetch and carries the fetch_status answer of the run once it ends. The batch event
# carries {"run", "done", "total", "finished"} while the run goes and once it ends, and the message after each
# customer also {"customer", "outcome"}: the customer just handled and its run_rules.Outcome value. That full message
# goes to the person the job runs as and to the person who started the run; every other user of the page gets the
# same event with the four keys alone, so their page reloads batch_status, which shows them what they may read.
FETCH_EVENT = "stempelwerk_fetch"
BATCH_EVENT = "stempelwerk_batch"

PERIOD_ARGUMENTS = (Field.MONTH.value, Field.FIRST.value, Field.LAST.value)
# The last run of the fetch log, or None before the first run. "counts" holds the numbers the log keeps per run.
LAST_RUN_KEYS = ("name", "started", "finished", "status", "counts", "error")
TIMESHEET_KEYS = ("name", "state", "exclusion_reason")
# The codes of the reasons an undo is refused: an invoice of the run has been submitted, the run has not ended yet,
# or it has been undone already. The first is the one the undo answered from the start; the others were errors once.
UNDO_BLOCKED_SUBMITTED = "submitted"
UNDO_NOT_FINISHED = "not_finished"
UNDO_ALREADY_UNDONE = "already_undone"
# The run made a draft for a customer the user may not read: only someone who may read every one of them undoes it.
UNDO_NOT_ALL_VISIBLE = "not_all_visible"
UNDO_REASONS = (UNDO_BLOCKED_SUBMITTED, UNDO_NOT_FINISHED, UNDO_ALREADY_UNDONE, UNDO_NOT_ALL_VISIBLE)
# The keys of a run in batch_status and of each run in batch_runs.
RUN_KEYS = ("name", "state", "period", "rule", "grouping", "started_by", "started_on", "finished_on")
RUN_LIST_KEYS = ("name", "state", "period", "started_on", "finished_on", "drafts", "skipped", "failed")
OUTCOME_KEYS = ("customer", "outcome", "invoice", "reason_code", "reason_text", "amount", "hours", "entries")
CURRENCY_KEYS = ("code", "symbol", "symbol_on_right", "precision", "number_format")
# batch_runs answers the newest runs, at most this many: the dialog lists the last few, and the desk's list of
# Billing Runs holds the rest.
MAX_RUNS = 20
# A Currency field of Frappe is a decimal(21,9) column, so no currency is written with more places.
MAX_PRECISION = 9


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
		(
			"period",
			"rule",
			"grouping",
			"unit",
			"customers",
			"unassigned",
			"totals",
			"unassigned_counts",
			"unreadable",
			"currency",
		),
		"Every customer with open entries: overview_as_json, period, Currency; no period: the site's last month.",
	),
	Method(
		"entries",
		"GET",
		(Field.CUSTOMER.value, *PERIOD_ARGUMENTS, Field.RULE.value),
		("period", "customer", "rule", "entries", "left_out", "missing_values", "counts", "currency"),
		"The open entries of one customer as preview_as_json has them; no customer: the entries without one.",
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
			"missing_values",
			"counts",
			"currency",
		),
		"The invoice of one customer as the draft would get it: preview_as_json with period, customer, currency.",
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
		"Deletes the drafts of a run, or answers why it cannot: blocked is None or UndoResult's {reason, invoice}.",
	),
	Method(
		"batch_status",
		"GET",
		(Field.RUN.value,),
		("run", "totals", "customers", "undo", "retry", "currency"),
		"One billing run read again: RunStatus, with whether undo and retry are allowed and why not.",
	),
	Method(
		"batch_runs",
		"GET",
		(),
		("runs",),
		"The newest billing runs, at most MAX_RUNS, newest first, each with RUN_LIST_KEYS.",
	),
	Method(
		"retry_batch",
		"POST",
		(Field.RUN.value,),
		("run",),
		"Works the failed customers of a run that finished with errors again; progress follows as BATCH_EVENT.",
		BATCH_EVENT,
	),
	Method(
		"setup_status",
		"GET",
		(),
		("enabled", "complete", "ready", "problems", "can_open_settings"),
		"Whether billing is set up: SetupStatus, each problem a SetupProblem code; never any part of the token.",
	),
	Method(
		"selection_total",
		"GET",
		(Field.TIMESHEETS.value, Field.RULE.value),
		("entries", "recorded_seconds", "billed_seconds", "recorded_text", "billed_text"),
		"How many of at most MAX_SELECTION open entries were selected, and their durations: SelectionTotal.",
	),
)

# The keys a refused call adds to its error response, beside Frappe's own exc_type and _server_messages.
REFUSAL_KEYS = ("refusal", "refused")


def refusal_of(error: BaseException) -> dict:
	"""What a refused call adds to its error response: the stable code the layers below set as the attribute
	`refusal` of the raised error, and `refused`, each refused Timesheet with its code, when there are any. An error
	without a code of text adds nothing, so the page falls back to the message; nothing is made up for it."""
	code = getattr(error, "refusal", None)
	if not isinstance(code, str) or not code:
		return {}
	answer: dict = {"refusal": str(code)}
	refused = getattr(error, "refused", None)
	if isinstance(refused, Mapping) and refused:
		answer["refused"] = {str(name): str(value) for name, value in refused.items()}
	return answer


@dataclass(frozen=True, slots=True)
class SelectionTotal:
	"""The answer of selection_total: how many entries are selected, and their recorded and billed seconds under the
	rule, each entry rounded by rounding.round_entry and the results added by rounding.total, as the preview rounds
	and adds. So the figure beside a selection never disagrees with the entries, and the page adds nothing itself."""

	entries: int
	duration: RoundedDuration

	@classmethod
	def of(cls, seconds: Iterable[int], rule: RoundingRule) -> SelectionTotal:
		rounded = [round_entry(value, rule) for value in seconds]
		return cls(entries=len(rounded), duration=total(rounded))

	def as_json(self) -> dict:
		return {
			"entries": self.entries,
			"recorded_seconds": self.duration.recorded,
			"billed_seconds": self.duration.billed,
			"recorded_text": clock(self.duration.recorded),
			"billed_text": clock(self.duration.billed),
		}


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


_UNDO_CODES = {
	UndoRefusal.INVOICE_SUBMITTED: UNDO_BLOCKED_SUBMITTED,
	UndoRefusal.NOT_FINISHED: UNDO_NOT_FINISHED,
	UndoRefusal.ALREADY_UNDONE: UNDO_ALREADY_UNDONE,
	UndoRefusal.NOT_ALL_VISIBLE: UNDO_NOT_ALL_VISIBLE,
}


def undo_reason(refusal: UndoRefusal) -> str:
	"""The code of UNDO_REASONS the page gets for a refusal of run_rules.may_undo."""
	return _UNDO_CODES[UndoRefusal(refusal)]


@dataclass(frozen=True, slots=True)
class UndoResult:
	"""The answer of undo_batch: the deleted drafts, or why the run cannot be undone. `blocked_by` names the submitted
	invoice that locks the run; `reason` is a code of UNDO_REASONS, the submitted invoice's when left out with an
	invoice given. A run still running or undone already is answered, not raised, so the page shows a state."""

	run: str
	deleted: tuple[str, ...]
	blocked_by: str | None
	reason: str | None = None

	def __post_init__(self) -> None:
		if self.reason is not None and self.reason not in UNDO_REASONS:
			raise ValueError(f"{self.reason!r} is not a reason an undo is refused for")
		if self.reason is not None and self.deleted:
			raise ValueError("a refused undo deletes nothing")

	@classmethod
	def refused(cls, run: str, refusal: UndoRefusal, invoice: str | None = None) -> UndoResult:
		return cls(run=run, deleted=(), blocked_by=invoice, reason=undo_reason(refusal))

	def as_json(self) -> dict:
		blocked = None
		if self.blocked_by is not None or self.reason is not None:
			blocked = {"reason": self.reason or UNDO_BLOCKED_SUBMITTED, "invoice": self.blocked_by}
		return {
			"run": self.run,
			"undone": blocked is None,
			"deleted": list(self.deleted),
			"blocked": blocked,
		}


@dataclass(frozen=True, slots=True)
class Currency:
	"""The currency the amounts of an answer are in, and what the page needs to write them: the code, the symbol
	(the code when the currency has none), whether the symbol stands after the amount, the decimal places, and the
	number format as Frappe writes it ("#.###,##"). The amounts of the answers stay fixed-point text; this only says
	how to show them, the way frappe.boot's sysdefaults describe the site's own currency."""

	code: str
	symbol: str | None
	symbol_on_right: bool
	precision: int
	number_format: str

	def __post_init__(self) -> None:
		if not isinstance(self.code, str) or not self.code.strip():
			raise ValueError(f"a currency has a code, got {self.code!r}")
		if isinstance(self.precision, bool) or not isinstance(self.precision, int):
			raise ValueError(f"the precision of a currency is a whole number, got {self.precision!r}")
		if not 0 <= self.precision <= MAX_PRECISION:
			raise ValueError(f"the precision of a currency lies between 0 and {MAX_PRECISION}")

	def as_json(self) -> dict:
		return {
			"code": self.code,
			"symbol": (self.symbol or "").strip() or self.code,
			"symbol_on_right": bool(self.symbol_on_right),
			"precision": self.precision,
			"number_format": self.number_format,
		}


def _decimal(value: Decimal) -> str:
	# Fixed-point text, as the billing answers write amounts: the page parses it back exactly.
	return format(value, "f")


def _moment(value: datetime.datetime | None) -> str | None:
	# A Datetime field holds the naive wall-clock time of the site's zone; the page shows it as it is.
	return None if value is None else value.isoformat()


@dataclass(frozen=True, slots=True)
class RunSummary:
	"""What batch_status and batch_runs say about a run itself, as its record holds it."""

	name: str
	state: RunState
	period: Period
	rule: RoundingRule
	grouping: Grouping
	started_by: str | None
	started_on: datetime.datetime | None
	finished_on: datetime.datetime | None

	def as_json(self) -> dict:
		return {
			"name": self.name,
			"state": RunState(self.state).value,
			"period": period_as_json(self.period),
			"rule": RoundingRule(self.rule).value,
			"grouping": Grouping(self.grouping).value,
			"started_by": self.started_by,
			"started_on": _moment(self.started_on),
			"finished_on": _moment(self.finished_on),
		}


def _outcome_json(row: CustomerOutcome) -> dict:
	return {
		"customer": row.customer,
		"outcome": row.outcome.value,
		"invoice": row.invoice or None,
		"reason_code": row.reason_code or None,
		"reason_text": row.reason_text or None,
		"amount": _decimal(row.amount),
		"hours": _decimal(row.hours),
		"entries": row.entries,
	}


@dataclass(frozen=True, slots=True)
class RunStatus:
	"""The answer of batch_status: the run, its totals and rows as run_rules derives them, and whether the page may
	offer undo and retry, each with the code of the reason when not: undo's a code of UNDO_REASONS with the
	submitted invoice that locks it, retry's a run_rules.RetryRefusal value. Undo is decided by may_undo from the
	invoices' status of this moment, so the button is disabled with its reason before anyone clicks it.

	`outcomes` are the rows the user may read, and the totals are made of them alone. `hidden_failed` counts the
	failed customers whose rows the user may not read: a retry is then refused as not_all_visible, as the undo is
	(run_rules.undo_for_reader), so nobody acts on a run they see only part of."""

	summary: RunSummary
	outcomes: tuple[CustomerOutcome, ...]
	undo: UndoDecision
	currency: Currency
	hidden_failed: int = 0

	def as_json(self) -> dict:
		figures = totals(self.outcomes)
		retry = retry_refusal(self.summary.state, self.outcomes, self.hidden_failed)
		return {
			"run": self.summary.as_json(),
			"totals": {
				"customers": figures.customers,
				"drafts": figures.drafts,
				"skipped": figures.skipped,
				"failed": figures.failed,
				"amount": _decimal(figures.amount),
				"hours": _decimal(figures.hours),
				"entries": figures.entries,
			},
			"customers": [_outcome_json(row) for row in self.outcomes],
			"undo": {
				"allowed": self.undo.allowed,
				"reason": None if self.undo.refusal is None else undo_reason(self.undo.refusal),
				"invoice": self.undo.blocking_invoice,
			},
			"retry": {"allowed": retry is None, "reason": None if retry is None else retry.value},
			"currency": self.currency.as_json(),
		}


@dataclass(frozen=True, slots=True)
class RunListRow:
	"""One run of batch_runs: the run and the counts its record keeps."""

	summary: RunSummary
	drafts: int
	skipped: int
	failed: int

	def as_json(self) -> dict:
		run = self.summary.as_json()
		return {
			**{key: run[key] for key in RUN_LIST_KEYS[:5]},
			"drafts": self.drafts,
			"skipped": self.skipped,
			"failed": self.failed,
		}


def runs_as_json(rows: Iterable[RunListRow]) -> dict:
	"""The answer of batch_runs, refusing more than MAX_RUNS rows: the layer reads at most that many."""
	values = [row.as_json() for row in rows]
	if len(values) > MAX_RUNS:
		raise ValueError(f"batch_runs answers at most {MAX_RUNS} runs, got {len(values)}")
	return {"runs": values}


class SetupProblem(StrEnum):
	"""What keeps billing from working, as a stable code the page translates, in the order the page lists them. The
	first six are the settings', the rest what an invoice needs from ERPNext."""

	DISABLED = "disabled"
	ADDRESS_MISSING = "address_missing"
	TOKEN_MISSING = "token_missing"  # noqa: S105 -- a code, not a token
	START_DATE_MISSING = "start_date_missing"
	COMPANY_MISSING = "company_missing"
	DEFAULT_ITEM_MISSING = "default_item_missing"
	PRICE_LIST_MISSING = "price_list_missing"
	PRICE_LIST_CURRENCY = "price_list_currency"
	FISCAL_YEAR_MISSING = "fiscal_year_missing"


_INCOMPLETE = frozenset(
	{
		SetupProblem.ADDRESS_MISSING,
		SetupProblem.TOKEN_MISSING,
		SetupProblem.START_DATE_MISSING,
		SetupProblem.COMPANY_MISSING,
		SetupProblem.DEFAULT_ITEM_MISSING,
	}
)


@dataclass(frozen=True, slots=True)
class SetupStatus:
	"""The answer of setup_status: `enabled` and `complete` for the settings (complete: every value billing needs is
	there, whether fetching is on or not), `ready` when nothing at all is in the way, the problems in the order of
	SetupProblem, and whether the user may open the settings, so the page links there only for those who can."""

	problems: frozenset[SetupProblem]
	can_open_settings: bool

	def as_json(self) -> dict:
		found = {SetupProblem(problem) for problem in self.problems}
		return {
			"enabled": SetupProblem.DISABLED not in found,
			"complete": not found & _INCOMPLETE,
			"ready": not found,
			"problems": [problem.value for problem in SetupProblem if problem in found],
			"can_open_settings": bool(self.can_open_settings),
		}
