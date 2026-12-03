"""The comparison of the reconciliation, without a bench: the records of ERPNext and of Kimai of each kind go in,
and a plan comes out that says for every record whether it is mapped, created in Kimai or left open, and why.

A name matches when it is the same letter for letter after the spaces around it are cut off. Whatever does not match
exactly one record stays open. All names are invented."""

import dataclasses

import pytest

from stempelwerk.settings_rules import SyncMode
from stempelwerk.sync import reconcile_rules as rules
from stempelwerk.sync import result as sync_result
from stempelwerk.sync.reconcile_rules import Held, Plan, Record, Row, Side
from stempelwerk.sync.rules import Kind

OFF, RELEASED_ONLY, ALL = SyncMode.OFF, SyncMode.RELEASED_ONLY, SyncMode.ALL
NOTHING = Side(OFF)


def plan(customers=NOTHING, projects=NOTHING, activities=NOTHING, *, create=True) -> Plan:
	return rules.plan(customers, projects, activities, create=create)


def of(kind: Kind, side: Side, *, create=True):
	"""The plan of one kind alone, the other two switched off."""
	sides = {Kind.CUSTOMER: NOTHING, Kind.PROJECT: NOTHING, Kind.ACTIVITY: NOTHING, kind: side}
	return plan(*sides.values(), create=create).of(kind)


def opened(kind_plan) -> list[tuple]:
	return [(row.record, row.kimai_id, row.reason) for row in kind_plan.open]


PLAIN = [Kind.CUSTOMER, Kind.ACTIVITY]


# --- one kind without a parent ------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", PLAIN)
def test_a_record_whose_name_one_free_record_of_kimai_has_is_mapped_to_it(kind):
	side = Side(ALL, (Record("R-1", "Invented North"),), (Held(7, "Invented North"),))

	found = of(kind, side)

	assert found.map == (Row(record="R-1", name="Invented North", kimai_id=7, kimai_name="Invented North"),)
	assert (found.create, found.open, found.takes_part) == ((), (), True)


@pytest.mark.parametrize("kind", PLAIN)
def test_a_record_kimai_has_none_of_is_created(kind):
	side = Side(ALL, (Record("R-1", "Invented North"),), ())

	found = of(kind, side)

	assert found.create == (Row(record="R-1", name="Invented North"),)
	assert (found.map, found.open) == ((), ())


def test_the_spaces_around_a_name_do_not_count_and_the_name_of_kimai_is_kept_as_it_is():
	side = Side(ALL, (Record("R-1", "  Invented North "),), (Held(7, " Invented North  "),))

	(row,) = of(Kind.CUSTOMER, side).map

	assert (row.kimai_id, row.name, row.kimai_name) == (7, "Invented North", " Invented North  ")


@pytest.mark.parametrize(
	"other", ["invented north", "Invented  North", "Invented North Ltd", "Invented Nörth"]
)
def test_any_other_difference_of_a_name_is_another_name(other):
	side = Side(ALL, (Record("R-1", "Invented North"),), (Held(7, other),))

	found = of(Kind.CUSTOMER, side)

	assert [row.record for row in found.create] == ["R-1"]
	assert opened(found) == [(None, 7, rules.FOREIGN)]


def test_two_records_of_kimai_with_the_name_leave_all_three_open():
	side = Side(
		ALL, (Record("R-1", "Invented North"),), (Held(7, "Invented North"), Held(8, "Invented North "))
	)

	found = of(Kind.CUSTOMER, side)

	assert (found.map, found.create) == ((), ())
	assert opened(found) == [
		("R-1", None, rules.AMBIGUOUS_NAME),
		(None, 7, rules.AMBIGUOUS_NAME),
		(None, 8, rules.AMBIGUOUS_NAME),
	]


def test_two_records_of_erpnext_with_the_name_are_neither_mapped_nor_created():
	records = (Record("R-2", "Invented North"), Record("R-1", " Invented North"))

	with_one = of(Kind.CUSTOMER, Side(ALL, records, (Held(7, "Invented North"),)))
	with_none = of(Kind.CUSTOMER, Side(ALL, records, ()))

	assert (with_one.map, with_one.create, with_none.map, with_none.create) == ((), (), (), ())
	assert opened(with_one) == [
		("R-1", None, rules.SEVERAL_RECORDS),
		("R-2", None, rules.SEVERAL_RECORDS),
		(None, 7, rules.SEVERAL_RECORDS),
	]
	assert opened(with_none) == [("R-1", None, rules.SEVERAL_RECORDS), ("R-2", None, rules.SEVERAL_RECORDS)]


