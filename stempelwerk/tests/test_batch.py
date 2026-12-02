"""On a real site: "drafts for all ready customers" creates one draft per ready customer, skips the blocked
ones and those with nothing open, and keeps a result list that names each draft. All data is invented.

The queue is patched: a job left in a real queue would outlive the test's transaction. The test runs the job
function itself, as test_api_fetch does for the fetch, and the job's commit per customer is patched as well, so
everything stays inside the test's transaction and is rolled back afterwards."""

from datetime import datetime, timedelta
from unittest.mock import patch

import frappe
from frappe.utils import now_datetime

from stempelwerk import api, api_contract, hooks
from stempelwerk.billing import batch, batch_rules, drafts
from stempelwerk.billing.draft_plan import DraftRefusal
from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import calendar_month
from stempelwerk.billing.rounding import RoundingRule
from stempelwerk.billing.run_rules import Outcome, RunState
from stempelwerk.stempelwerk.doctype.billing_run.billing_run import DOCTYPE
from stempelwerk.tests import site_data
from stempelwerk.tests.batch_case import PERIOD, BatchCase
from stempelwerk.timesheet_fields import EXCLUSION_REASON, STATE, State


class TestBatch(BatchCase):
	def setUp(self):
		super().setUp()
		# The other customer is blocked by an entry of an activity nobody mapped.
		unmapped_activity = self.kimai.add_activity("Invented Unmapped Workshop")
		self.entry(
			project=self.kimai_other_project, activity=unmapped_activity, begin=datetime(2026, 11, 6, 12, 0)
		)
		# A third customer whose only entry of the period is excluded has nothing open to bill.
		self.third_customer = site_data.customer(name="Batch Test Customer C")
		third_project = site_data.project(name="Batch Test Project C", customer=self.third_customer)
		kimai_third_customer = self.kimai.add_customer("Invented Batch Customer C Ltd")
		kimai_third_project = self.kimai.add_project("Invented Batch Archive", customer=kimai_third_customer)
		self.map("Customer", kimai_third_customer, self.third_customer)
		self.map("Project", kimai_third_project, third_project)
		self.c1 = self.entry(project=kimai_third_project, begin=datetime(2026, 11, 7, 12, 0), minutes=45)
		self.assertIsNone(self.run_fetch().error_code)
		frappe.db.set_value(
			"Timesheet",
			self.name_of(self.c1),
			{STATE: State.EXCLUDED.value, EXCLUSION_REASON: "Invented: covered by the fixed fee"},
		)

	def test_one_draft_for_the_ready_customer_and_the_others_skipped_with_their_reasons(self):
		run = self.start()
		self.assertEqual(frappe.db.get_value(DOCTYPE, run, "state"), RunState.QUEUED)
		self.work(run)

		created = self.new_invoices()
		self.assertEqual(len(created), 1)
		self.assertEqual(
			tuple(frappe.db.get_value("Sales Invoice", created[0], ["customer", "docstatus"])),
			(self.customer, 0),
		)
		rows = self.rows(run)
		self.assertEqual(
			{
				customer: (row["outcome"], row["invoice"], row["reason_code"])
				for customer, row in rows.items()
			},
			{
				self.customer: (Outcome.DRAFT_CREATED, created[0], None),
				self.other_customer: (Outcome.BLOCKED, None, "blocked"),
				self.third_customer: (Outcome.NOTHING_OPEN, None, "nothing_open"),
			},
		)
		self.assertTrue(rows[self.other_customer]["reason_text"])
		self.assertTrue(rows[self.third_customer]["reason_text"])

		doc = frappe.get_doc(DOCTYPE, run)
		self.assertEqual(doc.state, RunState.FINISHED)
		self.assertIsNotNone(doc.finished_on)
		self.assertEqual(
			(doc.customers_count, doc.drafts_count, doc.skipped_count, doc.failed_count), (3, 1, 2, 0)
		)
		# 50 and 70 minutes, each rounded up to the quarter hour: 1 h and 1.25 h at the rate of the Activity Type.
		self.assertAlmostEqual(doc.total_hours, 2.25)
		self.assertEqual(doc.entries_count, 2)
		self.assertAlmostEqual(
			doc.total_amount, frappe.db.get_value("Sales Invoice", created[0], "net_total")
		)
		# The customer's entries are on the draft now, so the page offers nothing more to bill.
		self.assertEqual(api.overview(**PERIOD)["totals"]["customers"]["ready"], 0)

	def test_the_run_is_queued_as_one_job_of_the_user_who_started_it(self):
		run = self.start()
		self.enqueue.assert_called_once_with(
			batch.JOB_METHOD,
			queue="long",
			timeout=batch_rules.JOB_TIMEOUT,
			job_id=batch_rules.job_id(run),
			deduplicate=True,
			enqueue_after_commit=True,
			run=run,
		)
		doc = frappe.get_doc(DOCTYPE, run)
		self.assertEqual(
			(str(doc.from_date), str(doc.to_date), doc.rounding, doc.grouping, doc.company, doc.started_by),
			("2026-11-01", "2026-11-30", "15", "project", self.company, "Administrator"),
		)
		self.assertEqual(self.new_invoices(), [])

	def test_the_answer_of_create_batch_has_the_keys_of_the_contract(self):
		answer = api.create_batch(**PERIOD)
		method = next(method for method in api_contract.METHODS if method.name == "create_batch")
		self.assertEqual(tuple(answer), method.answer)
		self.assertTrue(frappe.db.exists(DOCTYPE, answer["run"]))

	def test_progress_is_published_per_customer_to_the_person_who_started_the_run(self):
		run = self.start()
		self.work(run)
		self.assertEqual(
			self.events(),
			[
				batch_rules.progress(run, 0, 3, False),
				# Blocked first, then ready, then nothing open: the order of the overview, each customer named.
				batch_rules.progress(run, 1, 3, False, self.other_customer, Outcome.BLOCKED),
				batch_rules.progress(run, 2, 3, False, self.customer, Outcome.DRAFT_CREATED),
				batch_rules.progress(run, 3, 3, False, self.third_customer, Outcome.NOTHING_OPEN),
				batch_rules.progress(run, 3, 3, True),
			],
		)
		calls = [call for call in self.publish.call_args_list if call.args[:1] == (api_contract.BATCH_EVENT,)]
		self.assertTrue(all(call.kwargs.get("after_commit") is True for call in calls))
		# The messages naming customers go to the person who started the run, who is the one the job runs as here;
		# any other user of the page gets the same event with the counts alone (test_user_permissions).
		others = {call.kwargs["user"] for call in calls} - {"Administrator"}
		self.assertTrue(
			all(
				tuple(call.args[1]) == ("run", "done", "total", "finished")
				for call in calls
				if call.kwargs["user"] in others
			)
		)

	def test_a_second_start_while_a_run_is_queued_or_running_is_refused(self):
		first = self.start()
		with patch("frappe.utils.background_jobs.is_job_enqueued", return_value=True):
			with self.assertRaises(frappe.ValidationError) as same:
				self.start()
			frappe.clear_messages()
			frappe.db.set_value(DOCTYPE, first, "state", RunState.RUNNING.value, update_modified=False)
			# A period that only overlaps November and still holds a ready entry, so the overlap is what refuses.
			with self.assertRaises(frappe.ValidationError) as overlapping:
				self.start(month=None, first="2026-11-04", last="2026-12-03")
		frappe.clear_messages()
		self.assertIn(first, str(same.exception))
		self.assertIn(first, str(overlapping.exception))
		self.assertEqual(frappe.db.count(DOCTYPE), 1)
		self.enqueue.assert_called_once()

	def test_a_run_whose_job_died_is_closed_on_the_next_start(self):
		first = self.start()
		# The worker was killed: the queue no longer holds the job, and the run has not been written since.
		frappe.db.set_value(
			DOCTYPE,
			first,
			{"state": RunState.RUNNING.value, "modified": now_datetime() - timedelta(minutes=10)},
			update_modified=False,
		)
		with patch("frappe.utils.background_jobs.is_job_enqueued", return_value=False):
			second = self.start()
		self.assertNotEqual(second, first)
		self.assertEqual(frappe.db.get_value(DOCTYPE, first, "state"), RunState.FINISHED_WITH_ERRORS)
		self.assertEqual(frappe.db.get_value(DOCTYPE, second, "state"), RunState.QUEUED)

	def dead(self, run: str):
		"""The worker was killed: the run is still running, unwritten for ten minutes, and the queue lost its job."""
		frappe.db.set_value(
			DOCTYPE,
			run,
			{"state": RunState.RUNNING.value, "modified": now_datetime() - timedelta(minutes=10)},
			update_modified=False,
		)

	def test_the_scheduler_closes_a_dead_run(self):
		run = self.start()
		self.dead(run)
		with patch("frappe.utils.background_jobs.is_job_enqueued", return_value=False):
			batch.close_stale_runs()
		self.assertEqual(frappe.db.get_value(DOCTYPE, run, "state"), RunState.FINISHED_WITH_ERRORS)
		self.assertIn(batch.CLOSE_STALE, hooks.scheduler_events["cron"]["*/15 * * * *"])
		self.assertEqual(batch.CLOSE_STALE, "stempelwerk.billing.batch.close_stale_runs")

	def test_the_scheduler_leaves_a_live_run_alone(self):
		run = self.start()
		with patch("frappe.utils.background_jobs.is_job_enqueued", return_value=True):
			batch.close_stale_runs()
		self.assertEqual(frappe.db.get_value(DOCTYPE, run, "state"), RunState.QUEUED)

	def test_a_run_closed_meanwhile_is_not_closed_twice(self):
		run = self.start()
		self.dead(run)
		stale = frappe._dict(
			name=run, state=RunState.RUNNING.value, modified=now_datetime() - timedelta(minutes=10)
		)
		frappe.db.set_value(DOCTYPE, run, "state", RunState.FINISHED_WITH_ERRORS.value, update_modified=False)
		# The list was read before another request closed the run; the close reads the state again under its lock.
		with (
			patch("frappe.get_all", return_value=[stale]),
			patch("frappe.utils.background_jobs.is_job_enqueued", return_value=False),
		):
			batch.close_stale_runs()
		self.assertEqual(frappe.db.get_value(DOCTYPE, run, "state"), RunState.FINISHED_WITH_ERRORS)

	def test_reading_a_dead_run_writes_nothing_the_scheduler_closes_it(self):
		"""batch_status and batch_runs are GET requests, which Frappe rolls back (frappe/app.py:445), so they only
		read; the run shows running until the scheduler entry has closed it."""
		run = self.start()
		self.dead(run)
		with patch("frappe.utils.background_jobs.is_job_enqueued", return_value=False):
			self.assertEqual(api.batch_status(run=run)["run"]["state"], RunState.RUNNING)
			self.assertEqual(api.batch_runs()["runs"][0]["state"], RunState.RUNNING)
			batch.close_stale_runs()
			self.assertEqual(api.batch_status(run=run)["run"]["state"], RunState.FINISHED_WITH_ERRORS)

	def test_a_run_with_no_ready_customer_is_refused_and_not_recorded(self):
		with self.assertRaises(frappe.ValidationError):
			self.start(month="2026-09")
		frappe.clear_messages()
		self.assertEqual(frappe.db.count(DOCTYPE), 0)
		self.enqueue.assert_not_called()

	def test_a_job_whose_run_is_no_longer_queued_does_nothing(self):
		run = self.start()
		frappe.db.set_value(DOCTYPE, run, "state", RunState.FINISHED_WITH_ERRORS.value)
		self.work(run)
		self.assertEqual(self.new_invoices(), [])
		self.assertEqual(self.rows(run), {})


