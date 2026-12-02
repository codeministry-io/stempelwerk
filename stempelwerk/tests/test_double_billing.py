"""ISC-24 on a real site: an entry on a draft or on a submitted invoice goes onto no second draft, also when a
second request computed its preview before the first draft existed; a deleted draft frees its entries again. The
test itself submits an invoice where it needs one; the app never does. All data is invented."""

from unittest.mock import patch

import frappe

from stempelwerk.billing import site
from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import calendar_month
from stempelwerk.billing.rounding import RoundingRule
from stempelwerk.tests.draft_case import DraftCase


class TestDoubleBilling(DraftCase):
	def entries(self) -> list[str]:
		return sorted([self.name_of(self.a1), self.name_of(self.a2)])

	def assert_no_entry_on_two_invoices(self):
		line = frappe.qb.DocType("Sales Invoice Timesheet")
		invoice = frappe.qb.DocType("Sales Invoice")
		rows = (
			frappe.qb.from_(line)
			.join(invoice)
			.on(invoice.name == line.parent)
			.select(line.time_sheet, invoice.name)
			.where(line.parenttype == "Sales Invoice")
			.where(invoice.docstatus < 2)
			.where(line.time_sheet.isin(self.entries()))
			.run(as_dict=True)
		)
		per_timesheet = {}
		for row in rows:
			per_timesheet.setdefault(row["time_sheet"], set()).add(row["name"])
		self.assertEqual({name: len(found) for name, found in per_timesheet.items() if len(found) > 1}, {})

	def test_a_second_call_refuses_and_creates_nothing(self):
		first = self.create()
		self.assert_refused("nothing_billable")
		self.assert_refused("nothing_billable", grouping="entry", rule="none")
		self.assertEqual(self.new_invoices(), [first])
		self.assert_no_entry_on_two_invoices()

	def test_a_submitted_first_invoice_keeps_its_entries(self):
		first = self.create()
		frappe.get_doc("Sales Invoice", first).submit()
		self.assert_refused("nothing_billable")
		self.assertEqual(self.new_invoices(), [first])
		for name in self.entries():
			self.assertEqual(frappe.get_doc("Timesheet", name).time_logs[0].sales_invoice, first)
		self.assert_no_entry_on_two_invoices()

	def test_a_deleted_draft_frees_its_entries_again(self):
		first = self.create()
		frappe.delete_doc("Sales Invoice", first)
		# ERPNext leaves the Timesheets submitted; the reader sees them open again.
		self.assertEqual((self.docstatus(self.a1), self.docstatus(self.a2)), (1, 1))
		preview = self.preview()
		self.assertEqual(preview["status"], "ready")
		self.assertEqual(sorted(value["reference"] for value in preview["entries"]), self.entries())

		second = self.create()
		self.assertEqual(self.new_invoices(), [second])
		self.assertEqual(self.billed(second), self.entries())

	def test_a_preview_computed_before_the_first_draft_is_refused_after_locking(self):
		# Two people press the button at once: the second request computed its preview before the first draft was
		# written. The check after locking the Timesheets finds them on the first draft.
		stale = site.preview(self.customer, calendar_month(2026, 11), RoundingRule.FIFTEEN, Grouping.PROJECT)
		first = self.create()
		with patch.object(site, "preview", return_value=stale):
			self.assert_refused("already_billed")
		self.assertEqual(self.new_invoices(), [first])
		self.assert_no_entry_on_two_invoices()
