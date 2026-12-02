"""Billing runs: one draft for every ready customer of a period, as a background job, and undoing a run.

`start` records a queued run and queues its job; `job` is what the worker runs; `undo` deletes the drafts of a run.
Every decision that needs no site lives in stempelwerk.billing.batch_rules and stempelwerk.billing.run_rules, and
the run is written only through the functions of its controller. Nothing here submits an invoice: each draft is
made by stempelwerk.billing.drafts.create_draft, which creates drafts only. Frappe is imported inside each function,
so the pure modules of the package stay importable without a bench.

Whose job it is: frappe.enqueue stores the session user with the job ("user": frappe.session.user,
frappe/utils/background_jobs.py:179 at v16.61.0) and the worker sets that user before it calls the method
(execute_job, :251-252), so the drafts are created as the person who started the run, with their permissions, and
are theirs. The overview the job works through is read with the same permissions (stempelwerk.billing.site), so a
run covers only the customers whose Timesheets its starter may read, and a retry only the failed customers the
person retrying may read. A customer with open entries the person may not read is blocked in that overview and
skipped as such (hidden_entries), so a run never bills part of a customer's work.

Who sees a run: batch_status and batch_runs show only the runs the user may read (Billing Run's own permissions,
with User Permissions on its Company), and inside a run only the rows of customers the user may read. A run is
undone or retried only by someone who may read every customer it would act on (run_rules.undo_for_reader,
run_rules.retry_refusal): anyone else would delete or work customers they cannot see. The progress event names
customers, so its full message goes only to the person the job runs as and to the person who started the run; every
other user of the page who may read the run gets the same event with the counts alone, and their page reloads
batch_status. A customer deleted since the run (hooks.py lets a Billing Run keep its name) hides nothing from anyone:
it never refuses a retry or an undo, and a retry records it as having nothing open.

One run at a time: a start reads the Company row of the run with a row lock, held until its request commits, so two
starts at the same moment are worked one after the other, and it reads the runs of an overlapping period with a
locking read after that, so the second sees the first run (_refuse_overlap). A run of an overlapping
period that is queued or running refuses the start, unless batch_rules.is_stale finds it dead: such a run is closed
as finished with errors first, its rows saying how far it got. start, retry and undo take their locks in one order,
the Company row first and the rows of dead runs after it (_lock_company, then _close_stale), so two of them never
wait for each other's lock in a circle.

Transactions: the job commits once the run is running and then after each customer, so a run that dies in the
middle keeps every draft it made, each with its row; each customer is worked in a savepoint of its own, so a failure
rolls back that customer alone. Frappe's runner commits what is left when the job returns
(execute_job, :296-305), which is the end of the run.
"""

from stempelwerk.api_contract import (
	BATCH_EVENT,
	MAX_RUNS,
	BatchStarted,
	RunListRow,
	RunStatus,
	RunSummary,
	UndoResult,
)
from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import Period
from stempelwerk.billing.rounding import RoundingRule
from stempelwerk.billing.run_rules import SKIP_REASONS, RunState

JOB_METHOD = "stempelwerk.billing.batch.job"
# The scheduler entry of hooks.py that closes dead runs, so a run whose worker died does not show running for ever.
CLOSE_STALE = "stempelwerk.billing.batch.close_stale_runs"
_SAVEPOINT = "stempelwerk_batch_customer"
ERROR_TITLE = "Stempelwerk billing run"
# The states of a run whose job may still write to it.
_OPEN = (RunState.QUEUED.value, RunState.RUNNING.value)


def start(period: Period, rule: RoundingRule, grouping: Grouping) -> BatchStarted:
	"""Record a billing run and queue it; its progress is published to the current user, who starts it, as
	stempelwerk.api_contract.BATCH_EVENT."""
	import frappe
	from frappe import _

	from stempelwerk.billing import site
	from stempelwerk.stempelwerk.doctype.billing_run import billing_run as records

	# The run creates invoices as this user; the page's access check ran already, this is the right the work needs.
	if not frappe.has_permission("Sales Invoice", "create"):
		frappe.throw(
			_("You may not create Sales Invoices, so you cannot start a billing run."), frappe.PermissionError
		)
	company = frappe.db.get_single_value(site.SETTINGS, "company")
	if not company:
		frappe.throw(
			_("The Stempelwerk Settings name no company, so no billing run can start."),
			title=_("Billing run not started"),
		)
	# The Company row first, then dead runs closed, before every check below, so that they see dead runs as closed.
	# A refusal below rolls this request back, closing included; the scheduler entry (close_stale_runs) keeps the
	# close in that case.
	_lock_company(company)
	_close_stale()
	# A run with nothing to do is refused rather than recorded: it would only add an empty row to the list of runs.
	if not site.overview(period, rule, grouping).totals.ready:
		frappe.throw(
			_("No customer is ready to bill in this period, so no billing run was started."),
			title=_("Billing run not started"),
		)
	_refuse_overlap(period)
	name = records.create_run(period=period, rounding=rule, grouping=grouping, company=company)
	_enqueue(name)
	return BatchStarted(run=name)


