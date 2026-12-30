"""The rules for the period, the hours and the numbers of a project: what Kimai should hold for a project of ERPNext,
and what of it goes there.

No Frappe import and standard library only, so every decision here is tested without a bench. What decides beforehand
what a switch would change and the run that sends it both ask `wanted` and `plan`, so a person sees exactly what is
sent.

The fields come in three groups, each with a switch of the connection. For a group that is switched on ERPNext is
right: another value of Kimai is replaced, and a field that is empty in ERPNext is emptied in Kimai. The fields of a
group that is off are neither read nor compared nor sent, and they change no fingerprint.

What Kimai takes was read at Kimai 2.78.0 (docs/kimai.md, "The period, the hours and the numbers of a project")."""

import hashlib
import json
import unicodedata
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from stempelwerk.kimai.client import MONTHLY
from stempelwerk.kimai.records import KimaiProjectRecord
from stempelwerk.sync.rules import FORBIDDEN_IN_A_NAME, SyncRuleError


class Group(StrEnum):
	"""The fields that are switched on together."""

	PERIOD = "period"
	HOURS = "hours"
	NUMBERS = "numbers"

	@property
	def switch(self) -> str:
		"""The field of the Kimai Connection that switches the group on."""
		return f"sync_project_{self.value}"


class Field(StrEnum):
	"""The fields of a project in Kimai, in Kimai's spelling, as `KimaiClient.change_project_fields` takes them."""

	START = "start"
	END = "end"
	TIME_BUDGET = "timeBudget"
	BUDGET_TYPE = "budgetType"
	NUMBER = "number"
	ORDER_NUMBER = "orderNumber"
	ORDER_DATE = "orderDate"

	@property
	def group(self) -> Group:
		"""The group the field is switched on with."""
		if self in (Field.START, Field.END):
			return Group.PERIOD
		return Group.HOURS if self in (Field.TIME_BUDGET, Field.BUDGET_TYPE) else Group.NUMBERS


# The attribute of a KimaiProjectRecord that holds each field.
_HELD = {
	Field.START: "start",
	Field.END: "end",
	Field.TIME_BUDGET: "time_budget",
	Field.BUDGET_TYPE: "budget_type",
	Field.NUMBER: "number",
	Field.ORDER_NUMBER: "order_number",
	Field.ORDER_DATE: "order_date",
}

# What is sent together when Kimai refused all fields at once and each is tried on its own. The dates stay together:
# Kimai keeps one time zone for all dates of a project, that of the one set last, so a request that names one of them
# could move the others by a day (src/Entity/Project.php:283-365 at 2.78.0). An end is also checked against the start.
_PARTS = (
	(Field.START, Field.END, Field.ORDER_DATE),
	(Field.TIME_BUDGET, Field.BUDGET_TYPE),
	(Field.NUMBER,),
	(Field.ORDER_NUMBER,),
)

# The most hours Kimai takes, in seconds (src/Entity/BudgetTrait.php:38 at 2.78.0).
TIME_BUDGET_MAX = 2145600000
# The most characters of the two numbers (src/Entity/Project.php:186 and 77 at 2.78.0).
NUMBER_MAX = 10
ORDER_NUMBER_MAX = 50

# A value of ERPNext that is not of the kind its field has, as the code of a SyncRuleError.
VALUE_UNREADABLE = "project_value_unreadable"

# Why a field cannot go to Kimai, as stable codes.
END_BEFORE_START = "end_before_start"
HOURS_OUT_OF_RANGE = "hours_out_of_range"
TIME_RIGHT_MISSING = "time_right_missing"
NUMBER_TOO_LONG = "number_too_long"
NUMBER_CHARACTERS = "number_characters"
NUMBER_TAKEN = "number_taken"
# What the plan says instead of NUMBER_TAKEN of a number the next run does not send (project_fields_plan).
NUMBER_REFUSED = "number_refused"
NUMBER_WAITS = "number_waits"
ORDER_NUMBER_TOO_LONG = "order_number_too_long"
ORDER_OF_OTHER_COMPANY = "order_of_other_company"
# The reasons that end once something changes in Kimai, and not in ERPNext.
KIMAI_DECIDES = (TIME_RIGHT_MISSING, NUMBER_TAKEN)

# What a mapping holds of a project the sync created in Kimai and has sent none of these fields yet (`Sent`).
CREATED = "created"
_TAKEN = "taken"
_OFF = "off."
# How much of the checksum of a group a mapping keeps: enough to tell a change, and short enough for the three groups
# and the fields that wait to fit the 140 characters of the field.
_DIGEST = 16

