"""The contract between the page and the server: what each method accepts, and the shape of what it answers.

This is the one file the page is built against. Arguments arrive from `frappe.call` as text: a form-encoded request
carries strings only, a JSON body may carry a list or a number, and an argument the page leaves out arrives as None
or as an empty string. Every reader below takes exactly the forms written in its docstring and refuses anything
else with a ContractError, which carries a stable code and the name of the field, never a sentence: the Frappe layer
(stempelwerk/api.py) turns the pair into a translated message. Nothing is guessed: a value that could mean two
things is refused, because a mapping to the wrong record costs more than a request sent again.

A call the server refuses fails as Frappe fails any call: HTTP 417 for a ValidationError and 403 for a
PermissionError, with `exc_type` and the translated message in `_server_messages`. Where the refusal has a stable
code, the error response also carries it at its top level, as REFUSAL_KEYS: `refusal`, the code, and `refused`, each
refused Timesheet with its code, when there are any (stempelwerk.api.refusal_codes), so the page reacts to the code
and shows the message as it is. The codes this file knows are Refusal: `bad_<field>` for an argument a reader
refused, and `not_permitted` for a user without a role of PAGE_ROLES or without the right the call needs. The layers
below may add codes of their own.

The answers are listed in METHODS as their top-level keys and built by the frozen values at the end, so the server
cannot answer in a shape the page does not know. describe() gives all of it as plain values, for a tool that does
not read Python.

The overview in short, each point settled by a value or a reader below:

- `period` is required: "YYYY-MM", a calendar month, or "YYYY-MM-DD..YYYY-MM-DD", two days with both included, the
  first not after the last and at most MAX_PERIOD_DAYS in all. An entry belongs to the day its Timesheet starts.
- `customer` is the name of an ERPNext Customer, or NO_CUSTOMER for the entries without one, or left out for all.
- `state` is a StateFilter, left out for all. The marks are filtered by what the Timesheets hold, whether the
  export mark is switched on or not; `export_mark` of the overview says whether it is, and the page hides the
  tiles, the column and the texts of the mark when it is not.
- `page` counts from 1, left out for 1, at most MAX_PAGE; a page holds PAGE_SIZE entries, the latest day and start
  first. A page after the last is answered empty.
- The totals and the missing kinds follow the period and the customer, never the state. The customers and the
  total without a customer follow the period alone, so the list of the filter stays whole while one is chosen.
- Neither method refuses because the import is switched off or not set up: what was imported stays readable, and
  setup_status tells the page what to say.

No Frappe import, so it is tested completely without a bench.
"""

import calendar
import datetime
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum

from stempelwerk.mapping.rules import MappingError, MappingKind, read_kimai_id

# A Frappe document name is at most 140 characters, the length of the name column; a longer one names nothing.
MAX_NAME = 140

# The roles of the page: a user needs one of them for every method, and the right the method names besides
# (stempelwerk.api.NEEDS). The app creates no role of its own.
PAGE_ROLES = ("Accounts Manager", "Accounts User", "Projects Manager", "Projects User")

# The value of `customer` that asks for the entries without an ERPNext customer. No Customer can have it as its
# name: Frappe refuses a document name with < or > (frappe/model/naming.py, validate_name, at v16.62.0).
NO_CUSTOMER = "<none>"

# A period covers at most a year, so a typo in a year cannot make one request read every entry ever kept.
MAX_PERIOD_DAYS = 366
PERIOD_FORMS = ("YYYY-MM", "YYYY-MM-DD..YYYY-MM-DD")
# The entries of one page of the list, and the last page a request may name.
PAGE_SIZE = 100
MAX_PAGE = 10_000

# ASCII digits only: \d would take the digits of every script.
_MONTH = re.compile(r"([1-9][0-9]{3})-(0[1-9]|1[0-2])")
_DAY = r"[1-9][0-9]{3}-[0-9]{2}-[0-9]{2}"
_DAYS = re.compile(rf"({_DAY})\.\.({_DAY})")
_PAGE = re.compile(r"[1-9][0-9]{0,4}")

# The methods of the master data sync, which the form of a Kimai Connection calls and the page does not: the
# plan of the reconciliation, its confirmation and "Sync now". They are for the one role that administers the site
# and for no role of the page: the sync writes customers, projects and activities to Kimai and names records of
# ERPNext whatever the caller may read of those, like the sync log and the notes it works off.
SYNC_ROLE = "System Manager"
SYNC_METHODS = ("sync_plan", "sync_confirm", "sync_now")
# The most rows one list of a plan, and the list of what failed in a confirmation, names in an answer; the rest is
# counted. A site may hold thousands of records, and the answer stays small enough for a dialog. A plan is the rows
# its answer lists: a confirmation maps and creates those and no other, and the plan made after it holds the next
# ones (stempelwerk.sync.reconcile_rules.Plan.first).
MAX_SYNC_ROWS = 100
# The checksum that names a plan: 64 characters of lower-case hex (stempelwerk.sync.reconcile_rules.Plan.digest).
_PLAN = re.compile(r"[0-9a-f]{64}")


class Field(StrEnum):
	"""The fields the page sends. Each value is the parameter name of the whitelisted methods."""

	KIND = "kind"
	KIMAI_ID = "kimai_id"
	COMPANY = "company"
	TARGET = "target"
	PERIOD = "period"
	CUSTOMER = "customer"
	STATE = "state"
	PAGE = "page"
	PLAN = "plan"
	RECORD_TYPE = "record_type"
	RECORDS = "records"
	GROUP = "group"


class Code(StrEnum):
	"""Why a field was refused. The values are stable: the page and the translations key on them."""

	MISSING = "missing"
	NOT_TEXT = "not_text"
	BLANK = "blank"
	TOO_LONG = "too_long"
	UNKNOWN_CHOICE = "unknown_choice"
	NOT_AN_ID = "not_an_id"
	NOT_A_PERIOD = "not_a_period"
	PERIOD_REVERSED = "period_reversed"
	PERIOD_TOO_LONG = "period_too_long"
	NOT_A_PAGE = "not_a_page"
	NOT_A_PLAN = "not_a_plan"
	NOT_A_LIST = "not_a_list"
	TOO_MANY = "too_many"


class Refusal(StrEnum):
	"""The codes of `refusal` in an error response that the contract itself knows: one per field, for an argument
	its reader refused, and the one for a user who may not make the call. The values are stable."""

	BAD_KIND = "bad_kind"
	BAD_KIMAI_ID = "bad_kimai_id"
	BAD_COMPANY = "bad_company"
	BAD_TARGET = "bad_target"
	BAD_PERIOD = "bad_period"
	BAD_CUSTOMER = "bad_customer"
	BAD_STATE = "bad_state"
	BAD_PAGE = "bad_page"
	BAD_PLAN = "bad_plan"
	BAD_RECORD_TYPE = "bad_record_type"
	BAD_RECORDS = "bad_records"
	BAD_GROUP = "bad_group"
	NOT_PERMITTED = "not_permitted"


class ContractError(ValueError):
	"""A field the page sent that the contract refuses, with the code of the reason, and as `refusal` the code the
	error response carries for the field, which refusal_of reads."""

	def __init__(self, code: Code, field: Field):
		super().__init__(f"{field}: {code}")
		self.code = code
		self.field = field
		self.refusal = Refusal(f"bad_{Field(field).value}").value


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


