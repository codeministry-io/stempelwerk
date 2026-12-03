"""With the export mark switched off, an entry stays in Kimai's open set after its import, and every fetch follows it
there: a repeated fetch creates nothing twice, takes over what changed in Kimai and removes the draft of an entry that
was deleted there. That holds as well for an entry that carries a pending flag or the time of a mark from the days
the mark was switched on, once a fetch has read it in the open set; what Kimai does not show open stays as it is."""

import frappe

from stempelwerk.tests.test_export_switches import SwitchCase
from stempelwerk.timesheet_fields import KIMAI_ID, STALE, Stale


class FetchMarkOffTest(SwitchCase):
	def setUp(self):
		super().setUp()
		self.switch(mark=False, release=True)

	def duplicates(self) -> int:
		"""How many Timesheets share their Kimai id with another one."""
		ids = frappe.get_all("Timesheet", filters={KIMAI_ID: ["is", "set"]}, pluck=KIMAI_ID)
		return len(ids) - len(set(ids))

	def test_a_repeated_fetch_creates_nothing_twice(self):
		ids = [self.entry(), self.entry(), self.entry()]
		first = self.run_fetch()
		names = {entry_id: self.name_of(entry_id) for entry_id in ids}

		second = self.run_fetch()
		third = self.run_fetch()

		self.assertEqual(first.counters.created, 3)
		for result in (second, third):
			self.assertIsNone(result.error_code)
			self.assertEqual(
				(
					result.counters.read,
					result.counters.created,
					result.counters.updated,
					result.counters.unchanged,
				),
				(3, 0, 0, 3),
			)
		self.assertEqual(self.kimai_timesheets(), 3)
		self.assertEqual(self.duplicates(), 0)
		self.assertEqual({entry_id: self.name_of(entry_id) for entry_id in ids}, names)

	def test_a_change_in_kimai_brings_the_draft_up_to_date(self):
		entry_id = self.entry(description="Invented first text", minutes=60)
		self.run_fetch()
		name = self.name_of(entry_id)
		self.kimai.update_entry(entry_id, description="Invented second text")

		result = self.run_fetch()

		doc = self.timesheet(entry_id)
		self.assertEqual(doc.name, name)
		self.assertEqual(doc.time_logs[0].description, "Invented second text")
		self.assertEqual((result.counters.updated, result.counters.created), (1, 0))
		self.assertEqual(self.duplicates(), 0)

	def test_a_deletion_in_kimai_removes_the_draft(self):
		entry_id, stays = self.entry(), self.entry()
		self.run_fetch()
		del self.kimai.entries[entry_id]

		result = self.run_fetch()

		self.assertIsNone(result.error_code)
		self.assertEqual((result.counters.removed, result.counters.not_saved), (1, 0))
		self.assertFalse(self.has_timesheet(entry_id))
		self.assertTrue(self.has_timesheet(stays))

	def test_a_change_and_a_deletion_between_two_fetches_leave_one_timesheet_per_open_entry(self):
		changed, deleted, untouched = (
			self.entry(description="Invented first text"),
			self.entry(),
			self.entry(),
		)
		self.run_fetch()
		self.kimai.update_entry(changed, description="Invented second text")
		del self.kimai.entries[deleted]
		new = self.entry()

		result = self.run_fetch()
		again = self.run_fetch()

		self.assertEqual(
			(
				result.counters.created,
				result.counters.updated,
				result.counters.unchanged,
				result.counters.removed,
			),
			(1, 1, 1, 1),
		)
		self.assertEqual((again.counters.created, again.counters.updated, again.counters.removed), (0, 0, 0))
		self.assertEqual(self.kimai_timesheets(), 3)
		self.assertEqual(self.duplicates(), 0)
		for entry_id in (changed, untouched, new):
			self.assertTrue(self.has_timesheet(entry_id))
		self.assertEqual(self.writes(), [])

	def test_a_flag_left_pending_is_dropped_once_the_entry_is_read_in_the_open_set_and_the_draft_is_followed(
		self,
	):
		self.switch(mark=True, release=True)
		entry_id, other = self.stored_pending()
		self.switch(mark=False, release=True)

		result = self.run_fetch()

		self.assertIsNone(result.error_code)
		self.assertEqual((result.counters.unchanged, result.counters.export_pending), (2, 0))
		self.assertEqual((self.pending(entry_id), self.pending(other)), (0, 0))
		self.assertIsNone(self.exported_at(entry_id))

		del self.kimai.entries[entry_id]
		self.kimai.update_entry(other, description="Invented second text")
		result = self.run_fetch()

		self.assertEqual((result.counters.removed, result.counters.updated), (1, 1))
		self.assertFalse(self.has_timesheet(entry_id))
		self.assertEqual(self.timesheet(other).time_logs[0].description, "Invented second text")
		self.assertEqual(self.writes(), [])

	def test_the_time_of_a_mark_is_dropped_once_the_entry_is_back_in_the_open_set_and_the_draft_is_followed(
		self,
	):
		self.switch(mark=True, release=True)
		entry_id = self.imported()
		self.assertIsNotNone(self.exported_at(entry_id))
		self.switch(mark=False, release=True)
		# Someone took the mark back in Kimai and changed the entry.
		self.kimai.update_entry(entry_id, exported=False, description="Invented second text")

		result = self.run_fetch()

		self.assertEqual((result.counters.updated, result.counters.created), (1, 0))
		self.assertIsNone(self.exported_at(entry_id))
		self.assertEqual(self.pending(entry_id), 0)
		self.assertEqual(self.timesheet(entry_id).time_logs[0].description, "Invented second text")

		del self.kimai.entries[entry_id]
		result = self.run_fetch()

		self.assertEqual(result.counters.removed, 1)
		self.assertFalse(self.has_timesheet(entry_id))
		self.assertEqual(self.writes(), [])

	def test_a_timesheet_whose_entry_kimai_does_not_show_open_keeps_its_mark_and_is_not_removed(self):
		self.switch(mark=True, release=True)
		marked = self.imported()
		pending, _other = self.stored_pending()
		# Kimai took the mark of this one although the site could not write that down.
		self.kimai.update_entry(pending, exported=True)
		self.switch(mark=False, release=True)
		self.kimai.requests.clear()

		result = self.run_fetch()

		self.assertIsNone(result.error_code)
		self.assertEqual(result.counters.removed, 0)
		self.assertTrue(self.has_timesheet(marked))
		self.assertIsNotNone(self.exported_at(marked))
		self.assertTrue(self.has_timesheet(pending))
		self.assertEqual(self.pending(pending), 1)
		self.assertEqual(self.entry_requests(), [])

	def test_a_submitted_timesheet_read_in_the_open_set_drops_its_flag_and_is_marked_stale_when_its_entry_goes(
		self,
	):
		self.switch(mark=True, release=True)
		entry_id, _other = self.stored_pending()
		self.timesheet(entry_id).submit()
		self.switch(mark=False, release=True)

		self.run_fetch()

		self.assertEqual(self.pending(entry_id), 0)

		del self.kimai.entries[entry_id]
		result = self.run_fetch()

		self.assertEqual(result.counters.removed, 0)
		doc = self.timesheet(entry_id)
		self.assertEqual((doc.docstatus, doc.get(STALE)), (1, Stale.GONE))
