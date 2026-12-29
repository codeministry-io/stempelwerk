"""The fetch from Kimai as the site runs it: queued from the page or by the scheduler, one run at a time,
each run written to the fetch log.

`run` is the fetch itself: it reads the complete open set of Kimai and keeps one draft Timesheet per entry, and it
answers a FetchResult instead of raising, so a run is never lost to an exception. The one exception it lets pass is
the timeout of the queue (stempelwerk.kimai.site.queue_timeout): `fetch_and_log` then frees the lock and leaves a
failed record before the runner ends the job (`_timed_out`). `fetch_and_log` wraps it for both
callers: it takes the lock of the connection, runs, stores the result in the fetch log and publishes the new fetch status.
`scheduled` is what the one cron entry in hooks.py calls every 15 minutes; it queues `job` for each connection that
is switched on and whose interval has passed (settings_rules.is_due). `enqueue` queues `job` for "Fetch now".
Frappe is imported inside each function, as in stempelwerk.mapping.site, so the pure modules of the package stay
importable without a bench.

Transactions: nothing here commits, with two exceptions. The catch-up of pending export marks, which is the first
write of a run, commits the flag of each entry on its own, so that no row lock is held while Kimai is asked
(stempelwerk.kimai.export). And once every Timesheet of the run is written, the run commits them before it marks
their entries as exported in Kimai (`_commit_stored`): Kimai cannot be rolled back, so an entry is marked only for a
Timesheet that is durably stored, and from that commit on the run neither raises nor rolls back (`_mark_stored`).
Both runners of Frappe commit after the method returns and roll back when it
raises (frappe/utils/background_jobs.py:296-305, execute_job, and
frappe/core/doctype/scheduled_job_type/scheduled_job_type.py:159-163, execute, at v16.61.0), and a test keeps its
transaction. `run` rolls back what it wrote when something unforeseen stops it, and a refused read writes nothing,
so the record of a failed run is the only write left when the runner commits: the log survives the failure because
it is written after the rollback, not beside the data. A rollback undoes only what is not committed yet: the marks
the catch-up settled, and the Timesheets of a run that had reached `_commit_stored`, stay. So the record of such a
run says that a part may have been kept, and counts the marks the catch-up settled (`_stopped`). Each entry is
written inside a savepoint of its own, so one Timesheet ERPNext refuses rolls back alone and the others stay.

One run per connection at a time: a lock in Frappe's Redis cache, the store every worker of the site shares, taken without
waiting. A file lock (frappe.utils.synchronization.filelock) holds only where all workers share one disk and
writes an Error Log each time it is found taken; job_id deduplication of the queue covers "Fetch now" but not the
scheduler, whose job has an id of its own (scheduled_job_type.py:98-101). The lock is released only when the
transaction of the run ends, by commit or rollback, so the next run cannot read the Timesheets before this one's
are committed; its expiry frees it should a worker die in between.
"""

import contextlib
import dataclasses
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from stempelwerk.api_contract import FETCH_EVENT, LAST_RUN_KEYS, FetchQueued, FetchStatus
from stempelwerk.keys import KIMAI, entry_key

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
# How much of the job's timeout (`job_timeout`) the marking may use, counted from the start of the run. The catch-up
# of pending marks, the first thing a run does, stops asking Kimai at 30 %, so that most of the time is left for
# reading the open set and writing the Timesheets; the marks of the Timesheets the run stored stop at 70 %. With
# the 300 seconds Frappe gives a job that is 90 and 210 seconds. An entry whose turn came just before a deadline
# is finished, two requests of the client's 15 seconds at most, which leaves a minute for the record of the run,
# its status and the commit. Whatever a round does not get to stays pending for the next run.
CATCH_UP_SHARE = 0.3
MARK_SHARE = 0.7
# The timeout Frappe gives a job that names none, when the site's configuration says nothing else
# (default_timeout in get_queues_timeout, frappe/utils/background_jobs.py:54-73 at v16.61.0).
DEFAULT_JOB_TIMEOUT = 300


def job_id(company: str) -> str:
	"""The id of the job of a connection, by which the queue knows it. The connection keeps its id when the company
	is renamed, and the id holds nothing a queue could stumble over."""
	return f"{JOB_ID}-{_connection_id(company)}"


def _connection_id(company: str) -> str:
	import frappe

	from stempelwerk.kimai import site

	return frappe.db.get_value(site.CONNECTION, company, "connection_id") or company


def enqueue(company: str) -> FetchQueued:
	"""Queue one fetch of the connection of a company for the current user unless one is queued or running already, and answer whether it was
	queued and the id of its job. When the run ends, its fetch_status answer is published to that user as
	stempelwerk.api_contract.FETCH_EVENT.

	Switched-off settings are refused here, with the sentence the fetch log would show: a queued job would only
	write a failed record, and the person pressing "Fetch now" learns the reason at once instead."""
	import frappe
	from frappe import _
	from frappe.utils.background_jobs import is_job_enqueued

	from stempelwerk.kimai import site

	if not site.connection(company).enabled:
		frappe.throw(
			_("Fetching from Kimai is switched off in the Kimai connection of {0}.").format(
				frappe.bold(company)
			),
			title=_("Fetch not started"),
		)
	if is_job_enqueued(job_id(company)):
		return FetchQueued(company=company, queued=False, job=job_id(company))
	# deduplicate repeats the check inside enqueue and answers None when the job arrived in between.
	queued = frappe.enqueue(
		JOB_METHOD,
		queue="short",
		job_id=job_id(company),
		deduplicate=True,
		company=company,
		requester=frappe.session.user,
	)
	return FetchQueued(company=company, queued=queued is not None, job=job_id(company))