type Value = date | str | int | None


@dataclass(frozen=True, slots=True)
class Order:
	"""The Sales Order a project of ERPNext is linked to: its docstatus, and the number and the date of the order of
	the customer. Of an order of another company than that of the project only that is known (`foreign`): ERPNext lets
	a project name one, and its values are no business of this company's Kimai."""

	docstatus: int
	po_no: str | None = None
	po_date: date | None = None
	foreign: bool = False


@dataclass(frozen=True, slots=True)
class Source:
	"""A project of ERPNext as far as these fields need it: its name, which is its number, its expected start and
	end, its budget of hours, None or 0 for none, for the whole project or `monthly`, and the order it is linked
	to."""

	name: str
	start: date | None = None
	end: date | None = None
	hours: Decimal | float | None = None
	monthly: bool = False
	order: Order | None = None


@dataclass(frozen=True, slots=True)
class Wanted:
	"""What Kimai should hold for a project, for the groups that are switched on: each field with its value, None
	for an empty one, the hours in seconds and 0 for none. With `foreign_order` the project names the order of another
	company, and the fields of the order cannot go."""

	values: tuple[tuple[Field, Value], ...]
	foreign_order: bool = False

	@property
	def fingerprint(self) -> str:
		"""A checksum of the fields and their values: the same for the same values, another one as soon as one of them
		differs or a group is switched on or off. Kept with the mapping of the project for what was sent, it tells
		without a request whether there is anything to send. Empty when no group is switched on, otherwise 64
		characters of lower-case hex."""
		if not self.values:
			return ""
		named = {
			field.value: value.isoformat() if isinstance(value, date) else value
			for field, value in self.values
		}
		if self.foreign_order:
			named["foreignOrder"] = True
		canonical = json.dumps(
			named,
			sort_keys=True,
			separators=(",", ":"),
			ensure_ascii=False,
		)
		return hashlib.sha256(canonical.encode()).hexdigest()

	@property
	def number_mark(self) -> str:
		"""A short checksum of the number of the project, for `Sent.taken`; empty while the numbers are off."""
		number = dict(self.values).get(Field.NUMBER)
		return hashlib.sha256(number.encode()).hexdigest()[:8] if number else ""


@dataclass(frozen=True, slots=True)
class Change:
	"""A field whose value in Kimai is another one than ERPNext wants."""

	field: Field
	old: Value
	new: Value

	@property
	def clears(self) -> bool:
		"""Whether Kimai loses a value and gets none in its place. The type of a budget is never lost: none means the
		whole project."""
		return not self.new and self.field is not Field.BUDGET_TYPE


@dataclass(frozen=True, slots=True)
class Blocked:
	"""A field that cannot go to Kimai with the value ERPNext wants, and why, as one of the codes above, and what Kimai
	holds where that is replaced as soon as something changes there (KIMAI_DECIDES)."""

	field: Field
	value: Value
	reason: str
	held: Value = None


@dataclass(frozen=True, slots=True)
class Plan:
	"""What becomes of the wanted fields of one project: `allowed` are the values Kimai can take, `changes` those of
	them Kimai does not hold yet, and `blocked` the fields that cannot go. `kept` are the dates among the blocked ones
	with the value Kimai holds: a request that names another date names them too, so that none moves (_PARTS). `beside`
	says that a request names a date while Kimai holds one of a group that is off, which is never named and may move.
	`taken` says that the number is among the changes although another project has it: only Kimai knows whether it allows
	that, and it refuses every field of a request where it does not, so the number goes alone (`apart`)."""

	allowed: tuple[tuple[Field, Value], ...]
	changes: tuple[Change, ...]
	blocked: tuple[Blocked, ...]
	kept: tuple[tuple[Field, Value], ...] = ()
	beside: bool = False
	taken: bool = False

	@property
	def _named(self) -> dict[Field, Value]:
		"""What a request may name: every date as soon as one of them changes, and none otherwise; no number that is
		taken."""
		named = dict(self.allowed)
		if self.taken:
			del named[Field.NUMBER]
		if any(change.field in _PARTS[0] for change in self.changes):
			return named | dict(self.kept)
		return {field: value for field, value in named.items() if field not in _PARTS[0]}

	@property
	def _changed(self) -> set[Field]:
		return {change.field for change in self.changes} - set(self.apart)

	@property
	def send(self) -> dict[Field, Value]:
		"""The fields of the one request, for `KimaiClient.change_project_fields`; empty when Kimai holds everything
		already and no request is needed. As soon as one field differs, every allowed one is named, but the dates
		only when one of them differs, and then all of them (_PARTS)."""
		return self._named if self._changed else {}

	@property
	def apart(self) -> dict[Field, Value]:
		"""The number that is taken, for a request of its own after the others; empty where there is none."""
		return {Field.NUMBER: dict(self.allowed)[Field.NUMBER]} if self.taken else {}

	@property
	def parts(self) -> tuple[dict[Field, Value], ...]:
		"""The same fields in requests of their own, for the case that Kimai refused `send`: Kimai takes all fields of
		a request or none, so one refused field would keep the others away. A part Kimai holds already is left out."""
		named = self._named
		changed = self._changed
		return tuple(
			{field: named[field] for field in part if field in named}
			for part in _PARTS
			if changed.intersection(part)
		)


