"""The billing page shows and changes only what the calling user may read or write in ERPNext. An Accounts User
restricted by a User Permission to one Customer, and one restricted to one Company, each against two customers with
open entries; an Accounts User without any User Permission sees both, as before. All users and data are invented.

The second company is written straight into the columns of the other customer's project and Timesheet, as
test_other_company does: a User Permission on the test company hides every Timesheet whose company is another one,
and a second Company record with its chart of accounts would add nothing to that."""

from unittest.mock import patch

import frappe

from stempelwerk import api, api_contract
from stempelwerk.billing import drafts
from stempelwerk.stempelwerk.doctype.billing_run.billing_run import DOCTYPE
from stempelwerk.tests.batch_case import PERIOD, BatchCase

ONE_CUSTOMER = "stempelwerk-one-customer@example.com"
ONE_COMPANY = "stempelwerk-one-company@example.com"
UNRESTRICTED = "stempelwerk-accounts-user@example.com"
OTHER_COMPANY = "Other Invented Company Ltd"
REASON = "Invented reason"
# entries takes no grouping: it lists the entries, and only the preview groups them into lines.
ENTRIES = {"month": PERIOD["month"], "rule": PERIOD["rule"]}


class TestUserPermissions(BatchCase):
	def setUp(self):
		super().setUp()
		for email in (ONE_CUSTOMER, ONE_COMPANY, UNRESTRICTED):
			self.accounts_user(email)
		self.restrict(ONE_CUSTOMER, "Customer", self.customer)
		self.restrict(ONE_COMPANY, "Company", self.company)
		self.addCleanup(frappe.set_user, "Administrator")

	# --- ground -----------------------------------------------------------------------------------------------------

	@staticmethod
	def accounts_user(email: str) -> None:
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": "Invented",
					"send_welcome_email": 0,
					"user_type": "System User",
					"roles": [{"role": "Accounts User"}],
				}
			).insert(ignore_permissions=True)
		frappe.db.delete("User Permission", {"user": email})
		frappe.clear_cache(user=email)

	@staticmethod
	def restrict(email: str, doctype: str, value: str) -> None:
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": email,
				"allow": doctype,
				"for_value": value,
				"apply_to_all_doctypes": 1,
			}
		).insert(ignore_permissions=True)
		frappe.clear_cache(user=email)

	def move_other_customer_to_another_company(self) -> None:
		frappe.db.set_value("Project", self.other_project, "company", OTHER_COMPANY, update_modified=False)
		frappe.db.set_value(
			"Timesheet", self.name_of(self.b1), "company", OTHER_COMPANY, update_modified=False
		)

	def customers(self) -> set[str]:
		return {row["customer"] for row in api.overview(**PERIOD)["customers"]}

	def assert_not_permitted(self, call, *args) -> None:
		with self.assertRaises(frappe.ValidationError) as caught:
			call(*args)
		self.assertEqual(getattr(caught.exception, "refusal", None), "not_permitted", str(caught.exception))
		self.assertEqual(caught.exception.refused, {self.name_of(self.b1): "not_permitted"})
		frappe.clear_messages()

	# --- reads ------------------------------------------------------------------------------------------------------

	def test_an_unrestricted_accounts_user_sees_both_customers(self):
		frappe.set_user(UNRESTRICTED)
		self.assertEqual(self.customers(), {self.customer, self.other_customer})
		self.assertEqual(len(api.entries(customer=self.other_customer, **ENTRIES)["entries"]), 1)

	def test_a_user_restricted_to_one_customer_sees_only_it_in_the_overview(self):
		everything = api.overview(**PERIOD)
		frappe.set_user(ONE_CUSTOMER)
		answer = api.overview(**PERIOD)
		self.assertEqual({row["customer"] for row in answer["customers"]}, {self.customer})
		row = next(row for row in everything["customers"] if row["customer"] == self.customer)
		self.assertEqual(answer["customers"], [row])
		self.assertNotEqual(answer["totals"], everything["totals"])

	def test_a_user_restricted_to_one_customer_is_refused_the_other_customers_entries_and_preview(self):
		frappe.set_user(ONE_CUSTOMER)
		self.assertEqual(len(api.entries(customer=self.customer, **ENTRIES)["entries"]), 2)
		# entries takes no grouping, so it is asked with the period and the rule alone.
		for call, request in (
			(api.entries, {"customer": self.other_customer, **ENTRIES}),
			(api.preview, self.request(self.other_customer)),
		):
			with self.assertRaises(frappe.PermissionError):
				call(**request)
			frappe.clear_messages()

	def test_a_user_restricted_to_one_company_sees_no_timesheet_of_another(self):
		self.move_other_customer_to_another_company()
		frappe.set_user(ONE_COMPANY)
		self.assertEqual(self.customers(), {self.customer})
		self.assertEqual(api.entries(customer=self.other_customer, **ENTRIES)["entries"], [])
		self.assertEqual(api.preview(**self.request(self.other_customer))["lines"], [])

	def test_the_selection_total_refuses_a_timesheet_the_user_may_not_read(self):
		frappe.set_user(ONE_CUSTOMER)
		answer = api.selection_total(timesheets=[self.name_of(self.a1)], rule="15")
		self.assertEqual(answer["entries"], 1)
		with self.assertRaises(frappe.ValidationError):
			api.selection_total(timesheets=[self.name_of(self.a1), self.name_of(self.b1)], rule="15")
		frappe.clear_messages()

	# --- writes -----------------------------------------------------------------------------------------------------

	def test_exclude_refuses_a_timesheet_the_user_may_not_write_and_changes_nothing(self):
		frappe.set_user(ONE_CUSTOMER)
		self.assert_not_permitted(api.exclude, [self.name_of(self.a1), self.name_of(self.b1)], REASON)
		frappe.set_user("Administrator")
		self.assertEqual(api.entries(customer=self.customer, **ENTRIES)["left_out"], [])
		frappe.set_user(ONE_CUSTOMER)
		self.assertEqual(len(api.exclude([self.name_of(self.a1)], REASON)["timesheets"]), 1)

	def test_include_refuses_a_timesheet_the_user_may_not_write(self):
		api.exclude([self.name_of(self.b1)], REASON)
		frappe.set_user(ONE_COMPANY)
		self.move_other_customer_to_another_company()
		self.assert_not_permitted(api.include, [self.name_of(self.b1)])

	def test_a_draft_is_refused_for_a_customer_the_user_may_not_read(self):
		frappe.set_user(ONE_CUSTOMER)
		before = self.new_invoices()
		with self.assertRaises(frappe.PermissionError):
			self.create(self.other_customer)
		frappe.clear_messages()
		self.assertEqual(self.new_invoices(), before)

	def test_a_draft_is_refused_with_not_permitted_when_a_timesheet_may_not_be_written(self):
		with patch.object(drafts, "_writable", return_value=[]):
			self.assert_refused("not_permitted")
		self.assertEqual(self.docstatus(self.a1), 0)

	# --- billing runs -----------------------------------------------------------------------------------------------

	def test_a_run_covers_only_the_customers_its_starter_may_read_and_reports_to_them_alone(self):
		frappe.set_user(ONE_CUSTOMER)
		run = self.start()
		self.work(run)
		self.assertEqual(set(self.rows(run)), {self.customer})
		users = {
			call.kwargs.get("user")
			for call in self.publish.call_args_list
			if call.args[:1] == (api_contract.BATCH_EVENT,)
		}
		self.assertEqual(users, {ONE_CUSTOMER})

	def test_a_run_shows_only_the_rows_of_customers_the_user_may_read(self):
		run = self.start()
		self.work(run)
		self.assertEqual(set(self.rows(run)), {self.customer, self.other_customer})
		frappe.set_user(ONE_CUSTOMER)
		status = api.batch_status(run=run)
		self.assertEqual({row["customer"] for row in status["customers"]}, {self.customer})
		self.assertEqual(status["totals"]["customers"], 1)
		frappe.set_user(UNRESTRICTED)
		self.assertEqual(len(api.batch_status(run=run)["customers"]), 2)

	def test_a_run_of_another_company_is_neither_listed_nor_shown(self):
		run = self.start()
		frappe.db.set_value(DOCTYPE, run, "company", OTHER_COMPANY, update_modified=False)
		frappe.set_user(ONE_COMPANY)
		self.assertNotIn(run, [row["name"] for row in api.batch_runs()["runs"]])
		with self.assertRaises(frappe.PermissionError):
			api.batch_status(run=run)
		frappe.clear_messages()
		frappe.set_user(UNRESTRICTED)
		self.assertIn(run, [row["name"] for row in api.batch_runs()["runs"]])
