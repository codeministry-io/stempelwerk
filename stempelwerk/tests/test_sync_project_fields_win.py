"""Where a group of project fields is on, ERPNext is right about its fields: another value of Kimai is replaced and an
empty field of ERPNext empties the one in Kimai. All data is invented."""

from datetime import date

import frappe

from stempelwerk.sync.project_fields import Group
from stempelwerk.tests.project_fields_case import ProjectFieldsCase

FILLED = {
	"expected_start_date": date(2026, 12, 1),
	"expected_end_date": date(2027, 1, 31),
	"stempelwerk_hours_budget": 12.5,
	"stempelwerk_hours_monthly": 1,
}
EMPTY = {
	"expected_start_date": None,
	"expected_end_date": None,
	"stempelwerk_hours_budget": 0,
	"stempelwerk_hours_monthly": 0,
}


class SyncProjectFieldsWinTest(ProjectFieldsCase):
	def order(self) -> str:
		doc = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"name": "Invented Order That Wins",
				"company": self.a.company,
				"customer": self.a.customer,
				"docstatus": 1,
				"po_no": "INV-4711",
				"po_date": date(2026, 11, 30),
			}
		)
		doc.db_insert()
		return doc.name

	def kimai_differs(self, **values) -> int:
		"""A project Kimai holds with values of its own, which the next run takes over."""
		return self.a.kimai.add_project(
			customer=self.a.kimai.project(self.mapped_id()).customer,
			**{
				"name": "Invented Project With Values",
				"start": date(2025, 1, 1),
				"end": date(2025, 12, 31),
				"number": "K-1",
				"order_number": "K-ORDER",
				"order_date": date(2025, 1, 2),
				"time_budget": 3600,
				"budget_type": None,
				**values,
			},
		)

	def values(self, project: str | None = None) -> dict:
		held = self.held(project)
		return {
			name: getattr(held, name)
			for name in (
				"start",
				"end",
				"time_budget",
				"budget_type",
				"number",
				"order_number",
				"order_date",
			)
		}

	def test_filled_and_empty_fields_replace_what_kimai_holds_at_a_project_taken_over(self):
		order = self.order()
		for what, erpnext, expected in (
			(
				"filled",
				{**FILLED, "sales_order": order},
				{
					"start": date(2026, 12, 1),
					"end": date(2027, 1, 31),
					"time_budget": 45000,
					"budget_type": "month",
					"order_number": "INV-4711",
					"order_date": date(2026, 11, 30),
				},
			),
			(
				"empty",
				EMPTY,
				{
					"start": None,
					"end": None,
					"time_budget": 0,
					"budget_type": None,
					"order_number": None,
					"order_date": None,
				},
			),
		):
			with self.subTest(what):
				self.kimai_differs(name=f"Invented Project {what}", number=f"K-{what}")
				project = self.new_project(f"Invented Project {what}", **erpnext)
				self.on(*Group)

				result = self.run_a()

				self.assertEqual((result.adopted, result.failed), (1, 0))
				self.assertEqual(self.values(project), {**expected, "number": project})

	def test_a_field_emptied_later_empties_the_one_in_kimai(self):
		self.save(self.a.project, **FILLED, sales_order=self.order())
		self.on(*Group)
		self.run_a()

		self.save(self.a.project, **EMPTY, sales_order=None)
		self.run_a()

		self.assertEqual(
			self.values(),
			{
				"start": None,
				"end": None,
				"time_budget": 0,
				# The kind counts for a budget of money as well and stays with no hours.
				"budget_type": "month",
				"number": self.a.project,
				"order_number": None,
				"order_date": None,
			},
		)

	def test_a_value_changed_by_hand_in_kimai_goes_with_the_next_change_of_erpnext(self):
		self.save(self.a.project, **FILLED)
		self.on(Group.PERIOD, Group.HOURS)
		self.run_a()
		self.a.kimai.project(self.mapped_id()).time_budget = 60

		self.save(self.a.project, expected_end_date=date(2027, 2, 28))
		self.run_a()

		self.assertEqual((self.held().time_budget, self.held().end), (45000, date(2027, 2, 28)))
