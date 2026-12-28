"""One Kimai, two companies: each connection imports the entries of the Kimai customers it names, and no other."""

import frappe

from stempelwerk.stempelwerk.doctype.kimai_connection import kimai_connection
from stempelwerk.tests.shared_connections import SharedKimaiCase
from stempelwerk.timesheet_fields import KIMAI_ID


class SharedInstanceTest(SharedKimaiCase):
	def test_each_connection_imports_the_entries_of_its_own_customers(self):
		entries = {side.company: [side.entry(), side.entry()] for side in self.sides}
		results = self.fetch()
		self.assertEqual([(r.error_code, r.counters.created) for r in results], [(None, 2), (None, 2)])
		self.assertEqual([(r.counters.read, r.counters.undistributed) for r in results], [(2, 0), (2, 0)])
		for side in self.sides:
			found = self.timesheets(side)
			self.assertEqual(sorted(int(doc.get(KIMAI_ID)) for doc in found), entries[side.company])
			self.assertEqual({(doc.company, doc.customer) for doc in found}, {(side.company, side.customer)})
			self.assertTrue(all(self.kimai.entry(entry).exported for entry in entries[side.company]))

	def test_a_running_entry_is_counted_where_it_belongs(self):
		self.a.entry(running=True)
		self.assertEqual([r.counters.skipped_running for r in self.fetch()], [1, 0])

	def test_the_customers_are_asked_for_only_while_another_connection_leads_there(self):
		self.change(self.a, kimai_customers=[])
		self.change(self.b, kimai_customers=[])
		self.a.entry()
		self.assertEqual([r.counters.created for r in self.fetch()], [0, 0])

		frappe.db.delete("Kimai Mapping", {"company": self.b.company})
		frappe.delete_doc("Kimai Connection", self.b.company)
		(result,) = self.fetch(self.a)
		self.assertEqual((result.counters.created, result.counters.undistributed), (1, 0))

	def test_the_form_learns_that_the_kimai_is_shared_and_which_customers_are_taken(self):
		doc = frappe.get_doc("Kimai Connection", self.a.company)
		self.assertEqual(kimai_connection.sharing(doc.name), {"shared": True})
		choices = {one["id"]: one for one in doc.kimai_customer_choices()}
		self.assertEqual(
			{one: choices[one]["taken"] for one in choices},
			{self.a.kimai_customer: False, self.b.kimai_customer: True},
		)
		self.assertNotIn(self.b.company, frappe.as_json(list(choices.values())))
