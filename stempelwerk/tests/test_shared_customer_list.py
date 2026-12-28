"""A released customer the sync creates in a shared Kimai is named in the list of its own connection, and in no other.
Where a connection has its Kimai for itself, no list is kept."""

import frappe

from stempelwerk.sync import hooks
from stempelwerk.tests import site_data
from stempelwerk.tests.shared_connections import SharedKimaiCase

NAME = "Invented Customer For A List"


class SharedCustomerListTest(SharedKimaiCase):
	def send(self, side) -> int:
		self.change(side, sync_customers=1)
		customer = site_data.customer(NAME)
		self.release(side, "Customer", customer)
		hooks.note(side.company, "Customer", customer)
		self.sync(side)
		(created,) = self.mapped(side, "Customer", customer)
		return created

	def test_it_stands_in_the_own_list_with_its_name_and_in_no_other(self):
		created = self.send(self.a)
		rows = {
			row.kimai_customer_id: row.kimai_customer_name
			for row in frappe.get_doc("Kimai Connection", self.a.company).kimai_customers
		}
		self.assertEqual(rows[created], NAME)
		self.assertEqual(self.listed(self.b), [self.b.kimai_customer])
		# The form can be saved with what the run wrote, and a second run adds no second row.
		self.change(self.a)
		self.sync(self.a)
		self.assertEqual(self.listed(self.a), sorted([self.a.kimai_customer, created]))

	def test_a_kimai_of_its_own_keeps_no_list(self):
		frappe.db.delete("Kimai Mapping", {"company": self.b.company})
		frappe.delete_doc("Kimai Connection", self.b.company)
		self.change(self.a, kimai_customers=[])
		self.send(self.a)
		self.assertEqual(self.listed(self.a), [])
