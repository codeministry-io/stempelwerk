"""Where a Kimai time entry belongs in ERPNext, decided without a bench.

The input is a parsed Kimai entry and the mapping table the site keeps in its Kimai Mapping records. The decision
either names the ERPNext customer, project, activity type and employee of the entry, or names every part that is not
mapped yet. It never guesses: an entry that cannot be mapped with certainty is never billed."""

import dataclasses
import itertools
from datetime import datetime, timedelta, timezone

import pytest

from stempelwerk.kimai.records import KimaiActivity, KimaiCustomer, KimaiEntry, KimaiProject, KimaiUser
from stempelwerk.mapping.rules import (
	CUSTOMER_OF_OTHER_COMPANY,
	EMPLOYEE_OF_OTHER_COMPANY,
	PROJECT_OF_OTHER_COMPANY,
	PROJECT_OF_OTHER_CUSTOMER,
	MappingError,
	MappingKind,
	MappingResult,
	MappingRow,
	MappingTable,
	MissingPart,
	completed_by,
	document_name,
	missing_reason,
	of_other_company,
	parse_missing_reason,
	project_conflicts,
	read_kimai_id,
	resolve,
	resolve_parts,
	target_doctype,
)

CET = timezone(timedelta(hours=1))

CUSTOMER_ID = 12
PROJECT_ID = 31
ACTIVITY_ID = 5
USER_ID = 7

# Rows as the site reads them from Kimai Mapping: the kind as the select option, the Kimai id, the ERPNext name.
FULL_ROWS = (
	("Customer", CUSTOMER_ID, "Kesselbach Werkzeuge GmbH"),
	("Project", PROJECT_ID, "PROJ-0031"),
	("Activity", ACTIVITY_ID, "Consulting"),
	("User", USER_ID, "HR-EMP-00007"),
)


def entry(
	entry_id: int = 4711,
	*,
	customer_id: int = CUSTOMER_ID,
	project_id: int = PROJECT_ID,
	activity_id: int = ACTIVITY_ID,
	user_id: int = USER_ID,
	alias: str | None = "Ada Beispiel",
) -> KimaiEntry:
	"""One finished, invented Kimai entry; only the ids and names matter to the mapping."""
	return KimaiEntry(
		id=entry_id,
		user=KimaiUser(id=user_id, username="ada.beispiel", alias=alias),
		project=KimaiProject(
			id=project_id,
			name="Order Portal",
			number="P-031",
			customer=KimaiCustomer(id=customer_id, name="Kesselbach Werkzeuge", number="C-012"),
		),
		activity=KimaiActivity(id=activity_id, name="Workshop", number="A-05", project_id=None),
		begin=datetime(2026, 11, 3, 9, 0, tzinfo=CET),
		end=datetime(2026, 11, 3, 11, 30, tzinfo=CET),
		duration=8100,
		reported_duration=8100,
		break_seconds=900,
		description="Workshop on the new order form",
		exported=False,
		billable=True,
		tags=(),
	)


def table_without(*kinds: str) -> MappingTable:
	return MappingTable.from_rows(row for row in FULL_ROWS if row[0] not in kinds)


# --- the kinds ----------------------------------------------------------------------------------------------------


def test_kinds_are_the_select_options_of_the_doctype_in_a_fixed_order():
	assert [kind.value for kind in MappingKind] == ["Customer", "Project", "Activity", "User"]
	# A string enum, so a kind is stored in and compared with the select field without conversion.
	assert MappingKind.PROJECT == "Project"
	assert MappingKind("Activity") is MappingKind.ACTIVITY


# --- a row --------------------------------------------------------------------------------------------------------


def test_row_takes_the_kind_as_its_select_option():
	row = MappingRow("Customer", CUSTOMER_ID, "Kesselbach Werkzeuge GmbH")

	assert row.kind is MappingKind.CUSTOMER
	assert row.kimai_id == CUSTOMER_ID
	assert row.target == "Kesselbach Werkzeuge GmbH"
	assert MappingRow(MappingKind.USER, USER_ID, "HR-EMP-00007").kind is MappingKind.USER


@pytest.mark.parametrize("kind", ["customer", "Employee", "", None, 1])
def test_row_refuses_a_kind_that_is_no_select_option(kind):
	with pytest.raises(MappingError, match="kind"):
		MappingRow(kind, CUSTOMER_ID, "Kesselbach Werkzeuge GmbH")  # type: ignore[arg-type]


