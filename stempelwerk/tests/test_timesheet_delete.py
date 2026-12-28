"""Deleting an imported Timesheet takes the export mark of its entry back in Kimai, so the next fetch imports the
entry again; when the mark cannot be taken back, the delete is refused with the reason and nothing changes. No entry
is ever left marked in Kimai without a Timesheet in ERPNext. A Timesheet whose entry carries no mark of the app, or
that is none of the app's, is deleted without a request, and so is the draft the fetch itself removes."""

from unittest.mock import patch

import frappe

from stempelwerk import timesheet_events
from stempelwerk.kimai import export
from stempelwerk.kimai.client import ErrorCode
from stempelwerk.tests.fake_kimai import BASE_URL, TOKEN
from stempelwerk.tests.mark_case import MarkCase
from stempelwerk.timesheet_fields import EXPORT_PENDING, EXPORTED_AT, KIMAI_ID


class DeleteCase(MarkCase):
	def marked_entry(self) -> int:
		"""An entry a fetch imported and marked as exported; the requests so far are forgotten."""
		entry_id = self.entry()
		result = self.run_fetch()
		self.assertEqual((result.counters.created, result.counters.marked), (1, 1))
		self.assertTrue(self.exported(entry_id))
		self.assertIsNotNone(self.exported_at(entry_id))
		self.kimai.requests.clear()
		return entry_id

	def delete(self, entry_id: int) -> None:
		frappe.delete_doc("Timesheet", self.name_of(entry_id))

	def refused(self, entry_id: int) -> str:
		"""Delete the Timesheet of the entry, expect the refusal and answer its text."""
		with self.assertRaises(frappe.ValidationError) as raised:
			self.delete(entry_id)
		frappe.clear_messages()
		return str(raised.exception)

	def end_transaction(self) -> None:
		"""What the commit of the deleting request does, which a test never reaches: the entries whose mark the
		transaction took back are left to the next round."""
		export.free_held()

	def assert_imported_again(self, entry_id: int):
		result = self.run_fetch()
		self.assertIsNone(result.error_code)
		self.assertEqual((result.counters.created, result.counters.marked), (1, 1))
		self.assertTrue(self.has_timesheet(entry_id))
		self.assertTrue(self.exported(entry_id))
		self.assertEqual(self.pending(entry_id), 0)


