"""An employee who goes to another company leaves the open drafts of the former one, as a project does: they are
unmapped at once and say why. What was submitted stays as it is. All data is invented."""

from datetime import datetime
from unittest.mock import patch

import frappe

from stempelwerk.mapping import site as mapping_site
from stempelwerk.tests import site_data
from stempelwerk.tests.two_connections import TwoConnectionsCase
from stempelwerk.timesheet_fields import EXPORTED_AT, MISSING_PART, STATE

REASON = "Employee of other Company"


class MovedEmployeeTest(TwoConnectionsCase):
	def move(self, employee: str, side) -> None:
		doc = frappe.get_doc("Employee", employee)
		doc.company = side.company
		doc.save()
		self.assertEqual(frappe.db.get_value("Employee", employee, "company"), side.company)

	def state(self, entry: int) -> tuple:
		doc = self.timesheet(self.a, entry)
		return doc.get(STATE), doc.get(MISSING_PART) or "", doc.employee, doc.company

	def colleague(self) -> tuple[str, int]:
		"""A second person of the first company, mapped, and the Kimai user they are."""
		employee = site_data.employee(name="Two Test Colleague a", company=self.a.company)
		user = self.a.kimai.add_user("colleague.a.example")
		self.map(self.a, "User", user, employee)
		return employee, user

	def test_the_open_drafts_say_so_at_once_although_their_entries_are_marked(self):
		entry = self.a.entry()
		self.fetch(self.a)
		self.assertTrue(self.timesheet(self.a, entry).get(EXPORTED_AT))
		self.assertEqual(self.state(entry), ("Mapped", "", self.a.employee, self.a.company))
		self.move(self.a.employee, self.b)
		self.assertEqual(self.state(entry), ("Unmapped", REASON, None, self.a.company))
		self.assertTrue(self.timesheet(self.a, entry).get(EXPORTED_AT))
		self.move(self.a.employee, self.a)
		self.assertEqual(self.state(entry), ("Mapped", "", self.a.employee, self.a.company))

	def test_a_submitted_timesheet_stays_as_it_is(self):
		"""Whether its entry is marked, or still open in Kimai and read by every later fetch."""
		for marks in (1, 0):
			with self.subTest(mark_after_import=marks):
				self.change(self.a, mark_after_import=marks)
				entry = self.a.entry()
				self.fetch(self.a)
				name = self.timesheet(self.a, entry).name
				frappe.get_doc("Timesheet", name).submit()
				self.fetch(self.a)
				before = frappe.get_doc("Timesheet", name).as_dict()
				self.move(self.a.employee, self.b)
				self.assertEqual(frappe.get_doc("Timesheet", name).as_dict(), before)
				(result,) = self.fetch(self.a)
				self.assertEqual(result.counters.not_saved, 0)
				after = frappe.get_doc("Timesheet", name).as_dict()
				self.assertEqual(
					{key for key in before if before[key] != after[key]} - {"stempelwerk_last_seen"}, set()
				)
				self.move(self.a.employee, self.a)

	def test_two_who_worked_at_the_same_time_both_leave_their_drafts(self):
		"""Without its employee a draft is held against the user who made it, and ERPNext refuses the second one."""
		colleague, user = self.colleague()
		begin = datetime(2026, 11, 16, 9)
		entries = [self.a.entry(begin=begin), self.a.entry(begin=begin, user=user)]
		self.fetch(self.a)
		self.assertEqual([self.state(entry)[0] for entry in entries], ["Mapped", "Mapped"])
		self.move(self.a.employee, self.b)
		self.assertEqual([self.state(entry)[0] for entry in entries], ["Unmapped", "Mapped"])
		self.move(colleague, self.b)
		self.assertEqual([self.state(entry)[:2] for entry in entries], [("Unmapped", REASON)] * 2)

	def test_the_save_of_the_employee_holds_whatever_becomes_of_the_drafts(self):
		entry = self.a.entry()
		self.fetch(self.a)
		with patch.object(mapping_site, "mapping_table", side_effect=RuntimeError("invented")):
			self.move(self.a.employee, self.b)
		self.assertEqual(self.state(entry)[:2], ("Unmapped", REASON))

	def test_a_draft_that_is_locked_elsewhere_does_not_refuse_the_save_of_the_employee(self):
		entry = self.a.entry()
		self.fetch(self.a)
		set_value = frappe.db.set_value

		def locked(doctype, *args, **kwargs):
			if doctype == "Timesheet":
				raise frappe.QueryTimeoutError("invented lock")
			return set_value(doctype, *args, **kwargs)

		with patch.object(frappe.db, "set_value", locked):
			self.move(self.a.employee, self.b)

		self.assertTrue(frappe.db.exists("Error Log", {"method": "Stempelwerk employee moved"}))
		# What was resolved before stays.
		self.assertEqual(self.state(entry)[0], "Unmapped")

	def test_nothing_is_resolved_for_an_employee_without_a_mapping_or_without_a_move(self):
		unmapped = site_data.employee(name="Two Test Unmapped Person", company=self.a.company)
		with patch.object(mapping_site, "apply_mapping") as applied:
			self.move(unmapped, self.b)
			frappe.get_doc("Employee", self.a.employee).save()
		applied.assert_not_called()

	def test_a_site_without_a_connection_saves_a_moved_employee(self):
		for doctype in ("Kimai Mapping", "Kimai Connection"):
			frappe.db.delete(doctype)
		self.move(self.a.employee, self.b)
