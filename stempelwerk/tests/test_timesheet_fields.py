"""The fields Stempelwerk adds to the stock DocType Timesheet, read without a bench: their names, which the fetch, the
mapping and the page read, their properties, the closed set of states, the Kimai id as it is stored, and the
Kimai references an entry keeps as JSON so the page can name an unmapped value without asking Kimai again.

What a site makes of these definitions (the unique index, NULL for an empty Kimai id, read-only on the form, not
copied on duplicate) is checked with a bench in test_timesheet_fields_site.py."""

import dataclasses
import json
from datetime import datetime, timedelta, timezone

import pytest

from stempelwerk import timesheet_fields
from stempelwerk.kimai.records import KimaiActivity, KimaiCustomer, KimaiEntry, KimaiProject, KimaiUser
from stempelwerk.mapping.rules import MappingKind
from stempelwerk.timesheet_fields import (
	AFTER,
	COMPANY,
	DOCTYPE,
	ENTRY_KEY,
	EXPORT_PENDING,
	EXPORTED_AT,
	FIELDS,
	KIMAI_ID,
	LAST_SEEN,
	MISSING_PART,
	NAMES,
	PROVIDER,
	REFERENCES,
	SECTION,
	STALE,
	STATE,
	KimaiReference,
	KimaiReferences,
	ReferencesError,
	Stale,
	State,
	description_digest,
	dump_references,
	kimai_id_value,
	load_references,
	parse_kimai_id,
	references_of,
)

CET = timezone(timedelta(hours=1))

# The contract: these names, types and options, in this order.
EXPECTED = [
	("stempelwerk_section", "Section Break", None),
	("stempelwerk_kimai_id", "Data", None),
	("stempelwerk_provider", "Data", None),
	("stempelwerk_company", "Link", "Company"),
	("stempelwerk_entry_key", "Data", None),
	("stempelwerk_state", "Select", "\nUnmapped\nMapped"),
	("stempelwerk_missing_part", "Data", None),
	("stempelwerk_stale_reason", "Select", "\nGone from Kimai\nChanged"),
	("stempelwerk_last_seen", "Datetime", None),
	("stempelwerk_export_pending", "Check", None),
	("stempelwerk_exported_at", "Datetime", None),
	("stempelwerk_kimai_references", "Long Text", None),
]


def by_name(fieldname: str) -> dict:
	return next(field for field in FIELDS if field["fieldname"] == fieldname)


# The definitions


def test_names_types_and_options_of_the_contract():
	assert [(f["fieldname"], f["fieldtype"], f.get("options")) for f in FIELDS] == EXPECTED
	assert tuple(name for name, _type, _options in EXPECTED) == NAMES
	assert (
		SECTION,
		KIMAI_ID,
		PROVIDER,
		COMPANY,
		ENTRY_KEY,
		STATE,
		MISSING_PART,
		STALE,
		LAST_SEEN,
		EXPORT_PENDING,
		EXPORTED_AT,
		REFERENCES,
	) == NAMES
	assert DOCTYPE == "Timesheet"


def test_every_field_carries_the_prefix_of_the_app_and_fits_a_column_name():
	for name in NAMES:
		assert name.startswith("stempelwerk_"), name
		assert name.replace("_", "").isalnum() and name == name.lower(), name
		assert len(name) <= 64, name


def test_every_field_is_read_only_not_copied_not_printed_and_leaves_the_module_to_install():
	for field in FIELDS:
		assert (field["read_only"], field["no_copy"], field["print_hide"]) == (1, 1, 1), field["fieldname"]
		# install.ensure_fields sets the module; a module here would be overwritten there or drift from it.
		assert "module" not in field, field["fieldname"]
		assert "reqd" not in field, field["fieldname"]
		assert "default" not in field, field["fieldname"]
		assert "permlevel" not in field, field["fieldname"]


def test_the_fields_follow_one_another_in_a_collapsible_section_after_the_last_field_of_timesheet():
	section = FIELDS[0]
	assert section["fieldname"] == SECTION
	assert section["label"] == "Stempelwerk"
	assert section["collapsible"] == 1
	# amended_from is the last entry of field_order in erpnext/projects/doctype/timesheet/timesheet.json at v16.61.0.
	assert AFTER == "amended_from"
	assert section["insert_after"] == AFTER
	assert [f["insert_after"] for f in FIELDS[1:]] == list(NAMES[:-1])


