"""Kimai is asked without a row lock held: the pending Timesheets are read plainly, each entry is asked, and only
then a short locking read re-checks the invoices just before the pending flag is cleared. An invoice submitted or
cancelled between the request and that re-check leaves the flag set, and the next round settles the entry."""

from contextlib import contextmanager
from unittest.mock import patch

import frappe

from stempelwerk.billing import export
from stempelwerk.kimai import site
from stempelwerk.kimai.client import ErrorCode, KimaiClient
from stempelwerk.stempelwerk.doctype.kimai_fetch_log.kimai_fetch_log import store
from stempelwerk.tests.export_case import ExportCase


class ExportLockTest(ExportCase):
	@contextmanager
	def after_first_request(self, action):
		"""Run `action` once, right after the first request about an entry has gone through. The job its submit or
		cancel queues is held back meanwhile, as a worker would run it only after that transaction is committed."""
		original = KimaiClient.set_exported
		ran = []

		def set_exported(client, entry_id, exported):
			result = original(client, entry_id, exported)
			if not ran:
				ran.append(entry_id)
				with patch.object(export, "job", autospec=True):
					action()
			return result

		with patch.object(KimaiClient, "set_exported", autospec=True, side_effect=set_exported):
			yield

	def pending_after_a_failed_submit(self):
		invoice = self.draft()
		self.kimai.fail_next(ErrorCode.UNREACHABLE)
		invoice.submit()
		for entry_id in self.billed_entries:
			self.assertEqual(self.pending(entry_id), 1)
		self.published.reset_mock()
		self.kimai.requests.clear()
		return invoice

	def assert_counted(self, result, caught_up: int, pending: int):
		self.assertIsNone(result.error_code)
		self.assertEqual(
			(result.counters.export_caught_up, result.counters.export_pending), (caught_up, pending)
		)

	def test_an_invoice_cancelled_between_the_request_and_the_flag_leaves_it_set_and_the_next_round_releases(
		self,
	):
		invoice = self.pending_after_a_failed_submit()

		with self.after_first_request(invoice.cancel):
			first = self.run_fetch()

		self.assertEqual(invoice.docstatus, 2)
		# Kimai took the mark derived before the cancel; the flags stay, so that it is taken back.
		for entry_id in self.billed_entries:
			self.assertTrue(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 1)
		self.assert_counted(first, 0, 2)

		second = self.run_fetch()

		self.assert_counted(second, 2, 0)
		for entry_id in self.billed_entries:
			self.assertFalse(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 0)
		self.assert_token_nowhere(second)

	def test_an_invoice_submitted_between_the_request_and_the_flag_leaves_it_set_and_the_next_round_marks(
		self,
	):
		invoice = self.submitted()
		self.kimai.fail_next(ErrorCode.TIMEOUT)
		invoice.cancel()
		again = self.draft()
		self.kimai.requests.clear()

		with self.after_first_request(again.submit):
			first = self.run_fetch()

		self.assertEqual(again.docstatus, 1)
		for entry_id in self.billed_entries:
			self.assertFalse(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 1)
		self.assert_counted(first, 0, 2)

		second = self.run_fetch()

		self.assert_counted(second, 2, 0)
		for entry_id in self.billed_entries:
			self.assertTrue(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 0)

	def test_no_row_is_locked_before_kimai_is_asked_and_each_lock_follows_its_own_request(self):
		self.pending_after_a_failed_submit()
		events = []
		sql = frappe.db.sql
		original = KimaiClient.set_exported

		def recording_sql(query, *args, **kwargs):
			events.append(("lock" if "for update" in str(query).lower() else "sql", None))
			return sql(query, *args, **kwargs)

		def set_exported(client, entry_id, exported):
			events.append(("kimai", entry_id))
			return original(client, entry_id, exported)

		client = site.client()
		with (
			patch.object(frappe.db, "sql", side_effect=recording_sql),
			patch.object(KimaiClient, "set_exported", autospec=True, side_effect=set_exported),
		):
			attempts = export.catch_up(client)

		self.assertEqual([attempt.settled for attempt in attempts], [True, True])
		order = [kind for kind, _entry in events if kind != "sql"]
		# A short locking read after each request, none before the first: no lock is held while Kimai answers.
		self.assertEqual(order[0], "kimai")
		self.assertEqual(order.count("kimai"), 2)
		second = order.index("kimai", 1)
		self.assertIn("lock", order[1:second])
		self.assertIn("lock", order[second + 1 :])
		for entry_id in self.billed_entries:
			self.assertEqual(self.pending(entry_id), 0)

	def test_an_entry_another_round_is_settling_is_left_pending_without_a_request(self):
		self.pending_after_a_failed_submit()
		lock = frappe.cache.lock(export.entry_lock_key(self.name_of(self.a1)), timeout=60, blocking=False)
		self.assertTrue(lock.acquire())
		try:
			result = self.run_fetch()
		finally:
			lock.release()

		self.assertEqual((self.reads(self.a1), self.toggles(self.a1)), (0, 0))
		self.assertEqual((self.pending(self.a1), self.pending(self.a2)), (1, 0))
		self.assert_counted(result, 1, 1)
		self.assertIn("busy", [detail.text.split(":")[0] for detail in result.details])

		self.assert_counted(self.run_fetch(), 1, 0)
		self.assertEqual(self.pending(self.a1), 0)
		self.assertTrue(self.exported(self.a1))

	def test_the_fetch_settles_pending_entries_and_its_log_counts_them(self):
		self.pending_after_a_failed_submit()

		result = self.run_fetch()

		record = frappe.get_doc("Kimai Fetch Log", store(result))
		self.assertEqual((record.exports_caught_up, record.exports_pending), (2, 0))
		for entry_id in self.billed_entries:
			self.assertTrue(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 0)
