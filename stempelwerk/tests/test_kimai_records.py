"""Kimai time entries as fixed values, checked without a bench.

The input is what `GET /api/timesheets?full=true` of Kimai 2.74.0 returns, already decoded from JSON. Every entry
either becomes an immutable value with an exact duration in whole seconds and its time zone kept, or is refused with
the entry id and the field that could not be read: an entry that is only guessed at could end up on a Timesheet a person relies on."""

import copy
import dataclasses
from datetime import UTC, datetime, timedelta, timezone

import pytest

from stempelwerk.kimai.records import (
	KimaiActivity,
	KimaiCustomer,
	KimaiEntry,
	KimaiEntryValues,
	KimaiPage,
	KimaiProject,
	KimaiRecordError,
	KimaiUser,
	parse_entry,
	parse_entry_values,
	parse_page,
)

ENTRY_ID = 4711
CET = timezone(timedelta(hours=1))
MISSING = object()
# The year in fullwidth digits, which a Unicode-aware \d would take for a year; built from code points so the source
# stays plain ASCII.
FULLWIDTH_YEAR = "".join(chr(0xFF10 + int(digit)) for digit in "2026")


def kimai_entry(**changes) -> dict:
	"""One finished entry as Kimai serialises it with full=true, invented throughout.

	It carries fields the app does not read (rates, meta fields, avatar and the like), because a real response does
	and they must not disturb the parsing."""
	entry = {
		"id": ENTRY_ID,
		"begin": "2026-11-03T09:00:00+0100",
		"end": "2026-11-03T11:30:00+0100",
		"duration": 8100,
		"break": 900,
		"description": "Workshop on the new order form",
		"exported": False,
		"billable": True,
		"tags": ["workshop", "remote"],
		"metaFields": [{"name": "ticket", "value": "ORD-12"}],
		"rate": 187.5,
		"internalRate": 90.0,
		"user": {
			"id": 7,
			"username": "ada.beispiel",
			"alias": "Ada Beispiel",
			"title": None,
			"avatar": None,
			"email": "ada@example.com",
			"accountNumber": "0007",
			"enabled": True,
			"apiToken": True,
			"locale": "de",
			"timezone": "Europe/Berlin",
			"language": "de",
			"initials": "AB",
		},
		"project": {
			"id": 31,
			"name": "Order Portal",
			"number": "P-031",
			"orderNumber": None,
			"orderDate": None,
			"start": None,
			"end": None,
			"comment": None,
			"visible": True,
			"billable": True,
			"metaFields": [],
			"globalActivities": True,
			"customer": {
				"id": 12,
				"name": "Kesselbach Werkzeuge",
				"number": "C-012",
				"comment": None,
				"visible": True,
				"billable": True,
				"currency": "EUR",
				"homepage": "https://kesselbach.example.com",
				"metaFields": [],
			},
		},
		"activity": {
			"id": 5,
			"name": "Consulting",
			"number": "A-05",
			"comment": None,
			"visible": True,
			"billable": True,
			"metaFields": [],
			"project": None,
		},
	}
	entry.update(changes)
	return entry


def changed(path: str, value) -> dict:
	"""The entry with the field at a dotted path replaced, or removed when the value is MISSING."""
	entry = copy.deepcopy(kimai_entry())
	*parents, key = path.split(".")
	target = entry
	for parent in parents:
		target = target[parent]
	if value is MISSING:
		del target[key]
	else:
		target[key] = value
	return entry


def refusal(data) -> KimaiRecordError:
	with pytest.raises(KimaiRecordError) as caught:
		parse_entry(data)
	return caught.value


# --- a readable entry ---------------------------------------------------------------------------------------------


