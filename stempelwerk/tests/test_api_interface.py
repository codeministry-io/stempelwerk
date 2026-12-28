"""The stable code of a refusal in the error response, on a real site. All data is invented.

The helper is called directly, as the other bench tests call the methods. The error response itself is built by Frappe
from frappe.local.response once the exception has left the method (frappe/app.py:156-159 and
frappe/utils/response.py:39-64 and :146-156 at v16.61.0), so what the helper leaves there is what the page reads."""

import frappe
from frappe.tests import IntegrationTestCase

from stempelwerk import api, api_contract


class TestApiInterface(IntegrationTestCase):
	def tearDown(self):
		for key in api_contract.REFUSAL_KEYS:
			frappe.local.response.pop(key, None)
		frappe.clear_messages()
		super().tearDown()

	def test_a_refusal_leaves_its_codes_in_the_response_and_still_raises_its_message(self):
		refused = {"Invented Timesheet A": "submitted", "Invented Timesheet B": "not_found"}
		with self.assertRaises(frappe.ValidationError), api.refusal_codes():
			try:
				frappe.throw("An invented refusal.")
			except frappe.ValidationError as error:
				error.refusal = "not_found"
				error.refused = refused
				raise
		self.assertEqual(frappe.local.response["refused"], refused)
		self.assertEqual(frappe.local.response["refusal"], "not_found")
		# The translated message still goes out, as _server_messages of the same response.
		self.assertTrue(frappe.local.message_log)

	def test_a_refusal_without_refused_timesheets_leaves_its_code_alone(self):
		with self.assertRaises(frappe.ValidationError), api.refusal_codes():
			error = frappe.ValidationError("An invented refusal.")
			error.refusal = "nothing_to_do"
			raise error
		self.assertEqual(frappe.local.response["refusal"], "nothing_to_do")
		self.assertNotIn("refused", frappe.local.response)

	def test_the_helper_lets_an_error_without_a_code_pass_unchanged_and_writes_nothing(self):
		with self.assertRaises(RuntimeError), api.refusal_codes():
			raise RuntimeError("invented failure")
		self.assertNotIn("refusal", frappe.local.response)
		with api.refusal_codes():
			pass
		self.assertNotIn("refusal", frappe.local.response)

	def test_a_refused_argument_leaves_the_refusal_of_its_field_in_the_response(self):
		with self.assertRaises(frappe.ValidationError):
			api.overview(period="2026-13")
		self.assertEqual(frappe.local.response["refusal"], "bad_period")
		frappe.local.response.pop("refusal")
		with self.assertRaises(frappe.ValidationError):
			api.entries(period="2026-12", state="ready")
		self.assertEqual(frappe.local.response["refusal"], "bad_state")
		frappe.local.response.pop("refusal")
		with self.assertRaises(frappe.ValidationError):
			api.entries(period="2026-12", page="0")
		self.assertEqual(frappe.local.response["refusal"], "bad_page")
		frappe.local.response.pop("refusal")
		with self.assertRaises(frappe.ValidationError):
			api.map(company="Invented Company", kind="Team", kimai_id="1", target="Invented")
		self.assertEqual(frappe.local.response["refusal"], "bad_kind")

	def test_a_call_without_a_role_of_the_page_leaves_not_permitted_in_the_response(self):
		frappe.set_user("Guest")
		try:
			with self.assertRaises(frappe.PermissionError):
				api.setup_status()
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(frappe.local.response["refusal"], api_contract.Refusal.NOT_PERMITTED.value)
