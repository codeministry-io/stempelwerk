"""Kimai time entries as fixed values.

Turns the decoded JSON of `GET /api/timesheets?full=true` of Kimai 2.74.0 into immutable values. The module is pure,
standard library only, without I/O, logging or state, so the rules that decide what may be billed are tested
completely without a bench.

An entry that cannot be read with certainty is refused with a `KimaiRecordError` naming the entry and the field, and
never completed by a guess: what is guessed here could end up on a Timesheet a person relies on. Fields the app does not read are
ignored, because Kimai documents that the attribute set of its API is not stable. Kimai's rates are not modelled;
the app prices hours from ERPNext.
"""

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

# Kimai serialises every datetime as 'Y-m-d\TH:i:sO' (config/packages/jms_serializer.yaml), in whole seconds with
# an offset such as +0100. The colon form and Z mean the same instant and are accepted too. Everything else is
# refused rather than handed to datetime.fromisoformat, which also takes week dates, fractions of a second, 24:00
# and an offset of +0160: a fraction would make the duration inexact, a missing offset the instant ambiguous.
_DATETIME = re.compile(
	r"[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](?:Z|[+-](?:[01][0-9]|2[0-3]):?[0-5][0-9])"
)

# Kimai serialises the three dates of a project as 'Y-m-d' (src/Entity/Project.php:90, 101 and 112 at Kimai 2.78.0).
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

_SECOND = timedelta(seconds=1)

_JSON_KINDS = {
	type(None): "null",
	bool: "a boolean",
	int: "a whole number",
	float: "a fractional number",
	str: "a string",
	list: "an array",
	dict: "an object",
}


class KimaiRecordError(ValueError):
	"""A Kimai entry, or a page of them, that cannot be read with certainty.

	`entry_id` is the Kimai id of the entry, None when the id itself could not be read; `field` is the dotted path
	of the field, such as `project.customer.id`, or `entry` and `page` for the whole value."""

	def __init__(self, entry_id: int | None, field: str, reason: str):
		self.entry_id = entry_id
		self.field = field
		self.reason = reason
		entry = "Kimai entry without a readable id" if entry_id is None else f"Kimai entry {entry_id}"
		super().__init__(f"{entry}: {field} {reason}")


class KimaiMasterDataError(ValueError):
	"""A customer, a project or an activity of Kimai, or a list of them, that cannot be read with certainty.

	`record_id` is the Kimai id of the record, None when the id itself could not be read or the list as a whole is
	meant; `field` is the field, or `list` and `record` for the whole value; `kind` is the word for the record,
	"customer", "project" or "activity". The message holds no value of Kimai but the id, so it can go to a log as it is."""

	def __init__(self, record_id: int | None, field: str, reason: str, kind: str = "customer"):
		self.record_id = record_id
		self.field = field
		self.reason = reason
		self.kind = kind
		record = f"Kimai {kind} without a readable id" if record_id is None else f"Kimai {kind} {record_id}"
		super().__init__(f"{record}: {field} {reason}")


@dataclass(frozen=True, slots=True)
class KimaiCustomerRecord:
	"""A customer as the master data sync reads it from `GET /api/customers` and from the answer of a create or a
	change: the id, the name and whether Kimai shows it. All three are in the group Default of the entity, which
	every one of those answers carries (src/Entity/Customer.php:41-55 and 68-73 at Kimai 2.74.0). Whatever else
	Kimai sends, the number, the country, the currency and the time zone among it, is not read: the sync neither
	sends nor compares it."""

	id: int
	name: str
	visible: bool


@dataclass(frozen=True, slots=True)
class KimaiProjectRecord:
	"""A project as the master data sync reads it from `GET /api/projects` and from the answer of a create or a
	change: the id, the name, whether Kimai shows it, and the id of its customer. The first three are in the group
	Default of the entity (src/Entity/Project.php:45-51, 65-72 and 137-142 at Kimai 2.74.0); the customer comes as
	its id in the group Project, which the list and the single answer both carry (Project.php:32,
	src/API/ProjectController.php:47-48). Every project of Kimai has a customer (Project.php:55-61).

	The three dates and the two numbers are in the group Default as well, null when empty (Project.php:76-114 and
	184-190, the same in 2.74.0 to 2.78.0). The dates are days of the time zone the project was saved in.

	Kimai sends the hours only to a user who holds `time` on the project (src/API/ProjectController.php:60-78 at
	2.78.0), so `time_budget` is None when Kimai did not name them, which is not the same as 0, no hours. The type of
	the budget, None or "month", counts for a budget of money as well; it is read only together with the hours."""

	id: int
	name: str
	visible: bool
	customer: int
	start: date | None = None
	end: date | None = None
	order_date: date | None = None
	number: str | None = None
	order_number: str | None = None
	# In seconds.
	time_budget: int | None = None
	budget_type: str | None = None

	@property
	def budget_named(self) -> bool:
		"""Whether Kimai named the hours: without it the token's user may neither see nor change them."""
		return self.time_budget is not None


