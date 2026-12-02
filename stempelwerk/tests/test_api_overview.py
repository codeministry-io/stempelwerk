"""The data of the billing page on a real site: overview, entries and preview after a fetch from the fake Kimai.

Two ERPNext customers get entries: the first two ready ones, the second a ready one and one whose Kimai activity
has no mapping. One more entry belongs to a Kimai customer without a mapping, and one lies in October. The Activity
Type carries the rate, which ERPNext copies into each time log when the fetch saves it. All data is invented."""

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import get_datetime, get_system_timezone, getdate, nowdate

from stempelwerk import api
from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import (
	EntryState,
	OpenEntry,
	build_overview,
	calendar_month,
	overview_as_json,
	period_as_json,
	previous_month,
)
from stempelwerk.billing.rounding import RoundingRule
from stempelwerk.mapping.rules import MappingKind
from stempelwerk.tests import site_data
from stempelwerk.tests.fetch_case import FetchCase
from stempelwerk.timesheet_fields import REFERENCES

RATE = 120
DESCRIPTION = "Invented work on the example project"
PAGE = "stempelwerk-billing"
WITHOUT_ROLE = "stempelwerk-overview-no-role@example.com"
NOVEMBER = {"month": "2026-11", "rule": "15"}


class TestApiOverview(FetchCase):
	def setUp(self):
		super().setUp()
		# ERPNext takes the rate of an Activity Cost of the employee before the one of the Activity Type, so none
		# may be left on the site for this pair.
		frappe.db.delete("Activity Cost", {"employee": self.employee, "activity_type": self.activity_type})
		frappe.db.set_value("Activity Type", self.activity_type, "billing_rate", RATE)
		self.settings(start_date="2026-10-01")

		self.other_customer = site_data.customer(name="Overview Test Customer B")
		self.other_project = site_data.project(name="Overview Test Project B", customer=self.other_customer)
		kimai_other_customer = self.kimai.add_customer("Invented Second Customer Ltd")
		self.kimai_other_project = self.kimai.add_project("Invented Shop", customer=kimai_other_customer)
		self.map("Customer", kimai_other_customer, self.other_customer)
		self.map("Project", self.kimai_other_project, self.other_project)
		unmapped_activity = self.kimai.add_activity("Invented Unmapped Workshop")
		lone_customer = self.kimai.add_customer("Invented Unmapped Customer Ltd")
		lone_project = self.kimai.add_project("Invented Unmapped Project", customer=lone_customer)

		# Each at noon on its own day, so no zone of a test site moves one into another day or month.
		self.a1 = self.entry(begin=datetime(2026, 11, 3, 12, 0), minutes=50)
		self.a2 = self.entry(begin=datetime(2026, 11, 4, 12, 0), minutes=70)
		self.b1 = self.entry(project=self.kimai_other_project, begin=datetime(2026, 11, 5, 12, 0), minutes=30)
		self.b2 = self.entry(
			project=self.kimai_other_project,
			activity=unmapped_activity,
			begin=datetime(2026, 11, 6, 12, 0),
			minutes=45,
		)
		self.lone = self.entry(project=lone_project, begin=datetime(2026, 11, 9, 12, 0), minutes=60)
		self.october = self.entry(begin=datetime(2026, 10, 30, 12, 0), minutes=60)
		result = self.run_fetch()
		self.assertIsNone(result.error_code)
		self.zone = ZoneInfo(get_system_timezone())

	# --- helpers --------------------------------------------------------------------------------------------------

	def overview(self, **values) -> dict:
		return api.overview(**{**NOVEMBER, "grouping": "project", **values})

	def row(self, answer: dict, customer: str) -> dict:
		(found,) = [row for row in answer["customers"] if row["customer"] == customer]
		return found

	def open_entry(self, kimai_id: int, seconds: int, project: str, activity: str, **values) -> OpenEntry:
		"""The open entry of a fetched Kimai entry, built by hand from what the test put into Kimai."""
		doc = self.timesheet(kimai_id)
		return OpenEntry(
			reference=doc.name,
			begin=get_datetime(doc.time_logs[0].from_time).replace(tzinfo=self.zone),
			person=frappe.db.get_value("Employee", self.employee, "employee_name"),
			project=project,
			activity=activity,
			item=self.item,
			description=DESCRIPTION,
			seconds=seconds,
			**{"rate": Decimal(RATE), "state": EntryState.READY, **values},
		)

	def attach_to_draft_invoice(self, kimai_id: int) -> str:
		"""A draft Sales Invoice of the first customer that names the entry's time log in its table of Timesheets.
		The row is written directly, so the test rests on the row the reader looks at and not on how a draft is made."""
		site_data.fiscal_year("2026-11-30")
		site_data.price_list()
		invoice = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": self.company,
				"customer": self.customer,
				"set_posting_time": 1,
				"posting_date": "2026-11-30",
				"due_date": "2026-12-30",
				# The currency of the test company, named because a fresh site has another default currency.
				"currency": site_data.CURRENCY,
				"conversion_rate": 1,
				"selling_price_list": site_data.price_list(),
				"price_list_currency": site_data.CURRENCY,
				"plc_conversion_rate": 1,
				"items": [{"item_code": self.item, "qty": 1, "rate": 1}],
			}
		).insert(ignore_permissions=True)
		doc = self.timesheet(kimai_id)
		frappe.get_doc(
			{
				"doctype": "Sales Invoice Timesheet",
				"parent": invoice.name,
				"parenttype": "Sales Invoice",
				"parentfield": "timesheets",
				"idx": 1,
				"time_sheet": doc.name,
				"timesheet_detail": doc.time_logs[0].name,
				"billing_hours": 1,
			}
		).db_insert()
		return invoice.name

	# --- the overview ---------------------------------------------------------------------------------------------

	def test_the_overview_is_what_the_pure_layer_computes_from_the_same_entries(self):
		answer = self.overview()
		project_a = frappe.db.get_value("Project", self.project, "project_name")
		project_b = frappe.db.get_value("Project", self.other_project, "project_name")
		expected = build_overview(
			{
				self.customer: [
					self.open_entry(self.a1, 3000, project_a, self.activity_type),
					self.open_entry(self.a2, 4200, project_a, self.activity_type),
				],
				self.other_customer: [
					self.open_entry(self.b1, 1800, project_b, self.activity_type),
					self.open_entry(
						self.b2,
						2700,
						project_b,
						"Invented Unmapped Workshop",
						rate=None,
						state=EntryState.UNMAPPED,
						missing=(MappingKind.ACTIVITY,),
					),
				],
			},
			[
				self.open_entry(
					self.lone,
					3600,
					"Invented Unmapped Project",
					self.activity_type,
					state=EntryState.UNMAPPED,
					missing=(MappingKind.CUSTOMER, MappingKind.PROJECT),
				)
			],
			rule=RoundingRule.FIFTEEN,
			grouping=Grouping("project"),
			unit=Decimal(answer["unit"]),
			zone=self.zone,
		)
		self.assertEqual(
			answer,
			{
				"period": period_as_json(calendar_month(2026, 11)),
				**overview_as_json(expected),
				"currency": answer["currency"],
			},
		)
		# The company's currency, the one the draft takes, never the site's default.
		company_currency = frappe.get_cached_value("Company", self.company, "default_currency")
		self.assertEqual(answer["currency"]["code"], company_currency)

	def test_without_a_period_the_overview_takes_the_previous_month_of_the_sites_today(self):
		answer = api.overview(rule="15", grouping="project")
		self.assertEqual(answer["period"], period_as_json(previous_month(getdate(nowdate()))))

	def test_the_entries_without_a_customer_are_listed_and_none_is_billable(self):
		answer = api.entries(**NOVEMBER)
		self.assertIsNone(answer["customer"])
		self.assertEqual(answer["entries"], [])
		self.assertEqual([row["reference"] for row in answer["left_out"]], [self.timesheet(self.lone).name])
		self.assertEqual(answer["left_out"][0]["missing"], ["Customer", "Project"])
		with self.assertRaises(frappe.ValidationError):
			api.preview(grouping="project", **NOVEMBER)
		frappe.clear_messages()

	def test_the_overview_gives_the_hand_computed_figures_of_a_15_minute_rounding(self):
		answer = self.overview()
		self.assertEqual(answer["unit"], "0.01")
		first = self.row(answer, self.customer)
		# 50 minutes become 60 and 70 become 75: 2.25 hours at 120.
		self.assertEqual(first["status"], "ready")
		self.assertEqual(first["amount"], "270.00")
		self.assertEqual(first["duration"]["recorded"], 7200)
		self.assertEqual(first["duration"]["billed"], 8100)
		self.assertEqual(first["duration"]["billed_hours"], "2.25")
		self.assertEqual(first["counts"]["entries"], 2)
		second = self.row(answer, self.other_customer)
		# The unmapped activity blocks the customer; the ready half hour is still priced.
		self.assertEqual(second["status"], "blocked")
		self.assertEqual(second["amount"], "60.00")
		self.assertEqual(
			{key: second["counts"][key] for key in ("entries", "billed", "unmapped")},
			{"entries": 2, "billed": 1, "unmapped": 1},
		)
		self.assertEqual(
			[row["customer"] for row in answer["customers"]], [self.other_customer, self.customer]
		)
		self.assertEqual(answer["unassigned"]["entries"], 1)
		self.assertEqual(answer["unassigned"]["recorded"], 3600)
		self.assertEqual(answer["totals"]["amount"], "330.00")
		self.assertEqual(answer["totals"]["customers"], {"ready": 1, "blocked": 1, "nothing_open": 0})
		self.assertEqual(answer["totals"]["unmapped"], 2)

	def test_an_entry_outside_the_period_is_not_there(self):
		self.assertEqual(self.row(self.overview(), self.customer)["counts"]["entries"], 2)
		october = self.overview(month="2026-10")
		self.assertEqual([row["customer"] for row in october["customers"]], [self.customer])
		self.assertEqual(self.row(october, self.customer)["counts"]["entries"], 1)
		self.assertEqual(october["unassigned"]["entries"], 0)

	def test_the_previous_month_is_the_period_the_page_opens_on(self):
		# The contract takes no period as missing; the page sends the previous month of the site's today.
		period = previous_month(getdate(nowdate()))
		answer = self.overview(month=f"{period.first:%Y-%m}")
		self.assertEqual(answer["period"], period_as_json(period))
		self.assertIsNotNone(answer["period"]["month"])

	def test_an_entry_on_a_draft_sales_invoice_is_no_longer_open_and_open_again_once_it_is_cancelled(self):
		invoice = self.attach_to_draft_invoice(self.a1)
		first = self.row(self.overview(), self.customer)
		self.assertEqual(first["counts"]["entries"], 1)
		# 70 minutes become 75: 1.25 hours at 120.
		self.assertEqual(first["amount"], "150.00")
		frappe.db.set_value("Sales Invoice", invoice, "docstatus", 2, update_modified=False)
		self.assertEqual(self.row(self.overview(), self.customer)["counts"]["entries"], 2)

	def test_a_timesheet_whose_references_cannot_be_read_blocks_its_customer_and_is_named(self):
		name = self.timesheet(self.a1).name
		frappe.db.set_value("Timesheet", name, REFERENCES, "{", update_modified=False)
		answer = self.overview()
		self.assertEqual(
			answer["unreadable"], [{"timesheet": name, "customer": self.customer, "reason": "references"}]
		)
		first = self.row(answer, self.customer)
		self.assertEqual((first["status"], first["blocks"]["unreadable"]), ("blocked", 1))
		self.assertEqual(self.row(answer, self.other_customer)["counts"]["billed"], 1)
		# Nothing of it is ever billed: the customer's own answers still refuse.
		with self.assertRaises(frappe.ValidationError) as caught:
			api.preview(customer=self.customer, grouping="project", **NOVEMBER)
		self.assertIn(name, str(caught.exception))
		with self.assertRaises(frappe.ValidationError):
			api.entries(customer=self.customer, **NOVEMBER)
		frappe.clear_messages()
		# Another customer's answer does not depend on it.
		self.assertEqual(api.entries(customer=self.other_customer, **NOVEMBER)["counts"]["billed"], 1)

	# --- entries and preview --------------------------------------------------------------------------------------

	def test_the_entries_of_a_customer_give_the_recorded_and_billed_durations_and_the_missing_part(self):
		answer = api.entries(customer=self.other_customer, **NOVEMBER)
		self.assertEqual(answer["customer"], self.other_customer)
		self.assertEqual(answer["period"], period_as_json(calendar_month(2026, 11)))
		(billed,) = answer["entries"]
		self.assertEqual(billed["reference"], self.timesheet(self.b1).name)
		self.assertEqual(billed["amount"], "60.00")
		self.assertEqual((billed["duration"]["recorded"], billed["duration"]["billed"]), (1800, 1800))
		(left_out,) = answer["left_out"]
		self.assertEqual(left_out["reference"], self.timesheet(self.b2).name)
		self.assertEqual(left_out["reason"], "unmapped")
		self.assertEqual(left_out["missing"], ["Activity"])
		self.assertEqual(left_out["activity"], "Invented Unmapped Workshop")
		self.assertEqual((left_out["duration"]["recorded"], left_out["duration"]["billed"]), (2700, 2700))
		self.assertEqual(answer["counts"]["unmapped"], 1)

	def test_the_preview_of_a_customer_gives_the_lines_of_the_draft(self):
		answer = api.preview(customer=self.customer, grouping="project", **NOVEMBER)
		self.assertEqual(answer["status"], "ready")
		(line,) = answer["lines"]
		self.assertEqual(line["seconds"], 8100)
		self.assertEqual(line["quantity"], "2.25")
		self.assertEqual(line["amount"], "270.00")
		self.assertEqual(line["item"], self.item)
		self.assertEqual(
			sorted(line["entries"]), sorted(self.timesheet(kimai_id).name for kimai_id in (self.a1, self.a2))
		)
		self.assertEqual(answer["total"], "270.00")
		by_entry = api.preview(customer=self.customer, grouping="entry", **NOVEMBER)
		self.assertEqual([line["amount"] for line in by_entry["lines"]], ["120.00", "150.00"])

	def test_a_customer_that_does_not_exist_is_refused(self):
		with self.assertRaises(frappe.DoesNotExistError):
			api.preview(customer="Overview Test Nobody", grouping="project", **NOVEMBER)

	# --- access and the page --------------------------------------------------------------------------------------

	def test_a_user_without_a_role_of_the_page_is_refused(self):
		if not frappe.db.exists("User", WITHOUT_ROLE):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": WITHOUT_ROLE,
					"first_name": "Without Role",
					"send_welcome_email": 0,
					"user_type": "System User",
				}
			).insert(ignore_permissions=True)
		frappe.set_user(WITHOUT_ROLE)
		for call in (
			lambda: self.overview(),
			lambda: api.entries(customer=self.customer, **NOVEMBER),
			lambda: api.preview(customer=self.customer, grouping="project", **NOVEMBER),
		):
			with self.assertRaises(frappe.PermissionError):
				call()

	def test_the_page_exists_with_its_two_roles(self):
		self.assertTrue(frappe.db.exists("Page", PAGE))
		self.assertEqual(frappe.db.get_value("Page", PAGE, "title"), "Billing")
		roles = frappe.get_all("Has Role", filters={"parent": PAGE, "parenttype": "Page"}, pluck="role")
		self.assertEqual(sorted(roles), ["Accounts Manager", "Accounts User"])
