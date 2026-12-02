"""An entry the app marked as exported has left Kimai's open set by the app's own doing: the fetches after the mark
find it missing and leave its Timesheet alone, a draft as well as a submitted one. Nothing is deleted, no stale reason
is written, and no run reports the entry. The fetch decides that from the Timesheet alone and never asks which
invoices list it."""

from unittest.mock import patch

import frappe

from stempelwerk.kimai.fetch_result import Outcome
from stempelwerk.mapping import site as mapping_site
from stempelwerk.tests.mark_case import MarkCase
from stempelwerk.timesheet_fields import KIMAI_ID, STALE


class ExportMarkedStaysTest(MarkCase):
	def timesheets(self) -> list[tuple]:
		"""Every Timesheet of a Kimai entry with what a later fetch must leave alone."""
		return frappe.get_all(
			"Timesheet",
			filters={KIMAI_ID: ["is", "set"]},
			fields=["name", "docstatus", "modified", KIMAI_ID],
			order_by="name",
			as_list=True,
		)

	def stale_reasons(self) -> int:
		return frappe.db.count("Timesheet", {KIMAI_ID: ["is", "set"], STALE: ["is", "set"]})

	def assert_two_quiet_fetches(self, before: list[tuple]):
		for _run in range(2):
			result = self.run_fetch()

			self.assertIsNone(result.error_code)
			self.assertEqual(self.timesheets(), before)
			self.assertEqual(self.stale_reasons(), 0)
			self.assertEqual((result.counters.removed, result.counters.not_saved), (0, 0))
			self.assertEqual(result.details, ())
			self.assertEqual(result.outcome, Outcome.SUCCESS)

	def marked_entries(self, count: int = 3) -> list[int]:
		ids = [self.entry() for _ in range(count)]
		result = self.run_fetch()
		self.assertEqual((result.counters.created, result.counters.marked), (count, count))
		for entry_id in ids:
			self.assertTrue(self.exported(entry_id))
			self.assertIsNotNone(self.exported_at(entry_id))
		return ids

	def test_two_fetches_after_the_mark_leave_the_drafts_and_write_no_stale_reason(self):
		self.marked_entries()
		before = self.timesheets()
		self.assertEqual(len(before), 3)

		self.assert_two_quiet_fetches(before)

	def test_two_fetches_after_the_mark_leave_a_submitted_timesheet_without_a_stale_reason(self):
		first, second, _third = self.marked_entries()
		self.timesheet(first).submit()
		self.timesheet(second).submit()
		before = self.timesheets()
		self.assertEqual(sorted(row[1] for row in before), [0, 1, 1])

		self.assert_two_quiet_fetches(before)

	def test_a_mark_caught_up_later_keeps_its_timesheets_as_well(self):
		ids = self.stored_pending()
		self.timesheet(ids[0]).submit()

		caught_up = self.run_fetch()

		self.assert_caught_up(caught_up, 2, 0)
		self.assertEqual((caught_up.counters.removed, caught_up.counters.not_saved), (0, 0))
		before = self.timesheets()
		self.assertEqual(len(before), 2)
		self.assert_two_quiet_fetches(before)

	def test_a_mark_kimai_holds_while_the_flag_is_still_pending_keeps_its_timesheet(self):
		# Kimai took the mark, but the site could not write that down: the entry is out of the open set, the flag set.
		ids = self.stored_pending()
		for entry_id in ids:
			self.kimai.update_entry(entry_id, exported=True)
		# The catch-up of the next run does not reach Kimai, its read of the open set does.
		self.kimai.fail_next()

		failed = self.run_fetch()

		self.assertIsNone(failed.error_code)
		self.assertEqual((failed.counters.export_pending, failed.counters.removed), (2, 0))
		self.assertEqual(len(self.timesheets()), 2)

		caught_up = self.run_fetch()

		self.assert_caught_up(caught_up, 2, 0)
		before = self.timesheets()
		self.assertEqual(len(before), 2)
		self.assert_two_quiet_fetches(before)

	def test_the_fetch_never_asks_which_invoices_list_a_timesheet(self):
		first, _second, _third = self.marked_entries()
		self.timesheet(first).submit()
		self.entry()

		with patch.object(
			mapping_site, "on_invoice", side_effect=AssertionError("asked for invoices")
		) as asked:
			result = self.run_fetch()

		asked.assert_not_called()
		self.assertIsNone(result.error_code)
		self.assertEqual(result.counters.created, 1)
