"""The rules of the master data sync: what goes to Kimai for a customer, a project or an activity type of ERPNext,
and what a run does with the notes.

No Frappe import and standard library only, so every decision here is tested without a bench. The run
(stempelwerk.sync.run) reads the records and the settings of the site, asks here, and sends what these rules give.

What is sent is decided once, here: the name and whether Kimai shows the record, for a project its customer as well,
and nothing else. Kimai fills in the number, the country, the language, the currency and the time zone of a new
customer from its own configuration (src/Customer/CustomerService.php:55-62 at Kimai 2.74.0), and a change names only
what it sends (src/API/CustomerController.php:179), so those values are Kimai's from the create on and are never
overwritten.

A value that cannot be read with certainty raises `SyncRuleError` with a stable code and no value of the record in
its text: the record is then not sent, only reported."""

import dataclasses
import hashlib
import json
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum

from stempelwerk.mapping.rules import TARGET_DOCTYPES, MappingKind


class Kind(StrEnum):
	"""The kinds of master data the app writes to Kimai, in the order a run works them off: a project needs its
	customer in Kimai first (Assert\\NotNull on the customer of a project, src/Entity/Project.php:55-61 at 2.74.0),
	and an activity may belong to a project. The values are those of the kind of a Kimai Sync Item and of a Kimai
	Mapping, where they are stored, so they never change."""

	CUSTOMER = "Customer"
	PROJECT = "Project"
	ACTIVITY = "Activity"


# The name of a customer, a project and an activity in Kimai: 2 to 150 characters (Assert\Length(min: 2, max: 150),
# src/Entity/Customer.php:51, Project.php:68, Activity.php:65 at 2.74.0) without the characters of
# src/Validator/Constraints/NoSpecialCharacters.php:24-29 (Customer.php:49, Project.php:66, Activity.php:63).
# Symfony's Length counts characters, not bytes, as `len` does here; that it counts code points and not graphemes
# is its documented default and was not read in Symfony's source.
NAME_MIN = 2
NAME_MAX = 150
FORBIDDEN_IN_A_NAME = ("<", ">", '"', "=")

# Why a record is not sent, as stable codes for a log and for a note.
UNKNOWN_KIND = "unknown_kind"
NAME_BLANK = "name_blank"
NAME_TOO_SHORT = "name_too_short"
NAME_TOO_LONG = "name_too_long"
NAME_FORBIDDEN_CHARACTER = "name_forbidden_character"
VISIBLE_UNREADABLE = "visible_unreadable"
CUSTOMER_MISSING = "customer_missing"
CUSTOMER_UNEXPECTED = "customer_unexpected"

# Why a part of a record stays away from Kimai: the action it needs is switched off in the settings
# (stempelwerk.settings_rules.SYNC_ACTIONS). A create is a POST; taking over a record Kimai holds already sends
# nothing and is no create. An update is a PATCH that names the name of a record and, for a project, its customer.
# A hide is a PATCH that names `visible`, whether it hides the record or shows it again.
CREATE_SWITCHED_OFF = "create_switched_off"
UPDATE_SWITCHED_OFF = "update_switched_off"
HIDE_SWITCHED_OFF = "hide_switched_off"

# What takes a project of ERPNext out of use and so hides it in Kimai: the status Completed or Cancelled (the field
# `status` with the options Open, On hold, Completed and Cancelled, erpnext/projects/doctype/project/project.json:
# 114-122 at v16.61.0) and the value No of "Is Active" (the field `is_active` with the options Yes and No,
# project.json:137-142). A completed project is hidden as decided for the sync; one on hold is still in use, and so
# is one whose "Is Active" was never set, as ERPNext leaves the field of a new project empty.
HIDDEN_PROJECT_STATUSES = ("Completed", "Cancelled")
INACTIVE_PROJECT = "No"

# The failures of a call to Kimai that would repeat for every record behind it: a token Kimai refuses, a Kimai that
# does not answer, and an address or a token the client refuses before any request (the codes of
# stempelwerk.kimai.client.ErrorCode). A run ends at the first of them instead of asking once per note.
RUN_ENDING_CODES = frozenset(
	{
		"token_refused",
		"unreachable",
		"timeout",
		"tls",
		"insecure_address",
		"invalid_address",
		"invalid_token",
	}
)

