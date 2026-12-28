"""The fetch methods of the page on a real site: fetch_status names the last run with its counters, those of the
export mark among them, and says whether a fetch is running or queued and whether the export mark is switched on;
fetch_now queues one fetch, and the run publishes its fetch_status answer as the realtime event.

The queue itself is patched: a job left in a real queue would outlive the test's transaction and run against the
site later. The job is run directly instead, as the worker would run it."""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import frappe

from stempelwerk import api, api_contract
from stempelwerk.kimai import fetch
from stempelwerk.kimai.client import ErrorCode
from stempelwerk.kimai.fetch_result import Counters, FetchResult
from stempelwerk.stempelwerk.doctype.kimai_fetch_log.kimai_fetch_log import DETAIL, DOCTYPE, store
from stempelwerk.tests.fetch_case import FetchCase

WITHOUT_ROLE = "stempelwerk-fetch-no-role@example.com"
READS_LOG = "stempelwerk-fetch-accounts-user@example.com"
READS_NO_LOG = "stempelwerk-fetch-projects-user@example.com"


class ApiFetchTest(FetchCase):
	def setUp(self):
		super().setUp()
		publish = patch("frappe.publish_realtime")
		self.publish = publish.start()
		self.addCleanup(publish.stop)
		self.addCleanup(lambda: frappe.cache.delete(fetch.lock_key(self.company)))
		# No job waits in the queue unless a test says so; the queue of the bench is never asked.
		waiting = patch("frappe.utils.background_jobs.is_job_enqueued", return_value=False)
		self.waiting = waiting.start()
		self.addCleanup(waiting.stop)
		frappe.db.delete(DETAIL, {"parenttype": DOCTYPE})
		frappe.db.delete(DOCTYPE)

	def status(self) -> dict:
		"""What fetch_status answers about the connection of the test company, the one of the site."""
		answer = api.fetch_status(self.company)
		self.assertEqual(tuple(answer), ("connections",))
		(state,) = answer["connections"]
		self.assertEqual(state["company"], self.company)
		return state

	def fetch_now(self) -> dict:
		(queued,) = api.fetch_now(self.company)["connections"]
		return queued

	# --- fetch_status ---------------------------------------------------------------------------------------------

	def test_the_status_before_the_first_run_is_none(self):
		self.assertEqual(
			self.status(),
			{
				"company": self.company,
				"enabled": bool(frappe.db.get_value("Kimai Connection", self.company, "enabled")),
				"last_run": None,
				"running": False,
				"queued": False,
				"export_mark": True,
			},
		)

	def test_the_status_has_the_keys_of_the_contract(self):
		self.entry()
		fetch.fetch_and_log(self.company)
		self.assertEqual(tuple(self.status()), api_contract.FETCH_STATUS_KEYS)

	def test_the_status_says_that_a_fetch_is_running_while_one_holds_the_lock(self):
		lock = frappe.cache.lock(fetch.lock_key(self.company), timeout=60, blocking=False)
		self.assertTrue(lock.acquire())
		self.assertTrue(self.status()["running"])
		lock.release()
		self.assertFalse(self.status()["running"])

	def test_the_status_says_that_a_fetch_is_queued_while_its_job_waits(self):
		self.waiting.return_value = True
		status = self.status()
		self.assertEqual((status["queued"], status["running"]), (True, False))
		self.waiting.assert_called_with(fetch.job_id(self.company))

	def test_the_status_still_answers_when_the_queue_cannot_be_asked(self):
		self.entry()
		self.waiting.side_effect = ConnectionError("invented: the queue is out of reach")

		fetch.job(self.company, requester="Administrator")

		# The run keeps its record and its event, and the status names it; nothing is said to be queued.
		status = self.status()
		self.assertFalse(status["queued"])
		self.assertEqual(status["last_run"]["counts"]["created"], 1)
		self.publish.assert_any_call(
			api_contract.FETCH_EVENT,
			{**status, "running": False, "queued": False},
			user="Administrator",
			after_commit=True,
		)

	def test_the_status_counts_what_the_run_did_and_the_marks_kimai_took(self):
		self.unmap("Activity", self.kimai_activity)
		self.entry()
		self.entry()
		fetch.fetch_and_log(self.company)

		status = self.status()
		last = status["last_run"]

		self.assertTrue(status["export_mark"])
		self.assertEqual(tuple(last["counts"]), api_contract.COUNT_KEYS)
		counts = last["counts"]
		self.assertEqual(
			(
				counts["created"],
				counts["updated"],
				counts["unchanged"],
				counts["removed"],
				counts["unmapped"],
			),
			(2, 0, 0, 0, 2),
		)
		self.assertEqual((counts["marked"], counts["export_caught_up"], counts["export_pending"]), (2, 0, 0))
		self.assertEqual(last["status"], "success")
		self.assertIn(last["status"], api_contract.RUN_STATES)

	def test_the_status_counts_the_marks_kimai_did_not_take_and_the_run_is_partial(self):
		self.entry()
		self.entry()
		self.kimai.revoke("edit_export_other_timesheet")
		fetch.fetch_and_log(self.company)

		last = self.status()["last_run"]

		self.assertEqual((last["counts"]["marked"], last["counts"]["export_pending"]), (0, 2))
		self.assertEqual(last["status"], "partial")
		self.assertIsNone(last["error"])

		# The next run catches them up, and nothing is pending any more.
		self.kimai.grant("edit_export_other_timesheet")
		frappe.cache.delete(fetch.lock_key(self.company))
		fetch.fetch_and_log(self.company)

		last = self.status()["last_run"]
		self.assertEqual((last["counts"]["export_caught_up"], last["counts"]["export_pending"]), (2, 0))
		self.assertEqual(last["status"], "success")

	def test_with_the_export_mark_switched_off_the_status_says_so_and_counts_no_mark(self):
		self.settings(mark_after_import=0)
		self.entry()
		fetch.fetch_and_log(self.company)

		status = self.status()

		self.assertFalse(status["export_mark"])
		counts = status["last_run"]["counts"]
		self.assertEqual(counts["created"], 1)
		self.assertEqual([counts[key] for key in api_contract.MARK_COUNT_KEYS], [0, 0, 0])
		self.assertEqual(status["last_run"]["status"], "success")

	def test_the_status_names_the_last_run_with_its_counts(self):
		started = datetime.now(UTC) - timedelta(hours=2)
		store(FetchResult(started=started, finished=started + timedelta(seconds=3)), self.company)
		self.entry()
		fetch.fetch_and_log(self.company)

		last = self.status()["last_run"]

		self.assertEqual(tuple(last), api_contract.LAST_RUN_KEYS)
		newest = frappe.get_all(DOCTYPE, order_by="creation desc", limit=1, pluck="name")[0]
		self.assertEqual(last["name"], newest)
		self.assertEqual(last["status"], "success")
		self.assertEqual(last["counts"]["read"], 1)
		self.assertEqual(last["counts"]["created"], 1)
		self.assertEqual(set(last["counts"]), set(Counters.__dataclass_fields__))
		self.assertIsNone(last["error"])
		self.assertTrue(last["started"] <= last["finished"])

	def test_the_status_of_a_failed_run_carries_its_error(self):
		started = datetime.now(UTC)
		store(
			FetchResult(
				started=started,
				finished=started + timedelta(seconds=1),
				error_code=ErrorCode.UNREACHABLE.value,
				error_message="Invented: Kimai could not be reached.",
			),
			self.company,
		)

		last = self.status()["last_run"]

		self.assertEqual(last["status"], "failed")
		self.assertEqual(
			last["error"],
			{"code": ErrorCode.UNREACHABLE.value, "message": "Invented: Kimai could not be reached."},
		)

	# --- fetch_now ------------------------------------------------------------------------------------------------

	def test_fetch_now_queues_one_job_and_a_second_call_queues_none(self):
		with (
			patch("frappe.enqueue", return_value=MagicMock()) as enqueue,
			patch("frappe.utils.background_jobs.is_job_enqueued", side_effect=[False, True]),
		):
			first = self.fetch_now()
			second = self.fetch_now()

		self.assertEqual(first, {"company": self.company, "queued": True, "job": fetch.job_id(self.company)})
		self.assertEqual(
			second, {"company": self.company, "queued": False, "job": fetch.job_id(self.company)}
		)
		enqueue.assert_called_once_with(
			fetch.JOB_METHOD,
			queue="short",
			job_id=fetch.job_id(self.company),
			deduplicate=True,
			company=self.company,
			requester="Administrator",
		)

	def test_fetch_now_answers_not_queued_when_the_queue_already_holds_the_job(self):
		# deduplicate refuses quietly when the job arrived between the check and the call.
		with (
			patch("frappe.enqueue", return_value=None),
			patch("frappe.utils.background_jobs.is_job_enqueued", return_value=False),
		):
			self.assertEqual(
				self.fetch_now(),
				{"company": self.company, "queued": False, "job": fetch.job_id(self.company)},
			)

	def test_fetch_now_refuses_while_fetching_is_switched_off(self):
		self.settings(enabled=0)
		with (
			patch("frappe.enqueue") as enqueue,
			patch("frappe.utils.background_jobs.is_job_enqueued", return_value=False),
			self.assertRaises(frappe.ValidationError),
		):
			api.fetch_now(self.company)
		enqueue.assert_not_called()

	def test_the_job_publishes_the_status_answer_to_the_user_who_asked(self):
		self.entry()

		# The job itself is what the queue holds while it runs.
		self.waiting.return_value = True

		fetch.job(self.company, requester="Administrator")

		# The event tells of a run that ended: no fetch is running or queued any more, although the lock is held
		# until the transaction ends and the queue still names the job. The rest is the status answer.
		status = self.status()
		self.assertTrue(status["running"])
		expected = {**status, "running": False, "queued": False}
		self.assertEqual(expected["last_run"]["counts"]["created"], 1)
		self.assertEqual(expected["last_run"]["counts"]["marked"], 1)
		self.publish.assert_any_call(
			api_contract.FETCH_EVENT, expected, user="Administrator", after_commit=True
		)
		# Frappe publishes events of its own (doc_update, list_update) for every document the run saves, so the
		# app's event is picked by its name; each of its messages carries the status answer and nothing else, cut for
		# a user of the page who may not read the fetch log.
		counts = expected["last_run"]["counts"]
		line = {key: counts[key] for key in api_contract.LINE_COUNT_KEYS}
		reduced = {**expected, "last_run": {**expected["last_run"], "counts": line}}
		events = self.events()
		self.assertTrue(events)
		for call in events:
			reads = frappe.has_permission(DOCTYPE, "read", user=call.kwargs["user"])
			self.assertEqual(call.args, (api_contract.FETCH_EVENT, expected if reads else reduced))

	def test_the_event_of_a_run_that_is_not_the_queued_job_says_that_a_queued_fetch_still_waits(self):
		# A run of the scheduler ends while the job of "Fetch now" waits in the queue. The requester is named only
		# so that the event has someone to go to on a site without a user of the page.
		self.entry()
		self.waiting.return_value = True

		fetch.fetch_and_log(self.company, "Administrator")

		events = self.events()
		self.assertTrue(events)
		for call in events:
			message = call.args[1]
			self.assertEqual((message["running"], message["queued"]), (False, True))

	def test_the_event_says_whether_the_export_mark_is_switched_on(self):
		self.settings(mark_after_import=0)
		self.entry()

		fetch.job(self.company, requester="Administrator")

		events = self.events()
		self.assertTrue(events)
		for call in events:
			message = call.args[1]
			self.assertEqual(tuple(message), api_contract.FETCH_STATUS_KEYS)
			self.assertFalse(message["export_mark"])
			self.assertEqual(
				[message["last_run"]["counts"][key] for key in api_contract.MARK_COUNT_KEYS], [0, 0, 0]
			)

	# --- a user who may not read the fetch log --------------------------------------------------------------------

	def page_user(self, email: str, role: str) -> str:
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": role,
					"send_welcome_email": 0,
					"user_type": "System User",
					"roles": [{"role": role}],
				}
			).insert(ignore_permissions=True)
		return email

	def failed_run(self):
		started = datetime.now(UTC)
		store(
			FetchResult(
				started=started,
				finished=started + timedelta(seconds=1),
				counters=Counters(export_caught_up=2, export_pending=1),
				error_code=ErrorCode.UNREACHABLE.value,
				error_message="Invented: Kimai could not be reached.",
			),
			self.company,
		)

	def test_the_status_for_a_user_who_may_not_read_the_fetch_log_has_no_sentence_of_the_error(self):
		# The Projects User may read Timesheets and so call fetch_status, but the Kimai Fetch Log grants the role no
		# read, and the sentence of the error is a field of that DocType.
		reader = self.page_user(READS_LOG, "Accounts User")
		other = self.page_user(READS_NO_LOG, "Projects User")
		self.failed_run()
		self.assertTrue(frappe.has_permission(DOCTYPE, "read", user=reader))
		self.assertFalse(frappe.has_permission(DOCTYPE, "read", user=other))

		frappe.set_user(other)
		reduced = self.status()
		frappe.set_user(reader)
		full = self.status()

		self.assertEqual(
			full["last_run"]["error"],
			{"code": ErrorCode.UNREACHABLE.value, "message": "Invented: Kimai could not be reached."},
		)
		self.assertEqual(tuple(full["last_run"]["counts"]), api_contract.COUNT_KEYS)
		self.assertEqual(reduced["last_run"]["error"], {"code": ErrorCode.UNREACHABLE.value, "message": None})
		self.assertEqual(tuple(reduced["last_run"]["counts"]), api_contract.LINE_COUNT_KEYS)
		self.assertEqual(reduced["last_run"]["counts"]["export_pending"], 1)
		self.assertEqual(tuple(reduced["last_run"]), api_contract.LAST_RUN_KEYS)
		for key in ("name", "started", "finished", "status"):
			self.assertEqual(reduced["last_run"][key], full["last_run"][key])
		self.assertEqual(tuple(reduced), tuple(full))
		self.assertNotIn("Invented", frappe.as_json(reduced))

	def test_the_event_goes_to_each_user_with_what_that_user_may_read(self):
		reader = self.page_user(READS_LOG, "Accounts User")
		other = self.page_user(READS_NO_LOG, "Projects User")
		self.entry()
		# The first request of the run gets no answer, so the run fails with a sentence.
		self.kimai.fail_next(ErrorCode.UNREACHABLE)

		fetch.job(self.company, requester=other)

		sent = {call.kwargs["user"]: call.args[1] for call in self.events()}
		self.assertIn(reader, sent)
		self.assertIn(other, sent)
		self.assertEqual(sent[reader]["last_run"]["error"]["code"], ErrorCode.UNREACHABLE.value)
		self.assertTrue(sent[reader]["last_run"]["error"]["message"])
		self.assertEqual(tuple(sent[reader]["last_run"]["counts"]), api_contract.COUNT_KEYS)
		self.assertEqual(
			sent[other]["last_run"]["error"], {"code": ErrorCode.UNREACHABLE.value, "message": None}
		)
		self.assertEqual(tuple(sent[other]["last_run"]["counts"]), api_contract.LINE_COUNT_KEYS)
		# Every user gets the answer fetch_status would give that user, and nobody more than that.
		for user, message in sent.items():
			with self.subTest(user=user):
				reads = frappe.has_permission(DOCTYPE, "read", user=user)
				self.assertEqual(message["last_run"]["error"]["message"] is not None, bool(reads))
				self.assertEqual((message["running"], message["queued"]), (False, False))

	def events(self) -> list:
		return [call for call in self.publish.call_args_list if call.args[:1] == (api_contract.FETCH_EVENT,)]

	# --- access ---------------------------------------------------------------------------------------------------

	def test_a_user_without_a_role_of_the_page_is_refused(self):
		if not frappe.db.exists("User", WITHOUT_ROLE):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": WITHOUT_ROLE,
					"first_name": "Without Role",
					"send_welcome_email": 0,
					"user_type": "System User",
				}
			).insert(ignore_permissions=True)
		frappe.set_user(WITHOUT_ROLE)
		with patch("frappe.enqueue") as enqueue:
			for method in (api.fetch_now, api.fetch_status):
				with self.subTest(method=method.__name__), self.assertRaises(frappe.PermissionError):
					method()
		enqueue.assert_not_called()
