"""The decisions of the overview that need no site: which Timesheets a request means, how the stored values of a
Timesheet read as the states of an entry, how grouped counts add up to the totals, and what a page holds.

stempelwerk.overview.rules has no Frappe import, so every rule is tested here without a bench. The filters are the
plain triples Frappe's query engine takes; that the site reads them as they are meant is tested with a bench in
test_overview_site."""

import datetime
from decimal import Decimal

import pytest

from stempelwerk import api_contract as contract
from stempelwerk import timesheet_fields as fields
from stempelwerk.api_contract import EntryState, Mark, StaleReason, StateFilter
from stempelwerk.mapping.rules import PROJECT_OF_OTHER_CUSTOMER, MappingKind
from stempelwerk.overview import rules

NOVEMBER = contract.read_period("2026-11")

# What every request asks for besides its own filters: a Timesheet of the app that is not cancelled.
IMPORTED = (("docstatus", "<", 2), (fields.KIMAI_ID, "is", "set"))
IN_NOVEMBER = ("start_date", "between", ("2026-11-01", "2026-11-30"))


def references(**names) -> str:
	parts = {
		"user": (4, "Ada Example"),
		"customer": (11, "Invented Customer Ltd"),
		"project": (21, "Invented Website"),
		"activity": (31, "Invented Consulting"),
	}
	parts.update(names)
	return fields.dump_references(
		fields.KimaiReferences(
			**{part: fields.KimaiReference(*value) for part, value in parts.items()},
			seconds=5400,
			reported_seconds=5400,
		)
	)


def group(entries: int, hours: object, **values) -> dict:
	"""A row of the grouped count: the stored values the group shares, its entries and the sum of their hours."""
	return {
		"state": "Mapped",
		"missing_part": "",
		"stale": "",
		"pending": 0,
		"marked": 0,
		"entries": entries,
		"hours": hours,
		**values,
	}


def row(**values) -> dict:
	"""A row of the list as the site reads it: the Timesheet with the one row the app writes."""
	return {
		"timesheet": "TS-2026-00007",
		"kimai_id": "4711",
		"date": datetime.date(2026, 11, 3),
		"company": "Example Works Ltd",
		"hours": Decimal("1.500000000"),
		"description": "Invented work on the example project",
		"customer": "Example Customer",
		"project": "PROJ-0001",
		"activity_type": "Consulting",
		"employee": "HR-EMP-00001",
		"employee_name": "Ada Example",
		"state": "Mapped",
		"missing_part": "",
		"stale": "",
		"pending": 0,
		"exported_at": None,
		"references": references(),
		**values,
	}


LABELS = {MappingKind.CUSTOMER: {"Example Customer": "Example Customer Ltd"}, MappingKind.PROJECT: {}}


# The period and the filters


def test_a_period_covers_its_first_and_its_last_day():
	assert rules.bounds(NOVEMBER) == ("2026-11-01", "2026-11-30")
	assert rules.bounds(contract.read_period("2026-02-27..2026-03-01")) == ("2026-02-27", "2026-03-01")
	assert rules.bounds(contract.read_period("2028-02")) == ("2028-02-01", "2028-02-29")


def test_the_overview_counts_the_imported_timesheets_that_start_in_the_period():
	where = rules.overview_where(contract.read_overview("2026-11"))
	assert where.filters == (*IMPORTED, IN_NOVEMBER)
	assert where.or_filters == ()


def test_a_customer_narrows_the_totals_and_the_value_for_none_asks_for_an_empty_customer():
	named = rules.overview_where(contract.read_overview("2026-11", "Example Customer"))
	assert named.filters == (*IMPORTED, IN_NOVEMBER, ("customer", "=", "Example Customer"))
	without = rules.overview_where(contract.read_overview("2026-11", contract.NO_CUSTOMER))
	assert without.filters == (*IMPORTED, IN_NOVEMBER, ("customer", "is", "not set"))
	assert named.or_filters == without.or_filters == ()


