"""The parts of the interface the billing page needs beyond the answers it had, on a real site: the Kimai value of
each missing part with the number of entries sharing it, the stable code of a refusal in the error response, and the
total of a selection of entries. All data is invented.

The methods are called directly, as the other bench tests call them. The error response itself is built by Frappe
from frappe.local.response once the exception has left the method (frappe/app.py:156-159 and
frappe/utils/response.py:39-64 and :146-156 at v16.61.0), so what the method leaves there is what the page reads."""

import json
from datetime import datetime
from unittest.mock import patch

import frappe

from stempelwerk import api, api_contract
from stempelwerk.billing.rounding import clock
from stempelwerk.tests.draft_case import NOVEMBER, DraftCase

ENTRIES = {"month": NOVEMBER["month"], "rule": NOVEMBER["rule"]}


def method(name: str) -> api_contract.Method:
	return next(value for value in api_contract.METHODS if value.name == name)


class TestApiInterface(DraftCase):
	def tearDown(self):
		for key in api_contract.REFUSAL_KEYS:
			frappe.local.response.pop(key, None)
		super().tearDown()

	# --- the Kimai value of each missing part ---------------------------------------------------------------------

	def test_each_unmapped_entry_names_its_missing_kimai_value_and_the_answer_counts_the_entries_sharing_it(
		self,
	):
		workshop = self.kimai.add_activity("Invented Unmapped Workshop")
		first = self.entry(activity=workshop, begin=datetime(2026, 11, 10, 12, 0), minutes=20)
		second = self.entry(activity=workshop, begin=datetime(2026, 11, 11, 12, 0), minutes=40)
		self.assertIsNone(self.run_fetch().error_code)

		answer = api.entries(customer=self.customer, **ENTRIES)
		self.assertEqual(tuple(answer), method("entries").answer)
		part = {"kind": "Activity", "kimai_id": workshop, "kimai_name": "Invented Unmapped Workshop"}
		left_out = {value["reference"]: value for value in answer["left_out"]}
		for entry_id in (first, second):
			self.assertEqual(left_out[self.name_of(entry_id)]["missing"], ["Activity"])
			self.assertEqual(left_out[self.name_of(entry_id)]["missing_parts"], [part])
		self.assertEqual(answer["missing_values"], [{**part, "entries": 2}])

		preview = api.preview(customer=self.customer, **NOVEMBER)
		self.assertEqual(tuple(preview), method("preview").answer)
		self.assertEqual(preview["missing_values"], [{**part, "entries": 2}])

	# --- the code of a refusal in the error response --------------------------------------------------------------

	def test_a_refused_change_leaves_its_codes_in_the_response_and_still_raises_its_message(self):
		missing = "Invented Missing Timesheet"
		self.create()
		with self.assertRaises(frappe.ValidationError):
			api.exclude(timesheets=json.dumps([self.name_of(self.a1), missing]), reason="Invented reason")
		refused = frappe.local.response["refused"]
		self.assertEqual(refused, {self.name_of(self.a1): "on_invoice", missing: "not_found"})
		self.assertEqual(frappe.local.response["refusal"], refused[min(refused)])
		# The translated message still goes out, as _server_messages of the same response.
		self.assertTrue(frappe.local.message_log)

	def test_a_refused_draft_leaves_its_code_without_refused_timesheets(self):
		self.create()
		with self.assertRaises(frappe.ValidationError):
			self.create()
		self.assertEqual(frappe.local.response["refusal"], "nothing_billable")
		self.assertNotIn("refused", frappe.local.response)

	def test_the_helper_lets_an_error_without_a_code_pass_unchanged_and_writes_nothing(self):
		with self.assertRaises(RuntimeError), api.refusal_codes():
			raise RuntimeError("invented failure")
		self.assertNotIn("refusal", frappe.local.response)
		with api.refusal_codes():
			pass
		self.assertNotIn("refusal", frappe.local.response)

	# --- the total of a selection ---------------------------------------------------------------------------------

	def selection_total(self, *names: str, rule: str = "15") -> dict:
		return api.selection_total(timesheets=json.dumps(list(names)), rule=rule)

	def test_the_total_of_a_selection_is_rounded_entry_by_entry_as_the_preview_rounds(self):
		answer = self.selection_total(self.name_of(self.a1), self.name_of(self.b1))
		self.assertEqual(tuple(answer), method("selection_total").answer)
		# 50 minutes are billed as 60 under the 15-minute rule, 30 minutes stay 30.
		self.assertEqual(
			answer,
			{
				"entries": 2,
				"recorded_seconds": 80 * 60,
				"billed_seconds": 90 * 60,
				"recorded_text": clock(80 * 60),
				"billed_text": clock(90 * 60),
			},
		)
		self.assertEqual(self.selection_total(self.name_of(self.a1), rule="none")["billed_seconds"], 50 * 60)

	def test_a_selection_with_a_name_that_is_no_open_kimai_entry_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.selection_total(self.name_of(self.b1), "Invented Missing Timesheet")
		frappe.clear_messages()
		self.create()
		with self.assertRaises(frappe.ValidationError):
			self.selection_total(self.name_of(self.a1))
		frappe.clear_messages()

	def test_a_selection_larger_than_the_bound_is_refused_before_anything_is_read(self):
		names = [f"Invented Timesheet {number}" for number in range(api_contract.MAX_SELECTION + 1)]
		with (
			patch("stempelwerk.operations.selection_total") as total,
			self.assertRaises(frappe.ValidationError),
		):
			self.selection_total(*names)
		total.assert_not_called()
		self.assertIn(str(api_contract.MAX_SELECTION), str(frappe.local.message_log))

	def test_a_user_who_may_not_read_timesheets_gets_no_total(self):
		with patch("frappe.has_permission", return_value=False), self.assertRaises(frappe.PermissionError):
			self.selection_total(self.name_of(self.a1))
