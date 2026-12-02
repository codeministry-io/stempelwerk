"""ISC-29: when a person submits the invoice, its billed entries are marked exported in Kimai, with one read and
one toggle per entry, and nothing else is asked of Kimai."""

import frappe
from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

from stempelwerk.tests.export_case import ExportCase


class ExportSubmitTest(ExportCase):
	def test_submitting_the_invoice_marks_its_entries_exported_in_kimai(self):
		invoice = self.submitted()

		self.assertEqual(invoice.docstatus, 1)
		for entry_id in self.billed_entries:
			self.assertTrue(self.exported(entry_id))
			self.assertEqual((self.reads(entry_id), self.toggles(entry_id)), (1, 1))
			self.assertEqual(self.pending(entry_id), 0)
		self.assertEqual(len(self.entry_requests()), 4)
		# The entry of the other customer is on no invoice and stays open in Kimai.
		self.assertFalse(self.exported(self.b1))
		self.assertEqual(self.notices(), [])

	def test_the_timesheets_stay_submitted_and_carry_the_invoice(self):
		invoice = self.submitted()

		for entry_id in self.billed_entries:
			timesheet = self.timesheet(entry_id)
			self.assertEqual(timesheet.docstatus, 1)
			self.assertEqual([log.sales_invoice for log in timesheet.time_logs], [invoice.name])

	def test_an_entry_already_exported_in_kimai_is_read_and_not_toggled(self):
		invoice = self.draft()
		self.kimai.entry(self.a1).exported = True
		self.kimai.requests.clear()

		invoice.submit()

		self.assertTrue(self.exported(self.a1))
		self.assertEqual((self.reads(self.a1), self.toggles(self.a1)), (1, 0))
		self.assertEqual(self.pending(self.a1), 0)

	def test_an_invoice_without_kimai_timesheets_sends_no_request(self):
		invoice = self.draft()
		invoice.set("timesheets", [])
		invoice.save(ignore_permissions=True)
		self.kimai.requests.clear()

		invoice.submit()

		self.assertEqual(invoice.docstatus, 1)
		self.assertEqual(self.kimai.requests, [])
		for entry_id in self.billed_entries:
			self.assertFalse(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 0)

	def test_a_credit_note_of_the_invoice_leaves_kimai_alone(self):
		# Decision: a credit note does not release the entries; a person cancels the invoice to bill them again.
		invoice = self.submitted()
		credit_note = make_sales_return(invoice.name)
		credit_note.insert(ignore_permissions=True)
		self.kimai.requests.clear()

		credit_note.submit()

		self.assertEqual(self.kimai.requests, [])
		for entry_id in self.billed_entries:
			self.assertTrue(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 0)
		frappe.clear_messages()
