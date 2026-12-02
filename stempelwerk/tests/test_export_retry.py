"""A mark Kimai does not take leaves the Timesheet stored and its flag set, and the next fetch catches it up. Until
then the mark shows as pending on the Timesheet and in the fetch log of the run, with its counter and one detail per
entry. The token appears in neither the Error Log nor the fetch log."""

import frappe

from stempelwerk.kimai import fetch
from stempelwerk.kimai.client import ErrorCode
from stempelwerk.kimai.fetch_result import Outcome, Reason
from stempelwerk.tests.mark_case import MarkCase
from stempelwerk.timesheet_fields import EXPORT_PENDING, EXPORTED_AT

FETCH_LOG = "Kimai Fetch Log"


class ExportRetryTest(MarkCase):
	def logged_fetch(self):
		"""One run as the scheduler makes it, and the record it left in the fetch log."""
		# The lock of a run is released when its transaction ends, which in a test is the end of the test.
		frappe.cache.delete(fetch.lock_key())
		self.addCleanup(frappe.cache.delete, fetch.lock_key())
		name = fetch.fetch_and_log()
		self.assertIsNotNone(name)
		return frappe.get_doc(FETCH_LOG, name)

	def export_rows(self, log) -> list[tuple[int, str]]:
		return sorted(
			(row.entry_id, row.text.split(":")[0]) for row in log.details if row.reason == "Export mark"
		)

	def test_a_mark_that_fails_once_shows_as_pending_on_the_timesheet_and_in_the_fetch_log_until_the_next_fetch(
		self,
	):
		ids = [self.entry(), self.entry()]
		self.kimai.revoke("edit_export_other_timesheet")

		failed = self.logged_fetch()

		# The Timesheets stay, each one saying that its mark is pending, in a field a person sees on the form.
		for entry_id in ids:
			doc = self.timesheet(entry_id)
			self.assertEqual(doc.docstatus, 0)
			self.assertEqual((doc.get(EXPORT_PENDING), doc.get(EXPORTED_AT)), (1, None))
			self.assertFalse(self.exported(entry_id))
		for fieldname in (EXPORT_PENDING, EXPORTED_AT):
			self.assertFalse(frappe.get_meta("Timesheet").get_field(fieldname).hidden)
		# The fetch log of the run counts the pending marks. It names the entry Kimai refused with the reason, and
		# the rest, which the round did not ask about after that answer, in one row without an entry.
		self.assertEqual(failed.outcome, "Partial")
		self.assertEqual(
			(
				failed.timesheets_created,
				failed.entries_marked,
				failed.exports_pending,
				failed.exports_caught_up,
			),
			(2, 0, 2, 0),
		)
		self.assertEqual(
			sorted(self.export_rows(failed)), [(0, "permission_missing"), (ids[0], "permission_missing")]
		)
		self.assertIsNone(failed.error_code)
		for fieldname in ("exports_pending", "exports_caught_up"):
			self.assertFalse(frappe.get_meta(FETCH_LOG).get_field(fieldname).hidden)

		self.kimai.grant("edit_export_other_timesheet")
		settled = self.logged_fetch()

		# The next fetch caught both up: Kimai shows the marks, the Timesheets say when, and its log has nothing open.
		for entry_id in ids:
			doc = self.timesheet(entry_id)
			self.assertEqual(doc.get(EXPORT_PENDING), 0)
			self.assertIsNotNone(doc.get(EXPORTED_AT))
			self.assertTrue(self.exported(entry_id))
		self.assertEqual(settled.outcome, "Success")
		self.assertEqual((settled.exports_pending, settled.exports_caught_up), (0, 2))
		self.assertEqual(self.export_rows(settled), [])
		self.assertEqual(self.kimai_timesheets(), 2)

	def fetch_catches_up(self, ids: list[int], caught_up: int):
		result = self.run_fetch()
		self.assert_caught_up(result, caught_up, 0)
		for entry_id in ids:
			self.assertEqual(self.pending(entry_id), 0)
		return result

	def test_the_next_fetch_marks_what_is_pending_and_says_when(self):
		ids = self.stored_pending()

		result = self.fetch_catches_up(ids, 2)

		for entry_id in ids:
			self.assertTrue(self.exported(entry_id))
			self.assertEqual((self.reads(entry_id), self.toggles(entry_id)), (1, 1))
			self.assertIsNotNone(self.exported_at(entry_id))
		self.assertEqual(result.outcome, Outcome.SUCCESS)

	def test_an_unreachable_kimai_leaves_everything_pending_and_the_next_fetch_catches_up(self):
		ids = self.stored_pending()
		self.kimai.fail_next(ErrorCode.UNREACHABLE)

		failed = self.run_fetch()

		# The round stops at the unreachable Kimai: one request, the second entry is not waited for.
		self.assertEqual(len(self.entry_requests()), 1)
		self.assertEqual((failed.counters.export_caught_up, failed.counters.export_pending), (0, 2))
		for entry_id in ids:
			self.assertFalse(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 1)
			self.assertIsNone(self.exported_at(entry_id))
			self.assertTrue(self.has_timesheet(entry_id))
		self.assert_token_nowhere(failed)

		self.fetch_catches_up(ids, 2)
		for entry_id in ids:
			self.assertTrue(self.exported(entry_id))

	def test_a_revoked_permission_leaves_every_entry_pending_until_it_is_granted_again(self):
		ids = self.stored_pending()
		self.kimai.revoke("edit_export_other_timesheet")

		still = self.run_fetch()

		# A 403 is about the token's role far more often than about one entry, so the round stops at the first one
		# instead of asking twice about every entry on every run (test_export_round_ends).
		self.assertEqual((self.reads(ids[0]), self.toggles(ids[0])), (1, 1))
		self.assertEqual((self.reads(ids[1]), self.toggles(ids[1])), (0, 0))
		for entry_id in ids:
			self.assertFalse(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 1)
		self.assertEqual((still.counters.export_caught_up, still.counters.export_pending), (0, 2))
		self.assertEqual(still.outcome, Outcome.PARTIAL)
		exports = [detail for detail in still.details if detail.reason is Reason.EXPORT]
		self.assertEqual([detail.entry_id for detail in exports], [ids[0], None])
		self.assertTrue(all(detail.text.startswith("permission_missing: ") for detail in exports))
		self.assert_token_nowhere(still)

		self.kimai.grant("edit_export_other_timesheet")
		self.fetch_catches_up(ids, 2)
		for entry_id in ids:
			self.assertTrue(self.exported(entry_id))

	def test_a_mark_toggled_at_the_same_moment_stays_pending_and_is_caught_up(self):
		first, second = self.stored_pending()
		self.kimai.race_next_toggle()

		raced = self.run_fetch()

		self.assertEqual((self.pending(first), self.pending(second)), (1, 0))
		self.assertFalse(self.exported(first))
		self.assertTrue(self.exported(second))
		self.assertEqual((raced.counters.export_caught_up, raced.counters.export_pending), (1, 1))

		self.fetch_catches_up([first, second], 1)
		self.assertTrue(self.exported(first))

	def test_an_entry_deleted_in_kimai_is_reported_and_not_pending_forever(self):
		first, second = self.stored_pending()
		gone = self.name_of(first)
		del self.kimai.entries[first]

		result = self.run_fetch()

		# Nothing is left to mark: the flag goes without a time of a mark, and the entry is named once.
		[detail] = [detail for detail in result.details if detail.reason is Reason.EXPORT]
		self.assertEqual(detail.entry_id, first)
		self.assertTrue(detail.text.startswith("entry_gone: "))
		self.assertEqual((result.counters.export_caught_up, result.counters.export_pending), (2, 0))
		self.assertTrue(self.exported(second))
		self.assertEqual(self.pending(second), 0)
		# The entry left Kimai's open set, so the same run removes its draft.
		self.assertFalse(frappe.db.exists("Timesheet", gone))
		self.assertEqual(result.counters.removed, 1)
