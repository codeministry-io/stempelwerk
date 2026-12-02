"""Switching the export mark later. Switched on after entries were imported without it, the next fetch marks those
entries too, as far as Kimai still shows them open: drafts and submitted Timesheets that match Kimai alike. Switched
off after entries were marked, the marks that are set stay: nothing is taken back, nothing pending is caught up while
it is off, and no marked Timesheet is removed."""

from stempelwerk.tests.test_export_switches import SwitchCase
from stempelwerk.timesheet_fields import STALE, Stale


class SwitchOnLaterTest(SwitchCase):
	def imported_while_off(self, count: int = 2) -> list[int]:
		self.switch(mark=False, release=True)
		ids = [self.entry() for _ in range(count)]
		result = self.run_fetch()
		self.assertEqual((result.counters.created, result.counters.marked), (count, 0))
		for entry_id in ids:
			self.assertFalse(self.exported(entry_id))
		return ids

	def on(self) -> None:
		self.switch(mark=True, release=True)
		self.kimai.requests.clear()

	def assert_marked(self, entry_id: int):
		self.assertTrue(self.exported(entry_id))
		self.assertIsNotNone(self.exported_at(entry_id))
		self.assertEqual(self.pending(entry_id), 0)

	def test_the_next_fetch_marks_the_entries_imported_before_the_mark_was_switched_on(self):
		ids = self.imported_while_off()
		names = {entry_id: self.name_of(entry_id) for entry_id in ids}
		self.on()
		new = self.entry()

		result = self.run_fetch()

		self.assertIsNone(result.error_code)
		self.assertEqual(
			(
				result.counters.created,
				result.counters.unchanged,
				result.counters.marked,
				result.counters.export_pending,
			),
			(1, 2, 3, 0),
		)
		for entry_id in (*ids, new):
			self.assert_marked(entry_id)
			self.assertEqual((self.reads(entry_id), self.toggles(entry_id)), (1, 1))
		self.assertEqual({entry_id: self.name_of(entry_id) for entry_id in ids}, names)

	def test_the_fetches_after_that_leave_the_marked_timesheets_alone(self):
		ids = self.imported_while_off()
		self.on()
		self.run_fetch()
		self.kimai.requests.clear()

		result = self.run_fetch()

		self.assertEqual(
			(result.counters.read, result.counters.created, result.counters.removed, result.counters.marked),
			(0, 0, 0, 0),
		)
		self.assertEqual(self.kimai_timesheets(), 2)
		self.assertEqual(self.writes(), [])
		for entry_id in ids:
			self.assert_marked(entry_id)

	def test_a_submitted_timesheet_that_matches_its_open_entry_is_marked_as_well(self):
		submitted, draft = self.imported_while_off()
		self.timesheet(submitted).submit()
		self.on()

		result = self.run_fetch()

		self.assertIsNone(result.error_code)
		self.assertEqual((result.counters.marked, result.counters.export_pending), (2, 0))
		self.assert_marked(submitted)
		self.assert_marked(draft)
		doc = self.timesheet(submitted)
		self.assertEqual(doc.docstatus, 1)
		self.assertFalse(doc.get(STALE))

	def test_a_submitted_timesheet_that_no_longer_matches_kimai_stays_open_there_and_reported(self):
		submitted, draft = self.imported_while_off()
		self.timesheet(submitted).submit()
		self.kimai.update_entry(submitted, description="Invented second text")
		self.on()

		result = self.run_fetch()

		self.assertEqual((result.counters.marked, result.counters.not_saved), (1, 1))
		self.assertFalse(self.exported(submitted))
		self.assertEqual(self.pending(submitted), 0)
		self.assertEqual(self.timesheet(submitted).get(STALE), Stale.CHANGED)
		self.assertEqual(self.toggles(submitted), 0)
		self.assert_marked(draft)

	def test_a_mark_kimai_refuses_after_the_switch_is_pending_and_caught_up_by_the_fetch_after_it(self):
		ids = self.imported_while_off()
		self.on()
		self.kimai.revoke("edit_export_other_timesheet")

		refused = self.run_fetch()
		self.kimai.grant("edit_export_other_timesheet")
		result = self.run_fetch()

		self.assertEqual((refused.counters.marked, refused.counters.export_pending), (0, 2))
		self.assert_caught_up(result, 2, 0)
		for entry_id in ids:
			self.assert_marked(entry_id)

	def test_an_entry_that_left_the_open_set_before_the_switch_is_not_marked(self):
		gone, stays = self.imported_while_off()
		# No longer billable: Kimai does not show it open any more.
		self.kimai.update_entry(gone, billable=False)
		self.on()

		result = self.run_fetch()

		self.assertEqual((result.counters.marked, result.counters.removed), (1, 1))
		self.assertFalse(self.exported(gone))
		self.assertFalse(self.has_timesheet(gone))
		self.assertEqual((self.reads(gone), self.toggles(gone)), (0, 0))
		self.assert_marked(stays)


