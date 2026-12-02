"""The fetch from Kimai as the site runs it: queued from the billing page or by the scheduler, one run at a time,
each run written to the fetch log.

`run` is the fetch itself: it reads the complete open set of Kimai and keeps one draft Timesheet per entry, and it
answers a FetchResult instead of raising, so a run is never lost to an exception. `fetch_and_log` wraps it for both
callers: it takes the site's lock, runs, stores the result in the fetch log and publishes the new fetch status.
`scheduled` is what the one cron entry in hooks.py calls every 15 minutes; it fetches only when the settings are
switched on and the interval they name has passed (settings_rules.is_due). `enqueue` queues `job` for "Fetch now".
Frappe is imported inside each function, as in stempelwerk.mapping.site, so the pure modules of the package stay
importable without a bench.

Transactions: nothing here commits, with three exceptions. The catch-up of pending export marks, which is the first
write of a run, commits the flag of each entry on its own, so that no row lock is held while Kimai is asked
(stempelwerk.kimai.export). After Kimai's open set is read, the run ends its transaction once more, which has
read but written nothing since the catch-up, so it commits nothing: the second look at the invoices that follows
then reads in a fresh read view (`_end_read`). And once every Timesheet of the run is written, the run commits them
before it marks their entries as exported in Kimai (`_commit_stored`): Kimai cannot be rolled back, so an entry is
marked only for a Timesheet that is durably stored, and from that commit on the run neither raises nor rolls back
(`_mark_stored`). Both runners of Frappe commit after the method returns and roll back when it
raises (frappe/utils/background_jobs.py:296-305, execute_job, and
frappe/core/doctype/scheduled_job_type/scheduled_job_type.py:159-163, execute, at v16.61.0), and a test keeps its
transaction. `run` rolls back what it wrote when something unforeseen stops it, and a refused read writes nothing,
so the record of a failed run is the only write left when the runner commits: the log survives the failure because
it is written after the rollback, not beside the data. Each entry is written inside a savepoint of its own, so one
Timesheet ERPNext refuses rolls back alone and the others stay.

One run at a time: a lock in Frappe's Redis cache, the store every worker of the site shares, taken without
waiting. A file lock (frappe.utils.synchronization.filelock) holds only where all workers share one disk and
writes an Error Log each time it is found taken; job_id deduplication of the queue covers "Fetch now" but not the
scheduler, whose job has an id of its own (scheduled_job_type.py:98-101). The lock is released only when the
transaction of the run ends, by commit or rollback, so the next run cannot read the Timesheets before this one's
are committed; its expiry frees it should a worker die in between.
"""

import contextlib
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from stempelwerk.api_contract import FETCH_EVENT, LAST_RUN_KEYS, FetchQueued

_SAVEPOINT = "stempelwerk_fetch_entry"

# The method of the cron entry in hooks.py.
SCHEDULED = "stempelwerk.kimai.fetch.scheduled"
# The method and the id of the queued "Fetch now" job; Frappe prefixes the id with the site (create_job_id in
# frappe/utils/background_jobs.py at v16.61.0), so one id serves every site of a bench.
JOB_METHOD = "stempelwerk.kimai.fetch.job"
JOB_ID = "stempelwerk_fetch"
# The name of the lock, made a key of the site by Frappe's cache.
LOCK = "stempelwerk_fetch_lock"
# How long the lock outlives a worker that died while holding it. Longer than the timeout Frappe gives a job on the
# short and default queues (300 seconds), so a running fetch never loses it; short enough to cost one or two
# scheduler steps at most.
LOCK_SECONDS = 15 * 60
# The title of the Error Log of an unforeseen failure, the same one `run` uses.
ERROR_TITLE = "Stempelwerk fetch"
# Whether a run marks the entries whose Timesheets it stored as exported in Kimai. Without the mark an entry stays in
# Kimai's open set, and every later run follows it there: it takes over what changes and removes what vanishes.
MARKS_AFTER_IMPORT = True


def enqueue() -> FetchQueued:
	"""Queue one fetch for the current user unless one is queued or running already, and answer whether it was
	queued and the id of its job. When the run ends, its fetch_status answer is published to that user as
	stempelwerk.api_contract.FETCH_EVENT.

	Switched-off settings are refused here, with the sentence the fetch log would show: a queued job would only
	write a failed record, and the person pressing "Fetch now" learns the reason at once instead."""
	import frappe
	from frappe import _
	from frappe.utils.background_jobs import is_job_enqueued

	from stempelwerk.kimai import site

	if not frappe.db.get_single_value(site.SETTINGS, "enabled"):
		frappe.throw(
			_("Fetching from Kimai is switched off in the Stempelwerk Settings."),
			title=_("Fetch not started"),
		)
	if is_job_enqueued(JOB_ID):
		return FetchQueued(queued=False, job=JOB_ID)
	# deduplicate repeats the check inside enqueue and answers None when the job arrived in between.
	queued = frappe.enqueue(
		JOB_METHOD,
		queue="short",
		job_id=JOB_ID,
		deduplicate=True,
		requester=frappe.session.user,
	)
	return FetchQueued(queued=queued is not None, job=JOB_ID)


