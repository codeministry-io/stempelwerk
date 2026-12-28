"""What has to keep working around a connection: one without an address, an address that changes, a company that is
renamed, a release made by hand, and a site that kept Timesheets of an app it had removed. All data is invented."""

from types import SimpleNamespace
from unittest.mock import patch

import frappe

from stempelwerk import install, keys
from stempelwerk.patches.v0_4 import connections
from stempelwerk.sync import hooks, run
from stempelwerk.tests import site_data
from stempelwerk.tests.migration_case import CONNECTION, SETTINGS, TOKEN, URL, MigrationCase
from stempelwerk.tests.release_case import NOTE, RELEASE, ReleaseCase
from stempelwerk.timesheet_fields import COMPANY, ENTRY_KEY


class ConnectionUpkeepTest(ReleaseCase):
	def test_a_connection_in_use_without_an_address_can_be_saved_and_given_its_kimai(self):
		company = self.a.company
		frappe.db.set_value(CONNECTION, company, {"kimai_url": None, "enabled": 0})
		for switch in ("sync_customers", "sync_projects", "sync_activity_types"):
			frappe.db.set_value(CONNECTION, company, switch, 0)
		frappe.clear_document_cache(CONNECTION, company)
		instance = frappe.db.get_value(CONNECTION, company, "instance_id")
		self.change(self.a, start_date="2026-12-01")
		# Another Kimai knows none of the mapped customers, and the address of another connection is another Kimai.
		with self.assertRaises(frappe.ValidationError):
			self.change(self.a, kimai_url=self.b.url, api_token=self.b.token)
		self.change(self.a, kimai_url=self.a.url, api_token=self.a.token)
		self.assertEqual(
			frappe.db.get_value(CONNECTION, company, ["kimai_url", "instance_id"]), (self.a.url, instance)
		)

	def test_an_unused_connection_that_goes_to_another_kimai_leaves_its_customers_behind(self):
		company = self.a.company
		self.a.kimai.add_customer("Invented Second Customer", id=20)
		self.b.kimai.add_customer("Invented Other Customer", id=21)
		row = {"kimai_customer_id": 20, "kimai_customer_name": "Invented Second Customer"}
		self.change(self.a, kimai_customers=[row])
		frappe.db.delete("Kimai Mapping", {"company": company})
		self.change(self.a, kimai_url=self.b.url, api_token=self.b.token)
		self.assertEqual(frappe.get_doc(CONNECTION, company).kimai_customers, [])

	def test_the_releases_follow_a_renamed_company(self):
		name = self.customer("Invented Customer Of A Renamed Company")
		self.release(self.a, "Customer", name)
		new = "Invented Renamed Company"
		frappe.rename_doc("Company", self.a.company, new, force=True)
		self.assertEqual(
			frappe.db.get_value(RELEASE, {"company": new, "reference_name": name}, "release_key"),
			keys.release_key(keys.KIMAI, new, "Customer", name),
		)

	def test_a_release_made_or_deleted_in_its_own_list_reaches_the_next_run(self):
		name = self.customer("Invented Customer Released By Hand")
		note = {"company": self.a.company, "kind": "Customer", "record": name}
		made = frappe.get_doc(
			{
				"doctype": RELEASE,
				"company": self.a.company,
				"reference_doctype": "Customer",
				"reference_name": name,
			}
		).insert()
		self.assertTrue(frappe.db.exists(NOTE, note))
		self.sync(self.a)
		self.assertFalse(frappe.db.exists(NOTE, note))
		self.assertTrue(hooks.synced(self.a.company, "Customer", name))
		made.delete()
		self.assertTrue(frappe.db.exists(NOTE, note))

	def test_the_scheduled_run_is_queued_once_its_notes_are_committed(self):
		name = self.customer("Invented Customer That Drifts")
		self.release(self.a, "Customer", name)
		self.sync(self.a)
		frappe.db.set_value("Customer", name, "disabled", 1)
		callbacks = []
		with (
			patch.object(run, "_enqueue") as enqueue,
			patch.object(frappe.db, "after_commit", SimpleNamespace(add=callbacks.append)),
		):
			run.scheduled()
			enqueue.assert_not_called()
			for callback in callbacks:
				callback()
		self.assertIn(((self.a.company, "default"), {}), [tuple(call) for call in enqueue.call_args_list])

	def test_erpnext_deletes_no_document_of_the_app_with_the_transactions_of_a_company(self):
		"""Its list takes every DocType with a link to the company and deletes the rows by SQL, past `on_trash`."""
		record = frappe.get_doc(
			{"doctype": "Transaction Deletion Record", "company": self.a.company}
		).insert()
		record.generate_to_delete_list()
		listed = {row.doctype_name for row in record.doctypes_to_delete}
		self.assertTrue(listed)
		own = frappe.get_all("DocType", filters={"module": "Stempelwerk", "istable": 0}, pluck="name")
		self.assertIn(CONNECTION, own)
		self.assertEqual(listed & set(own), set())

	def test_what_was_released_before_the_connection_was_made_is_noted_with_it(self):
		company = self.a.company
		frappe.db.delete("Kimai Mapping", {"company": company})
		frappe.delete_doc(CONNECTION, company)
		name = self.customer("Invented Customer Released Early")
		frappe.get_doc(
			{
				"doctype": RELEASE,
				"company": company,
				"reference_doctype": "Customer",
				"reference_name": name,
			}
		).insert()
		self.connect(self.a, sync_customers=1)
		self.assertTrue(frappe.db.exists(NOTE, {"company": company, "record": name}))
		self.sync(self.a)
		self.assertIn(name, self.names(self.a, "customers"))

	def test_a_waiting_note_to_hide_does_not_go_along_to_another_kimai(self):
		name = self.customer("Invented Customer Of The First Kimai")
		self.release(self.a, "Customer", name)
		self.sync(self.a)
		(kimai_id,) = frappe.get_all(
			"Kimai Mapping", filters={"company": self.a.company, "target": name}, pluck="kimai_id"
		)
		frappe.delete_doc("Customer", name)
		note = {"company": self.a.company, "action": "Hide"}
		self.assertTrue(frappe.db.exists(NOTE, note))
		self.b.kimai.add_customer("Invented Customer With The Same Id", id=kimai_id)
		frappe.db.delete("Kimai Mapping", {"company": self.a.company})
		self.change(self.a, kimai_url=self.b.url, api_token=self.b.token)
		self.assertFalse(frappe.db.exists(NOTE, note))
		self.sync(self.a)
		self.assertTrue(self.b.kimai.customers[kimai_id].visible)

	def reinstalled(self):
		"""The app was removed and installed again: its DocTypes are empty, the Timesheets kept their fields."""
		for doctype in ("Kimai Mapping", RELEASE, "Kimai Connection Customer", CONNECTION):
			frappe.db.delete(doctype)
		frappe.clear_cache()

	def test_timesheets_of_a_former_installation_are_found_again_in_their_own_kimai(self):
		entry = self.a.entry()
		self.fetch(self.a)
		name = self.timesheet(self.a, entry).name
		key = frappe.db.get_value("Timesheet", name, ENTRY_KEY)
		self.reinstalled()
		self.connect(self.a)
		(result,) = self.fetch(self.a)
		self.assertEqual((result.counters.created, result.counters.removed), (0, 0))
		self.assertEqual(frappe.db.get_value("Timesheet", name, ENTRY_KEY), key)
		another = self.a.entry()
		self.fetch(self.a)
		self.assertEqual(
			frappe.db.get_value("Timesheet", self.timesheet(self.a, another).name, ENTRY_KEY).rsplit(":", 1)[
				0
			],
			key.rsplit(":", 1)[0],
		)

	def test_another_kimai_never_overwrites_timesheets_of_a_former_installation(self):
		"""Every Kimai counts its entries from 1, so the same id is another entry there."""
		entry = self.a.entry(id=500, description="Invented before")
		self.b.entry(id=500, description="Invented other entry")
		self.fetch(self.a)
		name = self.timesheet(self.a, entry).name
		before = frappe.get_doc("Timesheet", name).as_dict()
		self.reinstalled()
		for values in (
			{"kimai_url": self.b.url, "api_token": self.b.token},
			{"kimai_url": None, "api_token": None, "enabled": 0},
			{"api_token": None, "enabled": 0},
		):
			with self.subTest(values=values), self.assertRaises(frappe.ValidationError):
				self.connect(self.a, **values)
			self.assertFalse(frappe.db.exists(CONNECTION, self.a.company))
		self.assertEqual(frappe.get_doc("Timesheet", name).as_dict(), before)

	def test_a_connection_that_came_first_with_another_instance_is_not_mixed_with_them(self):
		self.a.entry()
		self.fetch(self.a)
		self.reinstalled()
		self.connect(self.b, kimai_url=self.a.url, api_token=self.a.token)
		with self.assertRaisesRegex(frappe.ValidationError, "former installation"):
			self.connect(self.a)


