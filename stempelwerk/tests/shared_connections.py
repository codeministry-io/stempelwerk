"""Two companies whose connections lead to one and the same Kimai: each has a customer, a project and a person there,
the activity is the same for both. All data is invented."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from stempelwerk.kimai import site
from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import SYNC_PERMISSIONS, FakeKimai
from stempelwerk.tests.two_connections import TwoConnectionsCase

URL = "https://kimai.example.com"
TOKEN = "invented-token-of-the-shared-kimai"


class SharedSide:
	def __init__(self, kimai: FakeKimai, company: str, letter: str, activity: int, activity_type: str):
		self.kimai, self.company, self.token, self.url = kimai, company, TOKEN, URL
		self.customer = site_data.customer(name=f"Shared Test Customer {letter}")
		self.project = site_data.project(
			name=f"Shared Test Project {letter}", customer=self.customer, company=company
		)
		self.employee = site_data.employee(name=f"Shared Test Person {letter}", company=company)
		self.activity_type = activity_type
		self.kimai_customer = kimai.add_customer(f"Invented Shared Customer {letter}")
		self.kimai_project = kimai.add_project(f"Invented Project {letter}", customer=self.kimai_customer)
		self.kimai_user = kimai.add_user(f"shared.{letter}.example")
		self.kimai_activity = activity

	def entry(self, **values) -> int:
		return self.kimai.add_entry(
			**{
				"user": self.kimai_user,
				"project": self.kimai_project,
				"activity": self.kimai_activity,
				**values,
			}
		)

	def targets(self) -> dict[tuple[str, int], str]:
		return {
			("Customer", self.kimai_customer): self.customer,
			("Project", self.kimai_project): self.project,
			("Activity", self.kimai_activity): self.activity_type,
			("User", self.kimai_user): self.employee,
		}


class SharedKimaiCase(TwoConnectionsCase):
	"""Each connection names its own customer of the shared Kimai, and the mappings of both are made."""

	def setUp(self):
		IntegrationTestCase.setUp(self)
		frappe.set_user("Administrator")
		self.kimai = FakeKimai(token=TOKEN, base_url=URL)
		self.kimai.permissions |= SYNC_PERMISSIONS
		hook = patch.object(site, "transport", self.kimai.transport())
		hook.start()
		self.addCleanup(hook.stop)
		for setting in ("ignore_user_time_overlap", "ignore_employee_time_overlap"):
			frappe.db.set_single_value("Projects Settings", setting, 0)
		activity = self.kimai.add_activity("Invented Shared Activity")
		activity_type = site_data.activity_type(name="Shared Test Activity")
		self.a = SharedSide(self.kimai, site_data.company(), "a", activity, activity_type)
		self.b = SharedSide(self.kimai, site_data.second_company(), "b", activity, activity_type)
		self.sides = (self.a, self.b)
		for side in self.sides:
			self.connect(side, kimai_customers=self.rows(side.kimai_customer))
			for (kind, kimai_id), target in side.targets().items():
				self.map(side, kind, kimai_id, target)

	def rows(self, *kimai_ids: int) -> list[dict]:
		return [{"kimai_customer_id": one, "kimai_customer_name": f"Invented {one}"} for one in kimai_ids]

	def listed(self, side: SharedSide) -> list[int]:
		return sorted(site.customers_of([side.company]))

	def release(self, side: SharedSide, doctype: str, name: str) -> None:
		frappe.get_doc(
			{
				"doctype": "Stempelwerk Release",
				"company": side.company,
				"reference_doctype": doctype,
				"reference_name": name,
			}
		).insert()

	def withdraw(self, side: SharedSide, doctype: str, name: str) -> None:
		frappe.db.delete(
			"Stempelwerk Release",
			{"company": side.company, "reference_doctype": doctype, "reference_name": name},
		)

	def sync(self, side: SharedSide):
		return run.run(side.company)

	def mapped(self, side: SharedSide, kind: str, target: str) -> list[int]:
		return frappe.get_all(
			"Kimai Mapping",
			filters={"company": side.company, "kind": kind, "target": target},
			pluck="kimai_id",
			order_by="kimai_id",
		)