def enqueue_all(company: str | None = None) -> list[FetchQueued]:
	"""Queue a fetch of one company, or of every connection the session user may see that is switched on. One that is
	named and switched off is refused with its reason, and so is the call when none is on."""
	import frappe
	from frappe import _

	from stempelwerk import companies
	from stempelwerk.kimai import site

	if company is not None:
		return [enqueue(company)]
	on = [one.company for one in site.connections(enabled=True) if one.company in set(companies.permitted())]
	if not on:
		frappe.throw(_("Fetching is switched off in every Kimai connection."), title=_("Fetching is off"))
	return [enqueue(name) for name in on]


def status(company: str) -> FetchStatus:
	"""The state of the fetch of one connection for the page: its company, the last run, whether a run holds the site's lock at this moment, whether
	the job of "Fetch now" is queued or started, and whether the export mark is switched on.

	The lock tells of every run, the scheduler's as well as a queued one, and it is held until the transaction of
	the run ends, so a run counts as running until its Timesheets are committed. The queue knows the job from the
	moment it is queued until it ends (is_job_enqueued answers for the states queued and started,
	frappe/utils/background_jobs.py at v16.61.0). A queue that cannot be asked answers as one without the job: the
	status is also what a run publishes after it stored its record, and neither that run nor the page loses the
	last run to a queue that is out of reach."""
	import frappe
	from frappe.utils.background_jobs import is_job_enqueued

	from stempelwerk.kimai import export, site

	queued = False
	# The error class belongs to the Redis client under Frappe's queue, which the app does not import.
	with contextlib.suppress(Exception):
		queued = bool(is_job_enqueued(job_id(company)))
	return FetchStatus(
		company=company,
		enabled=bool(frappe.db.get_value(site.CONNECTION, company, "enabled")),
		last_run=last_run(company),
		running=bool(frappe.cache.lock(lock_key(company)).locked()),
		queued=queued,
		export_mark=export.marks_after_import(company),
	)


def statuses(company: str | None = None, user: str | None = None) -> list[FetchStatus]:
	"""The state of every connection `user` may see, or of the one of `company`, by company."""
	from stempelwerk import companies

	return [status_for(name, user) for name in companies.permitted(user) if company in (None, name)]


def status_for(company: str, user: str | None = None) -> FetchStatus:
	"""The state of the fetch of a connection as `user` may see it, the session's user when none is named: the whole status for a
	user who may read the Kimai Fetch Log, and for everybody else the status without what only that log holds
	(FetchStatus.without_log). The last run is a record of the log, which the app grants to the System Manager, the
	Accounts Manager and the Accounts User and not to the two project roles of the page (kimai_fetch_log.json);
	a site that changes those permissions changes this answer with them."""
	return _for_user(status(company), user)


def _for_user(state: FetchStatus, user: str | None) -> FetchStatus:
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_fetch_log.kimai_fetch_log import DOCTYPE

	reads = frappe.has_permission(DOCTYPE, "read", user=user or frappe.session.user)
	return state if reads else state.without_log()