def last_run() -> dict | None:
	"""The last run of the fetch log with the keys of stempelwerk.api_contract.LAST_RUN_KEYS, or None before the
	first run. The times are the wall-clock times of the site's zone as the desk shows them, the status is the
	stable outcome value of fetch_result, the counts carry the counter names of fetch_result.Counters, and the
	error is None or {code, message}."""
	from frappe.utils import get_datetime_str

	from stempelwerk.stempelwerk.doctype.kimai_fetch_log.kimai_fetch_log import COUNTER_FIELDS, OUTCOME_LABELS

	record = _newest_record(
		["name", "started", "finished", "outcome", "error_code", "error_message", *COUNTER_FIELDS.values()]
	)
	if record is None:
		return None
	outcomes = {label: outcome.value for outcome, label in OUTCOME_LABELS.items()}
	answer = {
		"name": record.name,
		"started": get_datetime_str(record.started),
		"finished": get_datetime_str(record.finished) if record.finished else None,
		"status": outcomes[record.outcome],
		"counts": {counter: record[field] or 0 for counter, field in COUNTER_FIELDS.items()},
		"error": {"code": record.error_code, "message": record.error_message} if record.error_code else None,
	}
	return {key: answer[key] for key in LAST_RUN_KEYS}


def scheduled() -> None:
	"""The cron entry: fetch when the settings are switched on and a run is due, otherwise do nothing at all, not
	even write a record, so a switched-off site keeps an empty log."""
	import frappe
	from frappe.utils import get_datetime, now_datetime

	from stempelwerk import settings_rules
	from stempelwerk.kimai import site

	# get_single_value casts each value by its field type, which get_value does not do for a single DocType; a
	# site that never saved the settings answers 0, so it stays switched off.
	if not frappe.db.get_single_value(site.SETTINGS, "enabled"):
		return
	interval = frappe.db.get_single_value(site.SETTINGS, "fetch_interval")
	newest = _newest_record(["started"])
	# The log keeps the wall-clock time of the site's zone, which now_datetime reads too.
	last_started = get_datetime(newest.started) if newest else None
	if settings_rules.is_due(interval, last_started, now_datetime()):
		fetch_and_log()


def job(requester: str | None = None) -> None:
	"""The queued "Fetch now"; the status of the run goes to the person who asked as well."""
	fetch_and_log(requester)


def fetch_and_log(requester: str | None = None) -> str | None:
	"""One run under the site's lock: fetch, store the result, publish the status. Answer the name of the record,
	or None when another run holds the lock, in which case nothing is fetched, stored or published: that run
	publishes its own status when it ends."""
	import frappe

	lock = frappe.cache.lock(lock_key(), timeout=LOCK_SECONDS, blocking=False)
	if not lock.acquire():
		return None
	result = _run_guarded()
	# Registered only now: run() may roll back, which would have fired the release mid-run. Exactly one of the two
	# callbacks runs, as a commit drops the rollback callbacks and a rollback the commit ones
	# (frappe/database/database.py:1227-1268 at v16.61.0).
	frappe.db.after_commit.add(lambda: _release(lock))
	frappe.db.after_rollback.add(lambda: _release(lock))
	name = _store_guarded(result)
	_publish(requester)
	return name


def lock_key() -> bytes:
	"""The site's key of the lock in Frappe's cache."""
	import frappe

	return frappe.cache.make_key(LOCK)


def _release(lock) -> None:
	# A lock that expired already refuses the release, and so it is free either way. Its error class belongs to the
	# Redis client under Frappe's cache, which the app does not import (test_boundary), hence the broad suppress.
	with contextlib.suppress(Exception):
		lock.release()


def _run_guarded():
	"""run() answers a result for everything it foresaw and for errors inside the fetch; this catches what escapes
	before it gets there, such as settings that cannot be read, so that such a run still leaves a failed record."""
	import frappe

	started = datetime.now(UTC)
	try:
		return run()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title=ERROR_TITLE)
		return _unexpected(started)


def _store_guarded(result) -> str:
	"""Store the result; should that fail, roll back what the run wrote, log the error and store a failed record in
	its place. A second failure is left to the job runner, which rolls back and logs it."""
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_fetch_log.kimai_fetch_log import store

	try:
		return store(result)
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title=ERROR_TITLE)
		return store(_unexpected(result.started))


