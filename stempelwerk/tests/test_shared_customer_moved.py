"""A customer of a shared Kimai went from the list of one company to that of the other. The first one still maps it, but
its projects neither bring the customer back into sight nor go under it any more. All data is invented."""

import frappe

from stempelwerk.sync import hooks, reconcile
from stempelwerk.tests import site_data
from stempelwerk.tests.shared_connections import SharedKimaiCase

NAME = "Invented Customer That Moved Ltd"
PROJECT = "Invented Project Of A Customer That Moved"


class SharedCustomerMovedTest(SharedKimaiCase):
	def setUp(self):
		super().setUp()
		for side in self.sides:
			self.change(side, sync_customers=1, sync_projects=1)
		self.customer = site_data.customer(NAME)
		self.released(self.a, "Customer", self.customer)
		(self.moved,) = self.mapped(self.a, "Customer", self.customer)

	def released(self, side, doctype: str, name: str):
		self.release(side, doctype, name)
		return self.noted(side, doctype, name)

	def noted(self, side, kind: str, name: str):
		hooks.note(side.company, kind, name)
		return self.sync(side)

	def move(self) -> None:
		"""The other company takes the customer over and shows it."""
		self.withdraw(self.a, "Customer", self.customer)
		self.noted(self.a, "Customer", self.customer)
		self.assertFalse(self.kimai.customers[self.moved].visible)
		self.change(self.a, kimai_customers=self.rows(self.a.kimai_customer))
		self.change(self.b, kimai_customers=self.rows(self.b.kimai_customer, self.moved))
		self.released(self.b, "Customer", self.customer)
		self.assertTrue(self.kimai.customers[self.moved].visible)
		self.kimai.requests.clear()

	def project(self) -> str:
		return site_data.project(PROJECT, customer=self.customer, company=self.a.company)

	def writes(self) -> list[tuple[str, str]]:
		return [(one.method, one.route) for one in self.kimai.requests if one.method != "GET"]

	def assert_waits(self, result, project: str) -> None:
		self.assertEqual(self.writes(), [])
		self.assertEqual(
			[(one.kind, one.record, one.result, one.code) for one in result.outcomes],
			[("Project", project, "failed", "customer_elsewhere")],
		)

	def test_a_project_does_not_show_a_customer_the_other_company_hid(self):
		self.move()
		self.withdraw(self.b, "Customer", self.customer)
		self.noted(self.b, "Customer", self.customer)
		self.assertFalse(self.kimai.customers[self.moved].visible)
		self.kimai.requests.clear()

		project = self.project()
		result = self.released(self.a, "Project", project)

		self.assertFalse(self.kimai.customers[self.moved].visible)
		self.assert_waits(result, project)
		# It is said once, and the project goes when the customer is back.
		self.assertEqual([one.result for one in self.sync(self.a).outcomes], ["skipped"])
		self.change(self.b, kimai_customers=self.rows(self.b.kimai_customer))
		self.change(self.a, kimai_customers=self.rows(self.a.kimai_customer, self.moved))
		self.release(self.a, "Customer", self.customer)
		self.sync(self.a)
		((created,),) = [self.mapped(self.a, "Project", project)]
		self.assertEqual(self.kimai.projects[created].customer, self.moved)

	def test_a_new_project_is_not_created_under_the_customer_of_the_other_company(self):
		self.move()
		project = self.project()

		self.assert_waits(self.released(self.a, "Project", project), project)

	def test_a_project_does_not_move_under_the_customer_of_the_other_company(self):
		self.move()
		frappe.db.set_value("Project", self.a.project, "customer", self.customer)

		self.assert_waits(self.released(self.a, "Project", self.a.project), self.a.project)

	def test_a_project_out_of_use_is_still_hidden(self):
		project = self.project()
		self.released(self.a, "Project", project)
		(held,) = self.mapped(self.a, "Project", project)
		self.move()
		frappe.db.set_value("Project", project, "is_active", "No")

		self.noted(self.a, "Project", project)

		self.assertFalse(self.kimai.projects[held].visible)
		self.assertEqual(len(self.writes()), 1)

	def test_the_reconciliation_leaves_one_open_and_says_why(self):
		self.move()
		project = self.project()
		self.release(self.a, "Project", project)

		found = reconcile.plan(self.a.company).of("Project")

		self.assertNotIn(project, [row.record for row in (*found.map, *found.create)])
		self.assertIn((project, "customer_elsewhere"), [(row.record, row.reason) for row in found.open])
		result = reconcile.carry_out(self.a.company)
		self.assertEqual(self.writes(), [])
		self.assertNotIn(project, [one.record for one in result.outcomes])

	def test_the_reconciliation_does_not_create_one_when_the_customer_moves_after_its_plan(self):
		project = self.project()
		self.release(self.a, "Project", project)
		read = reconcile._read(self.a.company)
		self.move()

		result = reconcile._carry_out(read, float("inf"))

		self.assertEqual(self.writes(), [])
		self.assertIn(
			("Project", project, "failed", "customer_elsewhere"),
			[(one.kind, one.record, one.result, one.code) for one in result.outcomes],
		)