# The code of a call Kimai refused for a missing permission (stempelwerk.kimai.client.ErrorCode), and how many
# notes in a row may meet it for the same call before the run leaves the rest of that kind. A token without a
# permission lacks it for every record, so a run that went on would ask Kimai once per note for the same answer; the
# number is that of the marking of the fetch (stempelwerk.kimai.export_rules.PERMISSION_REFUSALS), for the same
# reason: a team rule of Kimai may refuse one record and not the next, which a count of one would take for the
# whole.
PERMISSION_MISSING = "permission_missing"
PERMISSION_REFUSALS = 3

# The codes of a note a run passed over without asking Kimai anything (stempelwerk.sync.run): its kind is switched
# off, it is refused as before, or Kimai holds its values already. Such a note says nothing about a permission.
QUIET_CODES = frozenset({"switched_off", "refused_unchanged", "unchanged"})

# How much of the timeout of its job a run may use before it stops taking the next note. A note whose turn has come
# is finished, which is one request of the client's 15 seconds at most; the rest is left for the commit of the run.
# Whatever a run does not get to stays noted for the next one.
RUN_SHARE = 0.7


# How long the lock of the sync lives when its holder dies: never shorter than LOCK_FLOOR, and LOCK_MARGIN longer
# than the longest time the work under it may take, so that a living run never loses it (`lock_seconds`).
LOCK_FLOOR = 15 * 60
LOCK_MARGIN = 2 * 60


class SyncRuleError(ValueError):
	"""A record, or a note of one, that the rules cannot turn into something to send. `code` is one of the codes
	above; the text names the code alone, never a value of the record."""

	def __init__(self, code: str):
		self.code = code
		super().__init__(f"the master data sync cannot send this record: {code}")


def _kind(value: object) -> Kind:
	# A tuple, not the enum's own lookup: a value read from a note may be anything, a list among it, which cannot
	# be hashed.
	if not (isinstance(value, str) and value in tuple(Kind)):
		raise SyncRuleError(UNKNOWN_KIND)
	return Kind(value)


def doctype_of(kind: object) -> str:
	"""The DocType of ERPNext whose records a kind stands for, as the Kimai Mapping names it
	(stempelwerk.mapping.rules.TARGET_DOCTYPES)."""
	return TARGET_DOCTYPES[MappingKind(_kind(kind).value)]


def name_problem(name: object) -> str | None:
	"""Why Kimai would refuse this name, as a code, or None when it fits: a text of 2 to 150 characters after the
	spaces around it are cut off, without `<`, `>`, `"` and `=`. Anything that is no text is blank."""
	trimmed = name.strip() if isinstance(name, str) else ""
	if not trimmed:
		return NAME_BLANK
	if len(trimmed) < NAME_MIN:
		return NAME_TOO_SHORT
	if len(trimmed) > NAME_MAX:
		return NAME_TOO_LONG
	if any(character in trimmed for character in FORBIDDEN_IN_A_NAME):
		return NAME_FORBIDDEN_CHARACTER
	return None


def kimai_name(name: object) -> str:
	"""The name as it is sent to Kimai and compared with the names there: without the spaces around it. A name
	that does not fit raises with its problem; it is never shortened or cleaned to make it fit."""
	problem = name_problem(name)
	if problem is not None:
		raise SyncRuleError(problem)
	return name.strip()


def visible(
	kind: object, *, disabled: object = None, status: object = None, is_active: object = None
) -> bool:
	"""Whether the record is in use in ERPNext, which is whether Kimai shows it: a customer and an activity type
	unless they are disabled (the Check field `disabled` of both, erpnext/selling/doctype/customer/customer.json:
	266-270 and erpnext/projects/doctype/activity_type/activity_type.json:46-49 at v16.61.0), a project unless its
	status is Completed or Cancelled or its "Is Active" is No (HIDDEN_PROJECT_STATUSES, INACTIVE_PROJECT). The
	field of another kind is not read."""
	if _kind(kind) is Kind.PROJECT:
		# A tuple: a value read past the form may be a list, which cannot be hashed.
		return status not in HIDDEN_PROJECT_STATUSES and is_active != INACTIVE_PROJECT
	return str(disabled).strip() not in {"1", "True"}


def shown(in_use: bool, *, released_only: bool, released: bool, needed: bool = False) -> bool:
	"""Whether Kimai shows a record that has its mapping. It is shown while it is in use in ERPNext (`visible`)
	and, where only released records of its kind go to Kimai (`released_only`), while it is released as well: a
	record whose release is taken away is hidden, though it is in use. With every record of the kind going, or
	none, the release says nothing.

	`needed` keeps a customer shown that is not released itself: one that went to Kimai along with a released
	project stays shown while a project that Kimai shows belongs to it, since Kimai lists a project only under a
	visible customer and takes no new one under a hidden customer. A customer out of use is hidden all the
	same."""
	return in_use and (not released_only or released or needed)


