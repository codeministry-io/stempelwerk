"""A mapping applies the moment it is saved: every open draft that waits for exactly that Kimai value is resolved again
from the references stored on it, without asking Kimai, and a changed or deleted row sends the drafts that used it
back. Submitted Timesheets are never touched, an exclusion stays, and the next fetch finds nothing left to change.
All data is invented."""

from unittest.mock import patch

import frappe

from stempelwerk.api_contract import MappingRequest
from stempelwerk.kimai import site as kimai_site
from stempelwerk.mapping import site as mapping_site
from stempelwerk.mapping.rules import PROJECT_OF_OTHER_CUSTOMER, MappingKind, document_name
from stempelwerk.tests import site_data
from stempelwerk.tests.fetch_case import FetchCase
from stempelwerk.timesheet_fields import EXCLUSION_REASON, MISSING_PART, STATE, State

CLERK = "kimai-mapping-site-clerk@example.com"


class MappingSiteTest(FetchCase):
	# The entries stay in Kimai's open set after their import, so that a later fetch reads them again.
	marks_after_import = False

	def save(self, kind: str, kimai_id: int, target: str):
		"""save_mapping as the page will call it, with Kimai out of reach: nothing here may read from it."""
		with patch.object(kimai_site, "client", side_effect=AssertionError("Kimai was asked")):
			return mapping_site.save_mapping(MappingRequest(MappingKind(kind), kimai_id, target))

	def unmap_quietly(self, kind: str, kimai_id: int):
		"""Delete a row with Kimai out of reach as well."""
		with patch.object(kimai_site, "client", side_effect=AssertionError("Kimai was asked")):
			self.unmap(kind, kimai_id)

	def assert_state(self, entry_id: int, state: State, missing: str = ""):
		doc = self.timesheet(entry_id)
		self.assertEqual((doc.get(STATE), doc.get(MISSING_PART) or ""), (state, missing))
		return doc

	def clerk(self):
		"""A user with the role Accounts User only, which may read and create Kimai Mapping rows but not change them."""
		if not frappe.db.exists("User", CLERK):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": CLERK,
					"first_name": "Invented Clerk",
					"send_welcome_email": 0,
					"roles": [{"role": "Accounts User"}],
				}
			).insert(ignore_permissions=True)
		frappe.set_user(CLERK)

	# --- saving a mapping -----------------------------------------------------------------------------------------

	def test_saving_a_mapping_makes_the_waiting_entries_ready_without_another_fetch(self):
		self.unmap("Project", self.kimai_project)
		training = self.kimai.add_activity("Invented Training")
		first = self.entry()
		second = self.entry()
		also_lacks_activity = self.entry(activity=training)
		self.run_fetch()
		self.assert_state(first, State.UNMAPPED, "Project")
		self.assert_state(also_lacks_activity, State.UNMAPPED, "Project,Activity")

		result = self.save("Project", self.kimai_project, self.project)

		self.assertEqual(result.mapping, document_name("Project", self.kimai_project))
		self.assertEqual(result.mapped, 2)
		for entry_id in (first, second):
			doc = self.assert_state(entry_id, State.READY)
			self.assertEqual(doc.customer, self.customer)
			self.assertEqual(doc.employee, self.employee)
			self.assertEqual(doc.time_logs[0].project, self.project)
			self.assertEqual(doc.time_logs[0].activity_type, self.activity_type)
		# Still waiting for its activity, with the shorter list of what is missing and the project it now has.
		doc = self.assert_state(also_lacks_activity, State.UNMAPPED, "Activity")
		self.assertEqual(doc.time_logs[0].project, self.project)
		self.assertFalse(doc.time_logs[0].activity_type)

	def test_the_next_fetch_changes_nothing_more(self):
		self.unmap("Project", self.kimai_project)
		first = self.entry()
		second = self.entry()
		self.run_fetch()
		self.save("Project", self.kimai_project, self.project)

		result = self.run_fetch()

		counters = result.counters
		self.assertEqual(
			(counters.created, counters.updated, counters.unchanged, counters.unmapped, counters.not_saved),
			(0, 0, 2, 0, 0),
		)
		self.assert_state(first, State.READY)
		self.assert_state(second, State.READY)

	def test_a_project_of_another_customer_does_not_make_the_entry_ready(self):
		other_customer = site_data.customer(name="Mapping Site Other Customer")
		foreign_project = site_data.project(name="Mapping Site Foreign Project", customer=other_customer)
		self.unmap("Project", self.kimai_project)
		entry_id = self.entry()
		self.run_fetch()

		result = self.save("Project", self.kimai_project, foreign_project)

		self.assertEqual(result.mapped, 0)
		doc = self.assert_state(entry_id, State.UNMAPPED, PROJECT_OF_OTHER_CUSTOMER)
		self.assertEqual(doc.time_logs[0].project, foreign_project)

	def test_saving_an_existing_row_changes_its_target_and_the_drafts_follow(self):
		second_project = site_data.project(name="Mapping Site Second Project", customer=self.customer)
		entry_id = self.entry()
		self.run_fetch()

		result = self.save("Project", self.kimai_project, second_project)

		self.assertEqual(result.mapping, document_name("Project", self.kimai_project))
		# It was ready before and is ready still: the change made no entry newly mapped.
		self.assertEqual(result.mapped, 0)
		self.assertEqual(frappe.db.get_value("Kimai Mapping", result.mapping, "target"), second_project)
		doc = self.assert_state(entry_id, State.READY)
		self.assertEqual(doc.time_logs[0].project, second_project)

	def test_an_accounts_user_may_create_a_mapping_but_not_change_one(self):
		self.unmap("Project", self.kimai_project)
		entry_id = self.entry()
		self.run_fetch()
		second_project = site_data.project(name="Mapping Site Clerk Project", customer=self.customer)
		self.clerk()

		self.save("Project", self.kimai_project, self.project)

		self.assert_state(entry_id, State.READY)
		with self.assertRaises(frappe.PermissionError):
			self.save("Project", self.kimai_project, second_project)
		frappe.set_user("Administrator")
		self.assertEqual(self.timesheet(entry_id).time_logs[0].project, self.project)

	# --- the desk and the reverse ---------------------------------------------------------------------------------

	def test_a_row_saved_in_the_desk_applies_like_one_saved_from_the_page(self):
		self.unmap("Activity", self.kimai_activity)
		entry_id = self.entry()
		self.run_fetch()

		self.map("Activity", self.kimai_activity, self.activity_type)

		doc = self.assert_state(entry_id, State.READY)
		self.assertEqual(doc.time_logs[0].activity_type, self.activity_type)

	def test_changing_the_target_in_the_desk_moves_the_drafts(self):
		second_type = site_data.activity_type(name="Mapping Site Second Consulting")
		entry_id = self.entry()
		self.run_fetch()
		row = frappe.get_doc("Kimai Mapping", document_name("Activity", self.kimai_activity))

		row.target = second_type
		row.save()

		doc = self.assert_state(entry_id, State.READY)
		self.assertEqual(doc.time_logs[0].activity_type, second_type)

	def test_deleting_a_mapping_sends_ready_drafts_back_to_unmapped(self):
		first = self.entry()
		second = self.entry()
		self.run_fetch()
		self.assert_state(first, State.READY)

		self.unmap_quietly("Project", self.kimai_project)

		for entry_id in (first, second):
			doc = self.assert_state(entry_id, State.UNMAPPED, "Project")
			self.assertFalse(doc.time_logs[0].project)
			# The other targets stay: only what the deleted row decided falls away.
			self.assertEqual(doc.customer, self.customer)
		self.assertEqual(self.run_fetch().counters.unchanged, 2)

	# --- what is never touched ------------------------------------------------------------------------------------

	def test_a_submitted_timesheet_is_untouched(self):
		entry_id = self.entry()
		self.run_fetch()
		self.timesheet(entry_id).submit()
		before = self.timesheet(entry_id)

		self.unmap_quietly("Project", self.kimai_project)

		doc = self.timesheet(entry_id)
		self.assertEqual(doc.docstatus, 1)
		self.assertEqual(doc.modified, before.modified)
		self.assertEqual(doc.get(STATE), State.READY)
		self.assertEqual(doc.time_logs[0].project, self.project)

	def test_an_excluded_draft_stays_excluded_and_keeps_its_reason(self):
		self.unmap("Project", self.kimai_project)
		entry_id = self.entry()
		self.run_fetch()
		name = self.timesheet(entry_id).name
		frappe.db.set_value(
			"Timesheet", name, {STATE: State.EXCLUDED.value, EXCLUSION_REASON: "Invented goodwill"}
		)

		result = self.save("Project", self.kimai_project, self.project)

		self.assertEqual(result.mapped, 0)
		doc = self.assert_state(entry_id, State.EXCLUDED)
		self.assertEqual(doc.get(EXCLUSION_REASON), "Invented goodwill")
		# The targets follow the mapping, so taking the entry back in finds them current.
		self.assertEqual(doc.time_logs[0].project, self.project)
		self.assertEqual(self.run_fetch().counters.unchanged, 1)
