"""An entry is marked as exported only while Kimai still shows what its Timesheet was stored from. The mark locks an
entry in Kimai and takes it out of the open set, so an entry edited between the read of the open set and its mark
would be locked with values the Timesheet does not hold, and no later fetch would read it again. Such an entry is
left without the mark and without the pending flag: it is in Kimai's open set, where the next fetch reads it, brings
its Timesheet up to date and marks it then. That holds after an import, for a mark caught up by a later run, and for
a submitted Timesheet that gets its mark after the mark was switched on. The run counts such an entry under a counter
of its own and names it in a detail, in either round, so a run that marked nothing says why."""

from datetime import timedelta

import frappe

from stempelwerk.kimai.fetch_result import Outcome, Reason
from stempelwerk.stempelwerk.doctype.kimai_fetch_log.kimai_fetch_log import store
from stempelwerk.tests.test_export_switches import SwitchCase
from stempelwerk.timesheet_fields import REFERENCES, STALE, Stale, load_references


class ExportChangedTest(SwitchCase):
	def edit_after_the_open_set_is_read(self, entry_id: int, **changes) -> None:
		"""Someone edits the entry in Kimai after the run read the open set and before it marks: the edit happens
		when the run counts the running entries, its last request before it writes (the first request for page 1 is
		the read of the open set, the second one that count)."""
		self.kimai.before_page(
			1, lambda fake: fake.before_page(1, lambda fake: fake.update_entry(entry_id, **changes))
		)

	def longer(self, entry_id: int) -> dict:
		"""The entry lasting half an hour longer, as an edit of its end in Kimai would leave it."""
		entry = self.kimai.entry(entry_id)
		return {"end": entry.end + timedelta(minutes=30), "duration": entry.duration + 1800}

	def seconds(self, entry_id: int) -> int:
		return load_references(self.timesheet(entry_id).get(REFERENCES)).seconds

	def export_details(self, result) -> list[tuple[int, str]]:
		return [
			(detail.entry_id, detail.text.split(":")[0])
			for detail in result.details
			if detail.reason is Reason.EXPORT
		]

	def assert_unmarked(self, entry_id: int):
		self.assertFalse(self.exported(entry_id))
		self.assertEqual(self.toggles(entry_id), 0)
		self.assertEqual(self.pending(entry_id), 0)
		self.assertIsNone(self.exported_at(entry_id))

	def test_an_entry_edited_between_the_read_and_the_mark_is_not_marked_and_the_next_fetch_updates_and_marks_it(
		self,
	):
		edited, untouched = self.entry(), self.entry()
		self.edit_after_the_open_set_is_read(edited, **self.longer(edited))

		result = self.run_fetch()

		# The Timesheet holds what the run read, Kimai the edit: the entry is read once more and left alone.
		self.assertIsNone(result.error_code)
		self.assertEqual(self.seconds(edited), 3600)
		self.assertEqual(self.reads(edited), 1)
		self.assert_unmarked(edited)
		self.assertTrue(self.exported(untouched))
		self.assertEqual((result.counters.created, result.counters.marked), (2, 1))
		self.assertEqual(result.counters.export_pending, 0)
		self.assertEqual(self.export_details(result), [(edited, "entry_changed")])
		# Counted on its own, and no failure: the entry is in the open set, where the next fetch reads it.
		self.assertEqual((result.counters.export_changed, result.counters.export_caught_up), (1, 0))
		self.assertEqual(result.outcome, Outcome.SUCCESS)
		record = frappe.get_doc("Kimai Fetch Log", store(result, self.company))
		self.assertEqual((record.outcome, record.entries_marked, record.exports_changed), ("Success", 1, 1))
		self.assertEqual(
			[(row.entry_id, row.reason, row.text.split(":")[0]) for row in record.details],
			[(edited, "Export mark", "entry_changed")],
		)

		self.kimai.requests.clear()
		second = self.run_fetch()

		# The entry stayed in the open set, so the next run read it, updated the Timesheet and marked it.
		self.assertEqual(self.seconds(edited), 5400)
		self.assertAlmostEqual(self.timesheet(edited).time_logs[0].hours, 1.5)
		self.assertTrue(self.exported(edited))
		self.assertEqual((self.pending(edited), self.toggles(edited)), (0, 1))
		self.assertIsNotNone(self.exported_at(edited))
		self.assertEqual((second.counters.updated, second.counters.marked), (1, 1))
		self.assertEqual(self.export_details(second), [])
		self.assertEqual(second.counters.export_changed, 0)
		self.assertEqual(self.kimai_timesheets(), 2)

	def test_each_value_the_timesheet_holds_keeps_an_edited_entry_from_being_marked(self):
		other = self.kimai.add_activity("Invented Review")
		self.map("Activity", other, self.activity_type)
		begin = self.kimai.entry(self.entry()).begin
		edits = {
			"begin": lambda entry: {"begin": entry.begin + timedelta(minutes=15)},
			"description": lambda entry: {"description": "Invented second text"},
			"activity": lambda entry: {"activity": other},
			"break": lambda entry: {"break_seconds": 600},
			"reported duration": lambda entry: {"duration": entry.duration + 60},
		}
		ids = {}
		for number, (name, edit) in enumerate(edits.items(), start=1):
			entry_id = self.entry(begin=begin + timedelta(days=number))
			ids[name] = entry_id
			self.kimai.before_page(
				1,
				lambda fake, entry_id=entry_id, edit=edit: fake.before_page(
					1, lambda fake: fake.update_entry(entry_id, **edit(fake.entry(entry_id)))
				),
			)

		result = self.run_fetch()

		for name, entry_id in ids.items():
			with self.subTest(edited=name):
				self.assert_unmarked(entry_id)
		self.assertEqual(result.counters.marked, 1)
		self.assertEqual(
			sorted(self.export_details(result)), sorted((i, "entry_changed") for i in ids.values())
		)
		self.assertEqual((result.counters.export_changed, result.counters.export_pending), (len(ids), 0))

	def test_a_pending_mark_is_not_caught_up_for_an_entry_edited_since_and_the_same_run_updates_and_marks_it(
		self,
	):
		edited, untouched = self.stored_pending()
		self.kimai.update_entry(edited, **self.longer(edited))

		result = self.run_fetch()

		# The catch-up read the entry, found it changed and sent no toggle for the old values; the read of the open
		# set then brought the Timesheet up to date, and the mark followed for what the Timesheet holds now.
		self.assertIsNone(result.error_code)
		self.assertEqual(self.seconds(edited), 5400)
		self.assertTrue(self.exported(edited))
		self.assertEqual((self.reads(edited), self.toggles(edited)), (2, 1))
		self.assertEqual(self.pending(edited), 0)
		self.assertIsNotNone(self.exported_at(edited))
		self.assertTrue(self.exported(untouched))
		self.assertEqual(
			(
				result.counters.export_caught_up,
				result.counters.updated,
				result.counters.marked,
				result.counters.export_pending,
			),
			(1, 1, 1, 0),
		)
		self.assertEqual(self.export_details(result), [(edited, "entry_changed")])
		# The catch-up settled one mark; the entry it found changed is counted as changed and not as caught up.
		self.assertEqual(result.counters.export_changed, 1)
		self.assertEqual(result.outcome, Outcome.SUCCESS)

	def test_a_pending_mark_of_an_entry_that_is_no_longer_billable_is_dropped_and_its_draft_removed(self):
		(entry_id,) = self.stored_pending(1)
		self.kimai.update_entry(entry_id, billable=False)

		result = self.run_fetch()

		# Not marked: the entry left the open set as another entry, so its draft goes like every vanished one.
		self.assertFalse(self.exported(entry_id))
		self.assertEqual(self.toggles(entry_id), 0)
		self.assertFalse(self.has_timesheet(entry_id))
		self.assertEqual((result.counters.removed, result.counters.export_pending), (1, 0))

	def test_a_submitted_timesheet_whose_entry_is_edited_before_its_late_mark_is_not_marked_and_turns_stale(
		self,
	):
		self.switch(mark=False, release=True)
		submitted = self.entry()
		self.run_fetch()
		self.timesheet(submitted).submit()
		self.switch(mark=True, release=True)
		self.kimai.requests.clear()
		self.edit_after_the_open_set_is_read(submitted, description="Invented second text")

		result = self.run_fetch()

		# The run read the entry as it was, found the submitted Timesheet matching and flagged it; by the time of the
		# mark Kimai showed another text.
		self.assert_unmarked(submitted)
		self.assertEqual(self.export_details(result), [(submitted, "entry_changed")])
		self.assertEqual(result.counters.marked, 0)
		self.assertEqual((result.counters.export_changed, result.counters.export_pending), (1, 0))

		second = self.run_fetch()

		# Nobody may edit a submitted Timesheet, so the difference is reported and never locked in Kimai.
		self.assert_unmarked(submitted)
		self.assertEqual(self.timesheet(submitted).get(STALE), Stale.CHANGED)
		self.assertEqual(second.counters.not_saved, 1)

	def test_a_pending_mark_of_a_submitted_timesheet_is_not_caught_up_for_an_edited_entry(self):
		(entry_id,) = self.stored_pending(1)
		self.timesheet(entry_id).submit()
		self.kimai.update_entry(entry_id, **self.longer(entry_id))

		result = self.run_fetch()

		self.assert_unmarked(entry_id)
		doc = self.timesheet(entry_id)
		self.assertEqual((doc.docstatus, doc.get(STALE)), (1, Stale.CHANGED))
		self.assertEqual(self.seconds(entry_id), 3600)
		self.assertEqual(result.counters.export_pending, 0)
		self.assertEqual((result.counters.export_changed, result.counters.export_caught_up), (1, 0))
		self.assertEqual(self.export_details(result), [(entry_id, "entry_changed")])

	def test_an_entry_that_is_exported_already_needs_no_toggle_and_is_settled_as_before(self):
		(entry_id,) = self.stored_pending(1)
		# Kimai took the mark while the site could not write it down; the entry is locked there as it is.
		self.kimai.entry(entry_id).exported = True

		result = self.run_fetch()

		self.assertEqual(self.toggles(entry_id), 0)
		self.assertEqual(self.pending(entry_id), 0)
		self.assertIsNotNone(self.exported_at(entry_id))
		self.assert_caught_up(result, 1, 0)