def _lock_company(company: str) -> None:
	"""Lock the Company row of the run until the request commits: the first lock start, retry and undo take, before
	_close_stale locks the rows of dead runs. One order everywhere, so two requests never deadlock."""
	import frappe

	frappe.db.get_value("Company", company, "name", for_update=True)


def _refuse_overlap(period: Period) -> None:
	"""Refuse when a run of an overlapping period is queued or running; the caller closed the dead ones first.

	A locking read, taken after the Company lock: Frappe sets no isolation level for MariaDB
	(frappe/database/mariadb/database.py at v16.61.0 names none), so InnoDB's default REPEATABLE READ holds, and a
	plain read sees the snapshot of the request's first read, taken before the wait on the Company lock, without the
	run a second start committed meanwhile. A locking read sees the newest committed rows ("Locking Reads" in the
	MariaDB and MySQL InnoDB manuals). frappe.get_all takes no for_update (frappe/model/db_query.py at v16.61.0);
	frappe.db.get_values does (frappe/database/database.py:614-633 at v16.61.0)."""
	import frappe
	from frappe import _

	from stempelwerk.stempelwerk.doctype.billing_run import billing_run as records

	running = frappe.db.get_values(
		records.DOCTYPE,
		filters={
			"state": ["in", list(_OPEN)],
			"from_date": ["<=", period.last],
			"to_date": [">=", period.first],
		},
		fieldname="name",
		order_by="creation asc",
		limit=1,
		pluck=True,
		for_update=True,
	)
	if running:
		frappe.throw(
			_("The billing run {0} covers part of this period and has not ended yet.").format(
				frappe.bold(running[0])
			),
			title=_("Billing run not started"),
		)


def _enqueue(run: str, retry: bool = False) -> None:
	"""Queue the job of a run, a fresh one or a retry, under the one job id of the run. After the commit only: the
	worker must find the run in the state the request left it in."""
	import frappe

	from stempelwerk.billing import batch_rules

	frappe.enqueue(
		JOB_METHOD,
		queue="long",
		timeout=batch_rules.JOB_TIMEOUT,
		job_id=batch_rules.job_id(run),
		deduplicate=True,
		enqueue_after_commit=True,
		run=run,
		**({"retry": True} if retry else {}),
	)


def retry(run: str) -> BatchStarted:
	"""Work the failed customers of a run that finished with errors again, each recorded in place of its failed row
	(run_rules.record). The rules of a start hold: the right to create invoices, the row lock on the run's company,
	dead runs closed first, no overlapping run queued or running. The run moves back to running in this request, so
	that from now on a start of an overlapping period sees it and a lost job is found by batch_rules.is_stale as for
	any running run; the job is the same job, told to retry."""
	import frappe
	from frappe import _
	from frappe.utils import getdate

	from stempelwerk.billing.run_rules import RetryRefusal, failed_customers, retry_refusal
	from stempelwerk.stempelwerk.doctype.billing_run import billing_run as records

	if not frappe.has_permission("Sales Invoice", "create"):
		frappe.throw(
			_("You may not create Sales Invoices, so you cannot start a billing run."), frappe.PermissionError
		)
	_refuse_unknown(run)
	_refuse_unreadable(run)
	# The one order of start and undo: the Company row first, then dead runs closed.
	_lock_company(frappe.db.get_value(records.DOCTYPE, run, "company"))
	_close_stale()
	doc = frappe.get_doc(records.DOCTYPE, run)
	outcomes = doc.outcomes()
	failed = failed_customers(outcomes)
	refusal = retry_refusal(doc.state, outcomes, len(_hidden(failed)))
	if refusal is RetryRefusal.NOT_ALL_VISIBLE:
		frappe.throw(
			_(
				"The billing run {0} failed for a customer you may not read, so only someone who may read every failed customer can retry it."
			).format(frappe.bold(run)),
			frappe.PermissionError,
			title=_("Billing run not retried"),
		)
	if refusal is RetryRefusal.NOT_FINISHED_WITH_ERRORS:
		frappe.throw(
			_("Only a billing run that finished with errors can be retried."),
			title=_("Billing run not retried"),
		)
	if refusal is RetryRefusal.NOTHING_FAILED:
		frappe.throw(
			_("The billing run {0} has no failed customer to retry.").format(frappe.bold(run)),
			title=_("Billing run not retried"),
		)
	_refuse_overlap(Period(getdate(doc.from_date), getdate(doc.to_date)))
	records.move_state(run, RunState.RUNNING)
	_enqueue(run, retry=True)
	return BatchStarted(run=run)


