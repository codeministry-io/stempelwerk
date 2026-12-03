"""Customer, Project and Activity Type carry the check field "Sync to Kimai", which the list filters by, and the
settings choose per kind which records go to Kimai: none, only the ones released with that field, or all.

For customers every mode is run against the fake Kimai, as their run exists. The run of projects and activity types
is not built yet, so for those two kinds the note is what a mode decides here: a record without a note is never sent,
and their test against Kimai comes with their run. All data is invented."""

import frappe

from stempelwerk import install, settings_rules
from stempelwerk.kimai import site
from stempelwerk.sync import fields, run
from stempelwerk.tests.fake_kimai import SYNC_PERMISSIONS
from stempelwerk.tests.test_sync_switch import (
	ALL,
	CUSTOMERS,
	KINDS,
	OFF,
	RELEASED_ONLY,
	SETTINGS,
	SWITCHES,
	SyncSwitchCase,
)

FIELD = "stempelwerk_sync_to_kimai"
MAPPING = "Kimai Mapping"
MODES = (OFF, RELEASED_ONLY, ALL)


class SyncModeCase(SyncSwitchCase):
	def setUp(self):
		super().setUp()
		self.kimai.permissions |= SYNC_PERMISSIONS
		frappe.db.delete(MAPPING, {"kind": ["in", list(KINDS.values())]})
		self.addCleanup(frappe.cache.delete_value, run.LOCK)

	def released(self, doctype: str, name: str) -> str:
		"""A new record a person released for Kimai: the field ticked, then saved."""
		record = self.record(doctype, name)
		doc = frappe.get_doc(doctype, record)
		doc.set(FIELD, 1)
		doc.save(ignore_permissions=True)
		return record

	def noted(self, doctype: str) -> list[str]:
		return [note["record"] for note in self.notes(kind=KINDS[doctype])]

	def kimai_names(self) -> list[str]:
		return sorted(customer.name for customer in self.kimai.customers.values())


class SyncFieldTest(SyncModeCase):
	def test_each_of_the_three_doctypes_carries_the_check_field_sync_to_kimai(self):
		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				field = frappe.get_meta(doctype).get_field(FIELD)

				self.assertIsNotNone(field)
				self.assertEqual((field.fieldtype, field.label), ("Check", "Sync to Kimai"))
				self.assertTrue(field.description)
				self.assertFalse(field.read_only)
				self.assertFalse(field.hidden)

	def test_the_field_is_a_standard_filter_of_the_list(self):
		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				self.assertEqual(frappe.get_meta(doctype).get_field(FIELD).in_standard_filter, 1)

	def test_the_list_filters_by_the_field(self):
		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				released = self.released(doctype, f"Invented Released {doctype} In The List")
				other = self.record(doctype, f"Invented Unreleased {doctype} In The List")

				ticked = frappe.get_list(doctype, filters={FIELD: 1}, pluck="name")
				unticked = frappe.get_list(doctype, filters={FIELD: 0}, pluck="name")

				self.assertIn(released, ticked)
				self.assertNotIn(other, ticked)
				self.assertIn(other, unticked)
				self.assertNotIn(released, unticked)

	def test_a_record_is_not_released_until_a_person_ticks_the_field(self):
		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				name = self.record(doctype, f"Invented Fresh {doctype}")

				self.assertEqual(frappe.db.get_value(doctype, name, FIELD), 0)
				self.assertIn(frappe.get_meta(doctype).get_field(FIELD).default, (None, "", "0", 0))

	def test_a_copy_of_a_released_record_is_not_released(self):
		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				self.assertEqual(frappe.get_meta(doctype).get_field(FIELD).no_copy, 1)
		released = self.released("Customer", "Invented Released Customer To Copy Ltd")

		# As the desk duplicates a record; frappe.copy_doc carries every field over unless it is told to heed no_copy.
		copy = frappe.copy_doc(frappe.get_doc("Customer", released), ignore_no_copy=False)

		self.assertFalse(copy.get(FIELD))

	def test_the_fields_are_the_apps_and_registered_for_its_install_and_removal(self):
		self.assertEqual(fields.FIELD, FIELD)
		self.assertEqual(tuple(fields.FIELDS), tuple(SWITCHES))
		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				self.assertEqual(install.CUSTOM_FIELDS[doctype], fields.FIELDS[doctype])
				self.assertIn((doctype, FIELD), install.owned_fields())
				self.assertEqual(
					frappe.db.get_value("Custom Field", {"dt": doctype, "fieldname": FIELD}, "module"),
					install.MODULE,
				)

	def test_the_removal_of_the_app_finds_the_fields_on_the_site(self):
		"""Removing the app deletes every field of the registry it still finds (install.remove_fields). That the
		three fields are taken away and made anew is shown in test_sync_fields_site.py, with the commit Frappe makes
		after it looked at a table held back; here, where the test wrote settings and records before, they are only
		looked for."""
		remaining = install.remaining()

		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				self.assertIn(f"{doctype}-{FIELD}", remaining)


