"""An in-memory Kimai 2.74.0 for the tests: plugged into `KimaiClient` as its transport, it never opens a socket.

Every test that talks to Kimai uses this one fake instead of inventing its own answers, so that what the fake says
Kimai does is written down once and checked once (test_fake_kimai.py). No Frappe import: the tests with a bench and
those without share it.

Each behaviour names the Kimai source it follows, at tag 2.74.0 of kimai/kimai. Paths are relative to that tree; line
numbers are those of the tag. Where the source could not be checked, the comment says "not verified" instead of
pretending.

All data is invented: names, descriptions and addresses under example.com.
"""

import http
import json
import math
import re
import urllib.parse
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone

from stempelwerk.kimai.client import ErrorCode, KimaiClient, Request, Response, TransportError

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


@dataclass
class Project:
	id: int
	name: str
	number: str | None
	customer: int


@dataclass
class Activity:
	id: int
	name: str
	number: str | None
	# None for a global activity that serves every project.
	project: int | None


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


class FakeKimai:
	"""An in-memory Kimai 2.74.0 serving the routes Stempelwerk calls, for one API user and one token."""

	def __init__(
		self,
		*,
		token: str = TOKEN,
		base_url: str = BASE_URL,
		api_user_zone: timezone = PLUS_ONE,
		permissions: frozenset[str] = DEFAULT_PERMISSIONS,
	):
		self.token = token
		self.base_url = base_url
		# begin and end of a list request are wall-clock times in this zone (TimesheetController.php:224-232, the
		# DateTimeFactory of the API user). A fixed offset: a zone with daylight saving time is not modelled.
		self.api_user_zone = api_user_zone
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

	# --- builders -------------------------------------------------------------------------------------------------

	def _new_id(self, kind: str) -> int:
		value = self._next_id[kind]
		self._next_id[kind] += 1
		return value

	def add_user(self, username: str, *, alias: str | None = None) -> int:
		user = User(self._new_id("user"), username, alias)
		self.users[user.id] = user
		return user.id

	def add_customer(self, name: str, *, number: str | None = None) -> int:
		customer = Customer(self._new_id("customer"), name, number)
		self.customers[customer.id] = customer
		return customer.id

	def add_project(self, name: str, *, customer: int | None = None, number: str | None = None) -> int:
		customer = self._default_customer() if customer is None else self.customers[customer].id
		project = Project(self._new_id("project"), name, number, customer)
		self.projects[project.id] = project
		return project.id

	def add_activity(self, name: str, *, project: int | None = None, number: str | None = None) -> int:
		if project is not None:
			project = self.projects[project].id
		activity = Activity(self._new_id("activity"), name, number, project)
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
	) -> int:
		"""A time entry; with no argument a finished, billable, not exported hour of the default user and project.

		A naive `begin` is a wall-clock time in `zone`, the time zone the entry was recorded in; an aware one keeps its
		own offset. `minutes` is the working time, the break comes on top of it. `reported_duration` overrides the
		duration Kimai reports, as after Kimai rounded it."""
		entry_id = self._new_id("entry")
		if activity is not None and self.activities[activity].project is not None:
			bound = self.activities[activity].project
			if project is not None and project != bound:
				# Kimai refuses such an entry when it is saved, so the fake does not build one.
				raise ValueError(f"activity {activity} belongs to project {bound}, not to project {project}")
			project = bound
		if begin is None:
			# Two hours apart, so the default order by begin is the order of creation.
			begin = datetime(2026, 11, 2, 8, 0) + timedelta(hours=2 * (entry_id - _FIRST_ID["entry"]))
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

	# --- the transport --------------------------------------------------------------------------------------------

	def transport(self) -> Callable[[Request], Response]:
		return self._handle

	def client(self) -> KimaiClient:
		return KimaiClient(self.base_url, self.token, transport=self.transport())

	def _handle(self, request: Request) -> Response:
		parts = urllib.parse.urlsplit(request.url)
		base = urllib.parse.urlsplit(self.base_url)
		if (parts.scheme, parts.netloc) != (base.scheme, base.netloc) or not parts.path.startswith(
			base.path + "/api/"
		):
			# Another address is another server; for this one it is as if nobody answered.
			raise TransportError(ErrorCode.UNREACHABLE, "the fake Kimai does not serve this address")
		path = parts.path.removeprefix(base.path)
		query = tuple(urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
		self.requests.append(LoggedRequest(request.method, path, query))

		if self._faults:
			fault = self._faults.pop(0)
			if isinstance(fault, TransportError):
				raise fault
			return fault

		route = _route(request.method, path)
		if isinstance(route, Response):
			return route
		action, entry_id = route

		denied = self._authenticate(request)
		if denied is not None:
			return denied
		if not self._may("api_access"):
			# TimesheetController.php:49 and src/API/StatusController.php:23, #[IsGranted('API')] on the class.
			return _forbidden()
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
			"orderNumber": None,
			"comment": None,
			"visible": True,
			"billable": True,
			"globalActivities": True,
			"customer": {
				"id": customer.id,
				"name": customer.name,
				"number": customer.number,
				"comment": None,
				"visible": True,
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
			"visible": True,
			"billable": True,
			# Activity.php: the project is in the group Expanded, so with full=true it is an object as well.
			"project": None
			if activity.project is None
			else self._project_object(self.projects[activity.project]),
		}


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


def _route(method: str, path: str) -> tuple[str, int | None] | Response:
	"""The action for a path below /api, or the answer of the router.

	Symfony routes before the firewall authenticates, so an unknown path is 404 whatever the token (not verified
	against a running Kimai). The ids follow the requirement \\d+ of each route (TimesheetController.php:292, 553)."""
	routes = [
		(r"/api/version", "GET", "version"),
		(r"/api/ping", "GET", "ping"),
		(r"/api/users/me", "GET", "me"),
		(r"/api/users", "GET", "users"),
		(r"/api/timesheets", "GET", "list"),
		(r"/api/timesheets/(\d+)", "GET", "get"),
		(r"/api/timesheets/(\d+)/export", "PATCH", "export"),
	]
	for pattern, allowed, action in routes:
		matched = re.fullmatch(pattern, path)
		if matched is None:
			continue
		if method != allowed:
			# Symfony's MethodNotAllowedHttpException; the body shape is not verified.
			return _json(405, {"code": 405, "message": "Method Not Allowed"})
		return action, int(matched.group(1)) if matched.groups() else None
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