@dataclass(frozen=True, slots=True)
class KimaiActivityRecord:
	"""An activity as the master data sync reads it from `GET /api/activities` and from the answer of a create or a
	change: the id, the name, whether Kimai shows it, and the id of the project it belongs to, None for a global
	activity that serves every project. The first three are in the group Default of the entity
	(src/Entity/Activity.php:46-52, 62-69 and 81-86 at Kimai 2.74.0); the project comes as its id in the group
	Activity, which the list and the single answer both carry (Activity.php:33,
	src/API/ActivityController.php:43-44), and as null for a global activity, since Kimai writes a null value out
	(config/packages/fos_rest.yaml:8-9)."""

	id: int
	name: str
	visible: bool
	project: int | None


@dataclass(frozen=True, slots=True)
class KimaiUser:
	id: int
	username: str
	alias: str | None

	@property
	def display_name(self) -> str:
		# As User::getDisplayName of Kimai: the alias when one is set, otherwise the username.
		return self.alias or self.username


@dataclass(frozen=True, slots=True)
class KimaiCustomer:
	id: int
	name: str
	number: str | None


@dataclass(frozen=True, slots=True)
class KimaiProject:
	id: int
	name: str
	number: str | None
	customer: KimaiCustomer


@dataclass(frozen=True, slots=True)
class KimaiActivity:
	id: int
	name: str
	number: str | None
	# The project the activity belongs to; None for a global activity that serves every project.
	project_id: int | None

	@property
	def is_global(self) -> bool:
		return self.project_id is None


@dataclass(frozen=True, slots=True)
class KimaiEntry:
	id: int
	user: KimaiUser
	project: KimaiProject
	activity: KimaiActivity
	begin: datetime
	end: datetime | None
	# Seconds between begin and end less the break, computed here; None while the entry is running.
	duration: int | None
	# The duration as Kimai reports it. Kimai may have rounded it, and it is null when Kimai never stored one.
	reported_duration: int | None
	break_seconds: int
	description: str
	exported: bool
	billable: bool
	tags: tuple[str, ...]

	@property
	def running(self) -> bool:
		return self.end is None

	@property
	def duration_mismatch(self) -> bool:
		# Both values stay visible; which one is billed is decided where the decision is made, not while parsing.
		return self.duration is not None and self.duration != self.reported_duration


@dataclass(frozen=True, slots=True)
class KimaiEntryValues:
	"""One entry as `GET /api/timesheets/{id}` answers it: the values of KimaiEntry, with the ids of its user,
	project and activity in place of the objects, which Kimai sends only in a list read with full=true."""

	id: int
	user_id: int
	project_id: int
	activity_id: int
	begin: datetime
	end: datetime | None
	# As in KimaiEntry: computed from begin, end and break, None while the entry is running; and as Kimai reports it.
	duration: int | None
	reported_duration: int | None
	break_seconds: int
	description: str
	exported: bool
	billable: bool


@dataclass(frozen=True, slots=True)
class KimaiPage:
	entries: tuple[KimaiEntry, ...]
	# One error per entry that was not taken, so the caller can count and report each.
	refused: tuple[KimaiRecordError, ...]


def parse_entry(data: object) -> KimaiEntry:
	"""One entry of `GET /api/timesheets?full=true`, or a KimaiRecordError."""
	if not isinstance(data, dict):
		raise KimaiRecordError(None, "entry", f"must be an object, got {_kind(data)}")
	entry_id = _identifier(data, "id")
	try:
		return _entry(entry_id, data)
	except KimaiRecordError as error:
		# The readers below know the field but not the entry; the id is added once, here.
		raise KimaiRecordError(entry_id, error.field, error.reason) from None


