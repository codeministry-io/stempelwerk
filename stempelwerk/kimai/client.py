"""The HTTP client for the Kimai REST API, built against Kimai 2.74.0.

No Frappe import and nothing beyond the standard library, so it is tested completely without a bench. The network
sits behind a transport, a callable from `Request` to `Response`; tests hand in a fake one and never open a socket.

Everything that can go wrong ends as one `KimaiError` with a stable `code` and an English `message` meant for a
person. The messages are source texts only: the Frappe layer maps each code to its translated text.

The API token never leaves this module except in the Authorization header: it is masked in every `repr`, never
part of a message, and cut out of every detail meant for a log.
"""

import http.client
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Literal

from stempelwerk import __version__
from stempelwerk.kimai.records import (
	KimaiActivityRecord,
	KimaiCustomerRecord,
	KimaiMasterDataError,
	KimaiProjectRecord,
	parse_activity_record,
	parse_activity_records,
	parse_customer_record,
	parse_customer_records,
	parse_project_record,
	parse_project_records,
)

# Long enough for a slow Kimai behind a proxy, short enough that a form waiting on the connection check does not
# appear to hang.
DEFAULT_TIMEOUT = 15.0

# Plain http is fine only where the token never crosses a network: a Kimai on the same machine for development and
# for the tests with a bench.
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1"})

MASK = "***"

# The largest page Kimai 2.74.0 serves (src/API/BaseApiController.php, MAX_PAGE_SIZE); fewer pages mean fewer
# chances for the result to shift between two requests.
PAGE_SIZE = 500

# A hard stop for one fetch, 100,000 entries at the full page size. It ends a loop over a result that keeps growing,
# and a fetch that would need more is better narrowed by period than read for minutes.
MAX_PAGES = 200

# The format of every date-time query parameter of GET /api/timesheets (src/API/BaseApiController.php,
# DATE_FORMAT_PHP 'Y-m-d\TH:i:s'): whole seconds and no offset.
KIMAI_DATETIME = "%Y-%m-%dT%H:%M:%S"


# The time a day of a project is sent with. A change takes a date only with a time, which Kimai then drops
# (src/API/ProjectController.php:239, src/Form/Type/DatePickerType.php:42-53 at Kimai 2.78.0). Noon exists on every
# day in every time zone; midnight does not where the clock goes forward at midnight, and Kimai would refuse it there.
PROJECT_DAY = "%Y-%m-%dT12:00:00"
# The type of a budget that counts per month (src/Form/Type/BudgetType.php:21); none means the whole project.
MONTHLY = "month"


class ErrorCode(StrEnum):
	"""What went wrong, as a stable string other modules and the translations key on."""

	# The two names with "token" in them are codes, not secrets; bandit only sees the word.
	INVALID_ADDRESS = "invalid_address"
	INVALID_TOKEN = "invalid_token"  # noqa: S105
	INSECURE_ADDRESS = "insecure_address"
	UNREACHABLE = "unreachable"
	TIMEOUT = "timeout"
	TLS = "tls"
	REDIRECTED = "redirected"
	TOKEN_REFUSED = "token_refused"  # noqa: S105
	PERMISSION_MISSING = "permission_missing"
	NOT_FOUND = "not_found"
	SERVER_ERROR = "server_error"
	UNEXPECTED_STATUS = "unexpected_status"
	NOT_KIMAI = "not_kimai"
	PAGING_INCONSISTENT = "paging_inconsistent"
	TOO_MANY_PAGES = "too_many_pages"
	ENTRY_GONE = "entry_gone"
	EXPORT_CONFLICT = "export_conflict"
	RECORD_REFUSED = "record_refused"


MESSAGES: Mapping[ErrorCode, str] = {
	ErrorCode.INVALID_ADDRESS: (
		"The Kimai address is not a complete web address. Enter it the way you open Kimai in the browser, "
		"for example https://kimai.example.com."
	),
	ErrorCode.INVALID_TOKEN: (
		"The API token is empty or contains spaces or line breaks. Copy it again from your Kimai user profile."
	),
	ErrorCode.INSECURE_ADDRESS: (
		"The Kimai address must start with https://. Plain http:// is accepted only for a Kimai on this machine."
	),
	ErrorCode.UNREACHABLE: (
		"Kimai could not be reached at this address. Check the address and that the server is running."
	),
	ErrorCode.TIMEOUT: "Kimai did not answer in time. Try again later.",
	ErrorCode.TLS: (
		"The secure connection to Kimai failed. Check that the certificate of the server is valid for this address."
	),
	ErrorCode.REDIRECTED: (
		"The Kimai address redirects to another address. Enter the address Kimai itself answers at."
	),
	ErrorCode.TOKEN_REFUSED: (
		"Kimai refused the API token. Check that it was copied completely and has not expired or been deleted."
	),
	ErrorCode.PERMISSION_MISSING: (
		"Kimai accepted the API token, but its user may not use the API. "
		"Give the role of this user the permission api_access in Kimai."
	),
	ErrorCode.NOT_FOUND: (
		"No Kimai API was found at this address. Enter the address you open Kimai with in the browser."
	),
	ErrorCode.SERVER_ERROR: "Kimai answered with a server error. Try again later or check the logs of Kimai.",
	ErrorCode.UNEXPECTED_STATUS: "Kimai answered in an unexpected way. Check the address and try again.",
	ErrorCode.NOT_KIMAI: "The address answered, but not like Kimai. Check that the address points to Kimai.",
	ErrorCode.PAGING_INCONSISTENT: (
		"Kimai listed the time entries in pages that do not add up, possibly because entries changed during the "
		"fetch. Nothing is lost: fetch again."
	),
	ErrorCode.TOO_MANY_PAGES: (
		"Kimai has more matching time entries than one fetch reads. Fetch a shorter period at a time."
	),
	ErrorCode.ENTRY_GONE: (
		"The time entry no longer exists in Kimai; it was deleted there after it was fetched."
	),
	ErrorCode.EXPORT_CONFLICT: (
		"The export mark of the time entry was changed in Kimai at the same moment, so it did not end up as "
		"wanted. Check the entry in Kimai before trying again."
	),
	ErrorCode.RECORD_REFUSED: (
		"Kimai refused the record, because a value of it does not fit the rules of Kimai. Change the record in "
		"ERPNext; it is sent again once it has changed."
	),
}


class Call(StrEnum):
	"""Which call of the client Kimai answered with 403. Kimai checks a different permission for each, so the
	sentence for a person names the one to grant; the code stays PERMISSION_MISSING for every program keying on it."""

	VERSION = "version"
	USER = "user"
	LIST = "list"
	ENTRY = "entry"
	EXPORT = "export"
	UNEXPORT = "unexport"
	CUSTOMERS = "customers"
	CREATE_CUSTOMER = "create_customer"
	UPDATE_CUSTOMER = "update_customer"
	ACTIVITIES = "activities"
	CREATE_ACTIVITY = "create_activity"
	UPDATE_ACTIVITY = "update_activity"
	PROJECTS = "projects"
	CREATE_PROJECT = "create_project"
	UPDATE_PROJECT = "update_project"


