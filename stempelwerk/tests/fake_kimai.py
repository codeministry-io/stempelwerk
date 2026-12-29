"""An in-memory Kimai 2.74.0 for the tests: plugged into `KimaiClient` as its transport, it never opens a socket.

Every test that talks to Kimai uses this one fake instead of inventing its own answers, so that what the fake says
Kimai does is written down once and checked once (test_fake_kimai.py). No Frappe import: the tests with a bench and
those without share it.

One `FakeKimai` is one instance at one address. `FakeKimaiNetwork` puts several behind one transport, for the tests
with more than one connection, and records which address was asked with which token.

Each behaviour names the Kimai source it follows, at tag 2.74.0 of kimai/kimai. Paths are relative to that tree; line
numbers are those of the tag, and where a comment names 2.78.0, those of that one: the period, the hours and the
numbers of a project were read there, and Kimai 2.74.0 treats them alike (docs/kimai.md). Where the source could not be checked, the comment says "not verified" instead of
pretending.

All data is invented: names, descriptions and addresses under example.com.
"""

import http
import itertools
import json
import math
import re
import urllib.parse
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, timezone, tzinfo

from stempelwerk.kimai.client import (
	ErrorCode,
	KimaiClient,
	Request,
	Response,
	TransportError,
	normalise_base_url,
)

BASE_URL = "https://kimai.example.com"
# Invented; long and distinctive enough that a leak shows up in a plain substring check.
TOKEN = "invented-fake-kimai-token-3b8e51c0f7a2"

VERSION = {"version": "2.74.0", "versionId": 27400, "copyright": "Kimai 2.74.0 by Example Author."}

# The permissions of the role of the API user. The default is what Stempelwerk needs: API access
# (src/Voter/ApiVoter.php, voteOnAttribute: an api-token login needs api_access), reading every entry
# (src/API/TimesheetController.php:111 and 141, src/Voter/TimesheetVoter.php:142-163 for one entry), setting the
# export mark on own and other entries (TimesheetVoter.php:146, `edit_export` + `_own_timesheet`/`_other_timesheet`)
# and taking it back (TimesheetController.php:556, edit_exported_timesheet).
DEFAULT_PERMISSIONS = frozenset(
	{
		"api_access",
		"view_own_timesheet",
		"view_other_timesheet",
		"edit_export_own_timesheet",
		"edit_export_other_timesheet",
		"edit_exported_timesheet",
	}
)

# What the master data sync needs on top: creating and changing customers, projects and activities. Creating is the
# plain permission `create_customer`, `create_project` or `create_activity` (src/API/CustomerController.php:139,
# ProjectController.php:201, ActivityController.php:154); changing is the voter attribute `edit` on the record
# (CustomerController.php:164, ProjectController.php:228, ActivityController.php:179), which the voters grant with
# `edit_customer`, `edit_project` or `edit_activity` (src/Voter/CustomerVoter.php:75, ProjectVoter.php:74,
# ActivityVoter.php:72). The permissions to delete are in neither set: the app never deletes. `time_project`, which
# shows and changes the hours of a project (ProjectVoter.php:74), is in neither set as well: a test grants it.
SYNC_PERMISSIONS = frozenset(
	{
		"create_customer",
		"edit_customer",
		"create_project",
		"edit_project",
		"create_activity",
		"edit_activity",
	}
)

PLUS_ONE = timezone(timedelta(hours=1))

# src/API/BaseApiController.php:23 (MAX_PAGE_SIZE); the default of 50 is BaseQuery::DEFAULT_PAGESIZE, named in the
# size parameter of TimesheetController.php:123 and used for a size below 1 by BaseApiController.php:87-89.
MAX_PAGE_SIZE = 500
DEFAULT_PAGE_SIZE = 50

# config/packages/jms_serializer.yaml:4, default_format 'Y-m-d\TH:i:sO': whole seconds, offset without a colon.
_KIMAI_DATETIME = "%Y-%m-%dT%H:%M:%S%z"
# The query format of begin, end and modified_after (TimesheetController.php:127-128 and 134, Constraints\DateTime
# with 'Y-m-d\TH:i:s').
_QUERY_DATETIME = "%Y-%m-%dT%H:%M:%S"

_DATETIME_REQUIREMENT = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"

# The requirements of GET /api/timesheets (TimesheetController.php:114-134). Every one is strict, so a value outside
# its requirement is answered with 400 and without paging headers (tests/API/APIControllerBaseTestCase.php:107-113,
# assertInvalidPaginationIsRejected). FOS REST anchors each requirement at both ends, hence fullmatch below.
_REQUIREMENTS = {
	"user": r"\d+|all",
	"page": r"\d+",
	"size": r"\d+",
	"orderBy": r"id|begin|end|rate",
	"order": r"ASC|DESC",
	"begin": _DATETIME_REQUIREMENT,
	"end": _DATETIME_REQUIREMENT,
	"exported": r"0|1",
	"active": r"0|1",
	"billable": r"0|1",
	"full": r"0|1|true|false",
	"modified_after": _DATETIME_REQUIREMENT,
}

# Distinct ranges per kind: Kimai's tables overlap in ids, but here a project id passed where an activity id belongs
# fails loudly instead of matching by accident.
_FIRST_ID = {"user": 1, "customer": 100, "project": 200, "activity": 300, "entry": 1000}

_COMPUTED = object()

# The three kinds of master data: the path of each below /api and the word its permissions end with.
_MASTER_DATA = {"customers": "customer", "projects": "project", "activities": "activity"}

# The name of a customer, a project and an activity: 2 to 150 characters (Assert\Length(min: 2, max: 150),
# src/Entity/Customer.php:51, Project.php:68, Activity.php:65) without the characters of
# src/Validator/Constraints/NoSpecialCharacters.php:24-29 (Customer.php:49, Project.php:66, Activity.php:63).
NAME_MIN = 2
NAME_MAX = 150
FORBIDDEN_IN_A_NAME = ("<", ">", '"', "=")

# The values a yes/no field of a form reads as "no" (src/Form/Type/YesNoType.php:26); anything else is "yes".
_FALSE_VALUES = (None, 0, False, "false", "", "0")

# The fields of the edit forms the fake knows (src/Form/CustomerEditForm.php:49-66, ProjectEditForm.php:65-83 and
# 113-116, ActivityEditForm.php:52-88, and the fields every form shares, src/Form/EntityFormTrait.php:24-66 with
# the colour of ColorTrait). Of these it reads the name, the parent and `visible`; the others are accepted and
# ignored. The forms have many more fields; one of those in a request makes the fake fail loudly, as it cannot say
# what Kimai would answer. `customer` and `project` belong to the form of a project and of an activity only: in
# another form they are an extra field, which a Symfony form refuses.
_COMMON_FIELDS = frozenset({"name", "number", "comment", "color", "visible", "billable"})
_PARENT_FIELDS = {"customer": None, "project": "customer", "activity": "project"}

# The fields of a project the app sends beside those, a day, a number, the hours and the type of the budget
# (src/Form/ProjectEditForm.php:73-105 and src/Form/EntityFormTrait.php:44-55 at 2.78.0). The last two are part of the
# form only for a user who may see them (`_project_fields`).
_DAY_FIELDS = {"start": "start", "end": "end", "orderDate": "order_date"}
_NUMBER_FIELDS = {"number": ("number", 10), "orderNumber": ("order_number", 50)}
_BUDGET_FIELDS = ("timeBudget", "budgetType")
# src/Entity/BudgetTrait.php:38 at 2.78.0, in seconds.
TIME_BUDGET_MAX = 2145600000