def _unexpected(started):
	from frappe import _

	return _failed(
		started, "unexpected_error", _("The fetch stopped at an unexpected error; nothing of it was kept.")
	)


def _publish(requester: str | None) -> None:
	"""Send the fetch_status answer to every user of the billing page and to the person who asked.

	Every user of the page gets it, not only the one who pressed the button: a scheduled run has no one who asked,
	and a page open elsewhere would otherwise show a stale last fetch and miss the new entries. The answer holds only
	what those users may read in the fetch log anyway. after_commit holds the message until the runner has
	committed, so a page that reloads on it reads the stored record."""
	import frappe
	from frappe.utils.user import get_users_with_role

	from stempelwerk.api import PAGE_ROLES

	message = {"last_run": last_run()}
	users = {user for role in PAGE_ROLES for user in get_users_with_role(role)}
	if requester and requester != "Guest":
		users.add(requester)
	for user in sorted(users):
		frappe.publish_realtime(FETCH_EVENT, message, user=user, after_commit=True)


def _newest_record(fields: list[str]):
	"""The newest record of the fetch log by the time it was written, or None. Not by its start: a start that a
	wrong clock put in the future would otherwise stay the newest for good."""
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_fetch_log.kimai_fetch_log import DOCTYPE

	records = frappe.get_all(DOCTYPE, fields=fields, order_by="creation desc", limit=1)
	return records[0] if records else None


def run():
	"""Fetch the open set of Kimai into draft Timesheets and answer the FetchResult of the run; never raises for
	what Kimai, the settings or ERPNext refuse."""
	import frappe
	from frappe import _

	from stempelwerk.kimai import site

	started = datetime.now(UTC)
	settings = frappe.get_single(site.SETTINGS)
	token = settings.get_password("api_token", raise_exception=False)
	try:
		result = _run(settings, token, started)
	except Exception:
		# Something no rule foresaw, such as a lost database connection: what this run wrote is undone, and the
		# run still ends with a result. The traceback goes to the Error Log, which never sees the token.
		frappe.db.rollback()
		frappe.log_error(title="Stempelwerk fetch")
		result = _failed(
			started,
			"unexpected_error",
			_("The fetch stopped at an unexpected error; nothing of it was kept."),
		)
	return result.withholding(token, _("This text was withheld because it contained the API token."))


def _failed(started, code: str, message: str):
	from stempelwerk.kimai.fetch_result import FetchResult

	return FetchResult(started=started, finished=datetime.now(UTC), error_code=code, error_message=message)