def test_a_record_of_kimai_that_is_mapped_already_is_not_mapped_again_and_no_namesake_is_created():
	side = Side(ALL, (Record("R-1", "Invented North"),), (Held(7, "Invented North"),), {7: "R-9"})

	found = of(Kind.CUSTOMER, side)

	assert (found.map, found.create) == ((), ())
	# The mapped record of Kimai itself is in order and not listed.
	assert opened(found) == [("R-1", None, rules.ALREADY_MAPPED)]


def test_a_mapped_and_a_free_record_of_kimai_with_the_name_are_ambiguous():
	side = Side(
		ALL,
		(Record("R-1", "Invented North"),),
		(Held(7, "Invented North"), Held(8, "Invented North")),
		{7: "R-9"},
	)

	assert opened(of(Kind.CUSTOMER, side)) == [
		("R-1", None, rules.AMBIGUOUS_NAME),
		(None, 8, rules.AMBIGUOUS_NAME),
	]


def test_a_record_of_erpnext_that_has_its_mapping_is_not_looked_at():
	side = Side(ALL, (Record("R-9", "Invented Renamed Since"),), (Held(7, "Invented North"),), {7: "R-9"})

	found = of(Kind.CUSTOMER, side)

	assert (found.map, found.create, found.open) == ((), (), ())


def test_a_record_of_kimai_no_record_of_erpnext_names_is_foreign_and_reported():
	side = Side(ALL, (), (Held(8, "Invented Foreign", visible=False), Held(7, "Invented Other")))

	found = of(Kind.CUSTOMER, side)

	assert found.open == (
		Row(kimai_id=7, kimai_name="Invented Other", reason=rules.FOREIGN),
		Row(kimai_id=8, kimai_name="Invented Foreign", hidden=True, reason=rules.FOREIGN),
	)
	assert found.writes == 0


def test_a_hidden_record_of_kimai_that_matches_is_mapped_and_named_as_hidden():
	side = Side(ALL, (Record("R-1", "Invented North"),), (Held(7, "Invented North", visible=False),))

	(row,) = of(Kind.CUSTOMER, side).map

	assert (row.kimai_id, row.hidden) == (7, True)


def test_a_record_out_of_use_takes_no_part_and_its_namesake_in_kimai_is_foreign():
	side = Side(
		ALL,
		(Record("R-1", "Invented North", in_use=False), Record("R-2", "Invented South", in_use=False)),
		(Held(7, "Invented North"),),
	)

	found = of(Kind.CUSTOMER, side)

	assert (found.map, found.create) == ((), ())
	assert opened(found) == [(None, 7, rules.FOREIGN)]


@pytest.mark.parametrize(
	("name", "reason"),
	[
		("", "name_blank"),
		(None, "name_blank"),
		("X", "name_too_short"),
		("N" * 151, "name_too_long"),
		("Invented <North>", "name_forbidden_character"),
	],
)
def test_a_name_kimai_would_refuse_is_left_open_with_its_problem(name, reason):
	found = of(Kind.CUSTOMER, Side(ALL, (Record("R-1", name),), ()))

	assert found.create == ()
	assert found.open == (Row(record="R-1", name=name, reason=reason),)


def test_with_create_off_a_missing_record_is_left_open_and_a_match_is_still_mapped():
	side = Side(
		ALL, (Record("R-1", "Invented North"), Record("R-2", "Invented South")), (Held(7, "Invented North"),)
	)

	found = of(Kind.CUSTOMER, side, create=False)

	assert [row.record for row in found.map] == ["R-1"]
	assert found.create == ()
	assert opened(found) == [("R-2", None, rules.CREATE_SWITCHED_OFF)]


def test_a_kind_that_is_off_takes_no_part():
	side = Side(OFF, (Record("R-1", "Invented North", released=True),), (Held(7, "Invented North"),))

	for kind in Kind:
		found = of(kind, side)
		assert (found.takes_part, found.map, found.create, found.open) == (False, (), (), ())