@pytest.mark.parametrize("kimai_id", [0, -3, True, "12", 12.0, None])
def test_row_refuses_a_kimai_id_that_is_no_positive_whole_number(kimai_id):
	with pytest.raises(MappingError, match="Kimai id"):
		MappingRow("Customer", kimai_id, "Kesselbach Werkzeuge GmbH")  # type: ignore[arg-type]


@pytest.mark.parametrize("target", ["", "   ", "\t", None, 42])
def test_row_refuses_an_empty_target(target):
	# A mapping without a target maps to nothing; keeping it would let an entry look mapped that is not.
	with pytest.raises(MappingError, match="target"):
		MappingRow("Project", PROJECT_ID, target)  # type: ignore[arg-type]


def test_row_is_immutable_and_slotted():
	row = MappingRow("Project", PROJECT_ID, "PROJ-0031")

	assert not hasattr(row, "__dict__")
	with pytest.raises(dataclasses.FrozenInstanceError):
		row.target = "PROJ-0099"  # type: ignore[misc]


# --- the table ----------------------------------------------------------------------------------------------------


def test_table_looks_up_the_target_of_each_kind_and_id():
	table = MappingTable.from_rows(FULL_ROWS)

	assert table.target_of(MappingKind.CUSTOMER, CUSTOMER_ID) == "Kesselbach Werkzeuge GmbH"
	assert table.target_of(MappingKind.PROJECT, PROJECT_ID) == "PROJ-0031"
	assert table.target_of(MappingKind.ACTIVITY, ACTIVITY_ID) == "Consulting"
	assert table.target_of(MappingKind.USER, USER_ID) == "HR-EMP-00007"


def test_table_has_no_target_for_an_unknown_id_or_another_kind_with_the_same_id():
	table = MappingTable.from_rows(FULL_ROWS)

	assert table.target_of(MappingKind.PROJECT, 32) is None
	# Kimai counts ids per kind, so project 12 is not customer 12.
	assert table.target_of(MappingKind.PROJECT, CUSTOMER_ID) is None
	assert MappingTable.from_rows(()).target_of(MappingKind.USER, USER_ID) is None


def test_several_kimai_things_may_map_to_the_same_target():
	table = MappingTable.from_rows(
		[("Activity", 5, "Consulting"), ("Activity", 6, "Consulting"), ("Project", 5, "PROJ-0005")]
	)

	assert table.target_of(MappingKind.ACTIVITY, 5) == "Consulting"
	assert table.target_of(MappingKind.ACTIVITY, 6) == "Consulting"
	assert table.target_of(MappingKind.PROJECT, 5) == "PROJ-0005"


@pytest.mark.parametrize("second_target", ["PROJ-0099", "PROJ-0031"])
def test_table_refuses_a_second_row_for_the_same_kind_and_id(second_target):
	# One Kimai thing maps to exactly one ERPNext document; which of two rows is meant would be a guess.
	rows = [("Project", PROJECT_ID, "PROJ-0031"), ("Project", PROJECT_ID, second_target)]

	with pytest.raises(MappingError, match="Project 31"):
		MappingTable.from_rows(rows)


def test_table_refuses_a_bad_row():
	with pytest.raises(MappingError, match="target"):
		MappingTable.from_rows([("Project", PROJECT_ID, " ")])


def test_tables_with_the_same_rows_in_another_order_are_equal():
	forward = MappingTable.from_rows(FULL_ROWS)
	backward = MappingTable.from_rows(reversed(FULL_ROWS))

	assert forward == backward
	assert hash(forward) == hash(backward)
	assert [row.kind for row in forward.rows] == list(MappingKind)
	assert forward != MappingTable.from_rows(FULL_ROWS[:3])


def test_table_is_immutable():
	table = MappingTable.from_rows(FULL_ROWS)

	with pytest.raises(dataclasses.FrozenInstanceError):
		table.rows = ()  # type: ignore[misc]
	assert isinstance(table.rows, tuple)


def test_with_mapping_returns_a_new_table_and_leaves_the_old_one_alone():
	table = table_without("Project")

	extended = table.with_mapping("Project", PROJECT_ID, "PROJ-0031")

	assert extended == MappingTable.from_rows(FULL_ROWS)
	assert table.target_of(MappingKind.PROJECT, PROJECT_ID) is None


def test_with_mapping_refuses_a_kind_and_id_that_is_already_mapped():
	table = MappingTable.from_rows(FULL_ROWS)

	with pytest.raises(MappingError, match="Project 31"):
		table.with_mapping(MappingKind.PROJECT, PROJECT_ID, "PROJ-0099")


# --- the decision -------------------------------------------------------------------------------------------------