def _run(settings, token, started):
	from frappe import _
	from frappe.utils import getdate

	from stempelwerk.kimai import export, export_rules, fetch_rules, messages, site
	from stempelwerk.kimai.client import KimaiError
	from stempelwerk.kimai.fetch_result import Counters, FetchResult
	from stempelwerk.kimai.records import parse_page
	from stempelwerk.mapping.rules import MappingError
	from stempelwerk.mapping.site import mapping_table

	refused = fetch_rules.refusal(
		enabled=bool(settings.enabled),
		address=settings.kimai_url,
		token=token,
		start_date=settings.start_date,
		company=settings.company,
		default_item=settings.default_item,
		interval=settings.fetch_interval,
	)
	if refused is fetch_rules.Refusal.DISABLED:
		return _failed(
			started, refused.value, _("Fetching from Kimai is switched off in the Stempelwerk Settings.")
		)
	if refused is not None:
		return _failed(
			started,
			refused.value,
			_(
				"The Stempelwerk Settings are incomplete: fetching needs the Kimai address, the API token, the start date, the company and the default item."
			),
		)
	try:
		table = mapping_table()
	except MappingError:
		return _failed(
			started,
			"mapping_invalid",
			_("A Kimai Mapping record breaks the rules of the mapping; correct it before fetching."),
		)

	start_date = getdate(settings.start_date)
	exports = ()
	try:
		client = site.client()
		# The order of the reads is what makes a stale mark of a freed Timesheet safe to decide:
		# 1. The export marks Kimai did not take before are caught up, so the open set read below already reflects
		#    them: an entry marked now has left it. Read first, a marked entry would be listed once more.
		# 2. The stored Timesheets, their pending flags and the invoices that list them are read (`_Stored`).
		# 3. Kimai's open set is read.
		# 4. The transaction, which has only read since step 1, is ended (`_end_read`).
		# 5. The invoices and pending flags of the Timesheets free in step 2 are read again (`_SecondLook`).
		# 6. Only then is anything written.
		# 7. What was written is committed, and only then are the entries of the stored drafts marked in Kimai.
		# A freed Timesheet is marked only when it was free in step 2 and is still free in step 5
		# (fetch_rules.marks_stale). A cancel that lands after step 2 leaves it invoiced for this run, so the absence
		# of an entry from a set read while it was still exported is never taken for "gone": the next run decides.
		# A submit that lands after step 2 exports the entry, so it is missing from the set for that reason alone;
		# step 5 finds it on its invoice. Step 5 sees that submit only in a read view opened after it: MariaDB keeps
		# the view of a transaction's first read until the transaction ends, hence step 4.
		exports = export.catch_up(client)
		stored = _Stored()
		collected = fetch_rules.collect(
			parse_page(page.entries) for page in client.timesheet_pages(fetch_rules.query(start_date))
		)
		# One request: its total header is the count, however many running entries there are.
		running = client.timesheet_count(fetch_rules.running_query(start_date))
	except KimaiError as error:
		# A read that did not get through writes nothing: half a set cannot tell which drafts to remove, and the
		# next run reads the whole set again anyway. What the catch-up settled before it stays settled and counted.
		caught = export_rules.summarise(exports)
		return FetchResult(
			started=started,
			finished=datetime.now(UTC),
			counters=Counters(export_caught_up=caught.settled, export_pending=caught.pending),
			error_code=error.code.value,
			error_message=site.describe(error),
			details=export_rules.details(exports),
		)
	_end_read()
	after = _SecondLook(stored)

	tally = dict.fromkeys(
		("created", "updated", "unchanged", "removed", "not_saved", "unmapped"),
		0,
	)
	own_only = _own_only(client, collected)
	# First, so that the cap of fetch_result.MAX_DETAILS never cuts the one warning of the run.
	details = [fetch_rules.own_only(messages.own_entries_text(_))] if own_only else []
	details += [fetch_rules.unreadable(error) for error in collected.refused]
	details += export_rules.details(exports)
	caught = export_rules.summarise(exports)
	writer = _Writer(settings, table, stored, after, tally, details, marks=MARKS_AFTER_IMPORT)
	for entry in collected.entries:
		writer.keep(entry)
	writer.remove_vanished(collected)
	marks = _mark_stored(client, writer.to_mark)
	marked = export_rules.summarise(marks)
	# An entry deleted in Kimai between the read and the mark is named by no detail: its draft has no mark and no
	# flag, so the next run removes and counts it as every entry that left the open set.
	details += export_rules.details(attempt for attempt in marks if not attempt.settled)

	counters = Counters(
		read=len(collected.entries),
		skipped_running=max(running, collected.running),
		refused=len(collected.refused),
		marked=marked.marked,
		export_caught_up=caught.settled,
		export_pending=caught.pending + marked.pending,
		users=len(fetch_rules.users_of(collected.entries)),
		own_only=len(collected.entries) if own_only else 0,
		**tally,
	)
	return FetchResult(started=started, finished=datetime.now(UTC), counters=counters, details=details)


def _mark_stored(client, targets: list):
	"""Mark the entries of the drafts this run stored as exported in Kimai, and answer the attempts.

	The order is what keeps an entry from being marked without a Timesheet: the run wrote each draft with its mark
	flagged as pending inside the draft's own savepoint, so a draft ERPNext refused carries no flag and is not among
	`targets`; the transaction is committed (`_commit_stored`); and only then is Kimai asked, through the flag
	(stempelwerk.kimai.export.settle reads the names again and marks only what is flagged). A mark Kimai does not
	take leaves the flag set on a stored Timesheet, and the next run catches it up.

	Nothing raises once the commit is through. A run that raised here would be rolled back and reported as one of
	which nothing was kept (`run`), although its Timesheets are stored; so an error no rule foresaw goes to the Error
	Log and every target is answered as pending, which is the safe reading of flags nobody could check: the next run
	asks Kimai about each of them and toggles nothing that is marked already."""
	import frappe

	from stempelwerk.kimai import export, export_rules

	if not targets:
		return ()
	_commit_stored()
	try:
		return export.settle([target.timesheet for target in targets], client)
	except Exception:
		frappe.log_error(title=ERROR_TITLE)
		return tuple(export_rules.failed(target, export_rules.UNEXPECTED) for target in targets)


