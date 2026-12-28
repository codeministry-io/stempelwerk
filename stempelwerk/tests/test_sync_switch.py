"""The switches of the section "Master data sync" of a Kimai Connection: one per kind of master data, Customer,
Project and Activity Type, each shipped switched off. With a kind switched off the app writes nothing of that kind to
Kimai: saving, renaming and deleting a record sends no request and leaves no note for a later run. With a kind
switched on, saving a record of it leaves exactly one note, a Kimai Sync Item, and still sends nothing: Kimai is never
called inside a save. The fake Kimai keeps every request it receives, and there is none. All data is invented."""

from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from stempelwerk import install, settings_rules
from stempelwerk.kimai import site
from stempelwerk.mapping.rules import document_name
from stempelwerk.sync import hooks as sync_hooks
from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import BASE_URL, TOKEN, FakeKimai

CONNECTION = "Kimai Connection"
RELEASE = "Stempelwerk Release"
NOTE = "Kimai Sync Item"
CUSTOMERS = "sync_customers"
PROJECTS = "sync_projects"
ACTIVITY_TYPES = "sync_activity_types"
# The switch of each kind of master data, by the DocType of ERPNext, and the kind its note carries.
SWITCHES = {"Customer": CUSTOMERS, "Project": PROJECTS, "Activity Type": ACTIVITY_TYPES}
KINDS = {"Customer": "Customer", "Project": "Project", "Activity Type": "Activity"}
# How a test sets a kind: off, on, or on with every record made from then on released as it is created.
# Set on a document before it is saved, this releases it for the connection of the test company (1) or takes the
# release back (0) in the same moment; it is no field of the DocType.
RELEASED = "stempelwerk_test_released"
OFF, RELEASED_ONLY, ALL = 0, 1, "released when created"
READER = "stempelwerk-sync-reader@example.com"


