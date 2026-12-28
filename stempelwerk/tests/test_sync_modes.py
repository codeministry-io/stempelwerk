"""A record of the master data goes to the Kimai of a company when its kind is switched on in the connection and the
record itself is released for this very connection (Stempelwerk Release). There is no way to send every record of a
kind: switching a kind on releases nothing, and a new or copied record has no release.

All data is invented."""

import frappe

from stempelwerk.sync import run
from stempelwerk.tests.fake_kimai import SYNC_PERMISSIONS
from stempelwerk.tests.test_sync_switch import (
	CONNECTION,
	CUSTOMERS,
	KINDS,
	OFF,
	RELEASE,
	RELEASED,
	RELEASED_ONLY,
	SWITCHES,
	SyncSwitchCase,
)

MAPPING = "Kimai Mapping"


class SyncKindCase(SyncSwitchCase):
	def setUp(self):
		super().setUp()
		self.kimai.permissions |= SYNC_PERMISSIONS
		frappe.db.delete(MAPPING, {"kind": ["in", list(KINDS.values())]})

	def released(self, doctype: str, name: str) -> str:
		"""A new record a person released for the connection and saved."""
		record = self.record(doctype, name)
		doc = frappe.get_doc(doctype, record)
		doc.set(RELEASED, 1)
		doc.save(ignore_permissions=True)
		return record

	def noted(self, doctype: str) -> list[str]:
		return [note["record"] for note in self.notes(kind=KINDS[doctype])]

	def kimai_names(self) -> list[str]:
		return sorted(customer.name for customer in self.kimai.customers.values())


class KindNotesTest(SyncKindCase):
	def test_no_kind_offers_to_send_every_record(self):
		meta = frappe.get_meta(CONNECTION)

		self.assertEqual({meta.get_field(field).fieldtype for field in SWITCHES.values()}, {"Check"})

	def test_off_notes_neither_a_released_nor_an_unreleased_record(self):
		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				self.switch(**{SWITCHES[doctype]: OFF})
				self.released(doctype, f"Invented Released {doctype} Kind Off")
				self.record(doctype, f"Invented Unreleased {doctype} Kind Off")

				self.assertEqual(self.noted(doctype), [])

	def test_on_notes_the_released_record_and_no_other(self):
		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				self.switch(**{SWITCHES[doctype]: RELEASED_ONLY})
				released = self.released(doctype, f"Invented Released {doctype} Kind On")
				self.touch(doctype, self.record(doctype, f"Invented Unreleased {doctype} Kind On"))

				self.assertEqual(self.noted(doctype), [released])

	def test_the_switch_of_one_kind_says_nothing_about_another_kind(self):
		self.switch(**{CUSTOMERS: RELEASED_ONLY})

		for doctype in SWITCHES:
			self.released(doctype, f"Invented Released {doctype} While Only Customers Sync")

		self.assertEqual({note["kind"] for note in self.notes()}, {"Customer"})

	def test_a_copied_record_has_no_release_of_its_own(self):
		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				self.switch(**{SWITCHES[doctype]: RELEASED_ONLY})
				original = self.released(doctype, f"Invented {doctype} To Copy")
				copied = frappe.copy_doc(frappe.get_doc(doctype, original))
				copied.set(
					{"Activity Type": "activity_type", "Customer": "customer_name"}.get(
						doctype, "project_name"
					),
					f"Invented {doctype} Copied",
				)
				copied.set(RELEASED, None)
				copied.insert(ignore_permissions=True, ignore_mandatory=True)

				self.assertFalse(frappe.db.exists(RELEASE, {"reference_name": copied.name}))
				self.assertEqual(self.noted(doctype), [original])


class KindRunTest(SyncKindCase):
	def customers(self, label: str) -> tuple[str, str]:
		self.switch(**{CUSTOMERS: RELEASED_ONLY})
		released = self.released("Customer", f"Invented Released Customer {label} Ltd")
		unreleased = self.record("Customer", f"Invented Unreleased Customer {label} Ltd")
		return released, unreleased

	def test_the_released_customer_is_sent_and_no_other(self):
		released, _ = self.customers("Sent")

		result = run.run(self.company)

		self.assertEqual(self.kimai_names(), [released])
		self.assertEqual(frappe.get_all(MAPPING, filters={"kind": "Customer"}, pluck="target"), [released])
		self.assertEqual(result.created, 1)

	def test_a_release_taken_back_since_the_note_sends_nothing(self):
		"""The run asks the switch and the release again: both can change between the note and the run."""
		released, _ = self.customers("Taken Back")
		self.take_release("Customer", released)

		result = run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.noted("Customer"), [])
		self.assertEqual((result.created, result.failed), (0, 0))

	def test_a_kind_switched_off_since_the_note_sends_nothing_and_goes_on_once_it_is_on(self):
		released, unreleased = self.customers("Off Meanwhile")
		self.switch(**{CUSTOMERS: OFF})

		run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.noted("Customer"), [released])

		self.switch(**{CUSTOMERS: RELEASED_ONLY})
		run.run(self.company)

		# Switching the kind on releases nothing: the other customer still stays out of Kimai.
		self.touch("Customer", unreleased)
		run.run(self.company)
		self.assertEqual(self.kimai_names(), [released])
