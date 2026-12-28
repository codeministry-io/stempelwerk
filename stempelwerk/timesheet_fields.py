"""The fields Stempelwerk adds to the stock DocType Timesheet, and the values it keeps in them.

Each finished Kimai time entry becomes one draft Timesheet with one row. The Kimai id on that Timesheet is what
makes a repeated fetch find the Timesheet it made before instead of making a second one; the other fields carry
whether the entry is mapped, whether it still matches Kimai and whether Kimai knows it as exported. What ERPNext
does with the Timesheet afterwards is not stored here, so it can never disagree with ERPNext.

Nobody edits these fields in the desk, and a duplicated or amended Timesheet leaves them behind. install.py
registers them in CUSTOM_FIELDS and sets their module, so install, migrate and uninstall handle them. The module is
pure, standard library only, so it is tested without a bench."""

import hashlib
import json
import re
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from stempelwerk.kimai.records import KimaiEntry
from stempelwerk.mapping.rules import MappingKind

DOCTYPE = "Timesheet"
# The last entry of field_order of Timesheet in ERPNext (erpnext/projects/doctype/timesheet/timesheet.json at
# v16.61.0), so the section of the app comes after every field of ERPNext, at the end of the last tab.
AFTER = "amended_from"

SECTION = "stempelwerk_section"
# The key of the entry is the only unique field: a Kimai id alone may come from two instances. Evidence for the type
# of both, Frappe v16.61.0:
# - frappe/database/schema.py, DbColumn.get_definition: Int is one of NOT_NULL_TYPES and gets NOT NULL DEFAULT 0,
#   so every Timesheet without a Kimai id would hold 0 and the second of them would break the unique index.
# - The same function makes a Data column nullable without a default, with UNIQUE when the field is unique.
# - frappe/model/document.py, BaseDocument.get_valid_dict: a unique field whose value is empty or blank is written
#   as None, so a Timesheet saved with '' stores NULL as well.
# - A unique index of MariaDB holds any number of NULLs, so every Timesheet that does not come from Kimai keeps an
#   empty Kimai id, and two Timesheets with the same Kimai id are refused by the database itself.
# The id is therefore stored as its decimal text; kimai_id_value and parse_kimai_id are the only ways in and out.
KIMAI_ID = "stempelwerk_kimai_id"
# Where the entry came from: the provider, such as Kimai, and the company whose connection fetched it. A person may
# change the company of a draft; this one stays what the fetch knew.
PROVIDER = "stempelwerk_provider"
COMPANY = "stempelwerk_company"
# The provider, the instance and the id of the entry in one text (stempelwerk.keys.entry_key), unique in the table.
ENTRY_KEY = "stempelwerk_entry_key"
STATE = "stempelwerk_state"
# The machine-readable reason of mapping.rules.missing_reason, such as "Project,User".
MISSING_PART = "stempelwerk_missing_part"
# Why a submitted Timesheet no longer matches Kimai (Stale); empty while it matches.
STALE = "stempelwerk_stale_reason"
LAST_SEEN = "stempelwerk_last_seen"
# Set when the fetch has stored the Timesheet and the entry is still to be marked as exported in Kimai.
EXPORT_PENDING = "stempelwerk_export_pending"
# When Kimai took the export mark the app set after the import; empty on an entry the app has not marked.
EXPORTED_AT = "stempelwerk_exported_at"
REFERENCES = "stempelwerk_kimai_references"


class State(StrEnum):
	"""Whether the mapping gives a fetched entry everything a Timesheet needs. The values are the select options
	of the state field and are stored, so they never change."""

	UNMAPPED = "Unmapped"
	MAPPED = "Mapped"


class Stale(StrEnum):
	"""Why a submitted Timesheet no longer matches Kimai. ERPNext refuses to edit or delete a submitted Timesheet,
	so the fetch cannot bring it up to date; it marks it instead, for the person who works with it. Kept apart from
	the state, which says only whether the entry is mapped. The values are the select options of the field and are
	stored, so they never change."""

	GONE = "Gone from Kimai"
	CHANGED = "Changed"


# Read-only for people, left behind by duplicate and amend, kept off printouts, and never offered for translation:
# the values are Kimai data or the words a person typed.
_COMMON = {"read_only": 1, "no_copy": 1, "print_hide": 1, "translatable": 0}
# Changed by the app on a submitted Timesheet as well: the fetch still sees its entry, and an export mark that Kimai
# did not take at once is settled by a later fetch, whatever a person did with the Timesheet meanwhile.
_AFTER_SUBMIT = {"allow_on_submit": 1}