class SyncSwitchCase(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.kimai = FakeKimai(token=TOKEN)
		hook = patch.object(site, "transport", self.kimai.transport())
		hook.start()
		self.addCleanup(hook.stop)
		self.company = site_data.company()
		frappe.db.delete(NOTE)
		frappe.db.delete(RELEASE)
		self.releasing: set[str] = set()
		saved = sync_hooks.on_update

		def on_update(doc, method=None):
			if doc.doctype in self.releasing and doc.flags.in_insert:
				self.give_release(doc.doctype, doc.name)
			if doc.get(RELEASED) is not None:
				(self.give_release if doc.get(RELEASED) else self.take_release)(doc.doctype, doc.name)
			saved(doc, method)

		hook = patch.object(sync_hooks, "on_update", on_update)
		hook.start()
		self.addCleanup(hook.stop)
		self.switch()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		super().tearDown()

	def switch(self, **modes) -> None:
		"""Save the connection of the test company as the form does, with every kind off unless named."""
		for doctype, field in SWITCHES.items():
			self.assertIn(modes.get(field, OFF), (OFF, RELEASED_ONLY, ALL), doctype)
		self.releasing = {doctype for doctype, field in SWITCHES.items() if modes.get(field) == ALL}
		doc = (
			frappe.get_doc(CONNECTION, self.company)
			if frappe.db.exists(CONNECTION, self.company)
			else frappe.new_doc(CONNECTION, company=self.company)
		)
		doc.update(
			{
				"enabled": 0,
				"kimai_url": BASE_URL,
				"api_token": TOKEN,
				"fetch_interval": "Hourly",
				**dict.fromkeys(SWITCHES.values(), OFF),
				**{
					field: int(bool(value)) if field in SWITCHES.values() else value
					for field, value in modes.items()
				},
			}
		)
		doc.save(ignore_permissions=True)

	def mapping_name(self, kind: str, kimai_id: int) -> str:
		return document_name(site.connection(self.company).connection_id, kind, kimai_id)

	def scheduled(self) -> None:
		"""The cron entry and, behind it, the jobs it handed to the queue, as a worker takes them."""
		jobs, committed = [], []
		with (
			patch.object(frappe, "enqueue", lambda method, **options: jobs.append((method, options))),
			patch.object(frappe.db, "after_commit", SimpleNamespace(add=committed.append)),
		):
			run.scheduled()
			for callback in committed:
				callback()
		for method, options in jobs:
			self.assertEqual(method, run.JOB_METHOD)
			run.job(options["company"])

	def committed(self) -> None:
		"""What the test has set up so far is committed as far as the app can tell: a rollback of the app ends here
		and leaves it. Nothing is committed; the rollback after the test takes it back."""
		frappe.db.savepoint("set_up")
		whole = frappe.db.rollback

		def rollback(*, save_point=None, chain=False):
			whole(save_point=save_point or "set_up")

		hook = patch.object(frappe.db, "rollback", rollback)
		hook.start()
		self.addCleanup(hook.stop)

	def give_release(self, doctype: str, name: str, company: str | None = None) -> None:
		"""The release of a record for a connection, without the note the release of the desk leaves with it."""
		company = company or self.company
		if not site.released(company, doctype, name):
			with patch.object(sync_hooks, "note_for"):
				frappe.get_doc(
					{
						"doctype": RELEASE,
						"company": company,
						"reference_doctype": doctype,
						"reference_name": name,
					}
				).insert(ignore_permissions=True)

	def take_release(self, doctype: str, name: str, company: str | None = None) -> None:
		frappe.db.delete(
			RELEASE,
			{"company": company or self.company, "reference_doctype": doctype, "reference_name": name},
		)

	def record(self, doctype: str, name: str) -> str:
		"""A new record of a kind of master data, inserted as a person saves it in the desk."""
		match doctype:
			case "Customer":
				return site_data.customer(name)
			case "Project":
				return site_data.project(name)
			case _:
				return site_data.activity_type(name)

	def touch(self, doctype: str, name: str) -> None:
		"""Save the record once more, as a person does in the desk."""
		frappe.get_doc(doctype, name).save(ignore_permissions=True)

	def notes(self, **filters) -> list[dict]:
		return frappe.get_all(
			NOTE,
			filters=filters,
			fields=["kind", "record", "kimai_id", "action", "state", "error_code", "sent_fingerprint"],
			order_by="kind asc, record asc",
		)


class SyncSwitchFormTest(SyncSwitchCase):
	def test_the_connection_holds_one_switch_per_kind_and_each_ships_switched_off(self):
		meta = frappe.get_meta(CONNECTION)
		self.assertEqual(
			[
				(field.fieldname, field.fieldtype, field.label, field.default)
				for field in meta.fields
				if field.fieldname in SWITCHES.values()
			],
			[
				(CUSTOMERS, "Check", "Sync released customers", "0"),
				(PROJECTS, "Check", "Sync released projects", "0"),
				(ACTIVITY_TYPES, "Check", "Sync released activity types", "0"),
			],
		)

	def test_the_rules_name_the_switch_of_each_kind(self):
		self.assertEqual(dict(settings_rules.SYNC_SWITCHES), SWITCHES)

	def test_a_company_without_a_connection_syncs_no_kind(self):
		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				self.assertIs(site.sync_on("Invented Company Without A Connection", doctype), False)

	def test_the_app_reads_each_switch_as_it_is_saved(self):
		for doctype, fieldname in SWITCHES.items():
			with self.subTest(doctype=doctype):
				self.switch(**{fieldname: RELEASED_ONLY})

				self.assertEqual(
					[site.sync_on(self.company, other) for other in SWITCHES],
					[other == doctype for other in SWITCHES],
				)

	def test_a_kind_cannot_be_switched_on_without_the_address_and_the_token(self):
		for missing in ("kimai_url", "api_token"):
			with self.subTest(missing=missing):
				doc = frappe.get_doc(CONNECTION, self.company)
				doc.update({missing: None, PROJECTS: 1})

				with self.assertRaises(frappe.ValidationError) as refused:
					doc.save(ignore_permissions=True)
				frappe.clear_messages()

				self.assertIn("before you switch the master data sync on", str(refused.exception))

	def test_only_a_doctype_with_a_switch_can_be_asked(self):
		with self.assertRaises(ValueError):
			site.sync_on(self.company, "Employee")


class SyncSwitchedOffTest(SyncSwitchCase):
	def test_with_every_kind_off_saving_changing_renaming_and_deleting_sends_nothing_to_kimai(self):
		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				name = self.record(doctype, f"Invented Switched Off {doctype}")
				self.touch(doctype, name)
				renamed = frappe.rename_doc(doctype, name, f"Invented Renamed {doctype}", force=True)
				frappe.delete_doc(doctype, renamed, ignore_permissions=True, force=True)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.notes(), [])

	def test_a_kind_switched_off_is_not_noted_while_another_kind_is_switched_on(self):
		for on in SWITCHES:
			with self.subTest(on=on):
				frappe.db.delete(NOTE)
				self.switch(**{SWITCHES[on]: ALL})

				for doctype in SWITCHES:
					self.touch(doctype, self.record(doctype, f"Invented {doctype} While {on} Is On"))

				self.assertEqual(self.kimai.requests, [])
				self.assertEqual({note["kind"] for note in self.notes()}, {KINDS[on]})

	def test_a_kind_switched_off_again_is_no_longer_noted(self):
		self.switch(**{CUSTOMERS: ALL})
		first = self.record("Customer", "Invented Customer Noted While On")
		self.switch()

		second = self.record("Customer", "Invented Customer Saved While Off")
		self.touch("Customer", first)

		self.assertEqual([note["record"] for note in self.notes()], [first])
		self.assertNotEqual(first, second)
		self.assertEqual(self.kimai.requests, [])

	def test_released_only_notes_no_record_that_is_not_released(self):
		self.switch(**dict.fromkeys(SWITCHES.values(), RELEASED_ONLY))

		for doctype in SWITCHES:
			name = self.record(doctype, f"Invented Unreleased {doctype}")
			self.assertIs(site.syncs(self.company, doctype, name), False)
			self.touch(doctype, name)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.notes(), [])


