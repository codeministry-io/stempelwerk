"""The migration of a site of 0.3.0 (stempelwerk.patches.v0_4.connections): the settings become the connection of
their company with their token, every row of the app belongs to it, a second run changes nothing, and what cannot be
carried over with certainty stops the migration instead of being guessed. All data is invented."""

import ast
import contextlib
import io
import json
import re
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime

from stempelwerk import keys
from stempelwerk.kimai import fetch, messages, site
from stempelwerk.patches.v0_4 import connections
from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import hide_name_of, name_of
from stempelwerk.sync import hooks, run
from stempelwerk.tests import site_data
from stempelwerk.tests.migration_case import (
	CONNECTION,
	FETCH_LOG,
	MAPPING,
	NOTE,
	SETTINGS,
	SYNC_LOG,
	TOKEN,
	URL,
	MigrationCase,
)
from stempelwerk.timesheet_fields import COMPANY, ENTRY_KEY, KIMAI_ID, PROVIDER

SAVEPOINT = "stempelwerk_migration_test"


class MigrationTest(MigrationCase):
	def refused(self) -> Exception:
		"""The migration raises, and its transaction leaves everything as it was."""
		before = self.everything()
		frappe.db.savepoint(SAVEPOINT)
		with self.assertRaises(Exception) as caught:
			self.migrate()
		frappe.db.rollback(save_point=SAVEPOINT)
		self.assertEqual(self.everything(), before)
		self.assertNotIn(TOKEN, str(caught.exception))
		return caught.exception

	def test_the_settings_become_the_connection_of_their_company(self):
		self.used_site()
		self.migrate()
		doc = self.connection()
		self.assertEqual((doc.name, doc.company), (self.company, self.company))
		self.assertEqual(
			(doc.enabled, doc.kimai_url, doc.fetch_interval, str(doc.start_date)),
			(1, URL, "Every 6 hours", "2026-11-01"),
		)
		switches = ("require_employee_mapping", "mark_after_import", "release_on_delete")
		self.assertEqual([doc.get(name) for name in switches], [0, 1, 0])
		self.assertEqual([doc.sync_create, doc.sync_update, doc.sync_hide], [1, 0, 1])
		self.assertEqual([doc.sync_customers, doc.sync_projects, doc.sync_activity_types], [0, 0, 0])
		self.assertTrue(doc.connection_id and doc.instance_id)
		self.assertNotEqual(doc.connection_id, doc.instance_id)
		# A save of today accepts what the migration wrote.
		doc.save()

	def test_the_token_moves_and_shows_nowhere(self):
		self.used_site()
		shown = io.StringIO()
		with contextlib.redirect_stdout(shown):
			self.migrate()
		self.assertEqual(self.token(CONNECTION, self.company), TOKEN)
		self.assertIsNone(self.token(SETTINGS, SETTINGS))
		self.assertFalse(frappe.db.exists("__Auth", {"doctype": SETTINGS}))
		self.assertEqual(self.connection().api_token, "*" * len(TOKEN))
		self.assertNotIn(TOKEN, shown.getvalue())
		self.assertNotIn(TOKEN, json.dumps(self.everything(), default=str))

	def test_every_row_belongs_to_the_connection(self):
		self.used_site()
		self.migrate()
		doc = self.connection()
		rows = frappe.get_all(
			"Timesheet", filters={KIMAI_ID: ["is", "set"]}, fields=[KIMAI_ID, PROVIDER, COMPANY, ENTRY_KEY]
		)
		self.assertEqual(len(rows), 4)
		for row in rows:
			self.assertEqual((row[PROVIDER], row[COMPANY]), ("Kimai", self.company))
			self.assertEqual(row[ENTRY_KEY], keys.entry_key("Kimai", doc.instance_id, int(row[KIMAI_ID])))
		self.assertIsNone(frappe.db.get_value("Timesheet", "MIG-TS-5", ENTRY_KEY))

		mappings = frappe.get_all(
			MAPPING, fields=["name", "kind", "kimai_id", "company", "provider", "mapping_key"]
		)
		self.assertEqual(
			{row.name for row in mappings}, {"Customer-100", "Project-200", "Activity-300", "User-2"}
		)
		for row in mappings:
			self.assertEqual((row.company, row.provider), (self.company, "Kimai"))
			self.assertEqual(row.mapping_key, keys.mapping_key(doc.connection_id, row.kind, row.kimai_id))
			frappe.get_doc(MAPPING, row.name).save()

		notes = frappe.get_all(NOTE, fields=["*"])
		self.assertEqual(len(notes), 3)
		for row in notes:
			self.assertEqual(
				(row.company, row.provider, row.connection_id), (self.company, "Kimai", doc.connection_id)
			)
		named = {row.name: (row.kind, row.state, row.changes, row.error_code) for row in notes}
		self.assertEqual(
			named,
			{
				name_of(doc.connection_id, "Customer", self.customer): ("Customer", "Pending", 3, None),
				name_of(doc.connection_id, "Project", self.project): ("Project", "Refused", 0, "name_blank"),
				hide_name_of(doc.connection_id, "Activity", 301): ("Activity", "Pending", 0, None),
			},
		)
		for doctype, count in ((FETCH_LOG, 2), (SYNC_LOG, 1)):
			logs = frappe.get_all(doctype, fields=["company", "provider"])
			self.assertEqual([(log.company, log.provider) for log in logs], [(self.company, "Kimai")] * count)

	def test_the_time_of_the_last_change_stays_and_no_run_is_queued(self):
		self.used_site()
		tables = ("Timesheet", MAPPING, FETCH_LOG, SYNC_LOG)
		before = {
			table: frappe.get_all(table, fields=["name", "modified", "modified_by"], order_by="name")
			for table in tables
		}
		self.migrate()
		after = {
			table: frappe.get_all(table, fields=["name", "modified", "modified_by"], order_by="name")
			for table in tables
		}
		self.assertEqual(after, before)
		self.queue.assert_not_called()
		self.assertEqual(self.kimai.requests, [])

	def test_a_second_run_changes_nothing(self):
		self.used_site()
		self.migrate()
		before = self.everything()
		self.migrate()
		self.assertEqual(self.everything(), before)

	def test_the_next_fetch_waits_for_its_interval(self):
		self.settings()
		started = now_datetime().replace(microsecond=0)
		self.fetch_log("MIG-LOG-1", str(add_to_date(started, hours=-1)), "Failed")
		# The newest record is the one written last, as the scheduler of 0.3.0 read it, whatever its start says.
		self.fetch_log("MIG-LOG-2", "2027-06-01 00:00:00", "Success", creation="2026-01-01 00:00:00")
		self.migrate()
		doc = self.connection()
		self.assertEqual((doc.last_fetch, doc.last_outcome), (add_to_date(started, hours=-1), "Failed"))
		with patch.object(frappe, "enqueue") as enqueue:
			fetch.scheduled()
		enqueue.assert_not_called()

	def test_a_site_without_a_run_has_no_last_fetch(self):
		self.settings()
		self.migrate()
		self.assertEqual((self.connection().last_fetch, self.connection().last_outcome or ""), (None, ""))

	def test_what_the_settings_never_held_is_read_as_before(self):
		self.settings(
			start_date=None,
			without=(
				"mark_after_import",
				"release_on_delete",
				"sync_create",
				"sync_update",
				"sync_hide",
				"sync_customers",
			),
		)
		self.migrate()
		doc = self.connection()
		names = ("mark_after_import", "release_on_delete", "sync_create", "sync_update", "sync_hide")
		self.assertEqual([doc.get(name) for name in names], [1] * 5)
		self.assertEqual(doc.sync_customers, 0)
		# Not today, the default of a new connection: 0.3.0 fetched nothing without a start date.
		self.assertIsNone(doc.start_date)

	def test_settings_without_a_company_go_to_the_default_company(self):
		self.used_site()
		self.settings(company=None)
		frappe.db.set_single_value("Global Defaults", "default_company", self.other_company)
		self.migrate()
		self.assertEqual(self.connection().company, self.other_company)
		self.assertEqual(frappe.db.count(MAPPING, {"company": self.other_company}), 4)

	def test_without_any_company_nothing_happens_until_it_is_run_again(self):
		self.used_site()
		self.settings(company=None)
		before = self.everything()
		self.migrate()
		after = self.everything()
		self.assertEqual(len(after.pop("Error Log")), 1)
		before.pop("Error Log")
		self.assertEqual(after, before)
		self.assertIn(
			"bench --site <site> execute stempelwerk.patches.v0_4.connections.execute", self.reports()[0]
		)

		frappe.db.set_single_value("Global Defaults", "default_company", self.company)
		self.migrate()
		self.assertEqual(self.token(CONNECTION, self.company), TOKEN)
		self.assertEqual(frappe.db.count(MAPPING, {"company": self.company}), 4)

	def test_until_the_rows_of_the_old_version_are_carried_over_nothing_talks_to_kimai(self):
		"""A connection someone makes by hand after a migration without a company knows none of the Timesheets there
		are: its fetch would import every open entry a second time."""
		self.used_site()
		self.settings(company=None)
		self.migrate()
		site_data.connection(self.company, kimai_url=URL, api_token=TOKEN, start_date="2026-11-01", enabled=1)
		before = frappe.db.count("Timesheet")

		result = fetch.run(self.company)

		self.assertEqual(result.error_code, "migration_pending")
		self.assertEqual(frappe.db.count("Timesheet"), before)
		with self.assertRaises(frappe.ValidationError):
			site.client(self.company)

	def test_until_then_the_sync_log_names_the_migration_and_not_the_connection(self):
		"""The address and the token are there, so a sentence about them would send the person the wrong way."""
		self.used_site()
		self.settings(company=None)
		self.migrate()
		site_data.connection(self.company, kimai_url=URL, api_token=TOKEN, sync_customers=1, sync_projects=1)
		new = site_data.customer(name="Migration Test Customer Of Today")
		mapped = site_data.customer(name="Migration Test Customer Mapped Today")
		frappe.get_doc(
			{
				"doctype": MAPPING,
				"company": self.company,
				"kind": "Customer",
				"kimai_id": 101,
				"target": mapped,
			}
		).insert()
		for record in (new, mapped):
			frappe.get_doc(
				{
					"doctype": "Stempelwerk Release",
					"company": self.company,
					"reference_doctype": "Customer",
					"reference_name": record,
				}
			).insert()
		notes = {
			"a new record": lambda: hooks.note(self.company, "Customer", new),
			"a mapped record": lambda: hooks.note(self.company, "Customer", mapped),
			"a deleted record": lambda: self.row(
				NOTE,
				"invented-hide",
				company=self.company,
				kind="Customer",
				record="Invented Gone",
				kimai_id=102,
				action="Hide",
				state="Pending",
			),
		}
		for what, note in notes.items():
			with self.subTest(what=what):
				frappe.db.delete(NOTE)
				frappe.db.delete(SYNC_LOG)
				note()
				run.run_locked(self.company)

				(name,) = frappe.get_all(SYNC_LOG, pluck="name")
				log = frappe.get_doc(SYNC_LOG, name)
				self.assertEqual((log.status, log.error_code), ("Failed", "migration_pending"))
				self.assertEqual(log.error_message, messages.migration_pending_text(frappe._))
				self.assertEqual([row.error_code for row in log.details], ["migration_pending"])
				self.assertEqual(self.kimai.requests, [])
				self.assertEqual(frappe.db.count(NOTE), 1)

	def test_a_company_that_is_gone_is_not_replaced_by_the_default_one(self):
		self.used_site()
		self.settings(company="Invented Company That Is Gone")
		frappe.db.set_single_value("Global Defaults", "default_company", self.company)
		self.migrate()
		self.assertEqual(frappe.db.count(CONNECTION), 0)
		self.assertEqual(len(self.reports()), 1)

	def test_the_report_about_a_company_that_is_gone_names_the_steps_that_help(self):
		self.used_site()
		self.settings(company="Invented Company That Is Gone")
		self.migrate()
		(report,) = self.reports()
		self.assertIn("Invented Company That Is Gone", report)
		# The default company is not asked here, and the form of the old settings is open to nobody any more.
		self.assertNotIn("default company", report)

		steps = re.findall(r'bench --site <site> execute (\S+)(?: --args "([^"]*)")?', report)
		self.assertEqual(len(steps), 2)
		for method, args in steps:
			# As bench does it (execute, frappe/commands/utils.py at v16.68.0): what stands on `frappe.db` is no
			# function of a module and is looked up on the connection.
			call = (
				getattr(frappe.db, method.removeprefix("frappe.db."))
				if method.startswith("frappe.db.")
				else frappe.get_attr(method)
			)
			call(*(ast.literal_eval(args.replace("<company>", self.company)) if args else ()))

		self.assertEqual(self.connection().company, self.company)
		self.assertEqual(self.token(CONNECTION, self.company), TOKEN)
		self.assertEqual(frappe.db.count(MAPPING, {"company": self.company}), 4)
		self.assertEqual(len(self.reports()), 1)

	def test_a_site_that_never_used_the_settings_gets_no_connection(self):
		# 0.3.0 stored the defaults of the form when it was installed, the default company among them.
		for values in ({}, {"company": self.company}):
			self.settings(token=None, **{"enabled": 0, "kimai_url": None, "company": None, **values})
			self.migrate()
		frappe.db.delete("Singles", {"doctype": SETTINGS})
		self.migrate()
		self.assertEqual(frappe.db.count(CONNECTION), 0)
		self.assertEqual(self.reports(), [])

	def test_rows_without_an_address_still_get_their_connection(self):
		self.settings(token=None, enabled=0, kimai_url=None)
		self.timesheet("MIG-TS-1", "1000")
		self.migrate()
		self.assertEqual((self.connection().enabled, self.connection().kimai_url), (0, None))
		self.assertEqual(frappe.db.get_value("Timesheet", "MIG-TS-1", COMPANY), self.company)

	def test_a_kimai_id_that_cannot_be_read_stops_the_migration(self):
		self.used_site()
		self.timesheet("MIG-TS-6", "12x")
		self.assertIn("MIG-TS-6", str(self.refused()))

	def test_a_token_that_cannot_be_read_stops_the_migration(self):
		self.used_site()
		frappe.db.sql("update `__Auth` set `password` = 'gAAAAinvented' where doctype = %s", SETTINGS)
		self.refused()

	def test_a_token_that_did_not_arrive_stops_the_migration(self):
		self.used_site()
		with patch.object(connections, "set_encrypted_password"):
			self.refused()

	def test_a_row_that_is_left_behind_stops_the_migration(self):
		self.used_site()
		for step in ("_fill_timesheets", "_fill_mappings", "_fill_notes", "_fill_logs"):
			with self.subTest(step), patch.object(connections, step):
				self.assertIsInstance(self.refused(), connections.Incomplete)

	def test_a_connection_made_by_hand_before_takes_the_rows_of_its_own_kimai(self):
		self.used_site()
		made = frappe.get_doc(
			{
				"doctype": CONNECTION,
				"company": self.company,
				"kimai_url": f"{URL}/",
				"api_token": "typed-by-hand",
			}
		).insert()
		self.migrate()
		doc = self.connection()
		self.assertEqual(doc.connection_id, made.connection_id)
		self.assertEqual(self.token(CONNECTION, self.company), "typed-by-hand")
		self.assertIsNone(self.token(SETTINGS, SETTINGS))
		self.assertEqual(frappe.db.count(MAPPING, {"company": self.company}), 4)

	def test_a_connection_made_by_hand_to_another_kimai_stops_the_migration(self):
		self.used_site()
		frappe.get_doc(
			{"doctype": CONNECTION, "company": self.company, "kimai_url": "https://other.example.com"}
		).insert()
		self.assertIsInstance(self.refused(), connections.Incomplete)

	def test_a_deleted_connection_does_not_come_back(self):
		self.settings()
		self.migrate()
		frappe.delete_doc(CONNECTION, self.company)
		frappe.get_doc({"doctype": CONNECTION, "company": self.other_company}).insert()
		self.migrate()
		self.assertEqual(self.connection().company, self.other_company)

	def test_mapped_employees_of_another_company_are_counted(self):
		self.used_site()
		self.mapping(
			"User", 3, site_data.employee(name="Migration Foreign Person", company=self.other_company)
		)
		self.migrate()
		(report,) = self.reports()
		self.assertIn("employees of other companies: 1", report)
		self.assertNotIn("Migration Foreign Person", report)


