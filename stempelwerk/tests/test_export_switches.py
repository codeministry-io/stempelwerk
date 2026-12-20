"""The two switches of the section "Actions in Kimai" in the Stempelwerk Settings: whether a fetch marks the entries
it stored as exported in Kimai, and whether deleting an imported Timesheet takes that mark back. Each is switched on
and off here, on its own and together, against a fake Kimai that keeps every request it receives. Both are on as
shipped, also on a site whose settings were saved before the switches existed."""

import frappe

from stempelwerk import install, settings_rules
from stempelwerk.kimai import export
from stempelwerk.kimai.client import ErrorCode
from stempelwerk.tests.mark_case import MarkCase

SETTINGS = "Stempelwerk Settings"
MARK = "mark_after_import"
RELEASE = "release_on_delete"


class SwitchCase(MarkCase):
	def switch(self, *, mark: bool, release: bool) -> None:
		"""Save the settings as the form does, with the two switches as given."""
		self.settings(**{MARK: int(mark), RELEASE: int(release)})

	def imported(self) -> int:
		"""One entry and the fetch that stores its Timesheet; the requests so far are forgotten."""
		entry_id = self.entry()
		result = self.run_fetch()
		self.assertIsNone(result.error_code)
		self.assertEqual(result.counters.created, 1)
		self.imported_result = result
		self.kimai.requests.clear()
		return entry_id

	def delete(self, entry_id: int) -> None:
		frappe.delete_doc("Timesheet", self.name_of(entry_id))

	def writes(self) -> list:
		"""Every request the fake Kimai received that is not a read."""
		return [request for request in self.kimai.requests if request.method != "GET"]

	def stored_value(self, fieldname: str):
		rows = frappe.db.sql(
			"select `value` from `tabSingles` where `doctype` = %s and `field` = %s", (SETTINGS, fieldname)
		)
		return rows[0][0] if rows else None

	def forget(self, fieldname: str) -> None:
		"""The settings as a site stored them before the switch existed: no value of the field at all."""
		frappe.db.delete("Singles", {"doctype": SETTINGS, "field": fieldname})
		frappe.db.value_cache.pop(SETTINGS, None)


class ExportSwitchesFormTest(SwitchCase):
	def test_the_section_with_both_switches_ends_its_tab_and_both_are_ticked_as_shipped(self):
		meta = frappe.get_meta(SETTINGS)
		start = [field.fieldname for field in meta.fields].index("section_kimai_actions")
		last = [(field.fieldname, field.fieldtype, field.label) for field in meta.fields[start : start + 4]]

		self.assertEqual(
			last,
			[
				("section_kimai_actions", "Section Break", "Actions in Kimai"),
				(MARK, "Check", "Mark entries as exported after import"),
				("column_break_kimai_actions", "Column Break", None),
				(RELEASE, "Check", "Release the mark when a Timesheet is deleted"),
			],
		)
		self.assertEqual(meta.fields[start + 4].fieldtype, "Tab Break")
		self.assertEqual((meta.get_field(MARK).default, meta.get_field(RELEASE).default), ("1", "1"))
		self.assertEqual(settings_rules.SWITCHES, (MARK, RELEASE))

	def test_the_app_reads_the_switches_as_they_are_saved(self):
		for mark, release in ((True, True), (True, False), (False, True), (False, False)):
			with self.subTest(mark=mark, release=release):
				self.switch(mark=mark, release=release)

				self.assertIs(export.marks_after_import(), mark)
				self.assertIs(export.releases_on_delete(), release)

	def test_settings_that_were_never_saved_read_both_switches_as_on_and_migrate_writes_nothing(self):
		frappe.db.delete("Singles", {"doctype": SETTINGS})
		frappe.db.value_cache.pop(SETTINGS, None)

		install.ensure_switches()

		self.assertEqual(frappe.db.count("Singles", {"doctype": SETTINGS}), 0)
		self.assertIs(export.marks_after_import(), True)
		self.assertIs(export.releases_on_delete(), True)
		doc = frappe.get_single(SETTINGS)
		self.assertEqual((doc.get(MARK), doc.get(RELEASE)), (1, 1))

	def test_settings_saved_before_the_switches_existed_read_both_as_on_even_before_migrate(self):
		self.forget(MARK)
		self.forget(RELEASE)

		self.assertIs(export.marks_after_import(), True)
		self.assertIs(export.releases_on_delete(), True)

	def test_migrate_ticks_the_switches_of_settings_saved_before_they_existed(self):
		self.forget(MARK)
		self.forget(RELEASE)

		install.after_migrate()

		self.assertEqual((self.stored_value(MARK), self.stored_value(RELEASE)), ("1", "1"))
		doc = frappe.get_single(SETTINGS)
		self.assertEqual((doc.get(MARK), doc.get(RELEASE)), (1, 1))
		# The form saves what it shows, so the next save of anything else keeps both on.
		doc.save(ignore_permissions=True)
		self.assertIs(export.marks_after_import(), True)
		self.assertIs(export.releases_on_delete(), True)

	def test_migrate_leaves_a_switch_the_administrator_switched_off(self):
		self.switch(mark=False, release=False)
		modified = frappe.db.get_single_value(SETTINGS, "modified")

		install.after_migrate()
		install.after_migrate()

		self.assertEqual((self.stored_value(MARK), self.stored_value(RELEASE)), ("0", "0"))
		self.assertIs(export.marks_after_import(), False)
		self.assertIs(export.releases_on_delete(), False)
		self.assertEqual(frappe.db.get_single_value(SETTINGS, "modified"), modified)

	def test_migrate_fills_only_the_switch_that_has_no_value(self):
		self.switch(mark=False, release=True)
		self.forget(RELEASE)

		install.after_migrate()

		self.assertEqual((self.stored_value(MARK), self.stored_value(RELEASE)), ("0", "1"))