@dataclass(frozen=True, slots=True)
class Payload:
	"""What is sent to Kimai for one record: the name, trimmed, whether Kimai shows the record, and for a project
	the Kimai id of its customer. There is no other field, so nothing else can be sent."""

	kind: Kind
	name: str
	visible: bool
	customer: int | None = None

	def values(self) -> dict:
		"""The fields of Kimai's form with their values, the customer only for a project."""
		sent = {"name": self.name, "visible": self.visible}
		if self.customer is not None:
			sent["customer"] = self.customer
		return sent


def payload(kind: object, name: object, *, visible: object, customer: object = None) -> Payload:
	"""The payload of a record, or `SyncRuleError` with the reason it has none: a name that does not fit Kimai, a
	`visible` that is no boolean, a project without the Kimai id of its customer, or a customer id on a kind that
	takes none."""
	kind = _kind(kind)
	trimmed = kimai_name(name)
	if type(visible) is not bool:
		raise SyncRuleError(VISIBLE_UNREADABLE)
	if kind is Kind.PROJECT:
		# type() and not isinstance(): True is an int to Python, but no id.
		if not (type(customer) is int and customer > 0):
			raise SyncRuleError(CUSTOMER_MISSING)
	elif customer is not None:
		raise SyncRuleError(CUSTOMER_UNEXPECTED)
	return Payload(kind=kind, name=trimmed, visible=visible, customer=customer)


def fingerprint(sent: Payload) -> str:
	"""A checksum of the kind and the values sent for a record: the same for the same values, another one as soon
	as one of them differs. A note keeps it for the values Kimai refused, so that the record is sent again only
	once it has changed. 64 characters of lower-case hex, which fit the field of a note."""
	canonical = json.dumps(
		{"kind": sent.kind.value, **sent.values()}, sort_keys=True, separators=(",", ":"), ensure_ascii=False
	)
	return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class Parts:
	"""Which parts of a change of a mapped record go to Kimai: `name`, the name and for a project its customer,
	and `visible`. `off` is the code of the action that is switched off and keeps a part that changed from Kimai,
	or None when every part that changed goes."""

	name: bool
	visible: bool
	off: str | None = None


def parts(sent: Payload, *, known: str | None, hidden: bool, update: bool, hide: bool) -> Parts:
	"""Which parts of what Kimai should hold (`sent`) differ from what it holds, and which of them the switches of
	the actions let through (`update`, `hide`).

	What Kimai holds is known by the fingerprint the mapping keeps (`known`) and by whether Kimai hid the record
	(`hidden`): the name and the customer changed when the fingerprint of the wanted values with the visibility
	Kimai has is another one, and the visibility changed when it is not the one Kimai has. A mapping without a
	fingerprint, one made by hand, says nothing about Kimai, so both parts count as changed. A change of both
	sends only the part whose action is on; the other one is named by `off`, the update first."""
	name_changed = not known or fingerprint(dataclasses.replace(sent, visible=not hidden)) != known
	visible_changed = not known or sent.visible == hidden
	off = None
	if name_changed and not update:
		off = UPDATE_SWITCHED_OFF
	elif visible_changed and not hide:
		off = HIDE_SWITCHED_OFF
	return Parts(name=name_changed and update, visible=visible_changed and hide, off=off)


def refusal_fingerprint(kind: object, code: str, facts: Mapping[str, object]) -> str:
	"""A checksum of a refusal that never reached Kimai: the kind of the record, the code of the reason and what
	the reason was about (`facts`), a name that does not fit or the customer a project waits for. A note keeps it,
	so that a run that meets the same refusal again says nothing, and one that meets another reports it. The same
	64 characters as `fingerprint`; a value that is no text or number is written as its text."""
	canonical = json.dumps(
		{"kind": _kind(kind).value, "code": code, "facts": dict(facts)},
		sort_keys=True,
		separators=(",", ":"),
		ensure_ascii=False,
		default=str,
	)
	return hashlib.sha256(canonical.encode()).hexdigest()


