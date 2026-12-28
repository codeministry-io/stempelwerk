"""No project stays away from Kimai for a customer that Kimai hides once the reason is gone, and a record of
Kimai that is taken over while Kimai hides it is shown at once when its record of ERPNext is in use.

Kimai takes a new project, and a project that moves, only under a customer it shows. The ways a customer in use
comes to be hidden there: a customer made anew takes the hidden customer of a deleted one over, the change that
should have shown it failed, or "Hide and show in Kimai" was off when it was taken into use again. In each the
project is sent by the first run after the customer is shown, without a save of its own. A project Kimai itself
refused is due again when the mapping of its customer says something else than at the refusal. All data is
invented."""

import frappe

from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.test_sync_actions import HIDE, ActionsCase
from stempelwerk.tests.test_sync_switch import NOTE
from stempelwerk.tests.test_sync_update import MAPPING

CUSTOMER_SHOWN = ("PATCH", "/api/customers/{id}")
PROJECT_CREATED = ("POST", "/api/projects")


class HiddenCustomerCase(ActionsCase):
	def hidden_in_kimai(self, kind: str, record: str) -> int:
		return frappe.db.get_value(MAPPING, {"kind": kind, "target": record}, "hidden_in_kimai")

	def hidden_customer(self, label: str) -> dict[str, str]:
		"""A customer the sync sent and hid in Kimai because it was disabled, with its project and no note left."""
		records = self.synced(label)
		self.set("Customer", records["Customer"], disabled=1)
		run.run(self.company)
		self.assertFalse(self.held("Customer", records["Customer"]).visible)
		self.kimai.requests.clear()
		return records


class TakenOverHiddenTest(HiddenCustomerCase):
	def test_a_hidden_record_of_each_kind_that_is_taken_over_for_a_record_in_use_is_shown_at_once(self):
		kimai_customer = self.kimai.add_customer("Invented Back Again Customer Ltd", visible=False)
		self.kimai.add_project("Invented Back Again Project", customer=kimai_customer, visible=False)
		self.kimai.add_activity("Invented Back Again Consulting", visible=False)
		customer = site_data.customer("Invented Back Again Customer Ltd")
		records = {
			"Customer": customer,
			"Project": site_data.project("Invented Back Again Project", customer),
			"Activity": site_data.activity_type("Invented Back Again Consulting"),
		}
		before = self.count()

		result = run.run_locked(self.company)

		self.assertEqual([one[2:] for one in self.outcomes(result)], [("adopted", None)] * 3)
		for kind, record in records.items():
			with self.subTest(kind=kind):
				self.assertTrue(self.held(kind, record).visible)
				self.assertEqual(self.hidden_in_kimai(kind, record), 0)
		self.assertEqual(self.count(), before)
		self.assertEqual(self.posts(), 0)
		self.assertEqual(self.changes(), 3)
		self.assertEqual(self.notes(), [])

	def test_a_new_project_of_a_customer_made_anew_over_a_hidden_one_is_created(self):
		self.kimai.add_customer("Invented Made Anew Customer Ltd", visible=False)
		customer = site_data.customer("Invented Made Anew Customer Ltd")
		project = site_data.project("Invented Project Of A Customer Made Anew", customer)

		result = run.run(self.company)

		self.assertEqual(
			self.outcomes(result),
			[("Customer", customer, "adopted", None), ("Project", project, "created", None)],
		)
		self.assertEqual(self.held("Project", project).customer, self.kimai_id("Customer", customer))
		self.assertEqual(self.notes(), [])

	def test_with_hide_off_a_hidden_record_taken_over_stays_hidden_is_reported_once_and_shown_after_the_switch(
		self,
	):
		self.actions(**{HIDE: 0})
		self.kimai.add_customer("Invented Taken Over Hide Off Ltd", visible=False)
		customer = site_data.customer("Invented Taken Over Hide Off Ltd")

		first = run.run(self.company)
		second = run.run(self.company)
		third = run.run(self.company)

		self.assertEqual(self.outcomes(first), [("Customer", customer, "adopted", None)])
		self.assertEqual(self.outcomes(second), [("Customer", customer, "failed", "hide_switched_off")])
		self.assertEqual(self.outcomes(third), [("Customer", customer, "skipped", "refused_unchanged")])
		self.assertFalse(self.held("Customer", customer).visible)
		self.assertEqual(self.changes(), 0)

		self.actions()
		fourth = run.run(self.company)

		self.assertEqual(self.outcomes(fourth), [("Customer", customer, "updated", None)])
		self.assertTrue(self.held("Customer", customer).visible)
		self.assertEqual(self.notes(), [])