def test_the_section_shows_only_on_a_timesheet_that_comes_from_kimai():
	assert FIELDS[0]["depends_on"] == f"eval:doc.{KIMAI_ID}"
	assert [f["fieldname"] for f in FIELDS if "depends_on" in f] == [SECTION]


def test_the_kimai_id_is_a_nullable_text_column_and_never_a_number_and_the_entry_key_alone_is_unique():
	field = by_name(KIMAI_ID)
	# An Int column is NOT NULL DEFAULT 0 in Frappe, so every Timesheet without a Kimai id would collide on 0.
	assert field["fieldtype"] == "Data"
	# Two connections count their entries from 1 each: the key with provider and instance is what no two share.
	assert not field.get("unique")
	assert "length" not in field
	assert [f["fieldname"] for f in FIELDS if f.get("unique")] == [ENTRY_KEY]


def test_the_states_are_a_closed_set_with_stable_values_and_an_empty_first_option():
	assert [state.value for state in State] == ["Unmapped", "Mapped"]
	# The empty first option keeps the state empty on a Timesheet a person creates in the desk.
	assert by_name(STATE)["options"] == "\n" + "\n".join(State)


def test_only_the_fields_the_fetch_writes_after_a_person_submitted_may_change_on_a_submitted_timesheet():
	assert [f["fieldname"] for f in FIELDS if f.get("allow_on_submit")] == [
		STALE,
		LAST_SEEN,
		EXPORT_PENDING,
		EXPORTED_AT,
		REFERENCES,
	]


def test_only_the_entry_key_and_the_kimai_references_are_hidden():
	assert [f["fieldname"] for f in FIELDS if f.get("hidden")] == [ENTRY_KEY, REFERENCES]


def test_text_values_are_kimai_data_or_a_persons_words_and_never_offered_for_translation():
	for field in FIELDS:
		if field["fieldtype"] in {"Data", "Small Text", "Long Text"}:
			assert field["translatable"] == 0, field["fieldname"]


def test_every_value_field_has_a_label_and_a_description():
	for field in FIELDS[1:]:
		assert field["label"].strip(), field["fieldname"]
		if field["fieldname"] != REFERENCES:
			assert field["description"].strip(), field["fieldname"]


def test_the_definitions_cannot_be_changed_by_a_caller():
	assert isinstance(FIELDS, tuple)
	with pytest.raises(TypeError):
		FIELDS[0]["label"] = "Changed"  # type: ignore[index]


# The Kimai id as stored


@pytest.mark.parametrize(("entry_id", "stored"), [(1, "1"), (4711, "4711"), (2**40, "1099511627776")])
def test_the_kimai_id_is_stored_as_its_decimal_text_and_read_back(entry_id, stored):
	assert kimai_id_value(entry_id) == stored
	assert parse_kimai_id(stored) == entry_id


@pytest.mark.parametrize("entry_id", [0, -3, True, 4.0, "4711", None])
def test_only_a_positive_whole_number_becomes_a_kimai_id(entry_id):
	with pytest.raises(ValueError, match="Kimai id"):
		kimai_id_value(entry_id)


@pytest.mark.parametrize(
	"stored", ["", " 4711", "4711 ", "04711", "0", "-3", "+3", "4.0", "abc", "٤٧", None, 4711]
)
def test_a_stored_kimai_id_that_kimai_id_value_would_not_write_is_refused(stored):
	with pytest.raises(ValueError, match="Kimai id"):
		parse_kimai_id(stored)


# The Kimai references


