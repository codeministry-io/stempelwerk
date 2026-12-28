"""Without a release of its own for a connection a record is never created, changed, hidden or mapped in the Kimai of
that connection: not by a save, not by a run, not by the reconciliation, and not along with another record."""

import frappe

from stempelwerk.sync import reconcile
from stempelwerk.tests import site_data
from stempelwerk.tests.release_case import ReleaseCase

MAPPING = "Kimai Mapping"


class ReleaseStrictTest(ReleaseCase):
	def mappings(self) -> int:
		return frappe.db.count(MAPPING)

	def records(self) -> dict[str, str]:
		customer = self.customer("Invented Unreleased Customer")
		return {
			"Customer": customer,
			"Project": self.project("Invented Unreleased Project", customer, self.a),
			"Activity Type": site_data.activity_type("Invented Unreleased Activity"),
		}

	def test_a_save_a_run_and_the_reconciliation_write_nothing_without_a_release(self):
		before = self.mappings()
		for doctype, name in self.records().items():
			frappe.get_doc(doctype, name).save()
		self.sync()
		for side in self.sides:
			plan = reconcile.plan(side.company)
			self.assertEqual([(kind.map, kind.create) for kind in plan.kinds], [((), ())] * 3)
			reconcile.carry_out(side.company)
			self.assertEqual(self.writes(side), [])
		self.assertEqual(self.mappings(), before)

	def test_a_namesake_in_kimai_is_not_mapped_without_a_release(self):
		records = self.records()
		self.a.kimai.add_customer(records["Customer"])
		self.a.kimai.add_activity(records["Activity Type"])
		before = self.mappings()
		self.sync()
		reconcile.carry_out(self.a.company)
		self.assertEqual((self.mappings(), self.writes(self.a)), (before, []))

	def test_a_released_project_takes_its_customer_along_on_no_way(self):
		records = self.records()
		self.release(self.a, "Project", records["Project"])
		frappe.get_doc("Project", records["Project"]).save()
		self.sync()
		reconcile.carry_out(self.a.company)
		self.assertEqual(self.writes(self.a), [])
		self.assertEqual(self.released("Customer", records["Customer"]), [])

	def test_the_release_for_one_connection_is_none_for_the_other(self):
		records = self.records()
		self.release(self.a, "Customer", records["Customer"])
		self.sync()
		reconcile.carry_out(self.b.company)
		self.assertTrue(self.writes(self.a))
		self.assertEqual(self.writes(self.b), [])

	def test_a_mapped_record_that_was_never_released_is_neither_changed_nor_hidden(self):
		"""The mappings of the two sides were made by hand; nothing says that their records go to Kimai."""
		for doctype, name in (("Customer", self.a.customer), ("Project", self.a.project)):
			doc = frappe.get_doc(doctype, name)
			doc.set({"Customer": "customer_name", "Project": "project_name"}[doctype], f"{name} Renamed")
			doc.save()
		self.sync()
		self.assertEqual(self.writes(self.a), [])

	def test_the_connection_offers_no_mode_that_sends_everything(self):
		meta = frappe.get_meta("Kimai Connection")
		for field in ("sync_customers", "sync_projects", "sync_activity_types"):
			self.assertEqual(
				(meta.get_field(field).fieldtype, meta.get_field(field).options), ("Check", None)
			)
