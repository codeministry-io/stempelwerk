"""A record that has its mapping is hidden in Kimai, or shown again, also while something else about it is refused.

A disabled customer or a completed project must not stay visible and bookable in Kimai because its name does not
fit, its customer is gone or its customer cannot go to Kimai: whether Kimai shows the record goes first, with a
PATCH that names `visible` alone, and the refusal of the rest follows and is reported as before. All data is
invented."""

from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.test_sync_actions import HIDE, ActionsCase
from stempelwerk.tests.test_sync_switch import CUSTOMERS, OFF

BAD_NAME = "Invented Refused = Name Ltd"


class VisibilityFirstTest(ActionsCase):
	def test_a_disabled_customer_whose_name_does_not_fit_is_hidden_and_the_name_is_refused(self):
		records = self.synced("Bad Name")
		customer = records["Customer"]
		name = self.held("Customer", customer).name

		self.set("Customer", customer, customer_name=BAD_NAME, disabled=1)
		first = run.run(self.company)
		second = run.run(self.company)

		self.assertEqual(
			self.outcomes(first),
			[
				("Customer", customer, "hidden", None),
				("Customer", customer, "failed", "name_forbidden_character"),
			],
		)
		self.assertEqual(self.outcomes(second), [("Customer", customer, "skipped", "refused_unchanged")])
		held = self.held("Customer", customer)
		self.assertEqual((held.visible, held.name), (False, name))
		self.assertEqual(self.sent(), [("PATCH", "/api/customers/{id}")])
		self.assertEqual(
			[(note["state"], note["error_code"]) for note in self.notes()],
			[("Refused", "name_forbidden_character")],
		)

	def test_a_customer_taken_into_use_again_is_shown_though_its_name_is_refused(self):
		records = self.synced("Bad Name Shown")
		customer = records["Customer"]
		self.set("Customer", customer, disabled=1)
		run.run(self.company)

		self.set("Customer", customer, customer_name=BAD_NAME, disabled=0)
		result = run.run(self.company)

		self.assertEqual(
			self.outcomes(result),
			[
				("Customer", customer, "updated", None),
				("Customer", customer, "failed", "name_forbidden_character"),
			],
		)
		self.assertTrue(self.held("Customer", customer).visible)

	def test_a_completed_project_that_lost_its_customer_is_hidden_and_refused_for_the_customer(self):
		records = self.synced("Lost Customer")
		project = records["Project"]

		self.set("Project", project, customer=None, status="Completed")
		first = run.run(self.company)
		second = run.run(self.company)

		self.assertEqual(
			self.outcomes(first),
			[
				("Project", project, "hidden", None),
				("Project", project, "failed", "project_without_customer"),
			],
		)
		self.assertEqual(self.outcomes(second), [("Project", project, "skipped", "refused_unchanged")])
		self.assertFalse(self.held("Project", project).visible)
		self.assertEqual(self.sent(), [("PATCH", "/api/projects/{id}")])

	def test_an_inactive_project_moved_under_a_customer_that_cannot_go_is_hidden_and_refused_for_it(self):
		records = self.synced("Customer Off")
		project = records["Project"]
		self.actions(**{CUSTOMERS: OFF})
		other = site_data.customer("Invented Customer That Cannot Go Ltd")
		before = self.held("Project", project).customer

		self.set("Project", project, customer=other, is_active="No")
		first = run.run(self.company)
		second = run.run(self.company)

		self.assertEqual(
			self.outcomes(first),
			[("Project", project, "hidden", None), ("Project", project, "failed", "customer_switched_off")],
		)
		self.assertEqual(self.outcomes(second), [("Project", project, "skipped", "refused_unchanged")])
		held = self.held("Project", project)
		self.assertEqual((held.visible, held.customer), (False, before))

	def test_with_hide_off_nothing_is_sent_and_the_refusal_is_reported_as_before(self):
		records = self.synced("Bad Name Hide Off")
		customer = records["Customer"]
		self.actions(**{HIDE: 0})

		self.set("Customer", customer, customer_name=BAD_NAME, disabled=1)
		result = run.run(self.company)

		self.assertEqual(
			self.outcomes(result), [("Customer", customer, "failed", "name_forbidden_character")]
		)
		self.assertEqual(self.kimai.requests, [])
		self.assertTrue(self.held("Customer", customer).visible)

	def test_a_hide_that_fails_at_an_outage_leaves_the_note_pending_and_is_caught_up(self):
		records = self.synced("Bad Name Outage")
		customer = records["Customer"]
		self.kimai.revoke("edit_customer")

		self.set("Customer", customer, customer_name=BAD_NAME, disabled=1)
		first = run.run(self.company)

		self.assertEqual(self.outcomes(first), [("Customer", customer, "failed", "permission_missing")])
		self.assertEqual(
			[(note["state"], note["error_code"]) for note in self.notes()],
			[("Pending", "permission_missing")],
		)

		self.kimai.grant("edit_customer")
		second = run.run(self.company)

		self.assertEqual(
			self.outcomes(second),
			[
				("Customer", customer, "hidden", None),
				("Customer", customer, "failed", "name_forbidden_character"),
			],
		)
		self.assertFalse(self.held("Customer", customer).visible)

	def test_a_record_whose_visibility_is_right_already_sends_nothing_before_its_refusal(self):
		records = self.synced("Bad Name Only")
		customer = records["Customer"]

		self.set("Customer", customer, customer_name=BAD_NAME)
		result = run.run(self.company)

		self.assertEqual(
			self.outcomes(result), [("Customer", customer, "failed", "name_forbidden_character")]
		)
		self.assertEqual(self.kimai.requests, [])
