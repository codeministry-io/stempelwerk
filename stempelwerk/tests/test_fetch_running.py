"""A running entry has no end and no final duration: the fetch skips it, counts it, and takes it once it is stopped."""

from datetime import timedelta

from stempelwerk.tests.fetch_case import FetchCase


class FetchRunningTest(FetchCase):
	def test_a_running_entry_is_skipped_and_counted(self):
		finished = self.entry()
		running = self.entry(running=True)

		result = self.run_fetch()

		self.assertTrue(self.has_timesheet(finished))
		self.assertFalse(self.has_timesheet(running))
		self.assertEqual((result.counters.created, result.counters.skipped_running), (1, 1))
		self.assertIsNone(result.error_code)

	def test_a_stopped_entry_is_fetched_on_the_next_run(self):
		running = self.entry(running=True)
		self.run_fetch()
		stored = self.kimai.entry(running)
		self.kimai.update_entry(running, end=stored.begin + timedelta(minutes=45), duration=45 * 60)

		result = self.run_fetch()

		self.assertTrue(self.has_timesheet(running))
		self.assertAlmostEqual(self.timesheet(running).time_logs[0].hours, 0.75, places=6)
		self.assertEqual((result.counters.created, result.counters.skipped_running), (1, 0))

	def test_more_running_entries_than_pages_are_counted_from_one_request(self):
		# One page per running entry would pass the client's page limit; the count reads one header instead.
		for _ in range(250):
			self.entry(running=True)
		self.entry()

		result = self.run_fetch()

		self.assertIsNone(result.error_code)
		self.assertEqual((result.counters.created, result.counters.skipped_running), (1, 250))
		counted = [r for r in self.kimai.requests if r.params.get("active") in {"1", "true"}]
		self.assertEqual(len(counted), 1)

	def test_no_running_entry_counts_none(self):
		self.entry()

		self.assertEqual(self.run_fetch().counters.skipped_running, 0)