class TimesheetDeleteTest(DeleteCase):
	def test_the_hook_is_registered_on_timesheet(self):
		events = frappe.get_hooks("doc_events")["Timesheet"]

		self.assertEqual(events["on_trash"], ["stempelwerk.timesheet_events.on_trash"])

	def test_deleting_an_imported_draft_takes_the_mark_back_and_the_next_fetch_imports_the_entry_again(self):
		entry_id = self.marked_entry()

		self.delete(entry_id)

		self.assertFalse(self.has_timesheet(entry_id))
		self.assertFalse(self.exported(entry_id))
		self.assertEqual((self.reads(entry_id), self.toggles(entry_id)), (1, 1))
		self.end_transaction()
		self.assert_imported_again(entry_id)

	def test_an_unreachable_kimai_refuses_the_delete_with_the_reason_and_loses_nothing(self):
		entry_id = self.marked_entry()
		other = self.marked_entry()
		before = self.timesheet(entry_id).modified
		self.kimai.fail_next(ErrorCode.UNREACHABLE)

		text = self.refused(entry_id)

		self.assertIn("was not deleted", text)
		self.assertIn("Kimai could not be reached", text)
		self.assertNotIn(TOKEN, text)
		self.assertTrue(self.has_timesheet(entry_id))
		self.assertTrue(self.exported(entry_id))
		self.assertIsNotNone(self.exported_at(entry_id))
		self.assertEqual(self.timesheet(entry_id).modified, before)
		self.assertEqual(self.toggles(entry_id), 0)

		result = self.run_fetch()

		self.assertIsNone(result.error_code)
		self.assertEqual((result.counters.created, result.counters.removed), (0, 0))
		self.assertEqual(self.kimai_timesheets(), 2)
		self.assertTrue(self.exported(entry_id))
		self.assertTrue(self.exported(other))

	def test_a_delete_refused_once_goes_through_when_kimai_answers_again(self):
		entry_id = self.marked_entry()
		self.kimai.fail_next(ErrorCode.TIMEOUT)
		self.refused(entry_id)

		self.delete(entry_id)

		self.assertFalse(self.has_timesheet(entry_id))
		self.assertFalse(self.exported(entry_id))
		self.end_transaction()
		self.assert_imported_again(entry_id)

	def test_a_token_that_may_not_take_the_mark_back_refuses_the_delete_naming_the_permission(self):
		entry_id = self.marked_entry()
		self.kimai.revoke("edit_exported_timesheet")

		text = self.refused(entry_id)

		self.assertIn("was not deleted", text)
		self.assertIn("edit_exported_timesheet", text)
		self.assertTrue(self.has_timesheet(entry_id))
		self.assertTrue(self.exported(entry_id))

	def test_a_mark_someone_toggles_at_the_same_moment_refuses_the_delete(self):
		entry_id = self.marked_entry()
		self.kimai.race_next_toggle()

		text = self.refused(entry_id)

		self.assertIn("was not deleted", text)
		self.assertTrue(self.has_timesheet(entry_id))

	def test_a_server_error_of_kimai_refuses_the_delete(self):
		entry_id = self.marked_entry()
		self.kimai.answer_next(500)

		text = self.refused(entry_id)

		self.assertIn("server error", text)
		self.assertTrue(self.has_timesheet(entry_id))
		self.assertTrue(self.exported(entry_id))

	def test_settings_without_the_kimai_address_refuse_the_delete_before_kimai_is_asked(self):
		entry_id = self.marked_entry()
		frappe.db.set_value("Kimai Connection", self.company, "kimai_url", "")

		self.refused(entry_id)

		self.assertTrue(self.has_timesheet(entry_id))
		self.assertTrue(self.exported(entry_id))
		self.assertEqual(self.kimai.requests, [])
		# The entry is not left locked for the round that marks or the delete that follows.
		frappe.db.set_value("Kimai Connection", self.company, "kimai_url", BASE_URL)
		self.delete(entry_id)
		self.assertFalse(self.exported(entry_id))

	def test_an_entry_deleted_in_kimai_counts_as_released(self):
		entry_id = self.marked_entry()
		name = self.name_of(entry_id)
		del self.kimai.entries[entry_id]

		frappe.delete_doc("Timesheet", name)

		self.assertFalse(frappe.db.exists("Timesheet", name))

	def test_an_entry_kimai_shows_unmarked_already_is_deleted_without_a_toggle(self):
		entry_id = self.marked_entry()
		self.kimai.update_entry(entry_id, exported=False)

		self.delete(entry_id)

		self.assertFalse(self.has_timesheet(entry_id))
		self.assertFalse(self.exported(entry_id))
		self.assertEqual((self.reads(entry_id), self.toggles(entry_id)), (1, 0))

	def test_a_submitted_timesheet_is_refused_by_erpnext_and_kimai_is_not_asked(self):
		entry_id = self.marked_entry()
		self.timesheet(entry_id).submit()

		with self.assertRaises(frappe.ValidationError):
			self.delete(entry_id)
		frappe.clear_messages()

		self.assertTrue(self.has_timesheet(entry_id))
		self.assertTrue(self.exported(entry_id))
		self.assertEqual(self.kimai.requests, [])

	def test_a_cancelled_timesheet_releases_its_entry_as_well(self):
		entry_id = self.marked_entry()
		doc = self.timesheet(entry_id)
		doc.submit()
		doc.cancel()

		self.delete(entry_id)

		self.assertFalse(self.has_timesheet(entry_id))
		self.assertFalse(self.exported(entry_id))
		self.end_transaction()
		self.assert_imported_again(entry_id)

	def test_a_timesheet_that_does_not_come_from_kimai_is_deleted_without_a_request(self):
		entry_id = self.marked_entry()
		name = self.name_of(entry_id)
		# The same Timesheet as a person would have keyed it: no Kimai id, nothing of the app on it.
		frappe.db.set_value("Timesheet", name, {KIMAI_ID: None, EXPORTED_AT: None}, update_modified=False)
		self.kimai.fail_next()

		frappe.delete_doc("Timesheet", name)

		self.assertFalse(frappe.db.exists("Timesheet", name))
		self.assertEqual(self.kimai.requests, [])
		self.assertTrue(self.exported(entry_id))

	def test_a_kimai_id_the_app_would_not_have_written_is_none_of_its_business(self):
		entry_id = self.marked_entry()
		name = self.name_of(entry_id)
		frappe.db.set_value("Timesheet", name, KIMAI_ID, "keyed by hand", update_modified=False)

		frappe.delete_doc("Timesheet", name)

		self.assertFalse(frappe.db.exists("Timesheet", name))
		self.assertEqual(self.kimai.requests, [])

	def test_the_mark_is_judged_by_the_stored_timesheet_not_by_the_copy_in_memory(self):
		entry_id = self.marked_entry()
		doc = self.timesheet(entry_id)
		doc.set(EXPORTED_AT, None)
		doc.set(KIMAI_ID, None)

		timesheet_events.on_trash(doc)

		self.assertFalse(self.exported(entry_id))

	def test_a_delete_that_is_rolled_back_after_the_release_is_marked_again_by_the_next_fetch(self):
		entry_id = self.marked_entry()
		frappe.db.savepoint("stempelwerk_test_delete")
		self.delete(entry_id)
		frappe.db.rollback(save_point="stempelwerk_test_delete")
		self.end_transaction()
		self.assertTrue(self.has_timesheet(entry_id))
		self.assertFalse(self.exported(entry_id))

		result = self.run_fetch()

		self.assertIsNone(result.error_code)
		self.assertEqual((result.counters.created, result.counters.marked), (0, 1))
		self.assertEqual(self.kimai_timesheets(), 1)
		self.assertTrue(self.exported(entry_id))

	def test_the_release_can_be_switched_off_in_one_place(self):
		entry_id = self.marked_entry()
		self.kimai.fail_next()

		with patch.object(export, "releases_on_delete", return_value=False):
			self.delete(entry_id)

		self.assertFalse(self.has_timesheet(entry_id))
		self.assertEqual(self.kimai.requests, [])
		self.assertTrue(self.exported(entry_id))

	def test_the_release_is_switched_on(self):
		self.assertIs(export.releases_on_delete(self.company), True)


