"""A submitted Timesheet stays submitted, as ERPNext offers no way back to a draft. While its entry is still in
Kimai's open set it can be billed with ERPNext's own means, so it must never keep data Kimai no longer has. The fetch
cannot edit or delete it; it marks it stale with the reason and clears the mark once Kimai matches it again. The fetch
looks at the Timesheet and at Kimai alone. All data is invented."""

from datetime import datetime, timedelta
from unittest.mock import patch

from stempelwerk.kimai.client import KimaiClient
from stempelwerk.kimai.fetch_result import Outcome, Reason
from stempelwerk.mapping.site import apply_mapping
from stempelwerk.tests import site_data
from stempelwerk.tests.fetch_case import FetchCase
from stempelwerk.timesheet_fields import STALE, Stale


class SubmittedCase(FetchCase):
	"""Two entries of the mapped customer and one of a second customer, fetched as drafts."""

	# The entries stay in Kimai's open set after their import, so that a later fetch reads them again.
	marks_after_import = False

	def setUp(self):
		super().setUp()
		self.settings(start_date="2026-10-01")
		other_customer = site_data.customer(name="Fetch Test Customer B")
		other_project = site_data.project(name="Fetch Test Project B", customer=other_customer)
		kimai_other_customer = self.kimai.add_customer("Invented Customer B Ltd")
		kimai_other_project = self.kimai.add_project("Invented Shop", customer=kimai_other_customer)
		self.map("Customer", kimai_other_customer, other_customer)
		self.map("Project", kimai_other_project, other_project)
		# Each at noon on its own day, so no zone of a test site moves one into another day.
		self.a1 = self.entry(begin=datetime(2026, 11, 3, 12, 0), minutes=50)
		self.a2 = self.entry(begin=datetime(2026, 11, 4, 12, 0), minutes=70)
		self.b1 = self.entry(project=kimai_other_project, begin=datetime(2026, 11, 5, 12, 0), minutes=30)
		self.assertIsNone(self.run_fetch().error_code)
		self.submitted_entries = (self.a1, self.a2)

	def submit(self) -> None:
		"""A person submits the Timesheets of the first customer, as they do before ERPNext bills them."""
		for entry_id in self.submitted_entries:
			self.timesheet(entry_id).submit()
			self.assertEqual(self.timesheet(entry_id).docstatus, 1)

	def stale(self, entry_id: int):
		return self.timesheet(entry_id).get(STALE) or None


