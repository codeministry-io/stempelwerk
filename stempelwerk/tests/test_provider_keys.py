"""An entry of a second provider with the id of a Kimai entry is stored beside it without a change of the schema, and
neither the fetch nor the overview of Kimai takes it for its own. The provider and all its values are invented."""

import frappe

from stempelwerk import keys
from stempelwerk.tests.two_connections import TwoConnectionsCase
from stempelwerk.timesheet_events import APP_WRITES
from stempelwerk.timesheet_fields import COMPANY, ENTRY_KEY, KIMAI_ID, PROVIDER

OTHER = "Invented Clock"


class ProviderKeysTest(TwoConnectionsCase):
	def other_entry(self, entry_id: int):
		doc = frappe.new_doc("Timesheet", company=self.a.company)
		doc.update(
			{
				PROVIDER: OTHER,
				COMPANY: self.a.company,
				KIMAI_ID: str(entry_id),
				ENTRY_KEY: keys.entry_key(OTHER, "invented-instance", entry_id),
			}
		)
		# As the fetch of that provider would write it: from anyone else these fields are not taken.
		doc.flags[APP_WRITES] = True
		return doc.insert(ignore_mandatory=True)

	def test_both_stand_side_by_side_and_the_fetch_leaves_the_other_alone(self):
		entry = self.a.entry()
		other = self.other_entry(entry)
		before = frappe.db.get_value("Timesheet", other.name, "modified")

		(result,) = self.fetch(self.a)

		self.assertEqual((result.counters.created, result.counters.removed), (1, 0))
		found = frappe.get_all("Timesheet", filters={KIMAI_ID: str(entry)}, pluck=PROVIDER, order_by=PROVIDER)
		self.assertEqual(sorted(found), sorted([keys.KIMAI, OTHER]))
		(again,) = self.fetch(self.a)
		self.assertEqual((again.counters.created, again.counters.removed), (0, 0))
		self.assertEqual(frappe.db.get_value("Timesheet", other.name, "modified"), before)

	def test_the_same_entry_of_the_second_provider_is_refused_twice(self):
		self.other_entry(5)
		with self.assertRaises(frappe.UniqueValidationError):
			self.other_entry(5)

	def test_every_connection_mapping_and_timesheet_names_its_provider(self):
		self.a.entry()
		self.fetch(self.a)
		(timesheet,) = self.timesheets(self.a)
		self.assertEqual(timesheet.get(PROVIDER), keys.KIMAI)
		for doctype in ("Kimai Connection", "Kimai Mapping"):
			self.assertEqual(set(frappe.get_all(doctype, pluck="provider")), {keys.KIMAI})