def _commit_stored() -> None:
	"""Commit the Timesheets of the run before their entries are marked in Kimai.

	A run that failed after the mark would otherwise roll its Timesheets back while Kimai keeps the marks: the
	entries would have left the open set and never be fetched again. Committed first, the worst a failure after
	this point leaves is a stored Timesheet whose flag is still pending, which the next run catches up.

	The run registers no commit or rollback callback before this point (`fetch_and_log` adds the release of its
	lock only after `run` returns, see `_end_read`), so the commit fires nothing of the fetch. In a test the fetch
	runs inside the test's transaction, which the test case rolls back afterwards
	(frappe/tests/classes/integration_test_case.py:72 at v16.61.0); a commit there would keep the test's data."""
	import frappe

	if frappe.in_test:
		return
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the Timesheets must be durable before Kimai is marked, see the docstring


def _own_only(client, collected) -> bool:
	"""Whether every entry of the read belongs to the API token's own Kimai user (fetch_rules.sole_user). It costs one
	request to /api/users/me, and only when one user is named at all. The guard is a warning: when that request
	fails, it stays silent rather than fail a run whose entries were read and kept."""
	from stempelwerk.kimai import fetch_rules
	from stempelwerk.kimai.client import KimaiError

	sole = fetch_rules.sole_user(collected)
	if sole is None:
		return False
	try:
		return client.me() == sole
	except KimaiError:
		return False


class _Stored:
	"""The Timesheets of the site as they stood before Kimai's open set was read: every one that carries a Kimai id,
	with its pending export flag, and which of the submitted ones an invoice lists."""

	def __init__(self):
		import frappe

		from stempelwerk.mapping.site import on_invoice
		from stempelwerk.timesheet_fields import EXPORT_PENDING, EXPORTED_AT, KIMAI_ID, STALE, STATE

		# Drafts and submitted and cancelled ones alike: the id is unique, so a cancelled Timesheet still holds it.
		self.existing = {
			row[KIMAI_ID]: row
			for row in frappe.get_all(
				"Timesheet",
				filters={KIMAI_ID: ["is", "set"]},
				fields=["name", "docstatus", KIMAI_ID, STATE, STALE, EXPORT_PENDING, EXPORTED_AT],
			)
		}
		# The submitted Timesheets a draft or submitted invoice lists. Every other submitted one is "freed": its
		# invoice was deleted (by hand or by undoing a run) or cancelled, and the billing page offers it again.
		self.invoiced = on_invoice([row.name for row in self.existing.values() if row.docstatus == 1])

	def free(self) -> list[str]:
		"""The submitted Timesheets no draft or submitted invoice listed: the only ones a stale mark can concern."""
		return [
			row.name for row in self.existing.values() if row.docstatus == 1 and row.name not in self.invoiced
		]


def _end_read() -> None:
	"""End the transaction of the run after Kimai's open set was read, so that the next read opens a fresh read view.

	Frappe sets no isolation level (frappe/database/mariadb/database.py at v16.61.0 names none) and begins each
	transaction with a bare START TRANSACTION (frappe/database/database.py:1190-1193, begin), so MariaDB runs it at
	InnoDB's default, REPEATABLE READ: every plain read sees the read view of the transaction's first read, here the
	snapshot taken before Kimai was asked. A submit committed during the read of Kimai would stay invisible to a
	second look in the same transaction. Frappe's commit issues COMMIT and begins the next transaction
	(database.py:1240-1244), whose first read opens a new view.

	It commits nothing: since the catch-up, whose flags `_end_entry` commits one by one, the run has only read. A
	commit runs the before and after commit callbacks and drops the rollback ones (database.py:1235-1247); a rollback
	would run the rollback ones and drop the commit ones (database.py:1254-1268). The run registers neither kind
	before this point: `fetch_and_log` adds the release of its lock only after `run` returns, and `_publish` its
	message after that. So either way fires nothing of the fetch; the commit is chosen because it loses nothing that
	something outside the run may have queued before it, as the catch-up's commits at the same point of the run
	already do, where a rollback would drop it unseen. In a test the fetch runs inside the test's transaction, which
	the test case rolls back afterwards (frappe/tests/classes/integration_test_case.py:72); a commit there would keep
	the test's data, and the one connection sees the test's own writes anyway."""
	import frappe

	if frappe.in_test:
		return
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- commits nothing, opens a fresh read view for the second look, see the docstring


class _SecondLook:
	"""Which of the Timesheets free before Kimai's open set was read a draft or submitted invoice lists now, and which
	have their export flag pending now, read after `_end_read` in a fresh read view: one batch for all of them, not a
	read per Timesheet."""

	def __init__(self, stored: _Stored):
		import frappe

		from stempelwerk.mapping.site import on_invoice
		from stempelwerk.timesheet_fields import EXPORT_PENDING

		names = stored.free()
		self.invoiced = on_invoice(names)
		self.pending = (
			set(frappe.get_all("Timesheet", filters={"name": ["in", names], EXPORT_PENDING: 1}, pluck="name"))
			if names
			else set()
		)