class ExportSwitchesTest(SwitchCase):
	def test_both_on_the_fetch_marks_and_the_delete_takes_the_mark_back(self):
		self.switch(mark=True, release=True)
		entry_id = self.imported()

		self.assertEqual(self.imported_result.counters.marked, 1)
		self.assertTrue(self.exported(entry_id))
		self.assertIsNotNone(self.exported_at(entry_id))

		self.delete(entry_id)

		self.assertFalse(self.has_timesheet(entry_id))
		self.assertFalse(self.exported(entry_id))
		self.assertEqual((self.reads(entry_id), self.toggles(entry_id)), (1, 1))

	def test_both_on_a_mark_kimai_refuses_is_pending_and_caught_up_by_the_next_fetch(self):
		self.switch(mark=True, release=True)
		entry_id, other = self.stored_pending()

		result = self.run_fetch()

		self.assert_caught_up(result, 2, 0)
		self.assertTrue(self.exported(entry_id))
		self.assertTrue(self.exported(other))

	def test_both_on_a_delete_is_refused_while_kimai_cannot_take_the_mark_back(self):
		self.switch(mark=True, release=True)
		entry_id = self.imported()
		self.kimai.fail_next(ErrorCode.UNREACHABLE)

		with self.assertRaises(frappe.ValidationError):
			self.delete(entry_id)
		frappe.clear_messages()

		self.assertTrue(self.has_timesheet(entry_id))
		self.assertTrue(self.exported(entry_id))

	def test_the_mark_off_the_fetch_stores_the_timesheet_and_marks_nothing(self):
		self.switch(mark=False, release=True)
		entry_id = self.entry()

		result = self.run_fetch()

		self.assertIsNone(result.error_code)
		self.assertEqual(
			(result.counters.created, result.counters.marked, result.counters.export_pending), (1, 0, 0)
		)
		self.assertTrue(self.has_timesheet(entry_id))
		self.assertFalse(self.exported(entry_id))
		self.assertFalse(self.pending(entry_id))
		self.assertIsNone(self.exported_at(entry_id))
		self.assertEqual(self.writes(), [])
		self.assertEqual(self.entry_requests(), [])

	def test_the_mark_off_the_delete_of_a_timesheet_without_a_mark_asks_kimai_nothing(self):
		self.switch(mark=False, release=True)
		entry_id = self.imported()
		self.kimai.fail_next()

		self.delete(entry_id)

		self.assertFalse(self.has_timesheet(entry_id))
		self.assertEqual(self.kimai.requests, [])

	def test_the_release_off_a_marked_timesheet_is_deleted_without_kimai_being_asked(self):
		self.switch(mark=True, release=False)
		entry_id = self.imported()
		self.assertTrue(self.exported(entry_id))
		# Kimai would not answer: the delete does not depend on it.
		self.kimai.fail_next(ErrorCode.UNREACHABLE)

		self.delete(entry_id)

		self.assertFalse(self.has_timesheet(entry_id))
		self.assertEqual(self.kimai.requests, [])
		self.assertTrue(self.exported(entry_id))

	def test_the_release_off_a_timesheet_whose_mark_is_pending_is_deleted_without_kimai_being_asked(self):
		self.switch(mark=True, release=False)
		entry_id, other = self.stored_pending()

		self.delete(entry_id)

		self.assertFalse(self.has_timesheet(entry_id))
		self.assertTrue(self.has_timesheet(other))
		self.assertEqual(self.kimai.requests, [])

	def test_the_release_off_the_fetch_still_marks_and_catches_up(self):
		self.switch(mark=True, release=False)
		entry_id, other = self.stored_pending()
		new = self.entry()

		result = self.run_fetch()

		self.assert_caught_up(result, 2, 0)
		self.assertEqual(result.counters.marked, 1)
		for marked in (entry_id, other, new):
			self.assertTrue(self.exported(marked))

	def test_both_off_fetch_and_delete_send_nothing_but_the_reads_of_the_open_set(self):
		self.switch(mark=False, release=False)
		entry_id = self.entry()

		result = self.run_fetch()
		self.delete(entry_id)

		self.assertIsNone(result.error_code)
		self.assertEqual((result.counters.created, result.counters.marked), (1, 0))
		self.assertFalse(self.has_timesheet(entry_id))
		self.assertFalse(self.exported(entry_id))
		self.assertEqual(self.writes(), [])
		self.assertEqual(self.entry_requests(), [])

	def test_a_switch_takes_effect_with_the_next_save_of_the_settings(self):
		self.switch(mark=True, release=False)
		entry_id = self.imported()
		self.switch(mark=True, release=True)

		self.delete(entry_id)

		self.assertFalse(self.exported(entry_id))
		self.assertEqual(self.toggles(entry_id), 1)
