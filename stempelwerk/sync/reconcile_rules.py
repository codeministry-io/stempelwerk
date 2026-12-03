"""The rules of the reconciliation: which customers, projects and activity types of ERPNext are the records Kimai
holds already, which ones Kimai lacks, and which ones stay open because the names do not say it with certainty.

No Frappe import and standard library only, so every decision here is tested without a bench. The site
(stempelwerk.sync.reconcile) reads the records of both sides and the Kimai Mappings, asks `plan`, shows the plan and
carries it out with the steps of the run.

A name matches when it is the same letter for letter after the spaces around both are cut off, as the run compares a
name before it takes a record over (stempelwerk.sync.rules.adoption): upper and lower case count, and nothing else is
cleaned. A record is mapped only when its name leads to exactly one record of the other side; everything else stays
open with a reason and is neither mapped nor created:

- several records of Kimai have the name, a mapped one among them or not (AMBIGUOUS_NAME);
- several records of ERPNext have the name (SEVERAL_RECORDS): two customers may share a customer name, and two
  projects of one customer a project name;
- the one record of Kimai with the name is mapped to another record already (ALREADY_MAPPED). The run would create
  a namesake beside it; the reconciliation, which a person looks through, leaves that to the person;
- a record of Kimai that no record of ERPNext names is FOREIGN: it is reported and never mapped, changed or hidden.

Who takes part is decided as the run decides it. A kind whose mode is Off takes no part at all. Of a kind that goes
as "Released only" the released records take part and no other, except the customer of a project that takes part:
Kimai has no project without its customer. Such a customer is mapped or created only when the plan maps or creates
a project of it; while all of them are left open, the customer takes no part either. A record that has its mapping
is done and not looked at. A record out of use in ERPNext is neither mapped nor created (a Kimai Mapping refuses a
target out of use, and the run creates no record only to hide it). A record that takes no part is not listed, and a
record of Kimai that only such a record names is foreign.

A project is compared only with the projects of the customer of Kimai that its own customer is mapped to, or will be
mapped to by this plan; under a customer the plan creates there is no project yet, so the project is created too.
Of the activities of Kimai only the global ones take part, as an Activity Type of ERPNext belongs to no project.

A hidden record of Kimai that matches is mapped and stays hidden: the plan changes no record Kimai holds. The next
save of the record in ERPNext brings Kimai in line (stempelwerk.sync.run).

With Create in Kimai switched off a record Kimai lacks is left open with that reason; mapping sends nothing and goes
on."""

import dataclasses
import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from stempelwerk.settings_rules import SyncMode
from stempelwerk.sync import result as sync_result
from stempelwerk.sync import rules
from stempelwerk.sync.rules import Kind

type Translate = Callable[[str], str]

# Why a record is left open, beyond the problems of a name (rules.name_problem). The second group are the codes of
# the run for the same reasons (stempelwerk.sync.run), written out because that module is no pure one; a test holds
# the two together.
FOREIGN = "foreign"
ALREADY_MAPPED = "already_mapped"
SEVERAL_RECORDS = "several_records"

AMBIGUOUS_NAME = "ambiguous_name"
CREATE_SWITCHED_OFF = rules.CREATE_SWITCHED_OFF
PROJECT_WITHOUT_CUSTOMER = "project_without_customer"
CUSTOMER_SWITCHED_OFF = "customer_switched_off"
CUSTOMER_NOT_SYNCED = "customer_not_synced"
CUSTOMER_AMBIGUOUS = "customer_ambiguous"

# What stands for the customer of Kimai of a project whose customer the plan creates: no record of Kimai has it as
# its customer.
_NEW = "new"


@dataclass(frozen=True, slots=True)
class Record:
	"""A record of ERPNext: the name of its document, the name a person reads, which is the name Kimai gets, whether
	it is in use (rules.visible), whether it is released for Kimai, and for a project the document name of its
	customer."""

	record: str
	name: object
	in_use: bool = True
	released: bool = False
	customer: str | None = None


@dataclass(frozen=True, slots=True)
class Held:
	"""A record as Kimai holds it: its id, its name, whether Kimai shows it, and its parent: the customer of a
	project, the project of an activity, None for a customer and for a global activity."""

	id: int
	name: str
	visible: bool = True
	parent: int | None = None