def wanted(source: Source, groups: Iterable[Group]) -> Wanted:
	"""What Kimai should hold for the project `source`, for the groups that are switched on. A value that is not of
	the kind its field has raises SyncRuleError with VALUE_UNREADABLE; a value Kimai would refuse is still wanted,
	and `plan` says why it cannot go."""
	on = set(groups)
	values: dict[Field, Value] = {}
	foreign = Group.NUMBERS in on and source.order is not None and source.order.foreign
	if Group.PERIOD in on:
		values[Field.START] = _date(source.start)
		values[Field.END] = _date(source.end)
	if Group.HOURS in on:
		values[Field.TIME_BUDGET] = seconds = _seconds(source.hours)
		# Without hours the type stays what Kimai holds: it counts for a budget of money as well, which a person may
		# keep there by hand (src/Entity/BudgetTrait.php:105-113 at 2.78.0).
		if seconds:
			values[Field.BUDGET_TYPE] = MONTHLY if source.monthly else None
	if Group.NUMBERS in on:
		values[Field.NUMBER] = _text(source.name)
		if values[Field.NUMBER] is None:
			# Every project of ERPNext has a name, so none is a mistake and no reason to clear the number of Kimai.
			raise SyncRuleError(VALUE_UNREADABLE)
		order = source.order if not foreign and _submitted(source.order) else None
		values[Field.ORDER_NUMBER] = _text(order.po_no) if order else None
		values[Field.ORDER_DATE] = _date(order.po_date) if order else None
	return Wanted(tuple(values.items()), foreign)


def numbers_held(projects: Iterable[KimaiProjectRecord]) -> dict[str, set[int]]:
	"""The ids of the projects of Kimai by the number they have, for `plan`. Kimai compares without regard to case
	(config/packages/doctrine.yaml:20 at 2.78.0, utf8mb4_unicode_ci), so the numbers are folded here."""
	found: dict[str, set[int]] = {}
	for project in projects:
		if project.number:
			found.setdefault(project.number.casefold(), set()).add(project.id)
	return found


def plan(
	target: Wanted,
	held: KimaiProjectRecord,
	numbers: Mapping[str, Collection[int]],
	*,
	ask_taken: bool = False,
) -> Plan:
	"""What of the wanted fields goes to Kimai, given the project as Kimai holds it and the numbers its projects have
	(`numbers_held`). The same for what a person is shown beforehand and for the run. After a request the answer of
	Kimai can be held against the same wanted fields: a change that is left is one Kimai did not store.

	A number another project has cannot go, unless `ask_taken` says that Kimai was not asked for it yet: then it is a
	change like the others, and Kimai decides (Plan.taken)."""
	values = dict(target.values)
	reasons = {field: _reason(field, values, held, numbers) for field in values}
	taken = ask_taken and reasons.get(Field.NUMBER) == NUMBER_TAKEN
	if taken:
		reasons[Field.NUMBER] = None
	if target.foreign_order:
		reasons |= dict.fromkeys((Field.ORDER_NUMBER, Field.ORDER_DATE), ORDER_OF_OTHER_COMPANY)
	allowed = tuple((field, value) for field, value in values.items() if reasons[field] is None)
	changes = tuple(
		Change(field, _held(held, field), value) for field, value in allowed if _held(held, field) != value
	)
	return Plan(
		allowed=allowed,
		changes=changes,
		blocked=tuple(
			Blocked(field, values[field], reason, _held(held, field) if reason in KIMAI_DECIDES else None)
			for field, reason in reasons.items()
			if reason is not None
		),
		kept=tuple((field, _held(held, field)) for field in _PARTS[0] if reasons.get(field) is not None),
		beside=any(change.field in _PARTS[0] for change in changes)
		and any(field not in values and _held(held, field) is not None for field in _PARTS[0]),
		taken=taken,
	)


