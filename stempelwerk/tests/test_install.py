"""Installing, migrating and removing the app on a site: the app and its hooks are in place, it brings no role of
its own, a second install or migrate changes nothing, the menu of the app is on the site, and removing takes away
everything the app added to stock DocTypes and every entry on the rail of the desk that leads to the app.

What is left after `bench uninstall-app` can only be seen once the app is gone from the site, outside this test
run; stempelwerk/tests/ci.py checks that site, and the site with the app before it.

after_uninstall commits, as bench uninstall-app needs. A test that let it commit would take the app's dock, its
Scheduled Job Type and whatever else the removal deletes off the shared test site for good: later tests would miss
them, and the check after the real removal would pass for them without proving anything. So every test here runs the
hook with its commit held back and lets the rollback restore the site, and after every test the site is checked for
everything an installed app has (ci.installed_kinds)."""

from contextlib import contextmanager
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.password import get_decrypted_password, set_encrypted_password

from stempelwerk import install
from stempelwerk.tests import ci, site_data

HOOKS = ("after_install", "after_migrate", "after_uninstall")

# The tests register a field of their own for the length of one test, so the hooks create, change and remove a field
# without touching the fields the app keeps on Timesheet (stempelwerk/timesheet_fields.py), which hold the Kimai ids
# of the site. Timesheet is the DocType the app extends.
PROBE_DOCTYPE = "Timesheet"
PROBE = {
	"fieldname": f"{install.PREFIX}install_probe",
	"label": "Install Probe",
	"fieldtype": "Data",
	"insert_after": "note",
	"read_only": 1,
}
PROBE_NAME = f"{PROBE_DOCTYPE}-{PROBE['fieldname']}"

# The fields of the app on Project.
HOURS = ("stempelwerk_hours_budget", "stempelwerk_hours_monthly")

# A stock DocType whose records of the kinds in install.TRACES the removal must leave alone.
CONTROL = "Note"
# What a bare record of each kind in install.TRACES needs besides the DocType it names, all invented.
TRACE_VALUES = {
	"Deleted Document": {"deleted_name": "invented", "data": "{}"},
	"Version": {"docname": "invented", "data": "{}"},
	"Comment": {"comment_type": "Comment", "reference_name": "invented", "content": "An invented remark."},
	"DocShare": {"share_name": "invented", "everyone": 1, "read": 1},
	"Property Setter": {
		"doctype_or_field": "DocField",
		"field_name": "invented_trace",
		"property": "hidden",
		"value": "1",
		"property_type": "Check",
	},
	"Custom Field": {"fieldname": "invented_trace", "label": "Invented Trace", "fieldtype": "Data"},
	"Custom DocPerm": {"role": "System Manager", "permlevel": 0, "read": 1},
}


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


def has_dock() -> bool:
	# Dock arrived during Frappe 16, so a site of an earlier minor version has none.
	return bool(frappe.db.exists("DocType", "Dock"))


def rows_to_the_sidebar() -> list[str]:
	"""The docks that hold an entry opening the sidebar of the app."""
	return frappe.get_all(
		"Dock Item",
		filters={"parenttype": "Dock", "link_type": "Sidebar", "link_to": install.SIDEBAR},
		pluck="parent",
		order_by="parent",
	)


