"""One Kimai, two companies that release the same customer of ERPNext: each gets a customer of its own there, named
in its own list, and neither the sync nor the reconciliation takes over the one of the other."""

import frappe

from stempelwerk.sync import reconcile, run
from stempelwerk.tests import site_data
from stempelwerk.tests.shared_connections import SharedKimaiCase

NAME = "Invented Customer Of Both Ltd"


class SharedCustomersTest(SharedKimaiCase):
	def setUp(self):
		super().setUp()
		for side in self.sides:
			self.change(side, sync_customers=1)
		self.customer = site_data.customer(NAME)
		frappe.db.delete("Kimai Sync Item")
		for side in self.sides:
			self.release(side, "Customer", self.customer)

	def note(self, side) -> None:
		from stempelwerk.sync import hooks

		hooks.note(side.company, "Customer", self.customer)

	def own(self) -> list[list[int]]:
		return [self.mapped(side, "Customer", self.customer) for side in self.sides]

	def assert_one_each(self) -> None:
		(first,), (second,) = self.own()
		self.assertNotEqual(first, second)
		self.assertEqual([self.kimai.customers[one].name for one in (first, second)], [NAME, NAME])
		self.assertEqual(self.listed(self.a), sorted([self.a.kimai_customer, first]))
		self.assertEqual(self.listed(self.b), sorted([self.b.kimai_customer, second]))

	def test_the_sync_creates_one_for_each_company(self):
		for side in self.sides:
			self.note(side)
			self.sync(side)
		self.assert_one_each()

	def test_the_reconciliation_creates_one_for_each_company(self):
		for side in self.sides:
			reconcile.carry_out(side.company)
		self.assert_one_each()

	def test_a_customer_the_other_one_only_maps_is_not_taken_over_either(self):
		held = self.kimai.add_customer(NAME)
		self.map(self.b, "Customer", held, self.customer)
		self.note(self.a)
		self.sync(self.a)
		((mine,), (theirs,)) = self.own()
		self.assertEqual(theirs, held)
		self.assertNotEqual(mine, held)

	def test_a_customer_nobody_holds_is_taken_over_and_named_in_the_list(self):
		held = self.kimai.add_customer(NAME)
		self.note(self.a)
		self.sync(self.a)
		self.assertEqual(self.own()[0], [held])
		self.assertIn(held, self.listed(self.a))
		self.assertNotIn(held, self.listed(self.b))

	def test_the_first_import_after_the_sync_goes_to_the_company_that_created_the_customer(self):
		self.note(self.a)
		self.sync(self.a)
		((mine,), _) = self.own()
		project = self.kimai.add_project("Invented Project Of A New Customer", customer=mine)
		self.a.entry(project=project)
		self.assertEqual([r.counters.created for r in self.fetch()], [1, 0])

	def test_a_customer_deleted_in_erpnext_stays_shown_while_the_other_connection_names_it(self):
		self.note(self.a)
		self.sync(self.a)
		((mine,), _) = self.own()
		self.change(self.a, kimai_customers=self.rows(self.a.kimai_customer))
		self.change(self.b, kimai_customers=self.rows(self.b.kimai_customer, mine))
		self.withdraw(self.a, "Customer", self.customer)
		self.note(self.a)
		self.sync(self.a)
		self.assertTrue(self.kimai.customers[mine].visible)

	def test_a_customer_named_by_the_other_connection_is_no_longer_shown_or_hidden_by_this_one(self):
		self.note(self.a)
		self.sync(self.a)
		((mine,), _) = self.own()
		self.change(self.a, kimai_customers=self.rows(self.a.kimai_customer))
		self.change(self.b, kimai_customers=self.rows(self.b.kimai_customer, mine))
		self.map(self.b, "Customer", mine, self.customer)
		frappe.db.delete("Kimai Sync Item")
		doc = frappe.get_doc("Customer", self.customer)
		doc.disabled = 1
		doc.save()
		for _round in range(3):
			for side in (self.b, self.a):
				run.note_drift(side.company)
				self.sync(side)
			self.assertFalse(self.kimai.customers[mine].visible)
		self.assertEqual(frappe.db.count("Kimai Sync Item", {"company": self.a.company}), 0)

	def test_a_connection_with_a_list_names_a_new_customer_before_its_kimai_is_shared(self):
		"""Its list starts to count the moment a second connection joins, and must hold what the sync created by then."""
		frappe.db.delete("Kimai Mapping", {"company": self.b.company})
		frappe.delete_doc("Kimai Connection", self.b.company)
		self.note(self.a)
		self.sync(self.a)
		(mine,) = self.mapped(self.a, "Customer", self.customer)
		self.assertEqual(self.listed(self.a), sorted([self.a.kimai_customer, mine]))

	def test_a_connection_alone_that_lists_none_starts_no_list(self):
		frappe.db.delete("Kimai Mapping", {"company": self.b.company})
		frappe.delete_doc("Kimai Connection", self.b.company)
		self.change(self.a, kimai_customers=[])
		self.note(self.a)
		self.sync(self.a)
		self.assertEqual(self.listed(self.a), [])