def last_run(company: str) -> dict | None:
	"""The last run of a connection in the fetch log with the keys of stempelwerk.api_contract.LAST_RUN_KEYS, or None before the
	first run. The times are the wall-clock times of the site's zone as the desk shows them, the status is the
	stable outcome value of fetch_result, the counts carry the counter names of fetch_result.Counters, and the
	error is None or {code, message}."""
	from frappe.utils import get_datetime_str

	from stempelwerk.stempelwerk.doctype.kimai_fetch_log.kimai_fetch_log import COUNTER_FIELDS, OUTCOME_LABELS

	record = _newest_record(
		company,
		["name", "started", "finished", "outcome", "error_code", "error_message", *COUNTER_FIELDS.values()],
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
	"""The cron entry: queue one job for each connection that is switched on and due, and otherwise do nothing at all,
	not even write a record, so a switched-off connection keeps an empty log.

	Each connection gets a job of its own rather than its turn in one run: a Kimai that answers slowly or not at all
	then costs the others neither their time in the queue nor their fetch. The id of the job is that of "Fetch now", so
	a connection waits in the queue once, whoever asked."""
	import frappe
	from frappe.utils import now_datetime

	from stempelwerk import settings_rules
	from stempelwerk.kimai import site

	now = now_datetime()
	for connection in site.connections(enabled=True):
		# last_fetch keeps the wall-clock time of the site's zone, which now_datetime reads too.
		if settings_rules.is_due(connection.fetch_interval, connection.last_fetch, now):
			frappe.enqueue(
				JOB_METHOD,
				queue="default",
				job_id=job_id(connection.company),
				deduplicate=True,
				company=connection.company,
			)


def job_timeout() -> int:
	"""The seconds the queue lets a run of the fetch take, the shorter of its two ways into the queue.

	"Fetch now" is queued in the queue `short` without a timeout of its own (`enqueue`), and the scheduler queues
	the cron entry in the queue `default`, without one either (frappe/core/doctype/scheduled_job_type/
	scheduled_job_type.py:71-81 and 190-191 at v16.61.0, enqueue and get_queue_name). A job without a timeout gets
	that of its queue (frappe/utils/background_jobs.py:168-169), which is 300 seconds for both unless the site's
	configuration names another under `workers` (get_queues_timeout, lines 54-73). Read here as Frappe reads it,
	so a site that changes the timeouts changes the budget of the marking with them."""
	from frappe.utils.background_jobs import get_queues_timeout

	timeouts = get_queues_timeout()
	return min(timeouts.get(queue) or DEFAULT_JOB_TIMEOUT for queue in ("short", "default"))


def job(company: str, requester: str | None = None) -> None:
	"""The queued fetch of one connection, asked for by the scheduler or by "Fetch now"; the status of the run goes to
	the person who asked as well."""
	fetch_and_log(company, requester, queued=True)


def fetch_and_log(company: str, requester: str | None = None, *, queued: bool = False) -> str | None:
	"""One run of a connection under its lock: fetch, store the result, publish the status. Answer the name of the record,
	or None when another run holds the lock, in which case nothing is fetched, stored or published: that run
	publishes its own status when it ends. `queued` says that this run is the job of "Fetch now", which the queue
	names until it ends."""
	import frappe

	from stempelwerk.kimai import site

	lock = frappe.cache.lock(lock_key(company), timeout=LOCK_SECONDS, blocking=False)
	if not lock.acquire():
		return None
	started = datetime.now(UTC)
	try:
		result = _run_guarded(company)
		# Registered only now: run() may roll back, which would have fired the release mid-run. Exactly one of the
		# two callbacks runs, as a commit drops the rollback callbacks and a rollback the commit ones
		# (frappe/database/database.py:1227-1268 at v16.61.0).
		frappe.db.after_commit.add(lambda: _release(lock))
		frappe.db.after_rollback.add(lambda: _release(lock))
		name = _store_guarded(company, result)
		_publish(company, requester, queued=queued)
	except site.queue_timeout():
		_timed_out(company, lock, started)
		raise
	return name


def _timed_out(company: str, lock, started) -> None:
	"""The end of a run the queue stopped because it ran longer than the job may (site.queue_timeout).

	The marking keeps to a budget inside that time (CATCH_UP_SHARE, MARK_SHARE), so this is the end of a run that
	was slow elsewhere, reading a large open set from a slow Kimai for instance. The exception is raised once and
	goes on to the runner, which rolls back and reports the job as failed. Before that, what the run wrote and did
	not commit is rolled back here, a failed record is written and committed on its own, as the runner's rollback
	would take it otherwise, and the lock is freed, so the next run does not wait for it to expire. In a test
	nothing commits. A record that cannot be written is left to the Error Log; the lock is freed all the same."""
	import frappe
	from frappe import _

	try:
		frappe.db.rollback()
		_store(
			company,
			_failed(
				started,
				"job_timeout",
				_(
					"The fetch ran longer than its queue allows and was stopped. Timesheets it had stored and export marks it had set before may have been kept; the next fetch reads everything again."
				),
			),
		)
		if not frappe.in_test:
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the runner rolls back after the timeout, see the docstring
	except Exception:
		frappe.log_error(title=ERROR_TITLE)
	finally:
		_release(lock)


def lock_key(company: str) -> bytes:
	"""The key of the lock of a connection in Frappe's cache, a key of the site."""
	import frappe

	return frappe.cache.make_key(f"{LOCK}|{_connection_id(company)}")


def _release(lock) -> None:
	# A lock that expired already refuses the release, and so it is free either way. Its error class belongs to the
	# Redis client under Frappe's cache, which the app does not import (test_boundary), hence the broad suppress.
	with contextlib.suppress(Exception):
		lock.release()


def _run_guarded(company: str):
	"""run() answers a result for everything it foresaw and for errors inside the fetch; this catches what escapes
	before it gets there, such as settings that cannot be read, so that such a run still leaves a failed record."""
	import frappe

	from stempelwerk.kimai import site

	started = datetime.now(UTC)
	try:
		return run(company)
	except site.queue_timeout():
		raise
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title=ERROR_TITLE)
		return _unexpected(started)


def _store(company: str, result) -> str:
	"""Write the record of a run and note its start and its outcome on the connection, past the controller: the
	scheduler reads there whether the next run is due, and the list of the connections shows it."""
	import frappe

	from stempelwerk.kimai import site
	from stempelwerk.stempelwerk.doctype.kimai_fetch_log.kimai_fetch_log import DOCTYPE, store

	name = store(result, company)
	started, outcome = frappe.db.get_value(DOCTYPE, name, ["started", "outcome"])
	frappe.db.set_value(
		site.CONNECTION, company, {"last_fetch": started, "last_outcome": outcome}, update_modified=False
	)
	return name


def _store_guarded(company: str, result) -> str:
	"""Store the result; should that fail, roll back what the run wrote, log the error and store a failed record in
	its place. A second failure is left to the job runner, which rolls back and logs it."""
	import frappe

	from stempelwerk.kimai import site

	try:
		return _store(company, result)
	except site.queue_timeout():
		raise
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title=ERROR_TITLE)
		return _store(company, _unexpected(result.started))


