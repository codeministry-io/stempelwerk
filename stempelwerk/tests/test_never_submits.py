"""ISC-25 on a real site: every invoice a path of the app creates stays a draft (docstatus 0), and no module of the
app submits anything but the Timesheets that go onto a draft. All data is invented."""

import pathlib
import re

import frappe

import stempelwerk
from stempelwerk import operations
from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import calendar_month
from stempelwerk.billing.rounding import RoundingRule
from stempelwerk.tests.draft_case import DraftCase

APP = pathlib.Path(stempelwerk.__file__).parent
# A call that submits a document, or a write that sets a docstatus of 1 directly.
SUBMITTING = re.compile(r"\.submit\(|submit_doc|[\"']docstatus[\"']\s*:\s*1|docstatus\s*=\s*1\b")


class TestNeverSubmits(DraftCase):
	def test_every_path_that_creates_an_invoice_leaves_it_a_draft(self):
		self.create()
		operations.create_draft(
			self.other_customer, calendar_month(2026, 11), RoundingRule.FIFTEEN, Grouping.PROJECT
		)
		try:
			operations.create_batch(calendar_month(2026, 11), RoundingRule.FIFTEEN, Grouping.PROJECT)
		except frappe.ValidationError:
			# Billing runs are not built yet and refuse; once they are, their drafts are walked here as well.
			frappe.clear_messages()
		created = self.new_invoices()
		self.assertGreaterEqual(len(created), 2)
		self.assertEqual(
			{name: frappe.db.get_value("Sales Invoice", name, "docstatus") for name in created},
			dict.fromkeys(created, 0),
		)

	def test_no_module_of_the_app_submits_an_invoice(self):
		found = []
		for path in sorted(APP.rglob("*.py")):
			relative = path.relative_to(APP)
			if relative.parts[0] == "tests":
				continue
			for number, line in enumerate(path.read_text().splitlines(), start=1):
				if SUBMITTING.search(line):
					found.append((str(relative), number, line.strip()))
		# The one submit in the app: a Timesheet that goes onto a draft, as ERPNext requires.
		self.assertEqual(
			[(name, text) for name, _number, text in found], [("billing/drafts.py", "timesheet.submit()")]
		)