def test_the_rows_stand_in_the_order_of_the_records_whatever_order_they_come_in():
	records = tuple(Record(f"R-{number}", f"Invented {number}") for number in (3, 1, 2))
	held = (Held(9, "Invented Z"), Held(8, "Invented 2"), Held(7, "Invented Y"))

	found = of(Kind.CUSTOMER, Side(ALL, records, held))

	assert [row.record for row in found.create] == ["R-1", "R-3"]
	assert [row.record for row in found.map] == ["R-2"]
	assert [row.kimai_id for row in found.open] == [7, 9]


# --- released only ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", list(Kind))
def test_where_only_released_records_go_a_record_that_is_not_released_is_neither_mapped_nor_created(kind):
	customers = Side(ALL, (), (Held(1, "Invented Customer"),), {1: "C-1"})
	records = (
		Record("R-1", "Invented North", customer="C-1"),
		Record("R-2", "Invented South", customer="C-1"),
		Record("R-3", "Invented East", released=True, customer="C-1"),
		Record("R-4", "Invented West", released=True, customer="C-1"),
	)
	held = (Held(7, "Invented North", parent=1), Held(8, "Invented East", parent=1))
	side = Side(RELEASED_ONLY, records, held)
	sides = {Kind.CUSTOMER: customers, Kind.PROJECT: NOTHING, Kind.ACTIVITY: NOTHING}
	if kind is not Kind.PROJECT:
		side = dataclasses.replace(side, held=tuple(dataclasses.replace(one, parent=None) for one in held))
	sides[kind] = side

	found = plan(*sides.values()).of(kind)

	assert [(row.record, row.kimai_id) for row in found.map] == [("R-3", 8)]
	assert [row.record for row in found.create] == ["R-4"]
	assert opened(found) == [(None, 7, rules.FOREIGN)]


def test_the_customer_of_a_released_project_goes_along_without_a_release_of_its_own():
	customers = Side(
		RELEASED_ONLY,
		(
			Record("C-1", "Invented Known Customer"),
			Record("C-2", "Invented New Customer"),
			Record("C-3", "Invented Customer Without A Released Project"),
			Record("C-4", "Invented Customer Of A Project Out Of Use"),
			Record("C-5", "Invented Customer Of A Mapped Project"),
		),
		(Held(1, "Invented Known Customer"), Held(3, "Invented Customer Without A Released Project")),
	)
	projects = Side(
		RELEASED_ONLY,
		(
			Record("P-1", "Invented One", released=True, customer="C-1"),
			Record("P-2", "Invented Two", released=True, customer="C-2"),
			Record("P-3", "Invented Three", customer="C-3"),
			Record("P-4", "Invented Four", released=True, in_use=False, customer="C-4"),
			Record("P-5", "Invented Five", released=True, customer="C-5"),
		),
		(Held(21, "Invented One", parent=1), Held(25, "Invented Five", parent=99)),
		{25: "P-5"},
	)

	found = plan(customers, projects)

	assert [(row.record, row.kimai_id) for row in found.of(Kind.CUSTOMER).map] == [("C-1", 1)]
	assert [row.record for row in found.of(Kind.CUSTOMER).create] == ["C-2"]
	assert opened(found.of(Kind.CUSTOMER)) == [(None, 3, rules.FOREIGN)]
	assert [(row.record, row.kimai_id, row.customer) for row in found.of(Kind.PROJECT).map] == [
		("P-1", 21, "C-1")
	]
	assert [(row.record, row.customer) for row in found.of(Kind.PROJECT).create] == [("P-2", "C-2")]