class InstallTest(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		# Registered first, so it runs after the rollback and every other cleanup of the test: no test may leave the
		# site without something the installed app has.
		self.addCleanup(ci.assert_present, ci.installed_kinds())

	def uninstall(self):
		"""Run after_uninstall with its commit held back, so the rollback of the test gives the site back everything
		the hook deleted. The hook must still commit once, or bench uninstall-app would lose what it deleted."""
		with mock.patch.object(frappe.local.db, "commit") as held_back:
			install.after_uninstall()
		held_back.assert_called_once_with()

	def tearDown(self):
		frappe.db.rollback()
		super().tearDown()

	@contextmanager
	def registered(self, **changes):
		"""The probe field, with these changes, as the only entry of the registry. Adding a custom field alters the
		table of its DocType, which commits on MariaDB, so the cleanup removes the field and its column by hand
		instead of trusting the rollback of the test.

		With the probe alone in the registry, a migrate would take the fields the app keeps on Timesheet for fields
		it no longer registers and delete them. That step is held back here; its tests run it against the real
		registry."""
		self.addCleanup(self.remove_probe)
		with (
			mock.patch.object(install, "CUSTOM_FIELDS", {PROBE_DOCTYPE: ({**PROBE, **changes},)}),
			mock.patch.object(install, "remove_unregistered_fields"),
		):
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

	def test_the_page_is_on_the_site_for_the_roles_of_the_contract(self):
		"""Frappe imports the page from its file on install and migrate; the desk opens it for its roles alone."""
		from stempelwerk import api_contract

		page = frappe.get_doc("Page", install.PAGE)
		self.assertEqual((page.title, page.module, page.standard), ("Import overview", install.MODULE, "Yes"))
		self.assertEqual([row.role for row in page.roles], list(api_contract.PAGE_ROLES))
		workspace = frappe.get_doc("Workspace", install.WORKSPACE)
		# The sidebar leads to the same three; test_site_navigation.py asks who sees which.
		self.assertEqual(
			[(row.type, row.link_to) for row in workspace.shortcuts],
			[("Page", "stempelwerk-dashboard"), ("Page", install.PAGE), ("DocType", install.CONNECTION)],
		)
		self.assertEqual(sorted(row.role for row in workspace.roles), sorted(api_contract.PAGE_ROLES))
		sidebar = frappe.get_doc("Sidebar", install.SIDEBAR)
		self.assertIn(("Page", install.PAGE), [(item.link_type, item.link_to) for item in sidebar.items])

	def test_the_desk_gets_the_page_with_its_script_and_its_style(self):
		"""Frappe reads the script and the style from the files beside the document when the desk asks for the page
		(load_assets in frappe/core/doctype/page/page.py at v16.61.0)."""
		page = frappe.get_doc("Page", install.PAGE)
		page.load_assets()
		self.assertIn('frappe.pages["stempelwerk-import"].on_page_load', page.script)
		self.assertIn('.require("import.bundle.js")', page.script)
		self.assertIn("#page-stempelwerk-import", page.style)
		self.assertIn("--stempelwerk-brand", page.style)

	def test_the_dashboard_is_on_the_site_for_the_roles_of_the_contract_with_its_script_and_its_style(self):
		from stempelwerk import api_contract

		page = frappe.get_doc("Page", install.DASHBOARD_PAGE)
		self.assertEqual((page.title, page.module, page.standard), ("Dashboard", install.MODULE, "Yes"))
		self.assertEqual([row.role for row in page.roles], list(api_contract.PAGE_ROLES))
		page.load_assets()
		self.assertIn('frappe.pages["stempelwerk-dashboard"].on_page_load', page.script)
		self.assertIn('.require("dashboard.bundle.js")', page.script)
		self.assertIn("#page-stempelwerk-dashboard", page.style)
		for roles, permitted in (
			*(([role], True) for role in api_contract.PAGE_ROLES),
			(["Employee"], False),
		):
			with self.subTest(roles=roles), mock.patch.object(frappe, "get_roles", return_value=roles):
				self.assertIs(bool(page.is_permitted()), permitted)

	def test_a_user_opens_the_page_with_a_role_of_the_contract_and_not_without(self):
		"""The desk asks Page.is_permitted before it sends the page (frappe/desk/desk_page.py at v16.61.0)."""
		from stempelwerk import api_contract

		page = frappe.get_doc("Page", install.PAGE)
		for role in api_contract.PAGE_ROLES:
			with self.subTest(role=role), mock.patch.object(frappe, "get_roles", return_value=[role]):
				self.assertTrue(page.is_permitted())
		with mock.patch.object(frappe, "get_roles", return_value=["Employee"]):
			self.assertFalse(page.is_permitted())

	def test_the_app_brings_no_role_of_its_own(self):
		"""The workspace and the page are for roles of ERPNext (api_contract.PAGE_ROLES)."""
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

	def test_a_project_holds_a_budget_of_hours_after_its_expected_end(self):
		meta = frappe.get_meta("Project")
		names = [field.fieldname for field in meta.fields]
		at = names.index("expected_end_date") + 1
		self.assertEqual(names[at : at + 2], list(HOURS))
		self.assertEqual([meta.get_field(name).fieldtype for name in HOURS], ["Float", "Check"])

		project = frappe.get_doc("Project", site_data.project("Install Hours Project"))
		self.assertEqual([project.get(name) for name in HOURS], [0, 0])
		project.update({HOURS[0]: 12.75, HOURS[1]: 1}).save()
		self.assertEqual(frappe.db.get_value("Project", project.name, HOURS), (12.75, 1))
		project.set(HOURS[0], -1)
		self.assertRaises(frappe.NonNegativeError, project.save)

	def hours_on_the_project(self) -> list[str]:
		self.addCleanup(frappe.clear_cache, doctype="Project")
		frappe.clear_cache(doctype="Project")
		return [name for name in HOURS if frappe.get_meta("Project").get_field(name)]

	def test_a_migrate_adds_the_hours_to_a_project_of_an_older_version(self):
		"""Only the two fields are taken away here: making them again commits, and leaves the site as it was."""
		for name in HOURS:
			frappe.delete_doc("Custom Field", f"Project-{name}", force=True, ignore_missing=True)
		self.assertEqual(self.hours_on_the_project(), [])

		# As the migrate calls the hook (frappe/migrate.py at v16.68.0): without the flag Frappe also checks the
		# components on the form of a project against the built assets, which a test site need not have.
		with mock.patch.dict(frappe.flags, in_migrate=True):
			install.after_migrate()

		self.assertEqual(self.hours_on_the_project(), list(HOURS))

	def test_the_removal_takes_the_hours_off_the_project(self):
		self.assertEqual(self.hours_on_the_project(), list(HOURS))
		self.uninstall()
		self.assertEqual(self.hours_on_the_project(), [])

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

			self.uninstall()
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

	def test_a_migrate_removes_a_field_the_app_no_longer_registers_and_nothing_else(self):
		"""A field a former version registered is the app's by its module and its prefix. The next migrate deletes it
		with what Customize Form keeps about it, and leaves every registered field as it was."""
		from frappe.custom.doctype.property_setter.property_setter import make_property_setter

		before = additions()
		setter = {"doc_type": PROBE_DOCTYPE, "field_name": PROBE["fieldname"]}
		with self.registered():
			install.after_install()
			make_property_setter(PROBE_DOCTYPE, PROBE["fieldname"], "hidden", "1", "Check")
		self.assertEqual(probe_field().module, install.MODULE)
		self.assertTrue(frappe.db.exists("Property Setter", setter))

		install.after_migrate()

		self.assertIsNone(probe_field())
		self.assertFalse(frappe.db.exists("Property Setter", setter))
		self.assertIsNone(frappe.get_meta(PROBE_DOCTYPE).get_field(PROBE["fieldname"]))
		self.assertEqual(additions(), before)

	def test_a_migrate_leaves_a_field_under_the_prefix_that_is_not_of_the_module(self):
		"""Only the install module sets the module of a field; one an administrator made under the prefix, or moved
		out of the module, is not the app's to delete on a migrate."""
		with self.registered():
			install.after_install()
		frappe.db.set_value("Custom Field", PROBE_NAME, "module", None)

		install.after_migrate()

		self.assertIsNotNone(probe_field())

	def test_a_migrate_removes_a_standard_print_format_of_the_module_and_leaves_a_persons_own(self):
		"""The app ships no print format, and Frappe's migrate removes none whose file has gone, so one a former
		version shipped would stay on the site for good. The rows are written without their controller, which would
		export a standard print format to a file."""

		def print_format(name: str, standard: str) -> str:
			doc = frappe.get_doc(
				{
					"doctype": "Print Format",
					"doc_type": PROBE_DOCTYPE,
					"module": install.MODULE,
					"standard": standard,
					"print_format_type": "Jinja",
					"html": "<p>Invented</p>",
				}
			)
			doc.name = name
			doc.db_insert()
			return name

		shipped = print_format("Stempelwerk Invented Shipped Format", "Yes")
		own = print_format("Stempelwerk Invented Own Format", "No")

		install.after_migrate()

		self.assertFalse(frappe.db.exists("Print Format", shipped))
		self.assertTrue(frappe.db.exists("Print Format", own))

	def test_removal_also_takes_a_registered_field_whose_module_was_cleared(self):
		"""Frappe deletes what links to the module of the app; a field moved out of it on the site, for example in
		Customize Form, is found by its name in the registry."""
		with self.registered():
			install.after_install()
			frappe.db.set_value("Custom Field", PROBE_NAME, "module", None)
			self.uninstall()
			self.assertIsNone(probe_field())

	def test_the_menu_of_the_app_is_on_the_site_with_its_icon(self):
		"""Frappe imports the workspace and the sidebar from the module folder and the dock from the app folder."""
		self.assertEqual(
			frappe.get_hooks("app_include_icons", app_name=install.APP),
			["/assets/stempelwerk/icons/module-icons.svg"],
		)
		self.assertEqual(
			frappe.db.get_value("Workspace", "Stempelwerk", ["module", "icon", "public"], as_dict=True),
			{"module": install.MODULE, "icon": "stempelwerk", "public": 1},
		)
		self.assertEqual(
			frappe.db.get_value("Sidebar", install.SIDEBAR, ["module", "app", "header_icon"], as_dict=True),
			{"module": install.MODULE, "app": install.APP, "header_icon": "stempelwerk"},
		)
		if not has_dock():
			self.skipTest("this Frappe has no Dock")
		dock = frappe.get_doc("Dock", install.APP)
		self.assertEqual((dock.app, dock.standard, dock.mount_on), (install.APP, 1, "erpnext"))
		self.assertEqual(
			[(row.link_type, row.link_to, row.icon) for row in dock.items],
			[("Sidebar", install.SIDEBAR, "stempelwerk")],
		)

	def test_removal_takes_the_dock_of_the_app_and_every_entry_that_opens_its_sidebar(self):
		"""Frappe deletes the sidebar with the module but without its on_trash, and keeps every Dock, which names an
		app and no module: the app's own dock, and an entry a user put on the rail of another app."""
		if not has_dock():
			self.skipTest("this Frappe has no Dock")
		for layer in frappe.get_all(
			"Dock", filters={"app": "erpnext", "user": "Administrator"}, pluck="name"
		):
			frappe.delete_doc("Dock", layer, ignore_permissions=True, force=True)
		pinned = frappe.get_doc(
			{
				"doctype": "Dock",
				"app": "erpnext",
				"user": "Administrator",
				"standard": 0,
				"items": [
					{
						"link_type": "Sidebar",
						"link_to": install.SIDEBAR,
						"icon": "stempelwerk",
						"title": "Stempelwerk",
						"added": 1,
					}
				],
			}
		).insert(ignore_permissions=True)
		self.assertEqual(rows_to_the_sidebar(), sorted([install.APP, pinned.name]))

		self.uninstall()

		self.assertEqual(frappe.get_all("Dock", filters={"app": install.APP}, pluck="name"), [])
		self.assertEqual(rows_to_the_sidebar(), [])
		# The user's own layer of the other app is theirs; only the entry that led to the app is gone.
		self.assertTrue(frappe.db.exists("Dock", pinned.name))

	def test_removal_on_a_site_without_the_fields_finds_nothing_to_do(self):
		with self.registered():
			self.assertEqual(install.remaining(), [])
			self.uninstall()
			self.assertEqual(install.remaining(), [])

	def test_the_registries_of_the_app_name_what_the_site_holds(self):
		"""The removal finds the records about the app by these names after Frappe has deleted the DocTypes, so they
		must be every DocType of the module, and the fields of TRACES must exist."""
		module = frappe.get_all("DocType", filters={"module": install.MODULE}, fields=["name", "issingle"])
		self.assertEqual(sorted(doctype.name for doctype in module), sorted(install.DOCTYPES))
		self.assertEqual(
			sorted(doctype.name for doctype in module if doctype.issingle), sorted(install.SINGLES)
		)
		self.assertEqual(frappe.db.get_value("Workspace", install.WORKSPACE, "module"), install.MODULE)
		self.assertEqual(
			sorted(frappe.get_all("Page", filters={"module": install.MODULE}, pluck="name")),
			sorted((install.PAGE, install.DASHBOARD_PAGE, install.ABOUT_PAGE)),
		)
		for doctype, fieldname in install.TRACES:
			with self.subTest(doctype=doctype):
				self.assertTrue(frappe.db.has_column(doctype, fieldname))

	def trace(self, doctype: str, fieldname: str, named: str) -> str:
		"""A bare record of the DocType that names the given DocType, written as a row without its controller, so no
		custom field alters a table and nothing is committed."""
		doc = frappe.get_doc({"doctype": doctype, fieldname: named, **TRACE_VALUES[doctype]})
		doc.name = frappe.generate_hash(length=12)
		doc.db_insert()
		return doc.name

	def test_removal_takes_every_record_that_names_a_doctype_of_the_app(self):
		"""Frappe drops the tables and deletes the DocTypes of the app, but the records in install.TRACES name a
		DocType and no module, so bench uninstall-app leaves them (frappe/installer.py at v16.61.0). The same kind of
		record about a stock DocType stays."""
		# A bare custom field or property setter in the meta of a DocType would outlive the rollback in the cache.
		for doctype in (*install.DOCTYPES, CONTROL):
			self.addCleanup(frappe.clear_cache, doctype=doctype)
		made = {
			(doctype, named): self.trace(doctype, fieldname, named)
			for doctype, fieldname in install.TRACES
			for named in (*install.DOCTYPES, CONTROL)
		}
		self.uninstall()
		for (doctype, named), name in made.items():
			with self.subTest(doctype=doctype, named=named):
				self.assertEqual(bool(frappe.db.exists(doctype, name)), named == CONTROL)

	def test_removal_takes_the_encrypted_token_of_every_connection(self):
		"""Frappe deletes the passwords of a single DocType only, so the token of a connection would stay on the site."""
		names = ("Invented Company One", "Invented Company Two")
		for doctype in (install.CONNECTION, CONTROL):
			for name in names:
				set_encrypted_password(doctype, name, "invented-token-of-a-connection", "api_token")

		self.uninstall()

		held = {
			(doctype, name): get_decrypted_password(doctype, name, "api_token", raise_exception=False)
			for doctype in (install.CONNECTION, CONTROL)
			for name in names
		}
		self.assertEqual([held[install.CONNECTION, name] for name in names], [None, None])
		self.assertEqual([held[CONTROL, name] for name in names], ["invented-token-of-a-connection"] * 2)

	def test_removal_takes_the_property_setters_of_a_registered_field_that_frappe_deleted_first(self):
		"""Deleting a custom field as a document takes its Property Setters (on_trash in custom_field.py at
		v16.61.0), but bench uninstall-app deletes the fields of the module first and without their on_trash
		(_delete_linked_documents in frappe/installer.py at v16.61.0), so the hook finds the field gone and the
		Property Setter, which Customize Form saves without a module, still there."""
		from frappe.custom.doctype.property_setter.property_setter import make_property_setter

		setter = {"doc_type": PROBE_DOCTYPE, "field_name": PROBE["fieldname"]}
		with self.registered():
			install.after_install()
			make_property_setter(PROBE_DOCTYPE, PROBE["fieldname"], "hidden", "1", "Check")
			self.assertTrue(frappe.db.exists("Property Setter", setter))
			frappe.delete_doc("Custom Field", PROBE_NAME, ignore_on_trash=True, force=True)
			self.assertTrue(frappe.db.exists("Property Setter", setter))
			self.uninstall()
			self.assertFalse(frappe.db.exists("Property Setter", setter))

	def test_removal_takes_what_users_saved_for_the_views_of_the_app(self):
		"""Frappe keeps a user's settings per key in __UserSettings and in the cache, which it writes back to the
		table (frappe/model/utils/user_settings.py at v16.61.0); the list of a DocType saves under the DocType's name, a page under its own."""
		from frappe.model.utils.user_settings import (
			clear_user_settings_cache,
			sync_user_settings,
			update_user_settings,
		)

		for key in install.user_settings_keys():
			# The cache is outside the transaction the rollback undoes.
			self.addCleanup(clear_user_settings_cache, key)
		update_user_settings(install.MAPPING, {"invented": 1})
		update_user_settings(install.FETCH_LOG, {"invented": 1})
		update_user_settings(install.PAGE, {"invented": 1})
		update_user_settings(install.DASHBOARD_PAGE, {"invented": 1})
		sync_user_settings()
		saved = ci.found_user_settings()
		for key in (install.MAPPING, install.FETCH_LOG, install.PAGE, install.DASHBOARD_PAGE):
			with self.subTest(key=key):
				self.assertIn(f"table {key}::Administrator", saved)
				self.assertIn(f"cache {key}::Administrator", saved)

		self.uninstall()

		self.assertEqual(ci.found_user_settings(), [])
