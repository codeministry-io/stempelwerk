"""What a run in the background writes down is in the language of the System Settings, whoever started it: a log is
read by several people. Frappe starts such a job in the language of the site's configuration, English where that names
none (frappe.init, frappe/__init__.py at v16.68.0), and takes the language of the user of the job with the first text
it translates (`_`, frappe/utils/translations.py). All data is invented."""

from unittest.mock import patch

import frappe
from frappe import _
from frappe.utils.background_jobs import execute_job

from stempelwerk.kimai import fetch
from stempelwerk.sync import hooks, run
from stempelwerk.tests import site_data
from stempelwerk.tests.fetch_case import FetchCase

UNREACHABLE = "Kimai ist unter dieser Adresse nicht erreichbar."
SCHEDULED = "frappe.core.doctype.scheduled_job_type.scheduled_job_type.run_scheduled_job"
FRENCH = "invented-french-reader@example.com"
USERS = ("Administrator", FRENCH)


class JobLanguageTest(FetchCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(setattr, frappe.local, "lang", frappe.local.lang)
		self.addCleanup(self.forget_languages)
		frappe.get_doc(
			{
				"doctype": "User",
				"email": FRENCH,
				"first_name": "Invented French Reader",
				"language": "fr",
				"send_welcome_email": 0,
				"roles": [{"role": "System Manager"}],
			}
		).insert(ignore_permissions=True)
		# The scheduler runs its jobs as the Administrator.
		frappe.db.set_value("User", "Administrator", "language", "en")
		frappe.db.set_single_value("System Settings", "language", "de")
		self.forget_languages()
		# The runner commits at the end of a job, which frees the lock of the fetch; nothing of a test stays.
		hook = patch.object(frappe.local.db, "commit", lambda **_values: frappe.db.after_commit.run())
		hook.start()
		self.addCleanup(hook.stop)

	def forget_languages(self) -> None:
		for doctype, name in (("System Settings", "System Settings"), ("User", "Administrator")):
			frappe.clear_document_cache(doctype, name)
		frappe.local.system_settings = None

	def execute(self, method: str, user: str = "Administrator", **kwargs) -> None:
		"""Run a job as the worker does, with the language frappe.init leaves on a site that names none."""
		frappe.local.lang = "en"
		frappe.set_user(user)
		execute_job(frappe.local.site, method, None, method, kwargs, user=user, is_async=False)
		frappe.set_user("Administrator")

	def the_one(self, doctype: str):
		(name,) = frappe.get_all(doctype, {"company": self.company}, pluck="name")
		return frappe.get_doc(doctype, name)

	def test_a_fetch_writes_its_error_in_the_language_of_the_site(self):
		for user in USERS:
			with self.subTest(user=user):
				frappe.db.delete("Kimai Fetch Log", {"company": self.company})
				self.kimai.fail_next()
				self.execute(fetch.JOB_METHOD, user, company=self.company)
				self.assertIn(UNREACHABLE, self.the_one("Kimai Fetch Log").error_message)

	def test_a_sync_writes_its_error_and_its_reasons_in_the_language_of_the_site(self):
		self.settings(sync_customers=1, sync_projects=1)
		customer = site_data.customer("Invented Customer Of A German Site")
		project = site_data.project("Invented Project Without A Customer Of A German Site")
		for doctype, record in (("Customer", customer), ("Project", project)):
			frappe.get_doc(
				{
					"doctype": "Stempelwerk Release",
					"company": self.company,
					"reference_doctype": doctype,
					"reference_name": record,
				}
			).insert()

		def log_of(kind: str, record: str, user: str):
			for doctype in ("Kimai Sync Item", "Kimai Sync Log"):
				frappe.db.delete(doctype, {"company": self.company})
			hooks.note(self.company, kind, record)
			self.execute(run.JOB_METHOD, user, company=self.company)
			return self.the_one("Kimai Sync Log")

		for user in USERS:
			with self.subTest(user=user):
				(row,) = log_of("Project", project, user).details
				self.assertIn("Das Projekt hat keinen Kunden", row.text)
				self.kimai.fail_next()
				self.assertIn(UNREACHABLE, log_of("Customer", customer, user).error_message)

	def test_the_scheduled_entries_speak_it_too(self):
		for module, method in (
			(fetch, "stempelwerk.kimai.fetch.scheduled"),
			(run, "stempelwerk.sync.run.scheduled"),
		):
			with self.subTest(method=method), patch.object(module, "scheduled", self.speak):
				name = frappe.db.get_value("Scheduled Job Type", {"method": method})
				self.execute(SCHEDULED, scheduled_job_type=name, job_type=method)
				self.assertEqual(self.spoken, "de")

	def test_a_job_of_another_app_keeps_the_language_of_its_user(self):
		with patch.object(frappe, "ping", self.speak):
			self.execute("frappe.ping", FRENCH)
		self.assertEqual(self.spoken, "fr")

	def test_a_job_that_runs_inside_a_request_does_not_change_the_language_of_the_person(self):
		with (
			patch.object(frappe.local, "request", object(), create=True),
			patch.object(run, "job", self.speak),
		):
			self.execute(run.JOB_METHOD, FRENCH)
		self.assertEqual(self.spoken, "fr")

	def speak(self) -> None:
		_("Invented text")
		self.spoken = frappe.local.lang
