"""The common ground of the bench tests of the export mark in Kimai: the ground of the invoice draft, a notice
channel that is listened to instead of sent, and the requests the fake Kimai receives, read back per entry.

The export job runs at once in a test (enqueue with now=frappe.in_test), inside the submit or cancel and inside the
test's transaction, which IntegrationTestCase rolls back afterwards. All data is invented."""

from unittest.mock import patch

import frappe
from frappe.utils import now_datetime

from stempelwerk.billing import export
from stempelwerk.stempelwerk.doctype.kimai_fetch_log.kimai_fetch_log import store
from stempelwerk.tests.draft_case import DraftCase
from stempelwerk.tests.fake_kimai import TOKEN
from stempelwerk.timesheet_fields import EXPORT_PENDING


class ExportCase(DraftCase):
	def setUp(self):
		super().setUp()
		self.since = now_datetime()
		publish = patch("frappe.publish_realtime")
		self.published = publish.start()
		self.addCleanup(publish.stop)
		# The entries of the customer the draft bills; b1 belongs to the other customer and stays out of it.
		self.billed_entries = (self.a1, self.a2)

	# --- acting as a person ---------------------------------------------------------------------------------------

	def draft(self):
		return frappe.get_doc("Sales Invoice", self.create())

	def submitted(self):
		invoice = self.draft()
		self.kimai.requests.clear()
		invoice.submit()
		return invoice

	# --- reading back ---------------------------------------------------------------------------------------------

	def exported(self, entry_id: int) -> bool:
		return self.kimai.entry(entry_id).exported

	def pending(self, entry_id: int) -> int:
		return frappe.db.get_value("Timesheet", self.name_of(entry_id), EXPORT_PENDING)

	def reads(self, entry_id: int) -> int:
		return sum(
			request.method == "GET" and request.path == f"/api/timesheets/{entry_id}"
			for request in self.kimai.requests
		)

	def toggles(self, entry_id: int) -> int:
		return sum(
			request.method == "PATCH" and request.path == f"/api/timesheets/{entry_id}/export"
			for request in self.kimai.requests
		)

	def entry_requests(self) -> list:
		"""The requests about single entries, leaving out the list reads of a fetch."""
		return [request for request in self.kimai.requests if request.path != "/api/timesheets"]

	def notices(self) -> list[dict]:
		return [
			call.args[1] for call in self.published.call_args_list if call.args and call.args[0] == "msgprint"
		]

	def notice_users(self) -> list[str | None]:
		return [
			call.kwargs.get("user")
			for call in self.published.call_args_list
			if call.args and call.args[0] == "msgprint"
		]

	def error_logs(self) -> list[dict]:
		return frappe.get_all(
			"Error Log",
			filters={"creation": [">=", self.since]},
			fields=["method", "error"],
			order_by="creation",
		)

	def assert_token_nowhere(self, result=None):
		"""ISC-7: the token is in no notice, no Error Log and no fetch log after a failed marking."""
		for notice in self.notices():
			self.assertNotIn(TOKEN, frappe.as_json(notice))
		for log in self.error_logs():
			self.assertNotIn(TOKEN, log.error or "")
			self.assertNotIn(TOKEN, log.method or "")
		if result is not None:
			self.assertFalse(result.mentions(TOKEN))
			self.assertNotIn(TOKEN, frappe.get_doc("Kimai Fetch Log", store(result)).as_json())

	def assert_export_logged(self):
		self.assertIn(export.ERROR_TITLE, [log.method for log in self.error_logs()])
