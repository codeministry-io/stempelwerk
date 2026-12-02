"""Billing runs: one draft for every ready customer of a period, as a background job, and undoing a run.

`start` records a queued run and queues its job; `job` is what the worker runs; `undo` deletes the drafts of a run.
Every decision that needs no site lives in stempelwerk.billing.batch_rules and stempelwerk.billing.run_rules, and
the run is written only through the functions of its controller. Nothing here submits an invoice: each draft is
made by stempelwerk.billing.drafts.create_draft, which creates drafts only. Frappe is imported inside each function,
so the pure modules of the package stay importable without a bench.

Whose job it is: frappe.enqueue stores the session user with the job ("user": frappe.session.user,
frappe/utils/background_jobs.py:179 at v16.61.0) and the worker sets that user before it calls the method
(execute_job, :251-252), so the drafts are created as the person who started the run, with their permissions, and
are theirs.

One run at a time: a start reads the Company row of the run with a row lock, held until its request commits, so two
starts at the same moment are worked one after the other and the second sees the first run. A run of an overlapping
period that is queued or running refuses the start, unless batch_rules.is_stale finds it dead: such a run is closed
as finished with errors first, its rows saying how far it got.

Transactions: the job commits once the run is running and then after each customer, so a run that dies in the
middle keeps every draft it made, each with its row; each customer is worked in a savepoint of its own, so a failure
rolls back that customer alone. Frappe's runner commits what is left when the job returns
(execute_job, :296-305), which is the end of the run.
"""

from stempelwerk.api_contract import BATCH_EVENT, BatchStarted, UndoResult
from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import Period
from stempelwerk.billing.rounding import RoundingRule
from stempelwerk.billing.run_rules import SKIP_REASONS, RunState

JOB_METHOD = "stempelwerk.billing.batch.job"
_SAVEPOINT = "stempelwerk_batch_customer"
ERROR_TITLE = "Stempelwerk billing run"
# The states of a run whose job may still write to it.
_OPEN = (RunState.QUEUED.value, RunState.RUNNING.value)


def start(period: Period, rule: RoundingRule, grouping: Grouping) -> BatchStarted:
	"""Record a billing run and queue it; its progress is published to the users of the billing page and to the
	current user as stempelwerk.api_contract.BATCH_EVENT."""
	import frappe
	from frappe import _

	from stempelwerk.billing import batch_rules, site
	from stempelwerk.stempelwerk.doctype.billing_run import billing_run as records

	# The run creates invoices as this user; the page's access check ran already, this is the right the work needs.
	if not frappe.has_permission("Sales Invoice", "create"):
		frappe.throw(
			_("You may not create Sales Invoices, so you cannot start a billing run."), frappe.PermissionError
		)
	# A run with nothing to do is refused rather than recorded: it would only add an empty row to the list of runs.
	if not site.overview(period, rule, grouping).totals.ready:
		frappe.throw(
			_("No customer is ready to bill in this period, so no billing run was started."),
			title=_("Billing run not started"),
		)
	company = frappe.db.get_single_value(site.SETTINGS, "company")
	if not company:
		frappe.throw(
			_("The Stempelwerk Settings name no company, so no billing run can start."),
			title=_("Billing run not started"),
		)
	frappe.db.get_value("Company", company, "name", for_update=True)
	_close_stale()
	running = frappe.get_all(
		records.DOCTYPE,
		filters={
			"state": ["in", list(_OPEN)],
			"from_date": ["<=", period.last],
			"to_date": [">=", period.first],
		},
		pluck="name",
		order_by="creation asc",
		limit=1,
	)
	if running:
		frappe.throw(
			_("The billing run {0} covers part of this period and has not ended yet.").format(
				frappe.bold(running[0])
			),
			title=_("Billing run not started"),
		)
	name = records.create_run(period=period, rounding=rule, grouping=grouping, company=company)
	# After the commit only: the worker must find the run when it starts.
	frappe.enqueue(
		JOB_METHOD,
		queue="long",
		timeout=batch_rules.JOB_TIMEOUT,
		job_id=batch_rules.job_id(name),
		deduplicate=True,
		enqueue_after_commit=True,
		run=name,
	)
	return BatchStarted(run=name)