def test_a_customer_goes_along_only_with_a_project_that_is_mapped_or_created_itself():
	"""Where only released customers go, a customer that is not released is written for a project the plan maps
	or creates, and for no project the plan leaves open: Kimai would get a customer nobody released and no project
	under it."""
	customers = Side(
		RELEASED_ONLY,
		(
			Record("C-1", "Invented Customer Of A Short Name"),
			Record("C-2", "Invented Customer Of Two Namesakes"),
			Record("C-3", "Invented Customer Of A Taken Name"),
			Record("C-4", "Invented Customer Of One Open And One Written"),
			Record("C-5", "Invented Released Customer", released=True),
			Record("C-6", "Invented Customer Kimai Has Twice"),
		),
		(
			Held(1, "Invented Customer Of A Short Name"),
			Held(3, "Invented Customer Of A Taken Name"),
			Held(61, "Invented Customer Kimai Has Twice"),
			Held(62, "Invented Customer Kimai Has Twice"),
		),
	)
	projects = Side(
		RELEASED_ONLY,
		(
			Record("P-1", "X", released=True, customer="C-1"),
			Record("P-2", "Invented Namesake", released=True, customer="C-2"),
			Record("P-3", "Invented Namesake", released=True, customer="C-2"),
			Record("P-4", "Invented Taken", released=True, customer="C-3"),
			Record("P-5", "Invented < Forbidden", released=True, customer="C-4"),
			Record("P-6", "Invented Written", released=True, customer="C-4"),
			Record("P-7", "Y", released=True, customer="C-5"),
			Record("P-8", "Invented Waiting", released=True, customer="C-6"),
		),
		(Held(34, "Invented Taken", parent=3),),
		{34: "P-0"},
	)

	found = plan(customers, projects)

	written = found.of(Kind.CUSTOMER)
	# The customer of a written project, and the released one, which goes on its own.
	assert (written.map, [row.record for row in written.create]) == ((), ["C-4", "C-5"])
	# A customer that would have gone along and is left open itself is still listed: nothing is written for it,
	# and its reason is the one its project waits for. The Kimai records the others would have been mapped to are
	# foreign, as for every record that takes no part.
	assert opened(written) == [
		("C-6", None, rules.AMBIGUOUS_NAME),
		(None, 1, rules.FOREIGN),
		(None, 3, rules.FOREIGN),
		(None, 61, rules.AMBIGUOUS_NAME),
		(None, 62, rules.AMBIGUOUS_NAME),
	]
	# Every project keeps the reason of its own.
	assert [row.record for row in found.of(Kind.PROJECT).create] == ["P-6"]
	assert opened(found.of(Kind.PROJECT)) == [
		("P-1", None, "name_too_short"),
		("P-2", None, rules.SEVERAL_RECORDS),
		("P-3", None, rules.SEVERAL_RECORDS),
		("P-4", None, rules.ALREADY_MAPPED),
		("P-5", None, "name_forbidden_character"),
		("P-7", None, "name_too_short"),
		("P-8", None, rules.CUSTOMER_NOT_SYNCED),
	]


def test_with_the_projects_off_no_customer_goes_along():
	customers = Side(RELEASED_ONLY, (Record("C-1", "Invented Customer"),), ())
	projects = Side(OFF, (Record("P-1", "Invented One", released=True, customer="C-1"),), ())

	assert plan(customers, projects).writes == 0


# --- projects -----------------------------------------------------------------------------------------------------

CUSTOMERS = Side(
	ALL,
	(Record("C-1", "Invented Mapped"), Record("C-2", "Invented Matching"), Record("C-3", "Invented Missing")),
	(Held(1, "Invented Mapped"), Held(2, "Invented Matching"), Held(4, "Invented Foreign")),
	{1: "C-1"},
)


def projects_of(records, held, mapped=None, customers=CUSTOMERS, create=True):
	return plan(customers, Side(ALL, tuple(records), tuple(held), mapped or {}), create=create).of(
		Kind.PROJECT
	)


def test_a_project_is_compared_only_under_the_customer_its_customer_is_or_will_be_mapped_to():
	records = [
		Record("P-1", "Invented Website", customer="C-1"),
		Record("P-2", "Invented Website", customer="C-2"),
		Record("P-3", "Invented Website", customer="C-3"),
	]
	held = [
		Held(11, "Invented Website", parent=1),
		Held(12, "Invented Website", parent=2),
		Held(14, "Invented Website", parent=4),
	]

	found = projects_of(records, held)

	assert [(row.record, row.kimai_id, row.customer) for row in found.map] == [
		("P-1", 11, "C-1"),
		("P-2", 12, "C-2"),
	]
	# Under a customer Kimai does not hold yet there is no project to compare with.
	assert [(row.record, row.customer) for row in found.create] == [("P-3", "C-3")]
	assert opened(found) == [(None, 14, rules.FOREIGN)]