class SyncSwitchedOnTest(SyncSwitchCase):
	def test_saving_a_record_of_a_kind_switched_on_leaves_one_note_and_calls_kimai_never(self):
		self.switch(**dict.fromkeys(SWITCHES.values(), ALL))

		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				name = self.record(doctype, f"Invented Noted {doctype}")
				self.touch(doctype, name)
				self.touch(doctype, name)

				self.assertEqual(
					self.notes(kind=KINDS[doctype]),
					[
						{
							"kind": KINDS[doctype],
							"record": name,
							"kimai_id": 0,
							"action": "Upsert",
							"state": "Pending",
							"error_code": None,
							"sent_fingerprint": None,
						}
					],
				)
		self.assertEqual(self.kimai.requests, [])

	def test_a_note_never_holds_up_the_delete_of_its_record(self):
		self.switch(**{ACTIVITY_TYPES: ALL})
		name = self.record("Activity Type", "Invented Activity Type Deleted With A Note")
		self.assertEqual(len(self.notes()), 1)

		frappe.delete_doc("Activity Type", name, ignore_permissions=True)

		self.assertFalse(frappe.db.exists("Activity Type", name))
		self.assertEqual(self.kimai.requests, [])

	def test_the_hooks_of_the_three_doctypes_lead_to_the_module_of_the_sync(self):
		events = frappe.get_hooks("doc_events", app_name="stempelwerk")

		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				methods = [method for handlers in events[doctype].values() for method in handlers]
				self.assertIn("stempelwerk.sync.hooks.on_update", methods)
				self.assertEqual(
					{method.rpartition(".")[0] for method in methods}
					- {"stempelwerk.sync.hooks", "stempelwerk.sync.release"},
					set(),
				)


class SyncNoteTest(SyncSwitchCase):
	def test_the_note_is_a_doctype_of_the_module_that_the_removal_knows(self):
		meta = frappe.get_meta(NOTE)

		self.assertEqual(meta.module, install.MODULE)
		self.assertIn(NOTE, install.DOCTYPES)
		self.assertEqual(meta.get_field("kind").options, "Customer\nProject\nActivity")
		self.assertEqual(meta.get_field("action").options, "Upsert\nHide")
		self.assertEqual(meta.get_field("state").options, "Pending\nRefused")
		# A plain text and no link, so that a note never stands in the way of deleting or renaming its record.
		self.assertEqual(meta.get_field("record").fieldtype, "Data")
		# The company alone is a link: a user limited to one company by a User Permission sees no note of another.
		links = [
			(field.fieldname, field.options) for field in meta.fields if field.fieldtype.endswith("Link")
		]
		self.assertEqual(links, [("company", "Company")])

	def test_there_is_one_note_per_connection_kind_and_record(self):
		values = {
			"doctype": NOTE,
			"connection_id": "c1",
			"kind": "Project",
			"record": "Invented Project Noted Twice",
		}
		frappe.get_doc(values).insert(ignore_permissions=True)

		with self.assertRaises(frappe.DuplicateEntryError):
			frappe.get_doc(values).insert(ignore_permissions=True)

		frappe.get_doc({**values, "kind": "Customer"}).insert(ignore_permissions=True)
		frappe.get_doc({**values, "connection_id": "c2"}).insert(ignore_permissions=True)
		self.assertEqual(len(self.notes(record=values["record"])), 3)

	def test_only_the_system_manager_reads_the_notes_and_nobody_writes_them_by_hand(self):
		meta = frappe.get_meta(NOTE)

		self.assertEqual([permission.role for permission in meta.permissions], ["System Manager"])
		for permission in meta.permissions:
			self.assertEqual(permission.read, 1)
			for right in ("write", "create", "delete", "submit", "cancel", "amend", "import", "share"):
				self.assertFalse(permission.get(right), right)
		self.assertEqual(meta.in_create, 1)
		# A column break is layout and holds no value to write.
		self.assertEqual(
			[
				field.fieldname
				for field in meta.fields
				if not field.read_only and field.fieldtype not in frappe.model.no_value_fields
			],
			[],
		)

	def test_a_user_without_the_role_reads_no_note(self):
		if not frappe.db.exists("User", READER):
			frappe.get_doc(
				{"doctype": "User", "email": READER, "first_name": "Sync Reader", "send_welcome_email": 0}
			).insert(ignore_permissions=True)
		user = frappe.get_doc("User", READER)
		user.add_roles("Accounts Manager", "Projects Manager", "Sales Manager")
		self.switch(**{CUSTOMERS: ALL})
		self.record("Customer", "Invented Customer With A Private Note")

		frappe.set_user(READER)

		self.assertFalse(frappe.has_permission(NOTE, "read"))
		with self.assertRaises(frappe.PermissionError):
			frappe.get_list(NOTE)
		frappe.set_user("Administrator")
		self.assertTrue(frappe.has_permission(NOTE, "read"))