def entry(*, end: datetime | None = datetime(2026, 11, 3, 10, 30, tzinfo=CET), reported: int | None = 5400):
	"""One invented Kimai entry; only its references and durations matter here."""
	return KimaiEntry(
		id=4711,
		user=KimaiUser(id=7, username="ada.beispiel", alias="Ada Beispiel"),
		project=KimaiProject(
			id=31,
			name="Bestellportal",
			number="P-031",
			customer=KimaiCustomer(id=12, name="Kesselbach Werkzeuge", number="C-012"),
		),
		activity=KimaiActivity(id=5, name="Beratung", number=None, project_id=None),
		begin=datetime(2026, 11, 3, 9, 0, tzinfo=CET),
		end=end,
		duration=None if end is None else 5400,
		reported_duration=reported,
		break_seconds=0,
		description="Abstimmung",
		exported=False,
		billable=True,
		tags=(),
	)


REFERENCES_OF_ENTRY = KimaiReferences(
	user=KimaiReference(7, "Ada Beispiel"),
	customer=KimaiReference(12, "Kesselbach Werkzeuge"),
	project=KimaiReference(31, "Bestellportal"),
	activity=KimaiReference(5, "Beratung"),
	seconds=5400,
	reported_seconds=5400,
)

STORED = (
	'{"activity":{"id":5,"name":"Beratung"},"customer":{"id":12,"name":"Kesselbach Werkzeuge"},'
	'"project":{"id":31,"name":"Bestellportal"},"reported_seconds":5400,"seconds":5400,'
	'"user":{"id":7,"name":"Ada Beispiel"}}'
)


def test_the_references_of_an_entry_are_its_ids_names_and_both_durations():
	assert references_of(entry()) == dataclasses.replace(
		REFERENCES_OF_ENTRY, description_digest=description_digest("Abstimmung")
	)


def test_the_stale_reasons_are_a_closed_set_with_stable_values_and_an_empty_first_option():
	assert [reason.value for reason in Stale] == ["Gone from Kimai", "Changed"]
	# Empty on every Timesheet that matches Kimai, which is the normal case.
	assert by_name(STALE)["options"] == "\n" + "\n".join(Stale)


# The digest of the description: what Kimai sent, not what Frappe stored after sanitising it.


def test_the_digest_is_the_sha256_of_the_text_kimai_sent():
	assert description_digest("") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
	assert description_digest("<b>Tom & Jerry</b>") != description_digest("<b>Tom &amp; Jerry</b>")
	assert len(description_digest("Abstimmung")) == 64


def test_references_with_a_digest_are_stored_as_version_2_and_read_back():
	references = references_of(entry())
	text = dump_references(references)
	data = json.loads(text)
	assert data["version"] == 2
	assert data["description_sha256"] == description_digest("Abstimmung")
	assert load_references(text) == references


def test_references_of_version_1_have_no_digest():
	# Written before the digest existed: the description Kimai sent last time is unknown.
	assert load_references(STORED).description_digest is None
	assert "version" not in json.loads(dump_references(REFERENCES_OF_ENTRY))


_DIGEST = "0" * 64


@pytest.mark.parametrize(
	"changes",
	[
		{"version": 2},
		{"description_sha256": _DIGEST},
		{"version": 1, "description_sha256": _DIGEST},
		{"version": 3, "description_sha256": _DIGEST},
		{"version": True, "description_sha256": _DIGEST},
		{"version": 2, "description_sha256": None},
		{"version": 2, "description_sha256": "0" * 63},
		{"version": 2, "description_sha256": "A" * 64},
		{"version": 2, "description_sha256": 7},
	],
)
def test_a_version_or_digest_that_dump_references_would_not_write_is_refused(changes):
	with pytest.raises(ReferencesError):
		load_references(stored(**changes))


def test_a_digest_that_is_no_digest_is_never_written():
	with pytest.raises(ReferencesError):
		dump_references(dataclasses.replace(REFERENCES_OF_ENTRY, description_digest="not a digest"))


def test_the_user_is_named_as_kimai_shows_the_user():
	plain = dataclasses.replace(entry(), user=KimaiUser(id=7, username="ada.beispiel", alias=None))
	assert references_of(plain).user == KimaiReference(7, "ada.beispiel")


def test_a_reported_duration_kimai_never_stored_stays_empty():
	assert references_of(entry(reported=None)).reported_seconds is None


def test_a_running_entry_has_no_references_to_keep():
	with pytest.raises(ReferencesError, match="running"):
		references_of(entry(end=None, reported=None))


