"""On a real site: undoing a billing run deletes its drafts and frees their entries, so they can be drafted
again; a draft deleted by hand does not stand in the way; once one invoice of the run has been submitted the undo is
refused, names that invoice and changes nothing. All data is invented."""

from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.permissions import update_permission_property
from frappe.utils import now_datetime

from stempelwerk import api, api_contract
from stempelwerk.billing import batch
from stempelwerk.billing.run_rules import Outcome, RunState
from stempelwerk.stempelwerk.doctype.billing_run.billing_run import DOCTYPE
from stempelwerk.tests.batch_case import PERIOD, BatchCase

CLERK = "stempelwerk-batch-no-delete@example.com"


class TestBatchUndo(BatchCase):
	def setUp(self):
		super().setUp()
		self.run = self.start()
		self.work(self.run)
		rows = self.rows(self.run)
		self.assertEqual({row["outcome"] for row in rows.values()}, {Outcome.DRAFT_CREATED})
		self.draft_a = rows[self.customer]["invoice"]
		self.draft_b = rows[self.other_customer]["invoice"]

	def test_the_undo_deletes_the_drafts_and_the_entries_are_open_again(self):
		answer = api.undo_batch(run=self.run)
		self.assertEqual(
			{**answer, "deleted": sorted(answer["deleted"])},
			{
				"run": self.run,
				"undone": True,
				"deleted": sorted([self.draft_a, self.draft_b]),
				"blocked": None,
			},
		)
		method = next(method for method in api_contract.METHODS if method.name == "undo_batch")
		self.assertEqual(tuple(answer), method.answer)
		self.assertFalse(frappe.db.exists("Sales Invoice", self.draft_a))
		self.assertFalse(frappe.db.exists("Sales Invoice", self.draft_b))
		self.assertEqual(frappe.db.get_value(DOCTYPE, self.run, "state"), RunState.UNDONE)
		# The Timesheets stay submitted, as ERPNext keeps them, and are open again for the page.
		self.assertEqual((self.docstatus(self.a1), self.docstatus(self.b1)), (1, 1))
		self.assertEqual(api.overview(**PERIOD)["totals"]["customers"]["ready"], 2)
		again = self.create()
		self.assertEqual(sorted(self.billed(again)), sorted([self.name_of(self.a1), self.name_of(self.a2)]))

	def test_the_undo_of_a_dead_run_closes_it_first_and_then_undoes_it(self):
		# The worker died after its last customer: the run still says running, and the queue no longer has its job.
		frappe.db.set_value(
			DOCTYPE,
			self.run,
			{"state": RunState.RUNNING.value, "modified": now_datetime() - timedelta(minutes=10)},
			update_modified=False,
		)
		with patch("frappe.utils.background_jobs.is_job_enqueued", return_value=False):
			answer = api.undo_batch(run=self.run)
		self.assertEqual(
			(answer["undone"], sorted(answer["deleted"])), (True, sorted([self.draft_a, self.draft_b]))
		)
		self.assertEqual(frappe.db.get_value(DOCTYPE, self.run, "state"), RunState.UNDONE)

	def test_the_undo_of_a_live_run_is_still_refused(self):
		frappe.db.set_value(DOCTYPE, self.run, "state", RunState.RUNNING.value)
		with patch("frappe.utils.background_jobs.is_job_enqueued", return_value=True):
			answer = api.undo_batch(run=self.run)
		self.assertFalse(answer["undone"])
		self.assertEqual(frappe.db.get_value(DOCTYPE, self.run, "state"), RunState.RUNNING)

	def test_a_draft_deleted_by_hand_before_does_not_block_the_undo(self):
		frappe.delete_doc("Sales Invoice", self.draft_b)
		answer = api.undo_batch(run=self.run)
		self.assertEqual(
			(answer["undone"], answer["deleted"], answer["blocked"]), (True, [self.draft_a], None)
		)
		self.assertFalse(frappe.db.exists("Sales Invoice", self.draft_a))
		# The row still records what the run created.
		self.assertEqual(self.rows(self.run)[self.other_customer]["invoice"], self.draft_b)

	def test_a_draft_a_person_edited_is_still_a_draft_and_is_deleted(self):
		frappe.db.set_value("Sales Invoice", self.draft_a, "remarks", "Invented note of the bookkeeper")
		self.assertTrue(api.undo_batch(run=self.run)["undone"])
		self.assertFalse(frappe.db.exists("Sales Invoice", self.draft_a))

	def test_after_one_invoice_was_submitted_the_undo_is_refused_names_it_and_deletes_nothing(self):
		# Set directly: the test is about the undo, not about what submitting an invoice needs on this site.
		frappe.db.set_value("Sales Invoice", self.draft_b, "docstatus", 1)
		answer = api.undo_batch(run=self.run)
		self.assertEqual(
			answer,
			{
				"run": self.run,
				"undone": False,
				"deleted": [],
				"blocked": {"reason": api_contract.UNDO_BLOCKED_SUBMITTED, "invoice": self.draft_b},
			},
		)
		self.assertTrue(frappe.db.exists("Sales Invoice", self.draft_a))
		self.assertTrue(frappe.db.exists("Sales Invoice", self.draft_b))
		self.assertEqual(frappe.db.get_value(DOCTYPE, self.run, "state"), RunState.FINISHED)

	def test_an_undone_run_cannot_be_undone_twice(self):
		api.undo_batch(run=self.run)
		# A state the page shows, not an error box.
		self.assertEqual(
			api.undo_batch(run=self.run),
			{
				"run": self.run,
				"undone": False,
				"deleted": [],
				"blocked": {"reason": api_contract.UNDO_ALREADY_UNDONE, "invoice": None},
			},
		)
		status = api.batch_status(run=self.run)
		self.assertEqual(status["undo"], {"allowed": False, "reason": "already_undone", "invoice": None})

	def test_a_run_that_has_not_ended_is_answered_with_its_reason(self):
		frappe.db.set_value(DOCTYPE, self.run, "state", RunState.RUNNING.value)
		answer = api.undo_batch(run=self.run)
		self.assertEqual(answer["blocked"], {"reason": api_contract.UNDO_NOT_FINISHED, "invoice": None})
		self.assertTrue(frappe.db.exists("Sales Invoice", self.draft_a))

	def test_the_status_of_a_run_says_before_a_click_whether_it_can_be_undone(self):
		status = api.batch_status(run=self.run)
		method = next(method for method in api_contract.METHODS if method.name == "batch_status")
		self.assertEqual(tuple(status), method.answer)
		self.assertEqual(status["undo"], {"allowed": True, "reason": None, "invoice": None})
		self.assertEqual(status["retry"], {"allowed": False, "reason": "not_finished_with_errors"})
		self.assertEqual({row["outcome"] for row in status["customers"]}, {Outcome.DRAFT_CREATED.value})
		frappe.db.set_value("Sales Invoice", self.draft_b, "docstatus", 1)
		status = api.batch_status(run=self.run)
		self.assertEqual(status["undo"], {"allowed": False, "reason": "submitted", "invoice": self.draft_b})
		self.assertEqual(api.batch_runs()["runs"][0]["name"], self.run)
		self.assertEqual(api.batch_runs()["runs"][0]["drafts"], 2)

	def test_an_unknown_run_is_refused(self):
		with self.assertRaises(frappe.DoesNotExistError):
			batch.undo("Invented Run That Does Not Exist")
		frappe.clear_messages()

	def test_a_user_without_the_right_to_delete_invoices_is_refused(self):
		if not frappe.db.exists("User", CLERK):
			frappe.get_doc(
				{"doctype": "User", "email": CLERK, "first_name": "Invented", "send_welcome_email": 0}
			).insert(ignore_permissions=True)
		frappe.get_doc("User", CLERK).add_roles("Accounts User")
		# Whatever the standard permissions grant this role, this site takes the right to delete invoices away.
		update_permission_property("Sales Invoice", "Accounts User", 0, "delete", 0)
		self.addCleanup(frappe.clear_cache, doctype="Sales Invoice")
		frappe.set_user(CLERK)
		for call in (lambda: api.undo_batch(run=self.run), lambda: batch.undo(self.run)):
			with self.assertRaises(frappe.PermissionError):
				call()
			frappe.clear_messages()
		frappe.set_user("Administrator")
		self.assertTrue(frappe.db.exists("Sales Invoice", self.draft_a))
		self.assertTrue(frappe.db.exists("Sales Invoice", self.draft_b))
		self.assertEqual(frappe.db.get_value(DOCTYPE, self.run, "state"), RunState.FINISHED)