class ProjectOfAHiddenCustomerTest(HiddenCustomerCase):
	def test_a_customer_in_use_that_kimai_hides_is_shown_before_its_new_project_is_sent(self):
		records = self.hidden_customer("Shown First")
		customer = records["Customer"]
		# In use again in ERPNext, and no note says so: only the mapping still knows that Kimai hides it.
		frappe.db.set_value("Customer", customer, "disabled", 0)

		project = site_data.project("Invented Project Of A Customer Shown First", customer)
		result = run.run(self.company)

		self.assertEqual(
			self.outcomes(result),
			[("Customer", customer, "updated", None), ("Project", project, "created", None)],
		)
		self.assertTrue(self.held("Customer", customer).visible)
		self.assertEqual(self.hidden_in_kimai("Customer", customer), 0)
		self.assertEqual(self.sent()[:1], [CUSTOMER_SHOWN])
		self.assertEqual(self.notes(), [])

	def test_a_project_whose_customer_could_not_be_shown_is_not_sent_and_goes_once_the_customer_is_shown(
		self,
	):
		records = self.hidden_customer("Show Failed")
		customer = records["Customer"]
		self.kimai.revoke("edit_customer")
		self.set("Customer", customer, disabled=0)
		project = site_data.project("Invented Project Of A Customer Not Shown", customer)

		first = run.run(self.company)
		second = run.run(self.company)

		self.assertEqual(
			self.outcomes(first),
			[
				("Customer", customer, "failed", "permission_missing"),
				("Project", project, "failed", "customer_hidden"),
			],
		)
		self.assertEqual(
			self.outcomes(second),
			[
				("Customer", customer, "failed", "permission_missing"),
				("Project", project, "skipped", "refused_unchanged"),
			],
		)
		self.assertNotIn(PROJECT_CREATED, self.sent())
		self.assertEqual(
			[(note["kind"], note["state"], note["error_code"]) for note in self.notes()],
			[("Customer", "Pending", "permission_missing"), ("Project", "Refused", "customer_hidden")],
		)

		self.kimai.grant("edit_customer")
		third = run.run(self.company)

		self.assertEqual(
			self.outcomes(third),
			[("Customer", customer, "updated", None), ("Project", project, "created", None)],
		)
		self.assertEqual(self.held("Project", project).customer, self.kimai_id("Customer", customer))
		self.assertEqual(self.notes(), [])

	def test_with_hide_off_the_project_of_a_customer_kimai_hides_waits_and_goes_after_the_switch(self):
		records = self.hidden_customer("Hide Off")
		customer = records["Customer"]
		self.actions(**{HIDE: 0})
		self.set("Customer", customer, disabled=0)
		project = site_data.project("Invented Project Of A Customer Hide Off", customer)

		first = run.run(self.company)
		second = run.run(self.company)

		self.assertEqual(
			self.outcomes(first),
			[
				("Customer", customer, "failed", "hide_switched_off"),
				("Project", project, "failed", "customer_hidden"),
			],
		)
		self.assertEqual({one[2:] for one in self.outcomes(second)}, {("skipped", "refused_unchanged")})
		self.assertEqual(self.methods(), {"GET"})

		self.actions()
		third = run.run(self.company)

		self.assertEqual(
			self.outcomes(third),
			[("Customer", customer, "updated", None), ("Project", project, "created", None)],
		)
		self.assertEqual(self.notes(), [])

	def test_a_project_that_exists_in_kimai_under_the_hidden_customer_is_still_taken_over(self):
		records = self.hidden_customer("Hidden Take Over")
		customer = records["Customer"]
		self.actions(**{HIDE: 0})
		frappe.db.set_value("Customer", customer, "disabled", 0)
		kimai_project = self.kimai.add_project(
			"Invented Project Kimai Has Already", customer=self.kimai_id("Customer", customer)
		)
		# Kimai lists a project only while it shows its customer; the list the run reads is the fake's.
		self.kimai.customers[self.kimai_id("Customer", customer)].visible = True
		frappe.db.delete(NOTE)

		project = site_data.project("Invented Project Kimai Has Already", customer)
		result = run.run(self.company)

		self.assertEqual(self.outcomes(result), [("Project", project, "adopted", None)])
		self.assertEqual(self.kimai_id("Project", project), kimai_project)


class MovedUnderAHiddenCustomerTest(HiddenCustomerCase):
	def test_a_move_kimai_refused_under_a_hidden_customer_is_sent_again_once_the_customer_is_shown(self):
		records = self.synced("Moved Later")
		other = site_data.customer("Invented Hidden Target Customer Ltd")
		run.run(self.company)
		self.set("Customer", other, disabled=1)
		run.run(self.company)
		self.actions(**{HIDE: 0})
		self.set("Customer", other, disabled=0)
		self.kimai.requests.clear()

		self.set("Project", records["Project"], customer=other)
		first = run.run(self.company)
		second = run.run(self.company)

		self.assertEqual(
			self.outcomes(first),
			[
				("Customer", other, "failed", "hide_switched_off"),
				("Project", records["Project"], "failed", "record_refused"),
			],
		)
		self.assertEqual({one[2:] for one in self.outcomes(second)}, {("skipped", "refused_unchanged")})
		self.assertEqual(self.sent(), [("PATCH", "/api/projects/{id}")])

		self.actions()
		third = run.run(self.company)

		self.assertEqual(
			self.outcomes(third),
			[("Customer", other, "updated", None), ("Project", records["Project"], "updated", None)],
		)
		self.assertEqual(self.held("Project", records["Project"]).customer, self.kimai_id("Customer", other))
		self.assertEqual(self.notes(), [])

	def test_a_project_kimai_refused_is_due_again_when_the_mapping_of_its_customer_says_something_else(self):
		records = self.synced("Hidden By Hand")
		other = site_data.customer("Invented Customer Hidden By Hand Ltd")
		run.run(self.company)
		in_kimai = self.kimai.customers[self.kimai_id("Customer", other)]
		in_kimai.visible = False

		self.set("Project", records["Project"], customer=other)
		first = run.run(self.company)
		second = run.run(self.company)

		self.assertEqual(self.outcomes(first), [("Project", records["Project"], "failed", "record_refused")])
		self.assertEqual(
			self.outcomes(second), [("Project", records["Project"], "skipped", "refused_unchanged")]
		)

		# A person shows the customer in Kimai again, which the app cannot see, and the customer changes in ERPNext.
		in_kimai.visible = True
		self.set("Customer", other, customer_name="Invented Customer Shown By Hand Ltd")
		third = run.run(self.company)

		self.assertEqual(
			self.outcomes(third),
			[("Customer", other, "updated", None), ("Project", records["Project"], "updated", None)],
		)
		self.assertEqual(self.held("Project", records["Project"]).customer, self.kimai_id("Customer", other))
		self.assertEqual(self.notes(), [])
