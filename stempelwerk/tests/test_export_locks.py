"""Kimai is asked without a row lock held: the pending Timesheets are read plainly, each entry is read once more under
its cache lock, and only after Kimai answered is its flag written and the transaction ended. A Timesheet row that
cannot be had in time leaves the flag set, and the next round finds the mark in place. An entry another round holds,
or whose lock cannot be asked for, is left pending without a request."""

from contextlib import contextmanager
from unittest.mock import patch

import frappe

from stempelwerk.kimai import export, site
from stempelwerk.kimai.client import KimaiClient
from stempelwerk.stempelwerk.doctype.kimai_fetch_log.kimai_fetch_log import store
from stempelwerk.tests.mark_case import MarkCase
from stempelwerk.timesheet_fields import EXPORT_PENDING, EXPORTED_AT


def normalised(query) -> str:
	return " ".join(str(query).lower().split())


def writes_timesheet(text: str) -> bool:
	return text.startswith("update `tabtimesheet`")


class ExportLockTest(MarkCase):
	def test_no_row_is_locked_or_written_before_kimai_is_asked_and_each_write_follows_its_own_request(self):
		ids = self.stored_pending()
		events = []
		sql = frappe.db.sql
		original = KimaiClient.set_exported

		def recording_sql(query, *args, **kwargs):
			text = normalised(query)
			if "for update" in text:
				events.append("lock")
			elif writes_timesheet(text):
				events.append("write")
			return sql(query, *args, **kwargs)

		def set_exported(client, entry_id, exported, **options):
			events.append("kimai")
			return original(client, entry_id, exported, **options)

		with (
			patch.object(frappe.db, "sql", side_effect=recording_sql),
			patch.object(KimaiClient, "set_exported", autospec=True, side_effect=set_exported),
		):
			attempts = export.catch_up(site.client(self.company), self.company)

		self.assertEqual([attempt.code for attempt in attempts], ["done", "done"])
		# One write after each request, none before the first and no locking read at all: nothing is held while
		# Kimai answers.
		self.assertEqual(events, ["kimai", "write", "kimai", "write"])
		for entry_id in ids:
			self.assertEqual(self.pending(entry_id), 0)
			self.assertIsNotNone(self.exported_at(entry_id))

	def test_the_entry_is_always_asked_to_be_exported(self):
		ids = self.stored_pending()
		asked = []
		original = KimaiClient.set_exported

		def set_exported(client, entry_id, exported, **options):
			asked.append((entry_id, exported))
			return original(client, entry_id, exported, **options)

		with patch.object(KimaiClient, "set_exported", autospec=True, side_effect=set_exported):
			export.catch_up(site.client(self.company), self.company)

		self.assertEqual(asked, [(entry_id, True) for entry_id in ids])

	@contextmanager
	def first_flag_write_fails(self, error):
		"""Let the first write of a flag after a request to Kimai fail with `error`, as it does when another
		transaction holds the Timesheet row. Yields the entries Kimai was asked about."""
		sql = frappe.db.sql
		original = KimaiClient.set_exported
		state = {"armed": False, "failed": False}
		asked = []

		def failing_sql(query, *args, **kwargs):
			if state["armed"] and not state["failed"] and writes_timesheet(normalised(query)):
				state["failed"] = True
				raise error
			return sql(query, *args, **kwargs)

		def set_exported(client, entry_id, exported, **options):
			result = original(client, entry_id, exported, **options)
			asked.append(entry_id)
			state["armed"] = True
			return result

		with (
			patch.object(frappe.db, "sql", side_effect=failing_sql),
			patch.object(KimaiClient, "set_exported", autospec=True, side_effect=set_exported),
		):
			yield asked

	def test_a_timesheet_row_that_cannot_be_had_in_time_keeps_its_flag_and_the_next_round_finds_the_mark(
		self,
	):
		ids = self.stored_pending()

		with self.first_flag_write_fails(frappe.QueryTimeoutError("lock wait timeout")) as asked:
			attempts = export.catch_up(site.client(self.company), self.company)

		self.assertEqual(
			[(attempt.settled, attempt.code) for attempt in attempts], [(False, "locked"), (True, "done")]
		)
		left = asked[0]
		# Kimai took the mark; only the flag waits for the next round.
		for entry_id in ids:
			self.assertTrue(self.exported(entry_id))
		self.assertEqual(self.pending(left), 1)
		self.assertIsNone(self.exported_at(left))
		self.assertEqual(self.error_logs(), [])

		self.kimai.requests.clear()
		(again,) = export.catch_up(site.client(self.company), self.company)

		self.assertEqual((again.target.entry_id, again.code), (left, "already"))
		self.assertEqual((self.reads(left), self.toggles(left)), (1, 0))
		self.assertEqual(self.pending(left), 0)
		self.assertIsNotNone(self.exported_at(left))

	def test_a_row_changed_since_the_read_of_the_round_also_leaves_the_flag_set(self):
		# With snapshot isolation (innodb_snapshot_isolation, on by default since MariaDB 11.6), a write to a row
		# changed after the transaction's first read fails, and Frappe raises it as a deadlock.
		self.stored_pending()

		with self.first_flag_write_fails(frappe.QueryDeadlockError("record has changed since last read")):
			attempts = export.catch_up(site.client(self.company), self.company)

		self.assertEqual([attempt.code for attempt in attempts], ["locked", "done"])

	def test_a_fetch_whose_flag_write_times_out_on_one_entry_settles_the_others_and_ends_cleanly(self):
		ids = self.stored_pending()

		with self.first_flag_write_fails(frappe.QueryTimeoutError("lock wait timeout")):
			result = self.run_fetch()

		self.assert_caught_up(result, 1, 1)
		self.assertIn("locked", [detail.text.split(":")[0] for detail in result.details])
		self.assertEqual(sorted(self.pending(entry_id) for entry_id in ids), [0, 1])
		# A Timesheet whose entry Kimai shows as exported is kept, whether its flag was written or not.
		for entry_id in ids:
			self.assertTrue(self.has_timesheet(entry_id))
		self.assert_caught_up(self.run_fetch(), 1, 0)

	def test_an_entry_settled_by_another_round_after_this_one_read_its_targets_is_not_asked_about(self):
		# This round reads both entries as pending. While Kimai answers about the first, another round marks the
		# second and clears its flag, as it can once it holds that entry's cache lock.
		_first, second = self.stored_pending()
		original = KimaiClient.set_exported
		settled = []

		def set_exported(client, entry_id, exported, **options):
			result = original(client, entry_id, exported, **options)
			if not settled:
				settled.append(second)
				self.kimai.entry(second).exported = True
				frappe.db.set_value(
					"Timesheet",
					self.name_of(second),
					{EXPORT_PENDING: 0, EXPORTED_AT: frappe.utils.now_datetime()},
					update_modified=False,
				)
			return result

		with patch.object(KimaiClient, "set_exported", autospec=True, side_effect=set_exported):
			attempts = export.catch_up(site.client(self.company), self.company)

		self.assertEqual([attempt.code for attempt in attempts], ["done", "already"])
		self.assertEqual((self.reads(second), self.toggles(second)), (0, 0))
		self.assertTrue(self.exported(second))
		self.assertEqual(self.pending(second), 0)

	def test_an_entry_whose_lock_cannot_be_asked_for_is_left_pending_without_a_request(self):
		ids = self.stored_pending()

		class Unreachable:
			def acquire(self):
				raise ConnectionError("the cache cannot be reached")

			def release(self):
				raise AssertionError("a lock never acquired is never released")

		with patch.object(frappe.cache, "lock", return_value=Unreachable()):
			attempts = export.catch_up(site.client(self.company), self.company)

		self.assertEqual(
			[(attempt.settled, attempt.code) for attempt in attempts], [(False, "lock_unavailable")] * 2
		)
		for entry_id in ids:
			self.assertEqual((self.reads(entry_id), self.toggles(entry_id)), (0, 0))
			self.assertEqual(self.pending(entry_id), 1)

		self.assert_caught_up(self.run_fetch(), 2, 0)

	def test_an_entry_another_round_is_settling_is_left_pending_without_a_request(self):
		first, second = self.stored_pending()
		lock = frappe.cache.lock(export.entry_lock_key(self.name_of(first)), timeout=60, blocking=False)
		self.assertTrue(lock.acquire())
		try:
			result = self.run_fetch()
		finally:
			lock.release()

		self.assertEqual((self.reads(first), self.toggles(first)), (0, 0))
		self.assertEqual((self.pending(first), self.pending(second)), (1, 0))
		self.assert_caught_up(result, 1, 1)
		self.assertIn("busy", [detail.text.split(":")[0] for detail in result.details])

		self.assert_caught_up(self.run_fetch(), 1, 0)
		self.assertEqual(self.pending(first), 0)
		self.assertTrue(self.exported(first))

	def test_the_fetch_settles_pending_entries_and_its_log_counts_them(self):
		ids = self.stored_pending()

		result = self.run_fetch()

		record = frappe.get_doc("Kimai Fetch Log", store(result, self.company))
		self.assertEqual((record.exports_caught_up, record.exports_pending), (2, 0))
		for entry_id in ids:
			self.assertTrue(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 0)
