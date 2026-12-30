"""The number of a project of ERPNext and the number and the date of its customer's order stand in Kimai, and a change
of the order arrives there without anybody saving the project. All data is invented."""

from datetime import date
from unittest.mock import patch

import frappe

from stempelwerk.sync import hooks as sync_hooks
from stempelwerk.sync import run
from stempelwerk.sync.project_fields import Group
from stempelwerk.tests import site_data
from stempelwerk.tests.project_fields_case import ProjectFieldsCase
from stempelwerk.tests.release_case import NOTE

ORDERED = date(2026, 11, 30)


def item() -> str:
	name, unit = "Invented Ordered Service", "Invented Unit"
	if not frappe.db.exists("UOM", unit):
		frappe.get_doc({"doctype": "UOM", "uom_name": unit}).insert(ignore_permissions=True)
	if not frappe.db.exists("Item", name):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": name,
				"item_group": site_data._leaf("Item Group", "item_group_name", "parent_item_group"),
				"stock_uom": unit,
				"is_stock_item": 0,
			}
		).insert(ignore_permissions=True)
	return name


def fiscal_year() -> None:
	"""An order needs the year it falls in, which a site without the setup wizard may lack."""
	if frappe.db.exists("Fiscal Year", {"year_start_date": "2026-01-01", "disabled": 0}):
		return
	frappe.get_doc(
		{
			"doctype": "Fiscal Year",
			"year": "Invented 2026",
			"year_start_date": "2026-01-01",
			"year_end_date": "2026-12-31",
		}
	).insert(ignore_permissions=True)


def price_list() -> str:
	name = "Invented Selling Prices"
	if not frappe.db.exists("Price List", name):
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": name,
				"currency": site_data.CURRENCY,
				"selling": 1,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
	return name