def _close_stale() -> None:
	"""Close every queued or running run whose job is dead, by the rule of batch_rules.is_stale."""
	import frappe
	from frappe.utils import get_datetime, now_datetime
	from frappe.utils.background_jobs import is_job_enqueued

	from stempelwerk.billing import batch_rules
	from stempelwerk.stempelwerk.doctype.billing_run import billing_run as records

	now = now_datetime()
	for run in frappe.get_all(
		records.DOCTYPE, filters={"state": ["in", list(_OPEN)]}, fields=["name", "state", "modified"]
	):
		if batch_rules.is_stale(
			run.state,
			job_alive=bool(is_job_enqueued(batch_rules.job_id(run.name))),
			last_write=get_datetime(run.modified),
			now=now,
			limit=batch_rules.STALE_AFTER,
			grace=batch_rules.QUEUE_GRACE,
		):
			records.move_state(run.name, RunState.FINISHED_WITH_ERRORS)


def _commit() -> None:
	"""Keep what the run did so far. Its own function so that a bench test, which runs the job inside its
	transaction, can keep everything in that transaction."""
	import frappe

	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- a run keeps each customer's draft as it is made


def job(run: str) -> None:
	"""The queued run: work the customers of the overview in its order, record each outcome, publish progress, and
	finish the run in the state its rows call for."""
	import frappe
	from frappe.utils import getdate

	from stempelwerk.billing import site
	from stempelwerk.stempelwerk.doctype.billing_run import billing_run as records

	doc = frappe.get_doc(records.DOCTYPE, run)
	# Closed as dead meanwhile, or worked already by a job queued twice: nothing more to do.
	if doc.state != RunState.QUEUED:
		return
	period = Period(getdate(doc.from_date), getdate(doc.to_date))
	rule, grouping = RoundingRule(doc.rounding), Grouping(doc.grouping)
	records.move_state(run, RunState.RUNNING)
	_commit()
	try:
		rows = site.overview(period, rule, grouping).rows
	except Exception:
		# The overview could not be read, so no customer was touched; the run ends with errors and no rows.
		frappe.clear_messages()
		frappe.log_error(title=ERROR_TITLE)
		records.move_state(run, RunState.FINISHED_WITH_ERRORS)
		_publish(run, 0, 0, True, doc.started_by)
		return
	total = len(rows)
	_publish(run, 0, total, False, doc.started_by)
	for done, row in enumerate(rows, start=1):
		_work(run, row, period, rule, grouping)
		_commit()
		_publish(run, done, total, False, doc.started_by)
	records.finish_run(run)
	_publish(run, total, total, True, doc.started_by)


def _work(run: str, row, period: Period, rule: RoundingRule, grouping: Grouping) -> None:
	"""One customer of the overview: skipped by its status, or its draft created and recorded in one savepoint; a
	refused or failed draft is rolled back alone and recorded with its reason."""
	import frappe

	from stempelwerk.billing import batch_rules, drafts
	from stempelwerk.billing.run_rules import CustomerOutcome, Outcome, shorten
	from stempelwerk.stempelwerk.doctype.billing_run import billing_run as records

	# The figures of the overview, which create_draft checks the draft against before it keeps it: for a draft what
	# it bills, for a skip or failure what was left open.
	figures = {
		"amount": row.amount,
		"hours": batch_rules.hours(row.duration.billed),
		"entries": row.billed,
	}
	left_open = {**figures, "entries": row.entries}
	skip = batch_rules.skip_for(row.status, row.no_rate)
	if skip is not None:
		code = SKIP_REASONS[skip]
		records.record_outcome(
			run, CustomerOutcome(row.customer, skip, reason_text=shorten(_reason(code)), **left_open)
		)
		return
	frappe.db.savepoint(_SAVEPOINT)
	try:
		draft = drafts.create_draft(row.customer, period, rule, grouping)
		records.record_outcome(
			run, CustomerOutcome(row.customer, Outcome.DRAFT_CREATED, invoice=draft.invoice, **figures)
		)
	except Exception as error:
		frappe.db.rollback(save_point=_SAVEPOINT)
		# A refusal leaves its message behind, and it may name people; the row keeps the app's own text instead.
		frappe.clear_messages()
		refusal = getattr(error, "refusal", None)
		if refusal is None:
			frappe.log_error(title=ERROR_TITLE)
		outcome, code = batch_rules.classify(refusal)
		records.record_outcome(
			run,
			CustomerOutcome(
				row.customer,
				outcome,
				reason_code=code,
				reason_text=shorten(_reason(code)),
				**left_open,
			),
		)
		return
	frappe.db.release_savepoint(_SAVEPOINT)


