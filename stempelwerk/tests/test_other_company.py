"""Stempelwerk bills one company, the one in its settings: an entry whose Timesheet belongs to another company blocks
its customer in the overview with a reason of its own, is listed as left out in the preview, refuses the draft and
makes the billing run skip the customer. Nothing of another company is ever billed. All data is invented.

The other company is written straight into the Timesheet's column: the reader compares the stored name with the
settings' company, and a second Company record with its chart of accounts would add nothing to that comparison."""

import frappe

from stempelwerk import api
from stempelwerk.billing.run_rules import Outcome
from stempelwerk.tests.batch_case import PERIOD, BatchCase

OTHER_COMPANY = "Other Invented Company Ltd"


class TestOtherCompany(BatchCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value(
			"Timesheet", self.name_of(self.a2), "company", OTHER_COMPANY, update_modified=False
		)

	def test_the_overview_blocks_the_customer_and_counts_the_entry_of_another_company(self):
		rows = {row["customer"]: row for row in api.overview(**PERIOD)["customers"]}
		row = rows[self.customer]
		self.assertEqual(row["status"], "blocked")
		self.assertEqual((row["counts"]["other_company"], row["counts"]["billed"]), (1, 1))
		# The other customer has nothing of another company and stays ready.
		self.assertEqual(rows[self.other_customer]["status"], "ready")
		self.assertEqual(rows[self.other_customer]["counts"]["other_company"], 0)

	def test_the_preview_lists_the_entry_as_left_out_for_its_company(self):
		preview = self.preview()
		reasons = [row["reason"] for row in preview["left_out"]]
		self.assertEqual(reasons, ["other_company"])
		self.assertEqual(preview["counts"]["other_company"], 1)
		self.assertEqual(preview["status"], "blocked")

	def test_the_draft_is_refused_and_nothing_is_created(self):
		self.assert_refused("other_company")
		self.assertEqual(self.new_invoices(), [])
		self.assertEqual(self.docstatus(self.a1), 0)

	def test_the_billing_run_skips_the_customer_with_the_reason_of_its_own(self):
		run = self.start()
		self.work(run)
		rows = self.rows(run)
		self.assertEqual(rows[self.customer]["outcome"], Outcome.BLOCKED)
		self.assertEqual(rows[self.customer]["reason_code"], "other_company")
		self.assertEqual(rows[self.customer]["invoice"], None)
		self.assertEqual(rows[self.other_customer]["outcome"], Outcome.DRAFT_CREATED)