class MigrationFetchTest(MigrationCase):
	def test_the_next_fetch_finds_every_timesheet_it_made_before(self):
		self.settings()
		self.migrate()
		customer = site_data.customer(name="Migration Fetch Customer")
		project = site_data.project(name="Migration Fetch Project", customer=customer)
		ids = {
			"project": self.kimai.add_project(
				"Invented Website", customer=self.kimai.add_customer("Invented Ltd")
			),
			"activity": self.kimai.add_activity("Invented Consulting"),
			"user": self.kimai.add_user("ada.example"),
		}
		for kind, kimai_id, target in (
			("Customer", self.kimai.project(ids["project"]).customer, customer),
			("Project", ids["project"], project),
			("Activity", ids["activity"], site_data.activity_type(name="Migration Fetch Consulting")),
			("User", ids["user"], site_data.employee(name="Migration Fetch Person")),
		):
			frappe.get_doc(
				{
					"doctype": MAPPING,
					"company": self.company,
					"kind": kind,
					"kimai_id": kimai_id,
					"target": target,
				}
			).insert()
		# Not marked, so every entry stays in the open set and is read again.
		frappe.db.set_value(CONNECTION, self.company, "mark_after_import", 0)
		entries = [self.kimai.add_entry(**ids) for _ in range(4)]
		self.assertEqual(fetch.run(self.company).counters.created, 4)
		stored = {
			row.name: row[KIMAI_ID]
			for row in frappe.get_all(
				"Timesheet", filters={KIMAI_ID: ["is", "set"]}, fields=["name", KIMAI_ID]
			)
		}
		frappe.get_doc("Timesheet", next(iter(stored))).submit()

		self.downgrade()
		self.settings(mark_after_import=0)
		self.migrate()
		self.migrate()
		counters = fetch.run(self.company).counters
		self.assertEqual(
			(counters.read, counters.created, counters.removed, counters.unchanged), (4, 0, 0, 4)
		)
		again = {
			row.name: row[KIMAI_ID]
			for row in frappe.get_all(
				"Timesheet", filters={KIMAI_ID: ["is", "set"]}, fields=["name", KIMAI_ID]
			)
		}
		self.assertEqual(again, stored)
		self.assertEqual(sorted(stored.values()), sorted(str(entry) for entry in entries))