def test_the_customers_follow_the_period_alone():
	for customer in (None, "Example Customer", contract.NO_CUSTOMER):
		where = rules.customers_where(contract.read_overview("2026-11", customer))
		assert where == rules.Where((*IMPORTED, IN_NOVEMBER), ())


@pytest.mark.parametrize(
	("state", "filters", "or_filters"),
	[
		(None, (), ()),
		("all", (), ()),
		("mapped", ((fields.STATE, "=", "Mapped"),), ()),
		# Everything that is not exactly Mapped, an empty state among it, as state_of reads it.
		("unmapped", (), ((fields.STATE, "!=", "Mapped"), (fields.STATE, "is", "not set"))),
		("mark_set", ((fields.EXPORTED_AT, "is", "set"),), ()),
		("mark_pending", ((fields.EXPORTED_AT, "is", "not set"), (fields.EXPORT_PENDING, "=", 1)), ()),
		# The two reasons stale_of knows, so the list holds exactly what the total of the stale entries counts.
		("stale", ((fields.STALE, "in", ("Gone from Kimai", "Changed")),), ()),
	],
)
def test_the_entries_follow_the_period_the_customer_and_one_state(state, filters, or_filters):
	where = rules.entries_where(contract.read_entries("2026-11", "Example Customer", state))
	assert where.filters == (*IMPORTED, IN_NOVEMBER, ("customer", "=", "Example Customer"), *filters)
	assert where.or_filters == or_filters


def test_every_state_of_the_filter_has_its_condition():
	for state in StateFilter:
		rules.entries_where(contract.read_entries("2026-11", None, state.value))
	with pytest.raises(ValueError):
		rules.entries_where(contract.EntriesRequest(NOVEMBER, None, "outdated", 1))


def test_the_stale_filter_asks_for_every_reason_an_entry_can_carry_and_for_no_other():
	((_, operator, reasons),) = rules.entries_where(contract.read_entries("2026-11", None, "stale")).filters[
		len(IMPORTED) + 1 :
	]
	assert operator == "in"
	assert {rules.stale_of(reason) for reason in reasons} == set(StaleReason)
	assert set(reasons) == {reason.value for reason in fields.Stale}


def test_the_filters_are_plain_values_that_nothing_changes_afterwards():
	where = rules.entries_where(contract.read_entries("2026-11", contract.NO_CUSTOMER, "unmapped", 2))
	for condition in (*where.filters, *where.or_filters):
		assert type(condition) is tuple and len(condition) == 3
		assert all(type(part) in (str, int, tuple) for part in condition)
	with pytest.raises(AttributeError):
		where.filters = ()


# The stored values of a Timesheet as the states of an entry


def test_an_entry_is_mapped_only_when_its_timesheet_says_exactly_that():
	assert rules.state_of("Mapped") is EntryState.MAPPED
	for stored in ("Unmapped", "", None, "mapped", "Ready", " Mapped", 1):
		assert rules.state_of(stored) is EntryState.UNMAPPED


def test_a_stale_reason_is_read_from_its_stored_text_and_nothing_else_is_one():
	assert rules.stale_of("Gone from Kimai") is StaleReason.GONE
	assert rules.stale_of("Changed") is StaleReason.CHANGED
	for stored in ("", None, "changed", "Stale", 0):
		assert rules.stale_of(stored) is None


def test_the_mark_is_set_once_kimai_took_it_pending_while_it_is_due_and_none_otherwise():
	taken = datetime.datetime(2026, 11, 3, 9, 30)
	assert rules.mark_of(taken, 0) is Mark.SET
	# The time says Kimai took the mark; a flag left beside it does not take that back.
	assert rules.mark_of(taken, 1) is Mark.SET
	assert rules.mark_of(None, 1) is Mark.PENDING
	assert rules.mark_of(None, 0) is Mark.NONE
	assert rules.mark_of(None, None) is Mark.NONE
	assert rules.mark_of("", 0) is Mark.NONE


