"""The open set of a Kimai that several connections share, divided by the Kimai customer of each entry. Pure: no
bench and no Kimai."""

from types import SimpleNamespace

from stempelwerk.kimai.fetch_result import Reason
from stempelwerk.kimai.fetch_rules import Split, split, undistributed


def entry(entry_id: int, customer: int):
	return SimpleNamespace(
		id=entry_id,
		project=SimpleNamespace(customer=SimpleNamespace(id=customer, name=f"Invented {customer}")),
	)


ENTRIES = [entry(1, 7), entry(2, 8), entry(3, 9), entry(4, 7), entry(5, 6), entry(6, 9)]


def test_without_another_connection_every_entry_is_the_own_one_and_no_customer_is_asked_for():
	assert split(ENTRIES, None) == Split(tuple(ENTRIES))
	assert split(iter(ENTRIES), None, frozenset({7})).own == tuple(ENTRIES)


def test_each_entry_is_own_foreign_or_nobodys_by_its_customer():
	found = split(ENTRIES, frozenset({7}), frozenset({8}))
	assert [one.id for one in found.own] == [1, 4]
	assert found.foreign == {2}
	assert [(customer.id, count) for customer, count in found.undistributed] == [(6, 1), (9, 2)]


def test_a_connection_that_names_no_customer_imports_nothing():
	found = split(ENTRIES, frozenset(), frozenset({7, 8, 9}))
	assert (found.own, found.foreign) == ((), {1, 2, 3, 4, 6})
	assert [(customer.id, count) for customer, count in found.undistributed] == [(6, 1)]


def test_a_customer_in_both_lists_is_decided_for_neither():
	found = split(ENTRIES[:1], frozenset({7}), frozenset({7}))
	assert (found.own, found.foreign) == ((), frozenset())
	assert [(customer.id, count) for customer, count in found.undistributed] == [(7, 1)]


def test_nothing_read_is_nothing_to_divide():
	assert split([], frozenset({7}), frozenset({8})) == Split(())


def test_what_the_log_keeps_of_a_customer_nobody_names_is_a_detail_without_an_entry():
	detail = undistributed("Invented sentence")
	assert (detail.reason, detail.text, detail.entry_id) == (Reason.UNDISTRIBUTED, "Invented sentence", None)