def test_full_entry_becomes_values_with_every_field():
	entry = parse_entry(kimai_entry())

	assert entry == KimaiEntry(
		id=ENTRY_ID,
		user=KimaiUser(id=7, username="ada.beispiel", alias="Ada Beispiel"),
		project=KimaiProject(
			id=31,
			name="Order Portal",
			number="P-031",
			customer=KimaiCustomer(id=12, name="Kesselbach Werkzeuge", number="C-012"),
		),
		activity=KimaiActivity(id=5, name="Consulting", number="A-05", project_id=None),
		begin=datetime(2026, 11, 3, 9, 0, tzinfo=CET),
		end=datetime(2026, 11, 3, 11, 30, tzinfo=CET),
		duration=8100,
		reported_duration=8100,
		break_seconds=900,
		description="Workshop on the new order form",
		exported=False,
		billable=True,
		tags=("workshop", "remote"),
	)
	assert entry.running is False
	assert entry.duration_mismatch is False


def test_values_are_immutable_and_slotted():
	entry = parse_entry(kimai_entry())

	values = (entry, entry.user, entry.project, entry.project.customer, entry.activity)
	for value in values:
		# Slots keep a stray attribute from being set by a typo, frozen keeps a parsed entry from being changed later.
		assert not hasattr(value, "__dict__")
	with pytest.raises(dataclasses.FrozenInstanceError):
		entry.duration = 1  # type: ignore[misc]
	with pytest.raises(dataclasses.FrozenInstanceError):
		entry.project.customer.name = "Other"  # type: ignore[misc]


def test_duration_is_exact_whole_seconds_from_begin_end_and_break():
	entry = parse_entry(kimai_entry(begin="2026-11-03T09:00:07+0100", end="2026-11-03T09:20:00+0100"))

	# 19 minutes 53 seconds less 15 minutes of break: no float on the way, nothing rounded to minutes.
	assert entry.duration == 293
	assert type(entry.duration) is int


def test_begin_and_end_keep_the_offset_kimai_sent():
	entry = parse_entry(kimai_entry())

	assert entry.begin.utcoffset() == timedelta(hours=1)
	assert entry.end is not None
	assert entry.end.utcoffset() == timedelta(hours=1)
	assert entry.begin.isoformat() == "2026-11-03T09:00:00+01:00"


def test_duration_across_the_change_from_summer_time_counts_real_seconds():
	# On 2026-10-25 clocks in Berlin go back from 03:00 to 02:00: 01:30 to 03:30 local time are three real hours.
	entry = parse_entry(
		kimai_entry(
			begin="2026-10-25T01:30:00+0200", end="2026-10-25T03:30:00+0100", duration=10800, **{"break": 0}
		)
	)

	assert entry.duration == 10800
	assert entry.begin.utcoffset() == timedelta(hours=2)
	assert entry.end is not None
	assert entry.end.utcoffset() == timedelta(hours=1)
	assert entry.duration_mismatch is False


@pytest.mark.parametrize(
	("begin", "offset"),
	[
		("2026-11-03T09:00:00+0100", timedelta(hours=1)),
		("2026-11-03T09:00:00+01:00", timedelta(hours=1)),
		("2026-11-03T09:00:00-0530", -timedelta(hours=5, minutes=30)),
		("2026-11-03T09:00:00+0000", timedelta(0)),
		("2026-11-03T09:00:00Z", timedelta(0)),
	],
)
def test_iso_offsets_in_basic_and_extended_form_are_read(begin, offset):
	entry = parse_entry(kimai_entry(begin=begin, end=begin, duration=0, **{"break": 0}))

	assert entry.begin.utcoffset() == offset
	assert entry.duration == 0


def test_reported_duration_that_differs_is_exposed_next_to_the_computed_one():
	# Kimai's own rules may round the stored duration, so 2:15 h of work can be reported as 2:30 h.
	entry = parse_entry(kimai_entry(duration=9000))

	assert entry.duration == 8100
	assert entry.reported_duration == 9000
	assert entry.duration_mismatch is True


def test_reported_duration_null_on_a_finished_entry_is_flagged_not_filled_in():
	entry = parse_entry(kimai_entry(duration=None))

	assert entry.duration == 8100
	assert entry.reported_duration is None
	assert entry.duration_mismatch is True


