"""Two companies shared a Kimai, then the app was removed and installed again. Their Timesheets still carry the instance
of that Kimai, and whoever makes the first connection anew speaks for the entries of both. All data is invented."""

from unittest.mock import patch

import frappe
from frappe.core.doctype.deleted_document.deleted_document import restore

from stempelwerk.kimai import site
from stempelwerk.tests.fake_kimai import FakeKimai, FakeKimaiNetwork
from stempelwerk.tests.shared_connections import SharedKimaiCase
from stempelwerk.timesheet_fields import COMPANY, ENTRY_KEY, KIMAI_ID

DOCTYPE = "Kimai Connection"
USER = "invented-reinstaller@example.com"


class SharedReinstallTest(SharedKimaiCase):
	def setUp(self):
		super().setUp()
		for side in self.sides:
			self.change(side, mark_after_import=0)
			side.held = side.entry()
		self.fetch()
		self.names = {side.company: self.timesheet(side, side.held).name for side in self.sides}
		self.instance = frappe.db.get_value(DOCTYPE, self.a.company, "instance_id")
		for doctype in ("Kimai Mapping", "Stempelwerk Release", "Kimai Connection Customer", DOCTYPE):
			frappe.db.delete(doctype)
		frappe.clear_cache()
		self.elsewhere = self.copy_of_the_kimai()
		hook = patch.object(site, "transport", FakeKimaiNetwork(self.kimai, self.elsewhere).transport())
		hook.start()
		self.addCleanup(hook.stop)
		frappe.get_doc(
			{
				"doctype": "User",
				"email": USER,
				"first_name": "Invented Reinstaller",
				"send_welcome_email": 0,
				"roles": [{"role": role} for role in ("Accounts Manager", "Projects User")],
			}
		).insert(ignore_permissions=True)

	def copy_of_the_kimai(self) -> FakeKimai:
		"""A server of someone's own that answers with the customer of the first company, and with an open entry under
		the id of the second company's."""
		kimai = FakeKimai(token="invented-elsewhere", base_url="https://elsewhere.example.com")
		customer = kimai.add_customer(
			self.kimai.customers[self.a.kimai_customer].name, id=self.a.kimai_customer
		)
		project = kimai.add_project("Invented Project Elsewhere", customer=customer)
		activity = kimai.add_activity("Invented Activity Elsewhere")
		user = kimai.add_user("invented.elsewhere.example")
		for side in self.sides:
			kimai.add_entry(id=side.held, user=user, project=project, activity=activity)
		return kimai

	def limit_to(self, *companies: str) -> None:
		for company in companies:
			frappe.get_doc(
				{"doctype": "User Permission", "user": USER, "allow": "Company", "for_value": company}
			).insert(ignore_permissions=True)
		frappe.set_user(USER)

	def connect_elsewhere(self, **values):
		return self.connect(
			self.a, kimai_url=self.elsewhere.base_url, api_token=self.elsewhere.token, **values
		)

	def check_refused(self) -> None:
		with self.assertRaises(frappe.PermissionError) as refused:
			self.connect_elsewhere()
		self.assertNotIn(self.b.company, str(refused.exception))
		self.assertFalse(frappe.db.exists(DOCTYPE, self.a.company))
		self.assertEqual(self.holder(self.b), (self.names[self.b.company], self.b.company))

	def holder(self, side) -> tuple[str, str]:
		return frappe.db.get_value(
			"Timesheet", {ENTRY_KEY: f"Kimai:{self.instance}:{side.held}"}, ["name", COMPANY]
		)

	def test_the_instance_is_not_taken_over_past_a_company_the_user_may_not_see(self):
		self.limit_to(self.a.company)
		self.check_refused()

	def test_nor_where_the_other_company_has_its_connection_again(self):
		self.connect(self.b)
		self.assertEqual(frappe.db.get_value(DOCTYPE, self.b.company, "instance_id"), self.instance)
		self.limit_to(self.a.company)
		self.check_refused()

	def test_nor_where_only_its_connection_is_left_of_the_other_company(self):
		self.connect(self.b)
		frappe.db.delete("Timesheet", {COMPANY: self.b.company})
		self.limit_to(self.a.company)
		with self.assertRaises(frappe.PermissionError):
			self.connect_elsewhere()

	def test_nor_for_a_timesheet_that_was_restored(self):
		"""Nothing is left of the first company but a Timesheet that comes back from the Deleted Documents."""
		name = self.names[self.a.company]
		frappe.db.delete("Deleted Document")
		frappe.db.set_value(
			"Timesheet", name, {"stempelwerk_export_pending": 0, "stempelwerk_exported_at": None}
		)
		frappe.delete_doc("Timesheet", name)
		(deleted,) = frappe.get_all("Deleted Document", filters={"deleted_name": name}, pluck="name")
		self.connect(self.b)
		restore(deleted)
		self.assertEqual(self.holder(self.a)[1], self.a.company)
		self.limit_to(self.a.company)
		self.check_refused()

	def test_who_may_see_both_companies_makes_the_connection(self):
		self.limit_to(*(side.company for side in self.sides))
		self.assertEqual(self.connect(self.a).instance_id, self.instance)

	def test_a_company_that_never_shared_its_kimai_is_connected_by_its_own_user(self):
		frappe.db.delete("Timesheet", {COMPANY: self.b.company})
		self.limit_to(self.a.company)
		self.assertEqual(self.connect(self.a).instance_id, self.instance)

	def test_its_own_user_joins_the_kimai_at_the_address_the_other_connection_has(self):
		"""That connection vouches for the Kimai: it is the very same, and each list names what is whose."""
		self.connect(self.b, kimai_customers=self.rows(self.b.kimai_customer))
		self.limit_to(self.a.company)
		doc = self.connect(self.a, kimai_customers=self.rows(self.a.kimai_customer))
		self.assertEqual(doc.instance_id, self.instance)

	def test_the_first_connection_made_anew_leaves_the_drafts_of_the_other_company_alone(self):
		"""It has the Kimai for itself until the other one is made, and reads the entries of both."""
		self.connect(self.a)
		(result,) = self.fetch(self.a)
		self.assertEqual((result.counters.removed, result.counters.created), (0, 0))
		self.assertEqual([one.entry_id for one in result.details], [self.b.held])
		self.assertIn("held_elsewhere", result.details[0].text)
		for side in self.sides:
			self.assertEqual(self.holder(side), (self.names[side.company], side.company))

		self.connect(self.b, kimai_customers=self.rows(self.b.kimai_customer))
		self.change(self.a, kimai_customers=self.rows(self.a.kimai_customer))
		self.assertEqual([one.counters.not_saved for one in self.fetch()], [0, 0])
		self.assertEqual(frappe.db.count("Timesheet", {KIMAI_ID: ["is", "set"]}), 2)