# The requirements of the three lists (CustomerController.php:83-89, ProjectController.php:101-112,
# ActivityController.php:81-89), all strict. Only the parameters named here are modelled; another one makes the fake
# fail loudly instead of answering with a list Kimai would not give.
_LIST_REQUIREMENTS = {
	"visible": r"1|2|3",
	"order": r"ASC|DESC",
	"orderBy": r"id|name",
	"page": r"\d+",
	"size": r"\d+",
}
_LIST_FLAGS = {
	"customers": {"full": r"0|1"},
	"projects": {"ignoreDates": r"1"},
	# `globals` asks for the activities without a project alone (ActivityController.php:84).
	"activities": {"globals": r"0|1|true|false"},
}


@dataclass
class User:
	id: int
	username: str
	alias: str | None


@dataclass
class Customer:
	id: int
	name: str
	number: str | None
	visible: bool = True


@dataclass
class Project:
	id: int
	name: str
	number: str | None
	customer: int
	visible: bool = True
	# The first second of the first day, the last second of the last one and the first second of the day of the order
	# (src/Form/Type/DatePickerType.php:33-57 at 2.78.0), each as an instant. Kimai shows all three as days of `zone`,
	# the zone of the date that was set last (src/Entity/Project.php:283-365).
	start: datetime | None = None
	end: datetime | None = None
	order_date: datetime | None = None
	zone: tzinfo = UTC
	order_number: str | None = None
	# In seconds, and None or "month" (src/Entity/BudgetTrait.php:37-55).
	time_budget: int = 0
	budget_type: str | None = None
	budget: float = 0.0


@dataclass
class Activity:
	id: int
	name: str
	number: str | None
	# None for a global activity that serves every project.
	project: int | None
	visible: bool = True


@dataclass
class Entry:
	"""A time entry as Kimai stores it. `duration` is the stored duration Kimai reports, which may be rounded."""

	id: int
	user: int
	project: int
	activity: int
	begin: datetime
	end: datetime | None
	break_seconds: int
	duration: int
	description: str
	exported: bool
	billable: bool
	tags: tuple[str, ...]
	modified_at: datetime


@dataclass(frozen=True)
class LoggedRequest:
	"""One request the fake received: method, path and query, never a header, so the token is kept nowhere."""

	method: str
	path: str
	query: tuple[tuple[str, str], ...] = field(default=())

	@property
	def params(self) -> dict[str, str]:
		# The last value of a repeated name wins, as PHP reads a query string.
		return dict(self.query)

	@property
	def route(self) -> str:
		"""The path with every id replaced by `{id}`, so that the requests for different records count as one route."""
		return re.sub(r"/\d+(?=/|$)", "/{id}", self.path)


@dataclass(frozen=True)
class NetworkRequest:
	"""One request sent into a `FakeKimaiNetwork`, whether anything answered at its address or not.

	`base_url` is the address asked, written as `FakeKimai.address` writes it, `path` starts with /api, and `token` is
	the Bearer token that was sent, or None. The token is kept in the clear, as a test asks which token went to which
	address: only invented tokens belong here."""

	base_url: str
	method: str
	path: str
	token: str | None


