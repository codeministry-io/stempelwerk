"""ISC-16 on a real site: the preview of a customer and the draft created right after it agree in lines,
quantities, rates and total, for every rounding rule and every grouping, as ERPNext stored the draft. All data is
invented."""

from decimal import Decimal

import frappe

from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.rounding import RoundingRule
from stempelwerk.tests.draft_case import DraftCase


class TestPreviewEqualsDraft(DraftCase):
	def test_preview_and_draft_agree_for_every_rule_and_grouping(self):
		for rule in RoundingRule:
			for grouping in Grouping:
				with self.subTest(rule=rule.value, grouping=grouping.value):
					values = {"rule": rule.value, "grouping": grouping.value}
					preview = self.preview(**values)
					name = self.create(**values)
					invoice = frappe.get_doc("Sales Invoice", name)

					self.assertEqual(self.item_rows(name), self.preview_rows(preview))
					self.assertEqual(Decimal(str(invoice.net_total)), Decimal(preview["total"]))
					billed = sorted(reference for line in preview["lines"] for reference in line["entries"])
					self.assertEqual(self.billed(name), billed)
					self.assertEqual(invoice.docstatus, 0)

					# A deleted draft frees its entries again, so the next combination bills the same ones.
					frappe.delete_doc("Sales Invoice", name)

	def test_the_rule_none_cuts_the_quantity_as_erpnext_does_in_preview_and_draft(self):
		# 50 minutes are 0.8333... h; ERPNext stores 0.833 h, and 0.833 x 120 is 99.96 in both.
		values = {"rule": "none", "grouping": "entry"}
		preview = self.preview(**values)
		self.assertEqual(Decimal(preview["lines"][0]["quantity"]), Decimal("0.833"))
		self.assertEqual(Decimal(preview["lines"][0]["amount"]), Decimal("99.96"))
		self.assertEqual(self.item_rows(self.create(**values)), self.preview_rows(preview))
