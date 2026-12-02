"""A freed Timesheet the fetch marked stale is never billed with the hours Kimai no longer has: the overview counts it
as left out without blocking its customer, the preview lists it with its own reason, a selection refuses it, and
neither a draft nor a billing run takes it, while the customer's other entries are billed as before. Once Kimai
matches it again, the fetch clears the mark and it is billable again.

Also here: undoing a billing run asks for the right to read the run, as its status does, and the invoice that blocks
an undo is named only to a user who may read its customer. All data is invented."""

from datetime import timedelta
from unittest.mock import patch

import frappe

import stempelwerk.tests.test_user_permissions as permissions
from stempelwerk import api
from stempelwerk.billing import site
from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import calendar_month
from stempelwerk.billing.rounding import RoundingRule
from stempelwerk.billing.run_rules import Outcome
from stempelwerk.stempelwerk.doctype.billing_run.billing_run import DOCTYPE
from stempelwerk.tests.batch_case import PERIOD, BatchCase
from stempelwerk.timesheet_fields import STALE, Stale


class TestBillingStale(BatchCase):
	# The entries stay in Kimai's open set after their import, so that a later fetch reads them again.
	marks_after_import = False

	def free(self) -> None:
		"""A draft with the entries of customer A, then deleted as undoing its run does (billing.batch.undo)."""
		invoice = self.create()
		frappe.delete_doc("Sales Invoice", invoice, ignore_permissions=True)
		self.before = set(frappe.get_all("Sales Invoice", pluck="name"))

	def shorten(self, entry_id: int) -> None:
		stored = self.kimai.entry(entry_id)
		self.kimai.update_entry(entry_id, end=stored.begin + timedelta(minutes=20), duration=20 * 60)

	def row(self) -> dict:
		return {row["customer"]: row for row in api.overview(**PERIOD)["customers"]}[self.customer]

	def left_out(self) -> list[tuple]:
		return [(row["reference"], row["reason"], row["stale"]) for row in self.preview()["left_out"]]

	def billed_names(self) -> list[str]:
		return [row["reference"] for row in self.preview()["entries"]]

	def assert_left_out_as_stale(self, how: str) -> None:
		a1, a2 = self.name_of(self.a1), self.name_of(self.a2)
		self.assertEqual(self.left_out(), [(a1, "stale", how)])
		self.assertEqual(self.billed_names(), [a2])
		row = self.row()
		# Left out and counted, but the customer's other entry keeps it ready.
		self.assertEqual(
			(row["status"], row["counts"]["stale"], row["counts"]["billed"], row["counts"]["entries"]),
			("ready", 1, 1, 2),
		)
		self.assertEqual(api.overview(**PERIOD)["totals"]["stale"], 1)

	# --- the reader ---------------------------------------------------------------------------------------------

	def test_an_entry_shortened_in_kimai_after_its_draft_was_deleted_is_left_out_as_changed(self):
		self.free()
		self.shorten(self.a1)
		self.run_fetch()
		self.assertEqual(self.timesheet(self.a1).get(STALE), Stale.CHANGED)
		self.assert_left_out_as_stale("changed")

	def test_an_entry_deleted_in_kimai_after_its_draft_was_deleted_is_left_out_as_gone(self):
		self.free()
		del self.kimai.entries[self.a1]
		self.run_fetch()
		self.assert_left_out_as_stale("gone")

	def test_an_entry_made_non_billable_in_kimai_is_left_out_as_gone(self):
		self.free()
		self.kimai.update_entry(self.a1, billable=False)
		self.run_fetch()
		self.assert_left_out_as_stale("gone")

	def test_a_selection_with_a_stale_entry_is_refused_and_one_without_it_added_up(self):
		self.free()
		self.shorten(self.a1)
		self.run_fetch()
		with self.assertRaises(frappe.ValidationError):
			api.selection_total(timesheets=[self.name_of(self.a1)], rule="15")
		frappe.clear_messages()
		total = api.selection_total(timesheets=[self.name_of(self.a2)], rule="15")
		self.assertEqual(total["entries"], 1)

	# --- write time ---------------------------------------------------------------------------------------------

	def test_the_draft_bills_only_the_entries_that_still_match_kimai(self):
		self.free()
		del self.kimai.entries[self.a1]
		self.run_fetch()
		invoice = self.create()
		self.assertEqual(self.billed(invoice), [self.name_of(self.a2)])

	def test_the_billing_run_bills_the_customer_without_its_stale_entry(self):
		self.free()
		self.shorten(self.a1)
		self.run_fetch()
		run = self.start()
		self.work(run)
		rows = self.rows(run)
		self.assertEqual(rows[self.customer]["outcome"], Outcome.DRAFT_CREATED)
		self.assertEqual(self.billed(rows[self.customer]["invoice"]), [self.name_of(self.a2)])

	def test_a_mark_set_after_the_preview_was_read_refuses_the_draft(self):
		self.free()
		earlier = site.preview(
			self.customer, calendar_month(2026, 11), RoundingRule("15"), Grouping("project")
		)
		# The fetch marks the Timesheet between the preview and the click.
		frappe.db.set_value("Timesheet", self.name_of(self.a1), STALE, Stale.CHANGED, update_modified=False)
		with patch("stempelwerk.billing.site.preview", return_value=earlier):
			self.assert_refused("draft_differs")
		self.assertEqual(self.docstatus(self.a2), 1)

	def test_an_entry_matching_kimai_again_is_billable_again(self):
		self.free()
		entry = self.kimai.entries.pop(self.a1)
		self.run_fetch()
		self.assertEqual(self.left_out(), [(self.name_of(self.a1), "stale", "gone")])
		self.kimai.entries[self.a1] = entry
		self.run_fetch()
		self.assertEqual(self.left_out(), [])
		self.assertEqual(self.row()["counts"]["stale"], 0)
		invoice = self.create()
		self.assertEqual(self.billed(invoice), sorted([self.name_of(self.a1), self.name_of(self.a2)]))