# Every label, description and option is written out here, because the translation guard reads them from the source
# without running the module (stempelwerk/tests/translation_sources.py).
_FIELDS = (
	{
		"fieldname": SECTION,
		"fieldtype": "Section Break",
		"label": "Stempelwerk",
		"collapsible": 1,
		# An ordinary Timesheet shows no empty section of the app.
		"depends_on": f"eval:doc.{KIMAI_ID}",
		**_COMMON,
	},
	{
		"fieldname": KIMAI_ID,
		"fieldtype": "Data",
		"label": "Kimai ID",
		"description": "The ID of the time entry in Kimai. Empty on a Timesheet that does not come from Kimai.",
		# Written out: a site set up by an older version holds a 1, which a missing value would leave as it is.
		"unique": 0,
		**_COMMON,
	},
	{
		"fieldname": PROVIDER,
		"fieldtype": "Data",
		"label": "Provider",
		"description": "Where the record comes from, such as Kimai.",
		**_COMMON,
	},
	{
		"fieldname": COMPANY,
		"fieldtype": "Link",
		"label": "Imported for",
		"description": "The company whose connection fetched the time entry.",
		"options": "Company",
		# A reader limited to one company is limited by the company of the Timesheet itself, which a person may change.
		"ignore_user_permissions": 1,
		**_COMMON,
	},
	{
		"fieldname": ENTRY_KEY,
		"fieldtype": "Data",
		"label": "Entry Key",
		"description": "Names the provider, the instance and the ID of the time entry; no two Timesheets share it.",
		"unique": 1,
		"hidden": 1,
		**_COMMON,
	},
	{
		"fieldname": STATE,
		"fieldtype": "Select",
		"label": "Mapping State",
		"description": "Unmapped: a Kimai value has no mapping yet. Mapped: customer, project, activity type and employee are known.",
		# The empty first option keeps the state empty on a Timesheet a person creates in the desk.
		"options": "\nUnmapped\nMapped",
		**_COMMON,
	},
	{
		"fieldname": MISSING_PART,
		"fieldtype": "Data",
		"label": "Missing Mapping",
		"description": "The kinds of Kimai values without a mapping, such as Project,User. Empty when nothing is missing.",
		**_COMMON,
	},
	{
		"fieldname": STALE,
		"fieldtype": "Select",
		"label": "Stale Reason",
		"description": "Set on a submitted Timesheet that no longer matches Kimai. Gone from Kimai: the entry left the open set of Kimai. Changed: the entry or its mapping changed. The fetch clears the reason once Kimai matches it again.",
		"options": "\nGone from Kimai\nChanged",
		**_COMMON,
		**_AFTER_SUBMIT,
	},
	{
		"fieldname": LAST_SEEN,
		"fieldtype": "Datetime",
		"label": "Last Seen in Kimai",
		"description": "When a fetch from Kimai last returned the entry.",
		**_COMMON,
		**_AFTER_SUBMIT,
	},
	{
		"fieldname": EXPORT_PENDING,
		"fieldtype": "Check",
		"label": "Kimai Export Pending",
		"description": "The entry is stored here and still has to be marked as exported in Kimai after the import. The next fetch tries again.",
		**_COMMON,
		**_AFTER_SUBMIT,
	},
	{
		"fieldname": EXPORTED_AT,
		"fieldtype": "Datetime",
		"label": "Exported to Kimai",
		"description": "When Kimai took the export mark that Stempelwerk set after the import. Empty while the entry is not marked.",
		**_COMMON,
		**_AFTER_SUBMIT,
	},
	{
		# The ids and names of the entry's user, customer, project and activity and its durations, as JSON, so the
		# page can say which Kimai value is not mapped without asking Kimai again.
		"fieldname": REFERENCES,
		"fieldtype": "Long Text",
		"label": "Kimai References",
		"hidden": 1,
		**_COMMON,
		**_AFTER_SUBMIT,
	},
)


def _chained(fields: tuple[dict, ...]) -> tuple[MappingProxyType, ...]:
	"""Each field after the one before it, the section after the last field of ERPNext, and none of them open to a
	change by a caller, since install.py hands the same definitions to every site."""
	chained = [{**fields[0], "insert_after": AFTER}]
	for field in fields[1:]:
		chained.append({**field, "insert_after": chained[-1]["fieldname"]})
	return tuple(MappingProxyType(field) for field in chained)


FIELDS = _chained(_FIELDS)
NAMES = tuple(field["fieldname"] for field in FIELDS)


# The Kimai id as stored

# Exactly what str() of a positive int writes: ASCII digits, no sign, no leading zero, no space.
_KIMAI_ID = re.compile(r"[1-9][0-9]*")


def kimai_id_value(entry_id: int) -> str:
	"""The stored value of the Kimai id of an entry."""
	if type(entry_id) is not int or entry_id < 1:
		raise ValueError(f"a Kimai id must be a positive whole number, got {entry_id!r}")
	return str(entry_id)


def parse_kimai_id(stored: str) -> int:
	"""The Kimai id of a stored value, refusing any value kimai_id_value would not have written."""
	if not (isinstance(stored, str) and _KIMAI_ID.fullmatch(stored)):
		raise ValueError(f"not a stored Kimai id: {stored!r}")
	return int(stored)


# The Kimai references


class ReferencesError(ValueError):
	"""Kimai references that cannot be kept or read with certainty."""


@dataclass(frozen=True, slots=True)
class KimaiReference:
	id: int
	name: str


