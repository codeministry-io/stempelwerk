"""ISC-25 on a real site: every invoice a path of the app creates stays a draft (docstatus 0), and no module of the
app submits anything but the Timesheets that go onto a draft. All data is invented."""

import pathlib
import re
from unittest.mock import patch

import frappe

import stempelwerk
from stempelwerk import operations
from stempelwerk.billing import batch
from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import calendar_month
from stempelwerk.billing.rounding import RoundingRule
from stempelwerk.tests.draft_case import DraftCase

APP = pathlib.Path(stempelwerk.__file__).parent
# A call that submits a document, or a write that sets a docstatus of 1 directly.
SUBMITTING = re.compile(r"\.submit\(|submit_doc|[\"']docstatus[\"']\s*:\s*1|docstatus\s*=\s*1\b")


class TestNeverSubmits(DraftCase):
	def test_every_path_that_creates_an_invoice_leaves_it_a_draft(self):
		# One draft of a single customer through the page's method, which operations.create_draft serves.
		self.create()
		# The other customer through a billing run: its job is run here as the worker would run it, with the queue,
		# the job's commit and the realtime messages patched so that everything stays in the test's transaction.
		with (
			patch("frappe.enqueue", return_value=None),
			patch("frappe.publish_realtime"),
			patch.object(batch, "_commit"),
		):
			run = operations.create_batch(calendar_month(2026, 11), RoundingRule.FIFTEEN, Grouping.PROJECT)[
				"run"
			]
			batch.job(run=run)
		from_run = frappe.get_all(
			"Billing Run Customer", filters={"parent": run, "invoice": ["is", "set"]}, pluck="invoice"
		)
		created = self.new_invoices()
		self.assertEqual(len(from_run), 1)
		self.assertIn(from_run[0], created)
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
