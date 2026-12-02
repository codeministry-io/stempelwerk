"""The rows the site reads from its Timesheets, turned into the open entries of the pure preview, without a bench.

Every row here is a plain dict of the columns stempelwerk.billing.site selects; all names and values are invented."""

import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from stempelwerk.billing.open_entries import (
	NotOpen,
	ReadEntry,
	UnreadableEntry,
	UnreadableReason,
	by_customer,
	count_hidden,
	for_customer,
	is_invoiced,
	of_customer,
	period_bounds,
	rate_of,
	read_entries,
	read_entry,
	read_selection,
	sort_out,
	unit_of,
	without_customer,
)
from stempelwerk.billing.preview import EntryState, StaleReason, UnreadableTimesheet, calendar_month
from stempelwerk.mapping.rules import MappingKind, MissingPart
from stempelwerk.timesheet_fields import KimaiReference, KimaiReferences, dump_references

ZONE = ZoneInfo("Europe/Berlin")
ITEM = "Invented Service"
NOVEMBER = calendar_month(2026, 11)
REFERENCES = dump_references(
	KimaiReferences(
		user=KimaiReference(1, "Ada Example"),
		customer=KimaiReference(100, "Invented Customer Ltd"),
		project=KimaiReference(200, "Invented Website"),
		activity=KimaiReference(300, "Invented Consulting"),
		seconds=3000,
		reported_seconds=3000,
	)
)


def row(**changes) -> dict:
	"""A ready entry of a mapped employee, project and activity, as the site's query answers it."""
	return {
		"name": "TS-0001",
		"log": "log-0001",
		"customer": "Example Customer",
		"employee": "HR-EMP-0001",
		"employee_name": "Grace Example",
		"state": "Ready",
		"missing_part": "",
		"exclusion_reason": None,
		"references": REFERENCES,
		"from_time": datetime.datetime(2026, 11, 3, 9, 30),
		"billing_rate": 120.0,
		"project": "PROJ-0001",
		"project_name": "Example Website",
		"activity_type": "Consulting",
		"description": "Invented work",
		"sales_invoice": None,
		"stale_reason": None,
		**changes,
	}


def read(**changes) -> ReadEntry:
	return read_entry(row(**changes), zone=ZONE, item=ITEM)


# --- one row --------------------------------------------------------------------------------------------------


def test_a_ready_row_becomes_an_open_entry_with_the_recorded_seconds_of_the_references():
	value = read()
	assert value.customer == "Example Customer"
	entry = value.entry
	assert entry.reference == "TS-0001"
	# Frappe keeps the naive wall-clock time of the site's zone; the entry is that instant.
	assert entry.begin == datetime.datetime(2026, 11, 3, 9, 30, tzinfo=ZONE)
	assert entry.person == "Grace Example"
	assert entry.project == "Example Website"
	assert entry.activity == "Consulting"
	assert entry.item == ITEM
	assert entry.description == "Invented work"
	# The exact seconds, never the float hours of the time log.
	assert entry.seconds == 3000
	assert entry.rate == Decimal("120.0")
	assert entry.state is EntryState.READY
	assert entry.missing == ()
	assert entry.exclusion_reason == ""


def test_the_person_is_the_kimai_user_without_an_employee_or_without_an_employee_name():
	assert read(employee=None, employee_name=None).entry.person == "Ada Example"
	assert read(employee="HR-EMP-0001", employee_name="  ").entry.person == "Ada Example"


def test_project_and_activity_fall_back_to_the_link_and_then_to_the_names_in_kimai():
	assert read(project_name=None).entry.project == "PROJ-0001"
	unmapped = read(
		state="Unmapped", missing_part="Project,Activity", project=None, project_name=None, activity_type=None
	).entry
	assert (unmapped.project, unmapped.activity) == ("Invented Website", "Invented Consulting")


def test_a_missing_description_is_empty_text():
	assert read(description=None).entry.description == ""


