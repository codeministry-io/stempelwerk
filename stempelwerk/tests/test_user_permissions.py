"""The billing page shows and changes only what the calling user may read or write in ERPNext. An Accounts User
restricted by a User Permission to one Customer, one restricted to one Company and one restricted to one Employee,
as ERPNext restricts every user linked to an employee, each against two customers with open entries; an Accounts
User without any User Permission sees both, as before. What a user may not read stays invisible in detail, but a
customer the user may read with open entries they may not is blocked by their count, so nothing incomplete is
billed. All users and data are invented.

The second company is written straight into the columns of the other customer's project and Timesheet, as
test_other_company does: a User Permission on the test company hides every Timesheet whose company is another one,
and a second Company record with its chart of accounts would add nothing to that."""

from unittest.mock import patch

import frappe

from stempelwerk import api
from stempelwerk.billing import batch, drafts
from stempelwerk.billing.run_rules import Outcome, RunState
from stempelwerk.stempelwerk.doctype.billing_run.billing_run import DOCTYPE
from stempelwerk.tests import site_data
from stempelwerk.tests.batch_case import PERIOD, BatchCase

ONE_CUSTOMER = "stempelwerk-one-customer@example.com"
ONE_COMPANY = "stempelwerk-one-company@example.com"
UNRESTRICTED = "stempelwerk-accounts-user@example.com"
ONE_EMPLOYEE = "stempelwerk-one-employee@example.com"
SECOND_EMPLOYEE = "Second Invented"
BATCH_KEYS = ("run", "done", "total", "finished")
OTHER_COMPANY = "Other Invented Company Ltd"
REASON = "Invented reason"
GONE_CUSTOMER = "Invented Customer Deleted Since"
# entries takes no grouping: it lists the entries, and only the preview groups them into lines.
ENTRIES = {"month": PERIOD["month"], "rule": PERIOD["rule"]}