def test_the_missing_kinds_are_those_of_an_unmapped_entry_in_the_fixed_order():
	assert rules.missing_of("Unmapped", "Project,User") == (MappingKind.PROJECT, MappingKind.USER)
	assert rules.missing_of("Unmapped", PROJECT_OF_OTHER_CUSTOMER) == (
		MappingKind.CUSTOMER,
		MappingKind.PROJECT,
	)
	assert rules.missing_of("Unmapped", "") == ()
	assert rules.missing_of("Unmapped", None) == ()


def test_a_mapped_entry_misses_nothing_and_an_unreadable_reason_names_no_kind():
	assert rules.missing_of("Mapped", "Project") == ()
	for stored in ("User,Project", "Team", "Project,", 7):
		assert rules.missing_of("Unmapped", stored) == ()


# The totals


def test_the_totals_add_the_groups_up_per_state():
	totals = rules.totals(
		[
			group(40, Decimal("31.500000000"), marked=1),
			group(3, Decimal("2.250000000"), pending=1),
			group(2, Decimal("1.000000000"), state="Unmapped", missing_part="Project", pending=1),
			group(1, Decimal("0.750000000"), state="Unmapped", missing_part="Customer,Project", marked=1),
			group(1, Decimal("4.000000000"), stale="Changed", marked=1),
			group(1, Decimal("2.000000000"), stale="Gone from Kimai"),
		]
	)
	assert totals.as_json() == {
		"all": {"entries": 48, "hours": 41.5},
		"mapped": {"entries": 45, "hours": 39.75},
		"unmapped": {"entries": 3, "hours": 1.75},
		"stale": {"entries": 2, "hours": 6.0},
		"mark_set": {"entries": 42, "hours": 36.25},
		"mark_pending": {"entries": 5, "hours": 3.25},
	}


def test_mapped_and_unmapped_add_up_to_all_whatever_the_stored_state():
	totals = rules.totals(
		[
			group(2, 1.5),
			group(1, 1, state=None),
			group(1, "0.25", state="Ready"),
			group(1, None, state=""),
		]
	)
	assert (totals.all.entries, totals.mapped.entries, totals.unmapped.entries) == (5, 2, 3)
	assert (totals.all.hours, totals.mapped.hours, totals.unmapped.hours) == (2.75, 1.5, 1.25)


def test_the_hours_are_added_exactly_and_answered_as_a_number():
	# Ten times a tenth of an hour is one hour, which the sum of ten binary tenths is not.
	totals = rules.totals([group(1, Decimal("0.100000000")) for _ in range(10)])
	assert totals.all == contract.Total(10, 1.0)
	assert type(totals.all.hours) is float
	assert type(totals.all.entries) is int
	assert rules.totals([group(3, 0.1), group(3, 0.2)]).all.hours == 0.3


def test_no_group_gives_totals_of_zero():
	totals = rules.totals([])
	for key in contract.TOTALS_KEYS:
		assert getattr(totals, key) == contract.Total(0, 0.0)


def test_a_mark_that_is_set_is_not_counted_as_pending_as_well():
	totals = rules.totals([group(2, 2, marked=1, pending=1)])
	assert (totals.mark_set.entries, totals.mark_pending.entries) == (2, 0)


def test_the_missing_kinds_count_the_unmapped_entries_under_each_kind_they_miss():
	missing = rules.missing(
		[
			group(40, 30),
			group(2, 1, state="Unmapped", missing_part="Project"),
			group(1, 1, state="Unmapped", missing_part="Customer,Project"),
			group(4, 1, state="Unmapped", missing_part="User"),
			group(1, 1, state="Unmapped", missing_part=PROJECT_OF_OTHER_CUSTOMER),
			# Neither a mapped entry nor an unreadable reason is counted under a kind.
			group(5, 1, state="Mapped", missing_part="Activity"),
			group(1, 1, state="Unmapped", missing_part="Team"),
			group(1, 1, state="Unmapped", missing_part=None),
		]
	)
	assert missing == {
		MappingKind.CUSTOMER: 2,
		MappingKind.PROJECT: 4,
		MappingKind.ACTIVITY: 0,
		MappingKind.USER: 4,
	}
	assert list(missing) == list(MappingKind)