@dataclass(frozen=True, slots=True)
class MappingRequest:
	"""A mapping the page asks for: the company whose connection it belongs to, the Kimai thing of a kind and id, and
	the ERPNext document it maps to."""

	company: str
	kind: MappingKind
	kimai_id: int
	target: str


def read_mapping(company: object, kind: object, kimai_id: object, target: object) -> MappingRequest:
	"""A mapping: `company` the name of a company; `kind` one of "Customer", "Project", "Activity", "User"; `kimai_id` a positive whole number or its
	ASCII digits without a leading zero; `target` the name of the ERPNext document of the kind's DocType."""
	named = _text(Field.COMPANY, company)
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
	return MappingRequest(named, mapped_kind, number, _text(Field.TARGET, target))


def read_company(value: object) -> str:
	"""The company whose connection a call means: the name of an ERPNext Company."""
	return _text(Field.COMPANY, value)


def read_optional_company(value: object) -> str | None:
	"""The company a call is limited to, or None for every one the user may see."""
	return None if _absent(value) else read_company(value)


# --- the requests of the overview -------------------------------------------------------------------------------


class StateFilter(StrEnum):
	"""The states the list is filtered by, one at a time; each is also a key of the totals. `mapped` and `unmapped`
	are the mapping state of an entry, `mark_set` and `mark_pending` its Mark, `stale` an entry with a StaleReason.
	The values are stable: the page keeps them in its address."""

	ALL = "all"
	MAPPED = "mapped"
	UNMAPPED = "unmapped"
	MARK_SET = "mark_set"
	MARK_PENDING = "mark_pending"
	STALE = "stale"


@dataclass(frozen=True, slots=True)
class Period:
	"""The days a request covers, both included, and the text that named them."""

	value: str
	first: datetime.date
	last: datetime.date

	def as_json(self) -> dict:
		return {"value": self.value, "first": self.first.isoformat(), "last": self.last.isoformat()}


@dataclass(frozen=True, slots=True)
class OverviewRequest:
	"""What the overview is asked for: a period and, if any, a customer or NO_CUSTOMER and a company."""

	period: Period
	customer: str | None
	company: str | None = None


@dataclass(frozen=True, slots=True)
class EntriesRequest:
	"""What a page of entries is asked for: a period, a customer or NO_CUSTOMER and a company if any, a state
	and the page."""

	period: Period
	customer: str | None
	state: StateFilter
	page: int
	company: str | None = None


def read_period(value: object) -> Period:
	"""A period: "YYYY-MM", the whole calendar month, or "YYYY-MM-DD..YYYY-MM-DD", both days included, the first
	not after the last, at most MAX_PERIOD_DAYS days in all. Years from 1000, ASCII digits, nothing left out."""
	text = _text(Field.PERIOD, value)
	month = _MONTH.fullmatch(text)
	if month:
		year, number = int(month[1]), int(month[2])
		last_day = calendar.monthrange(year, number)[1]
		return Period(text, datetime.date(year, number, 1), datetime.date(year, number, last_day))
	days = _DAYS.fullmatch(text)
	if not days:
		raise ContractError(Code.NOT_A_PERIOD, Field.PERIOD)
	try:
		first, last = datetime.date.fromisoformat(days[1]), datetime.date.fromisoformat(days[2])
	except ValueError:
		raise ContractError(Code.NOT_A_PERIOD, Field.PERIOD) from None
	if last < first:
		raise ContractError(Code.PERIOD_REVERSED, Field.PERIOD)
	if (last - first).days >= MAX_PERIOD_DAYS:
		raise ContractError(Code.PERIOD_TOO_LONG, Field.PERIOD)
	return Period(text, first, last)


def _customer(value: object) -> str | None:
	return None if _absent(value) else _text(Field.CUSTOMER, value)


def read_overview(period: object, customer: object = None, company: object = None) -> OverviewRequest:
	"""The request of overview: `period` as read_period reads it; `customer` the name of an ERPNext Customer, or
	NO_CUSTOMER for the entries without one, or left out for every customer; `company` the company whose
	connection imported the entries, or left out for every one the user may see."""
	return OverviewRequest(read_period(period), _customer(customer), read_optional_company(company))


def read_entries(
	period: object,
	customer: object = None,
	state: object = None,
	page: object = None,
	company: object = None,
) -> EntriesRequest:
	"""The request of entries: `period`, `customer` and `company` as read_overview reads them; `state` a value of StateFilter,
	left out for "all"; `page` a whole number from 1 to MAX_PAGE or its ASCII digits without a leading zero, left
	out for 1."""
	days, named = read_period(period), _customer(customer)
	chosen = StateFilter.ALL
	if not _absent(state):
		text = _text(Field.STATE, state)
		if text not in StateFilter:
			raise ContractError(Code.UNKNOWN_CHOICE, Field.STATE)
		chosen = StateFilter(text)
	number = 1
	if not _absent(page):
		if type(page) is int:
			number = page
		elif isinstance(page, str) and _PAGE.fullmatch(page):
			number = int(page)
		else:
			raise ContractError(Code.NOT_A_PAGE, Field.PAGE)
		if not 1 <= number <= MAX_PAGE:
			raise ContractError(Code.NOT_A_PAGE, Field.PAGE)
	return EntriesRequest(days, named, chosen, number, read_optional_company(company))


def read_plan(value: object) -> str:
	"""The plan a confirmation names: the checksum sync_plan or project_fields_plan answered as `plan`, 64 characters of lower-case hex.
	It is compared with the checksum of the plan as it is at the confirmation and says nothing else."""
	text = _text(Field.PLAN, value)
	if not _PLAN.fullmatch(text):
		raise ContractError(Code.NOT_A_PLAN, Field.PLAN)
	return text


# The groups of project fields that are switched on together, and the fields of Kimai they hold, in its spelling. The
# values are those of stempelwerk.sync.project_fields.Group and Field, written out because the contract imports nothing
# of the sync; a test holds them together.
PROJECT_FIELD_GROUPS = ("period", "hours", "numbers")
PROJECT_FIELD_NAMES = ("start", "end", "timeBudget", "budgetType", "number", "orderNumber", "orderDate")


def read_group(value: object) -> str:
	"""The group of project fields a call means: one of PROJECT_FIELD_GROUPS."""
	text = _text(Field.GROUP, value)
	if text not in PROJECT_FIELD_GROUPS:
		raise ContractError(Code.UNKNOWN_CHOICE, Field.GROUP)
	return text


# The DocTypes of ERPNext whose records are released for a connection, and the most records one call names: the most
# rows a list of the desk shows at once.
RELEASE_TYPES = ("Customer", "Project", "Activity Type")
MAX_RECORDS = 2500


@dataclass(frozen=True, slots=True)
class ReleaseRequest:
	"""The records a release is given to or taken from, each once, and the company whose connection it is for."""

	record_type: str
	records: tuple[str, ...]
	company: str