def test_an_unmapped_row_carries_its_missing_parts_and_keeps_its_customer():
	value = read(state="Unmapped", missing_part="Activity", activity_type=None)
	assert value.entry.missing == (MappingKind.ACTIVITY,)
	assert value.customer == "Example Customer"


def test_a_row_that_misses_its_customer_has_none_even_when_the_timesheet_names_one():
	assert read(state="Unmapped", missing_part="Customer,Project", customer=None).customer is None
	# The conflict of project and customer reads as both kinds; the customer of the Timesheet is not trusted then.
	conflict = read(state="Unmapped", missing_part="Project of other Customer")
	assert conflict.customer is None
	assert conflict.entry.missing == (MappingKind.CUSTOMER, MappingKind.PROJECT)


def test_an_excluded_row_keeps_its_reason_and_drops_the_missing_part_of_the_last_fetch():
	value = read(state="Excluded", missing_part="Activity", exclusion_reason="Internal meeting")
	assert value.entry.state is EntryState.EXCLUDED
	assert value.entry.missing == ()
	assert value.entry.exclusion_reason == "Internal meeting"
	assert read(state="Excluded", exclusion_reason="Kept apart", customer=None).customer is None


def test_a_reason_left_on_a_row_that_is_not_excluded_is_ignored():
	assert read(exclusion_reason="Taken back in").entry.exclusion_reason == ""


@pytest.mark.parametrize(
	"changes",
	[
		{"references": "{"},
		{"references": None},
		{"references": '{"seconds": 1}'},
		{"state": "Billed"},
		{"state": None},
		{"state": ""},
		{"missing_part": "Activity"},
		{"state": "Unmapped", "missing_part": ""},
		{"state": "Unmapped", "missing_part": "Activity,Project"},
		{"state": "Excluded", "exclusion_reason": " "},
		{"from_time": datetime.datetime(2026, 11, 3, 9, 30, tzinfo=ZONE)},
		{"from_time": "2026-11-03 09:30:00"},
		{"billing_rate": -1.0},
		{"billing_rate": float("nan")},
		{"billing_rate": "120"},
		{"customer": None},
		{"customer": ""},
		{"state": "Unmapped", "missing_part": "Activity", "customer": None},
	],
	ids=lambda changes: ",".join(f"{key}={value!r}" for key, value in changes.items()),
)
def test_a_row_that_cannot_be_read_with_certainty_is_refused_with_its_timesheet(changes):
	with pytest.raises(UnreadableEntry) as caught:
		read(**changes)
	assert caught.value.timesheet == "TS-0001"
	assert str(caught.value).startswith("TS-0001: ")


# --- the rate and the unit ------------------------------------------------------------------------------------


@pytest.mark.parametrize("stored", [None, 0, 0.0, -0.0, Decimal("0"), Decimal("0.000000000")])
def test_no_rate_is_none_because_a_zero_cannot_be_told_from_a_rate_never_set(stored):
	assert rate_of(stored) is None


@pytest.mark.parametrize(
	("stored", "rate"),
	[
		(95.55, Decimal("95.55")),
		(0.1, Decimal("0.1")),
		(120.0, Decimal("120.0")),
		(85, Decimal("85")),
		(Decimal("99.123456789"), Decimal("99.123456789")),
	],
)
def test_a_rate_is_the_decimal_erpnext_stored_not_the_binary_expansion_of_a_float(stored, rate):
	assert rate_of(stored) == rate
	assert str(rate_of(stored)) == str(rate)


@pytest.mark.parametrize("stored", [True, "120", [120]])
def test_a_rate_of_another_type_is_refused(stored):
	with pytest.raises(TypeError):
		rate_of(stored)


@pytest.mark.parametrize("stored", [-0.01, float("inf"), float("nan"), Decimal("NaN"), Decimal("-5")])
def test_a_negative_or_endless_rate_is_refused(stored):
	with pytest.raises(ValueError):
		rate_of(stored)


@pytest.mark.parametrize(("precision", "unit"), [(0, "1"), (2, "0.01"), (3, "0.001"), (9, "0.000000001")])
def test_the_unit_is_the_smallest_amount_the_precision_of_the_currency_can_write(precision, unit):
	assert format(unit_of(precision), "f") == unit


