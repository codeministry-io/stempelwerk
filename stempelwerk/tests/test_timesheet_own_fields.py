"""What the app keeps on a Timesheet says which connection an entry came from and whether Kimai holds its mark. Only the
app writes it: a value a person sends with a Timesheet, over the form, the REST API or an import, is not taken. All data
is invented."""

import frappe
import frappe.client
from frappe.core.doctype.deleted_document.deleted_document import restore
from frappe.desk.form.save import savedocs

from stempelwerk.kimai import site
from stempelwerk.tests.two_connections import TwoConnectionsCase
from stempelwerk.timesheet_fields import (
	COMPANY,
	ENTRY_KEY,
	EXPORT_PENDING,
	EXPORTED_AT,
	KIMAI_ID,
	NAMES,
	PROVIDER,
	SECTION,
	STATE,
)

FIELDS = [name for name in NAMES if name != SECTION]


class TimesheetOwnFieldsTest(TwoConnectionsCase):
	def forged(self, entry_id: int) -> dict:
		return {
			PROVIDER: "Kimai",
			COMPANY: self.b.company,
			KIMAI_ID: str(entry_id),
			ENTRY_KEY: "invented:key",
			EXPORT_PENDING: 1,
			EXPORTED_AT: "2026-12-01 09:00:00",
			STATE: "Mapped",
		}

	def by_hand(self, **values):
		return frappe.get_doc(
			{
				"doctype": "Timesheet",
				"company": self.a.company,
				"time_logs": [
					{
						"activity_type": self.a.activity_type,
						"from_time": "2026-12-01 09:00:00",
						"to_time": "2026-12-01 10:00:00",
						"hours": 1,
					}
				],
				**values,
			}
		)

	def stored(self, name: str):
		return frappe.db.get_value("Timesheet", name, FIELDS, as_dict=True)

	def imported(self, **values):
		entry = self.a.entry(**values)
		self.fetch(self.a)
		return self.timesheet(self.a, entry)

	def test_a_new_timesheet_takes_none_of_them_and_its_delete_asks_no_kimai(self):
		entry = self.b.entry(exported=True)
		doc = self.by_hand(**self.forged(entry)).insert()
		self.assertFalse(any(self.stored(doc.name).values()))
		self.b.kimai.requests.clear()
		frappe.client.delete("Timesheet", doc.name)
		self.assertEqual(self.b.kimai.requests, [])
		self.assertTrue(self.b.kimai.entry(entry).exported)

	def test_a_save_of_an_imported_one_changes_none_of_them(self):
		doc = self.imported()
		before = self.stored(doc.name)
		self.assertEqual(before[COMPANY], self.a.company)
		frappe.client.set_value("Timesheet", doc.name, {**self.forged(4711), "note": "Invented note"})
		self.assertEqual(self.stored(doc.name), before)
		self.assertEqual(frappe.db.get_value("Timesheet", doc.name, "note"), "Invented note")
		cleared = frappe.get_doc("Timesheet", doc.name)
		cleared.update(dict.fromkeys(FIELDS))
		cleared.save()
		self.assertEqual(self.stored(doc.name), before)

	def test_neither_submitting_nor_changing_nor_cancelling_it_does(self):
		doc = self.imported()
		before = self.stored(doc.name)
		for action in ("Submit", "Update", "Cancel"):
			with self.subTest(action=action):
				sent = frappe.get_doc("Timesheet", doc.name)
				sent.update(self.forged(4711))
				savedocs(sent.as_json(), action)
				self.assertEqual(self.stored(doc.name), before)
		self.assertEqual(frappe.db.get_value("Timesheet", doc.name, "docstatus"), 2)

	def test_a_restored_timesheet_is_the_one_of_its_entry_again(self):
		self.change(self.a, mark_after_import=0)
		doc = self.imported()
		before = self.stored(doc.name)
		frappe.delete_doc("Timesheet", doc.name)
		restore(self.deleted(doc.name), alert=False)
		(restored,) = self.timesheets(self.a)
		self.assertEqual(self.stored(restored.name), before)
		(result,) = self.fetch(self.a)
		self.assertEqual((result.counters.created, result.counters.not_saved), (0, 0))

	def test_one_whose_entry_was_imported_again_is_not_restored_beside_it(self):
		self.change(self.a, mark_after_import=0)
		doc = self.imported()
		frappe.delete_doc("Timesheet", doc.name)
		self.fetch(self.a)
		for setting in ("ignore_user_time_overlap", "ignore_employee_time_overlap"):
			frappe.db.set_single_value("Projects Settings", setting, 1)
		with self.assertRaises(frappe.UniqueValidationError):
			restore(self.deleted(doc.name), alert=False)

	def test_one_deleted_before_the_migration_comes_back_as_a_plain_timesheet(self):
		"""It knows its entry by the id alone, and one such Timesheet would hold up the exchange with every Kimai."""
		self.change(self.a, mark_after_import=0)
		doc = self.imported()
		frappe.db.set_value("Timesheet", doc.name, {ENTRY_KEY: None, COMPANY: None, PROVIDER: None})
		frappe.delete_doc("Timesheet", doc.name)
		deleted = self.deleted(doc.name)
		restore(deleted, alert=False)
		name = frappe.db.get_value("Deleted Document", deleted, "new_name")
		self.assertFalse(any(self.stored(name).values()))
		self.assertFalse(site.migration_pending())

	def deleted(self, name: str) -> str:
		return frappe.get_all(
			"Deleted Document",
			filters={"deleted_doctype": "Timesheet", "deleted_name": name},
			pluck="name",
			order_by="creation desc",
			limit=1,
		)[0]
