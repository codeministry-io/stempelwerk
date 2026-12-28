"""The page "About Stempelwerk" on a site: what it shows and to whom, and that the list of the connections leads to it.
What the block says is tested without a bench (test_about.py), what the script draws of it in the page harness."""

import frappe
from frappe.desk.desk_page import getpage
from frappe.desk.form.meta import get_meta
from frappe.tests import IntegrationTestCase

from stempelwerk import __version__, install
from stempelwerk.stempelwerk.page.stempelwerk_about import stempelwerk_about

USER = "stempelwerk-about@example.com"


class AboutPageTest(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		# The rollback takes the user and the roles back; what Frappe cached of them has to go by hand.
		self.addCleanup(frappe.clear_cache, user=USER)
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(setattr, frappe.local, "lang", frappe.local.lang)

	def become(self, *roles: str) -> None:
		frappe.set_user("Administrator")
		if not frappe.db.exists("User", USER):
			frappe.get_doc(
				{"doctype": "User", "email": USER, "first_name": "About", "send_welcome_email": 0}
			).insert(ignore_permissions=True)
		user = frappe.get_doc("User", USER)
		user.set("roles", [])
		user.add_roles(*roles)
		frappe.clear_cache(user=USER)
		frappe.set_user(USER)

	def test_the_page_shows_what_the_tab_of_the_settings_showed_in_the_language_of_the_user(self):
		frappe.local.lang = "en"
		english = stempelwerk_about.content()
		self.assertEqual(english["title"], f"Stempelwerk {__version__}")
		self.assertEqual((len(english["sentences"]), len(english["links"])), (3, 5))
		self.assertTrue(english["links"][3]["address"].endswith("README.md#disclaimer"))
		frappe.local.lang = "de"
		german = stempelwerk_about.content()
		self.assertEqual(german["links"][3]["label"], "Haftungsausschluss")
		self.assertTrue(german["links"][3]["address"].endswith("README.de.md#haftungsausschluss"))

	def test_every_role_that_reads_the_connections_opens_the_page_and_its_content(self):
		readers = {row.role for row in frappe.get_meta(install.CONNECTION).permissions if row.read}
		self.assertTrue(readers)
		for role in sorted(readers):
			with self.subTest(role=role):
				self.become(role)
				getpage(stempelwerk_about.PAGE)
				self.assertTrue(stempelwerk_about.content()["title"])

	def test_a_user_without_a_role_of_the_page_gets_neither(self):
		self.become("Employee")
		with self.assertRaises(frappe.PermissionError):
			getpage(stempelwerk_about.PAGE)
		with self.assertRaises(frappe.PermissionError):
			stempelwerk_about.content()

	def test_the_list_of_the_connections_leads_to_the_page(self):
		script = get_meta(install.CONNECTION, cached=False).get("__list_js")
		self.assertIn(f'frappe.set_route("{stempelwerk_about.PAGE}")', script)
