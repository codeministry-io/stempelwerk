"""The common ground of the bench tests of the fetch: a fake Kimai behind the transport hook, switched-on settings,
one ERPNext customer, project, activity type and employee from site_data, the matching Kimai customer,
project, activity and user, and a mapping row for each. All data is invented.

Each test runs in the transaction of IntegrationTestCase and is rolled back afterwards; the fetch itself never
commits (the job runner does, see stempelwerk.kimai.fetch), so nothing a test writes stays on the site."""

from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import frappe
from frappe.tests import IntegrationTestCase

from stempelwerk.kimai import export, fetch, site
from stempelwerk.mapping.rules import document_name
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import BASE_URL, TOKEN, FakeKimai
from stempelwerk.timesheet_fields import KIMAI_ID

CONNECTION = "Kimai Connection"
START_DATE = "2026-11-01"


class FetchCase(IntegrationTestCase):
	# Whether a fetch marks the entries it stored as exported in Kimai, as the app does when it ships: the switch of
	# the settings every test of the class starts with. A test class about entries that stay in Kimai's open set
	# after their import (followed, updated, removed when they vanish) switches it off.
	marks_after_import = True

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		# The place a stopped round of marking left for the next one is in the cache, which no rollback empties.
		self.company = site_data.company()
		resume = export.resume_key(self.company)
		frappe.cache.delete_value(resume)
		self.addCleanup(frappe.cache.delete_value, resume)
		self.kimai = FakeKimai(token=TOKEN)
		hook = patch.object(site, "transport", self.kimai.transport())
		hook.start()
		self.addCleanup(hook.stop)

		self.customer = site_data.customer(name="Fetch Test Customer")
		self.project = site_data.project(name="Fetch Test Project", customer=self.customer)
		self.activity_type = site_data.activity_type(name="Fetch Test Consulting")
		self.employee = site_data.employee(name="Fetch Test Person")
		# The default of ERPNext, set here so a site that changed it does not hide the overlap check.
		frappe.db.set_single_value("Projects Settings", "ignore_user_time_overlap", 0)
		frappe.db.set_single_value("Projects Settings", "ignore_employee_time_overlap", 0)
		self.settings()

		self.kimai_customer = self.kimai.add_customer("Invented Customer Ltd")
		self.kimai_project = self.kimai.add_project("Invented Website", customer=self.kimai_customer)
		self.kimai_activity = self.kimai.add_activity("Invented Consulting")
		self.kimai_user = self.kimai.add_user("ada.example", alias="Ada Example")
		self.map("Customer", self.kimai_customer, self.customer)
		self.map("Project", self.kimai_project, self.project)
		self.map("Activity", self.kimai_activity, self.activity_type)
		self.map("User", self.kimai_user, self.employee)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		super().tearDown()

	# --- fixtures -------------------------------------------------------------------------------------------------

	def settings(self, **values):
		"""The connection of the test company, made when it is missing."""
		if frappe.db.exists(CONNECTION, self.company):
			doc = frappe.get_doc(CONNECTION, self.company)
		else:
			doc = frappe.new_doc(CONNECTION, company=self.company)
		doc.update(
			{
				"enabled": 1,
				"kimai_url": BASE_URL,
				"api_token": TOKEN,
				"fetch_interval": "Hourly",
				"start_date": START_DATE,
				"require_employee_mapping": 1,
				"mark_after_import": int(self.marks_after_import),
				"release_on_delete": 1,
				**values,
			}
		)
		doc.save(ignore_permissions=True)

	def mapping_name(self, kind: str, kimai_id: int) -> str:
		return document_name(site.connection(self.company).connection_id, kind, kimai_id)

	def map(self, kind: str, kimai_id: int, target: str):
		"""The mapping row of a Kimai thing, replacing one a former run of the site may have left."""
		self.unmap(kind, kimai_id)
		frappe.get_doc(
			{
				"doctype": "Kimai Mapping",
				"company": self.company,
				"kind": kind,
				"kimai_id": kimai_id,
				"kimai_name": f"Invented {kind}",
				"target": target,
			}
		).insert(ignore_permissions=True)

	def unmap(self, kind: str, kimai_id: int):
		name = self.mapping_name(kind, kimai_id)
		if frappe.db.exists("Kimai Mapping", name):
			frappe.delete_doc("Kimai Mapping", name, ignore_permissions=True, force=True)

	def entry(self, **values) -> int:
		"""A finished, billable, not exported entry of the mapped user, project and activity."""
		values.setdefault("user", self.kimai_user)
		values.setdefault("project", self.kimai_project)
		values.setdefault("activity", self.kimai_activity)
		return self.kimai.add_entry(**values)

	# --- reading back ---------------------------------------------------------------------------------------------

	def run_fetch(self):
		return fetch.run(self.company)

	def timesheet(self, entry_id: int):
		name = frappe.db.get_value("Timesheet", {KIMAI_ID: str(entry_id)})
		self.assertIsNotNone(name, f"no Timesheet for Kimai entry {entry_id}")
		return frappe.get_doc("Timesheet", name)

	def has_timesheet(self, entry_id: int) -> bool:
		return bool(frappe.db.exists("Timesheet", {KIMAI_ID: str(entry_id)}))

	def kimai_timesheets(self) -> int:
		return frappe.db.count("Timesheet", {KIMAI_ID: ["is", "set"]})

	def site_time(self, moment: datetime) -> datetime:
		"""An aware moment as the wall-clock time of the site, computed here independently of the app."""
		return moment.astimezone(ZoneInfo(frappe.utils.get_system_timezone())).replace(tzinfo=None)
