"""A customer and an activity type are released for one connection, and a project goes only into the connection of its
company. The release follows its record."""

import frappe

from stempelwerk.tests import site_data
from stempelwerk.tests.release_case import NOTE, RELEASE, ReleaseCase
from stempelwerk.timesheet_fields import EXPORTED_AT, MISSING_PART, STATE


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


class ReleaseOfItsOwnListTest(ReleaseCase):
	"""A release made or deleted as a document of its own asks for the same right as the action in the lists."""

	USER = "invented-release-by-hand@example.com"

	def setUp(self):
		super().setUp()
		frappe.get_doc(
			{
				"doctype": "User",
				"email": self.USER,
				"first_name": "Invented Release By Hand",
				"send_welcome_email": 0,
				"roles": [{"role": "Accounts Manager"}],
			}
		).insert(ignore_permissions=True)
		self.name = self.project(
			"Invented Project Of Someone Else", self.customer("Invented Customer Of Someone Else"), self.a
		)
		self.values = {
			"doctype": RELEASE,
			"company": self.a.company,
			"reference_doctype": "Project",
			"reference_name": self.name,
		}

	def test_neither_is_done_without_the_right_to_change_the_record(self):
		frappe.set_user(self.USER)
		self.assertFalse(frappe.has_permission("Project", "write", self.name))
		with self.assertRaises(frappe.PermissionError):
			frappe.client.insert(dict(self.values))
		self.assertEqual(self.released("Project", self.name), [])

		frappe.set_user("Administrator")
		made = frappe.get_doc(self.values).insert()
		frappe.set_user(self.USER)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.delete(RELEASE, made.name)
		self.assertEqual(self.released("Project", self.name), [self.a.company])

	def test_who_may_change_the_record_may_do_both(self):
		frappe.get_doc("User", self.USER).add_roles("Projects Manager")
		frappe.set_user(self.USER)
		made = frappe.client.insert(dict(self.values))
		self.assertEqual(self.released("Project", self.name), [self.a.company])
		frappe.client.delete(RELEASE, made.name)
		self.assertEqual(self.released("Project", self.name), [])


class WithdrawnRecordTest(ReleaseCase):
	"""Without a release nothing of a record goes to Kimai but that it is out of sight there."""

	def test_a_later_change_of_a_withdrawn_record_is_not_sent(self):
		name = self.customer("Invented Withdrawn Customer")
		self.release(self.a, "Customer", name)
		self.sync(self.a)
		self.withdraw(self.a, "Customer", name)
		doc = frappe.get_doc("Customer", name)
		doc.customer_name = "Invented Name After The Withdrawal"
		doc.save()
		(result,) = self.sync(self.a)
		self.assertEqual((result.hidden, result.failed), (1, 0))
		self.assertIn("Invented Withdrawn Customer", self.names(self.a, "customers"))
		self.a.kimai.requests.clear()
		doc.customer_name = "Invented Name Long After The Withdrawal"
		doc.save()
		self.sync(self.a)
		self.assertEqual(self.writes(self.a), [])
		self.assertEqual(frappe.db.count(NOTE, {"company": self.a.company}), 0)

		self.release(self.a, "Customer", name)
		self.sync(self.a)
		self.assertIn("Invented Name Long After The Withdrawal", self.names(self.a, "customers"))

	def test_a_project_that_went_to_the_other_company_takes_nothing_new_to_the_former_kimai(self):
		customer, later = self.customer("Invented First Customer"), self.customer("Invented Later Customer")
		name = self.project("Invented Moving Project", customer, self.a)
		self.release(self.a, "Customer", customer, later)
		self.release(self.a, "Project", name)
		self.sync(self.a)
		doc = frappe.get_doc("Project", name)
		doc.update(
			{"company": self.b.company, "project_name": "Invented Project Of The Other", "customer": later}
		)
		doc.cost_center = None
		doc.save()
		self.sync(self.a)
		(sent,) = [one for one in self.a.kimai.projects.values() if one.name.startswith("Invented Moving")]
		self.assertFalse(sent.visible)
		self.assertEqual(self.a.kimai.customers[sent.customer].name, "Invented First Customer")

	def test_what_may_not_be_hidden_is_refused_and_stays_noted(self):
		name = self.customer("Invented Withdrawn Without Hiding")
		self.release(self.a, "Customer", name)
		self.sync(self.a)
		self.change(self.a, sync_hide=0)
		self.withdraw(self.a, "Customer", name)
		self.sync(self.a)
		self.assertEqual(
			frappe.get_all(NOTE, filters={"company": self.a.company}, pluck="error_code"),
			["hide_switched_off"],
		)


class MovedProjectTest(ReleaseCase):
	def test_the_drafts_of_a_project_that_went_to_another_company_say_so_at_once(self):
		"""Their entries are marked in Kimai already, so no later fetch reads them again."""
		entry = self.a.entry()
		self.fetch(self.a)
		before = self.timesheet(self.a, entry)
		self.assertEqual((before.get(STATE), bool(before.get(EXPORTED_AT))), ("Mapped", True))
		doc = frappe.get_doc("Project", self.a.project)
		doc.update({"company": self.b.company, "cost_center": None})
		doc.save()
		after = self.timesheet(self.a, entry)
		self.assertEqual(
			(after.get(STATE), after.get(MISSING_PART)), ("Unmapped", "Project of other Company")
		)
		self.assertFalse(after.parent_project)
