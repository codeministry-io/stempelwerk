"""A Timesheet that left its invoice stays submitted, as ERPNext offers no way back to a draft: after a run is undone
or a draft deleted by hand, and after its invoice is cancelled. Such a "freed" Timesheet is billable again, so it must
never keep data Kimai no longer has. The fetch cannot edit or delete it; it marks it stale with the reason, which
leaves it out of billing, and clears the mark once Kimai matches it again. A Timesheet that a draft or submitted
invoice lists is left as it is and a difference only reported. All data is invented."""

from datetime import timedelta

import frappe

from stempelwerk.kimai.fetch_result import Outcome, Reason
from stempelwerk.mapping.site import apply_mapping
from stempelwerk.tests import site_data
from stempelwerk.tests.draft_case import DraftCase
from stempelwerk.timesheet_fields import STALE, Stale


class FetchFreedTest(DraftCase):
	def undo(self) -> None:
		"""A draft with the entries of customer A, then deleted as undoing its run does (billing.batch.undo)."""
		invoice = self.create()
		self.assertEqual(self.docstatus(self.a1), 1)
		frappe.delete_doc("Sales Invoice", invoice, ignore_permissions=True)

	def stale(self, entry_id: int):
		return self.timesheet(entry_id).get(STALE) or None

	def details(self, result, entry_id: int) -> list[str]:
		return [d.text for d in result.details if d.entry_id == entry_id and d.reason is Reason.NOT_SAVED]

	def test_an_entry_deleted_in_kimai_after_an_undo_is_marked_gone(self):
		self.undo()
		hours = self.timesheet(self.a1).time_logs[0].hours
		del self.kimai.entries[self.a1]

		result = self.run_fetch()

		doc = self.timesheet(self.a1)
		self.assertEqual((doc.docstatus, doc.get(STALE)), (1, Stale.GONE))
		self.assertEqual(doc.time_logs[0].hours, hours)
		[text] = self.details(result, self.a1)
		self.assertTrue(text.startswith("stale_gone: "))
		self.assertEqual(result.outcome, Outcome.PARTIAL)
		# The other entry of the undone draft still matches Kimai and stays billable.
		self.assertIsNone(self.stale(self.a2))

	def test_an_entry_made_non_billable_in_kimai_after_an_undo_is_marked_gone(self):
		self.undo()
		self.kimai.update_entry(self.a1, billable=False)

		self.run_fetch()

		self.assertEqual(self.stale(self.a1), Stale.GONE)

	def test_an_entry_shortened_in_kimai_after_an_undo_is_marked_changed(self):
		self.undo()
		stored = self.kimai.entry(self.a1)
		self.kimai.update_entry(self.a1, end=stored.begin + timedelta(minutes=20), duration=20 * 60)

		result = self.run_fetch()

		doc = self.timesheet(self.a1)
		self.assertEqual((doc.docstatus, doc.get(STALE)), (1, Stale.CHANGED))
		[text] = self.details(result, self.a1)
		self.assertTrue(text.startswith("stale_changed: "))

	def test_the_mark_goes_once_kimai_matches_again(self):
		self.undo()
		entry = self.kimai.entries.pop(self.a1)
		self.run_fetch()
		self.assertEqual(self.stale(self.a1), Stale.GONE)
		self.kimai.entries[self.a1] = entry

		result = self.run_fetch()

		self.assertIsNone(self.stale(self.a1))
		self.assertEqual(self.details(result, self.a1), [])

	def test_a_read_that_is_not_clean_marks_nothing_gone(self):
		self.undo()
		del self.kimai.entries[self.a1]
		# A description that is no string makes the entry unreadable for the parser.
		self.kimai.update_entry(self.b1, description=12345)

		self.run_fetch()

		self.assertIsNone(self.stale(self.a1))

	def test_a_timesheet_on_a_draft_invoice_is_left_alone(self):
		self.create()
		del self.kimai.entries[self.a1]
		stored = self.kimai.entry(self.a2)
		self.kimai.update_entry(self.a2, end=stored.begin + timedelta(minutes=20), duration=20 * 60)

		result = self.run_fetch()

		self.assertIsNone(self.stale(self.a1))
		self.assertIsNone(self.stale(self.a2))
		[text] = self.details(result, self.a2)
		self.assertTrue(text.startswith("billed_changed: "))
		self.assertEqual(result.counters.removed, 0)

	def test_a_changed_mapping_marks_a_freed_timesheet_changed(self):
		self.undo()
		other = site_data.activity_type(name="Fetch Test Design")
		self.map("Activity", self.kimai_activity, other)
		apply_mapping("Activity", self.kimai_activity)

		self.assertEqual(self.stale(self.a1), Stale.CHANGED)
		self.assertEqual(self.timesheet(self.a1).time_logs[0].activity_type, self.activity_type)