def _unexpected(started, exports=()):
	"""The result of a run that stopped at an error no rule foresaw. Its sentence does not claim that nothing was
	kept: the catch-up commits each mark it settles before the run reads anything, and a run commits its Timesheets
	before it marks their entries, so a part of the run may be durable when the error comes. `exports` are the
	attempts of the catch-up as far as the caller knows them; they are counted as in every other result. The
	Timesheets are not counted: whether the rollback took them depends on how far the run had come."""
	from frappe import _

	return _stopped(
		started,
		exports,
		"unexpected_error",
		_(
			"The fetch stopped at an unexpected error. Timesheets it had stored and export marks it had set before may have been kept; the next fetch reads everything again."
		),
	)


def _stopped(started, exports, code: str, message: str):
	"""The result of a run that ended with an error after its catch-up: what the catch-up settled stays settled, as
	each of its flags is committed on its own, and is counted and named."""
	from stempelwerk.kimai import export_rules
	from stempelwerk.kimai.fetch_result import Counters, FetchResult

	caught = export_rules.summarise(exports)
	return FetchResult(
		started=started,
		finished=datetime.now(UTC),
		counters=Counters(
			export_caught_up=caught.settled - caught.changed,
			export_pending=caught.pending,
			export_changed=caught.changed,
		),
		error_code=code,
		error_message=message,
		details=export_rules.details(exports),
	)


def _publish(company: str, requester: str | None, *, queued: bool = False) -> None:
	"""Send every user of the page, and the person who asked, the fetch_status answer that user would get.

	The message tells of a run that ended, and is sent once its transaction is committed: no fetch is running in it,
	although the lock is held until that commit. Nor is one queued when the run is the queued job itself, which the
	queue still names while this is written; after any other run, a job that waits in the queue is one more fetch to
	come, and the message says so.

	Every user of the page gets it, not only the one who pressed the button: a scheduled run has no one who asked,
	and a page open elsewhere would otherwise show a stale last fetch and miss the new entries. The event is sent
	once per user, to the room of that user alone (publish_realtime with `user`, frappe/realtime/__init__.py:71-73
	at v16.61.0), so each message is cut to its reader: the whole status for a user who may read the Kimai Fetch
	Log, the status without the sentence of an error and the counters of the log for everybody else (`_for_user`).
	The two project roles of the page hold no right on that log. after_commit holds the message until the runner
	has committed, so a page that reloads on it reads the stored record."""
	import frappe
	from frappe.utils.user import get_users_with_role

	from stempelwerk import companies
	from stempelwerk.api_contract import PAGE_ROLES

	state = status(company)
	ended = dataclasses.replace(state, running=False, queued=state.queued and not queued)
	users = {user for role in PAGE_ROLES for user in get_users_with_role(role)}
	if requester and requester != "Guest":
		users.add(requester)
	# A message names the company, so it goes to nobody who may not see it.
	for user in sorted(user for user in users if companies.may_see(company, user)):
		frappe.publish_realtime(FETCH_EVENT, _for_user(ended, user).as_json(), user=user, after_commit=True)


def _newest_record(company: str, fields: list[str]):
	"""The newest record of a connection in the fetch log by the time it was written, or None. Not by its start: a start that a
	wrong clock put in the future would otherwise stay the newest for good."""
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_fetch_log.kimai_fetch_log import DOCTYPE

	records = frappe.get_all(
		DOCTYPE, filters={"company": company}, fields=fields, order_by="creation desc", limit=1
	)
	return records[0] if records else None


def run(company: str):
	"""Fetch the open set of the Kimai of a company into draft Timesheets and answer the FetchResult of the run; never raises for
	what Kimai, the settings or ERPNext refuse."""
	import frappe
	from frappe import _

	from stempelwerk.kimai import site

	started = datetime.now(UTC)
	settings = site.connection(company)
	token = settings.get_password("api_token", raise_exception=False)
	# The attempts of the catch-up, which `_run` notes as soon as it has them: they are committed, so a run that
	# stops later still counts them.
	caught_up: list = []
	try:
		result = _run(settings, token, started, caught_up)
	except site.queue_timeout():
		# The job's time is up: no result is made of it here, the run ends (`fetch_and_log`, `_timed_out`).
		raise
	except Exception:
		# Something no rule foresaw, such as a lost database connection: what this run wrote and did not commit is
		# undone, and the run still ends with a result. The traceback goes to the Error Log, which never sees the
		# token.
		frappe.db.rollback()
		frappe.log_error(title="Stempelwerk fetch")
		result = _unexpected(started, caught_up)
	return result.withholding(token, _("This text was withheld because it contained the API token."))


def _failed(started, code: str, message: str):
	from stempelwerk.kimai.fetch_result import FetchResult

	return FetchResult(started=started, finished=datetime.now(UTC), error_code=code, error_message=message)


