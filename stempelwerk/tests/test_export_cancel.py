"""ISC-30: when the invoice is cancelled, its entries are released in Kimai and billable again in ERPNext."""

from stempelwerk.tests.export_case import ExportCase


class ExportCancelTest(ExportCase):
	def test_cancelling_the_invoice_releases_its_entries_in_kimai(self):
		invoice = self.submitted()
		self.kimai.requests.clear()

		invoice.cancel()

		self.assertEqual(invoice.docstatus, 2)
		for entry_id in self.billed_entries:
			self.assertFalse(self.exported(entry_id))
			self.assertEqual((self.reads(entry_id), self.toggles(entry_id)), (1, 1))
			self.assertEqual(self.pending(entry_id), 0)
		self.assertEqual(self.notices(), [])

	def test_the_timesheets_stay_submitted_and_are_open_for_the_reader_again(self):
		invoice = self.submitted()
		invoice.cancel()

		names = sorted(self.name_of(entry_id) for entry_id in self.billed_entries)
		for entry_id in self.billed_entries:
			timesheet = self.timesheet(entry_id)
			self.assertEqual(timesheet.docstatus, 1)
			self.assertEqual([log.sales_invoice for log in timesheet.time_logs], [None])
		preview = self.preview()
		self.assertTrue(preview["lines"])
		self.assertEqual(self.billed(self.create()), names)

	def test_the_entries_of_a_cancelled_invoice_are_marked_again_on_the_next_submit(self):
		self.submitted().cancel()
		again = self.draft()
		self.kimai.requests.clear()

		again.submit()

		for entry_id in self.billed_entries:
			self.assertTrue(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 0)

	def test_an_entry_released_in_kimai_already_is_not_toggled(self):
		invoice = self.submitted()
		self.kimai.entry(self.a1).exported = False
		self.kimai.requests.clear()

		invoice.cancel()

		self.assertEqual((self.reads(self.a1), self.toggles(self.a1)), (1, 0))
		self.assertFalse(self.exported(self.a1))
		self.assertEqual(self.pending(self.a1), 0)
