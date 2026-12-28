"""A Kimai connection in a site: an API token that is stored encrypted and never read back in clear text, the two roles
that may see it, the rules its controller enforces with their messages, what removing the app leaves of it, and the
connection check of the form against a fake Kimai."""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from stempelwerk import install
from stempelwerk.kimai import site
from stempelwerk.kimai.client import MESSAGES, ErrorCode, KimaiClient, KimaiError
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import BASE_URL, FakeKimai

DOCTYPE = "Kimai Connection"
# Invented, never the token of a real Kimai.
TOKEN = "invented-kimai-token-0815"
ADDRESS_MISSING = "Enter the Kimai address before you switch fetching on."
ADDRESS_MISSING_DE = "Bitte geben Sie die Kimai-Adresse ein, bevor Sie den Abruf einschalten."
READER = "stempelwerk-settings-reader@example.com"
NEW_SERVER = "The Kimai address now points to another server."
NEW_SERVER_DE = "Die Kimai-Adresse zeigt jetzt auf einen anderen Server."
TOKEN_WITH_ADDRESS = (
	"Enter the API token again together with the address: a stored token is only used for the address it was "
	"saved with."
)
TOKEN_WITH_ADDRESS_DE = "Geben Sie das API-Token zusammen mit der Adresse erneut ein:"
TOKEN_REFUSED_DE = (
	"Kimai hat das API-Token abgelehnt. Prüfen Sie, ob es vollständig kopiert wurde und nicht abgelaufen ist "
	"oder gelöscht wurde."
)