def test_a_project_whose_name_kimai_has_only_under_another_customer_is_created():
	found = projects_of(
		[Record("P-1", "Invented Website", customer="C-1")], [Held(12, "Invented Website", parent=2)]
	)

	assert [row.record for row in found.create] == ["P-1"]
	assert opened(found) == [(None, 12, rules.FOREIGN)]


def test_two_projects_of_one_name_under_one_customer_are_left_open_and_under_two_they_are_not():
	records = [
		Record("P-1", "Invented Website", customer="C-1"),
		Record("P-2", "Invented Website", customer="C-1"),
		Record("P-3", "Invented Website", customer="C-2"),
	]

	found = projects_of(
		records, [Held(11, "Invented Website", parent=1), Held(12, "Invented Website", parent=2)]
	)

	assert [(row.record, row.kimai_id) for row in found.map] == [("P-3", 12)]
	assert opened(found) == [
		("P-1", None, rules.SEVERAL_RECORDS),
		("P-2", None, rules.SEVERAL_RECORDS),
		(None, 11, rules.SEVERAL_RECORDS),
	]


def test_a_project_without_a_customer_or_with_one_that_stays_out_of_kimai_is_left_open():
	customers = dataclasses.replace(
		CUSTOMERS,
		records=(*CUSTOMERS.records, Record("C-5", "X"), Record("C-6", "Invented Twice Mapped")),
		held=(*CUSTOMERS.held, Held(5, "Invented Twice Mapped"), Held(6, "Invented Twice Mapped Too")),
		mapped={1: "C-1", 5: "C-6", 6: "C-6"},
	)
	records = [
		Record("P-1", "Invented No Customer"),
		Record("P-2", "Invented Refused Customer", customer="C-5"),
		Record("P-3", "Invented Unknown Customer", customer="C-0"),
		Record("P-4", "Invented Twice Mapped Customer", customer="C-6"),
	]

	found = projects_of(records, [], customers=customers)

	assert (found.map, found.create) == ((), ())
	assert opened(found) == [
		("P-1", None, rules.PROJECT_WITHOUT_CUSTOMER),
		("P-2", None, rules.CUSTOMER_NOT_SYNCED),
		("P-3", None, rules.CUSTOMER_NOT_SYNCED),
		("P-4", None, rules.CUSTOMER_AMBIGUOUS),
	]


def test_a_project_names_the_customer_of_kimai_it_goes_under_and_the_digest_follows_that_customer():
	records = [
		Record("P-1", "Invented Website", customer="C-1"),
		Record("P-2", "Invented Website", customer="C-2"),
		Record("P-3", "Invented Website", customer="C-3"),
		Record("P-4", "X", customer="C-1"),
	]

	found = projects_of(records, [Held(12, "Invented Website", parent=2)])

	# Under the customer a row names, under the one this plan maps, and under one this plan creates, which has
	# no id yet.
	assert [(row.record, row.kimai_customer) for row in found.map] == [("P-2", 2)]
	assert [(row.record, row.kimai_customer) for row in found.create] == [("P-1", 1), ("P-3", None)]
	assert [row.kimai_customer for row in found.open] == [None]
	# The customers are off, so their list is not compared and the plan of the customers stays as it is: the row
	# of the project alone says that its customer is mapped to another record of Kimai now.
	project = Side(ALL, (records[0],), ())
	before = plan(Side(OFF, mapped={1: "C-1"}), project)
	after = plan(Side(OFF, mapped={4: "C-1"}), project)
	assert [row.kimai_customer for row in after.of(Kind.PROJECT).create] == [4]
	assert before.of(Kind.CUSTOMER) == after.of(Kind.CUSTOMER)
	assert before.digest != after.digest
	# No other kind has a customer.
	assert [row.kimai_customer for row in plan(CUSTOMERS).of(Kind.CUSTOMER).map] == [None]