class FakeKimai:
	"""An in-memory Kimai 2.74.0 serving the routes Stempelwerk calls, for one API user and one token."""

	def __init__(
		self,
		*,
		token: str = TOKEN,
		base_url: str = BASE_URL,
		api_user_zone: tzinfo = PLUS_ONE,
		permissions: frozenset[str] = DEFAULT_PERMISSIONS,
	):
		self.token = token
		self.base_url = base_url
		# begin and end of a list request are wall-clock times in this zone (TimesheetController.php:224-232, the
		# DateTimeFactory of the API user), and so are the dates of a project a request names. A test of the dates of
		# a project may hand in a zone with daylight saving time.
		self.api_user_zone = api_user_zone
		# The setting project.allow_duplicate_number, off as shipped (src/DependencyInjection/Configuration.php:128).
		self.duplicate_numbers = False
		# Kimai gives a new project a number of its own (src/Project/ProjectService.php:51-54). Off in the fake, so
		# that a project a test creates has no number the test did not name.
		self.counts_projects = False
		self.permissions: set[str] = set(permissions)
		# The clock that stamps modifiedAt; tests set it to place a change in time.
		self.now = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
		self.requests: list[LoggedRequest] = []
		self.users: dict[int, User] = {}
		self.customers: dict[int, Customer] = {}
		self.projects: dict[int, Project] = {}
		self.activities: dict[int, Activity] = {}
		self.entries: dict[int, Entry] = {}
		self._next_id = dict(_FIRST_ID)
		self._entries_built = 0
		self._defaults: dict[str, int] = {}
		self._faults: list[TransportError | Response] = []
		self._lies: dict[int, dict[str, str]] = {}
		self._before_page: dict[int, list[Callable[[FakeKimai], None]]] = {}
		self._races = 0
		# Users the voter denies access_user to (src/Voter/UserVoter.php, team rules): naming one in the user
		# parameter of the list answers 403 (TimesheetController.php:153-156).
		self.denied_users: set[int] = set()
		self.api_user = self.add_user("api-reader")

	def __repr__(self) -> str:
		return f"FakeKimai(base_url={self.base_url!r}, entries={len(self.entries)})"

	@property
	def address(self) -> str:
		"""The address this instance answers under, `base_url` in the one spelling every request is compared in."""
		return _canonical(self.base_url)

	# --- builders -------------------------------------------------------------------------------------------------
	#
	# Every instance counts its ids on its own. A builder given an `id` uses that one, so that two instances can hold
	# the same id for different things; the next id it hands out by itself lies above every id used so far, as a
	# database counts.

	def _new_id(self, kind: str, wanted: int | None) -> int:
		if wanted is None:
			wanted = self._next_id[kind]
		elif type(wanted) is not int or wanted < 1:
			raise ValueError(f"the id of a {kind} must be a positive whole number")
		elif wanted in self._stored(kind):
			raise ValueError(f"{kind} {wanted} exists already")
		self._next_id[kind] = max(self._next_id[kind], wanted + 1)
		return wanted

	def _stored(self, kind: str) -> dict:
		if kind == "user":
			return self.users
		return self.entries if kind == "entry" else self._records(kind)

	def add_user(self, username: str, *, alias: str | None = None, id: int | None = None) -> int:
		user = User(self._new_id("user", id), username, alias)
		self.users[user.id] = user
		return user.id

	def add_customer(
		self, name: str, *, number: str | None = None, visible: bool = True, id: int | None = None
	) -> int:
		customer = Customer(self._new_id("customer", id), name, number, visible)
		self.customers[customer.id] = customer
		return customer.id

	def add_project(
		self,
		name: str,
		*,
		customer: int | None = None,
		number: str | None = None,
		visible: bool = True,
		id: int | None = None,
		start: date | None = None,
		end: date | None = None,
		order_number: str | None = None,
		order_date: date | None = None,
		time_budget: int = 0,
		budget_type: str | None = None,
		budget: float = 0.0,
		zone: tzinfo | None = None,
	) -> int:
		"""A project; its days are those of `zone`, the zone of the user who saved it in Kimai, by default that of the
		API user. `time_budget` is in seconds."""
		customer = self._default_customer() if customer is None else self.customers[customer].id
		zone = self.api_user_zone if zone is None else zone
		project = Project(
			self._new_id("project", id),
			name,
			number,
			customer,
			visible,
			start=_first_second(start, zone),
			end=_last_second(end, zone),
			order_date=_first_second(order_date, zone),
			zone=zone,
			order_number=order_number,
			time_budget=time_budget,
			budget_type=budget_type,
			budget=budget,
		)
		self.projects[project.id] = project
		return project.id

	def add_activity(
		self,
		name: str,
		*,
		project: int | None = None,
		number: str | None = None,
		visible: bool = True,
		id: int | None = None,
	) -> int:
		if project is not None:
			project = self.projects[project].id
		activity = Activity(self._new_id("activity", id), name, number, project, visible)
		self.activities[activity.id] = activity
		return activity.id

	def _default(self, kind: str, build: Callable[[], int]) -> int:
		if kind not in self._defaults:
			self._defaults[kind] = build()
		return self._defaults[kind]

	def _default_customer(self) -> int:
		return self._default("customer", lambda: self.add_customer("Example Customer Ltd", number="C-1"))

	def _default_user(self) -> int:
		return self._default("user", lambda: self.add_user("sam.worker", alias="Sam Worker"))

	def _default_project(self) -> int:
		return self._default("project", lambda: self.add_project("Example Project", number="P-1"))

	def _default_activity(self) -> int:
		return self._default("activity", lambda: self.add_activity("Development"))

	def add_entry(
		self,
		*,
		user: int | None = None,
		project: int | None = None,
		activity: int | None = None,
		begin: datetime | None = None,
		minutes: int = 60,
		break_minutes: int = 0,
		running: bool = False,
		reported_duration: object = _COMPUTED,
		description: str = "Invented work on the example project",
		exported: bool = False,
		billable: bool = True,
		tags: tuple[str, ...] = (),
		zone: timezone = PLUS_ONE,
		id: int | None = None,
	) -> int:
		"""A time entry; with no argument a finished, billable, not exported hour of the default user and project.

		A naive `begin` is a wall-clock time in `zone`, the time zone the entry was recorded in; an aware one keeps its
		own offset. `minutes` is the working time, the break comes on top of it. `reported_duration` overrides the
		duration Kimai reports, as after Kimai rounded it."""
		entry_id = self._new_id("entry", id)
		position = self._entries_built
		self._entries_built += 1
		if activity is not None and self.activities[activity].project is not None:
			bound = self.activities[activity].project
			if project is not None and project != bound:
				# Kimai refuses such an entry when it is saved, so the fake does not build one.
				raise ValueError(f"activity {activity} belongs to project {bound}, not to project {project}")
			project = bound
		if begin is None:
			# Two hours apart, so the default order by begin is the order of creation.
			begin = datetime(2026, 11, 2, 8, 0) + timedelta(hours=2 * position)
		if begin.tzinfo is None:
			begin = begin.replace(tzinfo=zone)
		end = (
			None if running else (begin + timedelta(minutes=minutes + break_minutes)).astimezone(begin.tzinfo)
		)
		if reported_duration is _COMPUTED:
			# A running entry keeps the stored default of 0 (src/Entity/Timesheet.php:134).
			reported_duration = 0 if running else minutes * 60
		entry = Entry(
			id=entry_id,
			user=self._default_user() if user is None else self.users[user].id,
			project=self._default_project() if project is None else self.projects[project].id,
			activity=self._default_activity() if activity is None else self.activities[activity].id,
			begin=begin,
			end=end,
			break_seconds=break_minutes * 60,
			duration=reported_duration,
			description=description,
			exported=exported,
			billable=billable,
			tags=tuple(tags),
			modified_at=self.now,
		)
		self.entries[entry.id] = entry
		return entry.id

	def entry(self, entry_id: int) -> Entry:
		return self.entries[entry_id]

	def user(self, user_id: int) -> User:
		return self.users[user_id]

	def customer(self, customer_id: int) -> Customer:
		return self.customers[customer_id]

	def project(self, project_id: int) -> Project:
		return self.projects[project_id]

	def activity(self, activity_id: int) -> Activity:
		return self.activities[activity_id]

	def update_entry(self, entry_id: int, **changes) -> None:
		"""Changes an entry as an edit in Kimai would, stamping modifiedAt with `now`."""
		entry = self.entries[entry_id]
		for name, value in changes.items():
			if name in {"id", "modified_at"} or not hasattr(entry, name):
				raise AttributeError(f"an entry has no changeable field {name!r}")
			setattr(entry, name, value)
		entry.modified_at = self.now

	# --- permissions ----------------------------------------------------------------------------------------------

	def revoke(self, permission: str) -> None:
		"""Takes one permission from the role of the API user; KeyError when it does not hold it."""
		self.permissions.remove(permission)

	def grant(self, permission: str) -> None:
		self.permissions.add(permission)

	def deny_access_to(self, user_id: int) -> None:
		"""The API user may no longer access this user, as a team rule of Kimai would decide."""
		self.denied_users.add(self.users[user_id].id)

	def _may(self, permission: str) -> bool:
		return permission in self.permissions

	def _may_on(self, entry: Entry, attribute: str) -> bool:
		# src/Voter/TimesheetVoter.php:155-163: `<attribute>_own_timesheet` for an entry of the API user, otherwise
		# `<attribute>_other_timesheet`. The team check of line 159 is not modelled: the API user sees every team.
		suffix = "own" if entry.user == self.api_user else "other"
		return self._may(f"{attribute}_{suffix}_timesheet")

	# --- faults ---------------------------------------------------------------------------------------------------

	def fail_next(self, code: ErrorCode = ErrorCode.UNREACHABLE) -> None:
		"""The next request gets no answer at all: the transport raises `TransportError(code)`."""
		self._faults.append(TransportError(code, "fault provoked by the fake Kimai"))

	def answer_next(
		self, status: int, payload: object = _COMPUTED, headers: Mapping[str, str] | None = None
	) -> None:
		"""The next request gets this status; by default with Kimai's error body `{"code", "message"}`."""
		if payload is _COMPUTED:
			payload = {"code": status, "message": http.HTTPStatus(status).phrase}
		self._faults.append(_json(status, payload, headers))

	def lie_on_page(self, page: int, headers: Mapping[str, str]) -> None:
		"""The next answer for this page of GET /api/timesheets carries these paging headers instead of the true ones."""
		self._lies[page] = {name.lower(): value for name, value in headers.items()}

	def before_page(self, page: int, change: Callable[[FakeKimai], None]) -> None:
		"""Runs `change(fake)` once, right before the next request for this page of GET /api/timesheets is answered."""
		self._before_page.setdefault(page, []).append(change)

	def change_before_page(self, page: int, entry_id: int, **changes) -> None:
		"""An entry that someone changes in Kimai between the page before and this one."""
		self.before_page(page, lambda fake: fake.update_entry(entry_id, **changes))

	def race_next_toggle(self) -> None:
		"""Someone else toggles the export mark of the entry right before the next PATCH .../export reaches it."""
		self._races += 1

	# --- what arrived ---------------------------------------------------------------------------------------------

	def counts(self) -> Counter[tuple[str, str]]:
		"""How many requests arrived per method and route, whatever each was answered with: a request the router or a
		voter refused was still sent. A test asks this for the requests that must never be sent, a DELETE among them."""
		return Counter((request.method, request.route) for request in self.requests)

	# --- the transport --------------------------------------------------------------------------------------------

	def transport(self) -> Callable[[Request], Response]:
		return self._handle

	def client(self) -> KimaiClient:
		return KimaiClient(self.base_url, self.token, transport=self.transport())

	def path_of(self, url: str) -> str | None:
		"""The path of `url` below the address of this instance, from /api on, or None when `url` does not reach it:
		another scheme, host or port, or a path outside its prefix."""
		origin, path = _split(url)
		own_origin, prefix = _split(self.address)
		if origin != own_origin or not path.startswith(prefix + "/api/"):
			return None
		return path.removeprefix(prefix)

	def _handle(self, request: Request) -> Response:
		path = self.path_of(request.url)
		if path is None:
			# Another address is another server; for this one it is as if nobody answered.
			raise _nobody_answers()
		query = tuple(
			urllib.parse.parse_qsl(urllib.parse.urlsplit(request.url).query, keep_blank_values=True)
		)
		self.requests.append(LoggedRequest(request.method, path, query))

		if self._faults:
			fault = self._faults.pop(0)
			if isinstance(fault, TransportError):
				raise fault
			return fault

		route = _route(request.method, path)
		if isinstance(route, Response):
			return route
		action, kind, entry_id = route

		denied = self._authenticate(request)
		if denied is not None:
			return denied
		if not self._may("api_access"):
			# TimesheetController.php:49 and src/API/StatusController.php:23, #[IsGranted('API')] on the class.
			return _forbidden()
		if action in _MASTER_ACTIONS:
			return self._master_data(action, kind, entry_id, dict(query), request)
		match action:
			case "version":
				return _json(200, VERSION)
			case "ping":
				return _json(200, {"message": "pong"})
			case "me":
				# src/API/UserController.php:148-155: no permission beyond the API on the class (line 41); the entity
				# groups (line 45) add the role names, which say nothing about what a role may (that mapping lives in
				# the database, src/Security/RolePermissionManager.php:49-71).
				return _json(200, {**self._user_object(self.users[self.api_user]), "roles": ["ROLE_USER"]})
			case "users":
				# UserController.php:83, #[IsGranted('view_user')]; the collection groups (line 47) carry no roles.
				if not self._may("view_user"):
					return _forbidden()
				return _json(
					200, [self._user_object(user) for user in sorted(self.users.values(), key=_by_id)]
				)
			case "list":
				return self._list(dict(query))
			case "get":
				return self._get(entry_id)
			case _:
				return self._export(entry_id)

	def _authenticate(self, request: Request) -> Response | None:
		headers = {name.lower(): value for name, value in request.headers.items()}
		authorization = headers.get("authorization")
		if authorization is None:
			# No credentials: Kimai's own API tests expect this JSON body
			# (tests/API/APIControllerBaseTestCase.php:128-141, assertRequestIsSecured).
			return _json(401, {"message": "Unauthorized", "code": 401})
		if authorization != f"Bearer {self.token}":
			# A token Kimai does not know: the access_token authenticator of the api firewall
			# (config/packages/security.yaml:20-31; Symfony security-http 6.4, AccessTokenAuthenticator) answers with
			# an empty body and the reason in WWW-Authenticate.
			return Response(
				status=401,
				headers={
					"www-authenticate": 'Bearer realm="api",error="invalid_token",error_description="Invalid credentials."'
				},
				body=b"",
			)
		return None

	# --- GET /api/timesheets --------------------------------------------------------------------------------------

	def _list(self, params: dict[str, str]) -> Response:
		# TimesheetController.php:111, either view permission opens the list.
		if not (self._may("view_own_timesheet") or self._may("view_other_timesheet")):
			return _forbidden()
		named = self._named_user(params)
		if named is not None and named in self.denied_users:
			# TimesheetController.php:153-156, "Cannot access user"; reached only with view_other_timesheet.
			return _forbidden()
		for name, requirement in _REQUIREMENTS.items():
			value = params.get(name)
			if value is None:
				continue
			if re.fullmatch(requirement, value) is None:
				return _bad_request()
			if requirement is _DATETIME_REQUIREMENT:
				try:
					datetime.strptime(value, _QUERY_DATETIME)
				except ValueError:
					return _bad_request()

		# src/API/BaseApiController.php:76-95 (prepareQuery): size below 1 means the default, above 500 means 500.
		page = int(params.get("page", "1"))
		size = int(params.get("size", str(DEFAULT_PAGE_SIZE)))
		if size < 1:
			size = DEFAULT_PAGE_SIZE
		size = min(size, MAX_PAGE_SIZE)

		for change in self._before_page.pop(page, []):
			change(self)

		matching = [entry for entry in self.entries.values() if self._matches(entry, params)]
		matching.sort(
			key=_sort_key(params.get("orderBy", "begin")), reverse=params.get("order", "DESC") == "DESC"
		)

		total = len(matching)
		# Pagerfanta reports at least one page; for an API call it does not normalise a page out of range
		# (src/Utils/Pagination.php:32-34) and Kimai answers 404 (TimesheetController.php:122, "renders a 404 if not
		# found"). Page 0 passes the requirement \d+; that Kimai answers it with 404 too is not verified.
		pages = max(1, math.ceil(total / size))
		if page < 1 or page > pages:
			return _not_found()
		full = params.get("full") in {"1", "true"}  # TimesheetController.php:278-281
		chunk = matching[(page - 1) * size : page * size]
		# src/API/ViewHandler.php:56-64.
		headers = {
			"x-page": str(page),
			"x-total-count": str(total),
			"x-total-pages": str(pages),
			"x-per-page": str(size),
		}
		headers.update(self._lies.pop(page, {}))
		return _json(200, [self._serialise(entry, full=full) for entry in chunk], headers)

	def _matches(self, entry: Entry, params: dict[str, str]) -> bool:
		# Which users: TimesheetController.php:141-166. Without view_other_timesheet the user parameter is ignored and
		# only the API user's own entries are listed, silently; without any user parameter as well.
		if self._may("view_other_timesheet") and params.get("user") == "all":
			users = None
		else:
			named = self._named_user(params)
			users = {self.api_user} if named is None else {named}
		if users is not None and entry.user not in users:
			return False
		# The filters of src/Repository/TimesheetRepository.php, getQueryBuilderForQuery (lines 687-716). begin and end
		# both bound the START of an entry, in the zone of the API user (TimesheetController.php:224-232).
		if "begin" in params and entry.begin < self._user_time(params["begin"]):
			return False
		if "end" in params and entry.begin > self._user_time(params["end"]):
			return False
		if params.get("active") == "1" and entry.end is not None:
			return False
		if params.get("active") == "0" and entry.end is None:
			return False
		if params.get("exported") in {"0", "1"} and entry.exported != (params["exported"] == "1"):
			return False
		if params.get("billable") in {"0", "1"} and entry.billable != (params["billable"] == "1"):
			return False
		# modified_after is read as UTC (TimesheetController.php:269-272) and compared with >= (repository line 715).
		if "modified_after" in params:
			bound = datetime.strptime(params["modified_after"], _QUERY_DATETIME).replace(tzinfo=UTC)
			if entry.modified_at < bound:
				return False
		return True

	def _named_user(self, params: dict[str, str]) -> int | None:
		"""The user a list request filters to by id, or None for the API user's own entries.

		TimesheetController.php:141-166: only with view_other_timesheet is the parameter read, and the id goes through
		`findByIds` (line 153), so an id no user has adds nobody and the list falls back to the API user (line
		163-164) instead of answering empty."""
		user = params.get("user")
		if not self._may("view_other_timesheet") or user is None or not user.isdigit():
			return None
		return int(user) if int(user) in self.users else None

	def _user_time(self, value: str) -> datetime:
		return datetime.strptime(value, _QUERY_DATETIME).replace(tzinfo=self.api_user_zone)

	# --- GET /api/timesheets/{id} and PATCH /api/timesheets/{id}/export -----------------------------------------------

	def _get(self, entry_id: int) -> Response:
		# TimesheetController.php:289-296: the entry is resolved first (404 for an unknown id), then the voter asks for
		# `view` on it; the answer uses GROUPS_ENTITY, ids instead of objects (line 53, Not_Expanded).
		entry = self.entries.get(entry_id)
		if entry is None:
			return _not_found()
		if not self._may_on(entry, "view"):
			return _forbidden()
		return _json(200, self._serialise(entry, full=False))

	def _export(self, entry_id: int) -> Response:
		# TimesheetController.php:550-563: 404 for an unknown id, then `edit_export` on the entry, then taking the mark
		# back needs edit_exported_timesheet (line 556); the mark is toggled, never set to a given value.
		entry = self.entries.get(entry_id)
		if entry is None:
			return _not_found()
		if self._races:
			self._races -= 1
			entry.exported = not entry.exported
			entry.modified_at = self.now
		if not self._may_on(entry, "edit_export"):
			return _forbidden()
		if entry.exported and not self._may("edit_exported_timesheet"):
			return _forbidden()
		entry.exported = not entry.exported
		entry.modified_at = self.now
		return _json(200, self._serialise(entry, full=False))

	# --- customers, projects and activities -----------------------------------------------------------------------

	def _records(self, kind: str) -> dict:
		return {"customer": self.customers, "project": self.projects, "activity": self.activities}[kind]

	def _master_data(
		self, action: str, kind: str, record_id: int | None, params: dict, request: Request
	) -> Response:
		"""The routes of src/API/CustomerController.php, ProjectController.php and ActivityController.php, which are
		built alike. Each class asks for the API first (#[IsGranted('API')], lines 40, 42 and 39), which `_handle`
		has answered by now. The team rules of the voters (CustomerVoter.php:84-102 and its siblings) and of the
		lists (addPermissionCriteria in the repositories) are not modelled: the API user is in no team and sees
		every record."""
		records = self._records(kind)
		if action == "master_list":
			return self._master_list(kind, params)
		if action == "master_create":
			# CustomerController.php:139-141, ProjectController.php:201-203, ActivityController.php:154-156.
			if not self._may(f"create_{kind}"):
				return _forbidden()
			return self._master_save(kind, None, request)
		# The record is resolved before its voter is asked, so an unknown id is 404 whatever the token may
		# (the `Customer $customer` argument of each action; the order is that of the timesheet routes above and
		# not verified for these).
		record = records.get(record_id)
		if record is None:
			return _not_found()
		if action == "master_get":
			# #[IsGranted('view', ...)]: CustomerController.php:125, ProjectController.php:187,
			# ActivityController.php:140; the voters turn it into view_customer and so on.
			if not self._may(f"view_{kind}"):
				return _forbidden()
			return _json(200, self._master_object(kind, record))
		if action == "master_update":
			# #[IsGranted('edit', ...)]: CustomerController.php:164, ProjectController.php:228,
			# ActivityController.php:179.
			if not self._may(f"edit_{kind}"):
				return _forbidden()
			return self._master_save(kind, record, request)
		# #[IsGranted('delete', ...)]: CustomerController.php:196, ProjectController.php:262,
		# ActivityController.php:211; `delete` cannot come from a team (CustomerVoter.php:80-82).
		if not self._may(f"delete_{kind}"):
			return _forbidden()
		self._delete(kind, record.id)
		# 204 without a body (CustomerController.php:204, ProjectController.php:270, ActivityController.php:219).
		return Response(status=204, headers={}, body=b"")

	def _delete(self, kind: str, record_id: int) -> None:
		"""Deletes a record and what the database deletes with it: the projects of a customer
		(src/Entity/Project.php:56, onDelete CASCADE), the activities of a project (Activity.php:54) and the time
		entries of a project or an activity (Timesheet.php:150 and 157). CustomerController.php:193 warns of exactly
		this. Moving the entries to another record first, which Kimai's own pages offer, is not part of the API
		call (CustomerController.php:202, deleteCustomer without a replacement)."""
		del self._records(kind)[record_id]
		if kind == "customer":
			for project in [
				project.id for project in self.projects.values() if project.customer == record_id
			]:
				self._delete("project", project)
		elif kind == "project":
			for activity in [item.id for item in self.activities.values() if item.project == record_id]:
				self._delete("activity", activity)
		for entry in [entry.id for entry in self.entries.values() if getattr(entry, kind, None) == record_id]:
			del self.entries[entry]

	def _master_list(self, kind: str, params: dict[str, str]) -> Response:
		plural = next(path for path, name in _MASTER_DATA.items() if name == kind)
		requirements = {**_LIST_REQUIREMENTS, **_LIST_FLAGS[plural]}
		for name, value in params.items():
			if name not in requirements:
				raise NotImplementedError(
					f"the fake Kimai does not model the parameter {name!r} of GET /api/{plural}"
				)
			if re.fullmatch(requirements[name], value) is None:
				return _bad_request()

		# visible: 1 the visible ones, the default; 2 the hidden ones; 3 both (CustomerController.php:83 and 96-99).
		visibility = int(params.get("visible", "1"))
		matching = [
			record for record in self._records(kind).values() if self._listed(kind, record, visibility)
		]
		if params.get("globals") in ("1", "true"):
			# Only "1" and "true" switch it on (ActivityController.php:96-99); the list then holds the activities
			# without a project and no other (src/Repository/ActivityRepository.php:307-308). The fake applies the
			# filter after the one of `visible`, which gives the same list: a global activity has no project whose
			# visibility could count (ActivityRepository.php:284-305).
			matching = [record for record in matching if record.project is None]
		if kind == "project" and "ignoreDates" not in params:
			# src/API/ProjectController.php:143-166, src/Repository/ProjectRepository.php:294-332 at 2.78.0: a project
			# that has not started or has ended by the day of the API user is left out.
			today = self.now.astimezone(self.api_user_zone).date()
			matching = [
				record
				for record in matching
				if (record.start is None or _day(record.start, record.zone) <= today)
				and (record.end is None or _day(record.end, record.zone) >= today)
			]
		# Ordered by name, ascending, unless asked otherwise (CustomerController.php:84-85 and the defaults of
		# src/Repository/Query/CustomerQuery.php:48-49). That the database compares names without regard to case, and
		# the id as the second key, are assumed, not verified.
		by_id = params.get("orderBy", "name") == "id"
		matching.sort(
			key=lambda record: (record.id,) if by_id else (record.name.casefold(), record.id),
			reverse=params.get("order", "ASC") == "DESC",
		)
		rows = [self._master_object(kind, record) for record in matching]
		# Without page and size the whole list comes back, without paging headers (BaseApiController.php:117-122,
		# CustomerController.php:106-110); with one of them the list is paged like the time entries.
		if "page" not in params and "size" not in params:
			return _json(200, rows)
		page = int(params.get("page", "1"))
		size = int(params.get("size", str(DEFAULT_PAGE_SIZE)))
		if size < 1:
			size = DEFAULT_PAGE_SIZE
		size = min(size, MAX_PAGE_SIZE)
		pages = max(1, math.ceil(len(rows) / size))
		if page < 1 or page > pages:
			return _not_found()
		headers = {
			"x-page": str(page),
			"x-total-count": str(len(rows)),
			"x-total-pages": str(pages),
			"x-per-page": str(size),
		}
		return _json(200, rows[(page - 1) * size : page * size], headers)

	def _listed(self, kind: str, record, visibility: int) -> bool:
		"""Whether a list shows the record. A project is listed as visible or as hidden only while its customer is
		visible (src/Repository/ProjectRepository.php:244-257), an activity of a project only while its project and
		that project's customer are (ActivityRepository.php:284-305); "both" lists everything."""
		if visibility == 3:
			return True
		if record.visible != (visibility == 1):
			return False
		if kind == "project":
			return self.customers[record.customer].visible
		if kind == "activity" and record.project is not None:
			project = self.projects[record.project]
			return project.visible and self.customers[project.customer].visible
		return True

	def _master_save(self, kind: str, record, request: Request) -> Response:
		"""POST and PATCH: the body is submitted to the edit form without clearing what it does not name
		(`$form->submit($request->request->all(), false)`, CustomerController.php:150 and 179), so a PATCH changes
		only the fields it sends, and an invalid form is answered with 400 and its errors (lines 152-154 and
		181-183). The fake checks the fields the sync sends, name, customer, project, visible and those of
		`_project_fields`; the other fields of a form are accepted and ignored."""
		try:
			payload = {} if request.body is None else json.loads(request.body)
		except ValueError:
			payload = None
		if not isinstance(payload, dict):
			# A body that is no JSON object; that Kimai answers it with 400 is not verified.
			return _bad_request()

		new = record is None
		parent_field = _PARENT_FIELDS[kind]
		if kind == "activity" and not new and record.project is None:
			# The form of an existing global activity has no project field (ActivityEditForm.php:74-88).
			parent_field = None
		fields = set(_COMMON_FIELDS) | ({parent_field} if parent_field else set())
		errors: dict[str, list[str]] = {}
		known = set(_MASTER_DATA.values())
		if kind == "project":
			fields |= {*_DAY_FIELDS, *_NUMBER_FIELDS}
			# src/Form/EntityFormTrait.php:28-55 at 2.78.0: what the user may not see is no field of the form, and a
			# request that names it all the same names an extra field.
			known |= set(_BUDGET_FIELDS)
			if self._may("time_project"):
				fields |= set(_BUDGET_FIELDS)
			elif self._may("budget_project"):
				fields.add("budgetType")
		extra = sorted(set(payload) - fields)
		unknown = [name for name in extra if name not in known]
		if unknown:
			raise NotImplementedError(f"the fake Kimai does not model the field {unknown[0]!r} of a {kind}")

		name = record.name if record else None
		if new or "name" in payload:
			name, problem = _checked_name(payload.get("name"))
			if problem:
				errors["name"] = [problem]

		parent = getattr(record, parent_field) if record and parent_field else None
		if parent_field and (new or parent_field in payload):
			parents = self._records(parent_field)
			value = payload.get(parent_field)
			if value in (None, ""):
				# A project needs a customer (Assert\NotNull, src/Entity/Project.php:57); an activity without a
				# project is a global one (Activity.php:54, nullable).
				parent = None
				if kind == "project":
					errors[parent_field] = ["This value should not be null."]
			elif type(value) is int and value in parents:
				parent = value
			elif isinstance(value, str) and value.isdigit() and int(value) in parents:
				parent = int(value)
			else:
				# An id no record has is no choice of the field; the wording of the message is not verified.
				errors[parent_field] = ["The selected choice is invalid."]
			if (
				kind == "project"
				and parent is not None
				and not parents[parent].visible
				and (new or parent != record.customer)
			):
				# The customers a project may choose from are the visible ones, and a hidden one only when the
				# project has it already (src/Form/ProjectEditForm.php:41-48 and 113-116,
				# src/Repository/CustomerRepository.php:147-156).
				errors[parent_field] = ["The selected choice is invalid."]

		values: dict = {}
		if kind == "project":
			values = self._project_fields(record, payload, errors)

		if extra or errors:
			return _invalid_form(sorted(fields), errors, extra)

		visible = record.visible if record else True
		if "visible" in payload:
			visible = payload["visible"] not in _FALSE_VALUES
		if new:
			builder = {
				"customer": self.add_customer,
				"project": self.add_project,
				"activity": self.add_activity,
			}
			arguments = {parent_field: parent} if parent_field else {}
			record = self._records(kind)[builder[kind](name, visible=visible, **arguments)]
		else:
			record.name, record.visible = name, visible
			if parent_field:
				setattr(record, parent_field, parent)
		for attribute, value in values.items():
			setattr(record, attribute, value)
		# Both answer 200 with the record (CustomerController.php:158 and 187, renderEntity with HTTP_OK).
		return _json(200, self._master_object(kind, record, saved=True))

	def _project_fields(self, record: Project | None, payload: dict, errors: dict[str, list[str]]) -> dict:
		"""The attributes of a project that a request changes in its period, its hours and its numbers; what does not
		fit goes to `errors`. All of it was read at Kimai 2.78.0, the wording of the messages of Symfony was not."""
		new = record is None
		values: dict = {}
		if new:
			values["zone"] = self.api_user_zone
			if self.counts_projects:
				# The count of the projects and one, or the next number no project has (ProjectService.php:147-193).
				taken = {project.number for project in self.projects.values()}
				values["number"] = next(
					number
					for number in (f"{count:04}" for count in itertools.count(len(self.projects) + 1))
					if number not in taken
				)
		else:
			# Kimai reads the three dates in the zone of the project before the form changes one of them, and gives
			# them in that zone in the answer (src/Entity/Project.php:283-308).
			for attribute in _DAY_FIELDS.values():
				moment = getattr(record, attribute)
				values[attribute] = None if moment is None else moment.astimezone(record.zone)
		for name, attribute in _DAY_FIELDS.items():
			if name not in payload:
				continue
			day, readable = _submitted_day(payload[name], self.api_user_zone, with_time=not new)
			if not readable:
				errors[name] = ["Please enter a valid date."]
				continue
			moment = (_last_second if name == "end" else _first_second)(day, self.api_user_zone)
			# A date that is the same instant is left alone, the zone with it (PropertyPathAccessor.php:66-70 of
			# Symfony form 6.4.53).
			if moment is not None and moment != values.get(attribute):
				values["zone"] = self.api_user_zone
			if moment is None or moment != values.get(attribute):
				values[attribute] = moment
		start, end = values.get("start"), values.get("end")
		if start is not None and end is not None and start > end:
			# src/Validator/Constraints/ProjectValidator.php:48-54, the message of Constraints/Project.php:21.
			errors.setdefault("end", []).append("End date must not be earlier then start date.")

		for name, (attribute, longest) in _NUMBER_FIELDS.items():
			if name in payload:
				value = "" if payload[name] is None else str(payload[name]).strip()
				values[attribute] = value or None
				if len(value) > longest:
					errors[name] = [f"This value is too long. It should have {longest} characters or less."]
				elif name == "number" and any(character in value for character in FORBIDDEN_IN_A_NAME):
					errors[name] = [f"These characters are not allowed: {' '.join(FORBIDDEN_IN_A_NAME)}"]
		number = values.get("number", None if new else record.number)
		if number is not None and not self.duplicate_numbers:
			# ProjectValidator.php:56-68, asked whether the request names the number or not. The tables compare without
			# regard to case (config/packages/doctrine.yaml:20, utf8mb4_unicode_ci).
			others = (
				other.number for other in self.projects.values() if other is not record and other.number
			)
			if number.casefold() in {other.casefold() for other in others}:
				errors.setdefault("number", []).append(f"The number {number} is already used.")

		if "timeBudget" in payload:
			seconds = _submitted_seconds(payload["timeBudget"])
			if seconds is None or seconds > TIME_BUDGET_MAX:
				errors["timeBudget"] = ["This value is not valid."]
			else:
				values["time_budget"] = seconds
		if "budgetType" in payload:
			if payload["budgetType"] not in (None, "", "month"):
				# src/Form/Type/BudgetType.php:31-33.
				errors["budgetType"] = ["The selected choice is invalid."]
			else:
				values["budget_type"] = payload["budgetType"] or None
		return values

	def _master_object(self, kind: str, record, *, saved: bool = False) -> dict:
		"""A record as the lists and the single routes write it: the Default fields that matter to Stempelwerk, and
		the parent as its id with its name beside it (the virtual properties `customer` and `parentTitle` of
		src/Entity/Project.php:31-32, `project` and `parentTitle` of Activity.php:32-33, in the groups Project and
		Activity that both the collection and the entity carry). What Kimai fills in itself for a new customer,
		number, country, currency and time zone (src/Customer/CustomerService.php:55-63), is left out but for the
		currency of the nested customer below. With `saved` it is the answer to the request that saved the record."""
		data = {
			"id": record.id,
			"name": record.name,
			"number": record.number,
			"comment": None,
			"visible": record.visible,
			"billable": True,
			"color": None,
			"metaFields": [],
			"teams": [],
		}
		if kind == "project":
			data["customer"] = record.customer
			data["parentTitle"] = self.customers[record.customer].name
			data["globalActivities"] = True
			# Days as Y-m-d (src/Entity/Project.php:76-114 at 2.78.0). The answer to a change still holds the dates the
			# request did not name in the zone they were read in; whoever reads the project next gets them in its new one.
			for name, attribute in _DAY_FIELDS.items():
				moment = getattr(record, attribute)
				zone = moment.tzinfo if saved and moment is not None else record.zone
				data[name] = None if moment is None else _day(moment, zone).isoformat()
			data["orderNumber"] = record.order_number
			# src/API/ProjectController.php:60-78 at 2.78.0: left out, not null, for a user who may not
			# see them.
			money, hours = self._may("budget_project"), self._may("time_project")
			if money:
				data["budget"] = record.budget
			if hours:
				data["timeBudget"] = record.time_budget
			if money or hours:
				data["budgetType"] = record.budget_type
		elif kind == "activity":
			data["project"] = record.project
			data["parentTitle"] = None if record.project is None else self.projects[record.project].name
		return data

	# --- serialisation --------------------------------------------------------------------------------------------

	def _serialise(self, entry: Entry, *, full: bool) -> dict:
		"""An entry as Kimai's serializer writes it (src/Entity/Timesheet.php:45-255).

		Both list forms and the single entry share the Default fields and metaFields (group Timesheet). With the group
		Expanded (full=true) user, project and activity are objects, otherwise their ids (the virtual properties of
		lines 46-48). begin and end are written in the time zone the entry was recorded in (getBegin and getEnd as
		accessors, lines 108 and 119; the zone in line 126). The rate fields (groups Timesheet_Rate and
		Timesheet_Entity_Rate, which Kimai serves only to who may see rates) are left out, as Stempelwerk prices from ERPNext."""
		data = {
			"id": entry.id,
			"begin": entry.begin.strftime(_KIMAI_DATETIME),
			"end": None if entry.end is None else entry.end.strftime(_KIMAI_DATETIME),
			"duration": entry.duration,
			"break": entry.break_seconds,
			"description": entry.description,
			"exported": entry.exported,
			"billable": entry.billable,
			"tags": list(entry.tags),
			"metaFields": [],
		}
		if full:
			data["user"] = self._user_object(self.users[entry.user])
			data["project"] = self._project_object(self.projects[entry.project])
			data["activity"] = self._activity_object(self.activities[entry.activity])
		else:
			data["user"], data["project"], data["activity"] = entry.user, entry.project, entry.activity
		return data

	# The nested objects carry the Default fields of src/Entity/User.php, Customer.php, Project.php and Activity.php
	# that matter to Stempelwerk plus a few neighbours; attributes such as colours, budgets or dates are left out, and
	# fos_rest.yaml:9 (serialize_null) is why the empty ones are null rather than missing.

	def _user_object(self, user: User) -> dict:
		return {
			"id": user.id,
			"username": user.username,
			"alias": user.alias,
			"title": None,
			"email": f"{user.username}@example.com",
			"accountNumber": None,
			"enabled": True,
			"systemAccount": False,
		}

	def _project_object(self, project: Project) -> dict:
		customer = self.customers[project.customer]
		return {
			"id": project.id,
			"name": project.name,
			"number": project.number,
			"orderNumber": project.order_number,
			"comment": None,
			"visible": project.visible,
			"billable": True,
			"globalActivities": True,
			"customer": {
				"id": customer.id,
				"name": customer.name,
				"number": customer.number,
				"comment": None,
				"visible": customer.visible,
				"billable": True,
				"currency": "EUR",
			},
		}

	def _activity_object(self, activity: Activity) -> dict:
		return {
			"id": activity.id,
			"name": activity.name,
			"number": activity.number,
			"comment": None,
			"visible": activity.visible,
			"billable": True,
			# Activity.php: the project is in the group Expanded, so with full=true it is an object as well.
			"project": None
			if activity.project is None
			else self._project_object(self.projects[activity.project]),
		}