class TestUndoAccess(BatchCase):
	def setUp(self):
		super().setUp()
		for email in (permissions.ONE_CUSTOMER, permissions.ONE_COMPANY, permissions.UNRESTRICTED):
			permissions.TestUserPermissions.accounts_user(email)
		permissions.TestUserPermissions.restrict(permissions.ONE_CUSTOMER, "Customer", self.customer)
		permissions.TestUserPermissions.restrict(permissions.ONE_COMPANY, "Company", self.company)
		self.addCleanup(frappe.set_user, "Administrator")
		self.run = self.start()
		self.work(self.run)

	def test_a_run_the_user_may_not_read_is_not_undone_by_them(self):
		drafts = sorted(row["invoice"] for row in self.rows(self.run).values())
		frappe.db.set_value(DOCTYPE, self.run, "company", permissions.OTHER_COMPANY, update_modified=False)
		frappe.set_user(permissions.ONE_COMPANY)
		with self.assertRaises(frappe.PermissionError):
			api.undo_batch(run=self.run)
		frappe.clear_messages()
		frappe.set_user("Administrator")
		self.assertEqual(
			sorted(frappe.get_all("Sales Invoice", {"name": ["in", drafts]}, pluck="name")), drafts
		)

	def test_the_blocking_invoice_is_named_only_to_a_reader_of_its_customer(self):
		blocking = self.rows(self.run)[self.other_customer]["invoice"]
		# Only the document status counts for the decision; a real submit would need the whole ledger.
		frappe.db.set_value("Sales Invoice", blocking, "docstatus", 1, update_modified=False)
		# Undoing a run needs the right to delete invoices, which an Accounts User alone does not have.
		for email in (permissions.ONE_CUSTOMER, permissions.UNRESTRICTED):
			frappe.get_doc("User", email).add_roles("Accounts Manager")
		frappe.set_user(permissions.ONE_CUSTOMER)
		undo = api.batch_status(run=self.run)["undo"]
		self.assertEqual((undo["allowed"], undo["invoice"]), (False, None))
		self.assertIsNotNone(undo["reason"])
		blocked = api.undo_batch(run=self.run)["blocked"]
		self.assertEqual(blocked["invoice"], None)
		frappe.set_user(permissions.UNRESTRICTED)
		self.assertEqual(api.batch_status(run=self.run)["undo"]["invoice"], blocking)
		self.assertEqual(api.undo_batch(run=self.run)["blocked"]["invoice"], blocking)