class TestUserPermissions(BatchCase):
	def setUp(self):
		super().setUp()
		for email in (ONE_CUSTOMER, ONE_COMPANY, UNRESTRICTED, ONE_EMPLOYEE):
			self.accounts_user(email)
		self.restrict(ONE_CUSTOMER, "Customer", self.customer)
		self.restrict(ONE_COMPANY, "Company", self.company)
		self.restrict(ONE_EMPLOYEE, "Employee", self.employee)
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

	def give_a2_to_another_employee(self) -> None:
		# Written into the column, as move_other_customer_to_another_company does: the entry stays the same customer's.
		other = site_data.employee(SECOND_EMPLOYEE)
		frappe.db.set_value("Timesheet", self.name_of(self.a2), "employee", other, update_modified=False)

	def fail_every_draft(self) -> str:
		"""A run, started and worked as the Administrator, whose every customer failed."""
		run = self.start()
		with patch.object(drafts, "create_draft", side_effect=RuntimeError("invented failure")):
			self.work(run)
		frappe.clear_messages()
		self.assertEqual(frappe.db.get_value(DOCTYPE, run, "state"), RunState.FINISHED_WITH_ERRORS)
		return run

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
		# The other customer may not be read as a Customer: its Timesheet is attributed to no one and counted nowhere.
		self.assertEqual(answer["totals"]["hidden"], 0)
		self.assertEqual(answer["unassigned_counts"]["hidden"], 0)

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

	def test_a_user_restricted_to_one_company_sees_no_timesheet_of_another_and_the_customer_blocked(self):
		self.move_other_customer_to_another_company()
		frappe.set_user(ONE_COMPANY)
		# The other customer may be read as a Customer, only its Timesheet of another company may not: it is listed,
		# blocked by the count of that Timesheet, and nothing else of it is shown.
		row = next(
			row for row in api.overview(**PERIOD)["customers"] if row["customer"] == self.other_customer
		)
		self.assertEqual(
			(row["status"], row["counts"]["hidden"], row["counts"]["entries"]), ("blocked", 1, 0)
		)
		entries = api.entries(customer=self.other_customer, **ENTRIES)
		self.assertEqual((entries["entries"], entries["counts"]["hidden"]), ([], 1))
		preview = api.preview(**self.request(self.other_customer))
		self.assertEqual(
			(preview["lines"], preview["status"], preview["counts"]["hidden"]), ([], "blocked", 1)
		)
		self.assertNotIn(self.name_of(self.b1), str(row) + str(entries) + str(preview))

	def test_the_selection_total_refuses_a_timesheet_the_user_may_not_read(self):
		frappe.set_user(ONE_CUSTOMER)
		answer = api.selection_total(timesheets=[self.name_of(self.a1)], rule="15")
		self.assertEqual(answer["entries"], 1)
		with self.assertRaises(frappe.ValidationError):
			api.selection_total(timesheets=[self.name_of(self.a1), self.name_of(self.b1)], rule="15")
		frappe.clear_messages()

	def test_a_user_restricted_to_one_employee_sees_the_customer_blocked_by_the_other_employees_entry(self):
		self.give_a2_to_another_employee()
		frappe.set_user(ONE_EMPLOYEE)
		answer = api.overview(**PERIOD)
		row = next(row for row in answer["customers"] if row["customer"] == self.customer)
		self.assertEqual(
			(row["status"], row["counts"]["hidden"], row["counts"]["entries"]), ("blocked", 1, 1)
		)
		self.assertEqual(answer["totals"]["hidden"], 1)
		preview = api.preview(**self.request(self.customer))
		self.assertEqual((preview["status"], preview["counts"]["hidden"]), ("blocked", 1))
		entries = api.entries(customer=self.customer, **ENTRIES)
		self.assertEqual(
			([value["reference"] for value in entries["entries"]], entries["counts"]["hidden"]),
			([self.name_of(self.a1)], 1),
		)
		# The count is all that is said of the hidden Timesheet.
		self.assertNotIn(self.name_of(self.a2), str(answer) + str(preview) + str(entries))
		before = self.new_invoices()
		self.assert_refused("hidden_entries")
		self.assertEqual(self.new_invoices(), before)
		self.assertEqual(self.docstatus(self.a1), 0)
		# Someone who may read every entry sees the customer ready, as before.
		frappe.set_user(UNRESTRICTED)
		row = next(row for row in api.overview(**PERIOD)["customers"] if row["customer"] == self.customer)
		self.assertEqual((row["status"], row["counts"]["hidden"]), ("ready", 0))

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
		# The messages naming a customer go to the starter alone; every other user of the page gets the counts only.
		self.assertTrue(any("customer" in message for message in self.events(ONE_CUSTOMER)))
		for user in (UNRESTRICTED, ONE_COMPANY):
			self.assertTrue(self.events(user))
			self.assertTrue(all(tuple(message) == BATCH_KEYS for message in self.events(user)))

	def test_a_run_skips_a_customer_with_entries_hidden_from_its_starter(self):
		self.give_a2_to_another_employee()
		frappe.set_user(ONE_EMPLOYEE)
		run = self.start()
		self.work(run)
		rows = self.rows(run)
		self.assertEqual(
			(
				rows[self.customer]["outcome"],
				rows[self.customer]["reason_code"],
				rows[self.customer]["invoice"],
			),
			(Outcome.BLOCKED, "hidden_entries", None),
		)
		self.assertEqual(rows[self.other_customer]["outcome"], Outcome.DRAFT_CREATED)
		self.assertEqual(self.docstatus(self.a1), 0)

	def test_a_run_with_a_draft_of_a_customer_the_user_may_not_read_is_not_undone_by_them(self):
		run = self.start()
		self.work(run)
		invoices = [row["invoice"] for row in self.rows(run).values()]
		# Undoing a run needs the right to delete invoices, which an Accounts User alone does not have.
		frappe.get_doc("User", ONE_CUSTOMER).add_roles("Accounts Manager")
		frappe.set_user(ONE_CUSTOMER)
		refused = {"allowed": False, "reason": "not_all_visible", "invoice": None}
		self.assertEqual(api.batch_status(run=run)["undo"], refused)
		answer = api.undo_batch(run=run)
		self.assertEqual(
			(answer["undone"], answer["deleted"], answer["blocked"]),
			(False, [], {"reason": "not_all_visible", "invoice": None}),
		)
		frappe.set_user("Administrator")
		self.assertTrue(all(frappe.db.exists("Sales Invoice", invoice) for invoice in invoices))
		self.assertEqual(frappe.db.get_value(DOCTYPE, run, "state"), RunState.FINISHED)
		frappe.set_user(UNRESTRICTED)
		self.assertTrue(api.batch_status(run=run)["undo"]["allowed"])

	def test_a_run_with_a_failed_customer_the_user_may_not_read_is_not_retried_by_them(self):
		run = self.fail_every_draft()
		frappe.set_user(ONE_CUSTOMER)
		self.assertEqual(api.batch_status(run=run)["retry"], {"allowed": False, "reason": "not_all_visible"})
		with self.assertRaises(frappe.PermissionError):
			api.retry_batch(run=run)
		frappe.clear_messages()
		self.assertEqual(frappe.db.get_value(DOCTYPE, run, "state"), RunState.FINISHED_WITH_ERRORS)
		frappe.set_user(UNRESTRICTED)
		self.assertEqual(api.batch_status(run=run)["retry"], {"allowed": True, "reason": None})

	def test_a_retry_by_another_user_reports_to_them_and_the_starter_and_the_counts_to_the_rest(self):
		run = self.fail_every_draft()
		frappe.set_user(UNRESTRICTED)
		api.retry_batch(run=run)
		self.publish.reset_mock()
		batch.job(run=run, retry=True)
		for user in (UNRESTRICTED, "Administrator"):
			self.assertTrue(any("customer" in message for message in self.events(user)), user)
		for user in (ONE_CUSTOMER, ONE_COMPANY):
			self.assertTrue(self.events(user), user)
			self.assertTrue(all(tuple(message) == BATCH_KEYS for message in self.events(user)), user)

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

	def test_a_user_who_may_not_read_the_company_of_a_run_gets_no_event_of_it(self):
		run = self.start()
		# The Company row alone, without the chart of accounts its insert would build: the run's company only has to
		# exist and be another one than the one ONE_COMPANY is restricted to.
		frappe.get_doc(
			{
				"doctype": "Company",
				"name": OTHER_COMPANY,
				"company_name": OTHER_COMPANY,
				"abbr": "OICL",
				"default_currency": frappe.db.get_value("Company", self.company, "default_currency"),
			}
		).db_insert()
		frappe.db.set_value(DOCTYPE, run, "company", OTHER_COMPANY, update_modified=False)
		self.work(run)
		self.assertEqual(self.events(ONE_COMPANY), [])
		self.assertTrue(self.events(UNRESTRICTED))
		self.assertTrue(all(tuple(message) == BATCH_KEYS for message in self.events(UNRESTRICTED)))

	# --- customers deleted since the run ----------------------------------------------------------------------------

	def name_row_after_a_deleted_customer(self, run: str, customer: str) -> None:
		"""The row of `customer` names a customer deleted since: hooks.py lets a Customer named in a Billing Run be
		deleted (ignore_links_on_delete), and the row keeps its name. Written into the column, since a customer with
		Timesheets cannot be deleted in a test."""
		row = frappe.db.get_value("Billing Run Customer", {"parent": run, "customer": customer}, "name")
		frappe.db.set_value("Billing Run Customer", row, "customer", GONE_CUSTOMER, update_modified=False)

	def test_a_failed_customer_deleted_since_does_not_keep_a_reader_of_the_rest_from_the_retry(self):
		run = self.fail_every_draft()
		self.name_row_after_a_deleted_customer(run, self.other_customer)
		frappe.set_user(ONE_CUSTOMER)
		status = api.batch_status(run=run)
		self.assertEqual(status["retry"], {"allowed": True, "reason": None})
		api.retry_batch(run=run)
		batch.job(run=run, retry=True)
		frappe.set_user("Administrator")
		rows = self.rows(run)
		self.assertEqual(rows[GONE_CUSTOMER]["outcome"], Outcome.NOTHING_OPEN)
		self.assertEqual(rows[self.customer]["outcome"], Outcome.DRAFT_CREATED)
		self.assertEqual(frappe.db.get_value(DOCTYPE, run, "state"), RunState.FINISHED)

	def test_a_draft_customer_deleted_since_does_not_keep_a_reader_of_the_rest_from_the_undo(self):
		run = self.start()
		self.work(run)
		rows = self.rows(run)
		# A customer with an invoice cannot be deleted, so its draft went by hand first.
		frappe.delete_doc("Sales Invoice", rows[self.other_customer]["invoice"])
		self.name_row_after_a_deleted_customer(run, self.other_customer)
		frappe.get_doc("User", ONE_CUSTOMER).add_roles("Accounts Manager")
		frappe.set_user(ONE_CUSTOMER)
		self.assertTrue(api.batch_status(run=run)["undo"]["allowed"])
		answer = api.undo_batch(run=run)
		self.assertEqual((answer["undone"], answer["deleted"]), (True, [rows[self.customer]["invoice"]]))
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value(DOCTYPE, run, "state"), RunState.UNDONE)

	def test_a_customer_deleted_since_leaves_a_hidden_failed_customer_hidden(self):
		run = self.fail_every_draft()
		self.name_row_after_a_deleted_customer(run, self.customer)
		frappe.set_user(ONE_CUSTOMER)
		# The other customer still exists and ONE_CUSTOMER may not read it: that alone refuses the retry.
		self.assertEqual(api.batch_status(run=run)["retry"], {"allowed": False, "reason": "not_all_visible"})
		with self.assertRaises(frappe.PermissionError):
			api.retry_batch(run=run)
		frappe.clear_messages()
