"""The sidebar of the app as the desk of a user gets it: the three items in their order, and no item for what the user
may not open.

The app ships one sidebar for everybody. Frappe drops an item whose page names none of the user's roles, and an item
whose DocType the user may not read (filter_sidebar_items in frappe/desk/doctype/sidebar/sidebar.py and
is_item_allowed in frappe/desk/utils.py at v16.61.0). These tests ask Frappe for the resolved sidebar, so they show
what a user sees and not what the file says. All data is invented."""

import frappe
from frappe.desk.doctype.sidebar.sidebar import resolve_sidebar
from frappe.tests import IntegrationTestCase

from stempelwerk import api_contract, install

USER = "stempelwerk-navigation@example.com"
DASHBOARD = ("Page", "stempelwerk-dashboard")
IMPORT = ("Page", install.PAGE)
# "Settings" leads to the list of the connections, with a single one as well.
SETTINGS = ("DocType", install.CONNECTION)
# The roles of the pages that may not read the connections (permissions of kimai_connection.json).
WITHOUT_SETTINGS = ("Accounts User", "Projects Manager", "Projects User")


class SiteNavigationTest(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		# The rollback takes the user and the roles back; what Frappe cached of them has to go by hand.
		self.addCleanup(frappe.clear_cache, user=USER)
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")

	def sidebar_of(self, *roles: str) -> list[tuple[str, str]]:
		"""The items of the sidebar of the app for a user with these roles, or none when Frappe drops the sidebar."""
		frappe.set_user("Administrator")
		if not frappe.db.exists("User", USER):
			frappe.get_doc(
				{"doctype": "User", "email": USER, "first_name": "Navigation", "send_welcome_email": 0}
			).insert(ignore_permissions=True)
		user = frappe.get_doc("User", USER)
		user.set("roles", [])
		user.add_roles(*roles)
		frappe.clear_cache(user=USER)
		frappe.set_user(USER)
		sidebar = resolve_sidebar(install.SIDEBAR, USER)
		return [(item["link_type"], item["link_to"]) for item in sidebar.items] if sidebar else []

	def test_the_site_holds_the_three_items_in_their_order(self):
		sidebar = frappe.get_doc("Sidebar", install.SIDEBAR)
		self.assertEqual(
			[(item.link_type, item.link_to, item.label) for item in sidebar.items],
			[(*DASHBOARD, "Dashboard"), (*IMPORT, "Import overview"), (*SETTINGS, "Settings")],
		)

	def test_who_may_read_the_settings_sees_all_three_and_the_dashboard_first(self):
		self.assertEqual(self.sidebar_of("Accounts Manager"), [DASHBOARD, IMPORT, SETTINGS])

	def test_who_may_not_read_the_settings_gets_no_item_that_leads_there(self):
		for role in WITHOUT_SETTINGS:
			with self.subTest(role=role):
				items = self.sidebar_of(role)

				self.assertFalse(frappe.has_permission(install.CONNECTION, "read"))
				self.assertEqual(items, [DASHBOARD, IMPORT])

	def test_the_roles_asked_here_are_all_the_roles_of_the_pages(self):
		self.assertEqual(sorted(("Accounts Manager", *WITHOUT_SETTINGS)), sorted(api_contract.PAGE_ROLES))

	def test_a_user_with_no_role_of_the_app_gets_no_sidebar_of_it(self):
		self.assertEqual(self.sidebar_of("Employee"), [])