class FakeKimaiNetwork:
	"""Several fake Kimai instances behind one transport, for `stempelwerk.kimai.site.transport`.

	A request goes to the instance whose address it names, which checks the token itself. Where no instance answers,
	or the one there is down, the transport raises what the real one raises for a host that cannot be reached."""

	def __init__(self, *instances: FakeKimai):
		addresses = [instance.address for instance in instances]
		if len(set(addresses)) != len(addresses):
			raise ValueError("two instances share the address of one server")
		self.instances = instances
		# Every request in the order it was sent, those nobody answered included.
		self.requests: list[NetworkRequest] = []
		self._down: list[FakeKimai] = []

	def transport(self) -> Callable[[Request], Response]:
		return self._handle

	def down(self, instance: FakeKimai) -> None:
		"""From now on nothing answers at the address of this instance."""
		self._check(instance)
		if instance not in self._down:
			self._down.append(instance)

	def up(self, instance: FakeKimai) -> None:
		"""The instance answers again, with everything it held before."""
		self._check(instance)
		if instance in self._down:
			self._down.remove(instance)

	def _check(self, instance: FakeKimai) -> None:
		if instance not in self.instances:
			raise ValueError(f"{instance!r} is not in this network")

	def _handle(self, request: Request) -> Response:
		instance = next((one for one in self.instances if one.path_of(request.url) is not None), None)
		if instance is not None:
			base_url, path = instance.address, instance.path_of(request.url)
		else:
			base_url, path = _asked(request.url)
		self.requests.append(NetworkRequest(base_url, request.method, path, _bearer_token(request)))
		if instance is None or instance in self._down:
			raise _nobody_answers()
		return instance.transport()(request)


