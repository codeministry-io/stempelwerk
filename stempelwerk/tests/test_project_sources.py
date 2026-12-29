"""What the sync reads of a project of ERPNext for its period, its hours and its numbers."""

from datetime import date

import frappe
from frappe.tests import IntegrationTestCase

from stempelwerk.sync.project_fields import Order, Source
from stempelwerk.sync.project_sources import sources
from stempelwerk.tests import site_data


class ProjectSourcesTest(IntegrationTestCase):
	def setUp(self):
		self.project = site_data.project("Invented Project With Fields")
		self.other = site_data.project("Invented Project Without Fields")

	def order(self, docstatus: int) -> str:
		doc = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"name": f"Invented Order {frappe.generate_hash(length=6)}",
				"company": site_data.COMPANY,
				"docstatus": docstatus,
				"po_no": "INV-4711",
				"po_date": "2026-11-30",
			}
		)
		doc.db_insert()
		return doc.name

	def test_the_fields_of_a_project_and_of_its_order_are_read(self):
		values = {
			"expected_start_date": "2026-12-01",
			"expected_end_date": "2027-01-31",
			"stempelwerk_hours_budget": 8.2,
			"stempelwerk_hours_monthly": 1,
		}
		for docstatus in (0, 1, 2):
			with self.subTest(docstatus=docstatus):
				frappe.db.set_value("Project", self.project, {**values, "sales_order": self.order(docstatus)})

				self.assertEqual(
					sources([self.project]),
					{
						self.project: Source(
							self.project,
							date(2026, 12, 1),
							date(2027, 1, 31),
							8.2,
							True,
							Order(docstatus, "INV-4711", date(2026, 11, 30)),
						)
					},
				)

	def test_empty_fields_and_an_order_that_is_gone_are_empty(self):
		frappe.db.set_value("Project", self.other, "sales_order", "Invented Order Gone")

		self.assertEqual(
			sources([self.other, self.other]), {self.other: Source(self.other, None, None, 0.0, False, None)}
		)

	def test_of_the_order_of_another_company_nothing_is_read_but_that_it_is_one(self):
		order = self.order(1)
		frappe.db.set_value("Project", self.project, "sales_order", order)
		for company in (site_data.second_company(), None):
			with self.subTest(company=company):
				frappe.db.set_value("Sales Order", order, "company", company)

				self.assertEqual(sources([self.project])[self.project].order, Order(1, foreign=True))

	def test_a_project_that_does_not_exist_is_left_out(self):
		self.assertEqual(sources([]), {})
		self.assertEqual(list(sources([self.other, "Invented Project Gone"])), [self.other])