def test_a_precision_that_no_currency_field_can_hold_is_refused():
	for wrong in (-1, 10):
		with pytest.raises(ValueError):
			unit_of(wrong)
	for wrong in (True, "2", 2.0, None):
		with pytest.raises(TypeError):
			unit_of(wrong)


# --- the period -----------------------------------------------------------------------------------------------


def test_the_bounds_of_a_period_are_its_first_midnight_and_the_midnight_after_its_last_day():
	assert period_bounds(NOVEMBER) == (datetime.datetime(2026, 11, 1), datetime.datetime(2026, 12, 1))
	with pytest.raises(TypeError):
		period_bounds((datetime.date(2026, 11, 1), datetime.date(2026, 11, 30)))


@pytest.mark.parametrize(
	"wall_clock",
	[
		datetime.datetime(2026, 10, 31, 23, 59, 59, 999999),
		datetime.datetime(2026, 11, 1, 0, 0),
		datetime.datetime(2026, 11, 1, 0, 0, 1),
		datetime.datetime(2026, 11, 30, 23, 59, 59, 999999),
		datetime.datetime(2026, 12, 1, 0, 0),
		datetime.datetime(2026, 12, 1, 0, 0, 1),
	],
)
@pytest.mark.parametrize(
	"zone", [ZONE, ZoneInfo("UTC"), ZoneInfo("Pacific/Kiritimati"), ZoneInfo("America/New_York")]
)
def test_the_query_bounds_select_exactly_what_the_period_contains_at_both_ends_of_a_month(wall_clock, zone):
	start, end = period_bounds(NOVEMBER)
	assert (start <= wall_clock < end) == NOVEMBER.contains(wall_clock.replace(tzinfo=zone), zone)


def test_the_bounds_and_the_period_agree_on_the_hour_that_happens_twice_when_the_clocks_go_back():
	october = calendar_month(2026, 10)
	start, end = period_bounds(october)
	for fold in (0, 1):
		wall_clock = datetime.datetime(2026, 10, 25, 2, 30, fold=fold)
		assert (start <= wall_clock < end) == october.contains(wall_clock.replace(tzinfo=ZONE), ZONE) is True


# --- many rows ------------------------------------------------------------------------------------------------


def test_a_time_log_on_an_invoice_is_not_open():
	invoiced = frozenset({("TS-0002", "log-0002"), ("TS-0003", "")})
	assert not is_invoiced(row(), invoiced)
	# The time log's own link is set when ERPNext submits the invoice.
	assert is_invoiced(row(sales_invoice="ACC-SINV-0001"), invoiced)
	# A draft or submitted invoice names the Timesheet and the time log in its table of Timesheets.
	assert is_invoiced(row(name="TS-0002", log="log-0002"), invoiced)
	assert not is_invoiced(row(name="TS-0002", log="log-other"), invoiced)
	# A row naming the Timesheet without a time log is taken to cover all of it, so nothing is billed twice.
	assert is_invoiced(row(name="TS-0003", log="log-0003"), invoiced)


def test_reading_keeps_the_open_rows_reports_the_unreadable_ones_and_leaves_out_invoiced_ones():
	rows = [
		row(name="TS-0001", log="log-0001"),
		row(name="TS-0002", log="log-0002", references="not json"),
		row(name="TS-0003", log="log-0003"),
		row(name="TS-0004", log="log-0004", sales_invoice="ACC-SINV-0001"),
		row(name="TS-0000", log="log-0000", state="Paid"),
	]
	invoiced = [
		{"time_sheet": "TS-0003", "timesheet_detail": "log-0003"},
		{"time_sheet": "TS-0009", "timesheet_detail": None},
	]
	reading = read_entries(rows, invoiced, period=NOVEMBER, zone=ZONE, item=ITEM)
	assert [value.entry.reference for value in reading.entries] == ["TS-0001"]
	assert reading.unreadable == ("TS-0000", "TS-0002")


