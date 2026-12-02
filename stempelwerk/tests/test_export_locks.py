"""Kimai is asked without a row lock held: the pending Timesheets are read plainly, each entry is read once more under
its cache lock and asked for the state its invoices ask for at that moment, and only then a short locking read
re-checks the invoices just before the pending flag is cleared. An invoice submitted or cancelled between the request
and that re-check leaves the flag set, and the next round settles the entry. A lock that cannot be had sets the flag
again by a write that never waits."""

from contextlib import contextmanager
from unittest.mock import patch

import frappe

from stempelwerk.billing import export
from stempelwerk.kimai import site
from stempelwerk.kimai.client import ErrorCode, KimaiClient
from stempelwerk.stempelwerk.doctype.kimai_fetch_log.kimai_fetch_log import store
from stempelwerk.tests.export_case import ExportCase
from stempelwerk.timesheet_fields import EXPORT_PENDING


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
			yield ran

	def other_than(self, entry_id: int) -> int:
		(other,) = [entry for entry in self.billed_entries if entry != entry_id]
		return other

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

		with self.after_first_request(invoice.cancel) as asked:
			first = self.run_fetch()

		self.assertEqual(invoice.docstatus, 2)
		(early,) = asked
		late = self.other_than(early)
		# The entry asked before the cancel took the mark derived before it; its flag stays, so that it is taken back.
		self.assertTrue(self.exported(early))
		self.assertEqual(self.pending(early), 1)
		# The entry reached after the cancel is asked for the state wanted then: released, and settled.
		self.assertFalse(self.exported(late))
		self.assertEqual(self.pending(late), 0)
		self.assert_counted(first, 1, 1)

		second = self.run_fetch()

		self.assert_counted(second, 1, 0)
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

		with self.after_first_request(again.submit) as asked:
			first = self.run_fetch()

		self.assertEqual(again.docstatus, 1)
		(early,) = asked
		late = self.other_than(early)
		self.assertFalse(self.exported(early))
		self.assertEqual(self.pending(early), 1)
		# Kimai kept the mark of the cancelled invoice for this entry; the round asks for the state wanted now.
		self.assertTrue(self.exported(late))
		self.assertEqual(self.pending(late), 0)
		self.assert_counted(first, 1, 1)

		second = self.run_fetch()

		self.assert_counted(second, 1, 0)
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

	def recorded_flag_writes(self, fail_on=None):
		"""Settle the pending entries with every statement recorded, and answer the attempts and, per entry, the
		statements from its request to the end of its flag write. `fail_on(query)` may raise in place of a statement."""
		events = []
		sql = frappe.db.sql
		original = KimaiClient.set_exported

		def recording_sql(query, *args, **kwargs):
			text = " ".join(str(query).lower().split())
			events.append(text)
			if fail_on is not None:
				fail_on(text)
			return sql(query, *args, **kwargs)

		def set_exported(client, entry_id, exported):
			events.append(f"kimai {entry_id}")
			return original(client, entry_id, exported)

		client = site.client()
		with (
			patch.object(frappe.db, "sql", side_effect=recording_sql),
			patch.object(KimaiClient, "set_exported", autospec=True, side_effect=set_exported),
		):
			attempts = export.catch_up(client)
		starts = [index for index, event in enumerate(events) if event.startswith("kimai ")]
		return attempts, [
			events[start:end] for start, end in zip(starts, [*starts[1:], len(events)], strict=True)
		]

	def test_the_timesheet_is_locked_before_the_invoices_that_list_it_and_those_are_never_waited_for(self):
		self.pending_after_a_failed_submit()

		attempts, per_entry = self.recorded_flag_writes()

		self.assertEqual([attempt.settled for attempt in attempts], [True, True])
		for recorded in per_entry:
			# The flag write ends the entry; what follows is the next entry's read before its request.
			(update,) = [
				index for index, text in enumerate(recorded) if text.startswith("update `tabtimesheet`")
			]
			statements = recorded[: update + 1]
			locks = [index for index, text in enumerate(statements) if "for update" in text]
			self.assertEqual(len(locks), 2, statements)
			timesheet, invoices = (statements[index] for index in locks)
			# The one Timesheet row first, as create_draft and exclude/include take it, waiting if need be.
			self.assertIn("from `tabtimesheet`", timesheet)
			self.assertNotIn("nowait", timesheet)
			# Then the invoices that list it, together with their lines, never waited for.
			self.assertIn("`tabsales invoice timesheet`", invoices)
			self.assertIn("`tabsales invoice`", invoices)
			self.assertTrue(invoices.endswith("for update nowait"), invoices)
			# No other statement reads the invoices or their lines: none is a snapshot read.
			other = [text for index, text in enumerate(statements) if index not in locks]
			self.assertFalse([text for text in other if "`tabsales invoice" in text], other)
			# The flag is written after both locks.
			self.assertGreater(update, locks[1])
		for entry_id in self.billed_entries:
			self.assertEqual(self.pending(entry_id), 0)

	@staticmethod
	def invoices_read(text: str) -> bool:
		return "`tabsales invoice timesheet`" in text and text.endswith("for update nowait")

	@staticmethod
	def after_the_failed_read(statements: list[str]) -> list[str]:
		"""The statements of one entry after its failed locking read of the invoices that lock or write a row; the
		next entry's read before its request locks nothing and is left out."""
		failed = next(index for index, text in enumerate(statements) if ExportLockTest.invoices_read(text))
		return [
			text for text in statements[failed + 1 :] if "for update" in text or text.startswith("update ")
		]

	def assert_set_again_at_once(self, statements: list[str], *, written: bool):
		"""After a failed lock, one more lock of the Timesheet row that never waits, and the flag write only when it
		was had."""
		relock, *rest = statements
		self.assertIn("from `tabtimesheet`", relock)
		self.assertTrue(relock.endswith("for update nowait"), relock)
		if written:
			(update,) = rest
			self.assertTrue(update.startswith("update `tabtimesheet`"), update)
		else:
			self.assertEqual(rest, [])

	def test_an_invoice_locked_at_that_moment_leaves_the_flag_for_the_next_round_without_waiting(self):
		self.pending_after_a_failed_submit()
		# The failed submit before wrote its own Error Log; this round must add none.
		logged = len(self.error_logs())

		def busy_invoice(text):
			if self.invoices_read(text):
				raise frappe.QueryTimeoutError("lock wait timeout")

		attempts, per_entry = self.recorded_flag_writes(busy_invoice)

		self.assertEqual([(attempt.settled, attempt.code) for attempt in attempts], [(False, "locked")] * 2)
		# The round holds the Timesheet row already, so the flag is set again by a write that waits for nothing.
		for statements in per_entry:
			self.assert_set_again_at_once(self.after_the_failed_read(statements), written=True)
		for entry_id in self.billed_entries:
			# Kimai was set already; only the flag waits for the next round, which finds the mark in place.
			self.assertTrue(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 1)
		self.assertEqual(len(self.error_logs()), logged)

		self.kimai.requests.clear()
		self.assert_counted(self.run_fetch(), 2, 0)
		for entry_id in self.billed_entries:
			self.assertEqual(self.toggles(entry_id), 0)
			self.assertEqual(self.pending(entry_id), 0)

	def test_a_row_changed_since_the_read_of_the_round_also_leaves_the_flag_set(self):
		# With snapshot isolation (innodb_snapshot_isolation, on by default since MariaDB 11.6), a locking read of a
		# row changed after the transaction's first read fails, and Frappe raises it as a deadlock.
		self.pending_after_a_failed_submit()

		def changed_row(text):
			if text.endswith("for update nowait"):
				raise frappe.QueryDeadlockError("record has changed since last read")

		attempts, per_entry = self.recorded_flag_writes(changed_row)

		self.assertEqual([attempt.code for attempt in attempts], ["locked", "locked"])
		# The write that sets the flag again fails at once too; nothing escapes and nothing waits.
		for statements in per_entry:
			self.assert_set_again_at_once(self.after_the_failed_read(statements), written=False)
		for entry_id in self.billed_entries:
			self.assertEqual(self.pending(entry_id), 1)

	@contextmanager
	def first_timesheet_lock_fails(self, *, relock_fails=True, meanwhile=None):
		"""Let the first wait for a Timesheet row after a request to Kimai end in a lock wait timeout, and every
		further statement that locks that row too, as the row is still held; with `relock_fails` off, a lock taken
		without waiting is had instead. `meanwhile(entry_id)` runs right after that first request. Armed only by a
		request, so a submit's own statements before its job are untouched. Yields the statements of that entry after
		the failed lock, up to the end of its transaction (`_end_entry`)."""
		sql = frappe.db.sql
		original = KimaiClient.set_exported
		end_entry = export._end_entry
		state = {"armed": False, "failing": False, "requested": False}
		after = []

		def failing_sql(query, *args, **kwargs):
			text = " ".join(str(query).lower().split())
			locks_timesheet = "from `tabtimesheet`" in text and "for update" in text
			if state["failing"]:
				after.append(text)
				if locks_timesheet and (relock_fails or "nowait" not in text):
					raise frappe.QueryTimeoutError("lock wait timeout")
			if state["armed"] and locks_timesheet and "nowait" not in text:
				state["armed"], state["failing"] = False, True
				raise frappe.QueryTimeoutError("lock wait timeout")
			return sql(query, *args, **kwargs)

		def set_exported(client, entry_id, exported):
			result = original(client, entry_id, exported)
			if not state["requested"]:
				state["requested"] = state["armed"] = True
				if meanwhile is not None:
					meanwhile(entry_id)
			return result

		def end_of_entry():
			state["failing"] = False
			end_entry()

		with (
			patch.object(frappe.db, "sql", side_effect=failing_sql),
			patch.object(KimaiClient, "set_exported", autospec=True, side_effect=set_exported),
			patch.object(export, "_end_entry", side_effect=end_of_entry),
		):
			yield after

	def test_a_timesheet_row_that_cannot_be_locked_keeps_its_flag_without_a_second_wait(self):
		self.pending_after_a_failed_submit()

		with self.first_timesheet_lock_fails() as after:
			attempts = export.catch_up(site.client())

		self.assertEqual(
			sorted((attempt.settled, attempt.code) for attempt in attempts),
			[(False, "locked"), (True, "done")],
		)
		(left,) = [attempt for attempt in attempts if not attempt.settled]
		# One more lock of the row, which fails at once instead of waiting, and nothing after it: no update and no
		# read of the invoices. The flag is 1 already.
		self.assertEqual(len(after), 1, after)
		self.assert_set_again_at_once(after, written=False)
		self.assertEqual(self.pending(left.target.entry_id), 1)
		for entry_id in self.billed_entries:
			self.assertTrue(self.exported(entry_id))

	def test_a_flag_cleared_meanwhile_is_set_again_by_a_write_that_never_waits(self):
		# Another round cleared the flag after this one had read it pending, as it could once the entry's cache lock is
		# lost; the Timesheet row cannot be locked in time, but is free a moment later.
		self.pending_after_a_failed_submit()

		def cleared(entry_id):
			frappe.db.set_value("Timesheet", self.name_of(entry_id), EXPORT_PENDING, 0, update_modified=False)

		with self.first_timesheet_lock_fails(relock_fails=False, meanwhile=cleared) as after:
			attempts = export.catch_up(site.client())

		self.assertEqual(
			sorted((attempt.settled, attempt.code) for attempt in attempts),
			[(False, "locked"), (True, "done")],
		)
		(left,) = [attempt for attempt in attempts if not attempt.settled]
		self.assert_set_again_at_once(after, written=True)
		self.assertEqual(self.pending(left.target.entry_id), 1)

		self.assert_counted(self.run_fetch(), 1, 0)
		for entry_id in self.billed_entries:
			self.assertTrue(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 0)

	def test_an_entry_released_by_another_round_after_this_one_read_its_targets_is_not_marked_again(self):
		# This round reads both entries as to be marked. While Kimai answers about the first, the invoice is cancelled
		# and its job, a second round, releases the other entry and clears its flag; the first it finds held by this
		# round. Then the Timesheet row cannot be locked in time whenever this round writes a flag.
		invoice = self.pending_after_a_failed_submit()
		sql = frappe.db.sql
		original = KimaiClient.set_exported
		state = {"first": None, "armed": False}
		waits = []

		def failing_sql(query, *args, **kwargs):
			text = " ".join(str(query).lower().split())
			if (
				state["armed"]
				and "from `tabtimesheet`" in text
				and "for update" in text
				and "nowait" not in text
			):
				waits.append(text)
				raise frappe.QueryTimeoutError("lock wait timeout")
			return sql(query, *args, **kwargs)

		def set_exported(client, entry_id, exported):
			result = original(client, entry_id, exported)
			if state["first"] is None:
				state["first"] = entry_id
				invoice.cancel()
				state["armed"] = True
			return result

		with (
			patch.object(frappe.db, "sql", side_effect=failing_sql),
			patch.object(KimaiClient, "set_exported", autospec=True, side_effect=set_exported),
		):
			attempts = export.catch_up(site.client())

		self.assertEqual(invoice.docstatus, 2)
		first = state["first"]
		other = self.other_than(first)
		# The second round settled the other entry under the cache lock this round took next: this round neither
		# toggles it back to exported nor touches its flag.
		self.assertEqual(self.toggles(other), 0)
		self.assertFalse(self.exported(other))
		self.assertEqual(self.pending(other), 0)
		# The first entry took the mark wanted before the cancel; its flag is set, so the next round releases it.
		self.assertTrue(self.exported(first))
		self.assertEqual(self.pending(first), 1)
		self.assertEqual(len(waits), 1, waits)
		self.assertEqual(
			sorted((attempt.settled, attempt.code) for attempt in attempts),
			[(False, "locked"), (True, "already")],
		)

		self.assert_counted(self.run_fetch(), 1, 0)
		for entry_id in self.billed_entries:
			self.assertFalse(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 0)

	def test_a_fetch_whose_flag_lock_times_out_on_one_entry_settles_the_others_and_ends_cleanly(self):
		self.pending_after_a_failed_submit()

		with self.first_timesheet_lock_fails():
			result = self.run_fetch()

		self.assert_counted(result, 1, 1)
		self.assertIn("locked", [detail.text.split(":")[0] for detail in result.details])
		self.assertEqual(sorted(self.pending(entry_id) for entry_id in self.billed_entries), [0, 1])
		self.assert_counted(self.run_fetch(), 1, 0)

	def test_a_job_whose_flag_lock_times_out_on_one_entry_finishes_the_round(self):
		invoice = self.draft()

		with self.first_timesheet_lock_fails():
			invoice.submit()

		self.assertEqual(invoice.docstatus, 1)
		self.assertEqual(sorted(self.pending(entry_id) for entry_id in self.billed_entries), [0, 1])
		for entry_id in self.billed_entries:
			self.assertTrue(self.exported(entry_id))
		# Kimai was set; only the flag waits for the next round, so nobody is told of a failure.
		self.assertEqual(self.notices(), [])
		self.assertNotIn(export.ERROR_TITLE, [log.method for log in self.error_logs()])

	def test_an_entry_whose_lock_cannot_be_asked_for_is_reported_and_left_pending(self):
		invoice = self.draft()
		self.kimai.requests.clear()

		class Unreachable:
			def acquire(self):
				raise ConnectionError("the cache cannot be reached")

			def release(self):
				raise AssertionError("a lock never acquired is never released")

		with patch.object(frappe.cache, "lock", return_value=Unreachable()):
			invoice.submit()

		# No request without the lock; the person is told and the Error Log names the entries and the code.
		for entry_id in self.billed_entries:
			self.assertEqual((self.reads(entry_id), self.toggles(entry_id)), (0, 0))
			self.assertEqual(self.pending(entry_id), 1)
		(notice,) = self.notices()
		self.assertIn("2 time entries", notice["message"])
		(log,) = [log for log in self.error_logs() if log.method == export.ERROR_TITLE]
		self.assertIn("lock_unavailable", log.error)
		for entry_id in self.billed_entries:
			self.assertIn(self.name_of(entry_id), log.error)
		self.assert_token_nowhere()

		result = self.run_fetch()
		self.assert_counted(result, 2, 0)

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

	def test_a_job_that_finds_the_entries_held_by_another_round_writes_no_error_and_sends_no_notice(self):
		invoice = self.draft()
		locks = [
			frappe.cache.lock(export.entry_lock_key(self.name_of(entry_id)), timeout=60, blocking=False)
			for entry_id in self.billed_entries
		]
		for lock in locks:
			self.assertTrue(lock.acquire())
		try:
			invoice.submit()
		finally:
			for lock in locks:
				lock.release()

		# The other round is asking Kimai about them; they stay pending for it or for the next fetch, without an
		# error and without telling the person that Kimai was not updated.
		for entry_id in self.billed_entries:
			self.assertEqual((self.reads(entry_id), self.toggles(entry_id)), (0, 0))
			self.assertEqual(self.pending(entry_id), 1)
		self.assertEqual(self.notices(), [])
		self.assertNotIn(export.ERROR_TITLE, [log.method for log in self.error_logs()])

		result = self.run_fetch()
		self.assert_counted(result, 2, 0)
		for entry_id in self.billed_entries:
			self.assertTrue(self.exported(entry_id))

	def test_a_job_with_one_entry_held_and_one_refused_reports_only_the_refused_one(self):
		invoice = self.draft()
		self.kimai.requests.clear()
		lock = frappe.cache.lock(export.entry_lock_key(self.name_of(self.a1)), timeout=60, blocking=False)
		self.assertTrue(lock.acquire())
		self.kimai.revoke("edit_export_other_timesheet")
		try:
			invoice.submit()
		finally:
			lock.release()

		self.assertEqual((self.pending(self.a1), self.pending(self.a2)), (1, 1))
		(notice,) = self.notices()
		self.assertIn("1 time entries", notice["message"])
		(log,) = [log for log in self.error_logs() if log.method == export.ERROR_TITLE]
		self.assertIn(self.name_of(self.a2), log.error)
		self.assertNotIn(self.name_of(self.a1), log.error)
		self.assertNotIn("busy", log.error)
		self.assert_token_nowhere()

	def test_the_fetch_settles_pending_entries_and_its_log_counts_them(self):
		self.pending_after_a_failed_submit()

		result = self.run_fetch()

		record = frappe.get_doc("Kimai Fetch Log", store(result))
		self.assertEqual((record.exports_caught_up, record.exports_pending), (2, 0))
		for entry_id in self.billed_entries:
			self.assertTrue(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 0)