def _hidden(customers, readable=None) -> frozenset[str]:
	"""The customers the session user may not read among those that still exist (run_rules.hidden_customers): a
	customer deleted since the run hides nothing and is left to the job, which records it as having nothing open
	(_gone). One query for existence; `readable` when the caller has read site.readable_customers already."""
	from stempelwerk.billing import site
	from stempelwerk.billing.run_rules import hidden_customers

	wanted = set(customers)
	if readable is None:
		readable = site.readable_customers(wanted)
	return hidden_customers(wanted, site.existing_customers(wanted), readable)


def _refuse_unknown(run: str) -> None:
	import frappe
	from frappe import _

	from stempelwerk.stempelwerk.doctype.billing_run import billing_run as records

	if not frappe.db.exists(records.DOCTYPE, run):
		frappe.throw(
			_("The billing run {0} does not exist.").format(frappe.bold(run)), frappe.DoesNotExistError
		)


def _refuse_unreadable(run: str) -> None:
	"""Refuse a run the user may not read: they need the right to read billing runs and the right to read the
	company of this one, so a User Permission on Company keeps another company's runs from them. The run is not
	checked as a whole document, because Frappe then also applies User Permissions to the customers in its rows,
	and a user restricted to one customer could open no run that billed anyone else; such a user reads the run and
	sees the rows of their own customers only (site.readable_customers)."""
	import frappe
	from frappe import _

	from stempelwerk.stempelwerk.doctype.billing_run import billing_run as records

	if not _reads_runs_of(frappe.db.get_value(records.DOCTYPE, run, "company")):
		frappe.throw(
			_("You may not read the billing run {0}.").format(frappe.bold(run)), frappe.PermissionError
		)


def _reads_runs_of(company: str | None, user: str | None = None) -> bool:
	"""Whether `user`, the session user by default, may read the runs of `company`: the right to read billing runs and
	the right to read that company. A run without a company, or with one that no longer exists, is readable by no
	one (fail closed)."""
	import frappe

	from stempelwerk.stempelwerk.doctype.billing_run import billing_run as records

	return bool(
		frappe.has_permission(records.DOCTYPE, "read", user=user)
		and company
		and frappe.db.exists("Company", company)
		and frappe.has_permission("Company", "read", doc=company, user=user)
	)


def close_stale_runs() -> None:
	"""The scheduler entry (hooks.py): close dead runs for the pages that only read them. batch_status and batch_runs
	are GET requests, and Frappe rolls a GET request back instead of committing it (after_request in frappe/app.py:445
	at v16.61.0), so a close there would not last; the scheduler's runner commits after the method returns."""
	_close_stale()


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
		stale = batch_rules.is_stale(
			run.state,
			job_alive=bool(is_job_enqueued(batch_rules.job_id(run.name))),
			last_write=get_datetime(run.modified),
			now=now,
			limit=batch_rules.STALE_AFTER,
			grace=batch_rules.QUEUE_GRACE,
		)
		# Read again under the row lock: another request or the scheduler may have closed it since the list.
		if stale and frappe.db.get_value(records.DOCTYPE, run.name, "state", for_update=True) in _OPEN:
			records.move_state(run.name, RunState.FINISHED_WITH_ERRORS)


def _commit() -> None:
	"""Keep what the run did so far. Its own function so that a bench test, which runs the job inside its
	transaction, can keep everything in that transaction."""
	import frappe

	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- a run keeps each customer's draft as it is made


