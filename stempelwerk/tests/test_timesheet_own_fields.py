"""What the app keeps on a Timesheet says which connection an entry came from and whether Kimai holds its mark. Only the
app writes it: a value a person sends with a Timesheet, over the form, the REST API or an import, is not taken. All data
is invented."""

import frappe
import frappe.client
from frappe.desk.form.save import savedocs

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