class TestBatchRefusals(BatchCase):
	"""Two ready customers, the ground of DraftCase as it is."""

	def test_a_customer_refused_for_a_missing_rate_is_skipped_and_the_other_still_gets_its_draft(self):
		log = self.timesheet(self.a1).time_logs[0].name
		frappe.db.set_value("Timesheet Detail", log, "billing_rate", 0)
		run = self.start()
		self.work(run)
		rows = self.rows(run)
		self.assertEqual(
			(rows[self.customer]["outcome"], rows[self.customer]["reason_code"]), (Outcome.NO_RATE, "no_rate")
		)
		self.assertEqual(rows[self.other_customer]["outcome"], Outcome.DRAFT_CREATED)
		self.assertEqual(self.new_invoices(), [rows[self.other_customer]["invoice"]])
		self.assertEqual(frappe.db.get_value(DOCTYPE, run, "state"), RunState.FINISHED)
		# The skipped customer's entries stay drafts: nothing of a refused draft is kept.
		self.assertEqual((self.docstatus(self.a1), self.docstatus(self.a2)), (0, 0))

	def test_a_failure_in_one_customer_is_recorded_and_the_run_finishes_with_errors(self):
		original = drafts.create_draft

		def failing(customer, *args):
			if customer == self.customer:
				raise RuntimeError("invented failure deep inside ERPNext")
			return original(customer, *args)

		run = self.start()
		with patch.object(drafts, "create_draft", side_effect=failing), patch("frappe.log_error") as log:
			self.work(run)
		rows = self.rows(run)
		self.assertEqual(
			(
				rows[self.customer]["outcome"],
				rows[self.customer]["reason_code"],
				rows[self.customer]["invoice"],
			),
			(Outcome.FAILED, batch_rules.UNEXPECTED_ERROR, None),
		)
		# The stored text is the app's own, never the message of the error, which may name a person.
		self.assertNotIn("invented failure", rows[self.customer]["reason_text"])
		self.assertEqual(rows[self.other_customer]["outcome"], Outcome.DRAFT_CREATED)
		self.assertEqual(self.new_invoices(), [rows[self.other_customer]["invoice"]])
		doc = frappe.get_doc(DOCTYPE, run)
		self.assertEqual(
			(doc.state, doc.failed_count, doc.drafts_count), (RunState.FINISHED_WITH_ERRORS, 1, 1)
		)
		log.assert_called_once()
		self.assertEqual(self.events()[-1], batch_rules.progress(run, 2, 2, True))

		# The retry works the failed customer alone, now without the failure, in place of its row.
		self.publish.reset_mock()
		self.assertEqual(api.retry_batch(run=run), {"run": run})
		self.assertEqual(frappe.db.get_value(DOCTYPE, run, "state"), RunState.RUNNING)
		self.assertEqual(self.enqueue.call_args.kwargs.get("retry"), True)
		batch.job(run=run, retry=True)
		rows = self.rows(run)
		self.assertEqual(
			{customer: row["outcome"] for customer, row in rows.items()},
			{self.customer: Outcome.DRAFT_CREATED, self.other_customer: Outcome.DRAFT_CREATED},
		)
		self.assertEqual(frappe.db.get_value(DOCTYPE, run, "state"), RunState.FINISHED)
		self.assertEqual(
			self.events(),
			[
				batch_rules.progress(run, 0, 1, False),
				batch_rules.progress(run, 1, 1, False, self.customer, Outcome.DRAFT_CREATED),
				batch_rules.progress(run, 1, 1, True),
			],
		)
		# A finished run has nothing to retry.
		with self.assertRaises(frappe.ValidationError):
			api.retry_batch(run=run)
		frappe.clear_messages()

	def test_each_customer_is_committed_as_it_is_done(self):
		run = self.start()
		self.work(run)
		# Once when the run starts, once per customer, so a crash in the middle keeps what was done.
		self.assertEqual(self.commit.call_count, 3)

	def test_a_user_who_may_not_create_invoices_is_refused(self):
		with patch("frappe.has_permission", return_value=False), self.assertRaises(frappe.PermissionError):
			batch.start(calendar_month(2026, 11), RoundingRule.FIFTEEN, Grouping.PROJECT)
		frappe.clear_messages()
		self.assertEqual(frappe.db.count(DOCTYPE), 0)
		self.enqueue.assert_not_called()

	def test_a_refused_activity_report_fails_the_customer_under_its_own_code_and_sentence(self):
		unexpected = batch._reason(batch_rules.UNEXPECTED_ERROR)
		sentences = {
			code: batch._reason(code.value) for code in (DraftRefusal.REPORT_DIFFERS, DraftRefusal.NO_REPORT)
		}
		self.assertNotIn(unexpected, sentences.values())
		self.assertEqual(len(set(sentences.values())), 2)
		original = drafts.create_draft

		def refusing(customer, *args):
			if customer == self.customer:
				error = frappe.ValidationError("invented: the report could not be made")
				error.refusal = DraftRefusal.NO_REPORT.value
				raise error
			return original(customer, *args)

		run = self.start()
		with patch.object(drafts, "create_draft", side_effect=refusing), patch("frappe.log_error") as log:
			self.work(run)
		row = self.rows(run)[self.customer]
		self.assertEqual(
			(row["outcome"], row["reason_code"], row["invoice"]),
			(Outcome.FAILED, DraftRefusal.NO_REPORT.value, None),
		)
		self.assertEqual(row["reason_text"], sentences[DraftRefusal.NO_REPORT])
		# A refusal the app names is no unexpected error, so nothing goes to the Error Log.
		log.assert_not_called()

	def test_start_retry_and_undo_lock_the_company_row_before_they_close_dead_runs(self):
		order = []
		lock = patch.object(batch, "_lock_company", side_effect=lambda company: order.append("company"))
		close = patch.object(batch, "_close_stale", side_effect=lambda: order.append("dead runs"))
		with lock, close:
			run = self.start()
		self.assertEqual(order, ["company", "dead runs"])
		order.clear()
		# The run is still queued, so the retry is refused, after both locks were taken in the one order.
		with lock, close, self.assertRaises(frappe.ValidationError):
			batch.retry(run)
		frappe.clear_messages()
		self.assertEqual(order, ["company", "dead runs"])
		order.clear()
		with lock, close:
			batch.undo(run)
		self.assertEqual(order, ["company", "dead runs"])

	def test_a_start_locks_the_company_then_reads_overlapping_runs_with_a_lock_then_inserts(self):
		# Under REPEATABLE READ a plain read sees the snapshot of the request's first read, taken before the wait on
		# the Company lock; only a locking read sees a run another start committed meanwhile.
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql:
			self.start()
		statements = [str(call.args[0]).lower() for call in sql.call_args_list if call.args]

		def first(found) -> int:
			return next(index for index, statement in enumerate(statements) if found(statement))

		company = first(lambda statement: "`tabcompany`" in statement and "for update" in statement)
		runs = first(
			lambda statement: (
				"`tabbilling run`" in statement and "from_date" in statement and "for update" in statement
			)
		)
		insert = first(lambda statement: statement.lstrip().startswith("insert into `tabbilling run`"))
		self.assertLess(company, runs)
		self.assertLess(runs, insert)

	def test_a_run_whose_company_is_gone_or_empty_is_read_undone_and_retried_by_no_one(self):
		run = self.start()
		for company in ("Invented Company That Was Deleted", ""):
			frappe.db.set_value(DOCTYPE, run, "company", company, update_modified=False)
			for call in (api.batch_status, api.undo_batch, api.retry_batch):
				with self.assertRaises(frappe.PermissionError, msg=f"{call.__name__} {company!r}"):
					call(run=run)
				frappe.clear_messages()