class ConnectionCase(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.company = site_data.company()

	def saved(self):
		"""The connection of the test company read again, as a form opens it."""
		frappe.clear_document_cache(DOCTYPE, self.company)
		return frappe.get_doc(DOCTYPE, self.company)


class ConnectionFormTest(ConnectionCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.local.lang = "en"
		frappe.db.rollback()
		super().tearDown()

	def settings(self, **values):
		"""The connection of the test company, switched off and emptied, with the values of the test set on it."""
		doc = (
			self.saved()
			if frappe.db.exists(DOCTYPE, self.company)
			else frappe.new_doc(DOCTYPE, company=self.company)
		)
		doc.update(
			{
				"enabled": 0,
				"kimai_url": None,
				"api_token": None,
				"fetch_interval": "Hourly",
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

	def test_the_token_is_a_password_field_kept_encrypted_and_never_read_back_in_clear_text(self):
		self.assertEqual(frappe.get_meta(DOCTYPE).get_field("api_token").fieldtype, "Password")
		self.settings(api_token=TOKEN).save()

		frappe.clear_document_cache(DOCTYPE, self.company)
		doc = self.saved()
		self.assertNotIn(TOKEN, json.dumps(doc.as_dict(), default=str))
		self.assertNotEqual(frappe.db.get_value(DOCTYPE, self.company, "api_token"), TOKEN)
		self.assertNotEqual(frappe.db.get_value(DOCTYPE, self.company, "api_token"), TOKEN)
		self.assertEqual(doc.get_password("api_token"), TOKEN)

	def test_saving_again_keeps_the_token_it_shows_masked(self):
		self.settings(api_token=TOKEN).save()
		doc = self.saved()
		doc.fetch_interval = "Daily"
		doc.save()
		self.assertEqual(self.saved().get_password("api_token"), TOKEN)

	# --- a new server needs a new token ------------------------------------------------------------------------

	def saved_address(self) -> str | None:
		return frappe.db.get_value(DOCTYPE, self.company, "kimai_url")

	def stored(self, address: str = BASE_URL):
		"""Settings saved with an address and the token, as a person left them; answers the document read again,
		with the token as the form shows it, masked."""
		self.settings(kimai_url=address, api_token=TOKEN).save()
		frappe.clear_document_cache(DOCTYPE, self.company)
		return self.saved()

	def test_another_server_with_the_kept_token_is_refused_and_the_address_stays(self):
		for role in ("Accounts Manager", "System Manager"):
			with self.subTest(role=role):
				doc = self.stored()
				frappe.set_user(self.reader(role))
				doc.kimai_url = "https://attacker.example.com"
				self.assert_refused(doc, NEW_SERVER)
				frappe.set_user("Administrator")
				frappe.clear_document_cache(DOCTYPE, self.company)
				self.assertEqual(self.saved_address(), BASE_URL)
				self.assertEqual(self.saved().get_password("api_token"), TOKEN)

	def test_an_address_emptied_first_and_then_set_to_another_server_still_needs_a_new_token(self):
		doc = self.stored()
		doc.enabled = 0
		doc.kimai_url = ""
		doc.save()
		doc = self.saved()
		doc.kimai_url = "https://attacker.example.com"
		self.assert_refused(doc, TOKEN_WITH_ADDRESS)
		frappe.clear_document_cache(DOCTYPE, self.company)
		self.assertFalse(self.saved_address())

	def test_a_first_setup_in_two_saves_asks_for_the_token_with_the_address_and_then_saves(self):
		# The token saved first while switched off, the address entered later: no server was ever stored, so the
		# person reads that the token goes with the address, not that the address moved to another server.
		self.settings(api_token=TOKEN).save()
		frappe.clear_document_cache(DOCTYPE, self.company)
		doc = self.saved()
		doc.kimai_url = BASE_URL
		with self.assertRaises(frappe.ValidationError) as refused:
			doc.save()
		self.assertIn(TOKEN_WITH_ADDRESS, str(refused.exception))
		self.assertNotIn(NEW_SERVER, str(refused.exception))
		self.assertNotIn(TOKEN, str(refused.exception))
		# A refused save leaves the document in memory with a new time of change, so each further save starts from
		# the document read again, as a person's form does after the message.
		doc = self.saved()
		doc.kimai_url = BASE_URL
		frappe.local.lang = "de"
		self.assert_refused(doc, TOKEN_WITH_ADDRESS_DE)
		frappe.local.lang = "en"

		doc = self.saved()
		doc.update({"kimai_url": BASE_URL, "api_token": TOKEN})
		doc.save()
		frappe.clear_document_cache(DOCTYPE, self.company)
		self.assertEqual(self.saved_address(), BASE_URL)
		self.assertEqual(self.saved().get_password("api_token"), TOKEN)

	def test_asterisks_with_markup_never_carry_the_stored_token_to_another_server(self):
		# Frappe strips the tag before it stores the value and would then keep the stored token for the asterisks.
		for token in ("***<x>", "*<script>a</script>"):
			with self.subTest(token=token):
				doc = self.stored()
				doc.update({"kimai_url": "https://attacker.example.com", "api_token": token})
				with self.assertRaises(frappe.ValidationError):
					doc.save()
				frappe.clear_messages()
				frappe.clear_document_cache(DOCTYPE, self.company)
				self.assertEqual(self.saved_address(), BASE_URL)
				self.assertEqual(self.saved().get_password("api_token"), TOKEN)

	def test_the_settings_cannot_be_saved_under_another_name(self):
		# Frappe stores a password under the name of the document. Under a name sent with the save, a typed token
		# would land beside the stored one, which would stay untouched and go to whatever address came along.
		doc = self.stored()
		doc.update(
			{"name": "Invented Other Name", "kimai_url": "https://attacker.example.com", "api_token": "abc"}
		)
		with self.assertRaises(frappe.ValidationError):
			doc.save()
		frappe.clear_messages()
		frappe.clear_document_cache(DOCTYPE, self.company)
		self.assertEqual(self.saved_address(), BASE_URL)
		self.assertEqual(self.saved().get_password("api_token"), TOKEN)
		self.assertFalse(frappe.db.exists("__Auth", {"doctype": DOCTYPE, "name": "Invented Other Name"}))
		self.assertFalse(frappe.db.exists(DOCTYPE, "Invented Other Name"))

	def test_another_port_or_scheme_is_another_server(self):
		for address in ("https://kimai.example.com:8443", "http://localhost:8001"):
			with self.subTest(address=address):
				doc = self.stored("https://kimai.example.com")
				doc.kimai_url = address
				self.assert_refused(doc, NEW_SERVER)

	def test_the_refusal_reaches_the_user_in_german(self):
		doc = self.stored()
		frappe.local.lang = "de"
		doc.kimai_url = "https://attacker.example.com"
		self.assert_refused(doc, NEW_SERVER_DE)

	def test_another_server_with_a_new_token_saves(self):
		for role in ("Accounts Manager", "System Manager"):
			with self.subTest(role=role):
				doc = self.stored()
				frappe.set_user(self.reader(role))
				doc.kimai_url = "https://other.example.com"
				doc.api_token = "invented-kimai-token-4711"
				doc.save()
				frappe.set_user("Administrator")
				frappe.clear_document_cache(DOCTYPE, self.company)
				self.assertEqual(self.saved_address(), "https://other.example.com")
				self.assertEqual(self.saved().get_password("api_token"), "invented-kimai-token-4711")

	def test_another_path_on_the_same_server_keeps_the_token(self):
		doc = self.stored("https://kimai.example.com")
		doc.kimai_url = "HTTPS://kimai.example.com:443/kimai/"
		doc.save()
		frappe.clear_document_cache(DOCTYPE, self.company)
		self.assertEqual(self.saved_address(), "https://kimai.example.com:443/kimai")
		self.assertEqual(self.saved().get_password("api_token"), TOKEN)

	def test_the_first_setup_saves_the_address_and_the_token(self):
		self.settings().save()
		doc = self.saved()
		doc.update({"kimai_url": BASE_URL, "api_token": TOKEN})
		doc.save()
		self.assertEqual(self.saved_address(), BASE_URL)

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

	def test_plain_http_to_another_machine_is_refused_on_save(self):
		# The sentence the client's refusal reads as at "Check Connection", now already on save.
		self.assert_refused(
			self.settings(kimai_url="http://kimai.example.com"), MESSAGES[ErrorCode.INSECURE_ADDRESS]
		)

	def test_plain_http_on_this_machine_is_kept(self):
		self.settings(kimai_url="http://localhost:8001/").save()
		self.assertEqual(frappe.db.get_value(DOCTYPE, self.company, "kimai_url"), "http://localhost:8001")

	def test_a_stored_insecure_address_still_opens_and_can_be_corrected(self):
		# Saved before the rule existed: reading a document runs no validation, so the form opens to correct it.
		self.settings().save()
		frappe.db.set_value(DOCTYPE, self.company, "kimai_url", "http://kimai.example.com")
		frappe.clear_document_cache(DOCTYPE, self.company)
		doc = self.saved()
		self.assertEqual(doc.kimai_url, "http://kimai.example.com")
		doc.update({"enabled": 0, "kimai_url": "https://kimai.example.com", "fetch_interval": "Hourly"})
		doc.save()
		self.assertEqual(frappe.db.get_value(DOCTYPE, self.company, "kimai_url"), "https://kimai.example.com")

	def test_a_pasted_api_suffix_is_stripped_on_save(self):
		self.settings(kimai_url=" https://kimai.example.com/api/ ").save()
		self.assertEqual(frappe.db.get_value(DOCTYPE, self.company, "kimai_url"), "https://kimai.example.com")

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
				"deleted_name": self.company,
				"data": self.saved().as_json(),
			}
		).db_insert()
		install.remove_deleted_copies()
		self.assertFalse(frappe.db.exists("Deleted Document", {"deleted_doctype": DOCTYPE}))


class CheckConnectionTest(ConnectionCase):
	"""The button "Check Connection" of the form, run against the fake Kimai through the transport hook of
	stempelwerk.kimai.site, so no test opens a socket."""

	def setUp(self):
		super().setUp()
		self.kimai = FakeKimai(token=TOKEN)
		hook = patch.object(site, "transport", self.kimai.transport())
		hook.start()
		self.addCleanup(hook.stop)
		self.error_logs = frappe.db.count("Error Log")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.local.lang = "en"
		frappe.db.rollback()
		super().tearDown()

	def save(self, **values):
		"""Saves a complete connection, switched off as a bookkeeper keeps it while trying it."""
		doc = site_data.connection(self.company)
		doc.update(
			{
				"enabled": 0,
				"kimai_url": BASE_URL,
				"api_token": TOKEN,
				"fetch_interval": "Hourly",
				**values,
			}
		)
		doc.save()

	def refusal(self) -> str:
		with self.assertRaises(frappe.ValidationError) as refused:
			self.saved().check_connection()
		text = str(refused.exception)
		self.assertNotIn(TOKEN, text)
		return text

	def user(self, *roles: str) -> str:
		if not frappe.db.exists("User", READER):
			frappe.get_doc(
				{"doctype": "User", "email": READER, "first_name": "Settings Reader", "send_welcome_email": 0}
			).insert(ignore_permissions=True)
		user = frappe.get_doc("User", READER)
		user.set("roles", [])
		user.add_roles(*roles)
		return READER

	def assert_no_trace_of_the_token(self):
		self.assertEqual(frappe.db.count("Error Log"), self.error_logs)
		self.assertFalse(frappe.db.exists("Error Log", {"error": ["like", f"%{TOKEN}%"]}))
		self.assertNotIn(TOKEN, json.dumps(frappe.local.message_log, default=str))

	def test_a_working_connection_names_the_kimai_version(self):
		self.save()
		self.kimai.add_entry(user=self.kimai.api_user)
		self.kimai.add_entry(user=self.kimai.add_user("robin.other"))
		answer = self.saved().check_connection()
		self.assertEqual(answer["version"], "2.74.0")
		self.assertTrue(answer["message"].startswith("Connected to Kimai 2.74.0.<br>"))
		self.assertEqual(answer["all_entries"], "yes")
		self.assertIn("may read the time entries of all users", answer["message"])
		# Reads only: nothing in Kimai is toggled or changed to find out what the token may.
		self.assertEqual(
			[(r.method, r.path) for r in self.kimai.requests],
			[("GET", "/api/version"), ("GET", "/api/users/me"), ("GET", "/api/timesheets")],
		)

	def test_the_answer_reaches_the_user_in_german(self):
		self.save()
		frappe.local.lang = "de"
		message = self.saved().check_connection()["message"]
		self.assertTrue(message.startswith("Verbunden mit Kimai 2.74.0.<br>"))
		self.assertIn("Exportmarkierung", message)

	def test_a_token_that_sees_only_its_own_entries_is_reported_with_the_permission_to_grant(self):
		self.save()
		self.kimai.add_user("robin.other")
		self.kimai.add_entry(user=self.kimai.api_user)
		self.kimai.revoke("view_other_timesheet")
		self.kimai.grant("view_user")
		answer = self.saved().check_connection()
		self.assertEqual(answer["all_entries"], "no")
		self.assertIn("sees only the time entries of its own user", answer["message"])
		self.assertIn("view_other_timesheet", answer["message"])
		self.assertEqual({r.method for r in self.kimai.requests}, {"GET"})

	def test_without_entries_to_compare_reading_all_cannot_be_told(self):
		self.save()
		answer = self.saved().check_connection()
		self.assertEqual(answer["all_entries"], "unknown")
		self.assertIn("cannot be told", answer["message"])

	def test_the_export_mark_is_reported_as_cannot_be_told_with_its_permissions(self):
		self.save()
		answer = self.saved().check_connection()
		self.assertEqual(answer["export_mark"], "unknown")
		self.assertIn("edit_exported_timesheet", answer["message"])
		self.assertNotIn("/export", [r.path[-7:] for r in self.kimai.requests])

	def test_a_failing_permission_read_keeps_the_connection_and_cannot_be_told(self):
		self.save()
		failing = patch.object(
			KimaiClient, "access", side_effect=KimaiError(ErrorCode.SERVER_ERROR, status=500)
		)
		with failing:
			answer = self.saved().check_connection()
		self.assertEqual(answer["version"], "2.74.0")
		self.assertEqual(answer["all_entries"], "unknown")
		self.assertNotIn(TOKEN, json.dumps(answer))

	def test_switched_off_but_complete_settings_can_be_checked(self):
		self.save(enabled=0)
		self.assertEqual(self.saved().check_connection()["version"], "2.74.0")

	def test_the_client_is_built_from_the_saved_settings_with_the_injected_transport(self):
		self.save()
		client = site.client(self.company)
		self.assertEqual(client.base_url, BASE_URL)
		self.assertEqual(client.transport, self.kimai.transport())
		self.assertNotIn(TOKEN, repr(client))

	def test_a_wrong_token_is_reported(self):
		self.save()
		self.kimai.token = "invented-other-kimai-token"
		self.assertIn(MESSAGES[ErrorCode.TOKEN_REFUSED], self.refusal())

	def test_a_wrong_token_is_reported_in_german(self):
		self.save()
		self.kimai.token = "invented-other-kimai-token"
		frappe.local.lang = "de"
		self.assertIn(TOKEN_REFUSED_DE, self.refusal())

	def test_a_kimai_user_without_api_access_is_reported(self):
		self.save()
		self.kimai.revoke("api_access")
		self.assertIn(MESSAGES[ErrorCode.PERMISSION_MISSING], self.refusal())

	def test_an_unreachable_address_is_reported(self):
		self.save()
		self.kimai.fail_next(ErrorCode.UNREACHABLE)
		self.assertIn(MESSAGES[ErrorCode.UNREACHABLE], self.refusal())

	def test_an_answer_that_is_not_kimai_is_reported(self):
		self.save()
		self.kimai.answer_next(200, {"hello": "world"})
		self.assertIn(MESSAGES[ErrorCode.NOT_KIMAI], self.refusal())

	def test_each_failure_has_its_own_message(self):
		self.save()
		texts = []
		for provoke in (
			lambda: setattr(self.kimai, "token", "invented-other-kimai-token"),
			lambda: self.kimai.revoke("api_access"),
			lambda: self.kimai.fail_next(ErrorCode.UNREACHABLE),
			lambda: self.kimai.answer_next(200, {"hello": "world"}),
		):
			self.kimai = FakeKimai(token=TOKEN)
			with patch.object(site, "transport", self.kimai.transport()):
				provoke()
				texts.append(self.refusal())
		self.assertEqual(len(set(texts)), 4)

	def test_settings_without_an_address_are_refused_before_kimai_is_asked(self):
		self.save(kimai_url=None)
		self.assertIn("Enter and save the Kimai address in the Kimai connection of ", self.refusal())
		self.assertEqual(self.kimai.requests, [])

	def test_settings_without_a_token_are_refused_before_kimai_is_asked(self):
		self.save(api_token=None)
		self.assertIn("Enter and save the API token in the Kimai connection of ", self.refusal())
		self.assertEqual(self.kimai.requests, [])

	def test_only_those_who_may_edit_the_settings_may_check_the_connection(self):
		self.save()
		for role, allowed in (
			("Accounts User", False),
			("Projects Manager", False),
			("Accounts Manager", True),
			("System Manager", True),
		):
			with self.subTest(role=role):
				frappe.set_user("Administrator")
				user = self.user(role)
				frappe.set_user(user)
				if allowed:
					self.assertEqual(self.saved().check_connection()["version"], "2.74.0")
				else:
					with self.assertRaises(frappe.PermissionError):
						self.saved().check_connection()
		frappe.set_user("Administrator")
		# Two allowed roles, two checks of three reads each (version, users/me, the list of entries, which is empty
		# here): a refused user never got as far as Kimai.
		self.assertEqual(len(self.kimai.requests), 6)

	def test_neither_the_answer_nor_a_refusal_nor_the_error_log_carries_the_token(self):
		self.save()
		self.assertNotIn(TOKEN, json.dumps(self.saved().check_connection()))
		for provoke in (
			lambda: self.kimai.fail_next(ErrorCode.UNREACHABLE),
			lambda: self.kimai.answer_next(302, {}, {"Location": f"/{TOKEN}"}),
			lambda: self.kimai.answer_next(500),
			lambda: self.kimai.answer_next(200, {"hello": "world"}),
		):
			provoke()
			self.refusal()
		self.kimai.token = "invented-other-kimai-token"
		self.refusal()
		self.assert_no_trace_of_the_token()

	def test_the_check_writes_nothing(self):
		self.save()
		frappe.clear_document_cache(DOCTYPE, self.company)
		before = self.saved().as_dict()
		versions = frappe.db.count("Version", {"ref_doctype": DOCTYPE})
		self.saved().check_connection()
		self.kimai.fail_next(ErrorCode.UNREACHABLE)
		self.refusal()
		frappe.clear_document_cache(DOCTYPE, self.company)
		self.assertEqual(self.saved().as_dict(), before)
		self.assertEqual(frappe.db.count("Version", {"ref_doctype": DOCTYPE}), versions)
		self.assertEqual(self.saved().get_password("api_token"), TOKEN)
		self.assertEqual(frappe.db.count("Error Log"), self.error_logs)
