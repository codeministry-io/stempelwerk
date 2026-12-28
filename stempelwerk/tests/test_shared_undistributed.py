"""One Kimai, two companies: an entry of a customer neither of them names is reported and waits untouched."""

from stempelwerk.kimai.fetch_result import Outcome, Reason
from stempelwerk.tests.shared_connections import SharedKimaiCase


class SharedUndistributedTest(SharedKimaiCase):
	def test_it_is_reported_left_alone_and_imported_once_a_connection_names_the_customer(self):
		self.change(self.a, kimai_customers=[])
		entry = self.a.entry()
		for result in self.fetch():
			self.assertEqual((result.counters.undistributed, result.counters.created), (1, 0))
			self.assertEqual(result.outcome, Outcome.SUCCESS)
			(detail,) = [one for one in result.details if one.reason is Reason.UNDISTRIBUTED]
			self.assertIn(str(self.a.kimai_customer), detail.text)
			self.assertIn("Invented Shared Customer a", detail.text)
		self.assertFalse(self.kimai.entry(entry).exported)

		self.change(self.a, kimai_customers=self.rows(self.a.kimai_customer))
		mine, other = self.fetch()
		self.assertEqual((mine.counters.created, mine.counters.undistributed), (1, 0))
		self.assertEqual((other.counters.created, other.counters.undistributed), (0, 0))
		self.assertTrue(self.kimai.entry(entry).exported)

	def test_the_timesheet_of_a_customer_taken_out_of_the_list_stays_as_it_is(self):
		self.change(self.a, mark_after_import=0)
		entry = self.a.entry(description="Invented before")
		self.fetch()
		before = self.timesheet(self.a, entry).as_dict()
		self.change(self.a, kimai_customers=[])
		self.kimai.update_entry(entry, description="Invented after")

		result = self.fetch(self.a)[0]

		self.assertEqual((result.counters.removed, result.counters.undistributed), (0, 1))
		self.assertEqual(self.timesheet(self.a, entry).as_dict(), before)