# The permission each call checks in Kimai 2.74.0:
# - version and users/me: only #[IsGranted('API')] on the controller (src/API/StatusController.php:23,
#   src/API/UserController.php:41 and 148-155), which src/Voter/ApiVoter.php:73 grants with api_access;
# - the list: view_own_timesheet or view_other_timesheet (src/API/TimesheetController.php:111), and only
#   view_other_timesheet lets it name other users (lines 141-166);
# - one entry: `view` on it (TimesheetController.php:289), which src/Voter/TimesheetVoter.php:155-163 turns into
#   view_own_timesheet for the API user's own entry and view_other_timesheet plus team access for anyone else's;
# - the export toggle: `edit_export` on the entry (TimesheetController.php:550), the same voter with
#   edit_export_own_timesheet or edit_export_other_timesheet; taking the mark back additionally needs
#   edit_exported_timesheet (line 556);
# - the list of customers: only #[IsGranted('API')] on the controller (src/API/CustomerController.php:39-40 and 82);
# - creating a customer: create_customer (CustomerController.php:139-141);
# - changing a customer: `edit` on it (CustomerController.php:164), which src/Voter/CustomerVoter.php:75-102 grants
#   with edit_customer, or with edit_team_customer or edit_teamlead_customer for a customer of a team of the user;
# - the list of activities: only #[IsGranted('API')] on the controller (src/API/ActivityController.php:38-39 and 80);
# - creating an activity: create_activity (ActivityController.php:154-156);
# - changing an activity: `edit` on it (ActivityController.php:179), which src/Voter/ActivityVoter.php:72-136 grants
#   with edit_activity, or with a team variant of it for an activity of a team of the user;
# - the list of projects: only #[IsGranted('API')] on the controller (src/API/ProjectController.php:41-42 and 100);
# - creating a project: create_project (ProjectController.php:201-203);
# - changing a project: `edit` on it (ProjectController.php:228), which src/Voter/ProjectVoter.php:74-123 grants
#   with edit_project, or with a team variant of it for a project of a team of the user.
PERMISSION_MESSAGES: Mapping[Call, str] = {
	Call.VERSION: MESSAGES[ErrorCode.PERMISSION_MISSING],
	Call.USER: MESSAGES[ErrorCode.PERMISSION_MISSING],
	Call.LIST: (
		"Kimai accepted the API token, but its user may not list time entries. "
		"Give the role of this user the permissions view_own_timesheet and view_other_timesheet in Kimai."
	),
	Call.ENTRY: (
		"Kimai refused to show a time entry to the user of the API token. Give the role of this user the "
		"permissions view_own_timesheet and view_other_timesheet in Kimai, and access to the teams of the people "
		"whose entries are billed."
	),
	Call.EXPORT: (
		"Kimai refused to set the export mark of a time entry. Give the role of the user of the API token the "
		"permissions edit_export_own_timesheet and edit_export_other_timesheet in Kimai."
	),
	Call.UNEXPORT: (
		"Kimai refused to take back the export mark of a time entry, as an exported entry is locked. Give the role "
		"of the user of the API token the permission edit_exported_timesheet in Kimai."
	),
	Call.CUSTOMERS: (
		"Kimai accepted the API token, but its user may not list the customers. "
		"Give the role of this user the permission api_access in Kimai."
	),
	Call.CREATE_CUSTOMER: (
		"Kimai refused to create a customer. Give the role of the user of the API token the permission "
		"create_customer in Kimai."
	),
	Call.UPDATE_CUSTOMER: (
		"Kimai refused to change a customer. Give the role of the user of the API token the permission "
		"edit_customer in Kimai."
	),
	Call.ACTIVITIES: (
		"Kimai accepted the API token, but its user may not list the activities. "
		"Give the role of this user the permission api_access in Kimai."
	),
	Call.CREATE_ACTIVITY: (
		"Kimai refused to create an activity. Give the role of the user of the API token the permission "
		"create_activity in Kimai."
	),
	Call.UPDATE_ACTIVITY: (
		"Kimai refused to change an activity. Give the role of the user of the API token the permission "
		"edit_activity in Kimai."
	),
	Call.PROJECTS: (
		"Kimai accepted the API token, but its user may not list the projects. "
		"Give the role of this user the permission api_access in Kimai."
	),
	Call.CREATE_PROJECT: (
		"Kimai refused to create a project. Give the role of the user of the API token the permission "
		"create_project in Kimai."
	),
	Call.UPDATE_PROJECT: (
		"Kimai refused to change a project. Give the role of the user of the API token the permission "
		"edit_project in Kimai."
	),
}


# The calls that write one customer, project or activity. Kimai answers such a call with 400 and the errors of its
# form when a value of the record does not fit (CustomerController.php:152-154 and 181-183 at 2.74.0, and the same
# lines of the other two controllers), which says something about the record and nothing about the connection.
WRITES = frozenset(
	{
		Call.CREATE_CUSTOMER,
		Call.UPDATE_CUSTOMER,
		Call.CREATE_PROJECT,
		Call.UPDATE_PROJECT,
		Call.CREATE_ACTIVITY,
		Call.UPDATE_ACTIVITY,
	}
)
# The reason of a refused record is cut to a length a person reads in a log.
MAX_REFUSAL_DETAIL = 300


class KimaiError(Exception):
	"""Everything that can go wrong talking to Kimai.

	`code` is for programs, `message` for people, `status` is the HTTP status when Kimai answered at all, and
	`detail` is a secret-free reason for the log. `call` names the refused call of a PERMISSION_MISSING, whose
	message then names the permission that call needs; without it the message names api_access. A RECORD_REFUSED
	names its call as well, and its `detail` holds the reasons Kimai gave, as Kimai worded them; `fields` are the
	fields of the form those reasons stand at, in Kimai's spelling, and empty when Kimai's answer names none.
	"""

	def __init__(
		self,
		code: ErrorCode,
		*,
		status: int | None = None,
		detail: str = "",
		call: Call | None = None,
		fields: tuple[str, ...] = (),
	):
		self.code = code
		self.call = call
		self.fields = fields
		if code is ErrorCode.PERMISSION_MISSING and call is not None:
			self.message = PERMISSION_MESSAGES[call]
		else:
			self.message = MESSAGES[code]
		self.status = status
		self.detail = detail
		super().__init__(self.message)

	def __repr__(self) -> str:
		return f"KimaiError(code={self.code.value!r}, status={self.status!r})"


class TransportError(Exception):
	"""A request that got no HTTP answer at all; raised by a transport, turned into a `KimaiError` by the client."""

	def __init__(self, code: ErrorCode, detail: str = ""):
		self.code = code
		self.detail = detail
		super().__init__(f"{code.value}: {detail}")


@dataclass(frozen=True)
class Request:
	"""One HTTP request as the transport sees it. The headers carry the token, so they stay out of `repr`."""

	method: str
	url: str
	headers: Mapping[str, str] = field(repr=False)
	body: bytes | None = None


@dataclass(frozen=True)
class Response:
	"""One HTTP answer, whatever its status. Header names are lower case."""

	status: int
	headers: Mapping[str, str]
	body: bytes


type Transport = Callable[[Request], Response]


@dataclass(frozen=True)
class KimaiVersion:
	"""What `GET /api/version` reports (src/API/Model/Version.php)."""

	version: str
	version_id: int
	copyright: str


@dataclass(frozen=True, kw_only=True)
class TimesheetQuery:
	"""Which time entries `KimaiClient.timesheet_pages` reads; the defaults are what the import needs.

	Kimai 2.74.0 reads the three times in two different zones (src/API/TimesheetController.php, cgetAction), so each
	one only takes the kind of datetime that says unambiguously what is meant:

	- `begin` and `end` are naive wall-clock times in the time zone of the API user: Kimai parses them with the
	  DateTimeFactory of that user. Both bound the START of an entry (src/Repository/TimesheetRepository.php,
	  getQueryBuilderForQuery: `t.begin >= :begin` and `t.begin <= :end`), so `end` is inclusive.
	- `modified_after` is an aware time; it is sent as UTC, the zone Kimai stores and compares `modifiedAt` in, and
	  matches entries changed at or after it (`t.modifiedAt >= :modified_at`).

	An aware `begin` or a naive `modified_after` is refused instead of converted: the client does not know the zone
	of the API user, and a naive value names no zone at all. Fractions of a second are refused too, as Kimai's format
	has none and cutting them off would move the bound.
	"""

	begin: datetime | None = None
	end: datetime | None = None
	modified_after: datetime | None = None
	# "all" needs the permission view_other_timesheet; without it Kimai silently returns the API user's own entries.
	user: int | Literal["all"] = "all"
	# Running entries have no end and no final duration yet.
	active: bool = False
	exported: bool = False
	billable: bool = True
	# User, project with customer and activity as objects, which records.py reads.
	full: bool = True
	size: int = PAGE_SIZE

	def __post_init__(self):
		_check_time("begin", self.begin, aware=False)
		_check_time("end", self.end, aware=False)
		_check_time("modified_after", self.modified_after, aware=True)
		if self.begin is not None and self.end is not None and self.begin > self.end:
			raise ValueError("begin must not lie after end")
		if self.user != "all" and not (type(self.user) is int and self.user > 0):
			raise ValueError("user must be 'all' or a positive Kimai user id")
		for name in ("active", "exported", "billable", "full"):
			if type(getattr(self, name)) is not bool:
				raise ValueError(f"{name} must be True or False")
		# Kimai cuts a larger size down to 500 without saying so, which would read as a contradicting page size.
		if not (type(self.size) is int and 1 <= self.size <= PAGE_SIZE):
			raise ValueError(f"size must be a whole number from 1 to {PAGE_SIZE}")

	def parameters(self, page: int) -> list[tuple[str, str]]:
		"""The query string of `GET /api/timesheets` for one page."""
		parameters = [
			("user", str(self.user)),
			("active", _flag(self.active)),
			("exported", _flag(self.exported)),
			("billable", _flag(self.billable)),
			("full", "true" if self.full else "false"),
		]
		if self.begin is not None:
			parameters.append(("begin", self.begin.strftime(KIMAI_DATETIME)))
		if self.end is not None:
			parameters.append(("end", self.end.strftime(KIMAI_DATETIME)))
		if self.modified_after is not None:
			parameters.append(
				("modified_after", self.modified_after.astimezone(UTC).strftime(KIMAI_DATETIME))
			)
		# Ordered by id: Kimai hands out ids in ascending order, so an entry created while paging sorts behind every
		# entry already read instead of pushing one of them onto the next page. The default order by begin would let
		# a backdated entry shift every later page. Kimai's TimesheetQuery.php does not list "id" among its sortable
		# columns, but BaseQuery::setOrderBy takes any value, the API allows it (orderBy requirement id|begin|end|rate)
		# and the repository sorts by `t.id` plus `t.id` as tie-breaker (getQueryBuilderForQuery).
		parameters += [("orderBy", "id"), ("order", "ASC"), ("size", str(self.size)), ("page", str(page))]
		return parameters