def read_records(record_type: object, records: object) -> tuple[str, tuple[str, ...]]:
	"""The records of a call: `record_type` one of RELEASE_TYPES; `records` a list of document names, or the JSON text
	of one as a form sends it, at least one and at most MAX_RECORDS; a name given twice counts once."""
	named = _text(Field.RECORD_TYPE, record_type)
	if named not in RELEASE_TYPES:
		raise ContractError(Code.UNKNOWN_CHOICE, Field.RECORD_TYPE)
	if _absent(records):
		raise ContractError(Code.MISSING, Field.RECORDS)
	if isinstance(records, str):
		try:
			records = json.loads(records)
		except ValueError:
			raise ContractError(Code.NOT_A_LIST, Field.RECORDS) from None
	if not isinstance(records, list):
		raise ContractError(Code.NOT_A_LIST, Field.RECORDS)
	if not records:
		raise ContractError(Code.MISSING, Field.RECORDS)
	if len(records) > MAX_RECORDS:
		raise ContractError(Code.TOO_MANY, Field.RECORDS)
	return named, tuple(dict.fromkeys(_text(Field.RECORDS, name) for name in records))


def read_release(record_type: object, records: object, company: object) -> ReleaseRequest:
	"""The request of release and withdraw: the records as read_records reads them and the company, never left out."""
	named, names = read_records(record_type, records)
	return ReleaseRequest(named, names, read_company(company))


# --- the answers ------------------------------------------------------------------------------------------------

# The realtime event the server publishes to named users (frappe.publish_realtime with user=): it goes to every
# user of the page and to the user who started the fetch, and carries the fetch_status answer of the run once it
# ends, the one that user would get, as FetchStatus: `running` is false in it, and `queued` says whether another fetch waits behind the run.
FETCH_EVENT = "stempelwerk_fetch"

# The last run of the fetch log, or None before the first run: the name of its record, when it started and
# finished as "YYYY-MM-DD HH:MM:SS.ffffff" in the site's zone, `status`, one of RUN_STATES, `counts`, the numbers
# the log keeps per run under COUNT_KEYS, and `error`, None or the stable code and the message of what ended it.
# A user who may not read the Kimai Fetch Log gets the counters of LINE_COUNT_KEYS only and None as the message.
LAST_RUN_KEYS = ("name", "started", "finished", "status", "counts", "error")
ERROR_KEYS = ("code", "message")
# How a run ended: `partial` when entries were refused or not saved or an export mark is still pending.
# The values are those of stempelwerk.kimai.fetch_result.Outcome, written out because the contract imports nothing
# of the fetch; a test holds the two together, as it does the counters and fetch_result.Counters.
RUN_STATES = ("success", "partial", "failed")
# The counters of a run. `unmapped` counts the entries still waiting for a mapping after it.
COUNT_KEYS = (
	"read",
	"created",
	"updated",
	"unchanged",
	"removed",
	"skipped_running",
	"refused",
	"not_saved",
	"unmapped",
	"marked",
	"export_caught_up",
	"export_pending",
	"export_changed",
	"users",
	"own_only",
	"undistributed",
)
# The counters of the export mark among them: `marked`, the entries the run stored and Kimai then showed as
# exported; `export_caught_up`, the marks Kimai did not take before and the run settled; `export_pending`, the
# marks still pending after the run. A run with the export mark switched off counts 0 for each; the page shows
# none of them while `export_mark` of the fetch status is false, as it hides the mark in the overview.
# `export_changed`, the entries a run left unmarked because Kimai showed them changed since their Timesheet was
# stored, is 0 with the mark switched off as well, but it is bookkeeping of the log record alone: the page draws
# nothing from it, so it stands in neither list below.
MARK_COUNT_KEYS = ("marked", "export_caught_up", "export_pending")
# The counters the page draws its line of the fetch status from (counted in public/js/import/fetch_status.js): what
# was read, what was refused or not saved, what waits for a mapping, the marks still pending and the warning that
# only the token's own entries were read. They are all a user gets who may not read the Kimai Fetch Log
# (FetchStatus.without_log); the others are the bookkeeping of the log record.
LINE_COUNT_KEYS = ("read", "refused", "not_saved", "unmapped", "export_pending", "own_only")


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


# The methods of the project fields, which the form of a Kimai Connection calls for SYNC_ROLE alone. A part of
# METHODS.
PROJECT_FIELDS_METHODS: tuple[Method, ...] = (
	Method(
		"project_fields_plan",
		# Like sync_plan it changes nothing, but asks Kimai with the stored token, so it is no GET.
		"POST",
		(Field.COMPANY.value, Field.GROUP.value),
		(
			"plan",
			"group",
			"projects",
			"changed",
			"unchanged",
			"values",
			"cleared",
			"waits",
			"uncreated",
			"dates_beside",
			"changes",
			"blocked",
		),
		"What switching a group of project fields on would change in Kimai now, as ProjectFieldsPlan: the checksum "
		"that names the plan, the numbers, every value that changes with PROJECT_FIELD_CHANGE_KEYS and every field "
		"that cannot go with PROJECT_FIELD_BLOCKED_KEYS. It writes nothing.",
	),
	Method(
		"project_fields_on",
		"POST",
		(Field.COMPANY.value, Field.GROUP.value, Field.PLAN.value),
		("status", "group", "noted", "message"),
		"Switches the group on whose plan the argument names, as ProjectFieldsOn, and notes the released projects for "
		"the next run, which sends them: `status` is one of PROJECT_FIELDS_STATES, `stale` when the plan is no longer "
		"what would change, and then nothing was written.",
	),
	Method(
		"project_fields_off",
		"POST",
		(Field.COMPANY.value, Field.GROUP.value),
		("group", "was_on"),
		"Switches the group off, as ProjectFieldsOff. Kimai keeps the values it has.",
	),
)