def test_fully_mapped_entry_names_every_target_and_nothing_missing():
	result = resolve(entry(), MappingTable.from_rows(FULL_ROWS), employee_required=True)

	assert result == MappingResult(
		entry_id=4711,
		customer="Kesselbach Werkzeuge GmbH",
		project="PROJ-0031",
		activity_type="Consulting",
		employee="HR-EMP-00007",
		missing=(),
	)
	assert result.mapped is True
	assert result.reason == ""


@pytest.mark.parametrize(
	("kind", "part"),
	[
		("Customer", MissingPart(MappingKind.CUSTOMER, CUSTOMER_ID, "Kesselbach Werkzeuge")),
		("Project", MissingPart(MappingKind.PROJECT, PROJECT_ID, "Order Portal")),
		("Activity", MissingPart(MappingKind.ACTIVITY, ACTIVITY_ID, "Workshop")),
		("User", MissingPart(MappingKind.USER, USER_ID, "Ada Beispiel")),
	],
)
def test_one_unmapped_part_is_named_with_kind_id_and_name_and_its_target_stays_empty(kind, part):
	result = resolve(entry(), table_without(kind), employee_required=True)

	assert result.missing == (part,)
	assert result.mapped is False
	assert result.reason == kind
	targets = {
		"Customer": result.customer,
		"Project": result.project,
		"Activity": result.activity_type,
		"User": result.employee,
	}
	assert targets.pop(kind) is None
	assert None not in targets.values()


def test_every_unmapped_part_is_named_in_the_fixed_order_of_the_kinds():
	result = resolve(entry(), MappingTable.from_rows(()), employee_required=True)

	assert [part.kind for part in result.missing] == list(MappingKind)
	assert (result.customer, result.project, result.activity_type, result.employee) == (None,) * 4
	assert result.reason == "Customer,Project,Activity,User"


def test_unmapped_user_is_named_by_the_username_when_there_is_no_alias():
	result = resolve(entry(alias=None), table_without("User"), employee_required=True)

	assert result.missing == (MissingPart(MappingKind.USER, USER_ID, "ada.beispiel"),)


def test_mapping_of_another_id_is_never_used_as_a_guess():
	table = MappingTable.from_rows(FULL_ROWS)

	result = resolve(
		entry(customer_id=13, project_id=32, activity_id=6, user_id=8), table, employee_required=True
	)

	assert [(part.kind, part.kimai_id) for part in result.missing] == [
		(MappingKind.CUSTOMER, 13),
		(MappingKind.PROJECT, 32),
		(MappingKind.ACTIVITY, 6),
		(MappingKind.USER, 8),
	]


def test_mapping_of_another_kind_with_the_same_id_is_never_used():
	# Every Kimai id of the entry is 12, but only the customer 12 is mapped.
	table = MappingTable.from_rows([("Customer", 12, "Kesselbach Werkzeuge GmbH")])

	result = resolve(
		entry(customer_id=12, project_id=12, activity_id=12, user_id=12), table, employee_required=True
	)

	assert result.customer == "Kesselbach Werkzeuge GmbH"
	assert result.reason == "Project,Activity,User"


def test_without_required_employees_an_unmapped_user_is_not_missing():
	result = resolve(entry(), table_without("User"), employee_required=False)

	assert result.mapped is True
	assert result.employee is None
	assert result.missing == ()


def test_without_required_employees_a_mapped_user_still_names_the_employee():
	result = resolve(entry(), MappingTable.from_rows(FULL_ROWS), employee_required=False)

	assert result.employee == "HR-EMP-00007"


def test_without_required_employees_other_parts_are_still_missing():
	result = resolve(entry(), table_without("Project", "User"), employee_required=False)

	assert result.reason == "Project"


def test_employee_setting_must_be_given_by_keyword():
	table = MappingTable.from_rows(FULL_ROWS)

	# No default: whether employees are required is the site's setting, never an assumption of this module.
	with pytest.raises(TypeError):
		resolve(entry(), table)  # type: ignore[call-arg]
	with pytest.raises(TypeError):
		resolve(entry(), table, True)  # type: ignore[misc]


def test_result_and_missing_part_are_immutable_and_slotted():
	result = resolve(entry(), MappingTable.from_rows(()), employee_required=True)

	for value in (result, result.missing[0]):
		assert not hasattr(value, "__dict__")
	with pytest.raises(dataclasses.FrozenInstanceError):
		result.project = "PROJ-0031"  # type: ignore[misc]
	with pytest.raises(dataclasses.FrozenInstanceError):
		result.missing[0].kimai_id = 1  # type: ignore[misc]