# The customers of the period


def customer_group(customer: object, state: object, entries: int, hours: object) -> dict:
	return {"customer": customer, "state": state, "entries": entries, "hours": hours}


def test_the_customers_of_a_period_carry_their_totals_and_how_many_entries_are_unmapped():
	customers, without = rules.customers(
		[
			customer_group("CUST-0002", "Mapped", 10, Decimal("8.000000000")),
			customer_group("CUST-0002", "Unmapped", 2, Decimal("1.500000000")),
			customer_group("CUST-0001", "Mapped", 1, Decimal("0.250000000")),
			customer_group(None, "Unmapped", 3, Decimal("2.000000000")),
			customer_group("", "Unmapped", 1, Decimal("1.000000000")),
		],
		{"CUST-0002": "Example Customer Ltd", "CUST-0001": "Zeta Example"},
	)
	assert [customer.as_json() for customer in customers] == [
		{
			"customer": "CUST-0002",
			"label": "Example Customer Ltd",
			"entries": 12,
			"hours": 9.5,
			"unmapped": 2,
		},
		{"customer": "CUST-0001", "label": "Zeta Example", "entries": 1, "hours": 0.25, "unmapped": 0},
	]
	assert without == contract.Total(4, 3.0)


def test_the_customers_are_listed_by_the_name_shown_whatever_its_case_and_then_by_their_own_name():
	customers, _ = rules.customers(
		[
			customer_group("C", "Mapped", 1, 1),
			customer_group("B", "Mapped", 1, 1),
			customer_group("A", "Mapped", 1, 1),
			customer_group("D", "Mapped", 1, 1),
		],
		{"A": "same", "B": "Same", "C": "alpha"},
	)
	# A customer without a name to show is listed under its own name.
	assert [(customer.customer, customer.label) for customer in customers] == [
		("C", "alpha"),
		("D", "D"),
		("A", "same"),
		("B", "Same"),
	]


def test_a_period_without_entries_has_no_customer_and_nothing_without_one():
	assert rules.customers([], {}) == ((), contract.Total(0, 0.0))


# The pages


def test_a_page_starts_after_the_hundreds_before_it():
	assert rules.offset(1) == 0
	assert rules.offset(2) == contract.PAGE_SIZE == 100
	assert rules.offset(contract.MAX_PAGE) == 999_900
	for page in (0, -1, True, "2", 1.0, None):
		with pytest.raises(ValueError):
			rules.offset(page)


def day_group(date: datetime.date, entries: int, hours: object) -> dict:
	return {"date": date, "entries": entries, "hours": hours}


DAYS = [
	day_group(datetime.date(2026, 11, 2), 60, Decimal("45.000000000")),
	day_group(datetime.date(2026, 11, 4), 30, Decimal("20.500000000")),
	day_group(datetime.date(2026, 11, 3), 120, Decimal("90.250000000")),
]


def test_the_entries_that_match_are_those_of_every_day():
	assert rules.matching(DAYS) == 210
	assert rules.matching([]) == 0


def test_the_days_of_a_page_carry_the_total_of_all_their_entries_latest_first():
	# The second page holds the last 50 entries of the third and the first 50 of the second of November.
	on_page = [datetime.date(2026, 11, 3)] * 50 + [datetime.date(2026, 11, 2)] * 50
	days = rules.days(DAYS, on_page)
	assert [day.as_json() for day in days] == [
		{"date": "2026-11-03", "entries": 120, "hours": 90.25},
		{"date": "2026-11-02", "entries": 60, "hours": 45.0},
	]
	assert rules.days(DAYS, []) == ()


def test_a_day_on_the_page_that_the_count_does_not_know_is_refused():
	with pytest.raises(ValueError):
		rules.days(DAYS, [datetime.date(2026, 11, 5)])


# An entry of the list