def _split(url: str) -> tuple[str, str]:
	"""The origin and the path of a URL. Scheme and host are read without regard to case and the default port of the
	scheme is left out (RFC 3986, 6.2.2.1 and 6.2.3), so that one server has one origin; a path keeps its case."""
	parts = urllib.parse.urlsplit(url)
	host = parts.hostname or ""
	if ":" in host:
		host = f"[{host}]"
	if parts.port not in (None, {"http": 80, "https": 443}.get(parts.scheme)):
		host += f":{parts.port}"
	return f"{parts.scheme}://{host}", parts.path


def _canonical(address: str) -> str:
	return "".join(_split(normalise_base_url(address)))


def _asked(url: str) -> tuple[str, str]:
	"""The address and the path a URL names when no instance is there to say where its prefix ends: the client puts
	/api/ right behind the address, and no path of the API holds it a second time."""
	origin, path = _split(url)
	prefix, api, rest = path.rpartition("/api/")
	return origin + prefix, api + rest


def _bearer_token(request: Request) -> str | None:
	headers = {name.lower(): value for name, value in request.headers.items()}
	scheme, _, token = headers.get("authorization", "").partition(" ")
	return token if scheme == "Bearer" else None


def _nobody_answers() -> TransportError:
	return TransportError(ErrorCode.UNREACHABLE, "the fake Kimai does not serve this address")


