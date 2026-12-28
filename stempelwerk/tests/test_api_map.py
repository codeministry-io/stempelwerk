"""On a real site: an entry without a mapping is mapped from the page through `api.map` and is resolved right away,
without another fetch from Kimai, as is every other Timesheet of the same Kimai value; the answer names each of
them with its new state, so the page changes its rows without reading the list again. A target of the wrong kind
or one that does not exist is refused, and so is a user without a role of the page; nothing is mapped then. All
data is invented."""

from datetime import datetime
from unittest.mock import patch

import frappe

from stempelwerk import api, api_contract
from stempelwerk.kimai import fetch
from stempelwerk.kimai import site as kimai_site
from stempelwerk.tests import site_data
from stempelwerk.tests.fetch_case import FetchCase
from stempelwerk.timesheet_fields import MISSING_PART, STATE

WITHOUT_ROLE = "stempelwerk-map-no-role@example.com"


class TestApiMap(FetchCase):
	def setUp(self):
		super().setUp()
		self.settings(start_date="2026-10-01")
		# A second Kimai project of the mapped customer, not mapped yet, with one entry of November.
		self.kimai_new_project = self.kimai.add_project("Invented Intranet", customer=self.kimai_customer)
		self.waiting = self.entry(
			project=self.kimai_new_project, begin=datetime(2026, 11, 6, 12, 0), minutes=45
		)
		result = self.run_fetch()
		self.assertIsNone(result.error_code)
		self.assert_state(self.waiting, "Unmapped", "Project")

	def assert_state(self, entry_id: int, state: str, missing: str = ""):
		doc = self.timesheet(entry_id)
		self.assertEqual((doc.get(STATE), doc.get(MISSING_PART) or ""), (state, missing))

	def map_new_project(self, target: str | None = None) -> dict:
		return api.map(
			company=self.company,
			kind="Project",
			kimai_id=str(self.kimai_new_project),
			target=target or self.project,
		)

	def assert_nothing_mapped(self):
		self.assertFalse(
			frappe.db.exists("Kimai Mapping", self.mapping_name("Project", self.kimai_new_project))
		)
		self.assert_state(self.waiting, "Unmapped", "Project")

	def test_mapping_from_the_page_resolves_the_entry_without_a_fetch(self):
		# Kimai is not asked: a fetch or a request to Kimai while mapping fails the test.
		with (
			patch.object(fetch, "run", side_effect=AssertionError("map must not fetch")),
			patch.object(fetch, "enqueue", side_effect=AssertionError("map must not queue a fetch")),
			patch.object(kimai_site, "transport", side_effect=AssertionError("map must not ask Kimai")),
		):
			answer = self.map_new_project()

		self.assertEqual(
			answer,
			{
				"mapping": self.mapping_name("Project", self.kimai_new_project),
				"mapped": 1,
				"unmapped": 0,
				"not_saved": 0,
				"affected": [self.affected(self.waiting, "mapped")],
				"affected_total": 1,
				"affected_more": False,
			},
		)
		self.assertEqual(tuple(answer), self.answer_keys())
		self.assert_state(self.waiting, "Mapped")
		self.assertEqual(self.timesheet(self.waiting).time_logs[0].project, self.project)
		self.assertEqual(self.timesheet(self.waiting).customer, self.customer)

	def test_the_mapping_reaches_every_draft_of_the_same_kimai_value_and_names_each_in_the_answer(self):
		training = self.kimai.add_activity("Invented Training")
		second = self.entry(project=self.kimai_new_project)
		lacks_activity = self.entry(project=self.kimai_new_project, activity=training)
		# An entry of the project that was mapped all along: the mapping does not concern it.
		other = self.entry()
		self.assertIsNone(self.run_fetch().error_code)
		self.assert_state(second, "Unmapped", "Project")
		self.assert_state(lacks_activity, "Unmapped", "Project,Activity")
		self.assert_state(other, "Mapped")

		with patch.object(kimai_site, "transport", side_effect=AssertionError("map must not ask Kimai")):
			answer = self.map_new_project()

		self.assertEqual((answer["mapped"], answer["unmapped"], answer["not_saved"]), (2, 1, 0))
		expected = [
			self.affected(self.waiting, "mapped"),
			self.affected(second, "mapped"),
			self.affected(lacks_activity, "unmapped", ["Activity"]),
		]
		# In the order of the Timesheet names, and without the Timesheet the mapping does not concern.
		self.assertEqual(answer["affected"], sorted(expected, key=lambda row: row["timesheet"]))
		self.assertEqual((answer["affected_total"], answer["affected_more"]), (3, False))
		# What the answer says is what the site holds.
		self.assert_state(self.waiting, "Mapped")
		self.assert_state(second, "Mapped")
		self.assert_state(lacks_activity, "Unmapped", "Activity")
		self.assertEqual(self.timesheet(lacks_activity).time_logs[0].project, self.project)

	def test_mapping_the_same_target_again_names_the_same_timesheets_and_maps_none_anew(self):
		self.map_new_project()

		answer = self.map_new_project()

		self.assertEqual((answer["mapped"], answer["unmapped"], answer["not_saved"]), (0, 0, 0))
		self.assertEqual(answer["affected"], [self.affected(self.waiting, "mapped")])

	def test_a_submitted_timesheet_of_the_kimai_value_is_named_as_stale_and_not_changed(self):
		self.map_new_project()
		self.timesheet(self.waiting).submit()
		second_project = site_data.project(name="Api Map Second Project", customer=self.customer)

		answer = self.map_new_project(target=second_project)

		self.assertEqual((answer["mapped"], answer["unmapped"], answer["not_saved"]), (0, 0, 1))
		self.assertEqual(answer["affected"], [self.affected(self.waiting, "mapped", stale="changed")])
		self.assertEqual(self.timesheet(self.waiting).time_logs[0].project, self.project)

	def test_a_cut_list_of_affected_timesheets_still_counts_them_all(self):
		self.entry(project=self.kimai_new_project)
		self.entry(project=self.kimai_new_project)
		self.assertIsNone(self.run_fetch().error_code)

		with patch.object(api_contract, "MAX_AFFECTED", 2):
			answer = self.map_new_project()

		self.assertEqual(answer["mapped"], 3)
		self.assertEqual(
			(len(answer["affected"]), answer["affected_total"], answer["affected_more"]), (2, 3, True)
		)

	def affected(self, entry_id: int, state: str, missing: list[str] | None = None, stale: str | None = None):
		return {
			"timesheet": self.timesheet(entry_id).name,
			"state": state,
			"missing": missing or [],
			"stale": stale,
		}

	def answer_keys(self) -> tuple[str, ...]:
		return next(method.answer for method in api_contract.METHODS if method.name == "map")

	def test_a_target_of_another_doctype_is_refused(self):
		# A customer's name is no project, although the record exists.
		with self.assertRaises(frappe.ValidationError):
			self.map_new_project(target=self.customer)
		frappe.clear_messages()
		self.assert_nothing_mapped()

	def test_a_target_that_does_not_exist_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.map_new_project(target="Invented Project That Does Not Exist")
		frappe.clear_messages()
		self.assert_nothing_mapped()

	def test_a_user_without_a_role_of_the_page_is_refused(self):
		if not frappe.db.exists("User", WITHOUT_ROLE):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": WITHOUT_ROLE,
					"first_name": "Without Role",
					"send_welcome_email": 0,
					"user_type": "System User",
				}
			).insert(ignore_permissions=True)
		frappe.set_user(WITHOUT_ROLE)
		with self.assertRaises(frappe.PermissionError):
			self.map_new_project()
		frappe.set_user("Administrator")
		self.assert_nothing_mapped()