class _Writer:
	"""Writes the Timesheets of one run, entry by entry, and counts what it did."""

	def __init__(
		self, settings, table, stored: _Stored, after: _SecondLook, tally: dict, details: list, *, marks: bool
	):
		from frappe.utils import get_system_timezone, now_datetime

		self.table = table
		self.tally = tally
		self.details = details
		self.settings_company = settings.company
		self.employee_required = bool(settings.require_employee_mapping)
		# Frappe keeps every Datetime as the naive wall-clock time of the site's zone.
		self.zone = ZoneInfo(get_system_timezone())
		self.now = now_datetime()
		self.projects: dict[str, tuple[str | None, str | None]] = {}
		self.existing = stored.existing
		self.invoiced = stored.invoiced
		self.after = after
		# Whether a stored draft is flagged for its mark in Kimai, and the drafts this run flagged.
		self.marks = marks
		self.to_mark: list = []

	def _project(self, project: str | None) -> tuple[str | None, str | None]:
		"""The customer and the company of a mapped project, read once per run."""
		if project not in self.projects:
			self.projects[project] = project_values(project)
		return self.projects[project]

	def keep(self, entry):
		from stempelwerk.kimai import fetch_rules
		from stempelwerk.mapping.rules import resolve
		from stempelwerk.timesheet_fields import STATE, State, kimai_id_value

		result = resolve(entry, self.table, employee_required=self.employee_required)
		project_customer, project_company = self._project(result.project)
		row = self.existing.get(kimai_id_value(entry.id))
		try:
			draft = fetch_rules.draft_for(
				entry,
				result,
				zone=self.zone,
				settings_company=self.settings_company,
				project_company=project_company,
				project_customer=project_customer,
				kept_state=row.get(STATE) if row else None,
			)
		except ValueError:
			# References the app could not store with certainty: never written, only reported; a freed Timesheet
			# can then not be shown to match Kimai, so it leaves billing.
			if self._freed(row):
				self._mark_stale(entry.id, row, fetch_rules.Problem.STALE_CHANGED)
			else:
				self._refuse(entry.id, fetch_rules.Problem.ERROR)
			return
		if self._freed(row):
			self._check_freed(entry.id, row, draft)
			return
		if row and row.docstatus != 0:
			self._report_closed(entry.id, row, draft)
			return
		outcome = self._save(entry.id, row, draft)
		if outcome is not None:
			self.tally[outcome] += 1
			if draft.state is State.UNMAPPED:
				self.tally["unmapped"] += 1

	def _freed(self, row, problem=None) -> bool:
		"""Whether a stored Timesheet is submitted and free to take the stale mark of `problem` ("changed" unless
		named): no draft or submitted invoice listed it before Kimai's open set was read or lists it now, and for
		"gone" its export flag was not pending then and is not now (fetch_rules.marks_stale). One that a person put on
		an invoice during the read is treated as every Timesheet an invoice lists."""
		from stempelwerk.kimai import fetch_rules
		from stempelwerk.timesheet_fields import EXPORT_PENDING

		if not row or row.docstatus != 1:
			return False
		before = fetch_rules.Look(invoiced=row.name in self.invoiced, pending=bool(row.get(EXPORT_PENDING)))
		after = fetch_rules.Look(
			invoiced=row.name in self.after.invoiced, pending=row.name in self.after.pending
		)
		return fetch_rules.marks_stale(
			problem or fetch_rules.Problem.STALE_CHANGED, before=before, after=after
		)

	def _check_freed(self, entry_id: int, row, draft):
		"""A freed Timesheet is billable again, but ERPNext lets no one edit or delete a submitted Timesheet
		(frappe/model/document.py:3318, _validate_update_after_submit, at v16.61.0), and cancelling it would leave the unique Kimai id
		on the cancelled one. So it is marked stale while it differs from Kimai, which keeps it out of billing, and
		the mark goes once it matches again."""
		import frappe

		from stempelwerk.kimai import fetch_rules
		from stempelwerk.timesheet_fields import LAST_SEEN, REFERENCES, STALE

		if fetch_rules.changed(draft, stored_values(frappe.get_doc("Timesheet", row.name))):
			self._mark_stale(entry_id, row, fetch_rules.Problem.STALE_CHANGED)
			return
		# The references take the digest when they had none; the stale mark goes.
		values = {LAST_SEEN: self.now, REFERENCES: draft.references, STALE: None}
		frappe.db.set_value("Timesheet", row.name, values, update_modified=False)
		self.tally["unchanged"] += 1

	def _mark_stale(self, entry_id: int, row, problem):
		"""Leave a freed Timesheet out of billing with the reason, and report it on every run until it is resolved.
		Only fields that may change after submit, written without a new modified time."""
		import frappe

		from stempelwerk.kimai import fetch_rules
		from stempelwerk.timesheet_fields import STALE

		reason = fetch_rules.stale_reason(problem)
		frappe.db.set_value("Timesheet", row.name, STALE, reason.value, update_modified=False)
		self._refuse(entry_id, problem)

	def _report_closed(self, entry_id: int, row, draft):
		"""A submitted Timesheet that an invoice lists is part of that invoice and a cancelled one is history:
		neither is touched; a change to an entry already on an invoice is reported, not applied."""
		import frappe

		from stempelwerk.kimai import fetch_rules

		if row.docstatus == 2:
			self._refuse(entry_id, fetch_rules.Problem.CANCELLED)
			return
		if fetch_rules.changed(draft, stored_values(frappe.get_doc("Timesheet", row.name))):
			self._refuse(entry_id, fetch_rules.Problem.BILLED_CHANGED)
		else:
			self.tally["unchanged"] += 1

	def _save(self, entry_id: int, row, draft) -> str | None:
		"""Create or update the draft inside its own savepoint; the counter it adds to, or None when refused.

		With the mark switched on, the draft is flagged in the same savepoint: its entry is in Kimai's open set, so
		Kimai does not show the mark, whatever the Timesheet says. A draft whose flag was set already is left to the
		catch-up, which tried it at the start of this very run."""
		import frappe

		from stempelwerk.kimai import export_rules, fetch_rules
		from stempelwerk.timesheet_fields import EXPORT_PENDING, LAST_SEEN, REFERENCES

		flags = self.marks and not (row and row.get(EXPORT_PENDING))
		pending = {EXPORT_PENDING: 1} if flags else {}
		frappe.db.savepoint(_SAVEPOINT)
		try:
			if row is None:
				doc = frappe.new_doc("Timesheet")
				_fill(doc, draft, self.now)
				doc.update(pending)
				doc.insert(ignore_permissions=True)
				outcome = "created"
			else:
				doc = frappe.get_doc("Timesheet", row.name)
				if fetch_rules.changed(draft, stored_values(doc)):
					_fill(doc, draft, self.now)
					doc.update(pending)
					doc.save(ignore_permissions=True)
					outcome = "updated"
				else:
					# Only the time the entry was last seen and the references, which take the digest of the
					# description when they had none; no validation, no new modified, no version.
					frappe.db.set_value(
						"Timesheet",
						row.name,
						{LAST_SEEN: self.now, REFERENCES: draft.references, **pending},
						update_modified=False,
					)
					outcome = "unchanged"
		except Exception as error:
			frappe.db.rollback(save_point=_SAVEPOINT)
			# A refused save leaves its messages behind; they may name people and must not reach a response.
			frappe.clear_messages()
			self._refuse(entry_id, _problem(error))
			return None
		frappe.db.release_savepoint(_SAVEPOINT)
		if flags:
			self.to_mark.append(export_rules.Target(doc.name, entry_id))
		return outcome

	def remove_vanished(self, collected):
		"""Delete the drafts of entries that left Kimai's open set (deleted, exported elsewhere or no longer
		billable), and mark the freed Timesheets of such entries stale, after a clean read only.

		A Timesheet whose entry the app itself marked as exported is neither: the mark is what took the entry out of
		the open set, so its absence says nothing about the entry (`_marked`).

		A freed Timesheet whose export flag is still pending is never marked stale (fetch_rules.marks_stale). Nor is
		one marked that a person put on an invoice while Kimai was read (`_SecondLook`)."""
		import frappe

		from stempelwerk.kimai import fetch_rules
		from stempelwerk.timesheet_fields import parse_kimai_id

		fetched = {entry.id for entry in collected.entries}
		unmarked = {kimai_id: row for kimai_id, row in self.existing.items() if not _marked(row)}
		freed = {
			kimai_id: row
			for kimai_id, row in unmarked.items()
			if self._freed(row, fetch_rules.Problem.STALE_GONE)
		}
		for kimai_id in fetch_rules.vanished(freed, fetched, clean=collected.clean):
			self._mark_stale(parse_kimai_id(kimai_id), freed[kimai_id], fetch_rules.Problem.STALE_GONE)
		drafts = {kimai_id: row for kimai_id, row in unmarked.items() if row.docstatus == 0}
		gone = fetch_rules.vanished(drafts, fetched, clean=collected.clean)
		for kimai_id in gone:
			frappe.db.savepoint(_SAVEPOINT)
			try:
				frappe.delete_doc("Timesheet", drafts[kimai_id].name, ignore_permissions=True)
			except Exception:
				frappe.db.rollback(save_point=_SAVEPOINT)
				frappe.clear_messages()
				self._refuse(parse_kimai_id(kimai_id), fetch_rules.Problem.NOT_REMOVED)
				continue
			frappe.db.release_savepoint(_SAVEPOINT)
			self.tally["removed"] += 1

	def _refuse(self, entry_id: int, problem):
		from stempelwerk.kimai import fetch_rules

		self.tally["not_saved"] += 1
		self.details.append(fetch_rules.not_saved(entry_id, problem))