@dataclass(frozen=True)
class TimesheetPage:
	"""One page of `GET /api/timesheets`: the decoded JSON list as Kimai sent it, plus the paging headers.

	The entries are not parsed here; `records.parse_page` does that."""

	number: int
	total_pages: int
	total_count: int
	per_page: int
	entries: list


@dataclass(frozen=True)
class ExportResult:
	"""What `KimaiClient.set_exported` did: the entry now has `exported`, and `changed` says whether a toggle was
	sent for it or the entry already had that state. `exported` is not the state asked for only when the caller's
	`confirm` kept the toggle from being sent: the entry was left as it was."""

	entry_id: int
	exported: bool
	changed: bool


class Answer(StrEnum):
	"""What the connection check can say about a permission of the API token."""

	YES = "yes"
	NO = "no"
	UNKNOWN = "unknown"


@dataclass(frozen=True)
class Access:
	"""What `KimaiClient.access` found out about the API token without changing anything in Kimai.

	Kimai 2.74.0 has no endpoint that reports a permission or the permissions of a role: `GET /api/users/me` shows
	the role names (src/Entity/User.php:242-247, group User_Entity), but what each role may is stored in the
	database (src/Security/RolePermissionManager.php:49-71) and reachable through no API route. So `all_entries` is
	read from how the list of entries behaves, and `export_mark` stays UNKNOWN: the only call that checks
	edit_export_*_timesheet is the toggle itself (TimesheetController.php:550), which changes the entry."""

	all_entries: Answer
	export_mark: Answer = Answer.UNKNOWN


# How many of the newest entries the check reads to look for one of another user; enough to meet a colleague in a
# team that records daily, small enough to answer at once.
ACCESS_SAMPLE = 50


def _check_time(name: str, value: object, *, aware: bool) -> None:
	if value is None:
		return
	if not isinstance(value, datetime):
		raise ValueError(f"{name} must be a datetime, got {type(value).__name__}")
	if (value.utcoffset() is not None) is not aware:
		zone = (
			"an aware datetime, converted to UTC"
			if aware
			else "a naive wall-clock time of the Kimai API user"
		)
		raise ValueError(f"{name} must be {zone}")
	if value.microsecond:
		raise ValueError(f"{name} must be whole seconds")


def _flag(value: bool) -> str:
	return "1" if value else "0"


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
	"""Declines every redirect, so urllib hands the 3xx back instead of resending the token somewhere else."""

	def redirect_request(self, req, fp, code, msg, headers, newurl):
		return None


class UrllibTransport:
	"""The transport for real use: urllib, a timeout, https only, no redirects followed."""

	def __init__(self, timeout: float = DEFAULT_TIMEOUT, opener: urllib.request.OpenerDirector | None = None):
		self.timeout = timeout
		self.opener = opener or urllib.request.build_opener(NoRedirectHandler())

	def __call__(self, request: Request) -> Response:
		if not is_secure_address(request.url):
			parts = urllib.parse.urlsplit(request.url)
			raise TransportError(ErrorCode.INSECURE_ADDRESS, f"refused {parts.scheme}:// to {parts.hostname}")
		# S310 warns about file: and custom schemes; the check right above lets only https and local http through.
		outgoing = urllib.request.Request(  # noqa: S310
			request.url, data=request.body, headers=dict(request.headers), method=request.method
		)
		try:
			try:
				with self.opener.open(outgoing, timeout=self.timeout) as answer:
					return Response(answer.status, _lower_headers(answer.headers), answer.read())
			except urllib.error.HTTPError as error:
				# urllib raises every status from 300 on; for the client it is an answer like any other.
				body = error.read()
				error.close()
				return Response(error.code, _lower_headers(error.headers), body)
		except urllib.error.URLError as error:
			raise _transport_error(error.reason) from None
		except (OSError, http.client.HTTPException) as error:
			raise _transport_error(error) from None


def _lower_headers(message) -> dict[str, str]:
	return {name.lower(): value for name, value in message.items()}


def _transport_error(reason: object) -> TransportError:
	# ssl.SSLError and TimeoutError are both OSErrors, so they are told apart before the general case.
	if isinstance(reason, TimeoutError):
		return TransportError(ErrorCode.TIMEOUT, str(reason) or "timed out")
	if isinstance(reason, ssl.SSLError):
		return TransportError(ErrorCode.TLS, str(reason))
	return TransportError(ErrorCode.UNREACHABLE, str(reason) or type(reason).__name__)


def is_secure_address(address: str) -> bool:
	"""Whether the token may be sent to `address`: https, or plain http to this machine only.

	The one rule for the transport, which refuses before its first request, and for the settings, which refuse on
	save, so a person learns it where they type the address and not only at "Check Connection"."""
	parts = urllib.parse.urlsplit(address)
	return parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in LOCAL_HOSTS)


def normalise_base_url(address: object) -> str:
	"""The address of Kimai without a trailing slash and without a pasted `/api` suffix.

	Raises `KimaiError(INVALID_ADDRESS)` for anything that is not a plain http(s) address: a query or a fragment
	would end up inside every API path, and credentials inside it would end up in every message naming the address.
	"""
	if not isinstance(address, str):
		raise KimaiError(ErrorCode.INVALID_ADDRESS)
	try:
		parts = urllib.parse.urlsplit(address.strip())
		# Read only to validate: urllib raises ValueError for a port that is no number or out of range.
		parts.port  # noqa: B018
	except ValueError:
		raise KimaiError(ErrorCode.INVALID_ADDRESS) from None
	if (
		parts.scheme not in {"http", "https"}
		or not parts.hostname
		or parts.username is not None
		or parts.query
		or parts.fragment
	):
		raise KimaiError(ErrorCode.INVALID_ADDRESS)
	# Only a whole trailing segment named "api" is the pasted API suffix; "/kimai-api" stays as it is.
	path = parts.path.rstrip("/").removesuffix("/api").rstrip("/")
	return f"{parts.scheme}://{parts.netloc}{path}"


def _check_token(token: object) -> str:
	# A space or line break inside the token would split the Authorization header or add headers of its own.
	if not isinstance(token, str) or not token.strip() or any(char.isspace() for char in token.strip()):
		raise KimaiError(ErrorCode.INVALID_TOKEN)
	return token.strip()


def _check_entry_id(entry_id: object) -> None:
	# The id ends up in the path, so only a positive whole number may get there; bool is an int to Python.
	if not (type(entry_id) is int and entry_id > 0):
		raise ValueError("entry_id must be a positive Kimai time entry id")