def _run(settings, token, started, caught_up: list):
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
		interval=settings.fetch_interval,
	)
	if refused is fetch_rules.Refusal.DISABLED:
		return _failed(
			started, refused.value, _("Fetching from Kimai is switched off in the Kimai connection.")
		)
	if refused is not None:
		return _failed(
			started,
			refused.value,
			_(
				"The Kimai connection is incomplete: fetching needs the Kimai address, the API token and the start date."
			),
		)
	if site.migration_pending():
		return _failed(started, "migration_pending", messages.migration_pending_text(_))
	try:
		table = mapping_table(settings.company)
	except MappingError:
		return _failed(
			started,
			"mapping_invalid",
			_("A Kimai Mapping record breaks the rules of the mapping; correct it before fetching."),
		)

	start_date = getdate(settings.start_date)
	exports = ()
	# The marking of this run keeps to a budget of the job's timeout, counted from here (CATCH_UP_SHARE, MARK_SHARE).
	begun = export.clock()
	budget = job_timeout()
	try:
		client = site.client(settings.company)
		# The export marks Kimai did not take before are caught up first, so the open set read below already reflects
		# them: an entry marked now has left it, and the stored Timesheets read next say so (`_Stored`). Only after
		# the whole open set is read is anything written, and what was written is committed before the entries of
		# the stored drafts are marked in Kimai.
		exports = export.catch_up(client, settings.company, deadline=begun + CATCH_UP_SHARE * budget)
		caught_up.extend(exports)
		stored = _Stored(settings)
		collected = fetch_rules.collect(
			parse_page(page.entries) for page in client.timesheet_pages(fetch_rules.query(start_date))
		)
		own, others = site.shared_customers(settings.company)
		if own is None:
			# One request: its total header is the count, however many running entries there are.
			running = client.timesheet_count(fetch_rules.running_query(start_date))
		else:
			query = fetch_rules.running_query(start_date, read=True)
			running = sum(
				entry.project.customer.id in own
				for page in client.timesheet_pages(query)
				for entry in parse_page(page.entries).entries
			)
	except KimaiError as error:
		# A read that did not get through writes nothing: half a set cannot tell which drafts to remove, and the
		# next run reads the whole set again anyway. What the catch-up settled before it stays settled and counted.
		return _stopped(started, exports, error.code.value, site.describe(error))

	tally = dict.fromkeys(
		("created", "updated", "unchanged", "removed", "not_saved", "unmapped"),
		0,
	)
	own_only = _own_only(client, collected)
	split = fetch_rules.split(collected.entries, own, others)
	# First, so that the cap of fetch_result.MAX_DETAILS never cuts the one warning of the run.
	details = [fetch_rules.own_only(messages.own_entries_text(_))] if own_only else []
	details += [
		fetch_rules.undistributed(messages.undistributed_text(customer.id, customer.name, count, _))
		for customer, count in split.undistributed
	]
	details += [fetch_rules.unreadable(error) for error in collected.refused]
	details += export_rules.details(exports)
	caught = export_rules.summarise(exports)
	writer = _Writer(
		settings, table, stored, tally, details, marks=export.marks_after_import(settings.company)
	)
	for entry in split.own:
		writer.keep(entry)
	writer.remove_vanished(collected, foreign=split.foreign)
	marks = _mark_stored(client, settings.company, writer.to_mark, deadline=begun + MARK_SHARE * budget)
	marked = export_rules.summarise(marks)
	# An entry deleted in Kimai between the read and the mark is named by no detail: its draft has no mark and no
	# flag, so the next run removes and counts it as every entry that left the open set. An entry edited in Kimai
	# between the read and the mark (export_rules.changed_in_kimai) is named and counted, as one the catch-up
	# found changed is: it is neither marked nor pending, and a run that marked nothing for that reason has to say
	# so. The next run reads it in the open set and counts it as updated and marked, or reports the submitted
	# Timesheet it no longer matches.
	details += export_rules.details(
		attempt for attempt in marks if not attempt.settled or attempt.outcome is export_rules.Outcome.CHANGED
	)

	counters = Counters(
		read=len(split.own),
		skipped_running=running if own is not None else max(running, collected.running),
		refused=len(collected.refused),
		marked=marked.marked,
		# One meaning per counter: what the catch-up found changed is counted as changed, with what the marks of
		# this run found changed, and not as caught up.
		export_caught_up=caught.settled - caught.changed,
		export_pending=caught.pending + marked.pending,
		export_changed=caught.changed + marked.changed,
		users=len(fetch_rules.users_of(split.own)),
		own_only=len(collected.entries) if own_only else 0,
		undistributed=sum(count for _customer, count in split.undistributed),
		**tally,
	)
	return FetchResult(started=started, finished=datetime.now(UTC), counters=counters, details=details)


def _mark_stored(client, company: str, targets: list, *, deadline: float | None = None):
	"""Mark the entries of the drafts this run stored as exported in Kimai, and answer the attempts.

	The order is what keeps an entry from being marked without a Timesheet: the run wrote each draft with its mark
	flagged as pending inside the draft's own savepoint, so a draft ERPNext refused carries no flag and is not among
	`targets`; the transaction is committed (`_commit_stored`); and only then is Kimai asked, through the flag
	(stempelwerk.kimai.export.settle reads the names again and marks only what is flagged). A mark Kimai does not
	take leaves the flag set on a stored Timesheet, and the next run catches it up.

	Nothing raises once the commit is through, save the timeout of the queue. `deadline` ends the round when the
	run's time for marking is up (stempelwerk.kimai.export.settle). A run that raised here would be rolled back and reported as one of
	which nothing was kept (`run`), although its Timesheets are stored; so an error no rule foresaw goes to the Error
	Log and every target is answered as pending, which is the safe reading of flags nobody could check: the next run
	asks Kimai about each of them and toggles nothing that is marked already."""
	import frappe

	from stempelwerk.kimai import export, export_rules, site

	if not targets:
		return ()
	_commit_stored()
	try:
		return export.settle([target.timesheet for target in targets], client, company, deadline=deadline)
	except site.queue_timeout():
		# The one error that does leave: the job's time is up. The Timesheets are committed, their flags pending.
		raise
	except Exception:
		frappe.log_error(title=ERROR_TITLE)
		return tuple(export_rules.failed(target, export_rules.UNEXPECTED) for target in targets)


