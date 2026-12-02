"""ISC-18 on a real site: an entry without a mapping is mapped from the billing page through `api.map` and is billable
right away, without another fetch from Kimai. A target of the wrong kind or one that does not exist is refused, and
so is a user without a role of the page; nothing is mapped then. All data is invented."""

from datetime import datetime
from unittest.mock import patch

import frappe

from stempelwerk import api
from stempelwerk.kimai import fetch
from stempelwerk.kimai import site as kimai_site
from stempelwerk.mapping.rules import document_name
from stempelwerk.tests.draft_case import NOVEMBER, DraftCase
from stempelwerk.timesheet_fields import MISSING_PART, STATE

WITHOUT_ROLE = "stempelwerk-map-no-role@example.com"


class TestApiMap(DraftCase):
	def setUp(self):
		super().setUp()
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

	def status(self) -> str:
		overview = api.overview(**NOVEMBER)
		return next(row["status"] for row in overview["customers"] if row["customer"] == self.customer)

	def map_new_project(self, target: str | None = None) -> dict:
		return api.map(kind="Project", kimai_id=str(self.kimai_new_project), target=target or self.project)

	def assert_nothing_mapped(self):
		self.assertFalse(frappe.db.exists("Kimai Mapping", document_name("Project", self.kimai_new_project)))
		self.assert_state(self.waiting, "Unmapped", "Project")

	def test_mapping_from_the_page_makes_the_entry_billable_without_a_fetch(self):
		self.assertEqual(self.status(), "blocked")
		self.assert_refused("blocked")

		# Kimai is not asked: a fetch or a request to Kimai while mapping fails the test.
		with (
			patch.object(fetch, "run", side_effect=AssertionError("map must not fetch")),
			patch.object(fetch, "enqueue", side_effect=AssertionError("map must not queue a fetch")),
			patch.object(kimai_site, "transport", side_effect=AssertionError("map must not ask Kimai")),
		):
			answer = self.map_new_project()

		self.assertEqual(answer, {"mapping": document_name("Project", self.kimai_new_project), "mapped": 1})
		self.assert_state(self.waiting, "Ready")
		self.assertEqual(self.timesheet(self.waiting).time_logs[0].project, self.project)
		self.assertEqual(self.status(), "ready")
		invoice = self.create()
		self.assertIn(self.name_of(self.waiting), self.billed(invoice))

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