@dataclass(frozen=True, slots=True)
class KimaiReferences:
	"""What the Timesheet remembers of its Kimai entry beyond the id."""

	user: KimaiReference
	customer: KimaiReference
	project: KimaiReference
	activity: KimaiReference
	# The seconds Stempelwerk computed from begin, end and break, and the duration as Kimai reported it, which is
	# None when Kimai never stored one.
	seconds: int
	reported_seconds: int | None
	# The SHA-256 of the description exactly as Kimai sent it. Frappe sanitises a description with markup when the
	# Timesheet is saved, so the stored text cannot tell whether Kimai changed it; the digest can. None for
	# references written before it existed (version 1): the text Kimai sent then is unknown.
	description_digest: str | None = None

	def of(self, kind: MappingKind | str) -> KimaiReference:
		"""The reference a mapping of this kind maps, for the sentence that names an unmapped value."""
		return getattr(self, MappingKind(kind).name.lower())


_PARTS = ("activity", "customer", "project", "user")
_KEYS = frozenset({*_PARTS, "seconds", "reported_seconds"})
# Version 2 adds the digest of the description; version 1 is the text without a version key.
VERSION = 2
_KEYS_V2 = _KEYS | {"version", "description_sha256"}
_DIGEST = re.compile(r"[0-9a-f]{64}")


def description_digest(description: str) -> str:
	"""The digest of a description as Kimai sent it."""
	return hashlib.sha256(description.encode()).hexdigest()


def references_of(entry: KimaiEntry) -> KimaiReferences:
	"""The references of a finished entry; a running entry is never kept."""
	if entry.duration is None:
		raise ReferencesError(f"Kimai entry {entry.id} is still running")
	project = entry.project
	return KimaiReferences(
		user=KimaiReference(entry.user.id, entry.user.display_name),
		customer=KimaiReference(project.customer.id, project.customer.name),
		project=KimaiReference(project.id, project.name),
		activity=KimaiReference(entry.activity.id, entry.activity.name),
		seconds=entry.duration,
		reported_seconds=entry.reported_duration,
		description_digest=description_digest(entry.description),
	)


def dump_references(references: KimaiReferences) -> str:
	"""The stored text: compact, keys sorted, letters kept, so the same references always give the same text."""
	data = {part: {"id": ref.id, "name": ref.name} for part in _PARTS for ref in (getattr(references, part),)}
	data["seconds"] = references.seconds
	data["reported_seconds"] = references.reported_seconds
	if references.description_digest is not None:
		data["version"] = VERSION
		data["description_sha256"] = references.description_digest
	# Checked on the way in as on the way out, so nothing is stored that load_references would refuse.
	_references(data)
	return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def load_references(text: str) -> KimaiReferences:
	"""The references of a stored text, refusing anything dump_references would not have written."""
	if not isinstance(text, str):
		raise ReferencesError(f"stored Kimai references must be text, got {type(text).__name__}")
	try:
		data = json.loads(text, object_pairs_hook=_unique_keys, parse_constant=_no_constant)
	except ValueError as error:
		raise ReferencesError(f"stored Kimai references are not JSON: {error}") from None
	return _references(data)


def _unique_keys(pairs: list[tuple[str, object]]) -> dict:
	data = dict(pairs)
	if len(data) != len(pairs):
		raise ReferencesError("stored Kimai references repeat a key")
	return data


def _no_constant(name: str):
	raise ReferencesError(f"stored Kimai references hold {name}")


def _references(data: object) -> KimaiReferences:
	if not isinstance(data, dict) or data.keys() not in (_KEYS, _KEYS_V2):
		raise ReferencesError(f"stored Kimai references must be an object with the keys {sorted(_KEYS)}")
	reported = data["reported_seconds"]
	return KimaiReferences(
		**{part: _reference(part, data[part]) for part in _PARTS},
		seconds=_seconds("seconds", data["seconds"]),
		reported_seconds=None if reported is None else _seconds("reported_seconds", reported),
		description_digest=_digest(data) if "version" in data else None,
	)


def _digest(data: dict) -> str:
	version, digest = data["version"], data["description_sha256"]
	if type(version) is not int or version != VERSION:
		raise ReferencesError(f"stored Kimai references of version {version!r} are not known")
	if not (isinstance(digest, str) and _DIGEST.fullmatch(digest)):
		raise ReferencesError(f"description_sha256 must be a SHA-256 in lower-case hex, got {digest!r}")
	return digest


def _reference(part: str, data: object) -> KimaiReference:
	if not isinstance(data, dict) or data.keys() != {"id", "name"}:
		raise ReferencesError(f"{part} must be an object with the keys id and name")
	ref_id, name = data["id"], data["name"]
	if type(ref_id) is not int or ref_id < 1:
		raise ReferencesError(f"{part}.id must be a positive whole number, got {ref_id!r}")
	if not isinstance(name, str) or not name.strip():
		raise ReferencesError(f"{part}.name must be a text that is not blank, got {name!r}")
	return KimaiReference(ref_id, name)


def _seconds(key: str, value: object) -> int:
	if type(value) is not int or value < 0:
		raise ReferencesError(f"{key} must be a whole number of seconds, got {value!r}")
	return value