def plans[Key](
	targets: Mapping[Key, tuple[Wanted, KimaiProjectRecord]],
	records: Iterable[KimaiProjectRecord],
	goes: Callable[[Key, Change], bool] = lambda _key, _change: True,
) -> dict[Key, Plan]:
	"""The plan of each project of a run that sends them all, given what Kimai holds of each and all `records` of its
	list. A number that one project gives away is free for the next one, in the same run or the one after it, so it is
	no reason to call the next one taken: what is shown beforehand would miss a value that is replaced. `goes` leaves out a change
	that does not go for now: its project keeps the number it has."""
	stands = {record.id: record for record in records}
	found = {
		key: plan(target, held, numbers_held(stands.values())) for key, (target, held) in targets.items()
	}
	while True:
		for key, (_target, held) in targets.items():
			for change in found[key].changes:
				if change.field is Field.NUMBER and goes(key, change):
					stands[held.id] = replace(held, number=change.new)
		numbers = numbers_held(stands.values())
		freed = {
			key: plan(target, held, numbers)
			for key, (target, held) in targets.items()
			if any(one.reason == NUMBER_TAKEN for one in found[key].blocked)
		}
		freed = {key: one for key, one in freed.items() if one != found[key]}
		if not freed:
			return found
		found |= freed


@dataclass(frozen=True, slots=True)
class Sent:
	"""What the mapping of a project keeps of these fields, as the text `str` writes and `read` reads. `groups` holds the
	checksum of what was sent of each group (`digests`); each group has its own, so what happens to the fields of a
	group that is off says nothing about the others. `waiting` are the fields that were left out because Kimai has to
	change first. `created` says that the sync created the project and still owes it something: what never went belongs
	to the create, whatever "Change in Kimai" says (`due`). `owed` names those fields; a text without that part, from
	before 0.4.2, means the ones that wait. `taken` is the mark of the number Kimai refused (`Wanted.number_mark`),
	empty while Kimai was asked for none: another one was only seen at another project, and Kimai is still to be asked
	for it. `off` holds the checksums of the groups that are switched off, so that one that goes on again is known as it
	was (`for_groups`)."""

	groups: Mapping[Group, str] = field(default_factory=dict)
	waiting: frozenset[Field] = frozenset()
	created: bool = False
	owed: frozenset[Field] = frozenset()
	taken: str = ""
	off: Mapping[Group, str] = field(default_factory=dict)

	@classmethod
	def read(cls, stored: str | None) -> Sent:
		"""A text the app did not write says that nothing was sent, and the project is held against Kimai anew."""
		created, taken, named, groups = False, "", {}, {}
		off = {}
		names = {group.value for group in Group}
		fields = {one.value for one in Field}
		for part in (stored or "").split(";"):
			name, _, value = part.partition("=")
			if part == CREATED:
				created = True
			elif name == _TAKEN:
				taken = value
			elif name in ("waiting", "owed"):
				named[name] = frozenset(Field(one) for one in value.split(",") if one in fields)
			elif name in names and value:
				groups[Group(name)] = value
			elif name.removeprefix(_OFF) in names and value:
				off[Group(name.removeprefix(_OFF))] = value
		waiting = named.get("waiting", frozenset())
		return cls(
			groups, waiting, created, named.get("owed", waiting if created else frozenset()), taken, off
		)

	def __str__(self) -> str:
		parts = [CREATED] if self.created else []
		if self.taken:
			parts.append(f"{_TAKEN}={self.taken}")
		if self.waiting:
			parts.append("waiting=" + ",".join(sorted(self.waiting)))
		if self.owed or (self.created and self.waiting):
			# Also when nothing is owed, or what waits would count as owed.
			parts.append("owed=" + ",".join(sorted(self.owed)))
		parts += [f"{group.value}={value}" for group, value in self.groups.items()]
		return ";".join([*parts, *(f"{_OFF}{group.value}={value}" for group, value in self.off.items())])

	def for_groups(self, on: Collection[Group]) -> Sent:
		"""The same, given the groups that are switched on now."""
		known = {**self.off, **self.groups}
		return replace(
			self,
			groups={group: value for group, value in known.items() if group in on},
			off={group: value for group, value in known.items() if group not in on},
		)

	def anew(self, on: Collection[Group]) -> Sent:
		"""What is left when every value of the groups that are on is to be held against Kimai again: that the sync created
		the project, and what is known of the groups that are off."""
		waiting = frozenset(field for field in self.waiting if field.group not in on)
		return Sent(
			waiting=waiting,
			created=self.created,
			owed=frozenset(field for field in self.owed if field.group not in on),
			taken=self.taken if Field.NUMBER in waiting else "",
			off=self.for_groups(on).off,
		)

	def renewed(
		self, groups: Mapping[Group, str], waiting: Iterable[Field], owed: Iterable[Field], *, taken: str
	) -> Sent:
		"""What is kept after a run, given the checksums of the groups that are on, the fields of theirs that wait or are
		owed, and the mark of the number Kimai refused. What is known of the groups that are off stays."""
		waiting = {*waiting, *(field for field in self.waiting if field.group not in groups)}
		owed = {*owed, *(field for field in self.owed if field.group not in groups)}
		if Group.NUMBERS not in groups:
			taken = self.taken
		return Sent(
			groups,
			frozenset(waiting),
			bool(owed),
			frozenset(owed),
			taken if Field.NUMBER in waiting else "",
			self.off,
		)

	def covers(self, wanted: Mapping[Group, str]) -> bool:
		"""Whether every group of `wanted` was sent as it is now; a group that was sent and is off since counts for
		nothing."""
		return all(self.groups.get(group) == value for group, value in wanted.items())

	def due(self, target: Wanted) -> frozenset[Field]:
		"""The wanted fields that belong to the create of the project, because none of them ever went; none for a project
		that was there before, or that has everything."""
		if not self.created:
			return frozenset()
		never = self.owed
		if Field.TIME_BUDGET in never:
			# Without hours the type is no wanted field, so nothing says of it that it is owed.
			never |= {Field.BUDGET_TYPE}
		return frozenset(
			field for field, _ in target.values if field in never or field.group not in self.groups
		)