def in_order[Note](
	notes: Iterable[Note], *, kind: Callable[[Note], object], record: Callable[[Note], object]
) -> list[Note]:
	"""The notes in the order a run works them off: customers, then projects, then activities, and inside a kind
	by the name of the record, so that two runs take the same order. `kind` and `record` read both from a note;
	`record` may answer anything that sorts, a pair that puts one sort of note before another among it."""
	position = {member: index for index, member in enumerate(Kind)}
	return sorted(notes, key=lambda note: (position[_kind(kind(note))], record(note)))


@dataclass(frozen=True, slots=True)
class Adoption:
	"""Whether a record that has no mapping yet takes over a record of Kimai instead of being created there:
	`kimai_id` is the record to take over, or None. `ambiguous` says that several records of Kimai would do, in
	which case none is taken over and none is created either: a guess could tie the record to the wrong one, and a
	create would add one more of the same name."""

	kimai_id: int | None
	ambiguous: bool


def adoption(name: object, records: Iterable[tuple[int, str]], *, mapped: Collection[int]) -> Adoption:
	"""Which record of Kimai a new record of this name takes over: the one whose name is the same after the spaces
	around both are cut off, letter for letter, and whose id no Kimai Mapping of the kind names yet (`mapped`).
	`records` are the ids and names of the kind as Kimai lists them, hidden ones included.

	This is what keeps a record from being created twice: a run that stopped between the create in Kimai and the
	mapping on the site finds its own record again here."""
	wanted = kimai_name(name)
	free = [
		record_id
		for record_id, record_name in records
		if record_id not in mapped and record_name.strip() == wanted
	]
	if len(free) == 1:
		return Adoption(kimai_id=free[0], ambiguous=False)
	return Adoption(kimai_id=None, ambiguous=bool(free))


def refusals_in_a_row[Call](
	before: Mapping[Call, int], denied: Iterable[Call], codes: Iterable[object]
) -> dict[Call, int]:
	"""How many notes in a row, this one included, Kimai refused each call for a missing permission, given the
	counts `before` it. `denied` are the calls Kimai refused while the note was worked, each counted once per note:
	one as a rule, and for a project whose customer went ahead of it the call of the customer. Kimai checks another
	permission for each call, so each has a count of its own, and the refusal of one leaves the count of another
	as it is.

	`codes` are the codes of what became of the note. A note none of whose calls was refused starts every count
	again: a record Kimai took shows that the token's role holds a permission, and any other failure is not about
	one. A note that asked Kimai nothing (QUIET_CODES) says nothing either way and leaves the counts."""
	calls = list(dict.fromkeys(denied))
	if calls:
		return {**before, **{call: before.get(call, 0) + 1 for call in calls}}
	codes = list(codes)
	if codes and all(isinstance(code, str) and code in QUIET_CODES for code in codes):
		return dict(before)
	return {}


def refused_too_often[Call](refusals: Mapping[Call, int]) -> list[Call]:
	"""The calls Kimai refused for PERMISSION_REFUSALS notes in a row or more, by the counts of
	`refusals_in_a_row`: what the token lacks for every record, and not for one of them."""
	return [call for call, count in refusals.items() if count >= PERMISSION_REFUSALS]


def ends_run(code: object) -> bool:
	"""Whether a run ends after a note: at a failure with a code the next note would meet as well
	(RUN_ENDING_CODES). A missing permission does not end it: Kimai decides it per call and per record, and a call
	it refuses again and again takes only its kind out of the run (`refused_too_often`)."""
	return isinstance(code, str) and code in RUN_ENDING_CODES


def lock_seconds(timeouts: Iterable[float]) -> int:
	"""The lifetime of the lock of the sync in whole seconds, given the timeouts of what may hold it: those of the
	queues a job of the sync runs in, or the time a request may take. The queue stops a job at its timeout, so a
	lock that lives LOCK_MARGIN longer than the longest of them is never lost by a run that still works, however
	high a site sets its timeouts; LOCK_FLOOR is the least it lives."""
	longest = max(timeouts, default=0)
	return max(LOCK_FLOOR, -int(-longest // 1) + LOCK_MARGIN)


def deadline(begun: float, job_timeout: float) -> float:
	"""The reading of the run's clock at which it stops taking the next note: RUN_SHARE of the timeout of its job,
	counted from the start of the run."""
	return begun + RUN_SHARE * job_timeout


def out_of_time(now: float, until: float | None) -> bool:
	"""Whether the clock has reached the deadline of the run; a run without one never is out of time."""
	return until is not None and now >= until
