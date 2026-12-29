"""Switching a group of project fields on brings its values to every released project that is in Kimai already, and the
scheduled run finds what changed in ERPNext without a save of the project. All data is invented."""

import dataclasses
from datetime import date
from unittest.mock import patch

import frappe

from stempelwerk.sync import reconcile, run
from stempelwerk.sync.project_fields import Group
from stempelwerk.tests.project_fields_case import ProjectFieldsCase
from stempelwerk.tests.release_case import NOTE

END = date(2027, 1, 31)
LATER = date(2027, 2, 28)


class ProjectFieldsSwitchOnTest(ProjectFieldsCase):
	def past_the_save(self, project: str, **values) -> None:
		"""A change that runs no event of the project, as an import or a script makes it."""
		frappe.db.set_value("Project", project, values)

	def noted(self) -> list[str]:
		return sorted(frappe.get_all(NOTE, filters={"company": self.a.company}, pluck="record"))

	def test_every_project_in_kimai_gets_the_values_once_without_a_save(self):
		projects = [
			self.a.project,
			*(
				self.new_project(f"Invented Mapped Project {number}", expected_end_date=END)
				for number in range(3)
			),
		]
		self.save(self.a.project, expected_end_date=END)
		self.run_a()
		self.forget_requests()

		self.on(Group.PERIOD)
		result = self.run_a()

		self.assertEqual({self.held(project).end for project in projects}, {END})
		self.assertEqual((result.updated, result.failed), (4, 0))
		self.assertEqual(len(self.named()), 4)
		self.forget_requests()
		run.note_drift(self.a.company)
		self.run_a()
		self.assertEqual(self.a.kimai.requests, [])

	def test_a_change_without_a_save_arrives_with_the_scheduled_run(self):
		order = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"name": "Invented Order Of The Scheduled Run",
				"company": self.a.company,
				"customer": self.a.customer,
				"docstatus": 1,
				"po_no": "INV-1",
			}
		)
		order.db_insert()
		self.save(self.a.project, sales_order=order.name)
		self.on(*Group)
		self.run_a()
		self.assertEqual(self.held().order_number, "INV-1")
		for what, change in {
			"period": lambda: self.past_the_save(self.a.project, expected_end_date=END),
			"hours": lambda: self.past_the_save(self.a.project, stempelwerk_hours_budget=3),
			"order": lambda: frappe.db.set_value("Sales Order", order.name, "po_no", "INV-2"),
		}.items():
			with self.subTest(what):
				change()
				self.forget_requests()

				self.assertEqual(run.note_drift(self.a.company), 1)
				# The comparison asks Kimai nothing.
				self.assertEqual(self.a.kimai.requests, [])
				self.assertEqual(self.run_a().updated, 1)
				self.assertEqual(run.note_drift(self.a.company), 0)

		held = self.held()
		self.assertEqual((held.end, held.time_budget, held.order_number), (END, 10800, "INV-2"))

	def test_the_comparison_leaves_alone_what_no_run_would_send(self):
		gone = self.new_project("Invented Project Taken Back")
		done = self.new_project("Invented Project Done")
		self.on(Group.PERIOD)
		self.run_a()
		self.withdraw(self.a, "Project", gone)
		self.save(done, status="Completed")
		self.run_a()
		for project in (gone, done, self.b.project):
			self.past_the_save(project, expected_end_date=END)
		self.past_the_save(self.a.project, stempelwerk_hours_budget=3)

		self.assertEqual((run.note_drift(self.a.company), run.note_drift(self.b.company)), (0, 0))

		self.save(done, status="Open")
		self.run_a()
		self.assertEqual(self.held(done).end, END)

	def test_the_comparison_leaves_a_field_that_is_refused_or_waits_alone(self):
		self.a.kimai.permissions.discard("time_project")
		self.save(self.a.project, stempelwerk_hours_budget=3)
		self.on(*Group)
		self.assertEqual(self.run_a().failed, 1)

		self.assertEqual(run.note_drift(self.a.company), 0)
		self.assertEqual(self.run_a().failed, 0)

		# Also when the note that says so is gone.
		frappe.db.delete(NOTE)
		self.assertEqual(run.note_drift(self.a.company), 1)
		self.a.kimai.permissions.add("time_project")
		self.run_a()
		self.assertEqual(self.held().time_budget, 10800)

	def test_the_comparison_notes_no_project_for_a_group_that_was_switched_off(self):
		self.save(self.a.project, expected_end_date=END)
		self.on(Group.PERIOD, Group.HOURS)
		self.run_a()
		self.off(Group.HOURS)

		self.assertEqual(run.note_drift(self.a.company), 0)

		self.off(Group.PERIOD)
		self.past_the_save(self.a.project, expected_end_date=LATER)
		self.assertEqual(run.note_drift(self.a.company), 0)

	def test_the_comparison_is_bounded(self):
		projects = [self.new_project(f"Invented Bounded Project {number}") for number in range(4)]
		self.on(Group.PERIOD)
		self.run_a()
		for project in projects:
			self.past_the_save(project, expected_end_date=END)

		with patch.object(run, "DRIFT_NOTES", 3):
			self.assertEqual(run.note_drift(self.a.company), 3)
			self.run_a()
			self.assertEqual(run.note_drift(self.a.company), 1)
			self.run_a()

		self.assertEqual({self.held(project).end for project in projects}, {END})

	def test_a_project_the_reconciliation_created_gets_its_fields_with_the_scheduled_run(self):
		self.on(Group.PERIOD)
		self.run_a()
		project = self.new_project("Invented Reconciled Project", expected_end_date=END)
		reconcile.carry_out(self.a.company)
		self.assertEqual(self.held(project).end, None)

		self.assertEqual(run.note_drift(self.a.company), 1)
		self.run_a()

		self.assertEqual(self.held(project).end, END)

	def test_a_value_that_cannot_be_read_is_told_once_and_stops_no_comparison(self):
		self.on(Group.PERIOD)
		self.run_a()
		other = self.new_project("Invented Other Project")
		self.run_a()
		self.past_the_save(other, expected_end_date=END)
		sources = run.project_sources.sources

		def broken(names):
			return {
				name: dataclasses.replace(source, end="soon") if name == self.a.project else source
				for name, source in sources(names).items()
			}

		with patch.object(run.project_sources, "sources", broken):
			self.assertEqual(run.note_drift(self.a.company), 2)
			result = self.run_a()
			self.assertEqual([one.code for one in self.failures([result])], ["project_value_unreadable"])
			self.assertEqual(self.held(other).end, END)
			self.assertEqual(run.note_drift(self.a.company), 0)
			self.assertEqual(self.run_a().failed, 0)

		self.run_a()
		self.assertEqual(self.noted(), [])
