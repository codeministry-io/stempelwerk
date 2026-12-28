"""The scheduled fetch on a real site: it runs only when fetching is switched on and a run is due, one run at a time,
and every run it makes leaves exactly one record in the fetch log, the failed run included.

The fetch never commits; the job runner does (stempelwerk.kimai.fetch). A test therefore keeps everything in its
transaction, and the lock of the run, which is released only when that transaction ends, is freed after each test."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import frappe
from frappe.utils import convert_utc_to_system_timezone

from stempelwerk import api_contract, hooks, install
from stempelwerk.kimai import fetch
from stempelwerk.kimai.client import ErrorCode
from stempelwerk.kimai.fetch_result import FetchResult
from stempelwerk.stempelwerk.doctype.kimai_fetch_log.kimai_fetch_log import DETAIL, DOCTYPE, store
from stempelwerk.tests.fake_kimai import TOKEN
from stempelwerk.tests.fetch_case import FetchCase

CRON = "*/15 * * * *"
WRONG_TOKEN = "invented-wrong-token-9d41c2"
LOG_FIELDS = [
	"name",
	"outcome",
	"entries_read",
	"timesheets_created",
	"skipped_running",
	"unmapped",
	"error_code",
	"error_message",
]


class FetchScheduleTest(FetchCase):
	def setUp(self):
		super().setUp()
		publish = patch("frappe.publish_realtime")
		self.publish = publish.start()
		self.addCleanup(publish.stop)
		self.addCleanup(self.free_lock)
		# Records a former run left on the site would decide whether a run is due; the deletion is rolled back.
		frappe.db.delete(DETAIL, {"parenttype": DOCTYPE})
		frappe.db.delete(DOCTYPE)

	def free_lock(self):
		frappe.cache.delete(fetch.lock_key(self.company))

	def records(self) -> list[dict]:
		return frappe.get_all(DOCTYPE, fields=LOG_FIELDS, order_by="creation asc")

	def fetch_events(self) -> list:
		"""The calls that published the app's realtime event. Frappe publishes events of its own (doc_update,
		list_update) whenever a document is saved, the settings and earlier records of a test's set-up among them, so
		the app's event is picked by its name."""
		return [call for call in self.publish.call_args_list if call.args[:1] == (api_contract.FETCH_EVENT,)]

	def page_user(self) -> str:
		"""An invented user with a role of the page, made within the transaction of the test."""
		email = "stempelwerk-fetch-reader@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{"doctype": "User", "email": email, "first_name": "Invented", "send_welcome_email": 0}
			).insert(ignore_permissions=True)
		frappe.get_doc("User", email).add_roles("Accounts User")
		return email

	def earlier_run(self, ago: timedelta) -> str:
		started = datetime.now(UTC) - ago
		finished = started + timedelta(seconds=5)
		name = store(FetchResult(started=started, finished=finished), self.company)
		# What decides when the next run is due is the time the connection keeps of its last fetch.
		frappe.db.set_value(
			"Kimai Connection",
			self.company,
			"last_fetch",
			convert_utc_to_system_timezone(started).replace(tzinfo=None),
		)
		return name

	def scheduled(self) -> None:
		"""The cron entry and, behind it, the jobs it handed to the queue, as a worker takes them."""
		jobs = []
		with patch.object(frappe, "enqueue", lambda method, **options: jobs.append((method, options))):
			fetch.scheduled()
		for method, options in jobs:
			self.assertEqual(method, fetch.JOB_METHOD)
			fetch.job(options["company"])

	# --- when the scheduler does nothing --------------------------------------------------------------------------

	def test_nothing_happens_while_fetching_is_switched_off(self):
		self.settings(enabled=0)
		self.entry()

		self.scheduled()

		self.assertEqual(self.records(), [])
		self.assertEqual(self.kimai_timesheets(), 0)
		self.assertEqual(self.fetch_events(), [])

	def test_nothing_happens_while_no_run_is_due(self):
		earlier = self.earlier_run(timedelta(minutes=20))
		self.entry()

		self.scheduled()

		self.assertEqual([record.name for record in self.records()], [earlier])
		self.assertEqual(self.kimai_timesheets(), 0)
		self.assertEqual(self.fetch_events(), [])

	# --- when a run is due ----------------------------------------------------------------------------------------

	def test_the_first_run_fetches_and_writes_one_record_with_its_counters(self):
		finished = self.entry()
		self.entry(running=True)
		# The status goes to the users of the page, and a fresh site has none: the Administrator is left
		# out on purpose. So this test gives the site one such user and looks for the event addressed to them.
		reader = self.page_user()

		self.scheduled()

		(record,) = self.records()
		self.assertEqual(record.outcome, "Success")
		self.assertEqual(
			(record.entries_read, record.timesheets_created, record.skipped_running, record.unmapped),
			(1, 1, 1, 0),
		)
		self.assertIsNone(record.error_code)
		self.assertTrue(self.has_timesheet(finished))
		self.assertIn(reader, {call.kwargs.get("user") for call in self.fetch_events()})

	def test_a_run_is_made_once_the_interval_has_passed(self):
		earlier = self.earlier_run(timedelta(hours=1, minutes=1))
		self.entry()

		self.scheduled()

		names = [record.name for record in self.records()]
		self.assertEqual(len(names), 2)
		self.assertEqual(names[0], earlier)
		self.assertEqual(self.kimai_timesheets(), 1)

	def test_a_refused_token_writes_a_failed_record_and_leaves_the_timesheets_alone(self):
		entry = self.entry(description="Invented first text")
		self.scheduled()
		self.free_lock()
		before = self.timesheet(entry).modified
		self.kimai.update_entry(entry, description="Invented changed text")
		self.settings(api_token=WRONG_TOKEN)
		frappe.db.delete(DETAIL, {"parenttype": DOCTYPE})
		frappe.db.delete(DOCTYPE)
		frappe.db.set_value("Kimai Connection", self.company, "last_fetch", None)

		self.scheduled()

		(record,) = self.records()
		self.assertEqual(record.outcome, "Failed")
		self.assertEqual(record.error_code, ErrorCode.TOKEN_REFUSED.value)
		self.assertTrue(record.error_message)
		for value in record.values():
			self.assertNotIn(WRONG_TOKEN, str(value))
			self.assertNotIn(TOKEN, str(value))
		timesheet = self.timesheet(entry)
		self.assertEqual(timesheet.modified, before)
		self.assertEqual(timesheet.time_logs[0].description, "Invented first text")

	def test_an_unforeseen_error_still_leaves_a_failed_record_and_an_error_log(self):
		errors = frappe.db.count("Error Log", {"method": "Stempelwerk fetch"})
		with patch.object(fetch, "run", side_effect=RuntimeError("invented breakdown")):
			name = fetch.fetch_and_log(self.company)

		# The fetch rolls the transaction back before it writes the record, and with it this test's own setup, so
		# the record is read by its name and not as the only one.
		record = frappe.db.get_value(DOCTYPE, name, LOG_FIELDS, as_dict=True)
		self.assertEqual(record.outcome, "Failed")
		self.assertEqual(record.error_code, "unexpected_error")
		self.assertEqual(frappe.db.count("Error Log", {"method": "Stempelwerk fetch"}), errors + 1)

	# --- one run at a time ----------------------------------------------------------------------------------------

	def test_two_calls_while_the_first_holds_the_lock_make_one_run(self):
		self.entry()

		self.scheduled()
		self.scheduled()

		self.assertEqual(len(self.records()), 1)

	def test_a_run_that_finds_the_lock_taken_records_nothing(self):
		lock = frappe.cache.lock(fetch.lock_key(self.company), timeout=60, blocking=False)
		self.assertTrue(lock.acquire())
		self.addCleanup(lock.release)
		self.entry()

		self.assertIsNone(fetch.fetch_and_log(self.company))

		self.assertEqual(self.records(), [])
		self.assertEqual(self.kimai_timesheets(), 0)
		self.publish.assert_not_called()

	# --- the hook -------------------------------------------------------------------------------------------------

	def test_the_hook_calls_the_scheduled_fetch_every_15_minutes(self):
		self.assertEqual(list(hooks.scheduler_events), ["cron"])
		self.assertEqual(list(hooks.scheduler_events["cron"]), [CRON])
		# The entry of the master data sync stands beside it, in the same cadence (stempelwerk.sync.run.scheduled).
		self.assertEqual(
			hooks.scheduler_events["cron"][CRON], [fetch.SCHEDULED, "stempelwerk.sync.run.scheduled"]
		)
		self.assertEqual(fetch.SCHEDULED, "stempelwerk.kimai.fetch.scheduled")
		# The record comes from sync_jobs, which migrate runs, but whether it is on the site when this test runs
		# depends on the order of the tests: test_install calls after_uninstall, which deletes it through
		# remove_scheduled_jobs and commits, as bench uninstall-app needs. So the test runs Frappe's own sync from
		# the hooks of the site, in its transaction, and looks for the record with the values insert_single_event
		# stores for a cron entry; it skips an entry whose method cannot be imported (scheduled_job_type.py at
		# v16.61.0).
		from frappe.core.doctype.scheduled_job_type.scheduled_job_type import sync_jobs

		sync_jobs()

		job = {"method": fetch.SCHEDULED, "frequency": "Cron", "cron_format": CRON}
		self.assertTrue(frappe.db.exists("Scheduled Job Type", job))
		# bench uninstall-app leaves the record, so the app removes it itself.
		install.remove_scheduled_jobs()
		self.assertFalse(frappe.db.exists("Scheduled Job Type", job))
		self.assertFalse(frappe.db.exists("Scheduled Job Type", {"method": fetch.SCHEDULED}))