def _check_record_id(record_id: object, kind: str) -> None:
	# The id ends up in the path, so only a positive whole number may get there; bool is an int to Python.
	if not (type(record_id) is int and record_id > 0):
		raise ValueError(f"{kind}_id must be a positive Kimai {kind} id")


def _master_body(name: object, visible: object, customer: int | None = None) -> bytes:
	"""The JSON body of a create or a change of a customer, a project or an activity: the name and `visible`, and
	for a project the id of its customer, the only values the app ever sends for one. A name that is no text or
	blank and a `visible` that is no boolean are refused here, before any request: Kimai's form would read the
	number 1, the text "0" and null each in its own way (src/Form/Type/YesNoType.php:24-27 at 2.74.0)."""
	if not isinstance(name, str) or not name.strip():
		raise ValueError("name must be a text that is not blank")
	if type(visible) is not bool:
		raise ValueError("visible must be True or False")
	sent = {"name": name, "visible": visible}
	if customer is not None:
		sent["customer"] = customer
	return json.dumps(sent).encode()


def _text_or_none(value: object) -> str | None:
	if value is not None and not isinstance(value, str):
		raise ValueError("a number of a project must be a text or None")
	return value


def _day_or_none(value: object) -> str | None:
	# type() and not isinstance(): a datetime is a date to Python, and its time would be lost without a word.
	if value is not None and type(value) is not date:
		raise ValueError("a date of a project must be a date or None")
	return None if value is None else value.strftime(PROJECT_DAY)


def _hours(value: object) -> str:
	"""Seconds as hours and minutes with a colon. Kimai reads a plain number as hours (src/Utils/Duration.php:66-77 at
	2.78.0), so seconds are never sent as they are."""
	if type(value) is not int or value < 0 or value % 60:
		raise ValueError("timeBudget must be whole minutes in seconds, 0 for none")
	return f"{value // 3600}:{value % 3600 // 60:02}"


def _budget_type(value: object) -> str | None:
	if value not in (None, MONTHLY):
		raise ValueError(f"budgetType must be {MONTHLY!r} or None")
	return value


# The fields of a project `change_project_fields` may name, in Kimai's spelling, each with what writes its value.
_PROJECT_FIELDS: Mapping[str, Callable[[object], str | None]] = {
	"start": _day_or_none,
	"end": _day_or_none,
	"orderDate": _day_or_none,
	"number": _text_or_none,
	"orderNumber": _text_or_none,
	"timeBudget": _hours,
	"budgetType": _budget_type,
}


def _is_kimai_not_found(response: Response) -> bool:
	"""Whether a 404 carries Kimai's own error body, as for an id it has no entity for.

	Kimai 2.74.0 answers a missing entity with exactly {"code": 404, "message": "Not Found"}
	(tests/API/APIControllerBaseTestCase.php, assertEntityNotFound). A 404 without it, an HTML page for instance,
	comes from something that is no Kimai API, which is the wrong address and not a deleted entry."""
	try:
		data = json.loads(response.body)
	except ValueError:
		return False
	return isinstance(data, dict) and type(data.get("code")) is int and data["code"] == 404