def test_with_the_customers_off_a_project_goes_under_a_mapped_customer_and_under_no_other():
	customers = dataclasses.replace(CUSTOMERS, mode=OFF)
	records = [
		Record("P-1", "Invented Website", customer="C-1"),
		Record("P-2", "Invented Website", customer="C-2"),
	]

	found = projects_of(records, [Held(11, "Invented Website", parent=1)], customers=customers)

	assert [(row.record, row.kimai_id) for row in found.map] == [("P-1", 11)]
	assert opened(found) == [("P-2", None, rules.CUSTOMER_SWITCHED_OFF)]


def test_with_create_off_a_project_under_a_customer_that_would_be_created_is_left_open():
	found = projects_of([Record("P-3", "Invented Website", customer="C-3")], [], create=False)

	assert found.create == ()
	assert opened(found) == [("P-3", None, rules.CUSTOMER_NOT_SYNCED)]


def test_a_project_with_a_name_kimai_would_refuse_is_left_open():
	found = projects_of([Record("P-1", "X", customer="C-1")], [])

	assert opened(found) == [("P-1", None, "name_too_short")]


# --- activities ---------------------------------------------------------------------------------------------------


def test_only_the_global_activities_of_kimai_take_part():
	side = Side(
		ALL,
		(Record("Invented Consulting", "Invented Consulting"), Record("Invented Travel", "Invented Travel")),
		(
			Held(31, "Invented Consulting", parent=11),
			Held(32, "Invented Travel"),
			Held(33, "Invented Other", parent=11),
		),
	)

	found = of(Kind.ACTIVITY, side)

	assert [(row.record, row.kimai_id) for row in found.map] == [("Invented Travel", 32)]
	assert [row.record for row in found.create] == ["Invented Consulting"]
	# An activity of a project is neither a match nor foreign: it is not the reconciliation's matter.
	assert found.open == ()


# --- the plan as a whole ------------------------------------------------------------------------------------------


def whole() -> Plan:
	projects = Side(
		ALL, (Record("P-1", "Invented Website", customer="C-2"),), (Held(12, "Invented Website", parent=2),)
	)
	activities = Side(ALL, (Record("Invented Travel", "Invented Travel"),), ())
	return plan(CUSTOMERS, projects, activities)


def test_the_plan_names_the_three_kinds_in_the_order_they_are_carried_out_and_counts_what_it_would_write():
	found = whole()

	assert [one.kind for one in found.kinds] == [Kind.CUSTOMER, Kind.PROJECT, Kind.ACTIVITY]
	assert [one.writes for one in found.kinds] == [2, 1, 1]
	assert found.writes == 4
	with pytest.raises(LookupError):
		found.of("Team")


def test_the_digest_is_the_same_for_the_same_plan_and_another_one_for_any_difference():
	digest = whole().digest

	assert digest == whole().digest
	assert len(digest) == 64 and set(digest) <= set("0123456789abcdef")
	changed = [
		plan(
			dataclasses.replace(CUSTOMERS, held=(*CUSTOMERS.held, Held(5, "Invented Later"))),
			NOTHING,
			NOTHING,
		),
		plan(dataclasses.replace(CUSTOMERS, mapped={1: "C-1", 2: "C-2"}), NOTHING, NOTHING),
		plan(dataclasses.replace(CUSTOMERS, held=CUSTOMERS.held[:1]), NOTHING, NOTHING),
		plan(CUSTOMERS, NOTHING, NOTHING, create=False),
		plan(dataclasses.replace(CUSTOMERS, mode=OFF), NOTHING, NOTHING),
	]
	digests = {plan(CUSTOMERS, NOTHING, NOTHING).digest, *(one.digest for one in changed)}
	assert len(digests) == len(changed) + 1


def test_a_kind_that_is_off_and_one_with_nothing_to_do_have_different_digests():
	assert plan(NOTHING).digest != plan(Side(ALL)).digest


# --- the part of a plan one confirmation carries out ---------------------------------------------------------------


def many(prefix: str, count: int, **values) -> tuple[Record, ...]:
	return tuple(
		Record(f"{prefix}-{number}", f"Invented {prefix} {number}", **values) for number in range(count)
	)