class FetchFreedTest(SubmittedCase):
	def details(self, result, entry_id: int) -> list[str]:
		return [d.text for d in result.details if d.entry_id == entry_id and d.reason is Reason.NOT_SAVED]

	def test_a_submitted_timesheet_whose_entry_was_deleted_in_kimai_is_marked_gone(self):
		self.submit()
		hours = self.timesheet(self.a1).time_logs[0].hours
		del self.kimai.entries[self.a1]

		result = self.run_fetch()

		doc = self.timesheet(self.a1)
		self.assertEqual((doc.docstatus, doc.get(STALE)), (1, Stale.GONE))
		self.assertEqual(doc.time_logs[0].hours, hours)
		[text] = self.details(result, self.a1)
		self.assertTrue(text.startswith("stale_gone: "))
		self.assertEqual(result.outcome, Outcome.PARTIAL)
		# The other submitted Timesheet still matches Kimai and carries no mark.
		self.assertIsNone(self.stale(self.a2))

	def test_a_submitted_timesheet_whose_entry_was_made_non_billable_in_kimai_is_marked_gone(self):
		self.submit()
		self.kimai.update_entry(self.a1, billable=False)

		self.run_fetch()

		self.assertEqual(self.stale(self.a1), Stale.GONE)

	def test_a_submitted_timesheet_whose_entry_was_shortened_in_kimai_is_marked_changed(self):
		self.submit()
		stored = self.kimai.entry(self.a1)
		self.kimai.update_entry(self.a1, end=stored.begin + timedelta(minutes=20), duration=20 * 60)

		result = self.run_fetch()

		doc = self.timesheet(self.a1)
		self.assertEqual((doc.docstatus, doc.get(STALE)), (1, Stale.CHANGED))
		[text] = self.details(result, self.a1)
		self.assertTrue(text.startswith("stale_changed: "))

	def test_the_mark_goes_once_kimai_matches_again(self):
		self.submit()
		entry = self.kimai.entries.pop(self.a1)
		self.run_fetch()
		self.assertEqual(self.stale(self.a1), Stale.GONE)
		self.kimai.entries[self.a1] = entry

		result = self.run_fetch()

		self.assertIsNone(self.stale(self.a1))
		self.assertEqual(self.details(result, self.a1), [])

	def test_a_read_that_is_not_clean_marks_nothing_gone(self):
		self.submit()
		del self.kimai.entries[self.a1]
		# A description that is no string makes the entry unreadable for the parser.
		self.kimai.update_entry(self.b1, description=12345)

		self.run_fetch()

		self.assertIsNone(self.stale(self.a1))

	def test_a_submitted_timesheet_is_marked_and_never_removed_or_rewritten(self):
		self.submit()
		del self.kimai.entries[self.a1]
		stored = self.kimai.entry(self.a2)
		self.kimai.update_entry(self.a2, end=stored.begin + timedelta(minutes=20), duration=20 * 60)
		hours = self.timesheet(self.a2).time_logs[0].hours

		result = self.run_fetch()

		self.assertEqual(self.stale(self.a1), Stale.GONE)
		self.assertEqual(self.stale(self.a2), Stale.CHANGED)
		[gone] = self.details(result, self.a1)
		self.assertTrue(gone.startswith("stale_gone: "))
		[changed] = self.details(result, self.a2)
		self.assertTrue(changed.startswith("stale_changed: "))
		self.assertEqual(self.timesheet(self.a2).time_logs[0].hours, hours)
		self.assertEqual(result.counters.removed, 0)

	def test_a_changed_mapping_marks_a_submitted_timesheet_changed(self):
		self.submit()
		other = site_data.activity_type(name="Fetch Test Design")
		self.map("Activity", self.kimai_activity, other)
		apply_mapping(self.company, "Activity", self.kimai_activity)

		self.assertEqual(self.stale(self.a1), Stale.CHANGED)
		self.assertEqual(self.timesheet(self.a1).time_logs[0].activity_type, self.activity_type)


class FetchFreedTwoSidedTest(SubmittedCase):
	"""What a person does with a Timesheet while Kimai answers changes nothing of what the fetch decides: it reads the
	Timesheet and Kimai alone. The person's action is injected into the read of the open set, after the fetch read
	the stored Timesheets."""

	def not_saved(self, result, entry_id: int) -> list[str]:
		return [d.text for d in result.details if d.entry_id == entry_id and d.reason is Reason.NOT_SAVED]

	def fetch_with(self, action):
		"""Run the fetch with `action` done once, when the fetch asks Kimai for the first page of its open set."""
		pages = KimaiClient.timesheet_pages
		done = []

		def timesheet_pages(client, query=None, **options):
			if not done:
				done.append(action())
			return pages(client, query, **options)

		with patch.object(KimaiClient, "timesheet_pages", autospec=True, side_effect=timesheet_pages):
			result = self.run_fetch()
		self.assertEqual(len(done), 1)
		return result

	def test_a_timesheet_submitted_during_the_read_is_left_as_the_person_submitted_it(self):
		hours = {entry_id: self.timesheet(entry_id).time_logs[0].hours for entry_id in self.submitted_entries}

		result = self.fetch_with(self.submit)

		for entry_id in self.submitted_entries:
			doc = self.timesheet(entry_id)
			self.assertEqual((doc.docstatus, doc.get(STALE) or None), (1, None))
			self.assertEqual(doc.time_logs[0].hours, hours[entry_id])
			self.assertEqual(self.not_saved(result, entry_id), [])
		self.assertEqual(result.counters.removed, 0)

	def test_a_submitted_timesheet_whose_entry_left_kimai_is_still_marked_gone_after_a_quiet_read(self):
		self.submit()
		del self.kimai.entries[self.a1]

		result = self.fetch_with(lambda: None)

		self.assertEqual(self.stale(self.a1), Stale.GONE)
		[text] = self.not_saved(result, self.a1)
		self.assertTrue(text.startswith("stale_gone: "))
		self.assertIsNone(self.stale(self.a2))