class KimaiClient:
	"""The Kimai REST API for one address and one API token."""

	def __init__(
		self,
		base_url: str,
		token: str,
		*,
		transport: Transport | None = None,
		timeout: float = DEFAULT_TIMEOUT,
	):
		self.base_url = normalise_base_url(base_url)
		self._token = _check_token(token)
		self.transport = transport if transport is not None else UrllibTransport(timeout=timeout)

	def __repr__(self) -> str:
		return f"KimaiClient(base_url={self.base_url!r}, token={MASK!r})"

	def version(self) -> KimaiVersion:
		"""The version of Kimai; the connection check of the settings, as it needs a valid token with API access."""
		response = self._send("GET", "version", call=Call.VERSION)
		data = self._json(response)
		if not (
			isinstance(data, dict)
			and isinstance(data.get("version"), str)
			and data["version"].strip()
			and type(data.get("versionId")) is int
			and isinstance(data.get("copyright"), str)
		):
			raise KimaiError(
				ErrorCode.NOT_KIMAI, status=response.status, detail="unexpected shape of /api/version"
			)
		return KimaiVersion(
			version=data["version"], version_id=data["versionId"], copyright=data["copyright"]
		)

	def me(self) -> int:
		"""The Kimai id of the user the API token belongs to (`GET /api/users/me`, src/API/UserController.php:148-155,
		which needs nothing beyond api_access)."""
		response = self._send("GET", "users/me", call=Call.USER)
		data = self._json(response)
		if not (isinstance(data, dict) and type(data.get("id")) is int):
			raise KimaiError(
				ErrorCode.NOT_KIMAI, status=response.status, detail="unexpected shape of /api/users/me"
			)
		return data["id"]

	def access(self) -> Access:
		"""Whether the API token may read every user's entries, found out with reads only.

		Kimai 2.74.0 answers `user=all` and `user=<id>` without view_other_timesheet with the API user's own entries
		and no error (src/API/TimesheetController.php:141-166). With it, `user=all` lists everyone and `user=<id>`
		lists only that user, or 403 when the voter denies access_user to them (lines 153-156). Hence:

		- an entry of another user in the newest entries of `user=all` proves the permission;
		- a list refused outright lacks view_own_timesheet and view_other_timesheet both (line 111): no;
		- when every listed entry is the API user's own, a colleague is asked for by id, taken from `GET /api/users`
		  (which needs view_user, src/API/UserController.php:83): the API user's own entries in that answer prove
		  the permission missing, an empty answer or a 403 prove it present, as without it the own entries just
		  listed would have come back;
		- no entries at all, or no colleague to ask for, cannot be told.

		Every other failure raises its `KimaiError`."""
		me = self.me()
		listed = self._entry_users("all", ACCESS_SAMPLE)
		if listed is None:
			return Access(all_entries=Answer.NO)
		if any(user != me for user in listed):
			return Access(all_entries=Answer.YES)
		colleague = self._colleague(me) if listed else None
		if colleague is None:
			return Access(all_entries=Answer.UNKNOWN)
		named = self._entry_users(str(colleague), 1)
		if named is not None and me in named:
			return Access(all_entries=Answer.NO)
		return Access(all_entries=Answer.YES)

	def _entry_users(self, user: str, size: int) -> list[int] | None:
		"""The user ids of the newest entries `GET /api/timesheets?user=<user>` lists, unfiltered otherwise so that
		both lists of `access` cover the same entries; None for a 403. full=false gives the user as its id
		(src/Entity/Timesheet.php:46-48)."""
		query = [("user", user), ("full", "false"), ("orderBy", "id"), ("order", "DESC"), ("size", str(size))]
		url, response = self._exchange("GET", "timesheets", query=query)
		if response.status == 403:
			return None
		self._checked(url, response, Call.LIST)
		data = self._json(response)
		if not (
			isinstance(data, list) and all(isinstance(e, dict) and type(e.get("user")) is int for e in data)
		):
			raise KimaiError(
				ErrorCode.NOT_KIMAI,
				status=response.status,
				detail="a list of /api/timesheets without user ids",
			)
		return [entry["user"] for entry in data]

	def _colleague(self, me: int) -> int | None:
		"""The id of a user other than `me` from `GET /api/users`; None when there is none or the role lacks
		view_user."""
		url, response = self._exchange("GET", "users")
		if response.status == 403:
			return None
		self._checked(url, response)
		data = self._json(response)
		if not (
			isinstance(data, list) and all(isinstance(u, dict) and type(u.get("id")) is int for u in data)
		):
			raise KimaiError(
				ErrorCode.NOT_KIMAI, status=response.status, detail="a list of /api/users without ids"
			)
		return next((user["id"] for user in data if user["id"] != me), None)

	def timesheet_pages(
		self, query: TimesheetQuery | None = None, *, max_pages: int = MAX_PAGES
	) -> Iterator[TimesheetPage]:
		"""Every page of `GET /api/timesheets` for `query`, read lazily from the first page to the last.

		Reading stops at the last page the headers name. A later page is only asked for because the headers of the
		page before promised it, so a 404 for it means the set shrank while paging (Kimai answers a page out of range
		with 404, src/Utils/Pagination.php:32-34 at 2.74.0) and raises PAGING_INCONSISTENT: the entries that moved
		onto pages already read would otherwise be missed by a read that looks complete. Everything else that does
		not add up raises `KimaiError` and fails the fetch rather than lose entries in a short read: a missing or
		malformed paging header, a header that contradicts another one, the request or the number of entries in the
		page, and a total that shrinks between two pages, as an entry dropping out of an earlier page pulls a later
		one onto a page already read. A total that grows is fine: ordered by id, a new entry lands on a later page,
		and one that turns up earlier (a stopped or newly billable entry) shows up twice at worst, which the caller
		sorts out by Kimai id. More pages than `max_pages` raise TOO_MANY_PAGES before that page is handed back,
		which also ends a result that keeps growing.

		Without a query, it reads with the defaults of `TimesheetQuery`.
		"""
		if query is None:
			query = TimesheetQuery()
		page = 1
		previous_total = None
		while True:
			try:
				current = self._timesheet_page(query, page)
			except KimaiError as error:
				# On the first page a 404 still means there is no Kimai API at the address (not_found).
				if error.status == 404 and page > 1:
					raise KimaiError(
						ErrorCode.PAGING_INCONSISTENT,
						status=error.status,
						detail=f"page {page}: promised by the headers of page {page - 1}, answered 404",
					) from None
				raise
			if previous_total is not None and current.total_count < previous_total:
				raise KimaiError(
					ErrorCode.PAGING_INCONSISTENT,
					status=http.HTTPStatus.OK.value,
					detail=f"page {page}: the total fell from {previous_total} to {current.total_count} while paging",
				)
			if current.total_pages > max_pages:
				raise KimaiError(
					ErrorCode.TOO_MANY_PAGES,
					status=http.HTTPStatus.OK.value,
					detail=f"{current.total_pages} pages of {current.per_page}, at most {max_pages} are read",
				)
			yield current
			if page >= current.total_pages:
				return
			previous_total = current.total_count
			page += 1

	def timesheet_count(self, query: TimesheetQuery | None = None) -> int:
		"""How many entries `GET /api/timesheets` matches for `query`, from the X-Total-Count header of its first
		page alone (src/API/ViewHandler.php:56-64 at 2.74.0): one request however many pages the set would fill, so
		no page limit applies. The page is checked like every page of `timesheet_pages`; a small `query.size` keeps
		the answer short."""
		return self._timesheet_page(query or TimesheetQuery(), 1).total_count

	def _timesheet_page(self, query: TimesheetQuery, page: int) -> TimesheetPage:
		response = self._send("GET", "timesheets", query=query.parameters(page), call=Call.LIST)
		data = self._json(response)
		if not isinstance(data, list):
			raise KimaiError(
				ErrorCode.NOT_KIMAI, status=response.status, detail="a page of /api/timesheets is no list"
			)
		return _page(page, query.size, response, data)

	def is_exported(self, entry_id: int) -> bool:
		"""Whether the time entry `entry_id` carries the export mark in Kimai, read with `GET /api/timesheets/{id}`.

		A 404 with Kimai's error body raises ENTRY_GONE, a 403 PERMISSION_MISSING naming the read, and an answer that
		is not this very entry with a real boolean `exported` raises NOT_KIMAI."""
		_check_entry_id(entry_id)
		flag, _ = self._entry_flag("GET", entry_id, f"reading time entry {entry_id}", Call.ENTRY)
		return flag

	def set_exported(
		self, entry_id: int, exported: bool, *, confirm: Callable[[dict], bool] | None = None
	) -> ExportResult:
		"""Gives the time entry `entry_id` the export mark `exported`, sending a toggle only when it differs.

		`confirm` is asked before a toggle is sent, with the entry as the read answered it (the decoded JSON of
		`GET /api/timesheets/{id}`): when it answers False nothing is toggled, and the result names the state the
		entry was left in. The mark locks an entry in Kimai, so a caller that marks an entry for values it stored
		checks here that Kimai still shows them. Kimai 2.74.0 has no call that toggles only an unchanged entry
		(exportAction takes no body and no condition, src/API/TimesheetController.php:550-565), so an edit in the
		moment between this read and the toggle is not seen.

		Kimai 2.74.0 has no call that sets the mark: `PATCH /api/timesheets/{id}/export` toggles it
		(src/API/TimesheetController.php, exportAction). Toggling unread would take a mark back that is already set,
		so the entry is read first. The answer of the toggle must then show the wanted state; if it does not, someone
		toggled in between and Kimai's toggle undid theirs, which raises EXPORT_CONFLICT instead of toggling again,
		as a second blind toggle could just as well flip it back once more.

		A 403 raises PERMISSION_MISSING with a detail that names the refused action and the Kimai permission behind
		it: marking needs edit_export_own_timesheet or edit_export_other_timesheet (src/Voter/TimesheetVoter.php),
		taking the mark back needs edit_exported_timesheet on top, as an exported entry is locked."""
		_check_entry_id(entry_id)
		if type(exported) is not bool:
			raise ValueError("exported must be True or False")
		data, _ = self._entry_answer("GET", entry_id, f"reading time entry {entry_id}", Call.ENTRY)
		if data["exported"] is exported:
			return ExportResult(entry_id=entry_id, exported=exported, changed=False)
		if confirm is not None and not confirm(data):
			return ExportResult(entry_id=entry_id, exported=not exported, changed=False)
		if exported:
			action = (
				f"marking time entry {entry_id} as exported, which needs the permission "
				"edit_export_own_timesheet or edit_export_other_timesheet"
			)
		else:
			action = (
				f"taking back the export mark of time entry {entry_id}, which needs the permission "
				"edit_exported_timesheet besides edit_export_own_timesheet or edit_export_other_timesheet"
			)
		answered, status = self._entry_flag(
			"PATCH", entry_id, action, Call.EXPORT if exported else Call.UNEXPORT
		)
		if answered is not exported:
			raise KimaiError(
				ErrorCode.EXPORT_CONFLICT,
				status=status,
				detail=f"time entry {entry_id}: toggled to set exported={exported}, Kimai answered exported={answered}",
			)
		return ExportResult(entry_id=entry_id, exported=exported, changed=True)

	def _entry_flag(self, method: str, entry_id: int, action: str, call: Call) -> tuple[bool, int]:
		"""The `exported` flag of the one entry that a GET of it or a PATCH of its export mark answers with, and the
		status of that answer (`_entry_answer`)."""
		data, status = self._entry_answer(method, entry_id, action, call)
		return data["exported"], status

	def _entry_answer(self, method: str, entry_id: int, action: str, call: Call) -> tuple[dict, int]:
		"""The one entry that a GET of it or a PATCH of its export mark answers with, as decoded JSON that is this
		very entry with a boolean `exported`, and the status of that answer. `action` names the request in the
		detail of a 403, `call` picks its sentence."""
		path = f"timesheets/{entry_id}" if method == "GET" else f"timesheets/{entry_id}/export"
		url, response = self._exchange(method, path)
		if response.status == 404 and _is_kimai_not_found(response):
			raise KimaiError(
				ErrorCode.ENTRY_GONE, status=404, detail=f"time entry {entry_id} does not exist in Kimai"
			)
		if response.status == 403:
			raise KimaiError(
				ErrorCode.PERMISSION_MISSING, status=403, detail=f"Kimai refused {action}", call=call
			)
		self._checked(url, response, call)
		data = self._json(response)
		# Strict on purpose: the flag of another entry, or a flag Kimai would never send, says nothing about this one.
		if not (
			isinstance(data, dict)
			and type(data.get("id")) is int
			and data["id"] == entry_id
			and type(data.get("exported")) is bool
		):
			raise KimaiError(
				ErrorCode.NOT_KIMAI,
				status=response.status,
				detail=f"the answer for time entry {entry_id} is not that entry with a boolean exported",
			)
		return data, response.status

	def customers(self) -> tuple[KimaiCustomerRecord, ...]:
		"""Every customer of Kimai the API user sees, the hidden ones included, in the order of their ids.

		`GET /api/customers` lists only the visible customers unless `visible=3` asks for both
		(src/API/CustomerController.php:83 and 96-99 at 2.74.0). Without `page` and `size` Kimai answers the whole
		list in one answer and without paging headers (src/API/BaseApiController.php:117-122,
		CustomerController.php:106-110), which is what the client asks for: one read cannot lose a customer
		between two pages. An answer that carries a paging header all the same holds a part of the list only and
		raises PAGING_INCONSISTENT. The order by id (CustomerController.php:84-85) keeps the answer the same from
		one read to the next.

		The call needs the API permission and no other (CustomerController.php:39-40 and 82); a user who may not
		see all data gets the customers without a team and those of the user's own teams
		(src/Repository/CustomerRepository.php:95-123). A list that is no array, or one row of it that cannot be
		read, raises NOT_KIMAI for the whole list (records.parse_customer_records)."""
		return self._whole_list("customers", [], Call.CUSTOMERS, parse_customer_records)

	def _whole_list[Records](
		self, path: str, query: list[tuple[str, str]], call: Call, parse: Callable[[object], Records]
	) -> Records:
		"""The whole list of a kind of master data in one request: the hidden records included, in the order of
		the ids, with the parameters of the kind before them. An answer with a paging header is a part of the list
		and is refused; one that `parse` cannot read is no list of Kimai."""
		response = self._send(
			"GET", path, query=[*query, ("visible", "3"), ("orderBy", "id"), ("order", "ASC")], call=call
		)
		paged = sorted(name for name in _PAGING_HEADERS if name in response.headers)
		if paged:
			raise KimaiError(
				ErrorCode.PAGING_INCONSISTENT,
				status=response.status,
				detail=f"the whole list of /api/{path} was asked for, the answer carries {', '.join(paged)}",
			)
		try:
			return parse(self._json(response))
		except KimaiMasterDataError as error:
			raise KimaiError(
				ErrorCode.NOT_KIMAI, status=response.status, detail=self._mask(str(error))
			) from None

	def create_customer(self, name: str, visible: bool) -> KimaiCustomerRecord:
		"""Creates a customer in Kimai with this name, shown or hidden, and answers it as Kimai stored it.

		`POST /api/customers` needs create_customer (src/API/CustomerController.php:136-141 at 2.74.0). The name and
		`visible` are all the app sends: Kimai builds the new customer with its own number, country, language,
		currency and time zone before it reads the request (CustomerController.php:143,
		src/Customer/CustomerService.php:55-62), and it reads the request without clearing what the request does
		not name (CustomerController.php:150), so the name alone makes a valid customer, as Kimai's own test of
		the call shows (tests/API/CustomerControllerTest.php:490-510, testPostActionWithLeastFields). A name Kimai
		refuses, shorter than 2 or longer than 150 characters or with one of `<`, `>`, `"`, `=`
		(src/Entity/Customer.php:49-51), is answered with 400 and raises RECORD_REFUSED with the reasons Kimai
		gave; nothing is created.

		The answer must be a customer with an id (records.parse_customer_record), otherwise NOT_KIMAI. Kimai has
		no call that creates a customer only when no other one has its name; a caller that must not create a second
		one reads `customers` first."""
		response = self._send("POST", "customers", _master_body(name, visible), call=Call.CREATE_CUSTOMER)
		return self._record(response, parse_customer_record)

	def update_customer(self, customer_id: int, name: str, visible: bool) -> KimaiCustomerRecord:
		"""Gives the customer `customer_id` of Kimai this name and shows or hides it, and answers it as Kimai
		stored it.

		`PATCH /api/customers/{id}` needs `edit` on the customer, which edit_customer grants
		(src/API/CustomerController.php:164-168, src/Voter/CustomerVoter.php:75-102 at 2.74.0). Kimai changes only
		the fields the request names (CustomerController.php:179), so the number, the country, the currency, the
		time zone and everything else a person keeps in Kimai stay as they are. An id Kimai has no customer for is
		answered with 404 and raises with that status; an answer that is not this very customer raises
		NOT_KIMAI."""
		_check_record_id(customer_id, "customer")
		response = self._send(
			"PATCH",
			f"customers/{customer_id}",
			_master_body(name, visible),
			call=Call.UPDATE_CUSTOMER,
		)
		return self._record(response, parse_customer_record, customer_id)

	def set_customer_visible(self, customer_id: int, visible: bool) -> KimaiCustomerRecord:
		"""Shows or hides the customer `customer_id` of Kimai, changes nothing else of it and answers it as Kimai
		stored it: the same `PATCH /api/customers/{id}` as `update_customer`, with the same permission, naming
		`visible` alone, so the name stays what Kimai holds (src/API/CustomerController.php:179 at 2.74.0)."""
		return self._set_visible(
			"customers", customer_id, visible, Call.UPDATE_CUSTOMER, parse_customer_record
		)

	def set_project_visible(self, project_id: int, visible: bool) -> KimaiProjectRecord:
		"""Shows or hides the project `project_id` of Kimai, changes nothing else of it and answers it as Kimai
		stored it: the `PATCH /api/projects/{id}` of `update_project` naming `visible` alone, so the name and the
		customer stay what Kimai holds (src/API/ProjectController.php:245 at 2.74.0)."""
		return self._set_visible("projects", project_id, visible, Call.UPDATE_PROJECT, parse_project_record)

	def set_activity_visible(self, activity_id: int, visible: bool) -> KimaiActivityRecord:
		"""Shows or hides the activity `activity_id` of Kimai, changes nothing else of it and answers it as Kimai
		stored it: the `PATCH /api/activities/{id}` of `update_activity` naming `visible` alone
		(src/API/ActivityController.php:194 at 2.74.0)."""
		return self._set_visible(
			"activities", activity_id, visible, Call.UPDATE_ACTIVITY, parse_activity_record
		)

	def _set_visible[Record](
		self, path: str, record_id: int, visible: bool, call: Call, parse: Callable[[object], Record]
	) -> Record:
		"""One PATCH that names `visible` alone. An id Kimai has no record for is answered with 404 and raises
		with that status; an answer that is not this very record raises NOT_KIMAI."""
		_check_record_id(record_id, "record")
		if type(visible) is not bool:
			raise ValueError("visible must be True or False")
		response = self._send(
			"PATCH", f"{path}/{record_id}", json.dumps({"visible": visible}).encode(), call=call
		)
		return self._record(response, parse, record_id)

	def rename_customer(self, customer_id: int, name: str) -> KimaiCustomerRecord:
		"""Gives the customer `customer_id` of Kimai this name, changes nothing else of it and answers it as Kimai
		stored it: the `PATCH /api/customers/{id}` of `update_customer` naming the name alone, so Kimai shows or
		hides the customer as before (src/API/CustomerController.php:179 at 2.74.0)."""
		response = self._rename("customers", customer_id, name, Call.UPDATE_CUSTOMER)
		return self._record(response, parse_customer_record, customer_id)

	def rename_project(self, project_id: int, name: str, customer: int) -> KimaiProjectRecord:
		"""Gives the project `project_id` of Kimai this name and this customer, changes nothing else of it and
		answers it as Kimai stored it: the `PATCH /api/projects/{id}` of `update_project` without `visible`
		(src/API/ProjectController.php:245 at 2.74.0). The answer must be this project under this customer."""
		_check_record_id(customer, "customer")
		response = self._rename("projects", project_id, name, Call.UPDATE_PROJECT, customer)
		return self._project(response, customer, project_id)

	def rename_activity(self, activity_id: int, name: str) -> KimaiActivityRecord:
		"""Gives the activity `activity_id` of Kimai this name, changes nothing else of it and answers it as Kimai
		stored it: the `PATCH /api/activities/{id}` of `update_activity` naming the name alone
		(src/API/ActivityController.php:194 at 2.74.0)."""
		response = self._rename("activities", activity_id, name, Call.UPDATE_ACTIVITY)
		return self._record(response, parse_activity_record, activity_id)

	def _rename(
		self, path: str, record_id: int, name: str, call: Call, customer: int | None = None
	) -> Response:
		"""One PATCH that names the name, and for a project its customer, and never `visible`. A name that is no
		text or blank is refused before any request, as for a create."""
		_check_record_id(record_id, "record")
		if not isinstance(name, str) or not name.strip():
			raise ValueError("name must be a text that is not blank")
		sent: dict = {"name": name}
		if customer is not None:
			sent["customer"] = customer
		return self._send("PATCH", f"{path}/{record_id}", json.dumps(sent).encode(), call=call)

	def projects(self) -> tuple[KimaiProjectRecord, ...]:
		"""Every project of Kimai the API user sees, the hidden ones and those of a hidden customer included, in
		the order of their ids.

		`GET /api/projects` leaves out a project that has not started or has ended unless `ignoreDates=1` is sent
		(src/API/ProjectController.php:106 and 143-166 at 2.74.0), and it lists a project only while its customer
		is visible unless `visible=3` asks for both, which drops the two conditions together
		(ProjectController.php:103 and 133-136, src/Repository/ProjectRepository.php:244-257). Without `page` and
		`size` the whole list comes in one answer (ProjectController.php:173-177), as for the customers, and the
		call needs the API permission and no other (ProjectController.php:41-42 and 100).

		Every row names its customer by its id (records.parse_project_record). A list that is no array, or one row
		of it that cannot be read, raises NOT_KIMAI for the whole list."""
		return self._whole_list("projects", [("ignoreDates", "1")], Call.PROJECTS, parse_project_records)

	def create_project(self, name: str, visible: bool, customer: int) -> KimaiProjectRecord:
		"""Creates a project in Kimai with this name under the customer with the Kimai id `customer`, shown or
		hidden, and answers it as Kimai stored it.

		`POST /api/projects` needs create_project (src/API/ProjectController.php:198-203 at 2.74.0). The name, the
		customer and `visible` are all the app sends; Kimai gives the project its number itself
		(src/Project/ProjectService.php:51-54) and lets it use the global activities
		(src/Entity/Project.php:183). A project needs a customer (Project.php:55-61), and the form takes only a
		visible customer for a new project (src/Form/ProjectEditForm.php:41-48 and 113-116,
		src/Repository/CustomerRepository.php:147-156): a customer Kimai does not know, or a hidden one, is
		answered with 400 and raises RECORD_REFUSED, and nothing is created.

		The answer must be a project with an id under this very customer, otherwise NOT_KIMAI. Kimai has no call
		that creates a project only when no other one has its name; a caller that must not create a second one
		reads `projects` first."""
		_check_record_id(customer, "customer")
		response = self._send(
			"POST", "projects", _master_body(name, visible, customer), call=Call.CREATE_PROJECT
		)
		return self._project(response, customer)

	def update_project(self, project_id: int, name: str, visible: bool, customer: int) -> KimaiProjectRecord:
		"""Gives the project `project_id` of Kimai this name and this customer and shows or hides it, and answers
		it as Kimai stored it.

		`PATCH /api/projects/{id}` needs `edit` on the project, which edit_project grants
		(src/API/ProjectController.php:228-232, src/Voter/ProjectVoter.php:74-123 at 2.74.0). Kimai changes only
		the fields the request names (ProjectController.php:245), so the number, the dates, the budget and
		everything else a person keeps in Kimai stay as they are. An id Kimai has no project for is answered with
		404 and raises with that status; an answer that is not this very project under this customer raises
		NOT_KIMAI."""
		_check_record_id(project_id, "project")
		_check_record_id(customer, "customer")
		response = self._send(
			"PATCH",
			f"projects/{project_id}",
			_master_body(name, visible, customer),
			call=Call.UPDATE_PROJECT,
		)
		return self._project(response, customer, project_id)

	def change_project_fields(self, project_id: int, fields: Mapping[str, object]) -> KimaiProjectRecord:
		"""Gives the project `project_id` of Kimai the values of `fields`, changes nothing else of it and answers it as
		Kimai stored it: the `PATCH /api/projects/{id}` of `update_project` without the name, the customer and `visible`
		(src/API/ProjectController.php:228-256 at 2.78.0).

		The names are those of Kimai: `start`, `end` and `orderDate` take a date, `number` and `orderNumber` a text,
		and None clears each of them; `timeBudget` takes seconds in whole minutes, 0 for none; `budgetType` takes
		"month", or None for the whole project. No field at all, another name or another value raises ValueError before
		any request.

		Kimai takes all of the fields or none. A refusal raises RECORD_REFUSED, whose `fields` are those Kimai's answer
		names. A token whose user lacks `time` on the project is refused every request that names `timeBudget`, and
		Kimai does not say which field it was; a record says so before (KimaiProjectRecord.budget_named)."""
		_check_record_id(project_id, "project")
		if not fields or not set(fields) <= set(_PROJECT_FIELDS):
			raise ValueError(f"fields must name one or more of {', '.join(_PROJECT_FIELDS)}")
		sent = {name: _PROJECT_FIELDS[name](value) for name, value in fields.items()}
		response = self._send(
			"PATCH", f"projects/{project_id}", json.dumps(sent).encode(), call=Call.UPDATE_PROJECT
		)
		return self._record(response, parse_project_record, project_id)

	def _project(
		self, response: Response, customer: int, project_id: int | None = None
	) -> KimaiProjectRecord:
		"""The project a create or a change answers with, which must belong to the customer that was sent."""
		record = self._record(response, parse_project_record, project_id)
		if record.customer != customer:
			raise KimaiError(
				ErrorCode.NOT_KIMAI,
				status=response.status,
				detail=f"customer {customer} was sent, the answer is project {record.id} of customer {record.customer}",
			)
		return record

	def activities(self) -> tuple[KimaiActivityRecord, ...]:
		"""Every global activity of Kimai the API user sees, the hidden ones included, in the order of their ids.
		A global activity belongs to no project and serves them all; the activities of single projects are not
		asked for, since an Activity Type of ERPNext belongs to no project either.

		`GET /api/activities` with `globals=1` lists the activities without a project alone
		(src/API/ActivityController.php:84 and 96-99, src/Repository/ActivityRepository.php:307-308 at 2.74.0), and
		with `visible=3` the hidden ones among them (ActivityController.php:83 and 115-118,
		ActivityRepository.php:284). Without `page` and `size` the whole list comes in one answer
		(ActivityController.php:125-129), as for the customers, and the call needs the API permission and no other
		(ActivityController.php:38-39 and 80).

		Every row says which project it belongs to (records.parse_activity_record), so a caller sees an activity of
		a project that an answer holds all the same; the client hands the rows on as Kimai sent them. A list that
		is no array, or one row of it that cannot be read, raises NOT_KIMAI for the whole list."""
		return self._whole_list("activities", [("globals", "1")], Call.ACTIVITIES, parse_activity_records)

	def create_activity(self, name: str, visible: bool) -> KimaiActivityRecord:
		"""Creates a global activity in Kimai with this name, shown or hidden, and answers it as Kimai stored it.

		`POST /api/activities` needs create_activity (src/API/ActivityController.php:151-156 at 2.74.0). The name
		and `visible` are all the app sends. The project of an activity may be empty
		(src/Entity/Activity.php:53-58, the field is not required in src/Form/ActivityEditForm.php:74-88), and a
		request that does not name it leaves it empty, as Kimai reads the request without clearing what it does not
		name (ActivityController.php:165): the activity is a global one. Kimai gives it its number itself
		(src/Activity/ActivityService.php:50-53).

		The answer must be an activity with an id that belongs to no project, otherwise NOT_KIMAI: an activity
		Kimai tied to a project is not what was asked for. Kimai has no call that creates an activity only when no
		other one has its name; a caller that must not create a second one reads `activities` first."""
		response = self._send("POST", "activities", _master_body(name, visible), call=Call.CREATE_ACTIVITY)
		created = self._record(response, parse_activity_record)
		if created.project is not None:
			raise KimaiError(
				ErrorCode.NOT_KIMAI,
				status=response.status,
				detail=f"a global activity was asked for, the answer is activity {created.id} of project {created.project}",
			)
		return created

	def update_activity(self, activity_id: int, name: str, visible: bool) -> KimaiActivityRecord:
		"""Gives the activity `activity_id` of Kimai this name and shows or hides it, and answers it as Kimai
		stored it.

		`PATCH /api/activities/{id}` needs `edit` on the activity, which edit_activity grants
		(src/API/ActivityController.php:179-183, src/Voter/ActivityVoter.php:72-136 at 2.74.0). Kimai changes only
		the fields the request names (ActivityController.php:194), so the project of the activity, its number and
		everything else a person keeps in Kimai stay as they are. An id Kimai has no activity for is answered with
		404 and raises with that status; an answer that is not this very activity raises NOT_KIMAI."""
		_check_record_id(activity_id, "activity")
		response = self._send(
			"PATCH",
			f"activities/{activity_id}",
			_master_body(name, visible),
			call=Call.UPDATE_ACTIVITY,
		)
		return self._record(response, parse_activity_record, activity_id)

	def _record[Record](
		self, response: Response, parse: Callable[[object], Record], record_id: int | None = None
	) -> Record:
		"""The record a create or a change answers with; with `record_id`, that very record."""
		try:
			record = parse(self._json(response))
		except KimaiMasterDataError as error:
			raise KimaiError(
				ErrorCode.NOT_KIMAI, status=response.status, detail=self._mask(str(error))
			) from None
		if record_id is not None and record.id != record_id:
			raise KimaiError(
				ErrorCode.NOT_KIMAI,
				status=response.status,
				detail=f"the answer for record {record_id} is about record {record.id}",
			)
		return record

	def _send(
		self,
		method: str,
		path: str,
		body: bytes | None = None,
		*,
		query: Mapping[str, str] | Sequence[tuple[str, str]] | None = None,
		call: Call | None = None,
	) -> Response:
		"""One request to `<base>/api/<path>?<query>`; returns a 2xx answer, raises `KimaiError` for everything else.

		Every name and value of the query is percent-encoded, a space as %20 and a slash or colon too, so no value
		can end the query early or add a parameter of its own. `call` names the call in a PERMISSION_MISSING."""
		url, response = self._exchange(method, path, body, query=query)
		return self._checked(url, response, call)

	def _exchange(
		self,
		method: str,
		path: str,
		body: bytes | None = None,
		*,
		query: Mapping[str, str] | Sequence[tuple[str, str]] | None = None,
	) -> tuple[str, Response]:
		"""The URL and the answer of one request, whatever its status; only a failed transport raises.

		Kept apart from `_send` for the calls on one entry, which read a 403 or 404 differently."""
		url = f"{self.base_url}/api/{path}"
		if query:
			url += "?" + urllib.parse.urlencode(query, quote_via=urllib.parse.quote)
		headers = {
			"Authorization": f"Bearer {self._token}",
			"Accept": "application/json",
			"User-Agent": f"Stempelwerk/{__version__}",
		}
		if body is not None:
			# Every body the client sends is JSON, and Kimai reads a body by the type the request names.
			headers["Content-Type"] = "application/json"
		request = Request(method=method, url=url, headers=headers, body=body)
		try:
			response = self.transport(request)
		except TransportError as error:
			# from None: the original exception stays out of a logged traceback, whatever text it carries.
			raise KimaiError(error.code, detail=self._mask(error.detail)) from None
		return url, response

	def _checked(self, url: str, response: Response, call: Call | None = None) -> Response:
		"""The answer when it is a 2xx, otherwise the `KimaiError` its status stands for."""
		status = response.status
		if 200 <= status < 300:
			return response
		if status == 400 and call in WRITES:
			raise KimaiError(
				ErrorCode.RECORD_REFUSED,
				status=status,
				# Masked before it is cut, so no cut can leave a part of the token behind.
				detail=self._mask(_form_errors(response))[:MAX_REFUSAL_DETAIL],
				call=call,
				fields=tuple(self._mask(name) for name, _ in _field_errors(_errors(response))),
			)
		raise KimaiError(
			_status_code(status), status=status, detail=self._mask(_location(url, response)), call=call
		)

	def _json(self, response: Response) -> object:
		try:
			return json.loads(response.body)
		except ValueError:
			# UnicodeDecodeError is a ValueError too.
			raise KimaiError(
				ErrorCode.NOT_KIMAI, status=response.status, detail="answer is not JSON"
			) from None

	def _mask(self, text: str) -> str:
		return text.replace(self._token, MASK)