def test_a_row_reads_as_the_entry_the_page_shows():
	entry = rules.entry(row(exported_at=datetime.datetime(2026, 11, 3, 18, 5, 9)), LABELS)
	assert entry.as_json() == {
		"timesheet": "TS-2026-00007",
		"kimai_id": 4711,
		"date": "2026-11-03",
		"company": "Example Works Ltd",
		"hours": 1.5,
		"description": "Invented work on the example project",
		"customer": {
			"value": "Example Customer",
			"label": "Example Customer Ltd",
			"kimai": {"id": 11, "name": "Invented Customer Ltd"},
		},
		# A document without a name to show is shown by its own name.
		"project": {
			"value": "PROJ-0001",
			"label": "PROJ-0001",
			"kimai": {"id": 21, "name": "Invented Website"},
		},
		"activity": {
			"value": "Consulting",
			"label": "Consulting",
			"kimai": {"id": 31, "name": "Invented Consulting"},
		},
		"user": {"value": "HR-EMP-00001", "label": "Ada Example", "kimai": {"id": 4, "name": "Ada Example"}},
		"state": "mapped",
		"missing": [],
		"stale": None,
		"mark": "set",
		"marked_at": "2026-11-03 18:05:09",
	}
	assert set(entry.as_json()) == set(contract.ENTRY_KEYS)


def test_an_unmapped_row_keeps_its_parts_empty_and_names_the_kimai_values_to_map():
	entry = rules.entry(
		row(
			state="Unmapped",
			missing_part="Project,User",
			project=None,
			employee="",
			employee_name=None,
			pending=1,
			description=None,
		),
		LABELS,
	).as_json()
	assert entry["state"] == "unmapped"
	assert entry["missing"] == ["Project", "User"]
	assert entry["project"] == {"value": None, "label": None, "kimai": {"id": 21, "name": "Invented Website"}}
	assert entry["user"] == {"value": None, "label": None, "kimai": {"id": 4, "name": "Ada Example"}}
	assert entry["customer"]["value"] == "Example Customer"
	assert entry["mark"] == "pending"
	assert entry["marked_at"] is None
	assert entry["description"] == ""


def test_an_employee_without_a_name_is_shown_by_the_document():
	entry = rules.entry(row(employee_name=""), LABELS)
	assert entry.user.label == "HR-EMP-00001"


def test_a_stale_row_says_why_beside_its_state():
	entry = rules.entry(row(stale="Gone from Kimai"), LABELS)
	assert (entry.state, entry.stale, entry.mark) == (EntryState.MAPPED, StaleReason.GONE, Mark.NONE)


def test_references_that_cannot_be_read_leave_the_kimai_values_out_and_the_row_in_the_list():
	for stored in (None, "", "{}", "not json", references()[:-1]):
		entry = rules.entry(row(references=stored), LABELS)
		assert [getattr(entry, part).kimai for part in contract.PARTS] == [None] * 4
		assert entry.customer.value == "Example Customer"


def test_a_kimai_id_the_app_did_not_write_reads_as_no_entry_of_kimai():
	for stored in ("012", "", None, "4711 ", 4711):
		assert rules.entry(row(kimai_id=stored), LABELS).kimai_id == 0


def test_the_hours_and_the_day_of_a_row_are_a_number_and_a_date():
	entry = rules.entry(row(hours=None), LABELS)
	assert entry.hours == 0.0 and type(entry.hours) is float
	assert entry.date == datetime.date(2026, 11, 3)
	assert type(rules.entry(row(hours=0.25), LABELS).hours) is float


def test_the_keys_of_the_rows_are_named_once_for_the_site():
	assert set(rules.GROUP_KEYS) == set(group(0, 0))
	assert set(rules.CUSTOMER_GROUP_KEYS) == set(customer_group(None, None, 0, 0))
	assert set(rules.DAY_GROUP_KEYS) == set(day_group(datetime.date(2026, 11, 2), 0, 0))
	assert set(rules.ROW_KEYS) == set(row())