def test_a_timesheet_with_two_open_time_logs_is_unreadable_because_its_seconds_belong_to_one_entry():
	rows = [row(log="log-a"), row(log="log-b"), row(name="TS-0002", log="log-c")]
	reading = read_entries(rows, [], period=NOVEMBER, zone=ZONE, item=ITEM)
	assert reading.unreadable == ("TS-0001",)
	assert [value.entry.reference for value in reading.entries] == ["TS-0002"]
	# Once one of the two is on an invoice, the other is the entry.
	invoiced = [{"time_sheet": "TS-0001", "timesheet_detail": "log-a"}]
	reading = read_entries(rows[:2], invoiced, period=NOVEMBER, zone=ZONE, item=ITEM)
	assert reading.unreadable == ()
	assert len(reading.entries) == 1


def test_a_row_outside_the_period_is_left_out_even_if_a_query_returned_it():
	rows = [row(from_time=datetime.datetime(2026, 12, 1, 0, 0))]
	assert read_entries(rows, [], period=NOVEMBER, zone=ZONE, item=ITEM).entries == ()


def test_reading_refuses_choices_that_were_not_made_before_any_row_is_looked_at():
	with pytest.raises(TypeError):
		read_entries([], [], period="2026-11", zone=ZONE, item=ITEM)
	with pytest.raises(TypeError):
		read_entries([], [], period=NOVEMBER, zone="Europe/Berlin", item=ITEM)
	with pytest.raises(TypeError):
		read_entries([], [], period=NOVEMBER, zone=ZONE, item=None)
	with pytest.raises(ValueError):
		read_entries([], [], period=NOVEMBER, zone=ZONE, item=" ")


def test_entries_are_filed_by_customer_and_those_missing_their_customer_apart():
	values = [
		read(name="TS-0001"),
		read(name="TS-0002", customer="Other Customer"),
		read(name="TS-0003", state="Unmapped", missing_part="Customer,Project", customer=None),
		read(name="TS-0004", state="Unmapped", missing_part="Project of other Customer"),
		# Excluded and without a customer: no row can show it, and it is never billed.
		read(name="TS-0005", state="Excluded", exclusion_reason="Kept apart", customer=None),
		read(name="TS-0006"),
	]
	customers, unassigned = by_customer(values)
	assert {name: [entry.reference for entry in entries] for name, entries in customers.items()} == {
		"Example Customer": ["TS-0001", "TS-0006"],
		"Other Customer": ["TS-0002"],
	}
	assert [entry.reference for entry in unassigned] == ["TS-0003", "TS-0004"]
	assert [entry.reference for entry in of_customer(values, "Example Customer")] == ["TS-0001", "TS-0006"]
	assert of_customer(values, "Nobody") == []


# --- what the overview shows besides the customers' entries ------------------------------------------------------


@pytest.mark.parametrize(
	("changes", "reason"),
	[
		({"state": "Paid"}, UnreadableReason.STATE),
		({"state": "Ready", "missing_part": "Activity"}, UnreadableReason.STATE),
		({"state": "Unmapped", "missing_part": "Team"}, UnreadableReason.STATE),
		({"references": "not json"}, UnreadableReason.REFERENCES),
		({"from_time": "2026-11-03 09:30"}, UnreadableReason.BEGIN),
		({"billing_rate": -1.0}, UnreadableReason.RATE),
		({"customer": None}, UnreadableReason.CUSTOMER),
		# Every part reads, but an excluded entry without its reason contradicts itself.
		({"state": "Excluded", "exclusion_reason": None}, UnreadableReason.RECORD),
	],
)
def test_an_unreadable_row_names_the_part_that_is_not_what_the_app_writes(changes, reason):
	with pytest.raises(UnreadableEntry) as caught:
		read(**changes)
	assert (caught.value.timesheet, caught.value.reason) == ("TS-0001", reason)
	assert UnreadableEntry("TS-0009", "why").reason is UnreadableReason.RECORD