def test_a_part_holds_the_first_rows_of_each_list_and_counts_the_ones_it_leaves_out():
	records = many("A", 5) + many("B", 4)
	held = tuple(Held(10 + number, f"Invented B {number}") for number in range(4)) + tuple(
		Held(50 + number, f"Invented Foreign {number}") for number in range(3)
	)
	found = plan(Side(ALL, records, held), NOTHING, Side(ALL, many("T", 3), ()))

	part = found.first(2)

	customers, projects, activities = part.kinds
	assert [row.record for row in customers.map] == ["B-0", "B-1"]
	assert [row.record for row in customers.create] == ["A-0", "A-1"]
	assert [row.kimai_id for row in customers.open] == [50, 51]
	assert customers.left == (2, 3, 1)
	assert (projects.takes_part, projects.left) == (False, (0, 0, 0))
	assert ([row.record for row in activities.create], activities.left) == (["T-0", "T-1"], (0, 1, 0))
	# What a confirmation of the part writes, and what waits for the next plan.
	assert (part.writes, part.left) == (6, 6)
	assert (found.writes, found.left) == (12, 0)
	assert [one.kind for one in part.kinds] == [one.kind for one in found.kinds]


def test_a_plan_that_fits_is_its_own_part():
	found = whole()

	assert found.first(100) == found
	assert found.first(100).digest == found.digest


def test_the_digest_of_a_part_covers_its_rows_and_no_row_it_leaves_out():
	side = Side(ALL, many("A", 5), ())
	part = plan(side).first(2)

	later = plan(dataclasses.replace(side, records=(*side.records, Record("Z-9", "Invented Later")))).first(2)
	earlier = plan(
		dataclasses.replace(side, records=(Record("A-", "Invented Earlier"), *side.records))
	).first(2)

	assert plan(side).digest != part.digest
	assert (later.digest, later.left) == (part.digest, 4)
	assert earlier.digest != part.digest


def test_a_project_stands_in_a_part_only_when_the_customer_the_plan_writes_for_it_does():
	customers = Side(
		ALL,
		(*many("C", 4), Record("M-1", "Invented Mapped"), Record("N-1", "Invented Matching")),
		(Held(1, "Invented Mapped"), Held(2, "Invented Matching")),
		{1: "M-1"},
	)
	projects = Side(
		ALL,
		(
			Record("P-1", "Invented One", customer="C-3"),
			Record("P-2", "Invented Two", customer="C-2"),
			Record("P-3", "Invented Three", customer="C-0"),
			Record("P-4", "Invented Four", customer="M-1"),
			Record("P-5", "Invented Five", customer="C-1"),
			Record("P-6", "Invented Six", customer="N-1"),
			Record("P-7", "Invented Seven", customer="M-1"),
		),
		(Held(26, "Invented Six", parent=2),),
	)
	found = plan(customers, projects)
	assert [row.record for row in found.of(Kind.PROJECT).create] == ["P-1", "P-2", "P-3", "P-4", "P-5", "P-7"]

	part = found.first(2)

	assert [row.record for row in part.of(Kind.CUSTOMER).create] == ["C-0", "C-1"]
	# The projects of the customers left out wait with them; the next ones in the order of the plan take their
	# places, up to the bound.
	assert [row.record for row in part.of(Kind.PROJECT).create] == ["P-3", "P-4"]
	assert [row.record for row in part.of(Kind.PROJECT).map] == ["P-6"]
	assert part.of(Kind.PROJECT).left == (0, 4, 0)
	shown = {row.record for row in (*part.of(Kind.CUSTOMER).map, *part.of(Kind.CUSTOMER).create)}
	for row in (*part.of(Kind.PROJECT).map, *part.of(Kind.PROJECT).create):
		assert row.customer in shown or row.customer == "M-1"
	# A part without any customer holds no project of a customer the plan would map either, and the projects under
	# the customer that has its mapping still go.
	none = found.first(0)
	assert (none.of(Kind.PROJECT).map, none.of(Kind.PROJECT).create) == ((), ())
	assert (none.writes, none.left) == (0, found.writes)
	assert [row.record for row in found.first(1).of(Kind.PROJECT).map] == ["P-6"]
	assert [row.record for row in found.first(1).of(Kind.PROJECT).create] == ["P-3"]