def _form_errors(response: Response) -> str:
	"""The reasons Kimai gives for a form it refused, as one text, or an empty one when the answer holds none.

	The 400 of an invalid form carries `errors.errors`, the errors of the form itself, and `errors.children`, one
	entry per field with the errors of that field (tests/API/APIControllerBaseTestCase.php:286-305 at Kimai 2.74.0,
	assertApiCallValidationError). Each reason is a text of Kimai, in the language of the API user; it is passed on
	with the name of its field before it; the caller cuts it to MAX_REFUSAL_DETAIL. Whatever is not of that shape
	is left out: the code of the error says that Kimai refused the record either way."""
	errors = _errors(response)
	reasons = _texts(errors.get("errors"))
	for name, texts in _field_errors(errors):
		reasons.extend(f"{name}: {reason}" for reason in texts)
	return " ".join(reasons)


def _errors(response: Response) -> dict:
	"""The object `errors` of the answer to a refused form, empty when the answer has none."""
	try:
		answer = json.loads(response.body)
	except ValueError:
		return {}
	errors = answer.get("errors") if isinstance(answer, dict) else None
	return errors if isinstance(errors, dict) else {}


def _field_errors(errors: dict) -> list[tuple[str, list[str]]]:
	"""Each field that failed, with its reasons, in the order of the answer."""
	children = errors.get("children")
	if not isinstance(children, dict):
		return []
	found = [
		(name, _texts(child.get("errors"))) for name, child in children.items() if isinstance(child, dict)
	]
	return [(name, texts) for name, texts in found if texts]


