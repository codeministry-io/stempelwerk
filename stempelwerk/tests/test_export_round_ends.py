"""A round of marking ends early instead of asking Kimai about every entry: marking costs two requests per entry,
and the fetch is a queue job with a timeout. It ends on an answer that would repeat for every entry that follows (the
token refused, a permission missing) and on its time budget, leaves the rest pending and reports it once; the run
still writes its record. The round after a stopped one starts behind the entry it stopped at, so one entry Kimai
refuses every time does not keep the others from their turn. The queue's own timeout is never swallowed: it leaves
the run, which frees its lock and leaves a failed record."""

import itertools
from unittest.mock import patch

import frappe
from frappe.utils.background_jobs import JobTimeoutException

from stempelwerk.kimai import export, fetch
from stempelwerk.kimai.client import KimaiClient
from stempelwerk.kimai.fetch_result import Outcome, Reason
from stempelwerk.tests.mark_case import MarkCase

FETCH_LOG = "Kimai Fetch Log"


class ExportRoundEndsTest(MarkCase):
	def setUp(self):
		super().setUp()
		frappe.cache.delete_value(export.RESUME_KEY)
		self.addCleanup(frappe.cache.delete_value, export.RESUME_KEY)
		frappe.cache.delete(fetch.lock_key())
		self.addCleanup(frappe.cache.delete, fetch.lock_key())

	def export_details(self, result) -> list[tuple[int | None, str]]:
		return [
			(detail.entry_id, detail.text.split(":")[0])
			for detail in result.details
			if detail.reason is Reason.EXPORT
		]

	def asked(self) -> list[int]:
		"""The entries Kimai was asked about, each once, in the order of the first request."""
		ids = [
			int(request.path.split("/")[3])
			for request in self.entry_requests()
			if request.path.startswith("/api/timesheets/")
		]
		return list(dict.fromkeys(ids))

	# --- an answer that repeats for every entry ---------------------------------------------------------------------

	def test_a_missing_permission_ends_the_round_at_the_first_entry_and_is_reported_once(self):
		ids = self.stored_pending(3)
		self.kimai.revoke("edit_export_other_timesheet")

		result = self.run_fetch()

		# One read and one refused toggle, instead of two requests per pending entry on every run.
		self.assertEqual(len(self.entry_requests()), 2)
		self.assertEqual(self.asked(), ids[:1])
		for entry_id in ids:
			self.assertFalse(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 1)
		self.assertEqual((result.counters.export_caught_up, result.counters.export_pending), (0, 3))
		self.assertEqual(result.outcome, Outcome.PARTIAL)
		self.assertEqual(
			self.export_details(result), [(ids[0], "permission_missing"), (None, "permission_missing")]
		)
		self.assertIn("2 more", result.details[-1].text)
		self.assert_token_nowhere(result)

	def test_a_refused_token_ends_the_round_at_the_first_entry(self):
		ids = self.stored_pending(3)
		self.kimai.answer_next(401)

		result = self.run_fetch()

		self.assertEqual(self.asked(), ids[:1])
		self.assertEqual(result.counters.export_pending, 3)
		self.assertEqual(self.export_details(result), [(ids[0], "token_refused"), (None, "token_refused")])

	def test_the_marks_of_a_run_that_kimai_refuses_cost_one_entry_and_stay_pending(self):
		ids = [self.entry() for _ in range(3)]
		self.kimai.revoke("edit_export_other_timesheet")

		result = self.run_fetch()

		self.assertEqual(self.asked(), ids[:1])
		self.assertEqual((result.counters.created, result.counters.marked), (3, 0))
		self.assertEqual(result.counters.export_pending, 3)
		for entry_id in ids:
			self.assertEqual(self.pending(entry_id), 1)

	def test_the_next_round_starts_behind_the_entry_the_last_one_stopped_at(self):
		# Kimai checks the permission per entry: the token may mark its own entries and not those of others
		# (src/Voter/TimesheetVoter.php:155-163 at 2.74.0). The entry in the middle is the token's own.
		first, own, last = (
			self.entry(),
			self.entry(user=self.kimai.api_user),
			self.entry(),
		)
		self.map("User", self.kimai.api_user, self.employee)
		for permission in ("edit_export_other_timesheet", "edit_export_own_timesheet"):
			self.kimai.revoke(permission)
		stored = self.run_fetch()
		self.assertEqual((stored.counters.created, stored.counters.export_pending), (3, 3))
		self.kimai.grant("edit_export_own_timesheet")
		frappe.cache.delete_value(export.RESUME_KEY)

		self.kimai.requests.clear()
		self.run_fetch()
		# The round stopped at the first entry, which Kimai refuses; the one it may mark was not reached.
		self.assertEqual(self.asked(), [first])
		self.assertFalse(self.exported(own))

		self.kimai.requests.clear()
		second = self.run_fetch()
		# This round started behind the entry that stopped the last one, so the token's own entry got its turn.
		self.assertEqual(self.asked(), [own, last])
		self.assertTrue(self.exported(own))
		self.assertEqual(self.pending(own), 0)
		self.assertEqual((second.counters.export_caught_up, second.counters.export_pending), (1, 2))

		self.kimai.requests.clear()
		self.run_fetch()
		self.assertEqual(self.asked(), [first])

	def test_a_round_that_got_through_starts_the_next_one_in_the_order_of_the_names_again(self):
		ids = self.stored_pending(3)
		self.kimai.fail_next()
		self.run_fetch()
		self.assertIsNotNone(frappe.cache.get_value(export.RESUME_KEY))

		self.kimai.requests.clear()
		self.run_fetch()

		self.assertEqual(self.asked(), [ids[1], ids[2], ids[0]])
		self.assertIsNone(frappe.cache.get_value(export.RESUME_KEY))

	# --- the time budget ----------------------------------------------------------------------------------------------

	def test_a_round_ends_when_its_time_is_up_and_leaves_the_rest_pending_without_a_request(self):
		ids = self.stored_pending(3)
		names = [self.name_of(entry_id) for entry_id in ids]
		clock = itertools.count(step=40)

		with patch.object(export, "clock", side_effect=lambda: next(clock)):
			# Asked at 0 and at 40 seconds, both before the deadline; at 80 the time is up.
			attempts = export.settle(names, self.kimai.client(), deadline=60)

		self.assertEqual(self.asked(), ids[:2])
		self.assertEqual([attempt.code for attempt in attempts], ["done", "done", "time_budget"])
		self.assertEqual([attempt.skipped for attempt in attempts], [False, False, True])
		self.assertEqual([self.pending(entry_id) for entry_id in ids], [0, 0, 1])
		self.assertEqual(frappe.cache.get_value(export.RESUME_KEY), names[1])

	def test_a_round_without_a_deadline_asks_about_every_entry(self):
		ids = self.stored_pending(3)

		attempts = export.settle([self.name_of(entry_id) for entry_id in ids], self.kimai.client())

		self.assertEqual([attempt.code for attempt in attempts], ["done", "done", "done"])

	def test_a_run_whose_marking_ran_out_of_time_still_writes_its_record_and_ends_as_every_run(self):
		pending = self.stored_pending(3)
		new = [self.entry() for _ in range(4)]
		self.assertEqual((fetch.CATCH_UP_SHARE, fetch.MARK_SHARE), (0.3, 0.7))
		# Each look at the clock is 50 seconds after the one before, with the 300 seconds Frappe gives a job of the
		# short and default queues: the catch-up may run until 90 seconds, the marks of the run until 210.
		clock = itertools.count(step=50)

		with (
			patch.object(export, "clock", side_effect=lambda: next(clock)),
			patch.object(fetch, "job_timeout", return_value=300),
		):
			name = fetch.fetch_and_log()

		# The run begins at 0. The catch-up asks about one entry at 50 and stops at 100; the marks of the run ask
		# about one entry at 150 and one at 200 and stop at 250.
		self.assertIsNotNone(name)
		record = frappe.get_doc(FETCH_LOG, name)
		self.assertEqual((record.outcome, record.error_code), ("Partial", None))
		self.assertEqual(
			(record.exports_caught_up, record.entries_marked, record.exports_pending), (1, 2, 2 + 2)
		)
		self.assertEqual(self.asked(), [pending[0], new[0], new[1]])
		rows = [
			(row.entry_id, row.text.split(":")[0]) for row in record.details if row.reason == "Export mark"
		]
		self.assertEqual(rows, [(0, "time_budget"), (0, "time_budget")])
		self.assertEqual(self.kimai_timesheets(), 7)

	def test_the_budget_follows_the_timeout_frappe_gives_the_job(self):
		with patch(
			"frappe.utils.background_jobs.get_queues_timeout", return_value={"short": 120, "default": 600}
		):
			self.assertEqual(fetch.job_timeout(), 120)
		with patch("frappe.utils.background_jobs.get_queues_timeout", return_value={"long": 1500}):
			self.assertEqual(fetch.job_timeout(), 300)
		self.assertEqual(fetch.job_timeout(), 300)

	def test_fetch_now_is_queued_with_the_timeout_of_its_queue_and_no_other(self):
		with (
			patch("frappe.utils.background_jobs.is_job_enqueued", return_value=False),
			patch("frappe.enqueue") as enqueue,
		):
			fetch.enqueue()

		self.assertEqual(enqueue.call_args.kwargs["queue"], "short")
		self.assertNotIn("timeout", enqueue.call_args.kwargs)

	# --- the timeout of the queue -----------------------------------------------------------------------------------

	def timing_out(self, entry_id: int):
		"""The queue's timeout arrives while Kimai is asked about this entry."""
		real = KimaiClient.set_exported

		def set_exported(client, asked, exported, **options):
			if asked == entry_id:
				raise JobTimeoutException("Task exceeded maximum timeout value (300 seconds)")
			return real(client, asked, exported, **options)

		return patch.object(KimaiClient, "set_exported", set_exported)

	def test_the_timeout_of_the_queue_is_not_answered_as_a_pending_mark(self):
		first, second = self.stored_pending(2)
		names = [self.name_of(first), self.name_of(second)]

		with self.timing_out(second), self.assertRaises(JobTimeoutException):
			export.settle(names, self.kimai.client())

		self.assertTrue(self.exported(first))
		self.assertEqual([log for log in self.error_logs() if log.method == export.ERROR_TITLE], [])

	def test_the_timeout_of_the_queue_leaves_the_run_which_frees_its_lock_and_leaves_a_failed_record(self):
		first, _second = self.stored_pending(2)

		with self.timing_out(first), self.assertRaises(JobTimeoutException):
			fetch.fetch_and_log()

		# Not held until it expires: the next run of the scheduler can start.
		self.assertFalse(frappe.cache.lock(fetch.lock_key()).locked())
		(record,) = frappe.get_all(
			FETCH_LOG, fields=["outcome", "error_code", "error_message"], order_by="creation desc", limit=1
		)
		self.assertEqual((record.outcome, record.error_code), ("Failed", "job_timeout"))
		self.assertIn("may have been kept", record.error_message)

	def test_the_timeout_of_the_queue_while_a_timesheet_is_written_is_not_taken_for_a_refused_entry(self):
		self.entry()

		with (
			patch.object(fetch, "_fill", side_effect=JobTimeoutException("invented timeout")),
			self.assertRaises(JobTimeoutException),
		):
			self.run_fetch()

	def test_the_timeout_of_the_queue_while_the_marks_of_a_run_are_set_leaves_the_run(self):
		entry_id = self.entry()

		with self.timing_out(entry_id), self.assertRaises(JobTimeoutException):
			self.run_fetch()
