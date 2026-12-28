"""The lock of the master data sync outlives the job that holds it, whatever timeout the site gives its queues.

A site may raise the timeout of a queue in its configuration (`workers`, read by get_queues_timeout,
frappe/utils/background_jobs.py:54-73 at v16.61.0). A lock that expired while its run still worked would let a
second run start beside it, and the two could create the same record twice. So the lifetime of the lock follows the
longest timeout a job of the sync may have, with a margin, and is never shorter than 15 minutes. All data is
invented."""

from unittest.mock import patch

import frappe

from stempelwerk.sync import reconcile, rules, run
from stempelwerk.tests import site_data
from stempelwerk.tests.test_sync_update import SyncedCase

QUEUES = "frappe.utils.background_jobs.get_queues_timeout"


class LockTimeTest(SyncedCase):
	def lifetime_seen_by(self, target, name: str, start) -> int:
		"""The seconds the lock has left to live at the moment the work under it begins."""
		seen = []
		work = getattr(target, name)

		def watched(*arguments, **named):
			seen.append(frappe.cache.execute_command("TTL", run.lock_key(self.company)))
			return work(*arguments, **named)

		with patch.object(target, name, watched):
			start()
		(seconds,) = seen
		return seconds

	def test_with_the_timeouts_frappe_ships_the_lock_lives_fifteen_minutes(self):
		site_data.customer("Invented Customer Under A Short Lock Ltd")

		seconds = self.lifetime_seen_by(run, "run", lambda: run.run_locked(self.company))

		self.assertTrue(rules.LOCK_FLOOR - 5 <= seconds <= rules.LOCK_FLOOR, seconds)

	def test_a_site_that_gives_a_queue_an_hour_gets_a_lock_that_outlives_the_hour(self):
		site_data.customer("Invented Customer Under A Long Lock Ltd")

		with patch(QUEUES, return_value={"short": 300, "default": 3600, "long": 1500}):
			seconds = self.lifetime_seen_by(run, "run", lambda: run.run_locked(self.company))

		self.assertGreater(seconds, 3600)
		self.assertFalse(frappe.cache.lock(run.lock_key(self.company)).locked())

	def test_the_lock_of_a_reconciliation_outlives_a_request_the_site_lets_take_longer(self):
		site_data.customer("Invented Customer Reconciled Under A Long Lock Ltd")

		with patch.object(reconcile, "request_seconds", return_value=1800.0):
			seconds = self.lifetime_seen_by(
				reconcile, "_carry_out", lambda: reconcile.carry_out(self.company)
			)

		self.assertGreater(seconds, 1800)
