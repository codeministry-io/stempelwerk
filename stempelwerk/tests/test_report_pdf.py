"""ISC-26 on a real site: the draft carries its activity report as one private PDF, the report lists every billed
entry once, escaped, in order, and its hours equal the invoice's quantity under every rounding rule and grouping.
The HTML of the Print Format is inspected through frappe.get_print; the PDF is only checked to be one. All data is
invented."""

from datetime import datetime
from decimal import Decimal
from unittest.mock import patch

import frappe

from stempelwerk import api, invoice_fields
from stempelwerk.billing import report_site
from stempelwerk.tests.draft_case import DraftCase

NO_ACCESS = "stempelwerk-no-invoice@example.com"
MARKUP = '<script>alert("x")</script> & <b>bold</b>'


class TestReportPdf(DraftCase):
	def files_of(self, invoice: str) -> list:
		return frappe.get_all(
			"File",
			filters={"attached_to_doctype": "Sales Invoice", "attached_to_name": invoice},
			fields=["name", "file_url", "is_private", "file_name"],
		)

	def html_of(self, invoice: str) -> str:
		return frappe.get_print("Sales Invoice", invoice, report_site.PRINT_FORMAT, as_pdf=False)

	def quantity_of(self, invoice: str) -> Decimal:
		return sum(Decimal(str(row.qty)) for row in frappe.get_doc("Sales Invoice", invoice).items)

	def test_the_print_format_is_installed_as_a_standard_format_of_the_module(self):
		document = frappe.get_doc("Print Format", report_site.PRINT_FORMAT)
		self.assertEqual(
			(document.doc_type, document.module, document.standard, document.custom_format),
			("Sales Invoice", "Stempelwerk", "Yes", 1),
		)

	def test_the_draft_has_exactly_one_private_pdf_and_the_answer_carries_its_url(self):
		answer = api.create_draft(**self.request())
		files = self.files_of(answer["invoice"])
		self.assertEqual(len(files), 1)
		(file,) = files
		self.assertEqual(file.is_private, 1)
		self.assertTrue(file.file_url.startswith("/private/files/"))
		self.assertEqual(answer["report"], file.file_url)
		content = frappe.get_doc("File", file.name).get_content()
		self.assertTrue(content.startswith(b"%PDF"))
		self.assertEqual(
			frappe.db.get_value("Sales Invoice", answer["invoice"], invoice_fields.ROUNDING_RULE), "15"
		)

	def test_every_rule_and_grouping_lists_each_billed_entry_once_and_the_total_is_the_invoice_quantity(self):
		for rule in ("none", "6", "15"):
			for grouping in ("project", "entry", "activity"):
				with self.subTest(rule=rule, grouping=grouping):
					frappe.db.savepoint("report_case")
					invoice = self.create(rule=rule, grouping=grouping)
					html = self.html_of(invoice)
					report = report_site.invoice_report(invoice)
					self.assertEqual(
						sorted(row.reference for row in report.rows),
						sorted([self.name_of(self.a1), self.name_of(self.a2)]),
					)
					positions = []
					for row in report.rows:
						for text in (row.person, row.project, row.activity, row.billed_text, row.description):
							self.assertIn(frappe.utils.escape_html(text), html, text)
						positions.append(html.index(row.billed_text))
					self.assertEqual(positions, sorted(positions))
					quantity = self.quantity_of(invoice)
					self.assertEqual(
						report_site.view_of(invoice)["total"]["hours"],
						report_site.hours_text(quantity),
					)
					self.assertIn(report_site.hours_text(quantity), html)
					self.assertIn(report.totals.billed_text, html)
					frappe.db.rollback(save_point="report_case")

	def test_the_other_customer_and_excluded_or_unmapped_entries_are_not_on_the_report(self):
		excluded = self.entry(
			begin=datetime(2026, 11, 10, 12, 0), minutes=40, description="Invented excluded work"
		)
		unmapped_activity = self.kimai.add_activity("Invented Unmapped Training")
		unmapped = self.entry(
			begin=datetime(2026, 11, 11, 12, 0),
			activity=unmapped_activity,
			description="Invented unmapped work",
		)
		self.run_fetch()
		api.exclude(timesheets=[self.name_of(excluded)], reason="Invented internal work")
		# The unmapped entry blocks the customer; it is excluded as well, so the rest can be billed.
		api.exclude(timesheets=[self.name_of(unmapped)], reason="Invented, never mapped")
		invoice = self.create()
		html = self.html_of(invoice)
		self.assertNotIn("Invented excluded work", html)
		self.assertNotIn("Invented unmapped work", html)
		self.assertNotIn(
			self.name_of(self.b1), [row.reference for row in report_site.invoice_report(invoice).rows]
		)

	def test_a_description_with_markup_and_line_breaks_is_escaped(self):
		self.entry(begin=datetime(2026, 11, 12, 12, 0), minutes=15, description=f"{MARKUP}\nsecond line")
		self.run_fetch()
		html = self.html_of(self.create())
		self.assertNotIn("<script>alert", html)
		self.assertNotIn("<b>bold</b>", html)
		# Frappe cleans a text field that holds markup when the Timesheet is saved and drops the script element
		# there, so the report never sees it; what is left of the markup is escaped by the format itself.
		self.assertNotIn("alert(", html)
		self.assertIn("&lt;b&gt;bold&lt;/b&gt;", html)
		self.assertIn("second line", html)

	def test_the_head_names_the_customer_the_invoice_and_the_period(self):
		invoice = self.create()
		html = self.html_of(invoice)
		doc = frappe.get_doc("Sales Invoice", invoice)
		for text in (
			doc.customer_name,
			invoice,
			frappe.utils.formatdate("2026-11-01"),
			frappe.utils.formatdate("2026-11-30"),
		):
			self.assertIn(frappe.utils.escape_html(text), html)

	def test_deleting_the_draft_deletes_its_report(self):
		"""frappe.delete_doc removes every File attached to the deleted document (frappe/model/delete_doc.py:201 and
		remove_all in frappe/utils/file_manager.py:248-254 at v16.61.0): no orphaned report is left behind."""
		invoice = self.create()
		(file,) = self.files_of(invoice)
		frappe.delete_doc("Sales Invoice", invoice)
		self.assertEqual(self.files_of(invoice), [])
		self.assertFalse(frappe.db.exists("File", file.name))

	def test_a_user_who_may_not_read_the_invoice_cannot_read_the_report(self):
		invoice = self.create()
		(file,) = self.files_of(invoice)
		if not frappe.db.exists("User", NO_ACCESS):
			frappe.get_doc(
				{"doctype": "User", "email": NO_ACCESS, "first_name": "Invented", "send_welcome_email": 0}
			).insert(ignore_permissions=True)
		document = frappe.get_doc("File", file.name)
		frappe.set_user(NO_ACCESS)
		try:
			self.assertFalse(frappe.has_permission("File", "read", doc=document))
		finally:
			frappe.set_user("Administrator")
		self.assertTrue(frappe.has_permission("File", "read", doc=document))

	def test_no_pdf_means_no_draft(self):
		with patch.object(report_site, "render_pdf", side_effect=OSError("wkhtmltopdf is not installed")):
			self.assert_refused("no_report")
		self.assertEqual(self.docstatus(self.a1), 0)

	def test_a_report_that_does_not_add_up_to_the_invoice_refuses_the_draft(self):
		with patch.object(report_site, "invoice_report", side_effect=lambda name: None):
			self.assert_refused("report_differs")
		self.assertEqual(self.docstatus(self.a1), 0)
