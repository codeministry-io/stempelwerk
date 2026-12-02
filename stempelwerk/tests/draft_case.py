"""The common ground of the bench tests of the invoice draft: the ground of the fetch tests, a rate on the Activity
Type, which ERPNext copies into each time log when the fetch saves it, the fiscal year of today and the selling
price list in the company's currency, a second customer with its own project, and the entries of November fetched
from the fake Kimai. All data is invented.

Each test runs in the transaction of IntegrationTestCase and is rolled back afterwards; a whitelisted request
commits itself, a direct call as here does not, so nothing a test writes stays on the site."""

from datetime import datetime
from decimal import Decimal

import frappe

from stempelwerk import api
from stempelwerk.tests import site_data
from stempelwerk.tests.fetch_case import FetchCase

RATE = 120
NOVEMBER = {"month": "2026-11", "rule": "15", "grouping": "project"}


class DraftCase(FetchCase):
	def setUp(self):
		super().setUp()
		# ERPNext takes the rate of an Activity Cost of the employee before the one of the Activity Type, so none may
		# be left on the site for this pair.
		frappe.db.delete("Activity Cost", {"employee": self.employee, "activity_type": self.activity_type})
		frappe.db.set_value("Activity Type", self.activity_type, "billing_rate", RATE)
		self.settings(start_date="2026-10-01")
		site_data.fiscal_year()
		site_data.price_list()
		frappe.db.set_value("Customer", self.customer, "default_price_list", None)

		self.other_customer = site_data.customer(name="Draft Test Customer B")
		self.other_project = site_data.project(name="Draft Test Project B", customer=self.other_customer)
		kimai_other_customer = self.kimai.add_customer("Invented Draft Customer B Ltd")
		self.kimai_other_project = self.kimai.add_project(
			"Invented Draft Shop", customer=kimai_other_customer
		)
		self.map("Customer", kimai_other_customer, self.other_customer)
		self.map("Project", self.kimai_other_project, self.other_project)

		self.add_entries()
		result = self.run_fetch()
		self.assertIsNone(result.error_code)
		self.before = set(frappe.get_all("Sales Invoice", pluck="name"))

	def tearDown(self):
		frappe.clear_messages()
		super().tearDown()

	def add_entries(self):
		"""Each at noon on its own day, so no zone of a test site moves one into another day or month. 50 minutes
		are 0.833 h unrounded, so the rule "none" prices a quantity ERPNext has to cut."""
		self.a1 = self.entry(begin=datetime(2026, 11, 3, 12, 0), minutes=50)
		self.a2 = self.entry(begin=datetime(2026, 11, 4, 12, 0), minutes=70)
		self.b1 = self.entry(project=self.kimai_other_project, begin=datetime(2026, 11, 5, 12, 0), minutes=30)

	# --- requests -------------------------------------------------------------------------------------------------

	def request(self, customer: str | None = None, **values) -> dict:
		return {"customer": customer or self.customer, **NOVEMBER, **values}

	def create(self, customer: str | None = None, **values) -> str:
		return api.create_draft(**self.request(customer, **values))["invoice"]

	def preview(self, customer: str | None = None, **values) -> dict:
		return api.preview(**self.request(customer, **values))

	def assert_refused(self, code: str, call=None, **values):
		"""The call is refused with the stable code and creates no invoice."""
		before = self.new_invoices()
		with self.assertRaises(frappe.ValidationError) as caught:
			(call or self.create)(**values)
		self.assertEqual(getattr(caught.exception, "refusal", None), code, str(caught.exception))
		self.assertEqual(self.new_invoices(), before)
		frappe.clear_messages()

	# --- reading back ---------------------------------------------------------------------------------------------

	def new_invoices(self) -> list[str]:
		return sorted(set(frappe.get_all("Sales Invoice", pluck="name")) - self.before)

	def name_of(self, entry_id: int) -> str:
		return self.timesheet(entry_id).name

	def docstatus(self, entry_id: int) -> int:
		return frappe.db.get_value("Timesheet", self.name_of(entry_id), "docstatus")

	def billed(self, invoice: str) -> list[str]:
		return sorted(row.time_sheet for row in frappe.get_doc("Sales Invoice", invoice).timesheets)

	def item_rows(self, invoice: str) -> list[tuple]:
		"""The item rows as ERPNext stored them: item, quantity, rate and amount."""
		return [
			(row.item_code, Decimal(str(row.qty)), Decimal(str(row.rate)), Decimal(str(row.amount)))
			for row in frappe.get_doc("Sales Invoice", invoice).items
		]

	@staticmethod
	def preview_rows(preview: dict) -> list[tuple]:
		return [
			(line["item"], Decimal(line["quantity"]), Decimal(line["rate"]), Decimal(line["amount"]))
			for line in preview["lines"]
		]
