"""An imported, mapped Timesheet is billed with ERPNext's own means, without a line of the app: a person submits it,
and ERPNext's "Create Sales Invoice" pulls it into an invoice (make_sales_invoice in
erpnext/projects/doctype/timesheet/timesheet.py:550-602 at v16.61.0). That function refuses a Timesheet without
billable hours, takes the billable rows that are on no invoice yet with their billing hours and amounts, and, given
an item, adds one line with the open hours as quantity and the amount divided by the hours as rate. Submitting the
invoice writes it onto the rows of the Timesheet and counts them as billed (update_time_sheet in
erpnext/accounts/doctype/sales_invoice/sales_invoice.py at v16.61.0).

So the fetch has to leave on the Timesheet what ERPNext reads there: the hours of the Kimai entry as billing hours
of a billable row, the customer, and a rate, which ERPNext fills from the Activity Type while the row has none
(update_cost in erpnext/projects/doctype/timesheet_detail/timesheet_detail.py:74-89 at v16.61.0).

The app calls none of this itself; the test does what a person does in the desk. What ERPNext needs for an invoice
beyond the records of the fetch (an item, a selling price list, the fiscal year of today) is made here, inside the
transaction of each test, which is rolled back. All data is invented."""

import datetime

import frappe
from erpnext.projects.doctype.timesheet.timesheet import make_sales_invoice
from frappe.utils import flt, getdate, nowdate
from frappe.utils.nestedset import get_root_of

from stempelwerk.tests.fetch_case import FetchCase
from stempelwerk.timesheet_fields import STATE

ITEM = "Invented Hourly Service"
UOM = "Hour"
PRICE_LIST = "Invented Selling Prices"
CURRENCY = "EUR"
# The billing rate of the mapped Activity Type per hour, in the currency of the company.
RATE = 120.0
# The decimal places the database keeps of a Float (decimal(21,9), frappe/database/mariadb/database.py:182 and
# frappe/database/postgres/database.py:137 at v16.61.0); a Kimai entry of 50 minutes is a fraction of an hour that
# never ends.
STORED_PLACES = 9