class RemovedAppTest(MigrationCase):
	def test_permissions_a_site_gave_the_old_settings_go_to_the_connection_and_are_reported(self):
		self.used_site()
		frappe.db.delete("Custom DocPerm", {"parent": ["in", (SETTINGS, CONNECTION)]})
		self.row(
			"Custom DocPerm",
			"invented-perm",
			parent=SETTINGS,
			role="Accounts User",
			permlevel=0,
			read=1,
			write=1,
		)
		self.migrate()
		found = frappe.get_all(
			"Custom DocPerm",
			filters={"parent": ["in", (SETTINGS, CONNECTION)]},
			fields=["parent", "role", "read", "write", "delete"],
		)
		self.assertEqual([tuple(row.values()) for row in found], [(CONNECTION, "Accounts User", 1, 1, 0)])
		self.assertIn("Role Permissions Manager", "".join(self.reports()))

	def test_timesheets_of_an_app_that_was_removed_are_taken_over_by_the_connection_made_since(self):
		frappe.db.set_single_value("Global Defaults", "default_company", self.company)
		self.timesheet("MIG-TS-1", "1000")
		install.after_install()
		self.assertIn(connections.COMMAND, "".join(self.reports()))
		doc = frappe.get_doc(
			{"doctype": CONNECTION, "company": self.company, "kimai_url": URL, "api_token": TOKEN}
		)
		doc.insert()
		self.assertRaises(frappe.ValidationError, doc.check_connection)
		self.migrate()
		self.assertEqual(frappe.db.get_value("Timesheet", "MIG-TS-1", COMPANY), self.company)
		self.assertEqual(doc.check_connection()["version"], "2.74.0")

	def test_an_install_on_a_site_that_never_had_the_app_reports_nothing(self):
		install.after_install()
		self.assertEqual(self.reports(), [])
		self.assertTrue(site_data.company())
