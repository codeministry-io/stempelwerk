"""ISC-26 at submit, a decision of the maintainer: the activity report attached to the draft is made again when a
person submits the invoice, from the invoice as it is then, and replaces the draft's report; a draft a person changed
by hand therefore never carries a stale report. A difference between the invoice and its Timesheets does not stop
the submit, it is named in one orange notice; a report that cannot be made does not stop it either, the draft's
report stays. All data is invented."""

from decimal import Decimal
from unittest.mock import patch

import frappe
from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

from stempelwerk import invoice_fields
from stempelwerk.billing import report_site, report_submit
from stempelwerk.tests.export_case import ExportCase
from stempelwerk.tests.fake_kimai import TOKEN
from stempelwerk.timesheet_fields import STATE, State

REMADE = "Activity report made again"
KEPT = "Activity report of the draft kept"
SECRET = "Invented confidential description"


class TestReportSubmit(ExportCase):
	# --- reading back ---------------------------------------------------------------------------------------------

	def files_of(self, invoice: str) -> list:
		return frappe.get_all(
			"File",
			filters={"attached_to_doctype": "Sales Invoice", "attached_to_name": invoice},
			fields=["name", "file_name", "is_private", "file_url"],
			order_by="creation asc",
		)

	def report_file(self, invoice: str) -> str | None:
		return frappe.db.get_value("Sales Invoice", invoice, invoice_fields.REPORT_FILE)

	def references(self, invoice: str) -> list[str]:
		return sorted(row.reference for row in report_site.invoice_report(invoice).rows)

	def report_notices(self) -> list[dict]:
		return [
			message
			for message in frappe.get_message_log()
			if isinstance(message, dict) and message.get("title") in (REMADE, KEPT)
		]

	def assert_one_new_report(self, invoice: str, before: str):
		"""Exactly one report of the app hangs on the invoice, a different private PDF than the draft's."""
		after = self.report_file(invoice)
		self.assertTrue(after)
		self.assertNotEqual(after, before)
		self.assertFalse(frappe.db.exists("File", before))
		file = frappe.get_doc("File", after)
		self.assertEqual((file.attached_to_doctype, file.attached_to_name), ("Sales Invoice", invoice))
		self.assertEqual(file.is_private, 1)
		self.assertTrue(file.get_content().startswith(b"%PDF"))
		reports = [row.name for row in self.files_of(invoice) if row.name in (before, after)]
		self.assertEqual(reports, [after])

	def save_by_hand(self, invoice):
		invoice.save(ignore_permissions=True)
		return frappe.get_doc("Sales Invoice", invoice.name)

	# --- the hook ---------------------------------------------------------------------------------------------------

	def test_the_report_hook_runs_before_the_export_hook_and_both_on_submit(self):
		# ERPNext's own hooks for the same event come first in the merged list; ours keep their order among them.
		ours = [
			handler
			for handler in frappe.get_hooks("doc_events")["Sales Invoice"]["on_submit"]
			if handler.startswith("stempelwerk.")
		]
		self.assertEqual(
			ours, ["stempelwerk.billing.report_submit.on_submit", "stempelwerk.billing.export.on_submit"]
		)

	def test_an_untouched_draft_gets_a_new_report_with_the_same_entries_and_no_notice(self):
		invoice = self.draft()
		before = self.report_file(invoice.name)
		self.assertTrue(before)
		entries = self.references(invoice.name)

		invoice.submit()

		self.assertEqual(invoice.docstatus, 1)
		self.assert_one_new_report(invoice.name, before)
		self.assertEqual(len(self.files_of(invoice.name)), 1)
		self.assertEqual(self.references(invoice.name), entries)
		self.assertEqual(entries, sorted([self.name_of(self.a1), self.name_of(self.a2)]))
		self.assertEqual(self.report_notices(), [])

	def test_a_quantity_changed_by_hand_submits_with_a_new_report_and_one_notice_naming_it(self):
		invoice = self.draft()
		before = self.report_file(invoice.name)
		stated = Decimal(str(invoice.items[0].qty))
		invoice.items[0].qty = float(stated + Decimal("1.5"))
		invoice = self.save_by_hand(invoice)

		invoice.submit()

		self.assertEqual(invoice.docstatus, 1)
		self.assert_one_new_report(invoice.name, before)
		(notice,) = self.report_notices()
		self.assertEqual((notice["title"], notice["indicator"]), (REMADE, "orange"))
		self.assertIn(report_site.hours_text(stated + Decimal("1.5")), notice["message"])
		self.assertIn(report_site.hours_text(stated), notice["message"])

	def test_a_line_of_the_persons_own_submits_without_a_notice(self):
		invoice = self.draft()
		before = self.report_file(invoice.name)
		invoice.append(
			"items",
			{
				"item_code": invoice.items[0].item_code,
				"qty": 1,
				"rate": 45,
				"description": "Invented travel",
			},
		)
		invoice = self.save_by_hand(invoice)

		invoice.submit()

		self.assertEqual(invoice.docstatus, 1)
		self.assert_one_new_report(invoice.name, before)
		self.assertEqual(self.report_notices(), [])

	def test_a_timesheet_row_removed_from_the_draft_is_left_out_and_open_for_billing_again(self):
		"""ERPNext sets the invoice on the time logs of the Timesheets the invoice lists at submit and on no others
		(update_time_sheet, erpnext/accounts/doctype/sales_invoice/sales_invoice.py:596 and :940-990 at v16.61.0).
		The removed Timesheet stays submitted, as the draft left it, with no invoice on its time log; the app keeps
		its state Ready, the export hook does not flag it, and stempelwerk.billing.site reads it as open: it can be
		billed again, and Kimai still shows it as not exported."""
		invoice = self.draft()
		before = self.report_file(invoice.name)
		removed = self.name_of(self.a2)
		invoice.set("timesheets", [row for row in invoice.timesheets if row.time_sheet != removed])
		invoice = self.save_by_hand(invoice)

		invoice.submit()

		self.assertEqual(invoice.docstatus, 1)
		self.assert_one_new_report(invoice.name, before)
		self.assertEqual(self.references(invoice.name), [self.name_of(self.a1)])
		(notice,) = self.report_notices()
		self.assertIn(removed, notice["message"])
		timesheet = self.timesheet(self.a2)
		self.assertEqual(timesheet.docstatus, 1)
		self.assertEqual([log.sales_invoice for log in timesheet.time_logs], [None])
		self.assertEqual(timesheet.get(STATE), State.READY.value)
		self.assertEqual(self.pending(self.a2), 0)
		self.assertFalse(self.exported(self.a2))
		self.assertTrue(self.exported(self.a1))
		# Open for billing again: the next draft of the customer for the month bills it, and only it.
		self.assertEqual(self.billed(self.create()), [removed])

	def test_a_failing_renderer_keeps_the_draft_report_submits_logs_and_notifies(self):
		invoice = self.draft()
		before = self.report_file(invoice.name)
		with patch.object(report_site, "render_pdf", side_effect=OSError(f"{TOKEN} {SECRET}")):
			invoice.submit()

		self.assertEqual(invoice.docstatus, 1)
		self.assertEqual(self.report_file(invoice.name), before)
		self.assertEqual([row.name for row in self.files_of(invoice.name)], [before])
		(notice,) = self.report_notices()
		self.assertEqual((notice["title"], notice["indicator"]), (KEPT, "orange"))
		self.assertNotIn(SECRET, notice["message"])
		logs = [log for log in self.error_logs() if log.method == report_submit.ERROR_TITLE]
		self.assertEqual(len(logs), 1)
		self.assertIn(invoice.name, logs[0].error)
		self.assertIn("OSError", logs[0].error)
		self.assertNotIn(SECRET, logs[0].error)
		self.assert_token_nowhere()
		# The export hook does not depend on the report: the entries are marked all the same.
		for entry_id in self.billed_entries:
			self.assertTrue(self.exported(entry_id))

	def test_an_attachment_of_the_person_stays(self):
		invoice = self.draft()
		before = self.report_file(invoice.name)
		own = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": "Invented purchase order.txt",
				"attached_to_doctype": "Sales Invoice",
				"attached_to_name": invoice.name,
				"is_private": 1,
				"content": b"Invented order 4711",
			}
		).insert(ignore_permissions=True)

		invoice.submit()

		self.assert_one_new_report(invoice.name, before)
		names = [row.name for row in self.files_of(invoice.name)]
		self.assertIn(own.name, names)
		self.assertEqual(len(names), 2)

	def test_a_renamed_report_is_still_recognised_and_replaced(self):
		invoice = self.draft()
		before = self.report_file(invoice.name)
		frappe.db.set_value("File", before, "file_name", "Invented renamed.pdf")

		invoice.submit()

		self.assert_one_new_report(invoice.name, before)
		self.assertEqual(len(self.files_of(invoice.name)), 1)

	def test_an_invoice_without_timesheets_of_the_app_is_left_alone(self):
		invoice = self.draft()
		before = self.report_file(invoice.name)
		invoice.set("timesheets", [])
		invoice = self.save_by_hand(invoice)

		invoice.submit()

		self.assertEqual(invoice.docstatus, 1)
		self.assertEqual([row.name for row in self.files_of(invoice.name)], [before])
		self.assertEqual(self.report_notices(), [])

	def test_a_credit_note_is_left_alone(self):
		invoice = self.submitted()
		report = self.report_file(invoice.name)
		credit_note = make_sales_return(invoice.name)
		credit_note.insert(ignore_permissions=True)
		frappe.clear_messages()

		credit_note.submit()

		self.assertEqual(self.files_of(credit_note.name), [])
		self.assertIsNone(self.report_file(credit_note.name))
		self.assertEqual([row.name for row in self.files_of(invoice.name)], [report])
		self.assertEqual(self.report_notices(), [])
		frappe.clear_messages()