METHODS: tuple[Method, ...] = (
	Method(
		"fetch_now",
		"POST",
		(Field.COMPANY.value,),
		("connections",),
		"Queues a fetch of one company, or of every connection the user may see that is switched on, unless one of it "
		"is queued or running already: per connection FetchQueued. Each result follows as FETCH_EVENT.",
		FETCH_EVENT,
	),
	Method(
		"fetch_status",
		"GET",
		(Field.COMPANY.value,),
		("connections",),
		"The state of the fetch of one company, or of every connection the user may see, each as FetchStatus: the last run with LAST_RUN_KEYS, or None before the first; whether "
		"a fetch is running now; whether one waits in the queue; and whether the export mark is switched on.",
	),
	Method(
		"overview",
		"GET",
		(Field.PERIOD.value, Field.CUSTOMER.value, Field.COMPANY.value),
		(
			"period",
			"customer",
			"company",
			"export_mark",
			"totals",
			"missing",
			"customers",
			"without_customer",
		),
		"The imported entries of a period in numbers, as Overview: the period and the customer as asked; whether "
		"the export mark is switched on; the entries and hours per state (TOTALS_KEYS) and the unmapped entries per "
		"missing kind, both for the period and the customer; every customer of the period and the total without one.",
	),
	Method(
		"entries",
		"GET",
		(Field.PERIOD.value, Field.CUSTOMER.value, Field.STATE.value, Field.PAGE.value, Field.COMPANY.value),
		(
			"period",
			"customer",
			"company",
			"state",
			"page",
			"page_size",
			"total",
			"remaining",
			"more",
			"entries",
			"days",
		),
		"One page of the imported entries of a period, a customer and a state, as EntriesPage: the request as "
		"read, how many entries match in all and how many follow this page, the entries with ENTRY_KEYS, latest "
		"day and start first, and for each day on the page the total of all its matching entries.",
	),
	Method(
		"map",
		"POST",
		(Field.COMPANY.value, Field.KIND.value, Field.KIMAI_ID.value, Field.TARGET.value),
		("mapping", "mapped", "unmapped", "not_saved", "affected", "affected_total", "affected_more"),
		"Saves the mapping and applies it, without a fetch, to every Timesheet of the same Kimai value, as MapResult: "
		"the record, how many entries it mapped, how many still wait and how many it could not change, and each "
		"Timesheet it reached with AFFECTED_KEYS, at most MAX_AFFECTED of them.",
	),
	Method(
		"setup_status",
		"GET",
		(Field.COMPANY.value,),
		("connections", "can_create"),
		"Whether the import is set up, per connection the user may see as SetupStatus, and whether the user may make "
		"a connection: each problem a SetupProblem code; never any part of the token.",
	),
	Method(
		"sync_plan",
		# It changes nothing, but it asks Kimai with the stored token, as the connection check of the settings
		# does: a link or an image tag must not be able to start that, so it is no GET.
		"POST",
		(Field.COMPANY.value,),
		("plan", "writes", "remaining", "kinds"),
		"What a reconciliation of the master data would do now, as SyncPlan, for SYNC_ROLE alone: the checksum that "
		"names the plan, how many records a confirmation of it maps or creates, how many more wait for the plan "
		"after it, and per kind the records to map, to create in Kimai and left open, each list with SYNC_ROW_KEYS "
		"and at most MAX_SYNC_ROWS rows. A confirmation writes the listed rows and no other. It writes nothing.",
	),
	Method(
		"sync_confirm",
		"POST",
		(Field.COMPANY.value, Field.PLAN.value),
		(
			"status",
			"mapped",
			"created",
			"failed",
			"stopped",
			"message",
			"failures",
			"failures_total",
			"failures_more",
		),
		"Carries the plan out that the argument names, as SyncConfirmed, for SYNC_ROLE alone: `status` is one of "
		"SYNC_STATES, `stale` when the plan is no longer what a reconciliation would do and `busy` while a run of "
		"the sync is under way, and with either nothing was written. It runs inside the request and stops after a "
		"share of the time a request may take; `stopped` then names why, and the next plan holds the rest.",
	),
	Method(
		"sync_now",
		"POST",
		(Field.COMPANY.value,),
		("queued", "job", "noted"),
		"Queues a run of the master data sync unless one is queued or running already, for SYNC_ROLE alone, and "
		"answers how many records are noted for Kimai: a run works these off, and one that finds none, or nothing "
		"to do for them, writes no record in the Kimai Sync Log.",
	),
	Method(
		"release",
		"POST",
		(Field.RECORD_TYPE.value, Field.RECORDS.value, Field.COMPANY.value),
		("record_type", "company", "counts", "records", "waiting_for"),
		"Releases records for the connection of a company, as ReleaseResult: each record judged for itself, with the "
		"right to change it. A project is released only for its own company and releases no customer.",
	),
	Method(
		"withdraw",
		"POST",
		(Field.RECORD_TYPE.value, Field.RECORDS.value, Field.COMPANY.value),
		("record_type", "company", "counts", "records", "waiting_for"),
		"Takes the release of records for the connection of a company back, as ReleaseResult. What was sent before is "
		"hidden in Kimai by the next run; nothing is deleted.",
	),
	Method(
		"releases",
		# A list may name more records than an address holds, so it is no GET although it only reads.
		"POST",
		(Field.RECORD_TYPE.value, Field.RECORDS.value),
		("record_type", "connections", "records"),
		"What records are released for, as Releases: the connections the user may see, whether each sends this type "
		"and how many of the records taking the release back would hide in Kimai, and per record its releases.",
	),
	*PROJECT_FIELDS_METHODS,
)

# The most Timesheets the answer of map names; a mapping that reaches more says so and the page reads the list anew.
MAX_AFFECTED = 500

# The keys of one connection in the answers of fetch_now, fetch_status and setup_status, and of one connection and one
# record in the answer of releases.
FETCH_QUEUED_KEYS = ("company", "queued", "job")
FETCH_STATUS_KEYS = ("company", "enabled", "last_run", "running", "queued", "export_mark")
SETUP_KEYS = ("company", "enabled", "complete", "ready", "problems", "can_open_settings")
RELEASE_CONNECTION_KEYS = ("company", "sync", "hides")
RELEASE_RECORD_KEYS = ("record", "company", "released", "waiting_for", "unavailable")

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
class FetchQueued:
	"""One connection in the answer of fetch_now: its company, whether a fetch was queued now, and the id of the job
	that runs it."""

	company: str
	queued: bool
	job: str | None

	def as_json(self) -> dict:
		return {"company": self.company, "queued": self.queued, "job": self.job}


@dataclass(frozen=True, slots=True)
class FetchStatus:
	"""The state of one connection, in the answer of fetch_status and as the message of FETCH_EVENT: `company`,
	`enabled`, whether its scheduled fetch is on, `last_run`, the last run of the fetch log with
	LAST_RUN_KEYS, or None before the first, reduced for a user who may not read that log (`without_log`); `running`, whether a fetch runs at this moment, the scheduler's or one
	asked for; `queued`, whether a fetch asked for with fetch_now waits in the queue or has just been taken from it;
	and `export_mark`, whether the export mark is switched on now, as the overview says it. The page shows a fetch
	as under way while either `running` or `queued` is true."""

	company: str
	enabled: bool
	last_run: Mapping | None
	running: bool
	queued: bool
	export_mark: bool

	def without_log(self) -> FetchStatus:
		"""The status for a user who may not read the Kimai Fetch Log, the DocType the last run is a record of. The
		answer keeps its keys, and of the last run what the line of the page draws and nothing more:

		- `name`, `started`, `finished` and `status`: that a run happened, when, and how it ended, which the line
		  says to everybody who may open the page;
		- of `counts` the counters of LINE_COUNT_KEYS, each as the run named it;
		- of `error` the stable `code`, so the page knows that and why the run failed; its `message` is None. The
		  sentence is the field of the log that may carry more than a count, what Kimai or the settings said, and
		  the page shows "The last fetch failed." without it."""
		if self.last_run is None:
			return self
		counts = self.last_run["counts"] or {}
		error = self.last_run["error"]
		reduced = {
			**self.last_run,
			"counts": {key: counts[key] for key in LINE_COUNT_KEYS if key in counts},
			"error": None if error is None else {"code": error["code"], "message": None},
		}
		return replace(self, last_run=reduced)

	def as_json(self) -> dict:
		last = None if self.last_run is None else {key: self.last_run[key] for key in LAST_RUN_KEYS}
		return {
			"company": self.company,
			"enabled": bool(self.enabled),
			"last_run": last,
			"running": bool(self.running),
			"queued": bool(self.queued),
			"export_mark": bool(self.export_mark),
		}


@dataclass(frozen=True, slots=True)
class Affected:
	"""One Timesheet a mapping reached, as the page changes its row: the name of the Timesheet, which is `timesheet`
	of an entry, its state and its missing kinds after the mapping, in the order of MappingKind, and the stale
	reason, None for a draft and "changed" for a submitted Timesheet, which nobody may edit and which therefore
	keeps the state and the missing kinds it had."""

	timesheet: str
	state: EntryState | str
	missing: tuple[MappingKind | str, ...]
	stale: StaleReason | str | None

	def as_json(self) -> dict:
		missing = {MappingKind(kind) for kind in self.missing}
		return {
			"timesheet": self.timesheet,
			"state": EntryState(self.state).value,
			"missing": [kind.value for kind in MappingKind if kind in missing],
			"stale": None if self.stale is None else StaleReason(self.stale).value,
		}