def _reason(code: str) -> str:
	"""The short text a row keeps for a customer that got no draft: the app's own words, never a message that may
	name a person."""
	from frappe import _

	match code:
		case "blocked":
			return _("Some entries of this customer are not mapped yet.")
		case "nothing_open":
			return _("Nothing billable is open for this customer in the period.")
		case "no_rate":
			return _("An entry of this customer has no rate.")
		case "settings_incomplete":
			return _("The Stempelwerk Settings lack what an invoice needs.")
		case "already_billed":
			return _("Some entries are already on another invoice.")
		case "timesheet_not_submittable":
			return _("A Timesheet of this customer cannot be submitted.")
		case "no_fiscal_year":
			return _("There is no fiscal year for today.")
		case "no_price_list":
			return _("No selling price list is set up.")
		case "price_list_currency":
			return _("The selling price list is in another currency than the company.")
		case "invoice_refused":
			return _("ERPNext did not accept the invoice draft.")
		case "draft_differs":
			return _("ERPNext would store the draft otherwise than the preview shows it.")
		case _:
			return _("The draft stopped at an unexpected error; the Error Log has the details.")


def _publish(run: str, done: int, total: int, finished: bool, starter: str | None) -> None:
	"""Send the progress to every user of the billing page and to the person who started the run, as the fetch
	does: a page open elsewhere would otherwise show a run that never moves. after_commit holds each message until
	what it reports is committed, so a page that reloads on it reads the stored rows."""
	import frappe
	from frappe.utils.user import get_users_with_role

	from stempelwerk.api import PAGE_ROLES
	from stempelwerk.billing import batch_rules

	message = batch_rules.progress(run, done, total, finished)
	users = {user for role in PAGE_ROLES for user in get_users_with_role(role)}
	if starter and starter != "Guest":
		users.add(starter)
	for user in sorted(users):
		frappe.publish_realtime(BATCH_EVENT, message, user=user, after_commit=True)


def undo(run: str) -> UndoResult:
	"""Delete the drafts of the run and free their entries, unless an invoice of the run has been submitted.

	The drafts are deleted with the user's own right to delete Sales Invoices. A draft a person has edited since is
	still a draft and is deleted with the others: the run created it, and the undo takes back the run. A draft that
	was deleted by hand before is left as it is. The Timesheets stay submitted, as ERPNext keeps them, and are open
	again on the billing page (see stempelwerk.billing.drafts)."""
	import frappe
	from frappe import _

	from stempelwerk.billing.run_rules import UndoRefusal
	from stempelwerk.stempelwerk.doctype.billing_run import billing_run as records

	if not frappe.has_permission("Sales Invoice", "delete"):
		frappe.throw(
			_("You may not delete Sales Invoices, so you cannot undo a billing run."), frappe.PermissionError
		)
	if not frappe.db.exists(records.DOCTYPE, run):
		frappe.throw(
			_("The billing run {0} does not exist.").format(frappe.bold(run)), frappe.DoesNotExistError
		)
	decision = records.undo_decision(run)
	if decision.refusal is UndoRefusal.INVOICE_SUBMITTED:
		return UndoResult(run=run, deleted=(), blocked_by=decision.blocking_invoice)
	if decision.refusal is UndoRefusal.ALREADY_UNDONE:
		frappe.throw(_("The billing run {0} has been undone already.").format(frappe.bold(run)))
	if not decision.allowed:
		frappe.throw(
			_("The billing run {0} has not ended yet, so it cannot be undone.").format(frappe.bold(run))
		)
	# An invoice submitted since the decision was read refuses its deletion, and the request rolls back whole.
	for invoice in decision.to_delete:
		frappe.delete_doc("Sales Invoice", invoice)
	records.move_state(run, RunState.UNDONE)
	return UndoResult(run=run, deleted=decision.to_delete, blocked_by=None)
