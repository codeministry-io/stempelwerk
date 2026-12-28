"""Two companies with a Kimai each and the master data sync switched on, and records of ERPNext nobody released yet.
All data is invented."""

import frappe

from stempelwerk import api
from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import SYNC_PERMISSIONS
from stempelwerk.tests.two_connections import TwoConnectionsCase

RELEASE = "Stempelwerk Release"
NOTE = "Kimai Sync Item"


class ReleaseCase(TwoConnectionsCase):
	def setUp(self):
		super().setUp()
		for side in self.sides:
			side.kimai.permissions |= SYNC_PERMISSIONS
			self.change(side, sync_customers=1, sync_projects=1, sync_activity_types=1)
		frappe.db.delete(NOTE)
		for side in self.sides:
			side.kimai.requests.clear()

	def release(self, side, doctype: str, *names: str) -> dict:
		return api.release(record_type=doctype, records=list(names), company=side.company)

	def withdraw(self, side, doctype: str, *names: str) -> dict:
		return api.withdraw(record_type=doctype, records=list(names), company=side.company)

	def released(self, doctype: str, name: str) -> list[str]:
		return frappe.get_all(
			RELEASE,
			filters={"reference_doctype": doctype, "reference_name": name},
			pluck="company",
			order_by="company",
		)

	def states(self, answer: dict) -> dict[str, str]:
		return {row["record"]: row["state"] for row in answer["records"]}

	def sync(self, *sides) -> list:
		return [run.run(side.company) for side in sides or self.sides]

	def writes(self, side) -> list:
		return [request for request in side.kimai.requests if request.method != "GET"]

	def names(self, side, kind: str) -> set[str]:
		return {one.name for one in getattr(side.kimai, kind).values()}

	def customer(self, name: str) -> str:
		return site_data.customer(name)

	def project(self, name: str, customer: str, side) -> str:
		return site_data.project(name=name, customer=customer, company=side.company)