@dataclass(frozen=True, slots=True)
class MapResult:
	"""The answer of map: the Kimai Mapping record; `mapped`, the drafts it made mapped; `unmapped`, the drafts of
	the Kimai value that still miss another mapping; `not_saved`, the Timesheets it could not change, a submitted one
	that is stale now or a draft ERPNext refused to save; and `affected`, every Timesheet of the Kimai value whose
	row the page shows differently now or may show as it is: each draft with the state it has after the mapping,
	whether the mapping changed it or it stood so already, and each submitted Timesheet the mapping made stale. A
	draft ERPNext refused is not among them. The list is in the order of the Timesheet names and holds at most
	MAX_AFFECTED; `affected_total` counts them all, and `affected_more` says that the list was cut, after which the
	page reads its entries again instead of changing rows."""

	mapping: str
	mapped: int
	unmapped: int = 0
	not_saved: int = 0
	affected: tuple[Affected, ...] = ()

	def as_json(self) -> dict:
		total = len(self.affected)
		return {
			"mapping": self.mapping,
			"mapped": int(self.mapped),
			"unmapped": int(self.unmapped),
			"not_saved": int(self.not_saved),
			"affected": [row.as_json() for row in self.affected[:MAX_AFFECTED]],
			"affected_total": total,
			"affected_more": total > MAX_AFFECTED,
		}


# --- the answers of the master data sync ------------------------------------------------------------------------

# How a confirmation ended: `done` when the plan was carried out, as far as it got; `stale` when the plan it named
# is not the plan of this moment; `busy` when a run held the lock of the sync. With the last two nothing was
# written.
SYNC_STATES = ("done", "stale", "busy")
# The lists of a kind in a plan, and the keys of a kind, of a row and of a failed record.
SYNC_PARTS = ("map", "create", "open")
SYNC_KIND_KEYS = (
	"kind",
	"takes_part",
	*(f"{part}{suffix}" for part in SYNC_PARTS for suffix in ("", "_total", "_more")),
)
SYNC_ROW_KEYS = ("record", "name", "kimai_id", "kimai_name", "kimai_customer", "hidden", "reason", "text")
SYNC_FAILURE_KEYS = ("kind", "record", "code", "text")
# The kinds of master data, in the order a plan lists them and carries them out; the values of MappingKind
# without the user, which the app never writes to Kimai.
SYNC_KINDS = tuple(kind.value for kind in MappingKind if kind is not MappingKind.USER)


@dataclass(frozen=True, slots=True)
class SyncRow:
	"""One record of a plan. `record` is the name of the document in ERPNext and `name` the name a person reads;
	`kimai_id` and `kimai_name` are the record of Kimai, and `hidden` says that Kimai hides it. `kimai_customer`
	is the id of the customer of Kimai a project is mapped or created under, None while the plan creates that
	customer and for every row that is no project to map or create. A record to map names both sides, one to
	create the side of ERPNext, and one left open the side it is of, with the stable code of the `reason` and its
	sentence as `text`. Every name is data: the sentence holds none, and whoever shows a row writes its names as
	text, never as markup."""

	record: str | None = None
	name: object = None
	kimai_id: int | None = None
	kimai_name: str | None = None
	hidden: bool = False
	reason: str | None = None
	text: str | None = None
	kimai_customer: int | None = None

	def as_json(self) -> dict:
		return {
			"record": self.record,
			"name": None if self.name is None else str(self.name),
			"kimai_id": self.kimai_id,
			"kimai_name": self.kimai_name,
			"kimai_customer": self.kimai_customer,
			"hidden": bool(self.hidden),
			"reason": self.reason,
			"text": self.text,
		}


@dataclass(frozen=True, slots=True)
class SyncKind:
	"""One kind of a plan: whether it takes part, which it does not while its mode is Off, and its three lists.
	Each list is answered with at most MAX_SYNC_ROWS rows, `<list>_total` counts them all and `<list>_more` says
	that rows were left out. `left` says how many rows each of the three lists was cut by before it came here,
	in the order of SYNC_PARTS; they count into the totals."""

	kind: str
	takes_part: bool
	map: tuple[SyncRow, ...] = ()
	create: tuple[SyncRow, ...] = ()
	open: tuple[SyncRow, ...] = ()
	left: tuple[int, int, int] = (0, 0, 0)

	def as_json(self) -> dict:
		if self.kind not in SYNC_KINDS:
			raise ValueError(f"no kind of master data: {self.kind!r}")
		answer: dict = {"kind": self.kind, "takes_part": bool(self.takes_part)}
		for part, left in zip(SYNC_PARTS, self.left, strict=True):
			rows = getattr(self, part)
			answer[part] = [row.as_json() for row in rows[:MAX_SYNC_ROWS]]
			answer[f"{part}_total"] = len(rows) + int(left)
			answer[f"{part}_more"] = answer[f"{part}_total"] > len(answer[part])
		return answer


@dataclass(frozen=True, slots=True)
class SyncPlan:
	"""The answer of sync_plan: `plan`, the checksum a confirmation names; `writes`, how many records a
	confirmation maps or creates, which are the rows the lists `map` and `create` name; `remaining`, how many
	records to map or to create those lists leave out, which the plan after this one holds; and the kinds in the
	order of SYNC_KINDS."""

	plan: str
	kinds: tuple[SyncKind, ...]

	def as_json(self) -> dict:
		kinds = [kind.as_json() for kind in self.kinds]
		written = [(kind[part], kind[f"{part}_total"]) for kind in kinds for part in SYNC_PARTS[:2]]
		return {
			"plan": self.plan,
			"writes": sum(len(rows) for rows, _total in written),
			"remaining": sum(total - len(rows) for rows, total in written),
			"kinds": kinds,
		}


@dataclass(frozen=True, slots=True)
class SyncFailure:
	"""A record a confirmation could not map or create: its kind, the name of its document in ERPNext, the stable
	code of the reason and its sentence."""

	kind: str
	record: str
	code: str | None
	text: str | None

	def as_json(self) -> dict:
		return {"kind": self.kind, "record": self.record, "code": self.code, "text": self.text}


@dataclass(frozen=True, slots=True)
class SyncConfirmed:
	"""The answer of sync_confirm: `status`, one of SYNC_STATES; how many records were mapped, created and failed;
	`stopped`, the code of what ended it early, or None; `message`, the sentence of that, or of why nothing was
	written; and the records that failed, at most MAX_SYNC_ROWS of them, with `failures_total` and
	`failures_more` as for the lists of a plan."""

	status: str
	mapped: int = 0
	created: int = 0
	failed: int = 0
	stopped: str | None = None
	message: str | None = None
	failures: tuple[SyncFailure, ...] = ()

	def as_json(self) -> dict:
		if self.status not in SYNC_STATES:
			raise ValueError(f"no state of a confirmation: {self.status!r}")
		return {
			"status": self.status,
			"mapped": int(self.mapped),
			"created": int(self.created),
			"failed": int(self.failed),
			"stopped": self.stopped,
			"message": self.message,
			"failures": [failure.as_json() for failure in self.failures[:MAX_SYNC_ROWS]],
			"failures_total": len(self.failures),
			"failures_more": len(self.failures) > MAX_SYNC_ROWS,
		}