def parse_entry_values(data: object) -> KimaiEntryValues:
	"""The one entry of `GET /api/timesheets/{id}` of Kimai 2.74.0, or a KimaiRecordError.

	Kimai renders it with the groups Default, Entity, Timesheet, Timesheet_Entity and Not_Expanded
	(src/API/TimesheetController.php:53 and 289-296, GROUPS_ENTITY and getAction): the fields of the group Default
	(src/Entity/Timesheet.php:89-90 id, 106 begin, 117 end, 133-134 duration, 139-141 break, 165-166 description,
	215 exported, 223 billable) and the ids of user, project and activity (the virtual properties of lines 46-48,
	group Not_Expanded). The times are read exactly as those of the list form."""
	if not isinstance(data, dict):
		raise KimaiRecordError(None, "entry", f"must be an object, got {_kind(data)}")
	entry_id = _identifier(data, "id")
	try:
		begin, end, duration, reported_duration, break_seconds = _times(data)
		return KimaiEntryValues(
			id=entry_id,
			user_id=_identifier(data, "user"),
			project_id=_identifier(data, "project"),
			activity_id=_identifier(data, "activity"),
			begin=begin,
			end=end,
			duration=duration,
			reported_duration=reported_duration,
			break_seconds=break_seconds,
			description=_optional_text(data, "description") or "",
			exported=_flag(data, "exported"),
			billable=_flag(data, "billable"),
		)
	except KimaiRecordError as error:
		raise KimaiRecordError(entry_id, error.field, error.reason) from None


def parse_page(data: object) -> KimaiPage:
	"""A page of `GET /api/timesheets?full=true`: every readable entry, and a refusal for each other one.

	A single unreadable entry does not hold up the rest of the page; a page that is no list at all is refused."""
	if not isinstance(data, list):
		raise KimaiRecordError(None, "page", f"must be an array of entries, got {_kind(data)}")
	parsed: list[KimaiEntry] = []
	refused: list[KimaiRecordError] = []
	for item in data:
		try:
			parsed.append(parse_entry(item))
		except KimaiRecordError as error:
			refused.append(error)
	# Two copies of one id cannot both be right, and keeping either would be a guess, so every copy is refused.
	counts = Counter(entry.id for entry in parsed)
	refused.extend(
		KimaiRecordError(entry.id, "id", "appears more than once in the page")
		for entry in parsed
		if counts[entry.id] > 1
	)
	return KimaiPage(
		entries=tuple(entry for entry in parsed if counts[entry.id] == 1), refused=tuple(refused)
	)


def _master_values(data: object, kind: str) -> tuple[int, str, bool]:
	"""The id, the name and `visible` of a record of master data; anything that is not an object with a positive
	id, a name that is a text and not blank, and a boolean `visible` raises `KimaiMasterDataError`. The name is kept
	as Kimai sent it."""
	if not isinstance(data, dict):
		raise KimaiMasterDataError(None, "record", f"must be an object, got {_kind(data)}", kind)
	try:
		record_id = _identifier(data, "id")
	except KimaiRecordError as error:
		raise KimaiMasterDataError(None, error.field, error.reason, kind) from None
	try:
		name = _text(data, "name", "")
		visible = _flag(data, "visible")
	except KimaiRecordError as error:
		raise KimaiMasterDataError(record_id, error.field, error.reason, kind) from None
	if not name.strip():
		raise KimaiMasterDataError(record_id, "name", "must not be blank", kind)
	return record_id, name, visible


def _master_list[Record](data: object, kind: str, parse: Callable[[object], Record]) -> tuple[Record, ...]:
	"""A list of master data in the order Kimai sent it. One row that cannot be read, or an id that two rows
	share, refuses the whole list: the sync looks in it for the record of a name before it creates one, and a row
	left out could be exactly that record."""
	if not isinstance(data, list):
		raise KimaiMasterDataError(None, "list", f"must be an array, got {_kind(data)}", kind)
	records = tuple(parse(row) for row in data)
	repeated = [
		record_id for record_id, count in Counter(record.id for record in records).items() if count > 1
	]
	if repeated:
		raise KimaiMasterDataError(repeated[0], "id", "is the id of more than one row of the list", kind)
	return records


def parse_customer_record(data: object) -> KimaiCustomerRecord:
	"""One customer of Kimai, or `KimaiMasterDataError` (_master_values)."""
	record_id, name, visible = _master_values(data, "customer")
	return KimaiCustomerRecord(id=record_id, name=name, visible=visible)


def parse_customer_records(data: object) -> tuple[KimaiCustomerRecord, ...]:
	"""The list of `GET /api/customers`, refused as a whole for one row that cannot be read (_master_list)."""
	return _master_list(data, "customer", parse_customer_record)