class SyncModeSettingsTest(SyncModeCase):
	def test_the_settings_offer_the_three_modes_per_kind_and_ship_with_none(self):
		meta = frappe.get_meta(SETTINGS)

		for fieldname in SWITCHES.values():
			with self.subTest(fieldname=fieldname):
				field = meta.get_field(fieldname)
				self.assertEqual(field.options.split("\n"), list(MODES))
				self.assertEqual(field.default, OFF)

	def test_the_descriptions_name_the_field_a_person_releases_a_record_with(self):
		meta = frappe.get_meta(SETTINGS)

		for fieldname in SWITCHES.values():
			with self.subTest(fieldname=fieldname):
				description = meta.get_field(fieldname).description
				self.assertIn("Sync to Kimai", description)
				self.assertNotIn("for now", description)
				self.assertNotIn("yet", description)

	def test_the_rules_decide_by_the_mode_and_the_release_of_the_record(self):
		for mode, unreleased, released in (
			(OFF, False, False),
			(RELEASED_ONLY, False, True),
			(ALL, True, True),
		):
			with self.subTest(mode=mode):
				self.assertIs(settings_rules.sync_notes(mode, 0), unreleased)
				self.assertIs(settings_rules.sync_notes(mode, 1), released)

	def test_the_site_answers_by_the_saved_mode_and_the_release_of_the_record(self):
		for doctype, fieldname in SWITCHES.items():
			for mode, unreleased, released in (
				(OFF, False, False),
				(RELEASED_ONLY, False, True),
				(ALL, True, True),
			):
				with self.subTest(doctype=doctype, mode=mode):
					self.switch(**{fieldname: mode})

					self.assertIs(site.syncs(doctype, 0), unreleased)
					self.assertIs(site.syncs(doctype, 1), released)


class SyncModeNoteTest(SyncModeCase):
	"""What a save notes, for each of the three kinds and each of the three modes."""

	def saved_in(self, doctype: str, mode: str) -> tuple[str, str]:
		frappe.db.delete("Kimai Sync Item")
		self.switch(**{SWITCHES[doctype]: mode})
		released = self.released(doctype, f"Invented Released {doctype} In Mode {mode}")
		unreleased = self.record(doctype, f"Invented Unreleased {doctype} In Mode {mode}")
		self.touch(doctype, unreleased)
		return released, unreleased

	def test_off_notes_no_record_released_or_not(self):
		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				self.saved_in(doctype, OFF)

				self.assertEqual(self.noted(doctype), [])
		self.assertEqual(self.kimai.requests, [])

	def test_released_only_notes_the_released_records_and_no_other(self):
		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				released, _ = self.saved_in(doctype, RELEASED_ONLY)

				self.assertEqual(self.noted(doctype), [released])
		self.assertEqual(self.kimai.requests, [])

	def test_all_notes_every_record(self):
		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				released, unreleased = self.saved_in(doctype, ALL)

				self.assertEqual(self.noted(doctype), sorted([released, unreleased]))
		self.assertEqual(self.kimai.requests, [])

	def test_the_mode_of_one_kind_says_nothing_about_another_kind(self):
		self.switch(**{CUSTOMERS: RELEASED_ONLY})

		for doctype in SWITCHES:
			self.released(doctype, f"Invented Released {doctype} While Only Customers Sync")

		self.assertEqual({note["kind"] for note in self.notes()}, {"Customer"})

	def test_ticking_the_field_of_a_record_saved_before_notes_it(self):
		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				self.switch(**{SWITCHES[doctype]: RELEASED_ONLY})
				name = self.record(doctype, f"Invented {doctype} Released Later")
				self.assertEqual(self.noted(doctype), [])

				doc = frappe.get_doc(doctype, name)
				doc.set(FIELD, 1)
				doc.save(ignore_permissions=True)

				self.assertEqual(self.noted(doctype), [name])