@dataclass(frozen=True, slots=True)
class SyncQueued:
	"""The answer of sync_now: whether a run was queued now, the id of the job that runs it, and how many records
	are noted for Kimai at this moment, which is what a run works off."""

	queued: bool
	job: str | None
	noted: int = 0

	def as_json(self) -> dict:
		return {"queued": bool(self.queued), "job": self.job, "noted": int(self.noted)}


# --- the answers of the project fields ----------------------------------------------------------------------------

# How a confirmation ended: `done` when the group is on, `stale` when the plan it named is not the one of this moment.
PROJECT_FIELDS_STATES = ("done", "stale")
PROJECT_FIELD_CHANGE_KEYS = ("record", "name", "kimai_id", "field", "old", "new", "clears", "waits")
PROJECT_FIELD_BLOCKED_KEYS = ("record", "name", "kimai_id", "field", "value", "reason", "text", "held")


def _known(value: str, known: tuple[str, ...]) -> str:
	if value not in known:
		raise ValueError(f"not one of {known}: {value!r}")
	return value


def _value(value: datetime.date | str | int | None) -> str | int | None:
	return value.isoformat() if isinstance(value, datetime.date) else value


@dataclass(frozen=True, slots=True)
class ProjectFieldChange:
	"""A value of Kimai that becomes another one. `record` is the name of the project in ERPNext, `name` the name a
	person reads and `kimai_id` the project of Kimai; `field` is one of PROJECT_FIELD_NAMES. `old` is what Kimai holds
	and `new` what ERPNext wants: a date as "YYYY-MM-DD", the hours as seconds with 0 for none, the type of the budget
	as "month" or None for the whole project, a number as text, and None for an empty one. `clears` says that Kimai
	loses a value and gets none in its place, and `waits` that it goes only once "Change in Kimai" is on. Names and numbers are data: whoever shows a row writes them as text."""

	record: str
	name: str
	kimai_id: int
	field: str
	old: datetime.date | str | int | None
	new: datetime.date | str | int | None
	clears: bool = False
	waits: bool = False

	def as_json(self) -> dict:
		return {
			"record": self.record,
			"name": self.name,
			"kimai_id": self.kimai_id,
			"field": _known(self.field, PROJECT_FIELD_NAMES),
			"old": _value(self.old),
			"new": _value(self.new),
			"clears": bool(self.clears),
			"waits": bool(self.waits),
		}


@dataclass(frozen=True, slots=True)
class ProjectFieldBlocked:
	"""A field that cannot go to Kimai, named like that of a ProjectFieldChange, with the value ERPNext wants, the
	stable code of the `reason` and its sentence with the step that helps as `text`, and `held`, what Kimai holds where
	that is replaced without another question once something changes there, otherwise None.
	`field` and `value` are None where the project as a whole cannot be judged, because Kimai no longer has it
	for instance."""

	record: str
	name: str
	kimai_id: int
	field: str | None
	value: datetime.date | str | int | None
	reason: str
	text: str
	held: datetime.date | str | int | None = None

	def as_json(self) -> dict:
		return {
			"record": self.record,
			"name": self.name,
			"kimai_id": self.kimai_id,
			"field": None if self.field is None else _known(self.field, PROJECT_FIELD_NAMES),
			"value": _value(self.value),
			"reason": self.reason,
			"text": self.text,
			"held": _value(self.held),
		}


@dataclass(frozen=True, slots=True)
class ProjectFieldsPlan:
	"""The answer of project_fields_plan: `plan`, the checksum a confirmation names; the group; `projects`, how many
	projects were compared, `changed`, how many of them have a value that changes, and `unchanged`, how many have
	neither that nor a field that cannot go; `values`, how many values change, and `cleared`, how many of those Kimai
	loses. `waits` says that "Change in Kimai" is off in the connection, so that the values go once it is on,
	but for those the sync still owes a project it created: the rows of `changes` say which. `uncreated`
	counts the released projects Kimai does not hold yet, which `projects` leaves out: they have no value there to
	compare and get theirs once Kimai has them. `dates_beside` counts the projects that hold a date of a group that is
	off, which Kimai may show a day off once another date of the project is sent. The rows of `changes` that clear a value come first, the others in the
	order given.

	No row is left out, unlike in a SyncPlan: a confirmation of that one writes the listed rows alone, this one reaches
	every project, and what it overwrites in Kimai no way back restores."""

	plan: str
	group: str
	projects: int
	changes: tuple[ProjectFieldChange, ...] = ()
	blocked: tuple[ProjectFieldBlocked, ...] = ()
	waits: bool = False
	uncreated: int = 0
	dates_beside: int = 0

	def as_json(self) -> dict:
		changed = {row.record for row in self.changes}
		return {
			"plan": self.plan,
			"group": _known(self.group, PROJECT_FIELD_GROUPS),
			"projects": int(self.projects),
			"changed": len(changed),
			"unchanged": int(self.projects) - len(changed | {row.record for row in self.blocked}),
			"values": len(self.changes),
			"cleared": sum(1 for row in self.changes if row.clears),
			"waits": bool(self.waits),
			"uncreated": int(self.uncreated),
			"dates_beside": int(self.dates_beside),
			"changes": [row.as_json() for row in sorted(self.changes, key=lambda row: not row.clears)],
			"blocked": [row.as_json() for row in self.blocked],
		}


@dataclass(frozen=True, slots=True)
class ProjectFieldsOn:
	"""The answer of project_fields_on: `status`, one of PROJECT_FIELDS_STATES; the group; `noted`, how many released
	projects were noted for the next run; and `message`, the sentence of why nothing was written, or None."""

	status: str
	group: str
	noted: int = 0
	message: str | None = None

	def as_json(self) -> dict:
		return {
			"status": _known(self.status, PROJECT_FIELDS_STATES),
			"group": _known(self.group, PROJECT_FIELD_GROUPS),
			"noted": int(self.noted),
			"message": self.message,
		}


@dataclass(frozen=True, slots=True)
class ProjectFieldsOff:
	"""The answer of project_fields_off: the group, which is off now, and whether it was on before."""

	group: str
	was_on: bool

	def as_json(self) -> dict:
		return {"group": _known(self.group, PROJECT_FIELD_GROUPS), "was_on": bool(self.was_on)}


class SetupProblem(StrEnum):
	"""What keeps the import from working, as a stable code the page translates, in the order the page lists them."""

	DISABLED = "disabled"
	ADDRESS_MISSING = "address_missing"
	TOKEN_MISSING = "token_missing"  # noqa: S105 -- a code, not a token
	START_DATE_MISSING = "start_date_missing"


@dataclass(frozen=True, slots=True)
class SetupStatus:
	"""One connection in the answer of setup_status: its company, `enabled` for the switch of the fetch, `complete` when every value the import needs
	is there, whether fetching is on or not, `ready` when nothing at all is in the way, the problems in the order of
	SetupProblem, and whether the user may open the settings, so the page links there only for those who can."""

	company: str
	problems: frozenset[SetupProblem]
	can_open_settings: bool

	def as_json(self) -> dict:
		found = {SetupProblem(problem) for problem in self.problems}
		return {
			"company": self.company,
			"enabled": SetupProblem.DISABLED not in found,
			"complete": not found - {SetupProblem.DISABLED},
			"ready": not found,
			"problems": [problem.value for problem in SetupProblem if problem in found],
			"can_open_settings": bool(self.can_open_settings),
		}