def test_the_reading_names_the_customer_and_the_reason_of_each_unreadable_timesheet():
	rows = [
		row(name="TS-0001", log="log-a"),
		row(name="TS-0001", log="log-b", customer="Other Customer"),
		row(name="TS-0002", log="log-c", references="not json"),
		row(name="TS-0003", log="log-d", state="Paid", customer=None),
		row(name="TS-0004", log="log-e", state="Paid", customer="  "),
		row(name="TS-0005", log="log-f"),
	]
	reading = read_entries(rows, [], period=NOVEMBER, zone=ZONE, item=ITEM)
	assert reading.unreadable == ("TS-0001", "TS-0002", "TS-0003", "TS-0004")
	assert reading.problems == (
		UnreadableTimesheet("TS-0001", "Example Customer", "several_time_logs"),
		UnreadableTimesheet("TS-0002", "Example Customer", "references"),
		UnreadableTimesheet("TS-0003", None, "state"),
		UnreadableTimesheet("TS-0004", None, "state"),
	)
	assert [value.entry.reference for value in reading.entries] == ["TS-0005"]
	assert [reason.value for reason in UnreadableReason] == [
		"several_time_logs",
		"state",
		"references",
		"begin",
		"rate",
		"customer",
		"record",
	]


def test_a_project_of_another_customer_is_unassigned_and_names_the_customer_it_blocks():
	value = read(state="Unmapped", missing_part="Project of other Customer")
	assert (value.customer, value.conflict) == (None, "Example Customer")
	assert (
		read(state="Unmapped", missing_part="Customer,Project", customer="Example Customer").conflict is None
	)
	assert read(state="Unmapped", missing_part="Project of other Customer", customer=None).conflict is None
	assert read().conflict is None


def test_the_entries_are_sorted_out_for_the_overview_and_for_the_entries_without_a_customer():
	values = [
		read(name="TS-0001"),
		read(name="TS-0003", state="Unmapped", missing_part="Customer,Project", customer=None),
		read(name="TS-0004", state="Unmapped", missing_part="Project of other Customer"),
		read(name="TS-0005", state="Excluded", exclusion_reason="Kept apart", customer=None),
		read(
			name="TS-0006",
			state="Unmapped",
			missing_part="Project of other Customer",
			customer="Other Customer",
		),
		read(name="TS-0007", state="Excluded", exclusion_reason="Goodwill"),
	]
	found = sort_out(values)
	assert {name: [entry.reference for entry in entries] for name, entries in found.customers.items()} == {
		"Example Customer": ["TS-0001", "TS-0007"],
	}
	assert [entry.reference for entry in found.unassigned] == ["TS-0003", "TS-0004", "TS-0006"]
	assert [entry.reference for entry in found.excluded] == ["TS-0005"]
	assert found.conflicts == {"Example Customer": ["TS-0004"], "Other Customer": ["TS-0006"]}
	# The preview of a customer holds the conflict its Timesheet names, so the draft is blocked as the row is.
	assert [entry.reference for entry in for_customer(values, "Example Customer")] == [
		"TS-0001",
		"TS-0004",
		"TS-0007",
	]
	assert [entry.reference for entry in for_customer(values, "Other Customer")] == ["TS-0006"]
	assert [entry.reference for entry in without_customer(values)] == [
		"TS-0003",
		"TS-0004",
		"TS-0005",
		"TS-0006",
	]


# --- the Kimai values of the missing parts ----------------------------------------------------------------------


def test_an_unmapped_row_names_each_missing_part_with_the_kimai_id_and_name_of_its_references():
	value = read(
		state="Unmapped", missing_part="Project,Activity", project=None, project_name=None, activity_type=None
	)
	assert value.entry.missing_parts == (
		MissingPart(MappingKind.PROJECT, 200, "Invented Website"),
		MissingPart(MappingKind.ACTIVITY, 300, "Invented Consulting"),
	)
	conflict = read(state="Unmapped", missing_part="Project of other Customer")
	assert conflict.entry.missing_parts == (
		MissingPart(MappingKind.CUSTOMER, 100, "Invented Customer Ltd"),
		MissingPart(MappingKind.PROJECT, 200, "Invented Website"),
	)
	assert read().entry.missing_parts == ()
	excluded = read(state="Excluded", missing_part="Activity", exclusion_reason="Internal meeting")
	assert excluded.entry.missing_parts == ()