class SyncProjectNumbersTest(ProjectFieldsCase):
	def setUp(self):
		super().setUp()
		fiscal_year()

	def order(self, po_no: str | None = "INV-4711", po_date: date | None = ORDERED, side=None):
		"""A Sales Order of the customer of the project, not submitted yet."""
		side = side or self.a
		return frappe.get_doc(
			{
				"doctype": "Sales Order",
				"company": side.company,
				"customer": side.customer,
				"transaction_date": "2026-12-01",
				"delivery_date": "2026-12-31",
				"po_no": po_no,
				"po_date": po_date,
				"ignore_pricing_rule": 1,
				"selling_price_list": price_list(),
				"price_list_currency": site_data.CURRENCY,
				"plc_conversion_rate": 1,
				"items": [{"item_code": item(), "qty": 1, "rate": 100, "delivery_date": "2026-12-31"}],
			}
		).insert()

	def numbers(self, project: str | None = None) -> tuple:
		held = self.held(project)
		return held.number, held.order_number, held.order_date

	def noted(self, side=None) -> list[str]:
		return frappe.get_all(NOTE, filters={"company": (side or self.a).company}, pluck="record")

	def test_a_project_without_an_order_gets_its_own_number_alone(self):
		self.on(Group.NUMBERS)
		new = self.new_project("Invented Numbered Project")

		result = self.run_a()

		self.assertEqual(self.numbers(), (self.a.project, None, None))
		self.assertEqual(self.numbers(new), (new, None, None))
		self.assertEqual((result.created, result.updated, result.failed), (1, 1, 0))

	def test_the_number_kimai_gives_a_new_project_itself_is_replaced(self):
		self.on(Group.NUMBERS)
		self.a.kimai.counts_projects = True
		new = self.new_project("Invented Numbered Project")

		self.run_a()

		self.assertEqual(self.numbers(new), (new, None, None))

	def test_an_order_counts_from_its_submit_to_its_cancel_without_a_save_of_the_project(self):
		order = self.order()
		self.save(self.a.project, sales_order=order.name)
		self.on(Group.NUMBERS)
		self.run_a()
		self.assertEqual(self.numbers(), (self.a.project, None, None))

		with self.subTest("submitted"):
			order.submit()
			self.assertEqual(self.noted(), [self.a.project])
			self.run_a()
			self.assertEqual(self.numbers(), (self.a.project, "INV-4711", ORDERED))

		with self.subTest("changed after the submit"):
			order.reload()
			order.update({"po_no": "INV-4712", "po_date": date(2026, 12, 2)}).save()
			self.assertEqual(self.noted(), [self.a.project])
			self.run_a()
			self.assertEqual(self.numbers(), (self.a.project, "INV-4712", date(2026, 12, 2)))

		with self.subTest("cancelled"):
			order.reload()
			order.cancel()
			self.assertEqual(self.noted(), [self.a.project])
			self.run_a()
			self.assertEqual(self.numbers(), (self.a.project, None, None))

	def test_another_order_of_the_project_brings_its_own_numbers(self):
		first, second = self.order("INV-1").submit(), self.order("INV-2", date(2026, 12, 3)).submit()
		self.on(Group.NUMBERS)
		for order, expected in ((first, ("INV-1", ORDERED)), (second, ("INV-2", date(2026, 12, 3)))):
			with self.subTest(expected):
				self.save(self.a.project, sales_order=order.name)
				self.run_a()
				self.assertEqual(self.numbers()[1:], expected)

		self.save(self.a.project, sales_order=None)
		self.run_a()
		self.assertEqual(self.numbers()[1:], (None, None))

	def test_every_project_of_the_order_is_noted_and_no_other(self):
		order = self.order()
		other = self.new_project("Invented Second Project Of The Order", sales_order=order.name)
		self.new_project("Invented Project Of No Order")
		kept = self.project("Invented Project Not Released", self.a.customer, self.a)
		self.save(kept, sales_order=order.name)
		self.save(self.a.project, sales_order=order.name)
		self.on(Group.NUMBERS)
		self.run_a()

		order.submit()

		self.assertEqual(sorted(self.noted()), sorted([self.a.project, other]))

	def test_an_order_is_nothing_to_a_connection_without_the_numbers_or_without_projects(self):
		order = self.order()
		self.save(self.a.project, sales_order=order.name)
		self.on(Group.PERIOD, Group.HOURS)
		self.on(Group.NUMBERS, side=self.b)
		self.run_a()
		self.sync(self.b)

		order.submit()
		self.assertEqual((self.noted(), self.noted(self.b)), ([], []))

		self.on(Group.NUMBERS)
		self.run_a()
		self.change(self.a, sync_projects=0)
		order.reload()
		order.update({"po_no": "INV-4712"}).save()
		self.assertEqual(self.noted(), [])

	def test_an_order_is_nothing_to_a_project_of_another_company_or_of_none(self):
		"""Nothing of such an order goes to Kimai, so there is nothing to note a project for."""
		for company in (self.b.company, None):
			with self.subTest(company=company):
				order = self.order()
				self.save(self.b.project, sales_order=order.name)
				frappe.db.set_value("Project", self.b.project, "company", company)
				for side in self.sides:
					self.on(Group.NUMBERS, side=side)
					self.sync(side)
				frappe.db.delete(NOTE)
				steps = {
					"submitted": lambda order=order: order.submit(),
					"changed": lambda order=order: order.update({"po_no": "INV-4712"}).save(),
					"cancelled": lambda order=order: order.cancel(),
				}
				for step, act in steps.items():
					with self.subTest(step), patch.object(run, "queue") as queue:
						order.reload()
						act()
						self.assertEqual(frappe.get_all(NOTE, fields=["company", "record"]), [])
						queue.assert_not_called()
					frappe.db.delete(NOTE)

	def test_an_order_is_saved_even_when_its_projects_cannot_be_noted(self):
		order = self.order()
		self.save(self.a.project, sales_order=order.name)
		self.on(Group.NUMBERS)
		self.run_a()
		before = frappe.db.count("Error Log")

		with patch.object(sync_hooks, "note", side_effect=RuntimeError("an invented error")):
			order.submit()

		self.assertEqual(frappe.db.get_value("Sales Order", order.name, "docstatus"), 1)
		self.assertEqual(frappe.db.count("Error Log"), before + 1)
		self.assertEqual(self.noted(), [])