class ReleaseState(StrEnum):
	"""What became of one record of release or withdraw. The values are stable; `not_permitted` stands for a record the
	user may not change and for one that does not exist alike, `restricted` for a customer ERPNext keeps to other
	companies."""

	RELEASED = "released"
	ALREADY = "already"
	OTHER_COMPANY = "other_company"
	RESTRICTED = "restricted"
	NOT_PERMITTED = "not_permitted"
	WITHDRAWN = "withdrawn"
	NOT_RELEASED = "not_released"


@dataclass(frozen=True, slots=True)
class ReleaseResult:
	"""The answer of release and withdraw: the request as read, how many records went which way, only counts above
	zero, the state of each record in the order asked for, and `waiting_for`, the customers the released projects wait
	for because they are neither in this Kimai nor released for it. None of them was released."""

	request: ReleaseRequest
	states: Mapping[str, ReleaseState]
	waiting_for: tuple[str, ...]

	def as_json(self) -> dict:
		states = [ReleaseState(state) for state in self.states.values()]
		return {
			"record_type": self.request.record_type,
			"company": self.request.company,
			"counts": {state.value: states.count(state) for state in ReleaseState if state in states},
			"records": [
				{"record": name, "state": ReleaseState(state).value} for name, state in self.states.items()
			],
			"waiting_for": list(self.waiting_for),
		}


@dataclass(frozen=True, slots=True)
class ReleaseConnection:
	"""A connection the user may see: its company, whether it sends released records of the type asked about, and how
	many of the records taking the release back would hide in Kimai."""

	company: str
	sync: bool
	hides: int

	def as_json(self) -> dict:
		return {"company": self.company, "sync": bool(self.sync), "hides": int(self.hides)}


@dataclass(frozen=True, slots=True)
class ReleaseRecord:
	"""A record the user may read: for a project its company, None when the user sees no connection of it; the
	companies it is released for, as far as the user may see them; the customer a released project waits for;
	and the companies, of those the user may see, a customer cannot be released for because ERPNext restricts it to
	others."""

	record: str
	company: str | None
	released: tuple[str, ...]
	waiting_for: str | None
	unavailable: tuple[str, ...] = ()

	def as_json(self) -> dict:
		return {
			"record": self.record,
			"company": self.company,
			"released": list(self.released),
			"waiting_for": self.waiting_for,
			"unavailable": list(self.unavailable),
		}


@dataclass(frozen=True, slots=True)
class Releases:
	"""The answer of releases: the connections the user may see and the records, as far as the user may read them."""

	record_type: str
	connections: tuple[ReleaseConnection, ...]
	records: tuple[ReleaseRecord, ...]

	def as_json(self) -> dict:
		return {
			"record_type": self.record_type,
			"connections": [one.as_json() for one in self.connections],
			"records": [one.as_json() for one in self.records],
		}


# --- the answers of the overview --------------------------------------------------------------------------------

# The keys of the values below, in the order they are written; describe() hands them to a page harness.
PERIOD_KEYS = ("value", "first", "last")
TOTAL_KEYS = ("entries", "hours")
TOTALS_KEYS = ("all", "mapped", "unmapped", "stale", "mark_set", "mark_pending")
CUSTOMER_KEYS = ("customer", "label", "entries", "hours", "unmapped")
# The parts of an entry, each under the kind of its mapping in lower case, in the order of MappingKind.
PARTS = tuple(kind.value.lower() for kind in MappingKind)
ENTRY_KEYS = (
	"timesheet",
	"kimai_id",
	"date",
	"company",
	"hours",
	"description",
	*PARTS,
	"state",
	"missing",
	"stale",
	"mark",
	"marked_at",
)
PART_KEYS = ("value", "label", "kimai")
KIMAI_KEYS = ("id", "name")
DAY_KEYS = ("date", "entries", "hours")
AFFECTED_KEYS = ("timesheet", "state", "missing", "stale")


class EntryState(StrEnum):
	"""Whether the mapping gives an entry everything its Timesheet needs."""

	MAPPED = "mapped"
	UNMAPPED = "unmapped"


class StaleReason(StrEnum):
	"""Why a submitted Timesheet no longer matches Kimai: its entry left the open set of Kimai, or the entry or its
	mapping changed. It stands beside the state of an entry and is no filter."""

	GONE = "gone"
	CHANGED = "changed"


class Mark(StrEnum):
	"""The export mark of an entry in Kimai as the Timesheet knows it: `set` once Kimai took the mark of the app,
	`pending` while the entry is stored and still to be marked, `none` for an entry the app neither marked nor is
	about to."""

	SET = "set"
	PENDING = "pending"
	NONE = "none"


@dataclass(frozen=True, slots=True)
class Total:
	"""A number of entries and the sum of their hours. The hours are a number; the page writes them with two
	decimals."""

	entries: int
	hours: float

	def as_json(self) -> dict:
		return {"entries": int(self.entries), "hours": float(self.hours)}


@dataclass(frozen=True, slots=True)
class Totals:
	"""The totals of the overview: `all` for every entry of the period and the customer, the others for those of
	them in the state of the name. `mapped` and `unmapped` add up to `all`; `stale` counts the entries with a
	StaleReason, `mark_set` and `mark_pending` those with that Mark, whatever their mapping state."""

	all: Total
	mapped: Total
	unmapped: Total
	stale: Total
	mark_set: Total
	mark_pending: Total

	def as_json(self) -> dict:
		return {key: getattr(self, key).as_json() for key in TOTALS_KEYS}


@dataclass(frozen=True, slots=True)
class CustomerTotal:
	"""A customer of the period for the filter: the name of the ERPNext Customer, which is the value of the
	argument `customer`, the name to show, the entries and hours of the customer in the period, and how many of
	the entries are unmapped."""

	customer: str
	label: str
	total: Total
	unmapped: int

	def as_json(self) -> dict:
		return {
			"customer": self.customer,
			"label": self.label,
			**self.total.as_json(),
			"unmapped": int(self.unmapped),
		}


@dataclass(frozen=True, slots=True)
class Overview:
	"""The answer of overview. `missing` counts, per kind, the unmapped entries of the period and the customer
	that miss a mapping of the kind; an entry that misses two is counted under both, and a kind left out counts 0.
	`customers` are in the order the filter lists them; `without_customer` is the total NO_CUSTOMER filters by."""

	request: OverviewRequest
	export_mark: bool
	totals: Totals
	missing: Mapping[MappingKind | str, int]
	customers: tuple[CustomerTotal, ...]
	without_customer: Total

	def as_json(self) -> dict:
		missing = {MappingKind(kind): int(count) for kind, count in self.missing.items()}
		return {
			"period": self.request.period.as_json(),
			"customer": self.request.customer,
			"company": self.request.company,
			"export_mark": bool(self.export_mark),
			"totals": self.totals.as_json(),
			"missing": {kind.value: missing.get(kind, 0) for kind in MappingKind},
			"customers": [customer.as_json() for customer in self.customers],
			"without_customer": self.without_customer.as_json(),
		}


@dataclass(frozen=True, slots=True)
class KimaiValue:
	"""A customer, project, activity or user as Kimai names it: the id a mapping of the kind takes as `kimai_id`,
	and the name to show."""

	id: int
	name: str

	def as_json(self) -> dict:
		return {"id": int(self.id), "name": self.name}


