"""The scheduler queues one job per connection that is due, and a Kimai that does not answer fails its own run alone.
All data is invented."""

from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime

from stempelwerk.kimai import fetch
from stempelwerk.tests.two_connections import TwoConnectionsCase


class ConnectionScheduleTest(TwoConnectionsCase):
	def queued(self) -> list[str]:
		with patch.object(frappe, "enqueue") as enqueue:
			fetch.scheduled()
		ids = [call.kwargs["job_id"] for call in enqueue.call_args_list]
		self.assertEqual(len(ids), len(set(ids)))
		return sorted(call.kwargs["company"] for call in enqueue.call_args_list)

	def test_each_connection_that_is_due_gets_a_job_of_its_own(self):
		self.assertEqual(self.queued(), sorted([self.a.company, self.b.company]))
		self.change(self.b, enabled=0)
		self.assertEqual(self.queued(), [self.a.company])

	def test_the_interval_counts_from_the_last_fetch_of_the_same_connection(self):
		fetch.fetch_and_log(self.a.company)
		self.assertEqual(self.queued(), [self.b.company])
		started = add_to_date(now_datetime(), hours=-1)
		frappe.db.set_value("Kimai Connection", self.a.company, "last_fetch", started)
		self.assertEqual(self.queued(), sorted([self.a.company, self.b.company]))

	def test_a_kimai_that_does_not_answer_fails_its_own_run_alone(self):
		self.network.down(self.a.kimai)
		for side in self.sides:
			side.entry(id=100)
			fetch.fetch_and_log(side.company)
		logs = frappe.get_all("Kimai Fetch Log", fields=["company", "provider", "outcome"])
		self.assertEqual(
			{(log.company, log.provider, log.outcome) for log in logs},
			{(self.a.company, "Kimai", "Failed"), (self.b.company, "Kimai", "Success")},
		)
		self.assertEqual([len(self.timesheets(side)) for side in self.sides], [0, 1])
		states = [
			frappe.db.get_value("Kimai Connection", side.company, ["last_outcome", "last_fetch"])
			for side in self.sides
		]
		self.assertEqual([outcome for outcome, _at in states], ["Failed", "Success"])
		self.assertTrue(all(at for _outcome, at in states))

	def test_a_running_fetch_holds_back_only_its_own_connection(self):
		lock = frappe.cache.lock(fetch.lock_key(self.a.company), timeout=60, blocking=False)
		self.assertTrue(lock.acquire())
		self.addCleanup(lock.release)
		self.assertIsNone(fetch.fetch_and_log(self.a.company))
		self.assertIsNotNone(fetch.fetch_and_log(self.b.company))