def _by_id(user: User) -> int:
	return user.id


def _sort_key(order_by: str) -> Callable[[Entry], tuple]:
	# TimesheetRepository.php:626-649: order by the chosen column, then by t.id in the same direction. Rates are not
	# modelled, so `rate` orders by id alone. A running entry has no end; that the database sorts NULL first in
	# ascending order (MySQL and MariaDB do) is assumed, not verified against Kimai.
	def key(entry: Entry) -> tuple:
		match order_by:
			case "begin":
				return (entry.begin, entry.id)
			case "end":
				return (entry.end is not None, entry.end or entry.begin, entry.id)
			case _:
				return (entry.id,)

	return key


def _first_second(day: date | None, zone: tzinfo) -> datetime | None:
	return None if day is None else datetime.combine(day, time(), zone)


def _last_second(day: date | None, zone: tzinfo) -> datetime | None:
	return None if day is None else datetime.combine(day, time(23, 59, 59), zone)


def _day(moment: datetime, zone: tzinfo) -> date:
	return moment.astimezone(zone).date()


def _submitted_day(value: object, zone: tzinfo, *, with_time: bool) -> tuple[date | None, bool]:
	"""The day a request names and whether the form can read it: the day alone on a create, the day with a time on a
	change (src/API/ProjectController.php:209 and 239 at 2.78.0). An empty value is no day. The fake reads a value only
	as a whole; that Kimai refuses one with something behind it is not verified.

	A time the zone skips is refused, as the form reads strictly
	(DateTimeToLocalizedStringTransformer.php:119-127 and 188 of Symfony form 6.4.53, calendar.cpp:3193-3208 of ICU)."""
	if value in (None, ""):
		return None, True
	form = r"\d{4}-\d{2}-\d{2}" + (r"T\d{2}:\d{2}:\d{2}" if with_time else "")
	if not isinstance(value, str) or re.fullmatch(form, value, re.ASCII) is None:
		return None, False
	try:
		moment = datetime.fromisoformat(value)
	except ValueError:
		return None, False
	if (
		with_time
		and moment.replace(tzinfo=zone).astimezone(UTC).astimezone(zone).replace(tzinfo=None) != moment
	):
		return None, False
	return moment.date(), True


