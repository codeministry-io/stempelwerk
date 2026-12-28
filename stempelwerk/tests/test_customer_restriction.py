"""ERPNext lets a customer be restricted to some companies ("Restrict to Companies"). Such a customer is none for the
connection of another company: its time stays unmapped and says why, it cannot be mapped or released there, and nothing
of it goes to that Kimai. All data is invented."""

from unittest.mock import patch

import frappe
from frappe.desk.search import search_link

from stempelwerk import api, company_restriction, search
from stempelwerk.patches.v0_4 import releases as patch_releases
from stempelwerk.settings_rules import SyncMode
from stempelwerk.sync import reconcile, rules, run
from stempelwerk.tests.release_case import RELEASE, ReleaseCase
from stempelwerk.timesheet_fields import MISSING_PART, STALE, STATE

REASON = "Customer of other Company"


class CustomerRestrictionTest(ReleaseCase):
	def restrict(self, customer: str, *sides):
		"""Restrict a customer to the companies of these sides, or lift the restriction when none is named."""
		doc = frappe.get_doc("Customer", customer)
		doc.restrict_to_companies = int(bool(sides))
		doc.set("allowed_companies", [{"company": side.company} for side in sides])
		doc.save()

	def restrict_unnoticed(self, customer: str, side):
		"""The same past every hook, as an import by a script does."""
		frappe.db.set_value("Customer", customer, "restrict_to_companies", 1)
		frappe.get_doc(
			{
				"doctype": "Company Restriction",
				"parent": customer,
				"parenttype": "Customer",
				"parentfield": "allowed_companies",
				"company": side.company,
			}
		).db_insert()

	def draft(self, entry_id: int) -> tuple:
		doc = self.timesheet(self.a, entry_id)
		return doc.get(STATE), doc.get(MISSING_PART), doc.customer

	def test_only_the_companies_named_may_use_a_restricted_customer(self):
		free, own, shared, foreign = (
			self.customer(f"Invented {name} Customer") for name in ("Free", "Own", "Shared", "Foreign")
		)
		self.restrict(own, self.a)
		self.restrict(shared, self.a, self.b)
		self.restrict(foreign, self.b)
		names = [free, own, shared, foreign, None]
		self.assertEqual(company_restriction.elsewhere(self.a.company, names), {foreign})
		self.assertEqual(company_restriction.elsewhere(self.b.company, names), {own})
		self.assertEqual(company_restriction.elsewhere(self.a.company, []), set())

	def test_an_erpnext_that_knows_no_restriction_restricts_nothing(self):
		self.restrict(self.a.customer, self.b)
		with patch.object(frappe.get_meta("Customer"), "has_field", return_value=False):
			self.assertEqual(company_restriction.elsewhere(self.a.company, [self.a.customer]), set())

	def test_time_of_a_customer_restricted_to_another_company_is_kept_unmapped_with_its_reason(self):
		self.restrict_unnoticed(self.a.customer, self.b)
		self.a.entry(id=100)
		result = self.fetch(self.a)[0]
		self.assertEqual(result.counters.refused, 0)
		self.assertEqual(self.draft(100), ("Unmapped", REASON, None))

	def test_a_restriction_reaches_the_open_drafts_at_once_and_so_does_its_end(self):
		self.a.entry(id=100)
		self.fetch(self.a)
		self.assertEqual(self.draft(100), ("Mapped", "", self.a.customer))
		self.restrict(self.a.customer, self.b)
		self.assertEqual(self.draft(100), ("Unmapped", REASON, None))
		self.restrict(self.a.customer, self.a)
		self.assertEqual(self.draft(100), ("Mapped", "", self.a.customer))

	def test_a_timesheet_submitted_before_the_restriction_stays_as_it_is(self):
		# Without the mark the entry stays open in Kimai, so the second fetch reads it again.
		self.change(self.a, mark_after_import=0)
		self.a.entry(id=100)
		self.fetch(self.a)
		self.timesheet(self.a, 100).submit()
		self.restrict(self.a.customer, self.b)
		result = self.fetch(self.a)[0]
		doc = self.timesheet(self.a, 100)
		self.assertEqual(
			(doc.customer, doc.get(STATE), doc.get(STALE) or None), (self.a.customer, "Mapped", None)
		)
		self.assertEqual((result.counters.refused, result.counters.unchanged), (0, 1))

	def test_a_mapping_to_a_customer_of_other_companies_is_refused(self):
		self.restrict(self.b.customer, self.b)
		with self.assertRaisesRegex(frappe.ValidationError, "restricted to other companies"):
			self.map(self.a, "Customer", 70, self.b.customer)

	def test_a_release_is_refused_for_that_record_alone(self):
		free, foreign = self.customer("Invented Free Customer"), self.customer("Invented Foreign Customer")
		self.restrict(foreign, self.b)
		answer = self.release(self.a, "Customer", foreign, free)
		self.assertEqual(self.states(answer), {foreign: "restricted", free: "released"})
		self.assertEqual(
			(self.released("Customer", foreign), self.released("Customer", free)), ([], [self.a.company])
		)

	def test_a_restriction_takes_the_release_back_and_the_next_run_hides_the_customer(self):
		name = self.customer("Invented Customer That Moves")
		self.release(self.a, "Customer", name)
		self.release(self.b, "Customer", name)
		self.sync()
		self.restrict(name, self.b)
		self.assertEqual(self.released("Customer", name), [self.b.company])
		self.sync()
		shown = {
			side.company: [one.visible for one in side.kimai.customers.values() if one.name == name]
			for side in self.sides
		}
		self.assertEqual(shown, {self.a.company: [False], self.b.company: [True]})
		# The end of the restriction releases nothing: that is for a person.
		self.restrict(name)
		self.assertEqual(self.released("Customer", name), [self.b.company])

	def test_a_save_that_leaves_the_companies_as_they_are_takes_nothing_back(self):
		name = self.customer("Invented Customer Saved Again")
		self.restrict(name, self.a)
		self.release(self.a, "Customer", name)
		self.restrict(name, self.a)
		self.assertEqual(self.released("Customer", name), [self.a.company])

	def test_a_release_left_over_sends_nothing(self):
		name = self.customer("Invented Customer Restricted By A Script")
		self.release(self.a, "Customer", name)
		self.restrict_unnoticed(name, self.b)
		self.assertTrue(frappe.db.exists(RELEASE, {"company": self.a.company, "reference_name": name}))
		run.run(self.a.company)
		self.assertNotIn(name, self.names(self.a, "customers"))
		self.assertEqual(self.writes(self.a), [])

	def test_the_reconciliation_leaves_the_customer_out(self):
		name = self.customer("Invented Customer Not Planned")
		self.release(self.a, "Customer", name)
		self.a.kimai.add_customer(name, id=71)
		self.assertIn(name, str(api.sync_plan(company=self.a.company)))
		self.restrict_unnoticed(name, self.b)
		records = {
			one.record: one for one in reconcile._records(self.a.company, rules.Kind.CUSTOMER, "Customer")
		}
		self.assertFalse(records[name].released)

	def test_the_record_says_for_which_connections_it_cannot_be_released(self):
		name = self.customer("Invented Customer With One Company")
		self.restrict(name, self.b)
		self.assertEqual(
			api.releases(record_type="Customer", records=[name])["records"][0]["unavailable"],
			[self.a.company],
		)
		self.assertEqual(
			api.releases(record_type="Activity Type", records=[self.a.activity_type])["records"][0][
				"unavailable"
			],
			[],
		)

	def test_the_choice_of_a_target_offers_only_what_the_company_may_use(self):
		self.restrict(self.b.customer, self.b)

		def offered(doctype, txt):
			return {
				row[0] for row in search.targets(doctype, txt, "name", 0, 20, {"company": self.a.company})
			}

		self.assertEqual(offered("Customer", "Two Test Customer"), {self.a.customer})
		self.assertEqual(offered("Employee", "Two Test Person"), {self.a.employee})
		self.assertEqual(offered("Project", "Two Test Project"), {self.a.project})
		self.assertLessEqual(
			{self.a.activity_type, self.b.activity_type}, offered("Activity Type", "Two Test")
		)

	def test_the_link_field_of_the_page_searches_that_way(self):
		self.restrict(self.b.customer, self.b)
		rows = search_link(
			"Customer",
			"Two Test Customer",
			query="stempelwerk.search.targets",
			filters=frappe.as_json({"company": self.a.company}),
		)
		self.assertEqual([row["value"] for row in rows], [self.a.customer])

	def test_the_choice_of_a_target_is_open_to_no_other_doctype_company_or_user(self):
		for doctype, filters, error in (
			("User", {"company": self.a.company}, frappe.ValidationError),
			("Customer", {"company": "Invented Company Without A Connection"}, frappe.PermissionError),
			("Customer", {}, frappe.ValidationError),
		):
			with self.subTest(doctype=doctype, filters=filters), self.assertRaises(error):
				search.targets(doctype, "", "name", 0, 20, filters)
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			search.targets("Customer", "", "name", 0, 20, {"company": self.a.company})

	def test_the_migration_releases_no_customer_of_other_companies(self):
		name = self.customer("Invented Customer Of The Migration")
		self.map(self.a, "Customer", 72, name)
		frappe.db.set_value(
			"Kimai Mapping", {"company": self.a.company, "target": name}, "sent_fingerprint", "invented"
		)
		self.restrict_unnoticed(name, self.b)
		written = patch_releases.write(
			self.a.company, dict.fromkeys(("Customer", "Project", "Activity Type"), SyncMode.ALL)
		)
		self.assertEqual(self.released("Customer", name), [])
		self.assertEqual((written.restricted_customers, written.still_shown), (1, 0))
