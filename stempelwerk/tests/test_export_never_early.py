"""No Kimai entry is marked as exported without its Timesheet being stored: an entry ERPNext refused, an entry that
could not be read and the entries of a run that was rolled back stay unmarked in the fake Kimai. The mark is asked for
only after the stored Timesheets are committed and only for a Timesheet whose flag is pending, and a failure while
marking leaves the stored Timesheets alone."""

from datetime import datetime, timedelta
from unittest.mock import patch

import frappe

from stempelwerk.kimai import export, fetch
from stempelwerk.kimai.client import KimaiClient
from stempelwerk.kimai.fetch_result import Outcome, Reason
from stempelwerk.tests.mark_case import MarkCase
from stempelwerk.timesheet_fields import EXPORT_PENDING, KIMAI_ID


class ExportNeverEarlyTest(MarkCase):
	def marked_without_timesheet(self) -> list[int]:
		"""The entries the fake Kimai shows as exported that have no Timesheet on the site."""
		return [
			entry_id
			for entry_id, entry in sorted(self.kimai.entries.items())
			if entry.exported and not self.has_timesheet(entry_id)
		]

	def marked_entries(self) -> list[int]:
		return [entry_id for entry_id, entry in sorted(self.kimai.entries.items()) if entry.exported]

	def test_an_entry_erpnext_refused_stays_unmarked(self):
		begin = datetime(2026, 11, 4, 9, 0)
		kept = self.entry(begin=begin)
		# The same person at the same time: ERPNext refuses the second Timesheet as an overlap.
		refused = self.entry(begin=begin + timedelta(minutes=30))

		result = self.run_fetch()

		self.assertEqual((result.counters.created, result.counters.not_saved), (1, 1))
		self.assertFalse(self.has_timesheet(refused))
		self.assertFalse(self.exported(refused))
		self.assertEqual((self.reads(refused), self.toggles(refused)), (0, 0))
		self.assertTrue(self.exported(kept))
		self.assertEqual(self.marked_without_timesheet(), [])

	def test_an_entry_that_cannot_be_read_stays_unmarked(self):
		kept = self.entry()
		unreadable = self.entry()
		# A description that is no string makes the entry unreadable for the parser.
		self.kimai.update_entry(unreadable, description=12345)

		result = self.run_fetch()

		self.assertEqual((result.counters.created, result.counters.refused), (1, 1))
		self.assertFalse(self.has_timesheet(unreadable))
		self.assertFalse(self.exported(unreadable))
		self.assertEqual((self.reads(unreadable), self.toggles(unreadable)), (0, 0))
		self.assertTrue(self.exported(kept))
		self.assertEqual(self.marked_without_timesheet(), [])

	def test_the_entries_of_a_run_that_is_rolled_back_stay_unmarked(self):
		ids = [self.entry(), self.entry()]

		# Every Timesheet is written, then something no rule foresaw stops the run before its commit.
		with patch.object(fetch._Writer, "remove_vanished", side_effect=RuntimeError("invented failure")):
			result = self.run_fetch()

		self.assertEqual(result.error_code, "unexpected_error")
		self.assertEqual(frappe.db.count("Timesheet", {KIMAI_ID: ["in", [str(i) for i in ids]]}), 0)
		self.assertEqual(self.marked_entries(), [])
		self.assertEqual(self.entry_requests(), [])

	def test_a_commit_that_fails_leaves_every_entry_unmarked(self):
		ids = [self.entry(), self.entry()]

		with patch.object(fetch, "_commit_stored", side_effect=RuntimeError("invented failure")):
			result = self.run_fetch()

		self.assertEqual(result.error_code, "unexpected_error")
		self.assertEqual(frappe.db.count("Timesheet", {KIMAI_ID: ["in", [str(i) for i in ids]]}), 0)
		self.assertEqual(self.marked_entries(), [])
		self.assertEqual(self.entry_requests(), [])

	def test_kimai_is_asked_only_after_the_flagged_timesheets_are_committed(self):
		ids = [self.entry(), self.entry()]
		seen = []

		def at_commit():
			# What the site and Kimai hold at the moment the run commits.
			seen.append(
				(
					[self.pending(entry_id) for entry_id in ids],
					self.marked_entries(),
					list(self.entry_requests()),
				)
			)

		with patch.object(fetch, "_commit_stored", side_effect=at_commit):
			self.run_fetch()

		self.assertEqual(seen, [([1, 1], [], [])])
		self.assertEqual(self.marked_entries(), ids)

	def test_a_timesheet_whose_flag_is_not_pending_after_the_commit_is_not_marked(self):
		first, second = self.entry(), self.entry()

		def at_commit():
			frappe.db.set_value("Timesheet", self.name_of(second), EXPORT_PENDING, 0, update_modified=False)

		with patch.object(fetch, "_commit_stored", side_effect=at_commit):
			result = self.run_fetch()

		# The flag is the only way to a mark: no flag, no request.
		self.assertEqual((self.reads(second), self.toggles(second)), (0, 0))
		self.assertFalse(self.exported(second))
		self.assertTrue(self.exported(first))
		self.assertEqual(result.counters.marked, 1)

	def test_an_unforeseen_error_at_one_mark_keeps_every_stored_timesheet(self):
		first, second, third = self.entry(), self.entry(), self.entry()
		real = KimaiClient.set_exported

		def failing(client, entry_id, exported, **options):
			if entry_id == second:
				raise RuntimeError("invented failure")
			return real(client, entry_id, exported, **options)

		with patch.object(KimaiClient, "set_exported", failing):
			result = self.run_fetch()

		# The Timesheets were committed before the first mark, so nothing of them is undone or called lost.
		self.assertEqual(self.marked_without_timesheet(), [])
		for entry_id in (first, second, third):
			self.assertTrue(self.has_timesheet(entry_id))
		self.assertIsNone(result.error_code)
		self.assertEqual(result.outcome, Outcome.PARTIAL)
		self.assertEqual((result.counters.created, result.counters.marked), (3, 2))
		self.assertEqual(result.counters.export_pending, 1)
		self.assertEqual(
			[self.exported(entry_id) for entry_id in (first, second, third)], [True, False, True]
		)
		self.assertEqual([self.pending(entry_id) for entry_id in (first, second, third)], [0, 1, 0])
		self.assertIsNone(self.exported_at(second))
		[detail] = [detail for detail in result.details if detail.reason is Reason.EXPORT]
		self.assertEqual(detail.entry_id, second)
		self.assertTrue(detail.text.startswith("unexpected_error: "))
		self.assertEqual(len(self.error_logs()), 1)
		self.assert_token_nowhere(result)

		caught_up = self.run_fetch()

		self.assert_caught_up(caught_up, 1, 0)
		self.assertTrue(self.exported(second))
		self.assertEqual(self.pending(second), 0)

	def test_a_marking_that_fails_as_a_whole_keeps_every_stored_timesheet(self):
		ids = [self.entry(), self.entry()]
		real = export.settle

		def failing(names, client, company, **options):
			if names:
				raise RuntimeError("invented failure")
			return real(names, client, company, **options)

		with patch.object(export, "settle", failing):
			result = self.run_fetch()

		self.assertEqual(self.marked_without_timesheet(), [])
		self.assertIsNone(result.error_code)
		self.assertEqual((result.counters.created, result.counters.marked), (2, 0))
		self.assertEqual(result.counters.export_pending, 2)
		for entry_id in ids:
			self.assertTrue(self.has_timesheet(entry_id))
			self.assertEqual(self.pending(entry_id), 1)
			self.assertFalse(self.exported(entry_id))
		exports = [detail for detail in result.details if detail.reason is Reason.EXPORT]
		self.assertEqual([detail.entry_id for detail in exports], ids)
		self.assertTrue(all(detail.text.startswith("unexpected_error: ") for detail in exports))
		self.assert_token_nowhere(result)

		caught_up = self.run_fetch()

		self.assert_caught_up(caught_up, 2, 0)
		for entry_id in ids:
			self.assertTrue(self.exported(entry_id))
