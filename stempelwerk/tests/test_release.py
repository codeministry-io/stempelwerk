"""A customer and an activity type are released for one connection, and a project goes only into the connection of its
company. The release follows its record."""

import frappe

from stempelwerk.tests import site_data
from stempelwerk.tests.release_case import NOTE, RELEASE, ReleaseCase


class ReleaseTest(ReleaseCase):
	def test_a_customer_and_an_activity_type_go_only_where_they_are_released(self):
		customer = self.customer("Invented Released Customer")
		activity = site_data.activity_type("Invented Released Activity")
		self.release(self.a, "Customer", customer)
		self.release(self.a, "Activity Type", activity)

		self.sync()

		self.assertIn(customer, self.names(self.a, "customers"))
		self.assertIn(activity, self.names(self.a, "activities"))
		self.assertEqual(self.writes(self.b), [])

	def test_a_project_goes_only_into_the_connection_of_its_company(self):
		customer = self.customer("Invented Customer Of Both")
		made = {side.company: self.project(f"Invented For {side.url}", customer, side) for side in self.sides}
		for side in self.sides:
			self.release(side, "Customer", customer)
			self.release(side, "Project", *made.values())

		self.sync()

		for side in self.sides:
			sent = self.names(side, "projects")
			for company, project in made.items():
				self.assertEqual(
					frappe.db.get_value("Project", project, "project_name") in sent, company == side.company
				)
				self.assertEqual(self.released("Project", project), [company])

	def test_a_release_for_a_project_of_another_company_is_refused_on_every_way(self):
		project = self.project("Invented Of B", self.customer("Invented Customer Of B"), self.b)
		self.assertEqual(self.states(self.release(self.a, "Project", project)), {project: "other_company"})
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{
					"doctype": RELEASE,
					"company": self.a.company,
					"reference_doctype": "Project",
					"reference_name": project,
				}
			).insert()
		self.assertEqual(self.released("Project", project), [])

	def test_the_release_follows_a_renamed_record_and_goes_with_a_deleted_one(self):
		customer = self.customer("Invented Before The Rename")
		self.release(self.a, "Customer", customer)
		renamed = frappe.rename_doc("Customer", customer, "Invented After The Rename")
		self.assertEqual(self.released("Customer", customer), [])
		self.assertEqual(self.released("Customer", renamed), [self.a.company])
		frappe.delete_doc("Customer", renamed)
		self.assertEqual(self.released("Customer", renamed), [])

	def test_a_project_that_changes_its_company_loses_its_release_and_gets_none(self):
		project = self.project("Invented Moving", self.customer("Invented Customer Moving"), self.a)
		self.release(self.a, "Project", project)
		doc = frappe.get_doc("Project", project)
		doc.company = self.b.company
		doc.save()
		self.assertEqual(self.released("Project", project), [])

	def test_a_release_given_while_its_kind_is_off_counts_once_the_kind_is_switched_on(self):
		self.change(self.a, sync_customers=0, sync_activity_types=0)
		self.change(self.b, sync_customers=0)
		customer = self.customer("Invented Released While Off")
		unreleased = self.customer("Invented Never Released")
		activity = site_data.activity_type("Invented Activity While Off")
		self.release(self.a, "Customer", customer)
		self.release(self.a, "Activity Type", activity)
		self.assertEqual(frappe.db.count(NOTE), 0)

		self.change(self.b, sync_customers=1)
		self.change(self.a, sync_customers=1)

		notes = frappe.get_all(NOTE, fields=["company", "kind", "record"])
		self.assertEqual(
			[(note.company, note.kind, note.record) for note in notes],
			[(self.a.company, "Customer", customer)],
		)
		self.sync()
		sent = self.names(self.a, "customers")
		self.assertIn(customer, sent)
		self.assertNotIn(unreleased, sent)
		self.assertNotIn(activity, self.names(self.a, "activities"))
		self.assertEqual(self.writes(self.b), [])

	def test_a_save_that_switches_no_kind_on_notes_nothing(self):
		customer = self.customer("Invented Sent Before The Save")
		self.release(self.a, "Customer", customer)
		self.sync()
		self.change(self.a, fetch_interval="Daily")
		self.change(self.a, sync_customers=0)
		self.assertEqual(frappe.db.count(NOTE), 0)