def _texts(value: object) -> list[str]:
	"""The texts of a list of an answer; anything else in it, and anything that is no list, gives none."""
	if not isinstance(value, list):
		return []
	return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def _status_code(status: int) -> ErrorCode:
	if 300 <= status < 400:
		return ErrorCode.REDIRECTED
	if status in _STATUS_CODES:
		return _STATUS_CODES[status]
	if 500 <= status < 600:
		return ErrorCode.SERVER_ERROR
	return ErrorCode.UNEXPECTED_STATUS


# Kimai 2.74.0: 401 for a token it does not know (Symfony's AccessTokenAuthenticator), 403 when the role lacks the
# permission the call checks (PERMISSION_MESSAGES names each), 404 for a path it has no route for (FOS REST
# exception map).
_STATUS_CODES = {
	401: ErrorCode.TOKEN_REFUSED,
	403: ErrorCode.PERMISSION_MISSING,
	404: ErrorCode.NOT_FOUND,
}


# Set on every paged answer by src/API/ViewHandler.php of Kimai 2.74.0.
_PAGING_HEADERS = ("x-page", "x-total-count", "x-total-pages", "x-per-page")


def _page(requested: int, size: int, response: Response, entries: list) -> TimesheetPage:
	"""The page with its headers checked against the request, against each other and against the entries."""

	def refuse(reason: str) -> KimaiError:
		return KimaiError(
			ErrorCode.PAGING_INCONSISTENT, status=response.status, detail=f"page {requested}: {reason}"
		)

	facts = {}
	for name in _PAGING_HEADERS:
		value = response.headers.get(name)
		# isascii: str.isdigit also accepts digits like "²", which int() refuses.
		if value is None or not (value.isascii() and value.isdigit()):
			raise refuse(f"header {name} is missing or no whole number: {value!r}")
		facts[name] = int(value)
	number, total_count, total_pages, per_page = (facts[name] for name in _PAGING_HEADERS)
	# Checked first: the page size divides below and must be the one asked for, which is at least 1.
	if per_page != size:
		raise refuse(f"X-Per-Page {per_page}, asked for {size}")
	if number != requested:
		raise refuse(f"X-Page {number}")
	# Pagerfanta reports at least one page, also for an empty result.
	if total_pages != max(1, -(-total_count // per_page)):
		raise refuse(f"X-Total-Pages {total_pages} does not fit X-Total-Count {total_count}")
	if number > total_pages:
		raise refuse(f"past the last page {total_pages}")
	expected = per_page if number < total_pages else total_count - (number - 1) * per_page
	if len(entries) != expected:
		raise refuse(f"{len(entries)} entries, the headers promise {expected}")
	return TimesheetPage(
		number=number, total_pages=total_pages, total_count=total_count, per_page=per_page, entries=entries
	)


def _location(url: str, response: Response) -> str:
	"""Where a redirect points, so the log names the address that should have been entered instead."""
	location = response.headers.get("location", "")
	return urllib.parse.urljoin(url, location) if location else ""