def _submitted_seconds(value: object) -> int | None:
	"""The seconds of a duration a request names, None when the form cannot read it (src/Utils/Duration.php:66-164 and
	src/Validator/Constraints/Duration.php:32-46 at 2.78.0): hours and minutes with a colon, or a number, which is
	hours. An empty value is 0 (src/Form/EntityFormTrait.php:46)."""
	text = "" if value is None else str(value).strip()
	if not text:
		return 0
	if re.fullmatch(r"\d+(?::\d+){1,2}", text, re.ASCII):
		hours, minutes, *seconds = (int(part) for part in text.split(":"))
		return hours * 3600 + minutes * 60 + sum(seconds)
	if re.fullmatch(r"\d+(?:[.,]\d+)?", text, re.ASCII):
		return round(float(text.replace(",", ".")) * 3600)
	if re.fullmatch(r"(?:\d+[hms])+", text, re.ASCII | re.IGNORECASE):
		raise NotImplementedError("the fake Kimai does not read a duration written with letters")
	return None


# The actions of the routes of a kind of master data, by the method on the list and on one record.
_MASTER_ACTIONS = ("master_list", "master_create", "master_get", "master_update", "master_delete")


def _checked_name(value: object) -> tuple[str | None, str | None]:
	"""The name a form would store and the message of the first rule it breaks, if any.

	A text field trims its value and reads an empty one as none (the defaults of Symfony's form component, which
	Kimai's forms leave alone: src/Form/CustomerEditForm.php:49-56; Symfony's own source was not read). None and
	the empty text are refused as blank (NotBlank, src/Entity/Customer.php:50 and Activity.php:64;
	NotNull, Project.php:67), then come the length and the characters (see NAME_MIN). The wording of the
	messages is Symfony's and Kimai's (NoSpecialCharacters.php:31) and not verified letter by letter. A value that is
	no text is refused as well; what Kimai makes of a number sent as the name is not verified."""
	name = value.strip() if isinstance(value, str) else None
	if not name:
		return None, "This value should not be blank."
	if len(name) < NAME_MIN:
		return name, f"This value is too short. It should have {NAME_MIN} characters or more."
	if len(name) > NAME_MAX:
		return name, f"This value is too long. It should have {NAME_MAX} characters or less."
	if any(character in name for character in FORBIDDEN_IN_A_NAME):
		return name, f"These characters are not allowed: {' '.join(FORBIDDEN_IN_A_NAME)}"
	return name, None


