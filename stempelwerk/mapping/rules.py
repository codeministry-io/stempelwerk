"""The mapping of Kimai customers, projects, activities and users to ERPNext documents, as a pure decision.

The site keeps one Kimai Mapping record per Kimai thing; this module takes those records as plain rows and decides,
for one Kimai entry, which ERPNext customer, project, activity type and employee it belongs to, or which parts are
not mapped yet. The module is pure, standard library only, without I/O, logging or state.

Nothing here guesses a target: a part without a mapping row stays empty and is named as missing, and an entry is
billable only when nothing required is missing. Texts for people are not written here; the Frappe layer turns the
missing parts into translated sentences.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType

from stempelwerk.kimai.records import KimaiEntry


class MappingKind(StrEnum):
	"""What a mapping row maps. The values are the select options of the Kimai Mapping DocType, and the order of
	definition is the fixed order in which missing parts are listed and stored."""

	CUSTOMER = "Customer"
	PROJECT = "Project"
	ACTIVITY = "Activity"
	USER = "User"


# The position of each kind, so every list of kinds comes out in the same order whatever order it was built in.
_ORDER = {kind: position for position, kind in enumerate(MappingKind)}

# Kinds in the stored reason are joined with a comma: no select option contains one, so the reason splits exactly.
_SEPARATOR = ","


class MappingError(ValueError):
	"""A mapping row, table, kind or stored reason that cannot be read with certainty."""


def _kind(value: object) -> MappingKind:
	try:
		return MappingKind(value)
	except ValueError:
		raise MappingError(f"kind must be one of {', '.join(MappingKind)}, got {value!r}") from None


def _kimai_id(value: object) -> int:
	# type() and not isinstance(): True is an int in Python, but no Kimai id.
	if type(value) is not int or value < 1:
		raise MappingError(f"Kimai id must be a positive whole number, got {value!r}")
	return value


# The ERPNext DocType a row of each kind points at. The Kimai Mapping record derives its target DocType from here and
# never takes it from the request, so a row of one kind cannot point at a document of another.
TARGET_DOCTYPES: Mapping[MappingKind, str] = MappingProxyType(
	{
		MappingKind.CUSTOMER: "Customer",
		MappingKind.PROJECT: "Project",
		MappingKind.ACTIVITY: "Activity Type",
		MappingKind.USER: "Employee",
	}
)

# A Kimai id as a form or the REST API may send it: ASCII digits without a leading zero. int() would also take
# "012", "1_2" or the digits of other scripts, and each of those would give the same Kimai thing a second name.
_DIGITS = re.compile(r"[1-9][0-9]*")


def target_doctype(kind: object) -> str:
	"""The ERPNext DocType a mapping row of this kind points at."""
	return TARGET_DOCTYPES[_kind(kind)]


def document_name(connection_id: str, kind: object, kimai_id: object) -> str:
	"""The name a new Kimai Mapping record of a connection gets. A record made before a site knew connections keeps
	the name it has, `{kind}-{kimai_id}`; it is found by its key (stempelwerk.keys.mapping_key), not by its name.

	The name is the primary key of the table, so carrying every part in it makes the database itself refuse a
	second row for the same Kimai thing, whatever path the row takes into the table."""
	return f"{connection_id}-{_kind(kind)}-{_kimai_id(kimai_id)}"


def read_kimai_id(value: object) -> int:
	"""A Kimai id as a form or the REST API sends it, as a whole number, or MappingError."""
	if isinstance(value, str) and _DIGITS.fullmatch(value.strip()):
		return int(value.strip())
	return _kimai_id(value)


@dataclass(frozen=True, slots=True)
class MappingRow:
	"""One Kimai Mapping record: the Kimai thing of a kind and id, and the name of the ERPNext document it maps to."""

	kind: MappingKind
	kimai_id: int
	target: str

	def __post_init__(self):
		# The site reads the kind as the plain string of the select field; it is checked and held as the enum.
		object.__setattr__(self, "kind", _kind(self.kind))
		_kimai_id(self.kimai_id)
		if not isinstance(self.target, str) or not self.target.strip():
			# A row without a target maps to nothing; keeping it would make an entry look mapped that is not.
			raise MappingError(
				f"target of {self.kind} {self.kimai_id} must name an ERPNext document, got {self.target!r}"
			)


@dataclass(frozen=True)
class MappingTable:
	"""Every mapping row of one connection, each Kimai thing at most once.

	The rows are held in the fixed order of the kinds and then by Kimai id, so two tables with the same rows are
	equal however the site happened to read them."""

	rows: tuple[MappingRow, ...]
	_targets: Mapping[tuple[MappingKind, int], str] = field(init=False, repr=False, compare=False)

	def __post_init__(self):
		targets: dict[tuple[MappingKind, int], str] = {}
		for row in self.rows:
			key = (row.kind, row.kimai_id)
			if key in targets:
				# One Kimai thing maps to exactly one ERPNext document; picking one of two rows would be a guess,
				# even when both name the same target, because the next change to either would split them.
				raise MappingError(f"{row.kind} {row.kimai_id} is mapped more than once")
			targets[key] = row.target
		ordered = tuple(sorted(self.rows, key=lambda row: (_ORDER[row.kind], row.kimai_id)))
		object.__setattr__(self, "rows", ordered)
		object.__setattr__(self, "_targets", MappingProxyType(targets))

	@classmethod
	def from_rows(cls, rows: Iterable[tuple[object, object, object]]) -> MappingTable:
		"""The table from plain (kind, Kimai id, target) rows, as the site reads them from Kimai Mapping."""
		return cls(tuple(MappingRow(kind, kimai_id, target) for kind, kimai_id, target in rows))  # type: ignore[arg-type]

	def target_of(self, kind: MappingKind, kimai_id: int) -> str | None:
		"""The ERPNext name the Kimai thing maps to, or None when it is not mapped."""
		return self._targets.get((kind, kimai_id))

	def with_mapping(self, kind: MappingKind | str, kimai_id: int, target: str) -> MappingTable:
		"""A new table with one more row; the table itself stays as it is."""
		return MappingTable((*self.rows, MappingRow(kind, kimai_id, target)))  # type: ignore[arg-type]


@dataclass(frozen=True, slots=True)
class MissingPart:
	"""A part of an entry that is not mapped: enough for the page to name it and to offer exactly that mapping."""

	kind: MappingKind
	kimai_id: int
	kimai_name: str


@dataclass(frozen=True, slots=True)
class MappingResult:
	"""Where one entry belongs in ERPNext. A target is None when its part is not mapped."""

	entry_id: int
	customer: str | None
	project: str | None
	activity_type: str | None
	employee: str | None
	# In the fixed order of the kinds; empty when the entry is mapped.
	missing: tuple[MissingPart, ...]

	@property
	def mapped(self) -> bool:
		return not self.missing

	@property
	def reason(self) -> str:
		return missing_reason(self.missing)


def resolve(entry: KimaiEntry, table: MappingTable, *, employee_required: bool) -> MappingResult:
	"""Where the entry belongs in ERPNext, and every part that keeps it from being billed.

	`employee_required` is the site's setting and has no default: a company without Employee records must still be
	able to bill, and this module must not assume which kind of company it serves."""
	# The user is named as Kimai shows it (alias, else username), so the page names the person one recognises.
	parts = {
		MappingKind.CUSTOMER: (entry.project.customer.id, entry.project.customer.name),
		MappingKind.PROJECT: (entry.project.id, entry.project.name),
		MappingKind.ACTIVITY: (entry.activity.id, entry.activity.name),
		MappingKind.USER: (entry.user.id, entry.user.display_name),
	}
	return resolve_parts(entry.id, parts, table, employee_required=employee_required)


def resolve_parts(
	entry_id: int,
	parts: Mapping[MappingKind, tuple[int, str]],
	table: MappingTable,
	*,
	employee_required: bool,
) -> MappingResult:
	"""Where an entry belongs, from the Kimai id and name of each of its parts by kind rather than from the entry.

	A Timesheet keeps these parts as its Kimai references, so a mapping saved later is applied to it without asking
	Kimai again, by exactly the decision the fetch makes. Every kind must be given once: a part left out would read
	as unmapped and could not be told apart from one that is."""
	if set(parts) != set(MappingKind):
		raise MappingError(
			f"the parts of entry {entry_id} must name every kind once: {', '.join(MappingKind)}"
		)
	targets: dict[MappingKind, str | None] = {}
	missing: list[MissingPart] = []
	# In the fixed order of the kinds, whatever order the caller built the parts in.
	for kind in MappingKind:
		kimai_id, kimai_name = parts[kind]
		target = table.target_of(kind, kimai_id)
		targets[kind] = target
		required = kind is not MappingKind.USER or employee_required
		if target is None and required:
			missing.append(MissingPart(kind, kimai_id, kimai_name))
	return MappingResult(
		entry_id=entry_id,
		customer=targets[MappingKind.CUSTOMER],
		project=targets[MappingKind.PROJECT],
		activity_type=targets[MappingKind.ACTIVITY],
		# A mapped user still names the employee when employees are not required; the Timesheet may carry it.
		employee=targets[MappingKind.USER],
		missing=tuple(missing),
	)


def missing_reason(parts: Iterable[MissingPart]) -> str:
	"""The value of the Timesheet field "missing part": the missing kinds joined in the fixed order, or ''.

	Only the kinds are stored, so the site filters with a plain comparison; the Kimai ids and names stay on the
	entry and are read from there."""
	kinds = sorted({part.kind for part in parts}, key=_ORDER.__getitem__)
	return _SEPARATOR.join(kinds)


# The stored "missing part" of an entry whose parts are all mapped, but whose mapped project belongs to another
# ERPNext customer than its mapped customer: keeping it would put one customer's hours on another customer's
# project. It holds no comma, so it never reads as a list of kinds, and it is no kind itself.
PROJECT_OF_OTHER_CUSTOMER = "Project of other Customer"


# The stored "missing part" of an entry that is mapped to a project or an employee of a company other than the one of
# its connection, or to a customer ERPNext restricts to other companies. A Timesheet stays with the company of its connection, so the foreign record is left off it.
PROJECT_OF_OTHER_COMPANY = "Project of other Company"
EMPLOYEE_OF_OTHER_COMPANY = "Employee of other Company"
CUSTOMER_OF_OTHER_COMPANY = "Customer of other Company"
_CONFLICTS = MappingProxyType(
	{
		PROJECT_OF_OTHER_CUSTOMER: (MappingKind.CUSTOMER, MappingKind.PROJECT),
		PROJECT_OF_OTHER_COMPANY: (MappingKind.PROJECT,),
		EMPLOYEE_OF_OTHER_COMPANY: (MappingKind.USER,),
		CUSTOMER_OF_OTHER_COMPANY: (MappingKind.CUSTOMER,),
	}
)


def of_other_company(company: str, record_company: str | None) -> bool:
	"""Whether a mapped record names a company other than the one of the connection. One without a company, or one
	that is gone, names none."""
	return bool(record_company) and record_company != company


def project_conflicts(result: MappingResult, project_customer: str | None) -> bool:
	"""Whether the mapped project names a customer other than the mapped customer. A project without a customer
	contradicts none: ERPNext does not require one, and the Timesheet takes the customer of the mapping."""
	if result.customer is None or result.project is None or not project_customer:
		return False
	return project_customer != result.customer


def parse_missing_reason(text: str) -> tuple[MappingKind, ...]:
	"""The kinds of a stored "missing part", refusing any value `missing_reason` would not have written.

	A conflict reads as the kinds whose mappings a person corrects."""
	if text == "":
		return ()
	if text in _CONFLICTS:
		return _CONFLICTS[text]
	try:
		kinds = tuple(MappingKind(value) for value in text.split(_SEPARATOR))
	except ValueError:
		raise MappingError(f"missing part {text!r} names no known kind") from None
	if missing_reason(MissingPart(kind, 1, "") for kind in kinds) != text:
		# Out of order or repeated: not written by this module, so not trusted to filter what may be billed.
		raise MappingError(f"missing part {text!r} is not in the fixed order of the kinds")
	return kinds


def completed_by(
	entries: Iterable[KimaiEntry],
	table: MappingTable,
	kind: MappingKind | str,
	kimai_id: int,
	*,
	employee_required: bool,
) -> tuple[KimaiEntry, ...]:
	"""The entries, in their order, that become fully mapped once the given Kimai thing is mapped.

	An entry lists each kind at most once among its missing parts, so it is completed exactly when that one part is
	all it lacks; the target the mapping will name does not change which entries those are."""
	kind = _kind(kind)
	kimai_id = _kimai_id(kimai_id)
	completed = []
	for entry in entries:
		missing = resolve(entry, table, employee_required=employee_required).missing
		if [(part.kind, part.kimai_id) for part in missing] == [(kind, kimai_id)]:
			completed.append(entry)
	return tuple(completed)