class OldSettingsTest(MigrationCase):
	def test_the_old_settings_stay_without_permissions_for_anybody(self):
		"""One row for the role of the Administrator, who passes every check anyway: Frappe gives a DocType without any
		row full rights for the System Manager (DocType.before_insert, frappe/core/doctype/doctype/doctype.py:196-207
		at v16.68.0)."""
		meta = frappe.get_meta(SETTINGS)
		self.assertTrue(meta.issingle)
		self.assertEqual(
			[(row.role, row.read, row.write) for row in meta.permissions], [("Administrator", 1, 0)]
		)
		for role in ("System Manager", "Accounts Manager"):
			with self.subTest(role):
				user = frappe.get_doc(
					{
						"doctype": "User",
						"email": f"{frappe.scrub(role)}@migration.example.com",
						"first_name": "Invented",
						"send_welcome_email": 0,
						"roles": [{"role": role}],
					}
				).insert(ignore_permissions=True)
				self.assertFalse(frappe.has_permission(SETTINGS, "read", user=user.name))

	def test_a_permission_given_on_the_site_goes_too(self):
		self.used_site()
		frappe.get_doc(
			{
				"doctype": "Custom DocPerm",
				"parent": SETTINGS,
				"role": "Accounts Manager",
				"read": 1,
				"write": 1,
			}
		).db_insert()
		self.migrate()
		self.assertFalse(frappe.db.exists("Custom DocPerm", {"parent": SETTINGS}))

	def test_its_controller_reads_nothing(self):
		source = Path(
			frappe.get_app_path(
				"stempelwerk", "stempelwerk", "doctype", "stempelwerk_settings", "stempelwerk_settings.py"
			)
		)
		self.assertNotIn("from stempelwerk", source.read_text())
