"""A disabled Customer, an inactive, completed or cancelled Project and a disabled Activity Type are afterwards
hidden in Kimai, and taking them into use again shows them again.

Kimai is read at the flag `visible` of the fake. Hiding a customer does not ask for its projects to be hidden
first; Kimai itself stops listing the projects of a hidden customer and takes no new project under it, so a
customer in use that Kimai still hides is shown before a new project goes under it. A record that is out of use
before Kimai ever held it is not created there. All data is invented."""

import frappe

from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.test_sync_switch import NOTE
from stempelwerk.tests.test_sync_update import DOCTYPES, LOG, MAPPING, SyncedCase

# What takes a record of each kind out of use in ERPNext, and what takes it into use again.
OUT_OF_USE = {
	"Customer": ({"disabled": 1}, {"disabled": 0}),
	"Project": ({"is_active": "No"}, {"is_active": "Yes"}),
	"Activity": ({"disabled": 1}, {"disabled": 0}),
}


class HiddenAndShownTest(SyncedCase):
	def test_a_record_of_each_kind_taken_out_of_use_is_hidden_and_shown_again_when_it_is_in_use_again(self):
		records = self.synced("Hidden")
		before = self.count()

		for kind, record in records.items():
			self.set(kind, record, **OUT_OF_USE[kind][0])
		hidden = run.run_locked(self.company)

		for kind, record in records.items():
			with self.subTest(kind=kind, step="hidden"):
				self.assertFalse(self.held(kind, record).visible)
				self.assertEqual(
					frappe.db.get_value(MAPPING, {"kind": kind, "target": record}, "hidden_in_kimai"), 1
				)
		self.assertEqual([one[2:] for one in self.outcomes(hidden)], [("hidden", None)] * 3)
		self.assertEqual((hidden.hidden, hidden.updated), (3, 0))
		(log,) = frappe.get_all(LOG, fields=["records_hidden", "records_updated", "records_open"])
		self.assertEqual((log.records_hidden, log.records_updated, log.records_open), (3, 0, 0))

		for kind, record in records.items():
			self.set(kind, record, **OUT_OF_USE[kind][1])
		shown = run.run_locked(self.company)

		for kind, record in records.items():
			with self.subTest(kind=kind, step="shown"):
				self.assertTrue(self.held(kind, record).visible)
				self.assertEqual(
					frappe.db.get_value(MAPPING, {"kind": kind, "target": record}, "hidden_in_kimai"), 0
				)
		self.assertEqual([one[2:] for one in self.outcomes(shown)], [("updated", None)] * 3)
		self.assertEqual(self.count(), before)
		self.assertEqual(self.methods(), {"PATCH"})
		self.assertEqual(len(self.kimai.requests), 6)
		self.assertEqual(self.notes(), [])

	def test_a_completed_and_a_cancelled_project_are_hidden_and_an_open_one_on_hold_is_shown(self):
		records = self.synced("Status")
		project = records["Project"]
		steps = [
			({"status": "Completed"}, False),
			({"status": "Open"}, True),
			({"status": "Cancelled"}, False),
			({"status": "On hold"}, True),
			({"is_active": "No"}, False),
			({"is_active": "Yes", "status": "Completed"}, False),
			({"status": "Open"}, True),
		]

		for values, visible in steps:
			with self.subTest(values=values):
				frappe.db.set_value("Project", project, values)
				self.touch("Project", project)
				run.run(self.company)
				self.assertEqual(self.held("Project", project).visible, visible)
		self.assertEqual(len(self.kimai.projects), 1)

	def test_a_record_hidden_already_is_not_hidden_a_second_time(self):
		records = self.synced("Hidden Once")
		self.set("Customer", records["Customer"], disabled=1)
		run.run(self.company)
		self.kimai.requests.clear()

		self.touch("Customer", records["Customer"])
		result = run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.outcomes(result), [("Customer", records["Customer"], "skipped", "unchanged")])

	def test_the_name_of_a_hidden_record_still_follows_and_counts_as_a_change(self):
		records = self.synced("Hidden Renamed")
		self.set("Activity", records["Activity"], disabled=1)
		run.run(self.company)

		activity = self.rename("Activity", records["Activity"], "Invented Hidden Renamed Consulting Two")
		result = run.run(self.company)

		held = self.held("Activity", activity)
		self.assertEqual((held.name, held.visible), ("Invented Hidden Renamed Consulting Two", False))
		self.assertEqual(self.outcomes(result), [("Activity", activity, "updated", None)])