class SyncModeCustomerRunTest(SyncModeCase):
	"""Each mode against the fake Kimai, for the kind whose run exists."""

	def customers_in(self, mode: str) -> tuple[str, str]:
		self.switch(**{CUSTOMERS: mode})
		released = self.released("Customer", f"Invented Released Customer Sent In Mode {mode} Ltd")
		unreleased = self.record("Customer", f"Invented Unreleased Customer Sent In Mode {mode} Ltd")
		return released, unreleased

	def test_off_sends_no_customer_to_kimai(self):
		self.customers_in(OFF)

		result = run.run()

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.kimai_names(), [])
		self.assertEqual(result.created, 0)

	def test_released_only_sends_the_released_customer_and_no_other(self):
		released, _ = self.customers_in(RELEASED_ONLY)

		result = run.run()

		self.assertEqual(self.kimai_names(), [released])
		self.assertEqual(frappe.get_all(MAPPING, filters={"kind": "Customer"}, pluck="target"), [released])
		self.assertEqual(result.created, 1)

	def test_all_sends_every_customer(self):
		released, unreleased = self.customers_in(ALL)

		result = run.run()

		self.assertEqual(self.kimai_names(), sorted([released, unreleased]))
		self.assertEqual(result.created, 2)

	def test_a_release_taken_back_since_the_note_sends_nothing(self):
		"""The run asks the mode and the field again: both can change between the note and the run."""
		released, _ = self.customers_in(RELEASED_ONLY)
		# Written past the save, as a change that left no note of its own.
		frappe.db.set_value("Customer", released, FIELD, 0, update_modified=False)

		result = run.run()

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.kimai_names(), [])
		# Nothing is left to send, so the note goes; the save that releases the record again notes it anew.
		self.assertEqual(self.noted("Customer"), [])
		self.assertEqual((result.created, result.failed), (0, 0))

	def test_a_mode_narrowed_since_the_note_sends_only_what_the_new_mode_lets_through(self):
		released, unreleased = self.customers_in(ALL)
		self.assertEqual(self.noted("Customer"), sorted([released, unreleased]))
		self.switch(**{CUSTOMERS: RELEASED_ONLY})

		run.run()

		# The note of the record that no longer goes is taken away: no run could work it off.
		self.assertEqual(self.kimai_names(), [released])
		self.assertEqual(self.noted("Customer"), [])

	def test_a_mode_switched_off_since_the_note_sends_nothing(self):
		released, unreleased = self.customers_in(ALL)
		self.switch(**{CUSTOMERS: OFF})

		run.run()

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.noted("Customer"), sorted([released, unreleased]))

	def test_a_record_whose_note_went_while_it_was_not_released_is_sent_by_its_next_save_in_the_mode_all(
		self,
	):
		_, unreleased = self.customers_in(ALL)
		self.switch(**{CUSTOMERS: RELEASED_ONLY})
		run.run()
		self.assertEqual(self.noted("Customer"), [])
		self.switch(**{CUSTOMERS: ALL})

		# Changing the mode notes no record; the next save of the record does.
		run.run()
		self.assertNotIn(unreleased, self.kimai_names())
		self.touch("Customer", unreleased)
		run.run()

		self.assertIn(unreleased, self.kimai_names())
		self.assertEqual(self.noted("Customer"), [])