def job(run: str, retry: bool = False) -> None:
	"""The queued run: work the customers of the overview in its order, record each outcome, publish progress, and
	finish the run in the state its rows call for. A retry works only the customers whose row failed, in the order
	of the run; a failed customer the overview no longer lists has nothing open any more and is recorded so."""
	import frappe
	from frappe.utils import getdate

	from stempelwerk.billing import site
	from stempelwerk.billing.run_rules import failed_customers
	from stempelwerk.stempelwerk.doctype.billing_run import billing_run as records

	doc = frappe.get_doc(records.DOCTYPE, run)
	# Closed as dead meanwhile, or worked already by a job queued twice: nothing more to do. A retry finds its run
	# running, since the request that queued it moved it there.
	if doc.state != (RunState.RUNNING if retry else RunState.QUEUED):
		return
	period = Period(getdate(doc.from_date), getdate(doc.to_date))
	rule, grouping = RoundingRule(doc.rounding), Grouping(doc.grouping)
	if not retry:
		records.move_state(run, RunState.RUNNING)
		_commit()
	audience = _audience(doc.started_by, doc.company)
	try:
		rows = site.overview(period, rule, grouping).rows
	except Exception:
		# The overview could not be read, so no customer was touched; the run ends with errors, its rows as they were.
		frappe.clear_messages()
		frappe.log_error(title=ERROR_TITLE)
		records.move_state(run, RunState.FINISHED_WITH_ERRORS)
		_publish(run, 0, 0, True, audience)
		return
	work = [(row.customer, row) for row in rows]
	if retry:
		by_customer = {row.customer: row for row in rows}
		failed = failed_customers(doc.outcomes())
		# The job runs as the person retrying: a failed customer they may not read is neither worked nor recorded as
		# having nothing open, which their overview, missing it, would otherwise claim. Its failed row stays. A
		# customer deleted since hides nothing: the overview no longer lists it, so it is recorded by _gone.
		hidden = _hidden(failed)
		work = [(customer, by_customer.get(customer)) for customer in failed if customer not in hidden]
	total = len(work)
	_publish(run, 0, total, False, audience)
	for done, (customer, row) in enumerate(work, start=1):
		outcome = _gone(run, customer) if row is None else _work(run, row, period, rule, grouping)
		_commit()
		_publish(run, done, total, False, audience, customer, outcome)
	records.finish_run(run)
	_publish(run, total, total, True, audience)


def _gone(run: str, customer: str):
	"""A failed customer a retry no longer finds in the overview: its entries were billed or removed meanwhile, so
	nothing is open for it; recorded so in place of its failed row."""
	from stempelwerk.billing.run_rules import CustomerOutcome, Outcome, shorten
	from stempelwerk.stempelwerk.doctype.billing_run import billing_run as records

	records.record_outcome(
		run,
		CustomerOutcome(
			customer, Outcome.NOTHING_OPEN, reason_text=shorten(_reason(SKIP_REASONS[Outcome.NOTHING_OPEN]))
		),
	)
	return Outcome.NOTHING_OPEN


def _work(run: str, row, period: Period, rule: RoundingRule, grouping: Grouping):
	"""One customer of the overview: skipped by its status, or its draft created and recorded in one savepoint; a
	refused or failed draft is rolled back alone and recorded with its reason. Answers the outcome recorded."""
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
		code = batch_rules.skip_code(skip, row.other_company, row.hidden)
		records.record_outcome(
			run,
			CustomerOutcome(
				row.customer, skip, reason_code=code, reason_text=shorten(_reason(code)), **left_open
			),
		)
		return skip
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
		return outcome
	frappe.db.release_savepoint(_SAVEPOINT)
	return Outcome.DRAFT_CREATED


def _reason(code: str) -> str:
	"""The short text a row keeps for a customer that got no draft: the app's own words, never a message that may
	name a person."""
	from frappe import _

	match code:
		case "blocked":
			return _("Some entries of this customer are not mapped yet.")
		case "hidden_entries":
			return _("Some entries of this customer may not be read by the person running the billing run.")
		case "nothing_open":
			return _("Nothing billable is open for this customer in the period.")
		case "no_rate":
			return _("An entry of this customer has no rate.")
		case "other_company":
			return _("Some entries belong to another company than the invoice.")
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
		case "report_differs":
			return _("The activity report read back from the draft does not match the preview.")
		case "no_report":
			return _("The activity report could not be made, so the draft was not kept.")
		case "not_permitted":
			return _("The person who started the run may not change a Timesheet of this customer.")
		case _:
			return _("The draft stopped at an unexpected error; the Error Log has the details.")