# --- a selection of entries -------------------------------------------------------------------------------------


def test_a_selection_is_read_in_the_order_asked_whatever_period_its_entries_fall_into():
	rows = [
		row(name="TS-0001"),
		row(name="TS-0002", log="log-0002", from_time=datetime.datetime(2025, 1, 6, 8, 0)),
		row(name="TS-0003", log="log-0003", state="Excluded", exclusion_reason="Invented reason"),
	]
	found = read_selection(rows, [], ("TS-0003", "TS-0001", "TS-0002"), zone=ZONE, item=ITEM)
	assert [entry.reference for entry in found] == ["TS-0003", "TS-0001", "TS-0002"]
	assert [entry.seconds for entry in found] == [3000, 3000, 3000]


def test_a_selection_refuses_every_name_that_is_not_an_open_entry_read_with_certainty():
	rows = [
		row(name="TS-0001"),
		row(name="TS-0002", log="log-0002", sales_invoice="ACC-SINV-2026-00001"),
		row(name="TS-0003", log="log-0003", references="not json"),
		row(name="TS-0004", log="log-0004"),
		row(name="TS-0005", log="log-0005"),
		row(name="TS-0005", log="log-0006"),
	]
	invoiced = [{"time_sheet": "TS-0004", "timesheet_detail": "log-0004"}]
	names = ("TS-0009", "TS-0001", "TS-0002", "TS-0003", "TS-0004", "TS-0005")
	with pytest.raises(NotOpen) as caught:
		read_selection(rows, invoiced, names, zone=ZONE, item=ITEM)
	assert caught.value.names == ("TS-0002", "TS-0003", "TS-0004", "TS-0005", "TS-0009")
	assert isinstance(caught.value, ValueError)


def test_a_selection_takes_an_excluded_entry_whatever_its_stale_mark_but_no_other_stale_entry():
	rows = [
		row(
			name="TS-0001",
			state="Excluded",
			exclusion_reason="Invented reason",
			stale_reason="Gone from Kimai",
		),
		row(name="TS-0002", log="log-0002", stale_reason="Changed"),
		row(name="TS-0003", log="log-0003"),
	]
	# An excluded entry is shown as excluded and offered to be taken back in, so it is added up as every excluded
	# entry is: its recorded seconds, rounded by the rule. The page bills none of it either way.
	found = read_selection(rows, [], ("TS-0001", "TS-0003"), zone=ZONE, item=ITEM)
	assert [(entry.reference, entry.seconds) for entry in found] == [("TS-0001", 3000), ("TS-0003", 3000)]
	assert found[0].stale is StaleReason.GONE
	with pytest.raises(NotOpen) as caught:
		read_selection(rows, [], ("TS-0001", "TS-0002"), zone=ZONE, item=ITEM)
	assert caught.value.names == ("TS-0002",)


def test_a_selection_refuses_choices_that_were_not_made_as_reading_does():
	with pytest.raises(TypeError, match="zone"):
		read_selection([row()], [], ("TS-0001",), zone="Europe/Berlin", item=ITEM)
	with pytest.raises(ValueError, match="item"):
		read_selection([row()], [], ("TS-0001",), zone=ZONE, item=" ")


# --- the company of the invoice ---------------------------------------------------------------------------------


def test_an_entry_of_another_company_than_the_invoice_is_marked():
	reading = read_entries(
		[row(company="Other Example Ltd")], [], period=NOVEMBER, zone=ZONE, item=ITEM, company="Example GmbH"
	)
	assert reading.entries[0].entry.other_company is True


def test_an_entry_without_a_company_is_not_the_invoice_company():
	"""Fail closed: the fetch always stores a company, so an empty one is a record nobody can vouch for."""
	reading = read_entries(
		[row(company=None)], [], period=NOVEMBER, zone=ZONE, item=ITEM, company="Example GmbH"
	)
	assert reading.entries[0].entry.other_company is True