def test_a_customer_that_only_goes_along_stands_in_a_part_only_with_a_project_of_its_own():
	"""Only released customers go. The part holds the first three customers and the first three projects, and no
	project of C-1 is among them: C-1 would arrive in Kimai with none of its projects, so it waits with them."""
	customers = Side(RELEASED_ONLY, (Record("B-0", "Invented Released", released=True), *many("C", 4)), ())
	projects = Side(
		ALL,
		(
			Record("P-1", "Invented One", customer="C-3"),
			Record("P-2", "Invented Two", customer="C-2"),
			Record("P-3", "Invented Three", customer="C-0"),
			Record("P-4", "Invented Four", customer="C-0"),
			Record("P-5", "Invented Five", customer="C-0"),
			Record("P-6", "Invented Six", customer="C-1"),
		),
		(),
	)
	found = plan(customers, projects)
	assert [row.record for row in found.of(Kind.CUSTOMER).create] == ["B-0", "C-0", "C-1", "C-2", "C-3"]

	part = found.first(3)

	assert [row.record for row in part.of(Kind.PROJECT).create] == ["P-3", "P-4", "P-5"]
	# The released customer goes by its own right, with or without a project.
	assert [row.record for row in part.of(Kind.CUSTOMER).create] == ["B-0", "C-0"]
	assert part.of(Kind.CUSTOMER).left == (0, 3, 0)
	assert (part.writes, part.left) == (5, 6)
	assert part.first(3).digest == part.digest
	# A wider part takes the next customer with its project, and C-1 only once there is room for its own.
	assert [row.record for row in found.first(4).of(Kind.CUSTOMER).create] == ["B-0", "C-0", "C-2"]
	assert [row.record for row in found.first(4).of(Kind.PROJECT).create] == ["P-2", "P-3", "P-4", "P-5"]
	assert found.first(6) == found


def test_a_customer_the_plan_would_map_for_a_project_alone_waits_with_its_projects_as_well():
	customers = Side(RELEASED_ONLY, many("C", 2), (Held(7, "Invented C 1"),))
	projects = Side(
		ALL,
		(Record("P-1", "Invented One", customer="C-0"), Record("P-2", "Invented Two", customer="C-1")),
		(),
	)
	found = plan(customers, projects)
	assert [row.record for row in found.of(Kind.CUSTOMER).map] == ["C-1"]

	part = found.first(1)

	assert [row.record for row in part.of(Kind.PROJECT).create] == ["P-1"]
	assert (part.of(Kind.CUSTOMER).map, part.of(Kind.CUSTOMER).left) == ((), (1, 0, 0))
	assert [row.record for row in part.of(Kind.CUSTOMER).create] == ["C-0"]


# --- the reasons --------------------------------------------------------------------------------------------------


def test_the_reasons_are_stable_codes():
	assert (rules.FOREIGN, rules.ALREADY_MAPPED, rules.SEVERAL_RECORDS, rules.AMBIGUOUS_NAME) == (
		"foreign",
		"already_mapped",
		"several_records",
		"ambiguous_name",
	)
	assert (
		rules.CREATE_SWITCHED_OFF,
		rules.PROJECT_WITHOUT_CUSTOMER,
		rules.CUSTOMER_SWITCHED_OFF,
		rules.CUSTOMER_NOT_SYNCED,
		rules.CUSTOMER_AMBIGUOUS,
	) == (
		"create_switched_off",
		"project_without_customer",
		"customer_switched_off",
		"customer_not_synced",
		"customer_ambiguous",
	)


def test_every_reason_has_a_sentence_of_its_own_and_one_of_the_run_keeps_the_sentence_of_the_run():
	def translate(text):
		return f"<{text}>"

	own = [rules.FOREIGN, rules.ALREADY_MAPPED, rules.SEVERAL_RECORDS, rules.CUSTOMER_NOT_SYNCED]
	sentences = [rules.reason_text(code, translate) for code in own]

	assert len(set(sentences)) == len(own)
	assert all(sentence.startswith("<") and len(sentence) > 20 for sentence in sentences)
	general = sync_result.record_text("no code of the app", translate)
	assert general not in sentences
	for code in ("name_too_long", rules.AMBIGUOUS_NAME, rules.CREATE_SWITCHED_OFF, rules.CUSTOMER_AMBIGUOUS):
		assert rules.reason_text(code, translate) == sync_result.record_text(code, translate)