class HiddenCustomerTest(SyncedCase):
	def test_hiding_a_customer_leaves_its_projects_as_they_are_and_kimai_lists_them_no_longer(self):
		records = self.synced("Hidden With Projects")
		project = self.held("Project", records["Project"])

		self.set("Customer", records["Customer"], disabled=1)
		result = run.run(self.company)

		self.assertEqual(self.outcomes(result), [("Customer", records["Customer"], "hidden", None)])
		self.assertFalse(self.held("Customer", records["Customer"]).visible)
		self.assertTrue(project.visible)
		self.assertEqual(self.sent(), [("PATCH", "/api/customers/{id}")])
		# What a person sees in Kimai: the list of the visible projects no longer holds it.
		self.assertNotIn(project.id, [listed.id for listed in self.visible_projects()])

	def test_a_project_of_a_hidden_customer_is_still_renamed_and_hidden(self):
		records = self.synced("Hidden Customer Project")
		self.set("Customer", records["Customer"], disabled=1)
		run.run(self.company)

		self.set(
			"Project", records["Project"], project_name="Invented Renamed Under Hidden", status="Completed"
		)
		result = run.run(self.company)

		held = self.held("Project", records["Project"])
		self.assertEqual((held.name, held.visible), ("Invented Renamed Under Hidden", False))
		self.assertEqual(self.outcomes(result), [("Project", records["Project"], "hidden", None)])

	def test_a_customer_in_use_that_kimai_still_hides_is_shown_before_a_new_project_goes_under_it(self):
		records = self.synced("Hidden Customer New Project")
		self.set("Customer", records["Customer"], disabled=1)
		run.run(self.company)
		# ERPNext itself takes no new project for a disabled customer, so the customer is in use again here and
		# only Kimai still hides it: its note is taken away before a run could show it.
		self.set("Customer", records["Customer"], disabled=0)
		frappe.db.delete(NOTE)

		new = site_data.project("Invented Project Under A Hidden Customer", records["Customer"])
		result = run.run(self.company)

		self.assertEqual(
			self.outcomes(result),
			[("Customer", records["Customer"], "updated", None), ("Project", new, "created", None)],
		)
		self.assertTrue(self.held("Customer", records["Customer"]).visible)
		self.assertEqual(len(self.kimai.projects), 2)

	def visible_projects(self) -> list:
		"""The projects Kimai lists by default, the visible ones of visible customers."""
		import json

		from stempelwerk.tests.test_sync_never_deletes import send

		return [frappe._dict(row) for row in json.loads(send(self.kimai, "GET", "projects").body)]


class NeverCreatedHiddenTest(SyncedCase):
	def test_a_record_of_each_kind_out_of_use_before_kimai_held_it_is_not_created_there(self):
		customer = site_data.customer("Invented Never Shown Customer Ltd")
		project = site_data.project("Invented Never Shown Project", customer)
		activity = site_data.activity_type("Invented Never Shown Consulting")
		frappe.db.set_value("Customer", customer, "disabled", 1)
		frappe.db.set_value("Project", project, "status", "Cancelled")
		frappe.db.set_value("Activity Type", activity, "disabled", 1)
		self.assertEqual(len(self.notes()), 3)

		result = run.run_locked(self.company)

		self.assertEqual(
			self.outcomes(result),
			[
				("Customer", customer, "skipped", "record_disabled"),
				("Project", project, "skipped", "record_disabled"),
				("Activity", activity, "skipped", "record_disabled"),
			],
		)
		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.notes(), [])
		self.assertEqual(self.count(), {"Customer": 0, "Project": 0, "Activity": 0})
		self.assertEqual(frappe.db.count(LOG), 0)

		# Taken into use, it is a save like any other and the record is created.
		for kind, record in (("Customer", customer), ("Activity", activity)):
			self.set(kind, record, disabled=0)
		self.set("Project", project, status="Open")
		created = run.run(self.company)

		self.assertEqual([one[2] for one in self.outcomes(created)], ["created"] * 3)
		self.assertEqual([DOCTYPES[one[0]] for one in self.outcomes(created)], list(DOCTYPES.values()))