def parse_project_record(data: object) -> KimaiProjectRecord:
	"""One project of Kimai, or `KimaiMasterDataError`. Beyond the id, the name and `visible` it must name its
	customer by a positive id: the sync takes a project over only under the customer it belongs to, and a project
	whose customer cannot be read could be tied to the wrong one. The dates and the numbers must be there, null when
	empty; the hours may be left out, and where they are not, the type of the budget must be there too."""
	record_id, name, visible = _master_values(data, "project")
	try:
		hours_named = "timeBudget" in data
		return KimaiProjectRecord(
			id=record_id,
			name=name,
			visible=visible,
			customer=_identifier(data, "customer"),
			start=_day(data, "start"),
			end=_day(data, "end"),
			order_date=_day(data, "orderDate"),
			number=_optional_text(data, "number"),
			order_number=_optional_text(data, "orderNumber"),
			time_budget=_time_budget(data) if hours_named else None,
			budget_type=_optional_text(data, "budgetType") if hours_named else None,
		)
	except KimaiRecordError as error:
		raise KimaiMasterDataError(record_id, error.field, error.reason, "project") from None


def parse_project_records(data: object) -> tuple[KimaiProjectRecord, ...]:
	"""The list of `GET /api/projects`, refused as a whole for one row that cannot be read (_master_list)."""
	return _master_list(data, "project", parse_project_record)


def parse_activity_record(data: object) -> KimaiActivityRecord:
	"""One activity of Kimai, or `KimaiMasterDataError`. Beyond the id, the name and `visible` it must say which
	project it belongs to: `project` is null for a global activity and the positive id of its project otherwise.
	An answer without the field is refused, since it would not say whether the activity is a global one."""
	record_id, name, visible = _master_values(data, "activity")
	try:
		project, path = _whole_number(data, "project", "")
	except KimaiRecordError as error:
		raise KimaiMasterDataError(record_id, error.field, error.reason, "activity") from None
	if project is not None and project < 1:
		raise KimaiMasterDataError(
			record_id, path, f"must be a positive whole number or null, got {project}", "activity"
		)
	return KimaiActivityRecord(id=record_id, name=name, visible=visible, project=project)


def parse_activity_records(data: object) -> tuple[KimaiActivityRecord, ...]:
	"""The list of `GET /api/activities`, refused as a whole for one row that cannot be read (_master_list)."""
	return _master_list(data, "activity", parse_activity_record)


def _entry(entry_id: int, data: dict) -> KimaiEntry:
	project = _project(_object(data, "project"))
	activity = _activity(_object(data, "activity"))
	if activity.project_id is not None and activity.project_id != project.id:
		# Kimai refuses such an entry when it is saved; one that arrives anyway is inconsistent, not billable.
		raise KimaiRecordError(
			None,
			"activity.project.id",
			f"is {activity.project_id}, but the entry belongs to project {project.id}",
		)

	begin, end, duration, reported_duration, break_seconds = _times(data)
	return KimaiEntry(
		id=entry_id,
		user=_user(_object(data, "user")),
		project=project,
		activity=activity,
		begin=begin,
		end=end,
		duration=duration,
		reported_duration=reported_duration,
		break_seconds=break_seconds,
		description=_optional_text(data, "description") or "",
		exported=_flag(data, "exported"),
		billable=_flag(data, "billable"),
		tags=_tags(data, "tags"),
	)


def _times(data: dict) -> tuple[datetime, datetime | None, int | None, int | None, int]:
	"""Begin, end, the duration computed from them, the duration Kimai reports and the break of an entry, the same
	in the list form and in the single entry."""
	begin = _moment(data, "begin")
	end = _moment(data, "end", nullable=True)
	# Kimai's Timesheet::getBreak counts a null break as no break; the same is done here, not a guess.
	break_seconds = _seconds(data, "break") or 0
	reported_duration = _seconds(data, "duration")
	duration = None
	if end is not None:
		if end < begin:
			raise KimaiRecordError(None, "end", "lies before begin")
		# As Timesheet::getCalculatedDuration of Kimai: end less begin less break, in whole seconds of real time,
		# so a change of the clock between begin and end is counted correctly.
		duration = (end - begin) // _SECOND - break_seconds
		if duration < 0:
			raise KimaiRecordError(None, "break", "is longer than the time between begin and end")
	return begin, end, duration, reported_duration, break_seconds


def _user(data: dict) -> KimaiUser:
	return KimaiUser(
		id=_identifier(data, "id", "user."),
		username=_text(data, "username", "user."),
		alias=_optional_text(data, "alias", "user."),
	)


def _customer(data: dict) -> KimaiCustomer:
	return KimaiCustomer(
		id=_identifier(data, "id", "project.customer."),
		name=_text(data, "name", "project.customer."),
		number=_optional_text(data, "number", "project.customer."),
	)