def _audience(starter: str | None, company: str | None) -> tuple[frozenset[str], frozenset[str]]:
	"""Who gets the progress of a run, read once per job: first the users the full message goes to, the person the
	job runs as (who started or retried the run, see the module docstring) and the person who started it; then every
	other enabled user with a role of the page who may read the run (_reads_runs_of, the rule batch_status and
	batch_runs apply), who gets the counts alone. A user is found by a Has Role row of the User, as frappe.get_roles
	reads them (frappe/utils/user.py at v16.61.0).

	The right to read is checked per user with frappe.has_permission, since Frappe lists users by role but not by
	User Permission on one document. That is one check per user with a role of the page, a handful to some dozens on
	a site, once per job and not per customer."""
	import frappe

	from stempelwerk.api import PAGE_ROLES

	full = frozenset(user for user in (frappe.session.user, starter) if user and user != "Guest")
	user = frappe.qb.DocType("User")
	role = frappe.qb.DocType("Has Role")
	page_users = (
		frappe.qb.from_(role)
		.join(user)
		.on(user.name == role.parent)
		.select(role.parent)
		.distinct()
		.where(role.parenttype == "User")
		.where(role.role.isin(list(PAGE_ROLES)))
		.where(user.enabled == 1)
		.run(pluck=True)
	)
	others = frozenset(page_users) - full - {"Guest"}
	return full, frozenset(other for other in others if _reads_runs_of(company, other))


def _publish(
	run: str,
	done: int,
	total: int,
	finished: bool,
	audience: tuple[frozenset[str], frozenset[str]],
	customer: str | None = None,
	outcome=None,
) -> None:
	"""Send the progress to the audience of the run (_audience). The message after a customer names it and its
	outcome, and another user of the page may not be allowed to read that customer, so they get the same event with
	the run and its counts alone: their page reloads the run (status), filtered by their own permissions, instead of
	standing still. after_commit holds each message until what it reports is committed, so a page that reloads on it
	reads the stored rows."""
	import frappe

	from stempelwerk.billing import batch_rules

	full, others = audience
	message = batch_rules.progress(run, done, total, finished, customer, outcome)
	for user in sorted(full):
		frappe.publish_realtime(BATCH_EVENT, message, user=user, after_commit=True)
	counts = batch_rules.progress(run, done, total, finished)
	for user in sorted(others):
		frappe.publish_realtime(BATCH_EVENT, counts, user=user, after_commit=True)


def undo(run: str) -> UndoResult:
	"""Delete the drafts of the run and free their entries, unless an invoice of the run has been submitted.

	The drafts are deleted with the user's own right to delete Sales Invoices. A draft a person has edited since is
	still a draft and is deleted with the others: the run created it, and the undo takes back the run. A draft that
	was deleted by hand before is left as it is. The Timesheets stay submitted, as ERPNext keeps them, and are open
	again on the billing page (see stempelwerk.billing.drafts)."""
	import frappe
	from frappe import _

	from stempelwerk.stempelwerk.doctype.billing_run import billing_run as records

	if not frappe.has_permission("Sales Invoice", "delete"):
		frappe.throw(
			_("You may not delete Sales Invoices, so you cannot undo a billing run."), frappe.PermissionError
		)
	_refuse_unknown(run)
	# As batch_status and retry: a run of a company the user may not read is neither shown nor undone by them.
	_refuse_unreadable(run)
	# The one order of start and retry: the Company row first; then a run whose worker died is closed, so that it can
	# be undone instead of being refused as still running.
	_lock_company(frappe.db.get_value(records.DOCTYPE, run, "company"))
	_close_stale()
	decision = _undo_for_user(run, records.undo_decision(run))
	# A submitted invoice, a run still going, a run undone already and a run with drafts of customers the user may not
	# read are states the page shows, not errors; the last is refused before anything is deleted.
	if not decision.allowed:
		return UndoResult.refused(run, decision.refusal, decision.blocking_invoice)
	# An invoice submitted since the decision was read refuses its deletion, and the request rolls back whole.
	for invoice in decision.to_delete:
		frappe.delete_doc("Sales Invoice", invoice)
	records.move_state(run, RunState.UNDONE)
	return UndoResult(run=run, deleted=decision.to_delete, blocked_by=None)