class TimesheetDeletePendingTest(DeleteCase):
	"""A Timesheet whose mark is pending: Kimai may hold the mark although the site could not write that down, so
	Kimai is asked what it shows and toggled only when it shows the mark."""

	def test_a_pending_timesheet_kimai_never_marked_is_deleted_after_one_read_and_imported_again(self):
		entry_id, other = self.stored_pending()

		self.delete(entry_id)

		self.assertFalse(self.has_timesheet(entry_id))
		self.assertFalse(self.exported(entry_id))
		self.assertEqual((self.reads(entry_id), self.toggles(entry_id)), (1, 0))
		self.end_transaction()
		result = self.run_fetch()
		self.assertIsNone(result.error_code)
		self.assertEqual((result.counters.created, result.counters.export_caught_up), (1, 1))
		self.assertTrue(self.has_timesheet(entry_id))
		self.assertTrue(self.exported(entry_id))
		self.assertTrue(self.exported(other))

	def test_a_pending_timesheet_whose_mark_kimai_holds_is_released(self):
		entry_id, _other = self.stored_pending()
		self.kimai.update_entry(entry_id, exported=True)

		self.delete(entry_id)

		self.assertFalse(self.has_timesheet(entry_id))
		self.assertFalse(self.exported(entry_id))
		self.assertEqual(self.toggles(entry_id), 1)
		self.end_transaction()
		self.assert_imported_again(entry_id)

	def test_a_pending_timesheet_is_not_deleted_while_kimai_cannot_be_asked_and_is_caught_up_afterwards(self):
		entry_id, other = self.stored_pending()
		self.kimai.update_entry(entry_id, exported=True)
		self.kimai.fail_next()

		text = self.refused(entry_id)

		self.assertIn("was not deleted", text)
		self.assertTrue(self.has_timesheet(entry_id))
		self.assertTrue(self.exported(entry_id))
		result = self.run_fetch()
		self.assert_caught_up(result, 2, 0)
		self.assertEqual(self.pending(entry_id), 0)
		self.assertTrue(self.exported(other))

	def test_an_entry_another_round_is_marking_refuses_the_delete_without_a_request(self):
		entry_id, _other = self.stored_pending()
		lock = frappe.cache.lock(export.entry_lock_key(self.name_of(entry_id)), timeout=60, blocking=False)
		self.assertTrue(lock.acquire())
		self.addCleanup(lock.release)

		text = self.refused(entry_id)

		self.assertIn("was not deleted", text)
		self.assertIn("Try again in a moment", text)
		self.assertTrue(self.has_timesheet(entry_id))
		self.assertEqual(self.kimai.requests, [])

	def test_a_cache_that_cannot_be_asked_for_the_lock_refuses_the_delete_without_a_request(self):
		entry_id = self.marked_entry()

		class Unavailable:
			def acquire(self):
				raise ConnectionError("invented: the cache does not answer")

		with patch.object(frappe.cache, "lock", return_value=Unavailable()):
			text = self.refused(entry_id)

		self.assertIn("was not deleted", text)
		self.assertTrue(self.has_timesheet(entry_id))
		self.assertTrue(self.exported(entry_id))
		self.assertEqual(self.kimai.requests, [])

	def test_the_entry_stays_locked_against_a_marking_round_until_the_delete_is_committed(self):
		entry_id = self.marked_entry()
		name = self.name_of(entry_id)

		self.delete(entry_id)

		lock = frappe.cache.lock(export.entry_lock_key(name), timeout=60, blocking=False)
		self.assertFalse(lock.acquire())
		self.end_transaction()
		self.assertTrue(lock.acquire())
		lock.release()

	def test_a_rollback_of_the_delete_frees_the_entry_as_well(self):
		entry_id = self.marked_entry()
		name = self.name_of(entry_id)
		self.delete(entry_id)

		frappe.db.rollback()

		lock = frappe.cache.lock(export.entry_lock_key(name), timeout=60, blocking=False)
		self.assertTrue(lock.acquire())
		lock.release()