@pytest.mark.parametrize(
	("kind", "reference"),
	[
		(MappingKind.CUSTOMER, KimaiReference(12, "Kesselbach Werkzeuge")),
		(MappingKind.PROJECT, KimaiReference(31, "Bestellportal")),
		(MappingKind.ACTIVITY, KimaiReference(5, "Beratung")),
		(MappingKind.USER, KimaiReference(7, "Ada Beispiel")),
	],
)
def test_the_reference_of_each_kind_of_mapping_is_found(kind, reference):
	assert REFERENCES_OF_ENTRY.of(kind) == reference
	assert REFERENCES_OF_ENTRY.of(kind.value) == reference


def test_a_kind_that_is_no_kind_of_mapping_is_refused():
	with pytest.raises(ValueError):
		REFERENCES_OF_ENTRY.of("Tag")


def test_the_references_are_stored_as_one_fixed_compact_text():
	assert dump_references(REFERENCES_OF_ENTRY) == STORED


def test_names_keep_their_letters_in_the_stored_text():
	references = dataclasses.replace(REFERENCES_OF_ENTRY, project=KimaiReference(31, "Prüfstand Süd"))
	assert '"name":"Prüfstand Süd"' in dump_references(references)
	assert load_references(dump_references(references)) == references


def test_stored_references_are_read_back():
	assert load_references(STORED) == REFERENCES_OF_ENTRY
	without = dataclasses.replace(REFERENCES_OF_ENTRY, reported_seconds=None)
	assert load_references(dump_references(without)) == without


def stored(**changes) -> str:
	data = json.loads(STORED)
	for key, value in changes.items():
		if value is _DROP:
			del data[key]
		else:
			data[key] = value
	return json.dumps(data)


_DROP = object()


@pytest.mark.parametrize(
	"text",
	[
		"",
		"not json",
		"[]",
		"null",
		stored(user=_DROP),
		stored(seconds=_DROP),
		stored(tags=[]),
		stored(user=[7, "Ada"]),
		stored(user={"id": 7}),
		stored(user={"id": 7, "name": "Ada", "email": "ada@example.com"}),
		stored(user={"id": True, "name": "Ada"}),
		stored(user={"id": 0, "name": "Ada"}),
		stored(user={"id": "7", "name": "Ada"}),
		stored(user={"id": 7.0, "name": "Ada"}),
		stored(user={"id": 7, "name": ""}),
		stored(user={"id": 7, "name": "   "}),
		stored(user={"id": 7, "name": 7}),
		stored(seconds=-1),
		stored(seconds=None),
		stored(seconds=True),
		stored(seconds=60.5),
		stored(reported_seconds=-1),
		stored(reported_seconds="60"),
		STORED.replace("5400,", "NaN,", 1),
		STORED.replace('"seconds":5400', '"seconds":5400,"seconds":60'),
	],
)
def test_stored_references_that_dump_references_would_not_write_are_refused(text):
	with pytest.raises(ReferencesError):
		load_references(text)


def test_a_stored_reference_that_is_not_text_is_refused():
	with pytest.raises(ReferencesError, match="text"):
		load_references(None)  # type: ignore[arg-type]


def test_references_cannot_be_written_with_values_load_references_would_refuse():
	broken = dataclasses.replace(REFERENCES_OF_ENTRY, seconds=-5)
	with pytest.raises(ReferencesError):
		dump_references(broken)


def test_the_module_imports_no_frappe():
	assert "frappe" not in timesheet_fields.__dict__


def test_the_pending_export_says_that_the_mark_after_the_import_is_still_to_come():
	# The fetch stores the Timesheet first and marks the entry in Kimai after it; the flag is set in between and
	# stays set while Kimai has not taken the mark. It names no invoice: the mark follows the import.
	description = by_name(EXPORT_PENDING)["description"]
	assert "after the import" in description
	assert "next fetch" in description
	assert "invoice" not in description.lower()


def test_exported_to_kimai_holds_the_moment_kimai_took_the_mark():
	field = by_name(EXPORTED_AT)
	assert (field["fieldtype"], field["label"]) == ("Datetime", "Exported to Kimai")
	assert "Empty" in field["description"]
	assert "invoice" not in field["description"].lower()