@dataclass(frozen=True, slots=True)
class Part:
	"""One part of an entry: `value`, the name of the ERPNext document it is mapped to (Customer, Project, Activity
	Type, Employee), and `label`, the name to show for it, both None while the part is not mapped; and `kimai`, the
	Kimai value, None only when the references the Timesheet stores cannot be read."""

	value: str | None
	label: str | None
	kimai: KimaiValue | None

	def as_json(self) -> dict:
		return {
			"value": self.value,
			"label": self.label,
			"kimai": None if self.kimai is None else self.kimai.as_json(),
		}


def _moment(value: datetime.datetime | None) -> str | None:
	# A Datetime field holds the naive wall-clock time of the site's zone; the page shows it as the desk does.
	return None if value is None else value.isoformat(sep=" ", timespec="seconds")


@dataclass(frozen=True, slots=True)
class Entry:
	"""One imported entry, as a row of the list shows it: the name of its Timesheet, the Kimai id, the day it
	starts as "YYYY-MM-DD", the company whose connection imported it, its hours as a number (the page writes them as h:mm), the description as plain text,
	which the page never renders as markup, the four parts, the state, the kinds without a mapping in the order of
	MappingKind (each is the `kind` to map, with `kimai.id` of the part of that kind as `kimai_id`), the stale
	reason or None, the Mark, and when Kimai took the mark as "YYYY-MM-DD HH:MM:SS" in the site's zone, or None."""

	timesheet: str
	kimai_id: int
	date: datetime.date
	company: str | None
	hours: float
	description: str
	customer: Part
	project: Part
	activity: Part
	user: Part
	state: EntryState | str
	missing: tuple[MappingKind | str, ...]
	stale: StaleReason | str | None
	mark: Mark | str
	marked_at: datetime.datetime | None

	def as_json(self) -> dict:
		missing = {MappingKind(kind) for kind in self.missing}
		return {
			"timesheet": self.timesheet,
			"kimai_id": int(self.kimai_id),
			"date": self.date.isoformat(),
			"company": self.company,
			"hours": float(self.hours),
			"description": self.description,
			**{part: getattr(self, part).as_json() for part in PARTS},
			"state": EntryState(self.state).value,
			"missing": [kind.value for kind in MappingKind if kind in missing],
			"stale": None if self.stale is None else StaleReason(self.stale).value,
			"mark": Mark(self.mark).value,
			"marked_at": _moment(self.marked_at),
		}


@dataclass(frozen=True, slots=True)
class Day:
	"""A day with entries on the page, and the total of every entry of that day that matches the request, also
	those on another page."""

	date: datetime.date
	total: Total

	def as_json(self) -> dict:
		return {"date": self.date.isoformat(), **self.total.as_json()}


@dataclass(frozen=True, slots=True)
class EntriesPage:
	"""The answer of entries: the request as read, `total`, the entries that match it on all pages, `remaining`,
	how many of them follow this page, `more`, whether any do, at most PAGE_SIZE entries, and the days of the page,
	latest first as the entries are."""

	request: EntriesRequest
	total: int
	entries: tuple[Entry, ...]
	days: tuple[Day, ...]

	def as_json(self) -> dict:
		if len(self.entries) > PAGE_SIZE:
			raise ValueError(f"a page holds at most {PAGE_SIZE} entries, got {len(self.entries)}")
		remaining = max(0, int(self.total) - self.request.page * PAGE_SIZE)
		return {
			"period": self.request.period.as_json(),
			"customer": self.request.customer,
			"company": self.request.company,
			"state": StateFilter(self.request.state).value,
			"page": self.request.page,
			"page_size": PAGE_SIZE,
			"total": int(self.total),
			"remaining": remaining,
			"more": remaining > 0,
			"entries": [entry.as_json() for entry in self.entries],
			"days": [day.as_json() for day in self.days],
		}


def describe() -> dict:
	"""The contract as plain values that JSON can carry: the roles, the bounds, every closed list of codes, the
	keys of each value, and the methods of METHODS."""
	return {
		"roles": list(PAGE_ROLES),
		"page_size": PAGE_SIZE,
		"max_page": MAX_PAGE,
		"max_period_days": MAX_PERIOD_DAYS,
		"max_name": MAX_NAME,
		"max_affected": MAX_AFFECTED,
		"no_customer": NO_CUSTOMER,
		"period_forms": list(PERIOD_FORMS),
		"fetch_event": FETCH_EVENT,
		"sync_role": SYNC_ROLE,
		"sync_methods": list(SYNC_METHODS),
		"max_sync_rows": MAX_SYNC_ROWS,
		"sync_states": list(SYNC_STATES),
		"project_fields_methods": [method.name for method in PROJECT_FIELDS_METHODS],
		"project_field_groups": list(PROJECT_FIELD_GROUPS),
		"project_field_names": list(PROJECT_FIELD_NAMES),
		"project_fields_states": list(PROJECT_FIELDS_STATES),
		"refusal_keys": list(REFUSAL_KEYS),
		"state_filters": [state.value for state in StateFilter],
		"entry_states": [state.value for state in EntryState],
		"stale_reasons": [reason.value for reason in StaleReason],
		"marks": [mark.value for mark in Mark],
		"release_types": list(RELEASE_TYPES),
		"release_states": [state.value for state in ReleaseState],
		"max_records": MAX_RECORDS,
		"run_states": list(RUN_STATES),
		"kinds": [kind.value for kind in MappingKind],
		"setup_problems": [problem.value for problem in SetupProblem],
		"codes": [code.value for code in Code],
		"refusals": [refusal.value for refusal in Refusal],
		"keys": {
			"period": list(PERIOD_KEYS),
			"total": list(TOTAL_KEYS),
			"totals": list(TOTALS_KEYS),
			"customer": list(CUSTOMER_KEYS),
			"entry": list(ENTRY_KEYS),
			"part": list(PART_KEYS),
			"kimai": list(KIMAI_KEYS),
			"day": list(DAY_KEYS),
			"last_run": list(LAST_RUN_KEYS),
			"affected": list(AFFECTED_KEYS),
			"counts": list(COUNT_KEYS),
			"mark_counts": list(MARK_COUNT_KEYS),
			"line_counts": list(LINE_COUNT_KEYS),
			"error": list(ERROR_KEYS),
			"fetch_queued": list(FETCH_QUEUED_KEYS),
			"fetch_status": list(FETCH_STATUS_KEYS),
			"setup": list(SETUP_KEYS),
			"release_connection": list(RELEASE_CONNECTION_KEYS),
			"release_record": list(RELEASE_RECORD_KEYS),
			"sync_kind": list(SYNC_KIND_KEYS),
			"sync_row": list(SYNC_ROW_KEYS),
			"sync_failure": list(SYNC_FAILURE_KEYS),
			"project_fields_change": list(PROJECT_FIELD_CHANGE_KEYS),
			"project_fields_blocked": list(PROJECT_FIELD_BLOCKED_KEYS),
		},
		"methods": [
			{
				"name": method.name,
				"verb": method.verb,
				"arguments": list(method.arguments),
				"answer": list(method.answer),
				"realtime": method.realtime,
				"doc": method.doc,
			}
			for method in METHODS
		],
	}
