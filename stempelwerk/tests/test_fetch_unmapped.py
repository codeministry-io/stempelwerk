"""An entry without a complete mapping is kept as a draft Timesheet in the state Unmapped, with what is known and the
missing part named, and becomes Mapped on the next run once the mapping is added.

This is also the bench evidence for the open point of the spec: ERPNext saves a draft Timesheet without an activity
type and without a project (erpnext/projects/doctype/timesheet/timesheet.py:183-196 at v16.61.0 checks the
activity type only on submit, and timesheet_detail.json marks neither field as required)."""

from stempelwerk.kimai.fetch_result import Outcome
from stempelwerk.mapping.rules import PROJECT_OF_OTHER_CUSTOMER
from stempelwerk.tests import site_data
from stempelwerk.tests.fetch_case import FetchCase
from stempelwerk.timesheet_fields import MISSING_PART, REFERENCES, STATE, State, load_references


class FetchUnmappedTest(FetchCase):
	# The entries stay in Kimai's open set after their import, so that a later fetch reads them again.
	marks_after_import = False

	def kimai_id_of(self, kind: str) -> int:
		return {
			"Customer": self.kimai_customer,
			"Project": self.kimai_project,
			"Activity": self.kimai_activity,
			"User": self.kimai_user,
		}[kind]

	def test_each_missing_kind_keeps_a_draft_that_names_it(self):
		for kind in ("Customer", "Project", "Activity", "User"):
			with self.subTest(kind=kind):
				self.unmap(kind, self.kimai_id_of(kind))
				entry_id = self.entry()

				result = self.run_fetch()

				doc = self.timesheet(entry_id)
				row = doc.time_logs[0]
				self.assertEqual(doc.docstatus, 0)
				self.assertEqual(doc.get(STATE), State.UNMAPPED)
				self.assertEqual(doc.get(MISSING_PART), kind)
				self.assertEqual(doc.customer or None, None if kind == "Customer" else self.customer)
				self.assertEqual(row.project or None, None if kind == "Project" else self.project)
				self.assertEqual(
					row.activity_type or None, None if kind == "Activity" else self.activity_type
				)
				self.assertEqual(doc.employee or None, None if kind == "User" else self.employee)
				self.assertAlmostEqual(row.hours, 1.0, places=6)
				# The page names the unmapped Kimai value from the references, without asking Kimai again.
				self.assertEqual(load_references(doc.get(REFERENCES)).of(kind).id, self.kimai_id_of(kind))
				self.assertEqual(result.counters.unmapped, 1)
				self.assertEqual(result.outcome, Outcome.SUCCESS)

				self.map(kind, self.kimai_id_of(kind), getattr(self, self.target_attribute(kind)))
				self.kimai.entries.clear()
				self.run_fetch()

	@staticmethod
	def target_attribute(kind: str) -> str:
		return {
			"Customer": "customer",
			"Project": "project",
			"Activity": "activity_type",
			"User": "employee",
		}[kind]

	def test_every_kind_missing_is_named_in_the_fixed_order(self):
		for kind in ("User", "Activity", "Project", "Customer"):
			self.unmap(kind, self.kimai_id_of(kind))
		entry_id = self.entry()

		self.run_fetch()

		doc = self.timesheet(entry_id)
		self.assertEqual(doc.get(MISSING_PART), "Customer,Project,Activity,User")
		self.assertFalse(doc.time_logs[0].activity_type)
		self.assertFalse(doc.time_logs[0].project)

	def test_an_unmapped_user_is_no_gap_when_employees_are_not_required(self):
		self.settings(require_employee_mapping=0)
		self.unmap("User", self.kimai_user)
		entry_id = self.entry()

		result = self.run_fetch()

		doc = self.timesheet(entry_id)
		self.assertEqual(doc.get(STATE), State.MAPPED)
		self.assertFalse(doc.employee)
		self.assertEqual(result.counters.unmapped, 0)

	def test_the_entry_is_mapped_after_the_mapping_was_added_and_the_next_run_keeps_it_so(self):
		self.unmap("Activity", self.kimai_activity)
		entry_id = self.entry()
		self.run_fetch()
		self.assertEqual(self.timesheet(entry_id).get(STATE), State.UNMAPPED)
		# Saving the row resolves the waiting draft at once (stempelwerk.mapping.site.apply_mapping), so the next run
		# finds it as it would write it.
		self.map("Activity", self.kimai_activity, self.activity_type)

		result = self.run_fetch()

		doc = self.timesheet(entry_id)
		self.assertEqual(doc.get(STATE), State.MAPPED)
		self.assertFalse(doc.get(MISSING_PART))
		self.assertEqual(doc.time_logs[0].activity_type, self.activity_type)
		self.assertEqual((result.counters.unchanged, result.counters.unmapped), (1, 0))

	def test_a_project_of_another_customer_is_not_mapped(self):
		other_customer = site_data.customer(name="Fetch Test Other Customer")
		foreign_project = site_data.project(name="Fetch Test Foreign Project", customer=other_customer)
		self.map("Project", self.kimai_project, foreign_project)
		entry_id = self.entry()

		result = self.run_fetch()

		doc = self.timesheet(entry_id)
		self.assertEqual(doc.get(STATE), State.UNMAPPED)
		self.assertEqual(doc.get(MISSING_PART), PROJECT_OF_OTHER_CUSTOMER)
		self.assertEqual(result.counters.unmapped, 1)