def _marked(row) -> bool:
	"""Whether the absence of a stored Timesheet's entry from Kimai's open set may be the app's own doing: Kimai took
	the app's mark at some time (the time is kept on the Timesheet), or the mark is still pending after the catch-up
	of this run, in which case Kimai may have taken it while the flag could not be written, or another round may be
	setting it at this moment. An entry that was deleted in Kimai before its mark is neither: the catch-up clears
	its flag without a time."""
	from stempelwerk.timesheet_fields import EXPORT_PENDING, EXPORTED_AT

	return bool(row.get(EXPORTED_AT) or row.get(EXPORT_PENDING))


def _problem(error: Exception):
	"""The stable code of what ERPNext refused; its message is never kept, as it may name a person."""
	import frappe
	from erpnext.projects.doctype.timesheet.timesheet import OverlapError

	from stempelwerk.kimai.fetch_rules import Problem

	if isinstance(error, OverlapError):
		return Problem.OVERLAP
	if isinstance(error, frappe.LinkValidationError):
		return Problem.MISSING_LINK
	if isinstance(error, frappe.MandatoryError):
		return Problem.MANDATORY
	if isinstance(error, frappe.ValidationError):
		return Problem.VALIDATION
	return Problem.ERROR


def stored_values(doc) -> dict:
	"""The compared values of a stored Timesheet, keyed as fetch_rules.COMPARED names them."""
	from frappe.utils import get_datetime

	from stempelwerk.timesheet_fields import MISSING_PART, REFERENCES, STATE

	row = doc.time_logs[0] if len(doc.time_logs) == 1 else None
	if row is None:
		# Not the one row the app writes: whatever the values, the draft is rewritten.
		return {}
	return {
		"employee": doc.employee,
		"customer": doc.customer,
		"company": doc.company,
		"state": doc.get(STATE),
		"missing_part": doc.get(MISSING_PART),
		"references": doc.get(REFERENCES),
		"from_time": get_datetime(row.from_time) if row.from_time else None,
		"activity_type": row.activity_type,
		"project": row.project,
		"description": row.description,
		"is_billable": row.is_billable,
	}


