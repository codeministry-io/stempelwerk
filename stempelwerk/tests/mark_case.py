"""The common ground of the bench tests of the export mark in Kimai: the ground of the fetch tests, stored Timesheets
whose mark is pending, and the requests the fake Kimai receives, read back per entry. All data is invented."""

import frappe
from frappe.utils import now_datetime

from stempelwerk.kimai import export
from stempelwerk.stempelwerk.doctype.kimai_fetch_log.kimai_fetch_log import store
from stempelwerk.tests.fake_kimai import TOKEN
from stempelwerk.tests.fetch_case import FetchCase
from stempelwerk.timesheet_fields import EXPORT_PENDING, EXPORTED_AT


class MarkCase(FetchCase):
	def setUp(self):
		super().setUp()
		self.since = now_datetime()

	def stored_pending(self, count: int = 2) -> list[int]:
		"""Entries whose Timesheets a fetch stored while Kimai refused their mark, so that it is pending; Kimai takes
		marks again afterwards, and the requests so far are forgotten."""
		ids = [self.entry() for _ in range(count)]
		self.kimai.revoke("edit_export_other_timesheet")
		result = self.run_fetch()
		self.kimai.grant("edit_export_other_timesheet")
		self.assertIsNone(result.error_code)
		self.assertEqual((result.counters.marked, result.counters.export_pending), (0, count))
		for entry_id in ids:
			self.assertEqual(self.pending(entry_id), 1)
			self.assertIsNone(self.exported_at(entry_id))
			self.assertFalse(self.exported(entry_id))
		self.kimai.requests.clear()
		# The refused round noted where it stopped; the tests start from the order of the names.
		frappe.cache.delete_value(export.RESUME_KEY)
		return ids

	# --- reading back ---------------------------------------------------------------------------------------------

	def name_of(self, entry_id: int) -> str:
		return self.timesheet(entry_id).name

	def exported(self, entry_id: int) -> bool:
		return self.kimai.entry(entry_id).exported

	def pending(self, entry_id: int) -> int:
		return frappe.db.get_value("Timesheet", self.name_of(entry_id), EXPORT_PENDING)

	def exported_at(self, entry_id: int):
		return frappe.db.get_value("Timesheet", self.name_of(entry_id), EXPORTED_AT)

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

	def error_logs(self) -> list[dict]:
		return frappe.get_all(
			"Error Log",
			filters={"creation": [">=", self.since]},
			fields=["method", "error"],
			order_by="creation",
		)

	def assert_caught_up(self, result, caught_up: int, pending: int):
		self.assertIsNone(result.error_code)
		self.assertEqual(
			(result.counters.export_caught_up, result.counters.export_pending), (caught_up, pending)
		)

	def assert_token_nowhere(self, result):
		"""The token is in no Error Log and not in the fetch log after a failed marking."""
		for log in self.error_logs():
			self.assertNotIn(TOKEN, log.error or "")
			self.assertNotIn(TOKEN, log.method or "")
		self.assertFalse(result.mentions(TOKEN))
		self.assertNotIn(TOKEN, frappe.get_doc("Kimai Fetch Log", store(result, self.company)).as_json())