# --- the stored reason --------------------------------------------------------------------------------------------


def test_reason_lists_the_kinds_in_the_fixed_order_whatever_order_the_parts_come_in():
	parts = [
		MissingPart(MappingKind.USER, USER_ID, "Ada Beispiel"),
		MissingPart(MappingKind.CUSTOMER, CUSTOMER_ID, "Kesselbach Werkzeuge"),
	]

	assert missing_reason(parts) == "Customer,User"
	assert missing_reason(()) == ""


@pytest.mark.parametrize(
	"kinds",
	[
		combination
		for size in range(len(MappingKind) + 1)
		for combination in itertools.combinations(MappingKind, size)
	],
)
def test_every_reason_reads_back_to_its_kinds(kinds):
	parts = [MissingPart(kind, 1, "Invented") for kind in kinds]

	assert parse_missing_reason(missing_reason(parts)) == kinds


@pytest.mark.parametrize(
	"text",
	["Employee", "project", "User,Project", "Project,Project", " Project", "Project,", ",", "Customer;User"],
)
def test_reading_back_refuses_anything_this_module_does_not_write(text):
	# The field filters what may be billed; a value from elsewhere is refused rather than read loosely.
	with pytest.raises(MappingError, match="missing part"):
		parse_missing_reason(text)


# --- resolving the parts of a stored entry ------------------------------------------------------------------------

PARTS = {
	# Deliberately not in the order of the kinds: the result is ordered by the kinds, never by the caller.
	MappingKind.USER: (USER_ID, "Ada Beispiel"),
	MappingKind.ACTIVITY: (ACTIVITY_ID, "Workshop"),
	MappingKind.CUSTOMER: (CUSTOMER_ID, "Kesselbach Werkzeuge"),
	MappingKind.PROJECT: (PROJECT_ID, "Order Portal"),
}


@pytest.mark.parametrize("unmapped", [(), ("Project",), ("User", "Customer"), tuple(MappingKind)])
@pytest.mark.parametrize("required", [True, False])
def test_resolving_the_parts_gives_what_resolving_the_entry_gives(unmapped, required):
	table = table_without(*unmapped)

	assert resolve_parts(4711, PARTS, table, employee_required=required) == resolve(
		entry(), table, employee_required=required
	)


@pytest.mark.parametrize(
	"parts",
	[
		{MappingKind.CUSTOMER: (CUSTOMER_ID, "Kesselbach Werkzeuge")},
		{**PARTS, "Employee": (USER_ID, "Ada Beispiel")},
	],
)
def test_resolving_the_parts_refuses_a_missing_or_unknown_kind(parts):
	with pytest.raises(MappingError, match="every kind"):
		resolve_parts(4711, parts, table_without(), employee_required=True)


# --- what a new mapping completes ---------------------------------------------------------------------------------


def test_new_mapping_completes_exactly_the_entries_that_lack_only_that_part():
	table = table_without("Project")
	waiting = [entry(entry_id) for entry_id in range(1, 7)]
	other_project = entry(7, project_id=32)
	also_lacks_activity = entry(8, activity_id=6)
	entries = [waiting[0], other_project, *waiting[1:], also_lacks_activity]

	completed = completed_by(entries, table, "Project", PROJECT_ID, employee_required=True)

	assert completed == tuple(waiting)
	extended = table.with_mapping("Project", PROJECT_ID, "PROJ-0031")
	assert all(resolve(item, extended, employee_required=True).mapped for item in completed)


def test_new_mapping_completes_nothing_that_is_already_mapped():
	completed = completed_by(
		[entry()], MappingTable.from_rows(FULL_ROWS), MappingKind.PROJECT, PROJECT_ID, employee_required=True
	)

	assert completed == ()


def test_new_user_mapping_completes_nothing_when_employees_are_not_required():
	table = table_without("User")

	assert completed_by([entry()], table, "User", USER_ID, employee_required=False) == ()
	assert completed_by([entry()], table, "User", USER_ID, employee_required=True) == (entry(),)


def test_new_mapping_refuses_a_bad_kind_or_id():
	table = table_without("Project")

	with pytest.raises(MappingError, match="kind"):
		completed_by([entry()], table, "Employee", PROJECT_ID, employee_required=True)
	with pytest.raises(MappingError, match="Kimai id"):
		completed_by([entry()], table, "Project", 0, employee_required=True)