def _commit_stored() -> None:
	"""Commit the Timesheets of the run before their entries are marked in Kimai.

	A run that failed after the mark would otherwise roll its Timesheets back while Kimai keeps the marks: the
	entries would have left the open set and never be fetched again. Committed first, the worst a failure after
	this point leaves is a stored Timesheet whose flag is still pending, which the next run catches up.

	The run registers no commit or rollback callback before this point (`fetch_and_log` adds the release of its
	lock only after `run` returns), so the commit fires nothing of the fetch. In a test the fetch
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
	"""The Timesheets of one connection as they stand after the catch-up and before Kimai's open set is read: every one that
	carries a Kimai id, with its pending export flag and the time of its mark. Nothing else of the site is read about
	them: what a Timesheet is used for in ERPNext is no concern of the fetch."""

	def __init__(self, settings):
		import frappe

		from stempelwerk.timesheet_fields import (
			COMPANY,
			EXPORT_PENDING,
			EXPORTED_AT,
			KIMAI_ID,
			PROVIDER,
			STALE,
			STATE,
		)

		# Drafts and submitted and cancelled ones alike: the key of an entry is unique, so a cancelled Timesheet still holds it.
		self.existing = {
			row[KIMAI_ID]: row
			for row in frappe.get_all(
				"Timesheet",
				filters={PROVIDER: KIMAI, COMPANY: settings.company, KIMAI_ID: ["is", "set"]},
				fields=["name", "docstatus", KIMAI_ID, STATE, STALE, EXPORT_PENDING, EXPORTED_AT],
			)
		}


class _Writer:
	"""Writes the Timesheets of one run, entry by entry, and counts what it did."""

	def __init__(self, settings, table, stored: _Stored, tally: dict, details: list, *, marks: bool):
		from frappe.utils import get_system_timezone, now_datetime

		self.table = table
		self.tally = tally
		self.details = details
		self.company = settings.company
		self.instance_id = settings.instance_id
		self.employees: dict[str, str | None] = {}
		self.customers: dict[str | None, bool] = {}
		self.employee_required = bool(settings.require_employee_mapping)
		# Frappe keeps every Datetime as the naive wall-clock time of the site's zone.
		self.zone = ZoneInfo(get_system_timezone())
		self.now = now_datetime()
		self.projects: dict[str, tuple[str | None, str | None]] = {}
		self.existing = stored.existing
		# Whether a stored draft is flagged for its mark in Kimai, and the drafts this run flagged.
		self.marks = marks
		self.to_mark: list = []

	def _project(self, project: str | None) -> tuple[str | None, str | None]:
		"""The customer and the company of a mapped project, read once per run."""
		if project not in self.projects:
			self.projects[project] = project_values(project)
		return self.projects[project]

	def _employee_company(self, employee: str | None, row) -> str | None:
		"""The company of a mapped employee, read once per run; a submitted Timesheet that names one who moved to
		another company since stays right, so none is told for it."""
		if employee not in self.employees:
			self.employees[employee] = employee_company(employee)
		company = self.employees[employee]
		moved = company and company != self.company
		return None if moved and _submitted(row) and names_employee(row.name, employee) else company

	def _customer_elsewhere(self, customer: str | None, row) -> bool:
		"""Whether the mapped customer is restricted to other companies, read once per run; a submitted Timesheet
		that names it stays right (customer_elsewhere)."""
		if customer not in self.customers:
			self.customers[customer] = customer_elsewhere(self.company, customer)
		return self.customers[customer] and not (_submitted(row) and names_customer(row.name, customer))

	def keep(self, entry):
		from stempelwerk.kimai import fetch_rules
		from stempelwerk.mapping.rules import resolve
		from stempelwerk.timesheet_fields import State, kimai_id_value

		result = resolve(entry, self.table, employee_required=self.employee_required)
		project_customer, project_company = self._project(result.project)
		row = self.existing.get(kimai_id_value(entry.id))
		try:
			draft = fetch_rules.draft_for(
				entry,
				result,
				zone=self.zone,
				company=self.company,
				project_company=project_company,
				employee_company=self._employee_company(result.employee, row),
				project_customer=project_customer,
				customer_elsewhere=self._customer_elsewhere(result.customer, row),
			)
		except ValueError:
			# References the app could not store with certainty: never written, only reported; a submitted Timesheet
			# can then not be shown to match Kimai, so it is marked.
			if _submitted(row):
				self._mark_stale(entry.id, row, fetch_rules.Problem.STALE_CHANGED)
			else:
				self._refuse(entry.id, fetch_rules.Problem.ERROR)
			return
		if row and row.docstatus == 2:
			# A cancelled Timesheet is history and still holds the unique Kimai id.
			self._refuse(entry.id, fetch_rules.Problem.CANCELLED)
			return
		if _submitted(row):
			self._check_submitted(entry.id, row, draft)
			return
		if row is None and not self._free_of_others(entry.id):
			self._refuse(entry.id, fetch_rules.Problem.HELD_ELSEWHERE)
			return
		outcome = self._save(entry.id, row, draft)
		if outcome is not None:
			self.tally[outcome] += 1
			if draft.state is State.UNMAPPED:
				self.tally["unmapped"] += 1

	def _free_of_others(self, entry_id: int) -> bool:
		"""Whether no other connection to the same Kimai has the Timesheet of an entry: its customer was in that list
		before. The key is unique on the site, so ERPNext would refuse a second one without saying why. The next run
		of the other connection removes its draft (`remove_vanished`); where it no longer fetches, this one does. A
		draft whose company has no connection, as after the app was installed again, was never given away: it stays."""
		import frappe

		from stempelwerk.kimai import site
		from stempelwerk.timesheet_events import FETCH_REMOVES
		from stempelwerk.timesheet_fields import COMPANY, ENTRY_KEY

		held = frappe.db.get_value(
			"Timesheet",
			{ENTRY_KEY: entry_key(KIMAI, self.instance_id, entry_id)},
			["name", "docstatus", COMPANY],
			as_dict=True,
		)
		if not held:
			return True
		off = {row.company for row in site.connections() if not row.enabled} & set(
			site.siblings(self.company)
		)
		if held.docstatus != 0 or held[COMPANY] not in off:
			return False
		frappe.db.savepoint(_SAVEPOINT)
		try:
			frappe.delete_doc("Timesheet", held.name, ignore_permissions=True, flags={FETCH_REMOVES: True})
		except site.queue_timeout():
			raise
		except Exception:
			frappe.db.rollback(save_point=_SAVEPOINT)
			frappe.clear_messages()
			return False
		frappe.db.release_savepoint(_SAVEPOINT)
		return True

	def _check_submitted(self, entry_id: int, row, draft):
		"""ERPNext lets no one edit or delete a submitted Timesheet (frappe/model/document.py:3318,
		_validate_update_after_submit, at v16.61.0), and cancelling it would leave the unique Kimai id on the
		cancelled one. So a submitted Timesheet whose entry is still in Kimai's open set is marked stale while it
		differs from Kimai, with the change reported and not applied, and the mark goes once it matches again."""
		import frappe

		from stempelwerk.kimai import export_rules, fetch_rules
		from stempelwerk.timesheet_fields import LAST_SEEN, REFERENCES, STALE

		if fetch_rules.changed(draft, stored_values(frappe.get_doc("Timesheet", row.name))):
			self._mark_stale(entry_id, row, fetch_rules.Problem.STALE_CHANGED)
			return
		# The references take the digest when they had none; the stale mark goes. What the open entry means for the
		# mark is decided as for a draft (`_seen_open`): with the mark switched on, a submitted Timesheet that matches
		# Kimai is flagged and its entry marked after the commit, which is how a Timesheet submitted while the mark
		# was off gets its mark; with the mark off, a flag or the time of a mark left from before goes. A Timesheet
		# that differs from Kimai never gets here: a mark would lock in Kimai what ERPNext does not hold.
		mark, flags = self._seen_open(row)
		values = {LAST_SEEN: self.now, REFERENCES: draft.references, STALE: None, **mark}
		frappe.db.set_value("Timesheet", row.name, values, update_modified=False)
		if flags:
			self.to_mark.append(export_rules.Target(row.name, entry_id))
		self.tally["unchanged"] += 1

	def _mark_stale(self, entry_id: int, row, problem):
		"""Say on a submitted Timesheet why it no longer matches Kimai, and report it on every run until it is
		resolved. Only fields that may change after submit, written without a new modified time."""
		import frappe

		from stempelwerk.kimai import fetch_rules
		from stempelwerk.timesheet_fields import STALE

		reason = fetch_rules.stale_reason(problem)
		frappe.db.set_value("Timesheet", row.name, STALE, reason.value, update_modified=False)
		self._refuse(entry_id, problem)

	def _seen_open(self, row) -> tuple[dict, bool]:
		"""What to write about the mark on a Timesheet whose entry was read in Kimai's open set, and whether that
		flags it for the mark (fetch_rules.seen_open). `row` is None for an entry that has no Timesheet yet."""
		from stempelwerk.kimai import fetch_rules
		from stempelwerk.timesheet_fields import EXPORT_PENDING, EXPORTED_AT

		row = row or {}
		seen = fetch_rules.seen_open(
			marks=self.marks, pending=row.get(EXPORT_PENDING), exported_at=row.get(EXPORTED_AT)
		)
		if seen is fetch_rules.Seen.FLAG:
			return {EXPORT_PENDING: 1}, True
		if seen is fetch_rules.Seen.FORGET:
			return {EXPORT_PENDING: 0, EXPORTED_AT: None}, False
		return {}, False

	def _save(self, entry_id: int, row, draft) -> str | None:
		"""Create or update the draft inside its own savepoint; the counter it adds to, or None when refused.

		With the mark switched on, the draft is flagged in the same savepoint: its entry is in Kimai's open set, so
		Kimai does not show the mark, whatever the Timesheet says. A draft whose flag was set already is left to the
		catch-up, which tried it at the start of this very run. With the mark switched off, a flag or the time of a
		mark left from before is taken off the draft instead (`_seen_open`)."""
		import frappe

		from stempelwerk.kimai import export_rules, fetch_rules, site
		from stempelwerk.timesheet_fields import COMPANY, ENTRY_KEY, LAST_SEEN, PROVIDER, REFERENCES

		pending, flags = self._seen_open(row)
		frappe.db.savepoint(_SAVEPOINT)
		try:
			if row is None:
				doc = frappe.new_doc("Timesheet")
				_fill(doc, draft, self.now)
				doc.update(
					{
						PROVIDER: KIMAI,
						COMPANY: self.company,
						ENTRY_KEY: entry_key(KIMAI, self.instance_id, entry_id),
						**pending,
					}
				)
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
		except site.queue_timeout():
			# Not a Timesheet ERPNext refused: the job's time is up, and the run ends.
			raise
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

	def remove_vanished(self, collected, *, foreign: frozenset[int] = frozenset()):
		"""Delete the drafts of entries that left Kimai's open set (deleted, exported elsewhere or no longer
		billable), and mark the submitted Timesheets of such entries stale, after a clean read only.

		A Timesheet whose entry the app itself marked as exported is neither: the mark is what took the entry out of
		the open set, so its absence says nothing about the entry (fetch_rules.marked). "Left the open set" applies
		only to an entry that is expected there.

		`foreign` are the entries of a shared Kimai whose customer another connection names by now: they left the set
		of this one, so their drafts make room for that company, which stores them with its next run. An entry whose
		customer no connection names is still seen here, and its Timesheet stays as it is."""
		import frappe

		from stempelwerk.kimai import fetch_rules, site
		from stempelwerk.timesheet_events import FETCH_REMOVES
		from stempelwerk.timesheet_fields import parse_kimai_id

		fetched = {entry.id for entry in collected.entries} - foreign
		# An entry of another connection was read as open just now, so a flag or the time of a mark on its Timesheet
		# says nothing about its absence.
		unmarked = {
			kimai_id: row
			for kimai_id, row in self.existing.items()
			if not _marked(row) or parse_kimai_id(kimai_id) in foreign
		}
		submitted = {kimai_id: row for kimai_id, row in unmarked.items() if _submitted(row)}
		for kimai_id in fetch_rules.vanished(submitted, fetched, clean=collected.clean):
			entry_id = parse_kimai_id(kimai_id)
			problem = (
				fetch_rules.Problem.STALE_MOVED if entry_id in foreign else fetch_rules.Problem.STALE_GONE
			)
			self._mark_stale(entry_id, submitted[kimai_id], problem)
		drafts = {kimai_id: row for kimai_id, row in unmarked.items() if row.docstatus == 0}
		gone = fetch_rules.vanished(drafts, fetched, clean=collected.clean)
		for kimai_id in gone:
			frappe.db.savepoint(_SAVEPOINT)
			try:
				# Past the release of the export mark (stempelwerk.timesheet_events): these drafts carry no mark, and
				# the fetch asks Kimai about none of the drafts it removes.
				frappe.delete_doc(
					"Timesheet", drafts[kimai_id].name, ignore_permissions=True, flags={FETCH_REMOVES: True}
				)
			except site.queue_timeout():
				raise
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
	"""Whether a stored Timesheet's entry is not expected in Kimai's open set (fetch_rules.marked)."""
	from stempelwerk.kimai import fetch_rules
	from stempelwerk.timesheet_fields import EXPORT_PENDING, EXPORTED_AT

	return fetch_rules.marked(exported_at=row.get(EXPORTED_AT), pending=row.get(EXPORT_PENDING))


def _submitted(row) -> bool:
	return bool(row) and row.docstatus == 1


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


def employee_company(employee: str | None) -> str | None:
	"""The company of a mapped employee, None without one or when the record is gone."""
	import frappe

	return frappe.db.get_value("Employee", employee, "company") if employee else None


def customer_elsewhere(company: str, customer: str | None) -> bool:
	"""Whether ERPNext restricts a mapped customer to companies other than the one of the connection. A Timesheet that
	was submitted for the customer before that stays as it is: ERPNext took it, and the restriction is about what
	comes after (`names_customer`)."""
	from stempelwerk import company_restriction

	return company_restriction.is_elsewhere(company, customer)


def names_customer(timesheet: str, customer: str | None) -> bool:
	"""Whether a stored Timesheet names this customer."""
	import frappe

	return frappe.db.get_value("Timesheet", timesheet, "customer") == customer


def names_employee(timesheet: str, employee: str) -> bool:
	"""Whether a stored Timesheet names this employee."""
	import frappe

	return frappe.db.get_value("Timesheet", timesheet, "employee") == employee


def _fill(doc, draft, now):
	"""Write the draft into the Timesheet and its one row."""
	from stempelwerk.timesheet_events import APP_WRITES
	from stempelwerk.timesheet_fields import KIMAI_ID, LAST_SEEN, REFERENCES

	doc.flags[APP_WRITES] = True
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
	way. Only the app's fields. The rates are cleared so that ERPNext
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
