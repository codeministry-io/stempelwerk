"""The DocType Billing Run on a site: a run is created queued with its options, the outcome of each customer is
recorded and the totals follow from the rows, only the moves of the pure rules are taken, a person in the desk can
read a run but neither create nor change one, a draft named in a run can still be deleted, and the undo decision
reads the real document status of each invoice."""

import datetime
from decimal import Decimal

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import now_datetime

from stempelwerk import install
from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import Period
from stempelwerk.billing.rounding import RoundingRule
from stempelwerk.billing.run_rules import CustomerOutcome, Outcome, RunState, UndoRefusal
from stempelwerk.stempelwerk.doctype.billing_run import billing_run
from stempelwerk.tests import site_data

DOCTYPE = "Billing Run"
RIGHTS = ("read", "write", "create", "delete", "submit", "cancel", "amend")
PERMISSIONS = {
	"Accounts Manager": {"read", "delete"},
	"System Manager": {"read", "delete"},
	"Accounts User": {"read"},
}
CLERK = "billing-run-clerk@example.com"
MANAGER = "billing-run-manager@example.com"
NOVEMBER = Period(datetime.date(2026, 11, 1), datetime.date(2026, 11, 30))


def make_draft_invoice(customer: str, company: str) -> str:
	site_data.fiscal_year(NOVEMBER.last)
	invoice = frappe.get_doc(
		{
			"doctype": "Sales Invoice",
			"customer": customer,
			"company": company,
			# Without this flag ERPNext replaces the posting date with today, which lies after the due date below.
			"set_posting_time": 1,
			"posting_date": NOVEMBER.last,
			"due_date": NOVEMBER.last,
			"currency": site_data.CURRENCY,
			"conversion_rate": 1,
			"selling_price_list": site_data.price_list(),
			"price_list_currency": site_data.CURRENCY,
			"plc_conversion_rate": 1,
			"items": [{"item_code": site_data.item(), "qty": 1, "rate": 100}],
		}
	)
	invoice.set_missing_values()
	invoice.insert(ignore_permissions=True)
	return invoice.name


def make_user(email: str, role: str) -> str:
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": "Invented", "send_welcome_email": 0}
		).insert(ignore_permissions=True)
	user = frappe.get_doc("User", email)
	user.add_roles(role)
	return email


