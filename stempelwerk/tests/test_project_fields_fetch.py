"""The period and the hours budget a project gets in Kimai keep no finished entry from ERPNext: one outside the period
or beyond the budget is imported and marked as exported as ever, and no Timesheet follows them. All data is invented."""

from datetime import UTC, date, datetime

import frappe

from stempelwerk.sync.project_fields import Group
from stempelwerk.tests.project_fields_case import ProjectFieldsCase

FIELDS = {
	"expected_start_date": date(2026, 11, 10),
	"expected_end_date": date(2026, 11, 12),
	"stempelwerk_hours_budget": 1,
	"stempelwerk_hours_monthly": 1,
}


class ProjectFieldsFetchTest(ProjectFieldsCase):
	def worked(self, day: int) -> int:
		"""Eight hours of this day of November."""
		return self.a.entry(begin=datetime(2026, 11, day, 8, tzinfo=UTC), minutes=480)

	def stored(self) -> list[tuple]:
		return [
			(doc.name, doc.docstatus, str(doc.modified), doc.total_hours) for doc in self.timesheets(self.a)
		]

	def test_entries_outside_the_period_and_beyond_the_budget_are_imported_and_marked(self):
		self.save(self.a.project, **FIELDS)
		self.on(*Group)
		self.assertEqual(self.run_a().failed, 0)
		self.assertEqual((self.held().end, self.held().time_budget), (date(2026, 11, 12), 3600))
		entries = [self.worked(day) for day in (3, 11, 12, 25)]

		self.fetch(self.a)

		for entry in entries:
			with self.subTest(entry):
				self.assertEqual(self.timesheet(self.a, entry).total_hours, 8)
				self.assertTrue(self.a.kimai.entries[entry].exported)

	def test_what_is_imported_stays_as_it_is_when_the_fields_change(self):
		entries = [self.worked(day) for day in (3, 11, 25)]
		self.fetch(self.a)
		before = self.stored()
		self.assertEqual(len(before), len(entries))

		self.save(self.a.project, **FIELDS)
		self.on(*Group)
		self.run_a()
		self.save(self.a.project, expected_end_date=date(2026, 11, 11), stempelwerk_hours_budget=0)
		self.run_a()
		self.fetch(self.a)

		self.assertEqual(self.stored(), before)
		self.assertTrue(all(self.a.kimai.entries[entry].exported for entry in entries))
		self.assertEqual(frappe.db.count("Kimai Sync Item"), 0)
