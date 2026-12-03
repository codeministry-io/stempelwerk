"""After a fetch, every Kimai entry whose Timesheet is stored is marked as exported in Kimai, whether its mapping is
complete or not. The Timesheet says when Kimai took the mark, nothing is left pending, and the result of the run
counts the marks."""

import frappe

from stempelwerk.kimai.fetch_result import Outcome
from stempelwerk.tests.fetch_case import FetchCase
from stempelwerk.timesheet_fields import EXPORT_PENDING, STATE, State

# The field that holds when Kimai took the mark.
EXPORTED_AT = "stempelwerk_exported_at"


class ExportAfterImportTest(FetchCase):
	def stored_entries(self) -> list[int]:
		"""The ids of the fake Kimai's entries that have a Timesheet on the site."""
		return [entry_id for entry_id in sorted(self.kimai.entries) if self.has_timesheet(entry_id)]

	def unmarked(self) -> list[int]:
		return [entry_id for entry_id in self.stored_entries() if not self.kimai.entry(entry_id).exported]

	def toggles(self, entry_id: int) -> int:
		return sum(
			request.method == "PATCH" and request.path == f"/api/timesheets/{entry_id}/export"
			for request in self.kimai.requests
		)

	def unmapped_entry(self) -> int:
		"""An entry of a Kimai project no mapping row knows."""
		return self.entry(project=self.kimai.add_project("Invented Unknown", customer=self.kimai_customer))

	def test_every_entry_with_a_stored_timesheet_is_marked_in_kimai_mapped_or_not(self):
		mapped = [self.entry(), self.entry()]
		unmapped = self.unmapped_entry()

		result = self.run_fetch()

		self.assertIsNone(result.error_code)
		self.assertEqual(self.stored_entries(), [*mapped, unmapped])
		self.assertEqual(self.timesheet(mapped[0]).get(STATE), State.MAPPED)
		self.assertEqual(self.timesheet(unmapped).get(STATE), State.UNMAPPED)
		self.assertEqual(self.unmarked(), [])

	def test_each_entry_is_toggled_once(self):
		ids = [self.entry(), self.unmapped_entry()]

		self.run_fetch()

		self.assertEqual([self.toggles(entry_id) for entry_id in ids], [1, 1])

	def test_the_timesheet_says_when_kimai_took_the_mark_and_nothing_is_left_pending(self):
		ids = [self.entry(), self.unmapped_entry()]
		before = frappe.utils.now_datetime().replace(microsecond=0)

		self.run_fetch()

		for entry_id in ids:
			doc = self.timesheet(entry_id)
			self.assertEqual(doc.docstatus, 0)
			self.assertEqual(doc.get(EXPORT_PENDING), 0)
			self.assertIsNotNone(doc.get(EXPORTED_AT), f"entry {entry_id} carries no time of its mark")
			self.assertGreaterEqual(frappe.utils.get_datetime(doc.get(EXPORTED_AT)), before)

	def test_the_result_counts_the_marks_and_the_run_is_a_success(self):
		self.entry()
		self.entry()
		self.unmapped_entry()

		result = self.run_fetch()

		self.assertEqual(result.counters.created, 3)
		self.assertEqual(result.counters.marked, 3)
		self.assertEqual(result.counters.export_pending, 0)
		self.assertEqual(result.outcome, Outcome.SUCCESS)

	def test_an_entry_kimai_does_not_list_as_open_is_left_alone(self):
		running = self.kimai.add_entry(
			user=self.kimai_user, project=self.kimai_project, activity=self.kimai_activity, running=True
		)
		stored = self.entry()

		self.run_fetch()

		self.assertFalse(self.has_timesheet(running))
		self.assertFalse(self.kimai.entry(running).exported)
		self.assertEqual(self.toggles(running), 0)
		self.assertTrue(self.kimai.entry(stored).exported)
