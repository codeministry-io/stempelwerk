"""With the export mark switched off, the app changes no time entry in Kimai: a fetch, a saved mapping and the delete
of a Timesheet send no request to Kimai that is not a read, whatever the Timesheets carry from the time the mark was
switched on. The fake Kimai keeps every request it receives; the ones that are not a GET are counted, and there is
none. A delete that would need such a request is refused instead, with the way out."""

import frappe

from stempelwerk.api_contract import MappingRequest
from stempelwerk.mapping import site as mapping_site
from stempelwerk.mapping.rules import MappingKind
from stempelwerk.tests.test_export_switches import SwitchCase
from stempelwerk.timesheet_fields import STATE, State


class OffCase(SwitchCase):
	# Whether the release on delete is switched on while the mark is off.
	release = True

	def off(self) -> None:
		self.switch(mark=False, release=self.release)
		self.kimai.requests.clear()

	def marked_while_on(self) -> int:
		"""An entry imported and marked while the mark was switched on."""
		self.switch(mark=True, release=self.release)
		entry_id = self.imported()
		self.assertTrue(self.exported(entry_id))
		self.assertIsNotNone(self.exported_at(entry_id))
		return entry_id

	def pending_while_on(self) -> list[int]:
		"""Two entries imported while the mark was switched on and Kimai refused it: their flags are pending."""
		self.switch(mark=True, release=self.release)
		return self.stored_pending()

	def assert_no_write(self):
		self.assertEqual(self.writes(), [])


class ExportOffNoWritesTest(OffCase):
	def test_a_fetch_stores_new_entries_and_writes_nothing_to_kimai(self):
		self.off()
		ids = [self.entry(), self.entry()]

		result = self.run_fetch()

		self.assertIsNone(result.error_code)
		self.assertEqual((result.counters.created, result.counters.marked), (2, 0))
		for entry_id in ids:
			self.assertFalse(self.exported(entry_id))
		self.assert_no_write()

	def test_a_fetch_does_not_catch_up_the_marks_left_pending_from_the_time_the_mark_was_on(self):
		entry_id, other = self.pending_while_on()
		self.off()

		result = self.run_fetch()

		self.assertIsNone(result.error_code)
		self.assertEqual((result.counters.marked, result.counters.export_caught_up), (0, 0))
		self.assertFalse(self.exported(entry_id))
		self.assertFalse(self.exported(other))
		self.assert_no_write()
		self.assertEqual(self.entry_requests(), [])

	def test_a_fetch_leaves_alone_what_was_marked_while_the_mark_was_on(self):
		entry_id = self.marked_while_on()
		self.off()
		new = self.entry()

		result = self.run_fetch()

		self.assertIsNone(result.error_code)
		self.assertEqual((result.counters.created, result.counters.removed), (1, 0))
		self.assertTrue(self.exported(entry_id))
		self.assertFalse(self.exported(new))
		self.assert_no_write()

	def test_fetches_that_follow_a_change_and_a_deletion_in_kimai_write_nothing_to_kimai(self):
		self.off()
		changed, deleted = self.entry(description="Invented first text"), self.entry()
		self.run_fetch()
		self.kimai.update_entry(changed, description="Invented second text")
		del self.kimai.entries[deleted]

		result = self.run_fetch()

		self.assertEqual((result.counters.updated, result.counters.removed), (1, 1))
		self.assert_no_write()

	def test_a_saved_mapping_resolves_the_waiting_drafts_and_sends_nothing_to_kimai(self):
		self.off()
		self.unmap("Project", self.kimai_project)
		entry_id = self.entry()
		self.run_fetch()
		self.assertEqual(self.timesheet(entry_id).get(STATE), State.UNMAPPED)
		self.kimai.requests.clear()

		result = mapping_site.save_mapping(
			MappingRequest(self.company, MappingKind("Project"), self.kimai_project, self.project)
		)

		self.assertEqual(result.mapped, 1)
		self.assertNotEqual(self.timesheet(entry_id).get(STATE), State.UNMAPPED)
		self.assertEqual(self.kimai.requests, [])

		self.unmap("Project", self.kimai_project)

		self.assertEqual(self.timesheet(entry_id).get(STATE), State.UNMAPPED)
		self.assertEqual(self.kimai.requests, [])
		self.run_fetch()
		self.assert_no_write()

	def test_the_delete_of_a_timesheet_imported_while_off_sends_nothing_to_kimai(self):
		self.off()
		entry_id = self.imported()

		self.delete(entry_id)

		self.assertFalse(self.has_timesheet(entry_id))
		self.assertEqual(self.kimai.requests, [])

	def test_the_delete_of_a_timesheet_marked_while_on_is_refused_and_nothing_is_written_to_kimai(self):
		entry_id = self.marked_while_on()
		self.off()

		with self.assertRaises(frappe.ValidationError) as refused:
			self.delete(entry_id)
		frappe.clear_messages()

		text = str(refused.exception)
		self.assertIn("was not deleted", text)
		self.assertIn("Mark entries as exported after import", text)
		self.assertIn("Release the mark when a Timesheet is deleted", text)
		self.assertTrue(self.has_timesheet(entry_id))
		self.assertTrue(self.exported(entry_id))
		self.assertIsNotNone(self.exported_at(entry_id))
		self.assertEqual(self.kimai.requests, [])

	def test_the_delete_of_a_timesheet_whose_mark_is_pending_is_refused_and_kimai_is_not_asked(self):
		entry_id, _other = self.pending_while_on()
		self.off()

		with self.assertRaises(frappe.ValidationError):
			self.delete(entry_id)
		frappe.clear_messages()

		self.assertTrue(self.has_timesheet(entry_id))
		self.assertEqual(self.pending(entry_id), 1)
		self.assertEqual(self.kimai.requests, [])

	def test_the_refused_delete_goes_through_once_the_mark_is_switched_on_again(self):
		entry_id = self.marked_while_on()
		self.off()
		with self.assertRaises(frappe.ValidationError):
			self.delete(entry_id)
		frappe.clear_messages()
		self.switch(mark=True, release=True)

		self.delete(entry_id)

		self.assertFalse(self.has_timesheet(entry_id))
		self.assertFalse(self.exported(entry_id))

	def test_the_refused_delete_goes_through_without_a_request_once_the_release_is_switched_off(self):
		entry_id = self.marked_while_on()
		self.off()
		with self.assertRaises(frappe.ValidationError):
			self.delete(entry_id)
		frappe.clear_messages()
		self.switch(mark=False, release=False)

		self.delete(entry_id)

		self.assertFalse(self.has_timesheet(entry_id))
		self.assertTrue(self.exported(entry_id))
		self.assertEqual(self.kimai.requests, [])


class ExportAndReleaseOffNoWritesTest(OffCase):
	"""Both switches off: nothing is refused, and nothing is written to Kimai either."""

	release = False

	def test_fetch_mapping_and_delete_send_no_writing_request(self):
		marked = self.marked_while_on()
		pending, _other = self.pending_while_on()
		self.off()
		self.unmap("Activity", self.kimai_activity)
		new = self.entry()

		self.run_fetch()
		mapping_site.save_mapping(
			MappingRequest(self.company, MappingKind("Activity"), self.kimai_activity, self.activity_type)
		)
		self.run_fetch()
		for entry_id in (marked, pending, new):
			self.delete(entry_id)

		for entry_id in (marked, pending, new):
			self.assertFalse(self.has_timesheet(entry_id))
		self.assertTrue(self.exported(marked))
		self.assert_no_write()
		self.assertEqual(self.entry_requests(), [])