def digests(source: Source, groups: Iterable[Group]) -> dict[Group, str]:
	"""The checksum of the wanted fields of each group, for `Sent`. Raises like `wanted`."""
	return {group: wanted(source, {group}).fingerprint[:_DIGEST] for group in groups}


def still_due(found: Plan, waited: Collection[Field]) -> Plan:
	"""What is left of a plan for a project whose fields were sent as they are now, but for those that `waited`, for a
	change in Kimai or for their group: only these go, and only these go on waiting. Everything else was sent, and a value
	a person changed in Kimai since stays until ERPNext has another one, a date also in a request that names another."""
	olds = {change.field: change.old for change in found.changes}
	changes = tuple(change for change in found.changes if change.field in waited)
	return Plan(
		allowed=tuple((field, value) for field, value in found.allowed if field in waited),
		changes=changes,
		blocked=tuple(one for one in found.blocked if one.field in waited or one.reason not in KIMAI_DECIDES),
		kept=found.kept
		+ tuple(
			(field, olds.get(field, value))
			for field, value in found.allowed
			if field in _PARTS[0] and field not in waited
		),
		beside=found.beside and any(change.field in _PARTS[0] for change in changes),
		taken=found.taken and Field.NUMBER in waited,
	)


@dataclass(frozen=True, slots=True)
class Step:
	"""What the next run does with the fields of a project: `plan` goes, `waits` are the changes that go only with
	"Change in Kimai" on, and `looked` are the fields that were held against Kimai at all."""

	plan: Plan
	waits: tuple[Change, ...]
	looked: frozenset[Field]


def next_step(found: Plan, target: Wanted, now: Mapping[Group, str], sent: Sent, may_change: bool) -> Step:
	"""The next step for a project, given the plan of all its fields, the checksums they have `now` (`digests`), what was
	`sent` before and whether "Change in Kimai" is on. The run asks it, and the plan a person is shown.

	With the switch off only what the create still owes goes. What was sent before and is as it was then is left alone,
	also where a person changed it in Kimai since; what was changed in ERPNext waits."""
	fields = frozenset(field for field, _ in target.values)
	due = sent.due(target)
	if sent.covers(now):
		looked = sent.waiting & fields
	elif may_change or not due:
		looked = fields
	else:
		looked = frozenset(
			field
			for field in fields
			if field in sent.waiting or sent.groups.get(field.group) != now[field.group]
		)
	if looked != fields:
		found = still_due(found, looked)
	if may_change:
		return Step(found, (), looked)
	return Step(
		replace(still_due(found, due), blocked=found.blocked),
		tuple(change for change in found.changes if change.field not in due),
		looked,
	)