class TimesheetDeleteUnmarkedTest(DeleteCase):
	"""Entries that stay in Kimai's open set after their import: their Timesheets carry neither the mark nor a
	pending flag."""

	marks_after_import = False

	def unmarked_entry(self) -> int:
		entry_id = self.entry()
		result = self.run_fetch()
		self.assertEqual((result.counters.created, result.counters.marked), (1, 0))
		self.assertFalse(frappe.db.get_value("Timesheet", self.name_of(entry_id), EXPORT_PENDING))
		self.kimai.requests.clear()
		return entry_id

	def test_a_timesheet_that_was_never_marked_is_deleted_without_a_request(self):
		entry_id = self.unmarked_entry()
		self.kimai.fail_next()

		self.delete(entry_id)

		self.assertFalse(self.has_timesheet(entry_id))
		self.assertEqual(self.kimai.requests, [])

	def test_the_fetch_removes_the_draft_of_a_vanished_entry_without_asking_kimai_about_it(self):
		entry_id = self.unmarked_entry()
		self.kimai.update_entry(entry_id, billable=False)

		with patch.object(export, "release_for_delete", side_effect=AssertionError("asked")) as asked:
			result = self.run_fetch()

		asked.assert_not_called()
		self.assertIsNone(result.error_code)
		self.assertEqual((result.counters.removed, result.counters.not_saved), (1, 0))
		self.assertFalse(self.has_timesheet(entry_id))
		self.assertEqual(self.entry_requests(), [])

	def test_a_delete_that_carries_the_flag_of_the_fetch_never_asks_kimai(self):
		entry_id = self.unmarked_entry()
		name = self.name_of(entry_id)
		frappe.db.set_value("Timesheet", name, EXPORT_PENDING, 1, update_modified=False)
		self.kimai.fail_next()

		frappe.delete_doc("Timesheet", name, flags={timesheet_events.FETCH_REMOVES: True})

		self.assertFalse(frappe.db.exists("Timesheet", name))
		self.assertEqual(self.kimai.requests, [])