@pytest.mark.parametrize("reported", [0, None])
def test_entry_without_end_is_running_and_has_no_duration(reported):
	entry = parse_entry(kimai_entry(end=None, duration=reported, **{"break": 0}))

	assert entry.running is True
	assert entry.end is None
	assert entry.duration is None
	assert entry.reported_duration == reported
	# Nothing was computed, so there is nothing to disagree with.
	assert entry.duration_mismatch is False


def test_description_null_becomes_an_empty_string():
	assert parse_entry(kimai_entry(description=None)).description == ""


def test_break_null_counts_as_no_break_as_in_kimai():
	entry = parse_entry(kimai_entry(duration=9000, **{"break": None}))

	assert entry.break_seconds == 0
	assert entry.duration == 9000


def test_no_tags_become_an_empty_tuple():
	assert parse_entry(kimai_entry(tags=[])).tags == ()


@pytest.mark.parametrize(
	("alias", "shown"), [("Ada Beispiel", "Ada Beispiel"), (None, "ada.beispiel"), ("", "ada.beispiel")]
)
def test_display_name_is_the_alias_or_else_the_username(alias, shown):
	entry = parse_entry(changed("user.alias", alias))

	assert entry.user.alias == alias
	assert entry.user.display_name == shown


def test_activity_without_project_is_global():
	activity = parse_entry(kimai_entry()).activity

	assert activity.project_id is None
	assert activity.is_global is True


def test_activity_of_the_entrys_project_is_not_global():
	data = changed("activity.project", copy.deepcopy(kimai_entry()["project"]))

	activity = parse_entry(data).activity

	assert activity.project_id == 31
	assert activity.is_global is False


def test_unknown_fields_are_ignored():
	data = kimai_entry(somethingNew={"nested": [1, 2]}, fixedRate=None, hourlyRate=120.0)
	data["user"]["supervisor"] = 3
	data["project"]["customer"]["vatId"] = "DE000000000"

	assert parse_entry(data) == parse_entry(kimai_entry())


# --- an entry that cannot be read with certainty ------------------------------------------------------------------

REQUIRED = [
	"id",
	"begin",
	"end",
	"duration",
	"break",
	"description",
	"exported",
	"billable",
	"tags",
	"user",
	"user.id",
	"user.username",
	"user.alias",
	"project",
	"project.id",
	"project.name",
	"project.number",
	"project.customer",
	"project.customer.id",
	"project.customer.name",
	"project.customer.number",
	"activity",
	"activity.id",
	"activity.name",
	"activity.number",
	"activity.project",
]


@pytest.mark.parametrize("path", REQUIRED)
def test_missing_field_is_refused_and_named(path):
	error = refusal(changed(path, MISSING))

	assert error.field == path
	assert error.entry_id == (None if path == "id" else ENTRY_ID)


WRONG = [
	# ids: positive whole numbers only; True is an int in Python but no id in JSON
	("id", "4711"),
	("id", 4711.0),
	("id", True),
	("id", 0),
	("id", -3),
	("id", None),
	("user.id", "7"),
	("project.id", None),
	("project.customer.id", 12.0),
	("activity.id", False),
	# datetimes: Kimai's own format with an offset, whole seconds, a real date and time
	("begin", None),
	("begin", 1793692800),
	("begin", "2026-11-03T09:00:00"),
	("begin", "2026-11-03 09:00:00+0100"),
	("begin", "2026-11-03T09:00:00.250+0100"),
	("begin", "2026-11-03"),
	("begin", "20261103T090000+0100"),
	("begin", "2026-02-30T09:00:00+0100"),
	("begin", "2026-11-03T24:00:00+0100"),
	("begin", "2026-11-03T09:00:00+0160"),
	("begin", "2026-11-03T09:00:00+2400"),
	("begin", "2026-11-03T09:00:00+01"),
	("begin", f"{FULLWIDTH_YEAR}-11-03T09:00:00+0100"),
	("end", "2026-11-03T11:30:00"),
	("end", 5),
	# seconds: whole and not negative
	("duration", "8100"),
	("duration", 8100.0),
	("duration", True),
	("duration", -1),
	("break", "900"),
	("break", 900.0),
	("break", -60),
	# text and flags
	("description", 42),
	("exported", 0),
	("exported", "false"),
	("exported", None),
	("billable", 1),
	("tags", "workshop"),
	("tags", None),
	("tags", ["workshop", 3]),
	("user.username", None),
	("user.alias", 3),
	("project.name", None),
	("project.number", 31),
	("project.customer.name", ["Kesselbach"]),
	("project.customer.number", 12),
	("activity.name", None),
	("activity.number", 5),
	# ids where full=true sends objects, and objects that are absent
	("user", 7),
	("project", 31),
	("activity", 5),
	("project.customer", 12),
	("activity.project", 31),
	("user", None),
	("project", None),
	("activity", None),
	("project.customer", None),
	("activity.project", []),
]


