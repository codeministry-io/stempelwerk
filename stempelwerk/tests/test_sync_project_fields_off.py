"""No request names a field of a group that is off, and switching a group off changes no value in Kimai. All data is
invented."""

from datetime import date

import frappe

from stempelwerk.sync import run
from stempelwerk.sync.project_fields import Field, Group
from stempelwerk.tests.project_fields_case import ProjectFieldsCase

FIELDS_OF = {
	Group.PERIOD: {Field.START, Field.END},
	Group.HOURS: {Field.TIME_BUDGET, Field.BUDGET_TYPE},
	Group.NUMBERS: {Field.NUMBER, Field.ORDER_NUMBER, Field.ORDER_DATE},
}
CHANGES = (
	{
		"expected_start_date": date(2026, 12, 1),
		"expected_end_date": date(2027, 1, 31),
		"stempelwerk_hours_budget": 12.5,
		"stempelwerk_hours_monthly": 1,
	},
	{"expected_start_date": None, "stempelwerk_hours_budget": 0},
	{"project_name": "Invented Renamed Project"},
	{"is_active": "No"},
	{"is_active": "Yes", "expected_end_date": date(2027, 2, 28)},
)


class SyncProjectFieldsOffTest(ProjectFieldsCase):
	def work(self) -> None:
		"""Everything that sends a project: each change, a new one, one taken over, a scheduled run."""
		for number, values in enumerate(CHANGES):
			self.save(self.a.project, **values)
			self.run_a()
			self.new_project(f"Invented New Project {number} {len(self.a.kimai.projects)}", **CHANGES[0])
			self.run_a()
		self.a.kimai.add_project(
			f"Invented Kept Project {len(self.a.kimai.projects)}",
			customer=self.a.kimai.project(self.mapped_id()).customer,
		)
		self.new_project(f"Invented Kept Project {len(self.a.kimai.projects) - 1}", **CHANGES[0])
		self.run_a()

	def fields_named(self) -> set:
		return {name for _, _, body in self.bodies for name in body}

	def test_no_request_names_a_field_of_a_group_that_is_off(self):
		for on in ((), *((group,) for group in Group), (Group.PERIOD, Group.NUMBERS)):
			with self.subTest(on=on):
				self.on(*on)
				self.forget_requests()

				self.work()

				self.assertTrue(self.bodies)
				off = set().union(*(FIELDS_OF[group] for group in Group if group not in on))
				self.assertEqual(off & self.fields_named(), set())
				if on:
					# The guard sees something: the fields of a group that is on are named.
					self.assertTrue(FIELDS_OF[on[0]] & self.fields_named())
				self.off(*on)

	def test_after_switching_off_kimai_keeps_every_value(self):
		self.save(self.a.project, **CHANGES[0])
		self.on(*Group)
		self.run_a()
		kept = self.held()
		self.off(*Group)
		self.forget_requests()

		self.save(self.a.project, **CHANGES[1])
		self.run_a()

		self.assertEqual(self.held(), kept)
		self.assertEqual(self.named(), [])

	def test_switching_one_group_off_leaves_a_value_of_another_that_was_changed_in_kimai(self):
		"""A value changed by hand is replaced with the next sending, and switching off is none."""
		for off, left in ((Group.HOURS, Group.PERIOD), (Group.PERIOD, Group.HOURS), (Group.NUMBERS, None)):
			with self.subTest(off=off):
				self.save(self.a.project, **CHANGES[0])
				self.on(*Group)
				self.run_a()
				theirs = self.a.kimai.project(self.mapped_id())
				theirs.time_budget, theirs.end = 60, None
				kept = self.held()
				self.off(off)
				self.forget_requests()

				self.save(self.a.project)
				self.run_a()
				self.save(self.a.project)
				self.run_a()

				self.assertEqual(self.held(), kept)
				self.assertEqual(self.a.kimai.requests, [])

				if left is None:
					continue
				# What is on goes on as before.
				self.save(
					self.a.project,
					**(
						{"expected_end_date": date(2027, 3, 31)}
						if left is Group.PERIOD
						else {"stempelwerk_hours_budget": 20}
					),
				)
				self.run_a()
				self.assertEqual(
					(self.held().end, self.held().time_budget),
					(date(2027, 3, 31), 60) if left is Group.PERIOD else (None, 72000),
				)
				self.off(*Group)
				self.save(self.a.project, stempelwerk_hours_budget=12.5)

	def test_a_change_in_a_group_that_is_off_sends_no_other_group_again(self):
		self.save(self.a.project, **CHANGES[0])
		self.on(*Group)
		self.run_a()
		self.a.kimai.project(self.mapped_id()).end = None
		kept = self.held()
		self.off(Group.HOURS, Group.NUMBERS)
		self.forget_requests()

		self.save(self.a.project, stempelwerk_hours_budget=99)
		self.run_a()
		frappe.db.set_value("Project", self.a.project, "stempelwerk_hours_budget", 98)
		run.note_drift(self.a.company)
		self.run_a()

		self.assertEqual(self.held(), kept)
		self.assertEqual((self.a.kimai.requests, frappe.db.count("Kimai Sync Item")), ([], 0))

	def test_switching_all_off_and_one_on_again_compares_with_kimai_anew(self):
		self.save(self.a.project, **CHANGES[0])
		self.on(Group.PERIOD)
		self.run_a()
		self.off(Group.PERIOD)
		self.a.kimai.project(self.mapped_id()).end = None

		self.on(Group.PERIOD)
		self.run_a()

		self.assertEqual(self.held().end, date(2027, 1, 31))
		self.assertEqual(frappe.db.count("Kimai Sync Item"), 0)