# --- the record of one mapping ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
	("kind", "doctype"),
	[
		("Customer", "Customer"),
		("Project", "Project"),
		("Activity", "Activity Type"),
		("User", "Employee"),
	],
)
def test_the_target_doctype_follows_from_the_kind(kind, doctype):
	assert target_doctype(kind) == doctype
	assert target_doctype(MappingKind(kind)) == doctype


def test_every_kind_has_a_target_doctype():
	assert [target_doctype(kind) for kind in MappingKind] == [
		"Customer",
		"Project",
		"Activity Type",
		"Employee",
	]


@pytest.mark.parametrize("kind", ["Employee", "Activity Type", "customer", "", None, 1])
def test_the_target_doctype_of_an_unknown_kind_is_refused(kind):
	with pytest.raises(MappingError, match="kind"):
		target_doctype(kind)


@pytest.mark.parametrize(
	("kind", "kimai_id", "name"),
	[
		("Customer", 12, "c1-Customer-12"),
		(MappingKind.PROJECT, 31, "c1-Project-31"),
		("Activity", 5, "c1-Activity-5"),
		("User", 1, "c1-User-1"),
	],
)
def test_the_document_name_carries_the_connection_the_kind_and_the_kimai_id(kind, kimai_id, name):
	assert document_name("c1", kind, kimai_id) == name


def test_the_document_name_refuses_what_a_mapping_row_refuses():
	with pytest.raises(MappingError, match="kind"):
		document_name("c1", "Employee", 12)
	with pytest.raises(MappingError, match="Kimai id"):
		document_name("c1", "Customer", 0)
	with pytest.raises(MappingError, match="Kimai id"):
		document_name("c1", "Customer", True)


@pytest.mark.parametrize(("value", "kimai_id"), [(12, 12), ("12", 12), ("1", 1), (" 7 ", 7)])
def test_a_kimai_id_from_a_form_is_read_as_a_whole_number(value, kimai_id):
	assert read_kimai_id(value) == kimai_id


@pytest.mark.parametrize(
	"value", [0, -3, "0", "-3", "012", "12.5", 12.0, "1e3", "", "twelve", None, True, "\u0661\u0662"]
)
def test_a_kimai_id_from_a_form_that_is_not_a_positive_whole_number_is_refused(value):
	# A leading zero would give a second document name for the same Kimai thing, so it is refused, not stripped.
	with pytest.raises(MappingError, match="Kimai id"):
		read_kimai_id(value)


# The mapped project against the mapped customer


def _result(customer: str | None = "CUST-1", project: str | None = "PROJ-1") -> MappingResult:
	return MappingResult(
		entry_id=1, customer=customer, project=project, activity_type="Consulting", employee=None, missing=()
	)


def test_a_project_of_the_mapped_customer_does_not_conflict():
	assert not project_conflicts(_result(), "CUST-1")


def test_a_project_of_another_customer_conflicts():
	assert project_conflicts(_result(), "CUST-2")


def test_a_project_without_a_customer_does_not_conflict():
	# ERPNext does not require a customer on a project; such a project contradicts no customer.
	assert not project_conflicts(_result(), None)
	assert not project_conflicts(_result(), "")


@pytest.mark.parametrize("unmapped", [{"customer": None}, {"project": None}])
def test_without_both_targets_there_is_nothing_to_compare(unmapped):
	assert not project_conflicts(_result(**unmapped), "CUST-2")


def test_the_conflict_reason_is_stable_and_no_list_of_kinds():
	assert PROJECT_OF_OTHER_CUSTOMER == "Project of other Customer"
	assert "," not in PROJECT_OF_OTHER_CUSTOMER
	assert PROJECT_OF_OTHER_CUSTOMER not in tuple(MappingKind)


def test_the_conflict_reason_reads_as_the_two_kinds_to_correct():
	assert parse_missing_reason(PROJECT_OF_OTHER_CUSTOMER) == (MappingKind.CUSTOMER, MappingKind.PROJECT)


def test_a_record_of_another_company_reads_as_the_kind_to_correct():
	assert parse_missing_reason(PROJECT_OF_OTHER_COMPANY) == (MappingKind.PROJECT,)
	assert parse_missing_reason(EMPLOYEE_OF_OTHER_COMPANY) == (MappingKind.USER,)
	assert parse_missing_reason(CUSTOMER_OF_OTHER_COMPANY) == (MappingKind.CUSTOMER,)


@pytest.mark.parametrize(
	("record_company", "foreign"), [("One Ltd", False), ("Two Ltd", True), (None, False), ("", False)]
)
def test_only_a_record_that_names_another_company_is_foreign(record_company, foreign):
	assert of_other_company("One Ltd", record_company) is foreign