@pytest.mark.parametrize(("path", "value"), WRONG)
def test_wrong_value_is_refused_and_named(path, value):
	error = refusal(changed(path, value))

	assert error.field == path
	assert error.entry_id == (None if path == "id" else ENTRY_ID)


def test_end_before_begin_is_refused():
	error = refusal(kimai_entry(end="2026-11-03T08:59:59+0100"))

	assert (error.entry_id, error.field) == (ENTRY_ID, "end")


def test_end_before_begin_is_judged_on_the_instant_not_the_clock():
	# 09:30+0200 is 08:30+0100, half an hour before the begin, although the clock reads later.
	error = refusal(kimai_entry(end="2026-11-03T09:30:00+0200"))

	assert error.field == "end"


def test_break_longer_than_the_entry_is_refused():
	error = refusal(kimai_entry(**{"break": 9001}))

	assert (error.entry_id, error.field) == (ENTRY_ID, "break")


def test_activity_of_another_project_is_refused():
	other = copy.deepcopy(kimai_entry()["project"])
	other["id"] = 32

	error = refusal(changed("activity.project", other))

	assert (error.entry_id, error.field) == (ENTRY_ID, "activity.project.id")


def test_activity_project_without_id_is_refused():
	error = refusal(changed("activity.project", {"name": "Order Portal"}))

	assert error.field == "activity.project.id"


@pytest.mark.parametrize("data", [None, [], "entry", 4711])
def test_entry_that_is_no_object_is_refused(data):
	error = refusal(data)

	assert (error.entry_id, error.field) == (None, "entry")


def test_refusal_is_a_value_error_whose_message_names_entry_and_field():
	error = refusal(kimai_entry(begin="2026-11-03T09:00:00"))

	assert isinstance(error, ValueError)
	assert error.reason
	assert "4711" in str(error)
	assert "begin" in str(error)


def test_refusal_without_a_readable_id_says_so():
	error = refusal(changed("id", "abc"))

	assert error.entry_id is None
	assert "id" in str(error)
	assert "None" not in str(error)


def test_refusal_hints_at_full_when_ids_came_instead_of_objects():
	assert "full=true" in refusal(kimai_entry(user=7)).reason


# --- a page ---------------------------------------------------------------------------------------------------------


def test_page_parses_every_entry_in_order():
	page = parse_page([kimai_entry(), kimai_entry(id=4712), kimai_entry(id=4713, end=None)])

	assert isinstance(page, KimaiPage)
	assert [entry.id for entry in page.entries] == [4711, 4712, 4713]
	assert page.entries[2].running is True
	assert page.refused == ()


def test_empty_page_has_no_entries():
	assert parse_page([]) == KimaiPage(entries=(), refused=())


def test_unreadable_entry_is_refused_without_holding_up_the_others():
	page = parse_page(
		[kimai_entry(id=4710), kimai_entry(id=4711, begin="yesterday"), "noise", kimai_entry(id=4712)]
	)

	assert [entry.id for entry in page.entries] == [4710, 4712]
	assert [(error.entry_id, error.field) for error in page.refused] == [(4711, "begin"), (None, "entry")]


