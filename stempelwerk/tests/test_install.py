"""Installing, migrating and removing the app on a site: the app and its hooks are in place, it brings no role of
its own, a second install or migrate changes nothing, and removing takes away everything the app added to stock
DocTypes.

What is left after `bench uninstall-app` can only be seen once the app is gone from the site, outside this test
run; stempelwerk/tests/ci.py checks that site."""

from contextlib import contextmanager
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from stempelwerk import install

HOOKS = ("after_install", "after_migrate", "after_uninstall")

# The app adds nothing to stock DocTypes yet, so the tests register a field of their own for the length of one test
# to give the hooks something to create and remove. Timesheet is the DocType the app is going to extend.
PROBE_DOCTYPE = "Timesheet"
PROBE = {
	"fieldname": f"{install.PREFIX}install_probe",
	"label": "Install Probe",
	"fieldtype": "Data",
	"insert_after": "note",
	"read_only": 1,
}
PROBE_NAME = f"{PROBE_DOCTYPE}-{PROBE['fieldname']}"


def additions() -> dict[str, list[dict]]:
	"""Every Custom Field and Property Setter that belongs to the app by its module or by the prefix of its field
	name, with the time each was last changed, so that a write which changes no value still shows."""
	return {
		doctype: frappe.get_all(
			doctype,
			or_filters={"module": install.MODULE, fieldname: ["like", f"{install.PREFIX}%"]},
			fields=["*"],
			order_by="name",
		)
		for doctype, fieldname in (("Custom Field", "fieldname"), ("Property Setter", "field_name"))
	}


def probe_field():
	return frappe.db.get_value(
		"Custom Field",
		{"dt": PROBE_DOCTYPE, "fieldname": PROBE["fieldname"]},
		["name", "label", "module"],
		as_dict=True,
	)


class InstallTest(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()
		super().tearDown()

	@contextmanager
	def registered(self, **changes):
		"""The probe field, with these changes, as the only entry of the registry. Adding a custom field alters the
		table of its DocType, which commits on MariaDB, so the cleanup removes the field and its column by hand
		instead of trusting the rollback of the test."""
		self.addCleanup(self.remove_probe)
		with mock.patch.object(install, "CUSTOM_FIELDS", {PROBE_DOCTYPE: ({**PROBE, **changes},)}):
			yield

	def remove_probe(self):
		if frappe.db.exists("Custom Field", PROBE_NAME):
			frappe.delete_doc("Custom Field", PROBE_NAME, ignore_permissions=True, force=True)
		frappe.db.sql_ddl(f"alter table `tab{PROBE_DOCTYPE}` drop column if exists `{PROBE['fieldname']}`")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- undoes what the altered table already committed
		frappe.clear_cache(doctype=PROBE_DOCTYPE)

	def test_the_app_is_installed_with_its_module(self):
		self.assertIn(install.APP, frappe.get_installed_apps())
		self.assertEqual(frappe.db.get_value("Module Def", install.MODULE, "app_name"), install.APP)

	def test_the_hooks_of_the_app_call_the_install_module(self):
		for hook in HOOKS:
			with self.subTest(hook=hook):
				self.assertEqual(
					frappe.get_hooks(hook, app_name=install.APP), [f"stempelwerk.install.{hook}"]
				)
				self.assertIs(frappe.get_attr(f"stempelwerk.install.{hook}"), getattr(install, hook))

	def test_the_app_brings_no_role_of_its_own(self):
		"""The billing page is for the Accounts Manager and the Accounts User of ERPNext."""
		self.assertEqual(
			frappe.get_all("Role", filters={"name": ["like", f"%{install.APP}%"]}, pluck="name"), []
		)

	def test_every_registered_field_extends_a_stock_doctype_under_the_prefix_of_the_app(self):
		"""The prefix keeps the fields apart from those of other apps on the same DocType, and the module is set by
		the install module alone, so that removing the app also finds a field through its module."""
		for doctype, fields in install.CUSTOM_FIELDS.items():
			with self.subTest(doctype=doctype):
				self.assertTrue(frappe.db.exists("DocType", doctype))
				self.assertNotEqual(frappe.db.get_value("DocType", doctype, "module"), install.MODULE)
				for field in fields:
					self.assertTrue(field["fieldname"].startswith(install.PREFIX), field["fieldname"])
					self.assertNotIn("module", field)

	def test_the_installed_app_holds_every_registered_field_and_a_second_install_or_migrate_changes_nothing(
		self,
	):
		install.after_install()
		before = additions()
		self.assertEqual(
			install.remaining(), [f"{dt}-{fieldname}" for dt, fieldname in install.owned_fields()]
		)
		install.after_install()
		install.after_migrate()
		install.after_migrate()
		self.assertEqual(additions(), before)

	def test_a_registered_field_is_created_once_in_the_module_of_the_app_and_gone_after_removal(self):
		with self.registered():
			install.after_install()
			self.assertEqual(probe_field().module, install.MODULE)
			self.assertTrue(frappe.get_meta(PROBE_DOCTYPE).get_field(PROBE["fieldname"]))
			self.assertEqual(install.remaining(), [PROBE_NAME])
			before = additions()

			install.after_migrate()
			install.after_migrate()
			install.after_install()
			self.assertEqual(additions(), before)

			install.after_uninstall()
			self.assertEqual(install.remaining(), [])
			self.assertIsNone(probe_field())
			self.assertIsNone(frappe.get_meta(PROBE_DOCTYPE).get_field(PROBE["fieldname"]))

	def test_a_changed_definition_reaches_the_site_with_the_next_migrate(self):
		with self.registered():
			install.after_install()
		with self.registered(label="Install Probe Renamed"):
			install.after_migrate()
			self.assertEqual(probe_field().label, "Install Probe Renamed")
			self.assertEqual(install.remaining(), [PROBE_NAME])

	def test_removal_also_takes_a_registered_field_whose_module_was_cleared(self):
		"""Frappe deletes what links to the module of the app; a field moved out of it on the site, for example in
		Customize Form, is found by its name in the registry."""
		with self.registered():
			install.after_install()
			frappe.db.set_value("Custom Field", PROBE_NAME, "module", None)
			install.after_uninstall()
			self.assertIsNone(probe_field())

	def test_removal_on_a_site_without_the_fields_finds_nothing_to_do(self):
		with self.registered():
			self.assertEqual(install.remaining(), [])
			install.after_uninstall()
			self.assertEqual(install.remaining(), [])
