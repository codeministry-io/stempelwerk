"""Two companies, each with a connection to a Kimai of its own, whose ids are the same numbers for different things.
All data is invented."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from stempelwerk.kimai import fetch, site
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import FakeKimai, FakeKimaiNetwork
from stempelwerk.timesheet_fields import COMPANY, KIMAI_ID

START_DATE = "2026-11-01"
IDS = {"customer": 7, "project": 8, "activity": 9, "user": 10}


class Side:
	"""One company with its Kimai, its records in ERPNext and its mappings."""

	def __init__(self, company: str, letter: str):
		self.company = company
		self.token = f"invented-token-of-side-{letter}"
		self.url = f"https://kimai-{letter}.example.com"
		self.kimai = FakeKimai(token=self.token, base_url=self.url)
		self.customer = site_data.customer(name=f"Two Test Customer {letter}")
		self.project = site_data.project(
			name=f"Two Test Project {letter}", customer=self.customer, company=company
		)
		self.activity_type = site_data.activity_type(name=f"Two Test Activity {letter}")
		self.employee = site_data.employee(name=f"Two Test Person {letter}", company=company)
		self.kimai.add_customer(f"Invented Customer {letter}", id=IDS["customer"])
		self.kimai.add_project(f"Invented Project {letter}", customer=IDS["customer"], id=IDS["project"])
		self.kimai.add_activity(f"Invented Activity {letter}", id=IDS["activity"])
		self.kimai.add_user(f"person.{letter}.example", id=IDS["user"])

	def entry(self, **values) -> int:
		return self.kimai.add_entry(
			**{"user": IDS["user"], "project": IDS["project"], "activity": IDS["activity"], **values}
		)

	def targets(self) -> dict[tuple[str, int], str]:
		return {
			("Customer", IDS["customer"]): self.customer,
			("Project", IDS["project"]): self.project,
			("Activity", IDS["activity"]): self.activity_type,
			("User", IDS["user"]): self.employee,
		}


class TwoConnectionsCase(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.a = Side(site_data.company(), "a")
		self.b = Side(site_data.second_company(), "b")
		self.sides = (self.a, self.b)
		self.network = FakeKimaiNetwork(self.a.kimai, self.b.kimai)
		hook = patch.object(site, "transport", self.network.transport())
		hook.start()
		self.addCleanup(hook.stop)
		for setting in ("ignore_user_time_overlap", "ignore_employee_time_overlap"):
			frappe.db.set_single_value("Projects Settings", setting, 0)
		for side in self.sides:
			self.connect(side)
			for (kind, kimai_id), target in side.targets().items():
				self.map(side, kind, kimai_id, target)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		super().tearDown()

	def connect(self, side: Side, **values):
		doc = frappe.get_doc(
			{
				"doctype": "Kimai Connection",
				"company": side.company,
				"enabled": 1,
				"kimai_url": side.url,
				"api_token": side.token,
				"start_date": START_DATE,
				**values,
			}
		)
		return doc.insert()

	def change(self, side: Side, **values):
		doc = frappe.get_doc("Kimai Connection", side.company)
		doc.update(values)
		return doc.save()

	def map(self, side: Side, kind: str, kimai_id: int, target: str):
		return frappe.get_doc(
			{
				"doctype": "Kimai Mapping",
				"company": side.company,
				"kind": kind,
				"kimai_id": kimai_id,
				"target": target,
			}
		).insert()

	def fetch(self, *sides: Side):
		return [fetch.run(side.company) for side in sides or self.sides]

	def timesheets(self, side: Side) -> list:
		names = frappe.get_all("Timesheet", filters={COMPANY: side.company}, pluck="name", order_by="name")
		return [frappe.get_doc("Timesheet", name) for name in names]

	def timesheet(self, side: Side, entry_id: int):
		found = [doc for doc in self.timesheets(side) if doc.get(KIMAI_ID) == str(entry_id)]
		self.assertEqual(len(found), 1)
		return found[0]