def _undo_for_user(run: str, decision):
	"""The undo decision as the session user may take it (run_rules.undo_for_reader): only someone who may read
	every customer the run made a draft for undoes it, by the same User Permissions the rows of batch_status follow."""
	import frappe

	from stempelwerk.billing.run_rules import Outcome, undo_for_reader
	from stempelwerk.stempelwerk.doctype.billing_run import billing_run as records

	outcomes = frappe.get_doc(records.DOCTYPE, run).outcomes()
	customers = {outcome.customer for outcome in outcomes if outcome.outcome is Outcome.DRAFT_CREATED}
	# A customer deleted since counts as readable: ERPNext keeps a customer with an invoice from being deleted, so
	# its draft is gone already and the undo deletes nothing of it.
	return undo_for_reader(decision, outcomes, customers - _hidden(customers))


def _summary(record) -> RunSummary:
	"""What a run says about itself, from its document or a row of frappe.get_all with the same fields."""
	from frappe.utils import get_datetime, getdate

	# get_datetime of None is the present moment, so an empty field is kept apart.
	def moment(value):
		return get_datetime(value) if value else None

	return RunSummary(
		name=record.name,
		state=RunState(record.state),
		period=Period(getdate(record.from_date), getdate(record.to_date)),
		rule=RoundingRule(record.rounding),
		grouping=Grouping(record.grouping),
		started_by=record.started_by or None,
		started_on=moment(record.started_on),
		finished_on=moment(record.finished_on),
	)


def status(run: str) -> RunStatus:
	"""A run read again, with whether it may be undone now, by the same decision undo takes, and the currency of its
	amounts: the one it was created in, the company's (billing_run.create_run). It only reads: a dead run is closed by
	close_stale_runs, by the next start and by its undo."""
	import frappe

	from stempelwerk.billing import site
	from stempelwerk.billing.run_rules import failed_customers, undo_for_reader
	from stempelwerk.stempelwerk.doctype.billing_run import billing_run as records

	_refuse_unknown(run)
	_refuse_unreadable(run)
	doc = frappe.get_doc(records.DOCTYPE, run)
	code = doc.currency or frappe.get_cached_value("Company", doc.company, "default_currency")
	outcomes = doc.outcomes()
	# Only the rows of customers the user may read; the run's own counts in batch_runs name no customer. A customer
	# deleted since is read by no one, so its row is not shown, but it hides nothing either (_hidden).
	customers = {outcome.customer for outcome in outcomes}
	readable = set(site.readable_customers(customers))
	hidden = _hidden(customers, readable)
	return RunStatus(
		summary=_summary(doc),
		outcomes=tuple(outcome for outcome in outcomes if outcome.customer in readable),
		# Undo and retry are offered only to a reader of every customer they would act on; anyone else is told why
		# (not_all_visible) and no invoice of a customer they may not read is named.
		undo=undo_for_reader(records.undo_decision(run), outcomes, customers - hidden),
		currency=site.currency_of(code),
		hidden_failed=len(set(failed_customers(outcomes)) & hidden),
	)


def runs() -> tuple[RunListRow, ...]:
	"""The newest runs the user may read, at most api_contract.MAX_RUNS, newest first, with the counts each record
	keeps. frappe.get_list applies the user's permissions on Billing Run, User Permissions on its Company included,
	as the desk's list does (see stempelwerk.billing.site._readable)."""
	import frappe

	from stempelwerk.stempelwerk.doctype.billing_run import billing_run as records

	found = frappe.get_list(
		records.DOCTYPE,
		fields=[
			"name",
			"state",
			"from_date",
			"to_date",
			"rounding",
			"grouping",
			"started_by",
			"started_on",
			"finished_on",
			"drafts_count",
			"skipped_count",
			"failed_count",
		],
		order_by="creation desc, name desc",
		limit=MAX_RUNS,
	)
	return tuple(
		RunListRow(
			_summary(row),
			drafts=row.drafts_count or 0,
			skipped=row.skipped_count or 0,
			failed=row.failed_count or 0,
		)
		for row in found
	)
