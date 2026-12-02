"""ISC-23 on a real site: "create draft" makes exactly one Sales Invoice draft for the customer and the period, links
its Timesheets and bills the rates ERPNext set; every refusal creates nothing and leaves every Timesheet a draft.
All data is invented."""

from datetime import datetime
from decimal import Decimal
from unittest.mock import patch

import frappe
from erpnext.projects.doctype.timesheet.timesheet import Timesheet
from frappe.utils import nowdate

from stempelwerk import api
from stempelwerk.billing import draft_plan
from stempelwerk.tests import site_data
from stempelwerk.tests.draft_case import RATE, DraftCase


class TestDrafts(DraftCase):
	def test_one_draft_for_the_customer_with_the_lines_of_the_preview(self):
		preview = self.preview()
		answer = api.create_draft(**self.request())

		# The activity report hangs on the draft; test_report_pdf checks the file itself.
		self.assertTrue(answer["report"].startswith("/private/files/"))
		self.assertEqual(self.new_invoices(), [answer["invoice"]])
		invoice = frappe.get_doc("Sales Invoice", answer["invoice"])
		self.assertEqual(
			(invoice.docstatus, invoice.customer, invoice.company, invoice.currency),
			(0, self.customer, self.company, site_data.CURRENCY),
		)
		self.assertEqual(str(invoice.posting_date), nowdate())
		self.assertEqual((str(invoice.from_date), str(invoice.to_date)), ("2026-11-01", "2026-11-30"))
		self.assertEqual(self.item_rows(invoice.name), self.preview_rows(preview))
		self.assertEqual(Decimal(str(invoice.net_total)), Decimal(preview["total"]))
		# 50 and 70 minutes on a 15-minute step are 1 h and 1.25 h at the rate of the Activity Type.
		self.assertEqual(
			self.item_rows(invoice.name), [(self.item, Decimal("2.25"), Decimal(RATE), Decimal(270))]
		)

	def test_the_timesheets_are_linked_and_submitted_and_the_other_customer_is_untouched(self):
		invoice = frappe.get_doc("Sales Invoice", self.create())
		self.assertEqual(self.billed(invoice.name), sorted([self.name_of(self.a1), self.name_of(self.a2)]))
		for row in invoice.timesheets:
			log = frappe.get_doc("Timesheet", row.time_sheet).time_logs[0]
			self.assertEqual(row.timesheet_detail, log.name)
			self.assertEqual(str(row.from_time), str(log.from_time))
			self.assertGreater(row.billing_hours, 0)
		self.assertEqual(
			(self.docstatus(self.a1), self.docstatus(self.a2), self.docstatus(self.b1)), (1, 1, 0)
		)
		self.assertFalse(frappe.db.exists("Sales Invoice", {"customer": self.other_customer, "docstatus": 0}))

	def test_a_blocked_customer_is_refused(self):
		unmapped_activity = self.kimai.add_activity("Invented Unmapped Workshop")
		self.entry(
			project=self.kimai_other_project, activity=unmapped_activity, begin=datetime(2026, 11, 6, 12, 0)
		)
		self.run_fetch()
		self.assert_refused("blocked", customer=self.other_customer)
		self.assertEqual(self.docstatus(self.b1), 0)

	def test_nothing_billable_is_refused(self):
		self.assert_refused("nothing_billable", month="2026-09")

	def test_an_entry_without_a_rate_refuses_the_whole_draft(self):
		log = self.timesheet(self.a1).time_logs[0].name
		frappe.db.set_value("Timesheet Detail", log, "billing_rate", 0)
		self.assert_refused("no_rate")
		self.assertEqual((self.docstatus(self.a1), self.docstatus(self.a2)), (0, 0))

	def test_without_a_selling_price_list_nothing_is_created(self):
		frappe.db.set_single_value("Selling Settings", "selling_price_list", None)
		self.assert_refused("no_price_list")
		self.assertEqual(self.docstatus(self.a1), 0)

	def test_a_price_list_in_another_currency_is_refused(self):
		name = "Draft Test Selling USD"
		if not frappe.db.exists("Price List", name):
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": name,
					"currency": "USD",
					"selling": 1,
					"enabled": 1,
				}
			).insert(ignore_permissions=True)
		frappe.db.set_value("Customer", self.customer, "default_price_list", name)
		self.assert_refused("price_list_currency")

	def test_without_a_fiscal_year_for_today_nothing_is_created(self):
		today = nowdate()
		for name in frappe.get_all(
			"Fiscal Year", {"year_start_date": ("<=", today), "year_end_date": (">=", today)}, pluck="name"
		):
			frappe.db.set_value("Fiscal Year", name, "disabled", 1)
		# ERPNext caches the fiscal years; the cache is dropped now and again after the rollback.
		frappe.cache.delete_value("fiscal_years")
		self.addCleanup(frappe.cache.delete_value, "fiscal_years")
		self.assert_refused("no_fiscal_year")
		self.assertEqual((self.docstatus(self.a1), self.docstatus(self.a2)), (0, 0))

	def test_a_timesheet_that_cannot_be_submitted_refuses_and_is_named(self):
		with (
			patch.object(
				Timesheet, "validate_mandatory_fields", side_effect=frappe.ValidationError("Invented reason")
			),
			self.assertRaises(frappe.ValidationError) as caught,
		):
			self.create()
		self.assertEqual(caught.exception.refusal, "timesheet_not_submittable")
		self.assertIn(min(self.name_of(self.a1), self.name_of(self.a2)), str(caught.exception))
		self.assertEqual(self.new_invoices(), [])
		self.assertEqual((self.docstatus(self.a1), self.docstatus(self.a2)), (0, 0))

	def test_a_draft_that_would_differ_from_the_preview_is_rolled_back(self):
		with patch.object(draft_plan, "differences", return_value=(1,)):
			self.assert_refused("draft_differs")
		self.assertEqual((self.docstatus(self.a1), self.docstatus(self.a2)), (0, 0))

	def test_an_unknown_customer_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.create(customer="Invented Customer That Does Not Exist")
		self.assertEqual(self.new_invoices(), [])