def _reason(
	field: Field,
	values: Mapping[Field, Value],
	held: KimaiProjectRecord,
	numbers: Mapping[str, Collection[int]],
) -> str | None:
	"""Why this field cannot go, as far as it can be told without a request, or None."""
	match field:
		case Field.START | Field.END:
			start, end = values[Field.START], values[Field.END]
			# Neither of the two is known to be the right one, so none goes (ProjectValidator.php:48-54).
			return END_BEFORE_START if start and end and end < start else None
		case Field.NUMBER:
			return _number_reason(values[field], held, numbers)
		case Field.ORDER_NUMBER:
			return ORDER_NUMBER_TOO_LONG if len(values[field] or "") > ORDER_NUMBER_MAX else None
		case Field.ORDER_DATE:
			return None
		case _:
			# Without the right Kimai knows neither field and refuses the whole request (EntityFormTrait.php:28-55).
			if not held.budget_named:
				return TIME_RIGHT_MISSING
			return None if 0 <= values[Field.TIME_BUDGET] <= TIME_BUDGET_MAX else HOURS_OUT_OF_RANGE


def _number_reason(
	number: str, held: KimaiProjectRecord, numbers: Mapping[str, Collection[int]]
) -> str | None:
	if len(number) > NUMBER_MAX:
		return NUMBER_TOO_LONG
	# The rule of the names holds for this number and not for that of the order
	# (src/Validator/Constraints/NoSpecialCharacters.php and src/Entity/Project.php:185 at 2.78.0).
	if any(character in number for character in FORBIDDEN_IN_A_NAME):
		return NUMBER_CHARACTERS
	# A number the project has already is no change, whoever else has it (ProjectValidator.php:56-68).
	others = set(numbers.get(number.casefold(), ())) - {held.id}
	return NUMBER_TAKEN if others and held.number != number else None


def _held(record: KimaiProjectRecord, field: Field) -> Value:
	value = getattr(record, _HELD[field])
	# An empty text is as empty as none.
	return None if value == "" else value


def _date(value: object) -> date | None:
	# type() and not isinstance(): a datetime is a date to Python, and its day depends on a time zone.
	if value is not None and type(value) is not date:
		raise SyncRuleError(VALUE_UNREADABLE)
	return value


def _seconds(hours: object) -> int:
	"""Hours as seconds, to the minute, since Kimai shows hours and minutes: half a minute and more goes up, less goes
	down. A float is read as the decimal number it is written as, so 8.2 hours are 8:12 and not a fraction less."""
	if hours is None:
		return 0
	if type(hours) not in (int, float, Decimal):
		raise SyncRuleError(VALUE_UNREADABLE)
	exact = Decimal(str(hours))
	if not exact.is_finite():
		raise SyncRuleError(VALUE_UNREADABLE)
	return int((exact * 60).to_integral_value(ROUND_HALF_UP)) * 60


def _submitted(order: Order | None) -> bool:
	"""Only a submitted order counts: a draft may still change and a cancelled one is none any more."""
	if order is None:
		return False
	# Frappe hands out its own kind of int, so isinstance() here.
	if not isinstance(order.docstatus, int) or isinstance(order.docstatus, bool):
		raise SyncRuleError(VALUE_UNREADABLE)
	return order.docstatus == 1


def _text(value: object) -> str | None:
	"""A text without the space around it, None when nothing is left. What counts as space is what the forms of Kimai
	take off, or a number would differ from the stored one for ever: separators, control and format characters
	(StringUtil::trim of Symfony form 6.4.53)."""
	if value is None:
		return None
	if not isinstance(value, str):
		raise SyncRuleError(VALUE_UNREADABLE)
	start, end = 0, len(value)
	while start < end and _is_space(value[start]):
		start += 1
	while end > start and _is_space(value[end - 1]):
		end -= 1
	return value[start:end] or None


def _is_space(character: str) -> bool:
	return unicodedata.category(character) in ("Zs", "Zl", "Zp", "Cc", "Cf")