class TestBillingRun(IntegrationTestCase):
	def setUp(self):
		self.company = site_data.company()
		self.ready = site_data.customer("Billing Run Ready Customer")
		self.other = site_data.customer("Billing Run Second Customer")
		self.blocked = site_data.customer("Billing Run Blocked Customer")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def new_run(self) -> str:
		return billing_run.create_run(
			period=NOVEMBER, rounding=RoundingRule.FIFTEEN, grouping=Grouping.PROJECT, company=self.company
		)

	def test_a_run_is_created_queued_with_its_options_and_its_starter(self):
		run = frappe.get_doc(DOCTYPE, self.new_run())
		self.assertEqual(run.state, RunState.QUEUED.value)
		self.assertEqual(
			(run.from_date, run.to_date), (NOVEMBER.first, NOVEMBER.last), "the period is stored as given"
		)
		self.assertEqual((run.rounding, run.grouping), ("15", "project"))
		self.assertEqual(run.company, self.company)
		self.assertEqual(run.started_by, "Administrator")
		self.assertTrue(run.started_on)
		self.assertFalse(run.finished_on)
		self.assertEqual(run.customers, [])

	def test_outcomes_are_recorded_and_the_totals_follow_from_the_rows(self):
		name = self.new_run()
		billing_run.move_state(name, RunState.RUNNING)
		invoice = make_draft_invoice(self.ready, self.company)
		billing_run.record_outcome(
			name,
			CustomerOutcome(
				self.ready, Outcome.DRAFT_CREATED, invoice=invoice, amount="100", hours="1.5", entries=2
			),
		)
		billing_run.record_outcome(
			name,
			CustomerOutcome(self.blocked, Outcome.BLOCKED, reason_text="1 entry is not mapped.", entries=1),
		)
		billing_run.record_outcome(
			name,
			CustomerOutcome(
				self.other, Outcome.FAILED, reason_code="invoice_error", reason_text="No account."
			),
		)
		billing_run.move_state(name, RunState.FINISHED_WITH_ERRORS)

		run = frappe.get_doc(DOCTYPE, name)
		self.assertEqual([row.customer for row in run.customers], [self.ready, self.blocked, self.other])
		self.assertEqual(run.customers[0].invoice, invoice)
		self.assertEqual(run.customers[1].reason_code, "blocked")
		self.assertEqual(
			(run.customers_count, run.drafts_count, run.skipped_count, run.failed_count), (3, 1, 1, 1)
		)
		self.assertEqual(Decimal(str(run.total_amount)), Decimal(100))
		self.assertEqual(Decimal(str(run.total_hours)), Decimal("1.5"))
		self.assertEqual(run.entries_count, 2)
		self.assertTrue(run.finished_on)

	def test_an_outcome_is_recorded_only_while_the_run_is_running(self):
		name = self.new_run()
		with self.assertRaises(frappe.ValidationError):
			billing_run.record_outcome(name, CustomerOutcome(self.blocked, Outcome.BLOCKED, reason_text="x"))

	def test_an_illegal_state_move_is_refused(self):
		name = self.new_run()
		with self.assertRaises(frappe.ValidationError):
			billing_run.move_state(name, RunState.UNDONE)
		# Neither does a save that sets the state by hand get past the rules.
		run = frappe.get_doc(DOCTYPE, name)
		run.state = RunState.FINISHED.value
		run.flags.ignore_permissions = True
		with self.assertRaises(frappe.ValidationError):
			run.save()
		self.assertEqual(frappe.db.get_value(DOCTYPE, name, "state"), RunState.QUEUED.value)

	def test_the_options_of_a_run_cannot_change(self):
		run = frappe.get_doc(DOCTYPE, self.new_run())
		run.grouping = Grouping.ENTRY.value
		run.flags.ignore_permissions = True
		with self.assertRaises(frappe.ValidationError):
			run.save()

	def test_the_desk_roles_may_read_and_delete_as_declared_and_never_create_or_write(self):
		meta = frappe.get_meta(DOCTYPE)
		for role, expected in PERMISSIONS.items():
			rows = [perm for perm in meta.permissions if perm.role == role and perm.permlevel == 0]
			granted = {right for right in RIGHTS for perm in rows if perm.get(right)}
			self.assertEqual(granted, expected, role)
		self.assertTrue(frappe.get_meta("Billing Run Customer").istable)

	def test_a_desk_user_cannot_create_or_edit_a_run(self):
		name = self.new_run()
		for email, role in ((CLERK, "Accounts User"), (MANAGER, "Accounts Manager")):
			make_user(email, role)
			frappe.set_user(email)
			self.assertTrue(frappe.has_permission(DOCTYPE, "read", name))
			self.assertFalse(frappe.has_permission(DOCTYPE, "create"))
			self.assertFalse(frappe.has_permission(DOCTYPE, "write", name))
			with self.assertRaises(frappe.PermissionError):
				frappe.get_doc(
					{
						"doctype": DOCTYPE,
						"from_date": NOVEMBER.first,
						"to_date": NOVEMBER.last,
						"rounding": "none",
						"grouping": "entry",
						"company": self.company,
					}
				).insert()
			run = frappe.get_doc(DOCTYPE, name)
			run.state = RunState.RUNNING.value
			with self.assertRaises(frappe.PermissionError):
				run.save()
			frappe.set_user("Administrator")

	def test_a_draft_named_in_a_run_can_still_be_deleted(self):
		name = self.new_run()
		billing_run.move_state(name, RunState.RUNNING)
		invoice = make_draft_invoice(self.ready, self.company)
		billing_run.record_outcome(name, CustomerOutcome(self.ready, Outcome.DRAFT_CREATED, invoice=invoice))
		billing_run.move_state(name, RunState.FINISHED)

		make_user(MANAGER, "Accounts Manager")
		frappe.set_user(MANAGER)
		self.assertTrue(frappe.has_permission("Sales Invoice", "delete", invoice))
		frappe.delete_doc("Sales Invoice", invoice)
		frappe.set_user("Administrator")

		self.assertFalse(frappe.db.exists("Sales Invoice", invoice))
		# The row keeps the name of the deleted draft as the record of what the run did, and the run can still
		# be written: its links are not checked again once recorded.
		self.assertEqual(frappe.get_doc(DOCTYPE, name).customers[0].invoice, invoice)
		decision = billing_run.undo_decision(name)
		self.assertTrue(decision.allowed)
		self.assertEqual(decision.already_deleted, (invoice,))
		billing_run.move_state(name, RunState.UNDONE)
		self.assertEqual(frappe.db.get_value(DOCTYPE, name, "state"), RunState.UNDONE.value)

	def test_the_undo_decision_reads_the_real_status_of_each_invoice(self):
		name = self.new_run()
		billing_run.move_state(name, RunState.RUNNING)
		first = make_draft_invoice(self.ready, self.company)
		second = make_draft_invoice(self.other, self.company)
		billing_run.record_outcome(name, CustomerOutcome(self.ready, Outcome.DRAFT_CREATED, invoice=first))
		billing_run.record_outcome(name, CustomerOutcome(self.other, Outcome.DRAFT_CREATED, invoice=second))
		billing_run.move_state(name, RunState.FINISHED)

		decision = billing_run.undo_decision(name)
		self.assertTrue(decision.allowed)
		self.assertEqual(decision.to_delete, (first, second))

		# Submitting is a person's step outside the app; the column is set directly so the test needs no
		# accounting setup a submit would check.
		frappe.db.set_value("Sales Invoice", second, "docstatus", 1)
		decision = billing_run.undo_decision(name)
		self.assertFalse(decision.allowed)
		self.assertEqual(
			(decision.refusal, decision.blocking_invoice), (UndoRefusal.INVOICE_SUBMITTED, second)
		)

	def test_the_copy_of_a_deleted_run_is_removed_with_the_app(self):
		name = self.new_run()
		frappe.delete_doc(DOCTYPE, name)
		filters = {"deleted_doctype": DOCTYPE, "deleted_name": name}
		self.assertTrue(frappe.db.exists("Deleted Document", filters))
		install.remove_deleted_copies()
		self.assertFalse(frappe.db.exists("Deleted Document", filters))

	def test_a_draft_must_exist_when_it_is_recorded(self):
		name = self.new_run()
		billing_run.move_state(name, RunState.RUNNING)
		with self.assertRaises(frappe.LinkValidationError):
			billing_run.record_outcome(
				name, CustomerOutcome(self.ready, Outcome.DRAFT_CREATED, invoice="ACC-SINV-NOT-THERE")
			)

	def test_a_run_is_named_by_a_series_of_its_own_whose_counters_the_removal_takes(self):
		self.assertEqual(frappe.get_meta(DOCTYPE).autoname, f"{install.BILLING_RUN_SERIES}.YYYY.-.#####")
		name = self.new_run()
		self.assertTrue(name.startswith(f"{install.BILLING_RUN_SERIES}{now_datetime():%Y}-"), name)
		series = frappe.qb.DocType("Series")
		counters = (
			frappe.qb.from_(series)
			.select(series.name)
			.where(series.name.like(f"{install.BILLING_RUN_SERIES}%"))
		)
		self.assertEqual(counters.run(pluck=True), [f"{install.BILLING_RUN_SERIES}{now_datetime():%Y}-"])

		install.remove_billing_run_series()

		self.assertEqual(counters.run(pluck=True), [])
