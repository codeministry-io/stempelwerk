"""A mapping a person made by hand says nothing about what Kimai holds, so with an action switched off the run
reports that action only when Kimai's answer shows that something was really held back.

The first save of a record mapped by hand sends what may go. Kimai answers a change with the whole record, and the
run compares that answer with what Kimai should hold before it refuses the rest. All data is invented."""

import frappe

from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.test_sync_actions import HIDE, UPDATE, ActionsCase
from stempelwerk.tests.test_sync_switch import NOTE
from stempelwerk.tests.test_sync_update import MAPPING


class HandMappedTest(ActionsCase):
	def hand_mapped(self, name: str, *, in_kimai: str, visible: bool = True) -> tuple[str, int]:
		"""A customer of ERPNext a person mapped to a customer of Kimai, with no note and no checksum."""
		customer = site_data.customer(name)
		kimai_id = self.kimai.add_customer(in_kimai, visible=visible)
		frappe.get_doc(
			{
				"doctype": MAPPING,
				"company": self.company,
				"kind": "Customer",
				"kimai_id": kimai_id,
				"target": customer,
			}
		).insert(ignore_permissions=True)
		frappe.db.delete(NOTE)
		self.kimai.requests.clear()
		return customer, kimai_id

	def test_with_hide_off_a_record_kimai_shows_as_it_should_is_renamed_and_nothing_is_reported(self):
		self.actions(**{HIDE: 0})
		customer, kimai_id = self.hand_mapped(
			"Invented Hand Mapped Shown Customer Ltd", in_kimai="Invented Other Name Shown Ltd"
		)

		self.touch("Customer", customer)
		first = run.run(self.company)
		self.touch("Customer", customer)
		second = run.run(self.company)

		self.assertEqual(self.outcomes(first), [("Customer", customer, "updated", None)])
		self.assertEqual(self.outcomes(second), [("Customer", customer, "skipped", "unchanged")])
		self.assertEqual(self.kimai.customers[kimai_id].name, "Invented Hand Mapped Shown Customer Ltd")
		self.assertEqual(self.notes(), [])

	def test_with_hide_off_a_record_kimai_hides_against_erpnext_is_renamed_and_the_rest_is_reported(self):
		self.actions(**{HIDE: 0})
		customer, kimai_id = self.hand_mapped(
			"Invented Hand Mapped Hidden Customer Ltd",
			in_kimai="Invented Other Name Hidden Ltd",
			visible=False,
		)

		self.touch("Customer", customer)
		result = run.run(self.company)

		self.assertEqual(
			self.outcomes(result),
			[("Customer", customer, "updated", None), ("Customer", customer, "failed", "hide_switched_off")],
		)
		self.assertFalse(self.kimai.customers[kimai_id].visible)
		self.assertEqual(len(self.notes()), 1)

	def test_with_change_off_a_record_kimai_names_as_erpnext_does_is_shown_and_nothing_is_reported(self):
		self.actions(**{UPDATE: 0})
		customer, kimai_id = self.hand_mapped(
			"Invented Hand Mapped Named Customer Ltd",
			in_kimai="Invented Hand Mapped Named Customer Ltd",
			visible=False,
		)

		self.touch("Customer", customer)
		result = run.run(self.company)

		self.assertEqual(self.outcomes(result), [("Customer", customer, "updated", None)])
		self.assertTrue(self.kimai.customers[kimai_id].visible)
		self.assertEqual(self.notes(), [])