def _project(data: dict) -> KimaiProject:
	return KimaiProject(
		id=_identifier(data, "id", "project."),
		name=_text(data, "name", "project."),
		number=_optional_text(data, "number", "project."),
		customer=_customer(_object(data, "customer", "project.")),
	)


def _activity(data: dict) -> KimaiActivity:
	project = _object(data, "project", "activity.", nullable=True)
	return KimaiActivity(
		id=_identifier(data, "id", "activity."),
		name=_text(data, "name", "activity."),
		number=_optional_text(data, "number", "activity."),
		project_id=None if project is None else _identifier(project, "id", "activity.project."),
	)


# --- readers: each returns the field in the expected shape or raises with its dotted path ---------------------------


def _kind(value: object) -> str:
	return _JSON_KINDS.get(type(value), type(value).__name__)


def _field(data: dict, key: str, prefix: str) -> tuple[object, str]:
	path = prefix + key
	if key not in data:
		raise KimaiRecordError(None, path, "is missing")
	return data[key], path


def _object(data: dict, key: str, prefix: str = "", *, nullable: bool = False) -> dict | None:
	value, path = _field(data, key, prefix)
	if value is None and nullable:
		return None
	if not isinstance(value, dict):
		# Without full=true Kimai sends the id of a user, project, activity or customer instead of the object.
		raise KimaiRecordError(
			None, path, f"must be an object (Kimai sends one with full=true), got {_kind(value)}"
		)
	return value


def _whole_number(data: dict, key: str, prefix: str) -> tuple[int | None, str]:
	value, path = _field(data, key, prefix)
	# type() and not isinstance(): True is an int in Python, but neither an id nor a number of seconds in JSON.
	if value is not None and type(value) is not int:
		raise KimaiRecordError(None, path, f"must be a whole number, got {_kind(value)}")
	return value, path


def _identifier(data: dict, key: str, prefix: str = "") -> int:
	value, path = _whole_number(data, key, prefix)
	if value is None or value < 1:
		raise KimaiRecordError(
			None, path, f"must be a positive whole number, got {_kind(value) if value is None else value}"
		)
	return value


def _seconds(data: dict, key: str) -> int | None:
	value, path = _whole_number(data, key, "")
	if value is not None and value < 0:
		raise KimaiRecordError(None, path, f"must not be negative, got {value}")
	return value


def _time_budget(data: dict) -> int:
	value = _seconds(data, "timeBudget")
	if value is None:
		# The column takes no null (src/Entity/BudgetTrait.php:37 at Kimai 2.78.0): no hours are 0.
		raise KimaiRecordError(None, "timeBudget", "must be a whole number, got null")
	return value


def _day(data: dict, key: str) -> date | None:
	value, path = _field(data, key, "")
	if value is None:
		return None
	# The value stays out of the reason: the message of a master data error holds none but the id.
	refusal = KimaiRecordError(None, path, "must be a day like 2026-03-01 or null")
	if not isinstance(value, str) or _DAY.fullmatch(value) is None:
		raise refusal
	try:
		return date.fromisoformat(value)
	except ValueError:
		raise refusal from None


def _optional_text(data: dict, key: str, prefix: str = "") -> str | None:
	value, path = _field(data, key, prefix)
	if value is not None and not isinstance(value, str):
		raise KimaiRecordError(None, path, f"must be a string or null, got {_kind(value)}")
	return value


def _text(data: dict, key: str, prefix: str) -> str:
	value = _optional_text(data, key, prefix)
	if value is None:
		raise KimaiRecordError(None, prefix + key, "must be a string, got null")
	return value


def _flag(data: dict, key: str) -> bool:
	value, path = _field(data, key, "")
	if not isinstance(value, bool):
		raise KimaiRecordError(None, path, f"must be a boolean, got {_kind(value)}")
	return value


def _tags(data: dict, key: str) -> tuple[str, ...]:
	value, path = _field(data, key, "")
	if not isinstance(value, list):
		raise KimaiRecordError(None, path, f"must be an array of strings, got {_kind(value)}")
	if not all(isinstance(tag, str) for tag in value):
		raise KimaiRecordError(None, path, "must contain strings only")
	return tuple(value)


def _moment(data: dict, key: str, *, nullable: bool = False) -> datetime | None:
	value, path = _field(data, key, "")
	if value is None and nullable:
		return None
	if not isinstance(value, str) or _DATETIME.fullmatch(value) is None:
		raise KimaiRecordError(
			None, path, f"must be a date and time with an offset like 2026-11-03T09:00:00+0100, got {value!r}"
		)
	try:
		return datetime.fromisoformat(value)
	except ValueError as error:
		raise KimaiRecordError(None, path, f"is no valid date and time: {error}") from None
