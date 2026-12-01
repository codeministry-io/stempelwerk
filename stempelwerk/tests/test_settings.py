"""The DocType Stempelwerk Settings in a site: one single document, an API token that is stored encrypted and never
read back in clear text, the two roles that may see it, the rules its controller enforces with their messages, and
what removing the app leaves of it."""

import json

import frappe
from frappe.tests import IntegrationTestCase

from stempelwerk import install

DOCTYPE = "Stempelwerk Settings"
# Invented, never the token of a real Kimai.
TOKEN = "invented-kimai-token-0815"
ADDRESS_MISSING = "Enter the Kimai address before you switch fetching on."
ADDRESS_MISSING_DE = "Bitte geben Sie die Kimai-Adresse ein, bevor Sie den Abruf einschalten."
READER = "stempelwerk-settings-reader@example.com"


class StempelwerkSettingsTest(IntegrationTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.local.lang = "en"
		frappe.db.rollback()
		super().tearDown()

	def settings(self, **values):
		"""The single document, switched off and emptied, with the values of the test set on it."""
		doc = frappe.get_doc(DOCTYPE)
		doc.update(
			{
				"enabled": 0,
				"kimai_url": None,
				"api_token": None,
				"fetch_interval": "Hourly",
				"default_item": None,
				"company": None,
				**values,
			}
		)
		return doc

	def assert_refused(self, doc, message: str):
		with self.assertRaises(frappe.ValidationError) as refused:
			doc.save()
		self.assertIn(message, str(refused.exception))

	def reader(self, *roles: str) -> str:
		if not frappe.db.exists("User", READER):
			frappe.get_doc(
				{"doctype": "User", "email": READER, "first_name": "Settings Reader", "send_welcome_email": 0}
			).insert(ignore_permissions=True)
		user = frappe.get_doc("User", READER)
		user.set("roles", [])
		user.add_roles(*roles)
		return READER

	def test_the_doctype_is_a_single_of_the_module(self):
		meta = frappe.get_meta(DOCTYPE)
		self.assertEqual((meta.issingle, meta.module), (1, install.MODULE))

	def test_the_token_is_a_password_field_kept_encrypted_and_never_read_back_in_clear_text(self):
		self.assertEqual(frappe.get_meta(DOCTYPE).get_field("api_token").fieldtype, "Password")
		self.settings(api_token=TOKEN).save()

		frappe.clear_document_cache(DOCTYPE, DOCTYPE)
		doc = frappe.get_doc(DOCTYPE)
		self.assertNotIn(TOKEN, json.dumps(doc.as_dict(), default=str))
		self.assertNotEqual(frappe.db.get_single_value(DOCTYPE, "api_token"), TOKEN)
		self.assertNotEqual(frappe.db.get_value(DOCTYPE, DOCTYPE, "api_token"), TOKEN)
		self.assertEqual(doc.get_password("api_token"), TOKEN)

	def test_saving_again_keeps_the_token_it_shows_masked(self):
		self.settings(api_token=TOKEN).save()
		doc = frappe.get_doc(DOCTYPE)
		doc.fetch_interval = "Daily"
		doc.save()
		self.assertEqual(frappe.get_doc(DOCTYPE).get_password("api_token"), TOKEN)

	def test_only_the_system_manager_and_the_accounts_manager_may_read_the_settings(self):
		roles = {perm.role for perm in frappe.get_meta(DOCTYPE).permissions if perm.read}
		self.assertEqual(roles, {"System Manager", "Accounts Manager"})
		for role, allowed in (
			("Accounts User", False),
			("Projects Manager", False),
			("Accounts Manager", True),
			("System Manager", True),
		):
			with self.subTest(role=role):
				user = self.reader(role)
				self.assertEqual(bool(frappe.has_permission(DOCTYPE, "read", user=user)), allowed)

	def test_saving_enabled_settings_without_an_address_fails_with_the_message(self):
		self.assert_refused(
			self.settings(enabled=1, api_token=TOKEN, start_date="2026-01-01"), ADDRESS_MISSING
		)

	def test_the_message_reaches_the_user_in_german(self):
		frappe.local.lang = "de"
		self.assert_refused(
			self.settings(enabled=1, api_token=TOKEN, start_date="2026-01-01"), ADDRESS_MISSING_DE
		)

	def test_an_address_that_is_no_web_address_is_refused(self):
		self.assert_refused(
			self.settings(kimai_url="kimai.example.com"),
			"The Kimai address is not a complete web address.",
		)

	def test_a_pasted_api_suffix_is_stripped_on_save(self):
		self.settings(kimai_url=" https://kimai.example.com/api/ ").save()
		self.assertEqual(frappe.db.get_single_value(DOCTYPE, "kimai_url"), "https://kimai.example.com")

	def test_an_interval_outside_the_closed_set_is_refused(self):
		self.assert_refused(
			self.settings(fetch_interval="Weekly"), "Choose how often Stempelwerk fetches from Kimai."
		)

	def test_removal_takes_the_copy_frappe_keeps_of_the_deleted_settings(self):
		"""bench uninstall-app deletes the settings without delete_permanently, so Frappe keeps a Deleted Document
		with their values, the Kimai address among them (frappe/installer.py and frappe/model/delete_doc.py at
		v16.61.0)."""
		self.settings(kimai_url="https://kimai.example.com").save()
		frappe.get_doc(
			{
				"doctype": "Deleted Document",
				"deleted_doctype": DOCTYPE,
				"deleted_name": DOCTYPE,
				"data": frappe.get_doc(DOCTYPE).as_json(),
			}
		).db_insert()
		install.remove_deleted_settings()
		self.assertFalse(frappe.db.exists("Deleted Document", {"deleted_doctype": DOCTYPE}))
