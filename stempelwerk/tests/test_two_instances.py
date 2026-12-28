"""Two instances that use the same ids for different things: each entry becomes a Timesheet of its own, resolved by the
mappings of its own connection. All data is invented."""

import frappe

from stempelwerk import keys
from stempelwerk.tests.two_connections import IDS, TwoConnectionsCase
from stempelwerk.timesheet_fields import ENTRY_KEY, KIMAI_ID, PROVIDER, STATE


class TwoInstancesTest(TwoConnectionsCase):
	def test_the_same_ids_become_two_timesheets_each_of_its_own_company(self):
		for side in self.sides:
			self.assertEqual(side.entry(id=100), 100)
		results = self.fetch()
		self.assertEqual([(r.error_code, r.counters.created) for r in results], [(None, 1), (None, 1)])
		for side in self.sides:
			doc = self.timesheet(side, 100)
			self.assertEqual(
				(doc.company, doc.customer, doc.employee, doc.get(STATE), doc.get(PROVIDER)),
				(side.company, side.customer, side.employee, "Mapped", keys.KIMAI),
			)
			self.assertEqual(
				(doc.time_logs[0].project, doc.time_logs[0].activity_type), (side.project, side.activity_type)
			)
		self.assertEqual(len({self.timesheet(side, 100).get(ENTRY_KEY) for side in self.sides}), 2)

	def test_a_second_fetch_of_both_makes_nothing_twice(self):
		for side in self.sides:
			self.change(side, mark_after_import=0)
			side.entry(id=100)
		self.fetch()
		self.assertEqual([(r.counters.created, r.counters.unchanged) for r in self.fetch()], [(0, 1), (0, 1)])

	def test_a_mapping_of_one_connection_says_nothing_about_the_other(self):
		name = frappe.db.get_value(
			"Kimai Mapping", {"company": self.b.company, "kind": "Customer", "kimai_id": IDS["customer"]}
		)
		frappe.delete_doc("Kimai Mapping", name)
		for side in self.sides:
			side.entry(id=100)
		self.fetch()
		self.assertEqual(self.timesheet(self.a, 100).get(STATE), "Mapped")
		unmapped = self.timesheet(self.b, 100)
		self.assertEqual((unmapped.get(STATE), unmapped.customer), ("Unmapped", None))
		self.map(self.b, "Customer", IDS["customer"], self.b.customer)
		self.assertEqual(self.timesheet(self.b, 100).get(STATE), "Mapped")

	def test_a_connection_maps_a_kimai_thing_once(self):
		with self.assertRaises(frappe.DuplicateEntryError):
			self.map(self.a, "Customer", IDS["customer"], self.b.customer)

	def test_an_entry_of_another_provider_with_the_same_id_stands_beside_it(self):
		self.a.entry(id=100)
		self.fetch(self.a)
		doc = self.timesheet(self.a, 100)
		other = frappe.copy_doc(doc)
		other.time_logs[0].from_time = frappe.utils.add_days(doc.time_logs[0].from_time, -1)
		other.time_logs[0].to_time = frappe.utils.add_days(doc.time_logs[0].to_time, -1)
		instance = doc.get(ENTRY_KEY).split(":")[1]
		other.update(
			{
				KIMAI_ID: "100",
				PROVIDER: "Invented Tracker",
				ENTRY_KEY: keys.entry_key("Invented Tracker", instance, 100),
			}
		)
		other.insert()
		self.assertNotEqual(other.name, doc.name)