class SwitchOffLaterTest(SwitchCase):
	def marked_while_on(self, count: int = 2) -> list[int]:
		self.switch(mark=True, release=True)
		ids = [self.entry() for _ in range(count)]
		result = self.run_fetch()
		self.assertEqual((result.counters.created, result.counters.marked), (count, count))
		return ids

	def off(self) -> None:
		self.switch(mark=False, release=True)
		self.kimai.requests.clear()

	def test_the_marks_that_are_set_stay_and_their_timesheets_with_them(self):
		ids = self.marked_while_on()
		times = {entry_id: self.exported_at(entry_id) for entry_id in ids}
		self.off()

		first = self.run_fetch()
		second = self.run_fetch()

		for result in (first, second):
			self.assertIsNone(result.error_code)
			self.assertEqual(
				(result.counters.read, result.counters.removed, result.counters.marked), (0, 0, 0)
			)
		for entry_id in ids:
			self.assertTrue(self.exported(entry_id))
			self.assertTrue(self.has_timesheet(entry_id))
			self.assertEqual(self.exported_at(entry_id), times[entry_id])
			self.assertFalse(self.timesheet(entry_id).get(STALE))
		self.assertEqual(self.writes(), [])
		self.assertEqual(self.entry_requests(), [])

	def test_saving_the_switch_itself_sends_nothing_to_kimai(self):
		ids = self.marked_while_on()
		self.kimai.requests.clear()

		self.switch(mark=False, release=True)
		self.switch(mark=True, release=True)

		self.assertEqual(self.kimai.requests, [])
		for entry_id in ids:
			self.assertTrue(self.exported(entry_id))

	def test_entries_imported_while_off_stay_open_beside_the_marked_ones(self):
		marked = self.marked_while_on()
		self.off()
		new = self.entry()

		result = self.run_fetch()

		self.assertEqual((result.counters.created, result.counters.marked), (1, 0))
		self.assertFalse(self.exported(new))
		for entry_id in marked:
			self.assertTrue(self.exported(entry_id))
		self.assertEqual(self.kimai_timesheets(), 3)

	def test_a_mark_kimai_holds_but_the_site_could_not_note_stays_pending_while_off_and_is_noted_when_on_again(
		self,
	):
		self.switch(mark=True, release=True)
		entry_id, other = self.stored_pending()
		# Kimai took the mark although the site could not write that down.
		self.kimai.update_entry(entry_id, exported=True)
		self.off()

		result = self.run_fetch()

		self.assertEqual((result.counters.export_caught_up, result.counters.export_pending), (0, 0))
		self.assertTrue(self.has_timesheet(entry_id))
		self.assertEqual(self.pending(entry_id), 1)
		self.assertIsNone(self.exported_at(entry_id))
		self.assertTrue(self.exported(entry_id))
		# The other one is open in Kimai: its flag went with the fetch that read it there.
		self.assertEqual(self.pending(other), 0)
		self.assertEqual(self.writes(), [])

		self.switch(mark=True, release=True)
		result = self.run_fetch()

		self.assertEqual((result.counters.export_caught_up, result.counters.marked), (1, 1))
		for marked in (entry_id, other):
			self.assertTrue(self.exported(marked))
			self.assertEqual(self.pending(marked), 0)
			self.assertIsNotNone(self.exported_at(marked))
		self.assertEqual(self.toggles(entry_id), 0)
