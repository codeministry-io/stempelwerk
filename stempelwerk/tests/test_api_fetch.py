"""The fetch methods of the billing page on a real site: fetch_status names the last run, fetch_now queues one fetch
and the run publishes its fetch_status answer as the realtime event.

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


class ApiFetchTest(FetchCase):
	def setUp(self):
		super().setUp()
		publish = patch("frappe.publish_realtime")
		self.publish = publish.start()
		self.addCleanup(publish.stop)
		self.addCleanup(lambda: frappe.cache.delete(fetch.lock_key()))
		frappe.db.delete(DETAIL, {"parenttype": DOCTYPE})
		frappe.db.delete(DOCTYPE)

	# --- fetch_status ---------------------------------------------------------------------------------------------

	def test_the_status_before_the_first_run_is_none(self):
		self.assertEqual(api.fetch_status(), {"last_run": None})

	def test_the_status_names_the_last_run_with_its_counts(self):
		started = datetime.now(UTC) - timedelta(hours=2)
		store(FetchResult(started=started, finished=started + timedelta(seconds=3)))
		self.entry()
		fetch.fetch_and_log()

		last = api.fetch_status()["last_run"]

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
			)
		)

		last = api.fetch_status()["last_run"]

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
			first = api.fetch_now()
			second = api.fetch_now()

		self.assertEqual(first, {"queued": True, "job": fetch.JOB_ID})
		self.assertEqual(second, {"queued": False, "job": fetch.JOB_ID})
		enqueue.assert_called_once_with(
			fetch.JOB_METHOD,
			queue="short",
			job_id=fetch.JOB_ID,
			deduplicate=True,
			requester="Administrator",
		)

	def test_fetch_now_answers_not_queued_when_the_queue_already_holds_the_job(self):
		# deduplicate refuses quietly when the job arrived between the check and the call.
		with (
			patch("frappe.enqueue", return_value=None),
			patch("frappe.utils.background_jobs.is_job_enqueued", return_value=False),
		):
			self.assertEqual(api.fetch_now(), {"queued": False, "job": fetch.JOB_ID})

	def test_fetch_now_refuses_while_fetching_is_switched_off(self):
		self.settings(enabled=0)
		with (
			patch("frappe.enqueue") as enqueue,
			patch("frappe.utils.background_jobs.is_job_enqueued", return_value=False),
			self.assertRaises(frappe.ValidationError),
		):
			api.fetch_now()
		enqueue.assert_not_called()

	def test_the_job_publishes_the_status_answer_to_the_user_who_asked(self):
		self.entry()

		fetch.job(requester="Administrator")

		self.publish.assert_any_call(
			api_contract.FETCH_EVENT, api.fetch_status(), user="Administrator", after_commit=True
		)
		# Frappe publishes events of its own (doc_update, list_update) for every document the run saves, so the
		# app's event is picked by its name; each of its messages carries the status answer and nothing else.
		events = [
			call for call in self.publish.call_args_list if call.args[:1] == (api_contract.FETCH_EVENT,)
		]
		self.assertTrue(events)
		for call in events:
			self.assertEqual(call.args, (api_contract.FETCH_EVENT, api.fetch_status()))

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