def test_an_entry_of_the_invoice_company_is_not_marked():
	reading = read_entries(
		[row(company="Example GmbH")], [], period=NOVEMBER, zone=ZONE, item=ITEM, company="Example GmbH"
	)
	assert reading.entries[0].entry.other_company is False


def test_without_a_company_to_compare_no_entry_is_marked():
	assert (
		read_entries([row()], [], period=NOVEMBER, zone=ZONE, item=ITEM).entries[0].entry.other_company
		is False
	)


# --- the stale mark of a freed Timesheet --------------------------------------------------------------------------


@pytest.mark.parametrize(
	("stored", "expected"),
	[(None, None), ("", None), ("Gone from Kimai", StaleReason.GONE), ("Changed", StaleReason.CHANGED)],
)
def test_the_stale_mark_is_read_into_its_stable_code(stored, expected):
	assert read(stale_reason=stored).entry.stale is expected


@pytest.mark.parametrize("stored", ["Gone", "changed", 1])
def test_a_stale_mark_the_fetch_never_writes_makes_the_row_unreadable(stored):
	with pytest.raises(UnreadableEntry) as caught:
		read(stale_reason=stored)
	assert caught.value.reason is UnreadableReason.STATE


def test_a_stale_entry_stays_filed_under_its_customer_and_is_read_like_any_other():
	reading = read_entries(
		[row(stale_reason="Gone from Kimai"), row(name="TS-0002", log="log-0002")],
		[],
		period=NOVEMBER,
		zone=ZONE,
		item=ITEM,
	)
	assert [(value.customer, value.entry.reference, value.entry.stale) for value in reading.entries] == [
		("Example Customer", "TS-0001", StaleReason.GONE),
		("Example Customer", "TS-0002", None),
	]
	assert reading.unreadable == ()


def test_a_selection_refuses_a_stale_entry_since_its_stored_hours_are_not_kimais():
	rows = [row(stale_reason="Changed"), row(name="TS-0002", log="log-0002")]
	with pytest.raises(NotOpen) as caught:
		read_selection(rows, [], ["TS-0002", "TS-0001"], zone=ZONE, item=ITEM)
	assert caught.value.names == ("TS-0001",)
	assert [value.reference for value in read_selection(rows, [], ["TS-0002"], zone=ZONE, item=ITEM)] == [
		"TS-0002"
	]


# --- Timesheets the user may not read ---------------------------------------------------------------------------


def test_the_hidden_open_timesheets_are_counted_once_each_by_the_customer_their_record_names():
	rows = [
		row(name="TS-0001"),
		# Hidden, two open time logs: one Timesheet, counted once.
		row(name="TS-0002", log="log-0002"),
		row(name="TS-0002", log="log-0003"),
		row(name="TS-0003", log="log-0004", customer="Other Example"),
		# Hidden and without a customer, or a blank one: counted with the unassigned.
		row(name="TS-0004", log="log-0005", customer=None),
		row(name="TS-0005", log="log-0006", customer=" "),
		# Hidden, of a customer the user may not read: attributed to no one and not counted.
		row(name="TS-0006", log="log-0007", customer="Secret Example"),
		# Hidden but no longer open: on an invoice by its own column or by an invoice's table.
		row(name="TS-0007", log="log-0008", sales_invoice="ACC-SINV-2026-00001"),
		row(name="TS-0008", log="log-0009"),
	]
	invoiced = [{"time_sheet": "TS-0008", "timesheet_detail": None}]
	readable = {"TS-0001"}
	customers = {"Example Customer", "Other Example"}
	assert count_hidden(rows, invoiced, readable, customers) == {
		"Example Customer": 1,
		"Other Example": 1,
		None: 2,
	}
	assert count_hidden(rows, invoiced, {value["name"] for value in rows}, customers) == {}
	assert count_hidden([], [], (), ()) == {}