def test_entry_id_twice_in_one_page_refuses_every_copy():
	# Two different versions of the same entry cannot both be right, and choosing one would be a guess.
	page = parse_page([kimai_entry(), kimai_entry(id=4712), kimai_entry(description="changed")])

	assert [entry.id for entry in page.entries] == [4712]
	assert [(error.entry_id, error.field) for error in page.refused] == [(4711, "id"), (4711, "id")]


@pytest.mark.parametrize("data", [None, {}, kimai_entry(), "[]"])
def test_page_that_is_no_list_is_refused(data):
	with pytest.raises(KimaiRecordError) as caught:
		parse_page(data)

	assert (caught.value.entry_id, caught.value.field) == (None, "page")


def test_parsing_leaves_the_input_untouched():
	data = [kimai_entry()]
	before = copy.deepcopy(data)

	parse_page(data)

	assert data == before


def test_z_is_read_as_utc():
	assert parse_entry(kimai_entry(begin="2026-11-03T08:00:00Z")).begin.tzinfo == UTC


# --- one entry as `GET /api/timesheets/{id}` answers it -------------------------------------------------------------


def kimai_entity(**changes) -> dict:
	"""The same entry as Kimai 2.74.0 serialises it alone (src/API/TimesheetController.php:289-296, getAction, with
	GROUPS_ENTITY of line 53): the Default fields of the entity, and the ids of its user, project and activity
	instead of the objects (the virtual properties of src/Entity/Timesheet.php:46-48, group Not_Expanded)."""
	entity = kimai_entry(user=7, project=31, activity=5)
	entity.update(changes)
	return entity


def test_one_entry_read_alone_becomes_values_with_ids_for_user_project_and_activity():
	values = parse_entry_values(kimai_entity())
	assert values == KimaiEntryValues(
		id=ENTRY_ID,
		user_id=7,
		project_id=31,
		activity_id=5,
		begin=datetime(2026, 11, 3, 9, 0, tzinfo=CET),
		end=datetime(2026, 11, 3, 11, 30, tzinfo=CET),
		duration=8100,
		reported_duration=8100,
		break_seconds=900,
		description="Workshop on the new order form",
		exported=False,
		billable=True,
	)
	with pytest.raises(dataclasses.FrozenInstanceError):
		values.exported = True


def test_one_entry_read_alone_gets_the_times_of_the_list_form():
	entry = parse_entry(kimai_entry())
	values = parse_entry_values(kimai_entity())
	assert (values.begin, values.end, values.duration, values.reported_duration, values.break_seconds) == (
		entry.begin,
		entry.end,
		entry.duration,
		entry.reported_duration,
		entry.break_seconds,
	)
	running = parse_entry_values(kimai_entity(end=None, duration=0))
	assert (running.end, running.duration) == (None, None)
	assert parse_entry_values(kimai_entity(description=None, **{"break": None})).description == ""


@pytest.mark.parametrize(
	("field", "value"),
	[
		("user", {"id": 7}),
		("project", None),
		("activity", "5"),
		("activity", 0),
		("begin", "2026-11-03 09:00"),
		("end", "2026-11-03T08:00:00+0100"),
		("duration", -1),
		("break", 99999),
		("description", 5),
		("exported", "no"),
		("billable", None),
	],
)
def test_one_entry_read_alone_is_refused_with_its_id_and_the_field_that_cannot_be_read(field, value):
	with pytest.raises(KimaiRecordError) as caught:
		parse_entry_values(kimai_entity(**{field: value}))
	assert (caught.value.entry_id, caught.value.field) == (ENTRY_ID, field)


def test_one_entry_read_alone_must_be_an_object_with_an_id():
	with pytest.raises(KimaiRecordError) as caught:
		parse_entry_values([kimai_entity()])
	assert (caught.value.entry_id, caught.value.field) == (None, "entry")
	with pytest.raises(KimaiRecordError) as caught:
		parse_entry_values(kimai_entity(id="4711"))
	assert (caught.value.entry_id, caught.value.field) == (None, "id")
	missing = kimai_entity()
	del missing["user"]
	with pytest.raises(KimaiRecordError) as caught:
		parse_entry_values(missing)
	assert (caught.value.entry_id, caught.value.field) == (ENTRY_ID, "user")
