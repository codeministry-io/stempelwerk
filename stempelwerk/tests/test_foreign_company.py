"""A Timesheet belongs to the company of its connection. A mapping to a project or an employee of another company does
not move it there: the entry stays unmapped and says why. All data is invented."""

import frappe

from stempelwerk.tests.two_connections import IDS, TwoConnectionsCase
from stempelwerk.timesheet_fields import MISSING_PART, STATE


class ForeignCompanyTest(TwoConnectionsCase):
	def point(self, kind, target):
		name = frappe.db.get_value(
			"Kimai Mapping",
			{"company": self.a.company, "kind": kind, "kimai_id": IDS[kind.lower()]},
		)
		frappe.db.set_value("Kimai Mapping", name, "target", target)

	def fetched(self):
		self.a.entry(id=100)
		self.fetch(self.a)
		return self.timesheet(self.a, 100)

	def test_a_project_of_another_company_leaves_the_entry_unmapped(self):
		self.point("Project", self.b.project)
		doc = self.fetched()
		self.assertEqual(
			(doc.company, doc.get(STATE), doc.get(MISSING_PART), doc.time_logs[0].project),
			(self.a.company, "Unmapped", "Project of other Company", None),
		)

	def test_an_employee_of_another_company_leaves_the_entry_unmapped(self):
		self.point("User", self.b.employee)
		doc = self.fetched()
		self.assertEqual(
			(doc.company, doc.get(STATE), doc.get(MISSING_PART), doc.employee),
			(self.a.company, "Unmapped", "Employee of other Company", None),
		)

	def test_a_mapping_to_another_company_is_refused_when_it_is_saved(self):
		self.a.kimai.add_project("Invented Second Project", customer=IDS["customer"], id=80)
		with self.assertRaises(frappe.ValidationError):
			self.map(self.a, "Project", 80, self.b.project)
		with self.assertRaises(frappe.ValidationError):
			self.map(self.a, "User", 81, self.b.employee)
