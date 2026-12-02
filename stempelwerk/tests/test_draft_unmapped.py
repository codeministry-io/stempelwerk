"""ISC-14 on a real site: a draft created from a period with unmapped entries carries none of them.

How the claim is read: a customer with an unmapped entry of its own is blocked and gets no draft at all, so no
unmapped entry of its own can reach a draft; the period meanwhile holds unmapped entries of others, one of a blocked
customer and one whose Kimai customer has no ERPNext customer yet, and an excluded entry of the customer drafted.
The draft of the ready customer carries only its ready entries, and the blocked customer is refused. All data is
invented."""

from datetime import datetime

import frappe

from stempelwerk.tests.draft_case import DraftCase
from stempelwerk.timesheet_fields import EXCLUSION_REASON, STATE


class TestDraftUnmapped(DraftCase):
	def add_entries(self):
		super().add_entries()
		unmapped_activity = self.kimai.add_activity("Invented Unmapped Workshop")
		lone_customer = self.kimai.add_customer("Invented Unmapped Customer Ltd")
		lone_project = self.kimai.add_project("Invented Unmapped Project", customer=lone_customer)
		self.b2 = self.entry(
			project=self.kimai_other_project, activity=unmapped_activity, begin=datetime(2026, 11, 6, 12, 0)
		)
		self.lone = self.entry(project=lone_project, begin=datetime(2026, 11, 9, 12, 0))
		self.a3 = self.entry(begin=datetime(2026, 11, 10, 12, 0), minutes=30)

	def setUp(self):
		super().setUp()
		frappe.db.set_value(
			"Timesheet", self.name_of(self.a3), {STATE: "Excluded", EXCLUSION_REASON: "Invented reason"}
		)

	def test_the_draft_carries_none_of_the_unmapped_or_excluded_entries(self):
		invoice = self.create()
		self.assertEqual(self.billed(invoice), sorted([self.name_of(self.a1), self.name_of(self.a2)]))
		left_out = {self.name_of(entry) for entry in (self.b2, self.lone, self.a3)}
		on_drafts = {name for created in self.new_invoices() for name in self.billed(created)}
		self.assertEqual(on_drafts & left_out, set())
		for entry in (self.b2, self.lone, self.a3):
			self.assertEqual(self.docstatus(entry), 0)

	def test_no_entry_on_a_new_draft_is_anything_but_ready(self):
		self.create()
		hits = [
			name
			for created in self.new_invoices()
			for name in self.billed(created)
			if frappe.db.get_value("Timesheet", name, STATE) != "Ready"
		]
		self.assertEqual(hits, [])

	def test_the_blocked_customer_gets_no_draft(self):
		self.assert_refused("blocked", customer=self.other_customer)
		self.assertEqual((self.docstatus(self.b1), self.docstatus(self.b2)), (0, 0))