def _invalid_form(fields: list[str], errors: Mapping[str, list[str]], extra: list[str]) -> Response:
	"""The 400 of an invalid form: `errors.children` holds every field of the form, the failed ones with their
	messages, and `errors.errors` the errors of the form itself, an extra field among them
	(tests/API/APIControllerBaseTestCase.php:286-305, assertApiCallValidationError)."""
	body: dict = {"children": {name: ({"errors": errors[name]} if name in errors else {}) for name in fields}}
	if extra:
		body["errors"] = ["This form should not contain extra fields."]
	return _json(400, {"code": 400, "message": "Validation Failed", "errors": body})


def _route(method: str, path: str) -> tuple[str, str | None, int | None] | Response:
	"""The action for a path below /api with the kind of master data it is about and the id it names, or the answer
	of the router.

	Symfony routes before the firewall authenticates, so an unknown path is 404 whatever the token (not verified
	against a running Kimai). The ids follow the requirement \\d+ of each route (TimesheetController.php:292, 553;
	CustomerController.php:124, 168 and 199 and the same routes of the two other controllers)."""
	routes: list[tuple[str, dict[str, str], str | None]] = [
		(r"/api/version", {"GET": "version"}, None),
		(r"/api/ping", {"GET": "ping"}, None),
		(r"/api/users/me", {"GET": "me"}, None),
		(r"/api/users", {"GET": "users"}, None),
		(r"/api/timesheets", {"GET": "list"}, None),
		(r"/api/timesheets/(\d+)", {"GET": "get"}, None),
		(r"/api/timesheets/(\d+)/export", {"PATCH": "export"}, None),
	]
	# GET and POST on the list, GET, PATCH and DELETE on one record (CustomerController.php:82, 136, 124, 168 and
	# 199; ProjectController.php:100, 198, 186, 232 and 265; ActivityController.php:80, 151, 139, 183 and 214).
	for plural, kind in _MASTER_DATA.items():
		routes.append((rf"/api/{plural}", {"GET": "master_list", "POST": "master_create"}, kind))
		routes.append(
			(
				rf"/api/{plural}/(\d+)",
				{"GET": "master_get", "PATCH": "master_update", "DELETE": "master_delete"},
				kind,
			)
		)
	for pattern, actions, kind in routes:
		matched = re.fullmatch(pattern, path)
		if matched is None:
			continue
		if method not in actions:
			# Symfony's MethodNotAllowedHttpException; the body shape is not verified.
			return _json(405, {"code": 405, "message": "Method Not Allowed"})
		return actions[method], kind, int(matched.group(1)) if matched.groups() else None
	return _not_found()


def _json(status: int, payload: object, headers: Mapping[str, str] | None = None) -> Response:
	return Response(
		status=status,
		headers={"content-type": "application/json", **(headers or {})},
		body=json.dumps(payload, separators=(",", ":")).encode(),
	)


# The error bodies of Kimai's API tests (tests/API/APIControllerBaseTestCase.php:158-164 and 174-181); the codes are
# mapped in config/packages/fos_rest.yaml:21-28. The body of a 400 is not verified, only its status.
def _forbidden() -> Response:
	return _json(403, {"code": 403, "message": "Forbidden"})


def _not_found() -> Response:
	return _json(404, {"code": 404, "message": "Not Found"})


def _bad_request() -> Response:
	return _json(400, {"code": 400, "message": "Bad Request"})