def project_values(project: str | None) -> tuple[str | None, str | None]:
	"""The customer and the company of a mapped project, (None, None) without one or when it is gone."""
	import frappe

	if not project:
		return None, None
	values = frappe.db.get_value("Project", project, ["customer", "company"])
	return tuple(values) if values else (None, None)


def _fill(doc, draft, now):
	"""Write the draft into the Timesheet and its one row. The exclusion reason is never written here: it is a
	person's."""
	from stempelwerk.timesheet_fields import KIMAI_ID, LAST_SEEN, REFERENCES

	doc.update({KIMAI_ID: draft.kimai_id, REFERENCES: draft.references, LAST_SEEN: now})
	values = {
		"from_time": draft.from_time,
		"to_time": draft.to_time,
		"hours": draft.hours,
		"billing_hours": draft.hours,
		"description": draft.description,
		"is_billable": draft.is_billable,
	}
	if len(doc.time_logs) == 1:
		doc.time_logs[0].update(values)
	else:
		doc.set("time_logs", [values])
	write_resolution(doc, draft)


def write_resolution(doc, resolution) -> None:
	"""Write what the mapping decides onto a Timesheet with exactly one row: the fetch passes its Draft, a saved
	mapping row a fetch_rules.Resolution, which share these names, so both put a resolution on a Timesheet the same
	way. Only the app's fields; the exclusion reason is a person's and stays. The rates are cleared so that ERPNext
	fills them anew from Activity Cost or Activity Type (timesheet_detail.py:74-89, update_cost, keeps a rate that
	is already set), as the spec decides; a new activity type or employee therefore brings its own rate."""
	from stempelwerk.timesheet_fields import MISSING_PART, STATE

	doc.update(
		{
			"employee": resolution.employee,
			"customer": resolution.customer,
			"company": resolution.company,
			STATE: resolution.state.value,
			MISSING_PART: resolution.missing_part,
		}
	)
	doc.time_logs[0].update(
		{
			"activity_type": resolution.activity_type,
			"project": resolution.project,
			"billing_rate": 0,
			"costing_rate": 0,
		}
	)