@dataclass(frozen=True, slots=True)
class Side:
	"""One kind as the two systems hold it: the mode the settings give the kind, its records of ERPNext, its records
	of Kimai, and the Kimai Mappings of the kind, the record of ERPNext by the id of Kimai."""

	mode: SyncMode
	records: tuple[Record, ...] = ()
	held: tuple[Held, ...] = ()
	mapped: Mapping[int, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Row:
	"""One record of a plan. A record to map names both sides, one to create the record of ERPNext alone, and one
	left open the side it is of with the reason: `record` and `name` for ERPNext, `kimai_id` and `kimai_name` for
	Kimai. `hidden` says that Kimai hides the record, `customer` names the customer of a project in ERPNext.
	`kimai_customer` is the id of the customer of Kimai a project is mapped or created under: the one a mapping
	gives its customer, or the one this plan maps its customer to; it is None while the plan creates that customer,
	which has no id yet, and for every other row."""

	record: str | None = None
	name: object = None
	kimai_id: int | None = None
	kimai_name: str | None = None
	hidden: bool = False
	customer: str | None = None
	reason: str | None = None
	kimai_customer: int | None = None


@dataclass(frozen=True, slots=True)
class KindPlan:
	"""What the reconciliation would do with one kind: the records to map, each in the order of the document names,
	the ones to create in Kimai, and the ones left open, those of ERPNext before those of Kimai. A kind that is
	switched off takes no part and lists nothing. `left` counts the rows a part of a plan leaves out of the three
	lists, in that order (`Plan.first`)."""

	kind: Kind
	takes_part: bool
	map: tuple[Row, ...] = ()
	create: tuple[Row, ...] = ()
	open: tuple[Row, ...] = ()
	left: tuple[int, int, int] = (0, 0, 0)

	@property
	def writes(self) -> int:
		"""How many records carrying the plan out would map or create."""
		return len(self.map) + len(self.create)


@dataclass(frozen=True, slots=True)
class Plan:
	"""The plan of the three kinds, in the order it is carried out: a project needs its customer first. `along` are
	the customers the plan maps or creates for a project alone: they do not go to Kimai by their own right, and
	a part of the plan holds one only beside a project of its own (`first`)."""

	kinds: tuple[KindPlan, ...]
	along: frozenset[str] = frozenset()

	def of(self, kind: object) -> KindPlan:
		for one in self.kinds:
			if one.kind == kind:
				return one
		raise LookupError(f"no kind of the reconciliation: {kind!r}")

	@property
	def writes(self) -> int:
		return sum(one.writes for one in self.kinds)

	@property
	def left(self) -> int:
		"""How many records to map or to create a part of a plan leaves out (`first`)."""
		return sum(one.left[0] + one.left[1] for one in self.kinds)

	def first(self, limit: int) -> Plan:
		"""The part of the plan that one answer lists and one confirmation carries out: of each list its first
		`limit` rows, in the order of the plan. A site may hold thousands of records and an answer lists a bounded
		number of them, so the part is the plan a person sees, and nothing else is written.

		A project whose customer this plan maps or creates stands in the part only when that customer does: a
		project never goes before its customer, and what a row says about the customer of Kimai it goes under is
		true of the part. The projects that wait make room for the next ones. A customer that is in the plan only
		because a project needs it (`along`) stands in the part only when one of its projects does: Kimai would
		otherwise get a customer nobody released and no project under it, as with a whole plan (`_idle`). It waits
		with its projects and leaves its place empty. What a part leaves out is counted
		per list (`KindPlan.left`) and is in the plan that is made once the part was carried out, since a record
		that has its mapping is no longer part of one."""
		waiting: set[str] = set()
		kinds = []
		for one in self.kinds:
			ready = [[row for row in rows if row.customer not in waiting] for rows in (one.map, one.create)]
			lists = [tuple(rows[:limit]) for rows in (*ready, one.open)]
			if one.kind is Kind.CUSTOMER:
				kept = {row.record for rows in lists[:2] for row in rows}
				waiting = {row.record for row in (*one.map, *one.create)} - kept
			left = tuple(
				len(rows) - len(part)
				for rows, part in zip((one.map, one.create, one.open), lists, strict=True)
			)
			kinds.append(dataclasses.replace(one, map=lists[0], create=lists[1], open=lists[2], left=left))
		served = {
			row.customer for one in kinds if one.kind is Kind.PROJECT for row in (*one.map, *one.create)
		}
		idle = self.along - served
		return Plan(
			tuple(_without(one, idle) if one.kind is Kind.CUSTOMER else one for one in kinds), self.along
		)

	@property
	def digest(self) -> str:
		"""A checksum of the whole plan, every row of every list: the same for the same plan, another one as soon
		as a record is mapped, created or left open differently, or a project would go under another customer of
		Kimai. The confirmation names it, so that what is carried out is what was shown. Of a part of a plan
		(`first`) it covers the rows of the part and none it leaves out, nor their number: a part is carried out
		as it was shown whatever became of the records behind it. 64 characters of lower-case hex."""
		canonical = json.dumps(
			[
				[one.kind.value, one.takes_part]
				+ [[dataclasses.astuple(row) for row in rows] for rows in (one.map, one.create, one.open)]
				for one in self.kinds
			],
			separators=(",", ":"),
			ensure_ascii=False,
			default=str,
		)
		return hashlib.sha256(canonical.encode()).hexdigest()


def _without(one: KindPlan, idle: frozenset) -> KindPlan:
	"""A part of the plan of the customers without those that wait for their projects, counted into what the part
	leaves out of each list."""
	kept = [tuple(row for row in rows if row.record not in idle) for rows in (one.map, one.create)]
	left = (
		one.left[0] + len(one.map) - len(kept[0]),
		one.left[1] + len(one.create) - len(kept[1]),
		one.left[2],
	)
	return dataclasses.replace(one, map=kept[0], create=kept[1], left=left)


def plan(customers: Side, projects: Side, activities: Side, *, create: bool) -> Plan:
	"""The plan for the three kinds as the two systems hold them. `create` says whether Create in Kimai is switched
	on (stempelwerk.settings_rules.SYNC_CREATE)."""
	going = _going(projects)
	needed = frozenset(project.customer for project in going if project.customer)
	customer_plan = _plain(Kind.CUSTOMER, customers, create, needed)
	project_plan = _projects(projects, going, customers, customer_plan, create)
	idle = _idle(customers, customer_plan, project_plan)
	if idle:
		# Each of them was the one record of its name, so no other customer and no project is decided differently
		# without it: the projects were compared with it, and all of its own are left open.
		customer_plan = _plain(Kind.CUSTOMER, customers, create, needed - idle)
	globals_only = dataclasses.replace(
		activities, held=tuple(held for held in activities.held if held.parent is None)
	)
	own = {record.record for record in _going(customers)}
	along = frozenset(
		row.record for row in (*customer_plan.map, *customer_plan.create) if row.record not in own
	)
	return Plan((customer_plan, project_plan, _plain(Kind.ACTIVITY, globals_only, create)), along)


def _idle(customers: Side, customer_plan: KindPlan, project_plan: KindPlan) -> frozenset:
	"""The customers the plan would map or create only for a project, although it writes none of their projects:
	every project they would go along with is left open for a reason of its own. Kimai would get a customer nobody
	released and no project under it, so they take no part. A customer that is left open itself stays listed:
	nothing is written for it, and its reason is the one its projects wait for."""
	served = {row.customer for row in (*project_plan.map, *project_plan.create)}
	own = {record.record for record in _going(customers)}
	return frozenset(
		row.record
		for row in (*customer_plan.map, *customer_plan.create)
		if row.record not in served and row.record not in own
	)


def _going(side: Side, needed: frozenset = frozenset()) -> list[Record]:
	"""The records of ERPNext of a kind that take part, in the order of their document names: in use, without a
	mapping, and released where only released ones go, or needed as the customer of a project that takes part."""
	if side.mode is SyncMode.OFF:
		return []
	done = set(side.mapped.values())
	return sorted(
		(
			record
			for record in side.records
			if record.record not in done
			and record.in_use
			and (side.mode is SyncMode.ALL or record.released or record.record in needed)
		),
		key=lambda record: record.record,
	)


def _plain(kind: Kind, side: Side, create: bool, needed: frozenset = frozenset()) -> KindPlan:
	"""The plan of a kind whose records have no parent to compare under: customers and global activities."""
	if side.mode is SyncMode.OFF:
		return KindPlan(kind, False)
	return _matched(
		kind, side, [(record, None) for record in _going(side, needed)], [], lambda held: None, create
	)


def _projects(
	side: Side, going: list[Record], customers: Side, customer_plan: KindPlan, create: bool
) -> KindPlan:
	if side.mode is SyncMode.OFF:
		return KindPlan(Kind.PROJECT, False)
	known: dict[str, list[int]] = {}
	for kimai_id, record in customers.mapped.items():
		known.setdefault(record, []).append(kimai_id)
	to_map = {row.record: row.kimai_id for row in customer_plan.map}
	to_create = {row.record for row in customer_plan.create}
	scoped, opened = [], []
	for project in going:
		scope, reason = _customer_scope(project.customer, known, to_map, to_create, customers.mode)
		if reason:
			opened.append(_open(project, reason))
		else:
			scoped.append((project, scope))
	return _matched(Kind.PROJECT, side, scoped, opened, lambda held: held.parent, create)


def _customer_scope(
	customer: str | None, known: dict[str, list[int]], to_map: dict, to_create: set, mode: SyncMode
) -> tuple[object, str | None]:
	"""Under which customer of Kimai a project is compared, or why it is left open: its customer has one mapping,
	will get one by this plan, or will be created by it; a customer that is left open itself, takes no part or is
	mapped to several customers of Kimai leaves the project open."""
	if not customer:
		return None, PROJECT_WITHOUT_CUSTOMER
	ids = known.get(customer, [])
	if len(ids) > 1:
		return None, CUSTOMER_AMBIGUOUS
	if ids:
		return ids[0], None
	if customer in to_map:
		return to_map[customer], None
	if customer in to_create:
		return (_NEW, customer), None
	return None, CUSTOMER_SWITCHED_OFF if mode is SyncMode.OFF else CUSTOMER_NOT_SYNCED


def _open(record: Record, reason: str) -> Row:
	return Row(record=record.record, name=record.name, customer=record.customer, reason=reason)


def _matched(
	kind: Kind,
	side: Side,
	scoped: list[tuple[Record, object]],
	opened: list[Row],
	scope_of: Callable[[Held], object],
	create: bool,
) -> KindPlan:
	"""Compare the records of ERPNext that take part, each under its scope, with the records of Kimai under
	theirs. `opened` are the records left open before any name was compared."""
	claims: dict[tuple, list[Record]] = {}
	for record, scope in scoped:
		problem = rules.name_problem(record.name)
		if problem:
			opened.append(_open(record, problem))
		else:
			claims.setdefault((scope, record.name.strip()), []).append(record)
	found: dict[tuple, list[Held]] = {}
	for held in sorted(side.held, key=lambda held: held.id):
		found.setdefault((scope_of(held), held.name.strip()), []).append(held)

	mapped, created, taken = [], [], set()
	for key, claimants in claims.items():
		there = found.get(key, [])
		reason = _undecided(claimants, there, side.mapped, create)
		record = claimants[0]
		# The scope of a project is the customer of Kimai it goes under, unless the plan creates that customer.
		under = key[0] if isinstance(key[0], int) else None
		if reason:
			opened.extend(_open(claimant, reason) for claimant in claimants)
		elif there:
			taken.add(there[0].id)
			mapped.append(
				Row(
					record=record.record,
					name=key[1],
					kimai_id=there[0].id,
					kimai_name=there[0].name,
					hidden=not there[0].visible,
					customer=record.customer,
					kimai_customer=under,
				)
			)
		else:
			created.append(
				Row(record=record.record, name=key[1], customer=record.customer, kimai_customer=under)
			)
	theirs = []
	for key, there in found.items():
		for held in there:
			if held.id in side.mapped or held.id in taken:
				continue
			if len(there) > 1:
				reason = AMBIGUOUS_NAME
			elif len(claims.get(key, ())) > 1:
				reason = SEVERAL_RECORDS
			else:
				reason = FOREIGN
			theirs.append(Row(kimai_id=held.id, kimai_name=held.name, hidden=not held.visible, reason=reason))
	opened = sorted(opened, key=lambda row: row.record) + sorted(theirs, key=lambda row: row.kimai_id)
	return KindPlan(kind, True, tuple(mapped), tuple(created), tuple(opened))


def _undecided(
	claimants: list[Record], there: list[Held], mapped: Mapping[int, str], create: bool
) -> str | None:
	"""Why the records of ERPNext of one name are left open, or None when the one record is mapped or created."""
	if len(claimants) > 1:
		return SEVERAL_RECORDS
	if len(there) > 1:
		return AMBIGUOUS_NAME
	if there:
		return ALREADY_MAPPED if there[0].id in mapped else None
	return None if create else CREATE_SWITCHED_OFF


def reason_text(code: object, _: Translate) -> str:
	"""Why a record is left open, for a person, by the code of the reason. The reasons the run knows as well keep
	the sentence of the run (stempelwerk.sync.result.record_text); each sentence stands in its own `_()` call, so
	the translation guard and Frappe's extraction both see it."""
	match code:
		case "foreign":
			return _(
				"No record of ERPNext that takes part has this name. The record of Kimai is left as it is; map "
				"it by hand if it belongs to a record of ERPNext."
			)
		case "already_mapped":
			return _(
				"The record of Kimai with this name is mapped to another record already, so nothing was mapped "
				"and no second record of the name was created. Rename one of the two, or create the record in "
				"Kimai and map it by hand."
			)
		case "several_records":
			return _(
				"Several records of ERPNext have this name, so it is open which of them the record of Kimai "
				"belongs to. Map them by hand or rename them."
			)
		case "customer_not_synced":
			return _(
				"The customer of the project is left open itself or takes no part, so the project is left open "
				"as well."
			)
	return sync_result.record_text(code, _)
