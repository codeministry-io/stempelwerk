"""The timeout of the queue leaves a run of the master data sync wherever it comes up: while the mapping the run
wrote resolves the Timesheets that waited for it, while the record of a broken run is written, and while the lock
is freed. All data is invented."""

from datetime import UTC, datetime
from unittest.mock import patch

import frappe
from frappe.utils.background_jobs import JobTimeoutException

from stempelwerk.kimai import fetch
from stempelwerk.sync import run
from stempelwerk.tests.fake_kimai import DEFAULT_PERMISSIONS, SYNC_PERMISSIONS
from stempelwerk.tests.fetch_case import FetchCase
from stempelwerk.tests.test_sync_switch import ALL, NOTE
from stempelwerk.timesheet_fields import MISSING_PART, STATE

MAPPING = "Kimai Mapping"
LOG = "Kimai Sync Log"
TIMEOUT = JobTimeoutException("Task exceeded maximum timeout value (300 seconds)")


class Lock:
	"""A lock whose release fails."""

	def __init__(self, error: Exception):
		self.error = error

	def release(self) -> None:
		raise self.error


class QueueTimeoutPassesTest(FetchCase):
	marks_after_import = False

	def setUp(self):
		super().setUp()
		frappe.db.delete(LOG)
		self.addCleanup(frappe.cache.delete_value, run.LOCK)

	def test_the_timeout_while_a_waiting_timesheet_is_resolved_leaves_the_run(self):
		self.kimai.permissions |= DEFAULT_PERMISSIONS | SYNC_PERMISSIONS
		self.unmap("Customer", self.kimai_customer)
		entry = self.entry()
		self.assertIsNone(self.run_fetch().error_code)
		self.kimai.customer(self.kimai_customer).name = frappe.db.get_value(
			"Customer", self.customer, "customer_name"
		)
		frappe.db.delete(NOTE)
		self.settings(sync_customers=ALL)
		frappe.get_doc("Customer", self.customer).save(ignore_permissions=True)

		with (
			patch.object(fetch, "write_resolution", side_effect=TIMEOUT),
			self.assertRaises(JobTimeoutException),
		):
			run.job()

		# What the note wrote is taken back with the timeout: no mapping, the Timesheet as it was, the note kept.
		self.assertFalse(frappe.db.exists(MAPPING, f"Customer-{self.kimai_customer}"))
		waiting = self.timesheet(entry)
		self.assertEqual((waiting.get(STATE), waiting.get(MISSING_PART)), ("Unmapped", "Customer"))
		self.assertEqual(frappe.db.count(NOTE), 1)
		self.assertFalse(frappe.cache.lock(run.lock_key()).locked())
		(log,) = frappe.get_all(LOG, fields=["status", "error_code"])
		self.assertEqual((log.status, log.error_code), ("Failed", "job_timeout"))

	def test_the_timeout_while_the_record_of_a_broken_run_is_written_is_not_left_to_the_error_log(self):
		with patch.object(run, "_store", side_effect=TIMEOUT), self.assertRaises(JobTimeoutException):
			run._broken(datetime.now(UTC), [], "unexpected_error")

	def test_a_record_of_a_broken_run_that_cannot_be_written_for_another_reason_raises_nothing(self):
		with (
			patch.object(run, "_store", side_effect=RuntimeError("invented")),
			patch.object(run, "_log_error"),
		):
			run._broken(datetime.now(UTC), [], "unexpected_error")

	def test_the_timeout_while_the_lock_is_freed_is_not_swallowed(self):
		with self.assertRaises(JobTimeoutException):
			run._release(Lock(TIMEOUT))

	def test_a_lock_that_refuses_its_release_for_another_reason_raises_nothing(self):
		run._release(Lock(RuntimeError("the lock expired")))
