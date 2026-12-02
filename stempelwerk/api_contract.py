"""The contract between the page and the server: what each method accepts, and the shape of what it answers.

This is the one file the page is built against. Arguments arrive from `frappe.call` as text: a form-encoded request
carries strings only, a JSON body may carry a list or a number, and an argument the page leaves out arrives as None
or as an empty string. Every reader below takes exactly the forms written in its docstring and refuses anything
else with a ContractError, which carries a stable code and the name of the field, never a sentence: the Frappe layer
(stempelwerk/api.py) turns the pair into a translated message. Nothing is guessed: a value that could mean two
things is refused, because a mapping to the wrong record costs more than a request sent again.

A call the server refuses fails as Frappe fails any call: HTTP 417 for a ValidationError, with `exc_type` and the
translated message in `_server_messages`. Where the refusal has a stable code, the error response also carries it
at its top level, as REFUSAL_KEYS: `refusal`, the code, and `refused`, each refused Timesheet with its code, when
there are any (stempelwerk.api.refusal_codes), so the page reacts to the code and shows the message as it is.

The answers are listed in METHODS as their top-level keys and built by the frozen values at the end, so the server
cannot answer in a shape the page does not know.

No Frappe import, so it is tested completely without a bench.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from stempelwerk.mapping.rules import MappingError, MappingKind, read_kimai_id

# A Frappe document name is at most 140 characters, the length of the name column; a longer one names nothing.
MAX_NAME = 140


class Field(StrEnum):
	"""The fields the page sends. Each value is the parameter name of the whitelisted methods."""

	KIND = "kind"
	KIMAI_ID = "kimai_id"
	TARGET = "target"


class Code(StrEnum):
	"""Why a field was refused. The values are stable: the page and the translations key on them."""

	MISSING = "missing"
	NOT_TEXT = "not_text"
	BLANK = "blank"
	TOO_LONG = "too_long"
	UNKNOWN_CHOICE = "unknown_choice"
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

# The realtime event the server publishes to named users (frappe.publish_realtime with user=): it goes to the user
# who started the fetch and carries the fetch_status answer of the run once it ends.
FETCH_EVENT = "stempelwerk_fetch"

# The last run of the fetch log, or None before the first run. "counts" holds the numbers the log keeps per run.
LAST_RUN_KEYS = ("name", "started", "finished", "status", "counts", "error")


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
		"map",
		"POST",
		(Field.KIND.value, Field.KIMAI_ID.value, Field.TARGET.value),
		("mapping", "mapped"),
		"Saves the mapping and applies it to the open entries; answers the record and how many entries it mapped.",
	),
	Method(
		"setup_status",
		"GET",
		(),
		("enabled", "complete", "ready", "problems", "can_open_settings"),
		"Whether the import is set up: SetupStatus, each problem a SetupProblem code; never any part of the token.",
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
class FetchQueued:
	"""The answer of fetch_now: whether a fetch was queued now, and the id of the job that runs it."""

	queued: bool
	job: str | None

	def as_json(self) -> dict:
		return {"queued": self.queued, "job": self.job}


@dataclass(frozen=True, slots=True)
class MapResult:
	"""The answer of map: the Kimai Mapping record and the number of open entries it made mapped."""

	mapping: str
	mapped: int

	def as_json(self) -> dict:
		return {"mapping": self.mapping, "mapped": self.mapped}


class SetupProblem(StrEnum):
	"""What keeps the import from working, as a stable code the page translates, in the order the page lists them."""

	DISABLED = "disabled"
	ADDRESS_MISSING = "address_missing"
	TOKEN_MISSING = "token_missing"  # noqa: S105 -- a code, not a token
	START_DATE_MISSING = "start_date_missing"
	COMPANY_MISSING = "company_missing"


@dataclass(frozen=True, slots=True)
class SetupStatus:
	"""The answer of setup_status: `enabled` for the switch of the fetch, `complete` when every value the import needs
	is there, whether fetching is on or not, `ready` when nothing at all is in the way, the problems in the order of
	SetupProblem, and whether the user may open the settings, so the page links there only for those who can."""

	problems: frozenset[SetupProblem]
	can_open_settings: bool

	def as_json(self) -> dict:
		found = {SetupProblem(problem) for problem in self.problems}
		return {
			"enabled": SetupProblem.DISABLED not in found,
			"complete": not found - {SetupProblem.DISABLED},
			"ready": not found,
			"problems": [problem.value for problem in SetupProblem if problem in found],
			"can_open_settings": bool(self.can_open_settings),
		}
