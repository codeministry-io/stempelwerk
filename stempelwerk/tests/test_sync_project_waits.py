"""A released project whose customer is not released for the same connection waits, says why, and goes to Kimai with the
first run after the customer is released."""

from stempelwerk.sync import reconcile, reconcile_rules
from stempelwerk.tests.release_case import ReleaseCase


class SyncProjectWaitsTest(ReleaseCase):
	def setUp(self):
		super().setUp()
		self.owner = self.customer("Invented Waited For")
		self.waiting = self.project("Invented Waiting", self.owner, self.a)

	def test_it_waits_with_its_reason_and_goes_after_the_release_of_the_customer(self):
		answer = self.release(self.a, "Project", self.waiting)
		self.assertEqual(answer["waiting_for"], [self.owner])

		(result,) = self.sync(self.a)
		self.assertEqual(self.writes(self.a), [])
		(outcome,) = [one for one in result.outcomes if one.record == self.waiting]
		self.assertEqual(outcome.code, "customer_not_released")
		(row,) = [
			one for one in reconcile.plan(self.a.company).of("Project").open if one.record == self.waiting
		]
		self.assertEqual(row.reason, reconcile_rules.CUSTOMER_NOT_RELEASED)

		# For the other connection the release says nothing.
		self.release(self.b, "Customer", self.owner)
		self.sync(self.a)
		self.assertEqual(self.writes(self.a), [])

		self.release(self.a, "Customer", self.owner)
		self.sync(self.a)
		(customer,) = [one for one in self.a.kimai.customers.values() if one.name == self.owner]
		(project,) = [one for one in self.a.kimai.projects.values() if one.name == "Invented Waiting"]
		self.assertEqual(project.customer, customer.id)

	def test_it_does_not_wait_for_a_customer_this_kimai_has_already(self):
		project = self.project("Invented Under A Mapped Customer", self.a.customer, self.a)
		self.assertEqual(self.release(self.a, "Project", project)["waiting_for"], [])
		self.sync(self.a)
		self.assertIn("Invented Under A Mapped Customer", self.names(self.a, "projects"))
