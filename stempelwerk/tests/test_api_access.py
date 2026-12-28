"""Who may call the methods of the page, and with which verb, on a real site.

Every method of stempelwerk.api_contract.METHODS is called as a user without a role of the page, as a guest, and with
the verb it does not allow. Each is refused before it reads an argument, so the calls carry none: a refusal for a
missing argument would mean the access check came too late."""

import frappe
from frappe.handler import execute_cmd
from frappe.tests import IntegrationTestCase

from stempelwerk import api, api_contract

WITHOUT_ROLE = "stempelwerk-no-role@example.com"
PROJECT_ROLE = "stempelwerk-projects-user@example.com"
OTHER_VERB = {"GET": "POST", "POST": "GET"}


class FakeRequest:
	"""The one attribute of a request that frappe.handler.is_valid_http_method reads (frappe/handler.py at v16.61.0)."""

	def __init__(self, method: str):
		self.method = method


class TestApiAccess(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not frappe.db.exists("User", WITHOUT_ROLE):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": WITHOUT_ROLE,
					"first_name": "Without Role",
					"send_welcome_email": 0,
					"user_type": "System User",
				}
			).insert(ignore_permissions=True)

		if not frappe.db.exists("User", PROJECT_ROLE):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": PROJECT_ROLE,
					"first_name": "Projects User",
					"send_welcome_email": 0,
					"user_type": "System User",
					"roles": [{"role": "Projects User"}],
				}
			).insert(ignore_permissions=True)

	def setUp(self):
		self.request = getattr(frappe.local, "request", None)
		self.form_dict = frappe.local.form_dict
		frappe.local.form_dict = frappe._dict()

	def tearDown(self):
		frappe.local.request = self.request
		frappe.local.form_dict = self.form_dict
		# A refused call leaves its code in the response; no later test starts with it.
		for key in api_contract.REFUSAL_KEYS:
			frappe.local.response.pop(key, None)
		frappe.set_user("Administrator")

	def call_over_http(self, method: api_contract.Method, verb: str):
		frappe.local.request = FakeRequest(verb)
		return execute_cmd(f"stempelwerk.api.{method.name}")

	def test_the_table_and_the_module_hold_the_same_methods(self):
		for method in api_contract.METHODS:
			self.assertTrue(callable(getattr(api, method.name)), method.name)

	def test_a_user_without_a_role_of_the_page_is_refused_by_every_method(self):
		frappe.set_user(WITHOUT_ROLE)
		for method in api_contract.METHODS:
			with self.subTest(method=method.name), self.assertRaises(frappe.PermissionError):
				getattr(api, method.name)()

	def test_a_guest_is_refused_by_every_method(self):
		frappe.set_user("Guest")
		for method in api_contract.METHODS:
			with self.subTest(method=method.name), self.assertRaises(frappe.PermissionError):
				self.call_over_http(method, method.verb)

	def test_every_method_refuses_the_verb_it_does_not_allow(self):
		for method in api_contract.METHODS:
			with self.subTest(method=method.name), self.assertRaises(frappe.PermissionError):
				self.call_over_http(method, OTHER_VERB[method.verb])

	def test_a_user_of_the_page_gets_past_the_check_to_the_contract(self):
		# The Administrator holds every role and right, so the call reaches the contract and is refused there for
		# the missing argument, as a validation error and not as a permission error.
		for method in api_contract.METHODS:
			if not set(method.arguments) - {"company"} and method.name not in api_contract.SYNC_METHODS:
				# The company only narrows the answer of these, so there is no argument to miss.
				continue
			with self.subTest(method=method.name), self.assertRaises(frappe.ValidationError) as caught:
				getattr(api, method.name)()
			self.assertNotIsInstance(caught.exception, frappe.PermissionError)

	def test_every_role_of_the_contract_opens_the_page_and_a_role_of_the_projects_is_among_them(self):
		self.assertEqual(api.PAGE_ROLES, api_contract.PAGE_ROLES)
		frappe.set_user(PROJECT_ROLE)
		self.assertIn("Projects User", frappe.get_roles())
		self.assertFalse(set(frappe.get_roles()) & {"Accounts Manager", "Accounts User"})
		# setup_status needs a role of the page and nothing more, so it answers this user.
		self.assertEqual(set(api.setup_status()), set(self.answer_keys("setup_status")))
		# The Projects User may read Timesheets in ERPNext, so the read reaches the contract and is refused there.
		with self.assertRaises(frappe.ValidationError) as caught:
			api.overview()
		self.assertNotIsInstance(caught.exception, frappe.PermissionError)

	def answer_keys(self, name: str) -> tuple[str, ...]:
		return next(method.answer for method in api_contract.METHODS if method.name == name)