class TestERPNextBilling(FetchCase):
	def setUp(self):
		super().setUp()
		self.default_currency()
		self.fiscal_year()
		self.price_list()
		self.item = self.service_item()
		frappe.db.set_value("Activity Type", self.activity_type, {"billing_rate": RATE, "costing_rate": 0})

	# --- what ERPNext needs for an invoice ------------------------------------------------------------------------

	def default_currency(self):
		"""The currency of the company as the default currency of the site, which the setup wizard sets on a real
		site (Global Defaults, `default_currency`). A new Timesheet and a new invoice take their currency from it."""
		frappe.db.set_default("currency", CURRENCY)
		# The rollback of the test takes the value back; the defaults Frappe keeps in its cache go after it.
		self.addCleanup(frappe.clear_cache)

	def fiscal_year(self):
		"""A fiscal year that covers today, the calendar year when the site has none: ERPNext refuses an invoice
		whose posting date lies in no fiscal year."""
		day = getdate(nowdate())
		if frappe.db.exists(
			"Fiscal Year", {"year_start_date": ("<=", day), "year_end_date": (">=", day), "disabled": 0}
		):
			return
		frappe.get_doc(
			{
				"doctype": "Fiscal Year",
				"year": f"Invented {day.year}",
				"year_start_date": datetime.date(day.year, 1, 1),
				"year_end_date": datetime.date(day.year, 12, 31),
			}
		).insert(ignore_permissions=True)

	def price_list(self):
		"""A selling price list in the currency of the company as the default of the Selling Settings, which the
		setup wizard gives a real site."""
		if not frappe.db.exists("Price List", PRICE_LIST):
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": PRICE_LIST,
					"currency": CURRENCY,
					"selling": 1,
					"enabled": 1,
				}
			).insert(ignore_permissions=True)
		frappe.db.set_single_value("Selling Settings", "selling_price_list", PRICE_LIST)

	def service_item(self) -> str:
		"""A service item that is no stock item, sold by the hour."""
		if not frappe.db.exists("UOM", UOM):
			frappe.get_doc({"doctype": "UOM", "uom_name": UOM, "must_be_whole_number": 0}).insert(
				ignore_permissions=True
			)
		if not frappe.db.exists("Item", ITEM):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": ITEM,
					"item_name": ITEM,
					"item_group": frappe.db.get_value(
						"Item Group", {"is_group": 0}, "name", order_by="lft asc"
					)
					or get_root_of("Item Group"),
					"stock_uom": UOM,
					"is_stock_item": 0,
				}
			).insert(ignore_permissions=True)
		return ITEM

	# --- what a person does in the desk ---------------------------------------------------------------------------

	def imported(self, minutes: int):
		"""The Timesheet of a fetched Kimai entry of that many minutes, as the fetch left it."""
		entry = self.entry(begin=datetime.datetime(2026, 11, 3, 9, 0), minutes=minutes)
		self.assertIsNone(self.run_fetch().error_code)
		return self.timesheet(entry)

	def pulled(self, timesheet):
		"""The invoice ERPNext makes of the Timesheet, as the dialog of "Create Sales Invoice" asks for it: with the
		customer and the currency of the Timesheet and an item (timesheet.js:236-247 at v16.61.0)."""
		return make_sales_invoice(
			timesheet.name, item_code=self.item, customer=timesheet.customer, currency=timesheet.currency
		)

	# --- the claim ------------------------------------------------------------------------------------------------

	def test_the_fetch_leaves_the_hours_of_the_entry_as_billable_hours_with_the_rate_of_the_activity_type(
		self,
	):
		timesheet = self.imported(minutes=50)
		hours = 50 / 60

		self.assertEqual(timesheet.get(STATE), "Mapped")
		self.assertEqual(timesheet.docstatus, 0)
		self.assertEqual(timesheet.customer, self.customer)
		(row,) = timesheet.time_logs
		self.assertEqual(row.is_billable, 1)
		# ERPNext computes the hours of a row from its two times, to six decimal places (time_diff_in_hours in
		# frappe/utils/data.py at v16.61.0); the billing hours are the value the fetch wrote, as the database keeps it.
		self.assertAlmostEqual(row.hours, hours, places=6)
		self.assertAlmostEqual(row.billing_hours, hours, places=STORED_PLACES)
		self.assertEqual(row.billing_rate, RATE)
		self.assertEqual(flt(row.billing_amount, 2), 100.0)
		self.assertEqual(timesheet.total_billable_hours, row.billing_hours)
		self.assertEqual(timesheet.currency, CURRENCY)
		self.assertEqual(timesheet.total_billed_hours, 0)

	def test_a_submitted_timesheet_is_pulled_into_an_invoice_with_the_hours_of_the_entry(self):
		timesheet = self.imported(minutes=90)
		timesheet.submit()
		self.assertEqual(timesheet.docstatus, 1)

		invoice = self.pulled(timesheet)

		self.assertEqual(invoice.doctype, "Sales Invoice")
		self.assertEqual((invoice.customer, invoice.company), (self.customer, self.company))
		self.assertEqual(invoice.project, self.project)
		(pulled,) = invoice.timesheets
		(row,) = timesheet.time_logs
		self.assertEqual((pulled.time_sheet, pulled.timesheet_detail), (timesheet.name, row.name))
		self.assertEqual(pulled.billing_hours, 1.5)
		self.assertEqual(pulled.billing_amount, 1.5 * RATE)
		self.assertEqual(pulled.activity_type, self.activity_type)
		(line,) = invoice.items
		self.assertEqual((line.item_code, line.qty, line.rate), (self.item, 1.5, RATE))
		self.assertEqual(invoice.total_billing_hours, 1.5)
		self.assertEqual(invoice.total_billing_amount, 1.5 * RATE)

	def test_an_entry_of_uneven_minutes_reaches_the_invoice_without_a_difference_in_hours(self):
		timesheet = self.imported(minutes=50)
		timesheet.submit()

		invoice = self.pulled(timesheet)

		(row,) = timesheet.time_logs
		(pulled,) = invoice.timesheets
		(line,) = invoice.items
		self.assertAlmostEqual(row.billing_hours, 50 / 60, places=STORED_PLACES)
		self.assertEqual(pulled.billing_hours, row.billing_hours)
		self.assertEqual(line.qty, row.billing_hours)
		self.assertEqual(invoice.total_billing_hours, row.billing_hours)

	def test_the_invoice_is_saved_and_submitted_by_erpnext_and_counts_the_timesheet_as_billed(self):
		timesheet = self.imported(minutes=90)
		timesheet.submit()

		invoice = self.pulled(timesheet)
		invoice.insert()
		self.assertEqual(invoice.docstatus, 0)
		self.assertEqual(invoice.grand_total, 1.5 * RATE)
		invoice.submit()

		billed = frappe.get_doc("Timesheet", timesheet.name)
		(row,) = billed.time_logs
		self.assertEqual(row.sales_invoice, invoice.name)
		self.assertEqual(billed.total_billed_hours, 1.5)
		self.assertEqual(billed.per_billed, 100)
		self.assertEqual(billed.status, "Billed")
		# Nothing is left to bill, so ERPNext makes no second invoice of the same hours.
		with self.assertRaises(frappe.ValidationError):
			self.pulled(billed)

	def test_a_draft_that_was_never_submitted_is_pulled_as_well_and_erpnext_refuses_to_save_its_invoice(
		self,
	):
		# ERPNext's function does not ask for a submitted Timesheet; the invoice does, once it is saved
		# (validate_time_sheets_are_submitted in sales_invoice.py at v16.61.0).
		timesheet = self.imported(minutes=90)

		invoice = self.pulled(timesheet)
		self.assertEqual(invoice.timesheets[0].billing_hours, 1.5)
		with self.assertRaises(frappe.ValidationError):
			invoice.insert()
