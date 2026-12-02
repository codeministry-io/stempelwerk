"""ISC-31: a marking that fails in Kimai does not stop the submit, stays visible as pending on the Timesheet and is
caught up by the next fetch. ISC-7: the token appears in none of the notice, the Error Log and the fetch log."""

import frappe

from stempelwerk.kimai.client import ErrorCode
from stempelwerk.kimai.fetch_result import Reason
from stempelwerk.tests.export_case import ExportCase


class ExportRetryTest(ExportCase):
	def assert_pending_after_submit(self, *entry_ids: int):
		for entry_id in entry_ids:
			self.assertEqual(self.pending(entry_id), 1)
		(notice,) = self.notices()
		self.assertEqual(notice["indicator"], "orange")
		self.assertIn(str(len(entry_ids)), notice["message"])
		self.assertEqual(self.notice_users(), ["Administrator"])
		self.assert_export_logged()

	def fetch_catches_up(self, caught_up: int):
		result = self.run_fetch()
		self.assertIsNone(result.error_code)
		self.assertEqual((result.counters.export_caught_up, result.counters.export_pending), (caught_up, 0))
		for entry_id in self.billed_entries:
			self.assertEqual(self.pending(entry_id), 0)
		return result

	def test_an_unreachable_kimai_does_not_stop_the_submit_and_the_next_fetch_catches_up(self):
		invoice = self.draft()
		self.kimai.requests.clear()
		self.kimai.fail_next(ErrorCode.UNREACHABLE)

		invoice.submit()

		self.assertEqual(invoice.docstatus, 1)
		# The round stops at the unreachable Kimai: one request, the second entry is not waited for.
		self.assertEqual(len(self.entry_requests()), 1)
		for entry_id in self.billed_entries:
			self.assertFalse(self.exported(entry_id))
		self.assert_pending_after_submit(*self.billed_entries)

		result = self.fetch_catches_up(2)
		for entry_id in self.billed_entries:
			self.assertTrue(self.exported(entry_id))
		self.assert_token_nowhere(result)

	def test_a_revoked_permission_leaves_every_entry_pending_until_it_is_granted_again(self):
		invoice = self.draft()
		self.kimai.revoke("edit_export_other_timesheet")
		self.kimai.requests.clear()

		invoice.submit()

		self.assertEqual(invoice.docstatus, 1)
		# A 403 concerns the entry, not the connection, so every entry is tried.
		for entry_id in self.billed_entries:
			self.assertEqual((self.reads(entry_id), self.toggles(entry_id)), (1, 1))
			self.assertFalse(self.exported(entry_id))
		self.assert_pending_after_submit(*self.billed_entries)

		still = self.run_fetch()
		self.assertEqual((still.counters.export_caught_up, still.counters.export_pending), (0, 2))
		exports = [detail for detail in still.details if detail.reason is Reason.EXPORT]
		self.assertEqual(sorted(detail.entry_id for detail in exports), sorted(self.billed_entries))
		self.assertTrue(all(detail.text.startswith("permission_missing: ") for detail in exports))
		self.assert_token_nowhere(still)

		self.kimai.grant("edit_export_other_timesheet")
		self.fetch_catches_up(2)
		for entry_id in self.billed_entries:
			self.assertTrue(self.exported(entry_id))

	def test_a_mark_toggled_at_the_same_moment_stays_pending_and_is_caught_up(self):
		invoice = self.draft()
		self.kimai.race_next_toggle()

		invoice.submit()

		self.assertEqual(invoice.docstatus, 1)
		self.assertEqual((self.pending(self.a1), self.pending(self.a2)), (1, 0))
		self.assertFalse(self.exported(self.a1))
		self.assertTrue(self.exported(self.a2))
		self.assert_pending_after_submit(self.a1)

		self.fetch_catches_up(1)
		self.assertTrue(self.exported(self.a1))
		self.assert_token_nowhere()

	def test_an_entry_deleted_in_kimai_is_reported_and_not_pending_forever(self):
		invoice = self.draft()
		del self.kimai.entries[self.a1]

		invoice.submit()

		self.assertEqual(invoice.docstatus, 1)
		self.assertEqual((self.pending(self.a1), self.pending(self.a2)), (0, 0))
		self.assertTrue(self.exported(self.a2))
		(notice,) = self.notices()
		self.assertEqual(notice["indicator"], "orange")
		self.assertIn("1", notice["message"])

		result = self.run_fetch()
		self.assertEqual((result.counters.export_caught_up, result.counters.export_pending), (0, 0))

	def test_switched_off_settings_leave_everything_pending_without_a_request(self):
		invoice = self.draft()
		self.settings(enabled=0)
		self.kimai.requests.clear()

		invoice.submit()

		self.assertEqual(invoice.docstatus, 1)
		self.assertEqual(self.kimai.requests, [])
		self.assert_pending_after_submit(*self.billed_entries)

		self.settings(enabled=1)
		self.fetch_catches_up(2)
		for entry_id in self.billed_entries:
			self.assertTrue(self.exported(entry_id))

	def test_incomplete_settings_leave_everything_pending_and_nothing_raises(self):
		invoice = self.draft()
		# Written past the form's validation, as a half-edited record would be found.
		frappe.db.set_single_value("Stempelwerk Settings", "kimai_url", "")
		self.kimai.requests.clear()

		invoice.submit()

		self.assertEqual(invoice.docstatus, 1)
		self.assertEqual(self.kimai.requests, [])
		self.assert_pending_after_submit(*self.billed_entries)

	def test_a_failed_release_stays_pending_and_the_next_fetch_releases(self):
		# The same flag after a cancel means "release": the state is derived from the cancelled invoice.
		invoice = self.submitted()
		self.published.reset_mock()
		self.kimai.fail_next(ErrorCode.TIMEOUT)

		invoice.cancel()

		self.assertEqual(invoice.docstatus, 2)
		for entry_id in self.billed_entries:
			self.assertTrue(self.exported(entry_id))
		self.assert_pending_after_submit(*self.billed_entries)

		result = self.fetch_catches_up(2)
		for entry_id in self.billed_entries:
			self.assertFalse(self.exported(entry_id))
		self.assert_token_nowhere(result)
		names = sorted(self.name_of(entry_id) for entry_id in self.billed_entries)
		self.assertEqual(self.billed(self.create()), names)

	def test_a_submit_whose_marking_failed_but_was_cancelled_before_the_fetch_releases_nothing(self):
		invoice = self.draft()
		self.kimai.fail_next(ErrorCode.UNREACHABLE)
		invoice.submit()
		self.kimai.fail_next(ErrorCode.UNREACHABLE)
		invoice.cancel()
		self.kimai.requests.clear()

		self.fetch_catches_up(2)

		for entry_id in self.billed_entries:
			self.assertFalse(self.exported(entry_id))
			self.assertEqual(self.toggles(entry_id), 0)
