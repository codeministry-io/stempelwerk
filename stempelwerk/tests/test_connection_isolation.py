"""Whatever happens in one connection leaves the Timesheets, the mappings and the Kimai of the other alone. All data is
invented."""

import frappe

from stempelwerk.tests.two_connections import TwoConnectionsCase
from stempelwerk.timesheet_fields import EXPORT_PENDING, EXPORTED_AT


class IsolationTest(TwoConnectionsCase):
	def snapshot(self, side):
		return [doc.as_dict(convert_dates_to_str=True) for doc in self.timesheets(side)]

	def asked(self, side) -> int:
		return len([r for r in self.network.requests if r.base_url == side.kimai.address])

	def test_a_fetch_that_finds_nothing_removes_nothing_of_the_other(self):
		for side in self.sides:
			self.change(side, mark_after_import=0)
			side.entry(id=100)
		self.fetch()
		before, asked = self.snapshot(self.b), self.asked(self.b)
		del self.a.kimai.entries[100]
		result = self.fetch(self.a)[0]
		self.assertEqual(result.counters.removed, 1)
		self.assertEqual((self.snapshot(self.b), self.asked(self.b)), (before, asked))

	def test_only_the_own_marks_are_caught_up(self):
		for side in self.sides:
			side.entry(id=100)
		self.fetch()
		for side in self.sides:
			doc = self.timesheet(side, 100)
			self.assertTrue(doc.get(EXPORTED_AT))
			frappe.db.set_value("Timesheet", doc.name, EXPORT_PENDING, 1)
		self.fetch(self.a)
		self.assertEqual(self.timesheet(self.a, 100).get(EXPORT_PENDING), 0)
		self.assertEqual(self.timesheet(self.b, 100).get(EXPORT_PENDING), 1)

	def test_each_connection_follows_its_own_switches(self):
		self.change(self.b, mark_after_import=0)
		for side in self.sides:
			side.entry(id=100)
		self.fetch()
		self.assertTrue(self.a.kimai.entry(100).exported)
		self.assertFalse(self.b.kimai.entry(100).exported)

	def test_a_deleted_timesheet_releases_its_mark_in_its_own_kimai(self):
		for side in self.sides:
			side.entry(id=100)
		self.fetch()
		asked = self.asked(self.a)
		frappe.delete_doc("Timesheet", self.timesheet(self.b, 100).name)
		self.assertFalse(self.b.kimai.entry(100).exported)
		self.assertTrue(self.a.kimai.entry(100).exported)
		self.assertEqual(self.asked(self.a), asked)
