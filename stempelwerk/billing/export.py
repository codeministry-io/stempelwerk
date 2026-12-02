"""The export mark in Kimai: set when a person submits a Sales Invoice that bills Kimai entries, taken back when the
invoice is cancelled, and caught up by the next fetch when Kimai could not be told at once.

The document events of Sales Invoice in hooks.py call `on_submit` and `on_cancel`. Frappe runs the controller's own
method first and the hooks of doc_events after it, composed in Document.hook (frappe/model/document.py:1519-1541
and :1925-1940 at v16.61.0); the new docstatus is written before (Document._save :846, then
run_post_save_methods :850 and :1723-1740). ERPNext has by then set `sales_invoice` on the billed time logs
(erpnext/accounts/doctype/sales_invoice/sales_invoice.py:596, on_submit) or cleared it (:697 in before_cancel and
:751, unlink_sales_invoice_from_timesheets in on_cancel); the Timesheets stay submitted either way. A draft invoice
never touches Kimai, so deleting one needs no hook here.

When Kimai is told: after the submit or cancel is committed, never inside it. The rule is that Kimai shows as
exported exactly what is really billed. An exception in any later on_submit hook, a failing GL entry or a lost
connection rolls the whole submit back (the request is rolled back on any exception, frappe/app.py:155-158, and
committed only after the response is built, :444-446), and Kimai cannot be rolled back with it: an entry marked from
inside the hook would stay exported for an invoice that does not exist, would leave Kimai's open set and would never
be fetched or billed again. So the hook only sets the pending flag on the Timesheets, inside the transaction of the
submit, and queues `job` with enqueue_after_commit (frappe/utils/background_jobs.py:205-207), which is dropped
together with the flag when the transaction rolls back (frappe/database/database.py:1249-1256). The job runs in a
worker, which commits after it returns, so the person's request never waits for Kimai either. Whatever the job
cannot do keeps its flag, and the next fetch retries it (`catch_up`). In tests, enqueue runs the job at once
(now=frappe.in_test, :152-154), inside the test's transaction.

The pending flag carries no direction: the job and the fetch derive the state an entry must have from the invoices
that list its Timesheet when they ask Kimai (export_rules.wanted_exported), so a submit followed by a cancel before
the job ran simply releases nothing.

No row lock is held while Kimai answers (two requests of up to 15 seconds each per entry): a person submitting or
cancelling an invoice updates the same Timesheets and would otherwise wait on the lock until the database gives up
(innodb_lock_wait_timeout). So `settle` reads what is pending without a lock, reads each entry once more when its
turn comes (`_current`), asks Kimai for the state wanted at that moment, and only then, per entry, locks the Timesheet, reads the listing invoices under a lock that is never waited for (`_write_flag`), decides with
export_rules.rechecked whether the state Kimai was just set to is still the one they ask for, writes the flag and
ends the transaction (`_end_entry`). Two rounds, two
jobs or a job and the fetch, never ask Kimai about the same entry at once: a lock in Frappe's Redis cache per
Timesheet, taken without waiting and held until the flag is committed, leaves the entry to the round holding it
(export_rules.BUSY), as two interleaved toggles could leave Kimai in the wrong state with the flag cleared. A cache
that cannot be asked for the lock leaves the entry pending as well, but reported (export_rules.LOCK_UNAVAILABLE).

A failure never raises: the person's submit has gone through already. It leaves the flag set, writes one Error Log
naming Timesheets and stable codes only, and sends the person one translated notice; neither carries the token or
a text of Kimai. An entry left only because another round holds its lock is no failure: that round is setting it at
that moment, so the job neither logs nor tells about it (export_rules.reported); its flag stays set, and the fetch
counts it as pending until it is settled. Frappe is imported inside the functions, so the pure modules stay importable without a bench.
"""

import contextlib

from stempelwerk.billing import export_rules

# The method enqueue runs after the commit.
JOB_METHOD = "stempelwerk.billing.export.job"
# Two requests per entry with the client's timeout of 15 seconds; an unreachable Kimai ends the round early
# (export_rules.ends_round), so only a slow Kimai with many entries comes near it.
JOB_TIMEOUT = 30 * 60
ERROR_TITLE = "Stempelwerk export mark"
# How long the lock of one entry outlives a dead worker: both requests at the client's full timeout and the flag
# write fit in it with room to spare, so a live round never loses its lock midway.
ENTRY_LOCK_SECONDS = 120


def on_submit(doc, method=None):
	"""Sales Invoice on_submit: the listed Kimai entries are to be marked exported."""
	_flag_and_queue(doc)


def on_cancel(doc, method=None):
	"""Sales Invoice on_cancel: the listed Kimai entries are to be released. ERPNext has cleared their time logs'
	`sales_invoice` already, so stempelwerk.billing.site reads them as open and they can be drafted again."""
	_flag_and_queue(doc)


def _flag_and_queue(doc):
	import frappe

	from stempelwerk.timesheet_fields import EXPORT_PENDING

	# A credit note never changes the mark (see export_rules).
	if doc.get("is_return"):
		return
	names = app_timesheets([row.time_sheet for row in doc.get("timesheets") or []])
	if not names:
		return
	frappe.db.set_value("Timesheet", {"name": ["in", names]}, EXPORT_PENDING, 1, update_modified=False)
	frappe.enqueue(
		JOB_METHOD,
		queue="short",
		timeout=JOB_TIMEOUT,
		enqueue_after_commit=True,
		now=frappe.in_test,
		timesheets=list(names),
		requester=frappe.session.user,
	)


def app_timesheets(listed: list[str | None]) -> tuple[str, ...]:
	"""The listed Timesheets that carry a Kimai id the app wrote; none for an invoice that is not from the app."""
	import frappe

	from stempelwerk.timesheet_fields import KIMAI_ID

	listed = sorted({name for name in listed if name})
	if not listed:
		return ()
	rows = frappe.get_all(
		"Timesheet",
		filters={"name": ["in", listed], KIMAI_ID: ["is", "set"], "docstatus": ["<", 2]},
		fields=["name", KIMAI_ID],
	)
	return export_rules.app_timesheets((row.name, row.get(KIMAI_ID)) for row in rows)


def job(timesheets: list[str], requester: str | None = None) -> None:
	"""The queued job of one submit or cancel: settle the given Timesheets that are still pending and tell the person
	who submitted what could not be done."""
	attempts = export_rules.reported(settle(timesheets))
	summary = export_rules.summarise(attempts)
	if summary.pending:
		_log(attempts)
	if summary.needs_notice and requester and requester != "Guest":
		_notify(summary, requester)


def catch_up(client) -> tuple[export_rules.Attempt, ...]:
	"""The fetch's retry of every pending Timesheet, with the fetch's client. The flag of each entry is committed on
	its own (`_end_entry`), so the fetch calls this before it writes anything of its own."""
	import frappe

	from stempelwerk.timesheet_fields import EXPORT_PENDING, KIMAI_ID

	names = frappe.get_all(
		"Timesheet",
		filters={EXPORT_PENDING: 1, KIMAI_ID: ["is", "set"], "docstatus": ["<", 2]},
		pluck="name",
		order_by="name asc",
	)
	return settle(names, client) if names else ()


def settle(names: list[str], client=None) -> tuple[export_rules.Attempt, ...]:
	"""Ask Kimai for the derived state of each pending Timesheet among `names` and clear the flag of each one that
	is settled. Without a client, one is built from the settings; settings that allow no request leave every
	Timesheet pending. Never raises for what Kimai answers."""
	targets = _targets(names)
	if not targets:
		return ()
	stopped = None
	if client is None:
		client, stopped = _client()
	attempts = []
	for target in targets:
		if stopped:
			attempt = export_rules.unattempted(target, stopped)
		else:
			attempt = _settle_one(client, target)
			if export_rules.ends_round(attempt):
				stopped = attempt.code
		attempts.append(attempt)
	return tuple(attempts)


def entry_lock_key(timesheet: str) -> bytes:
	"""The site's key of the lock that one round holds on a Timesheet while it asks Kimai about its entry."""
	import frappe

	return frappe.cache.make_key(f"stempelwerk_export_mark|{timesheet}")


def _settle_one(client, target: export_rules.Target) -> export_rules.Attempt:
	"""Ask Kimai about one entry under its cache lock, then write the flag. The lock is released only after the
	flag is committed, so the next round reads the flag this one wrote: `_current` reads it again once the lock is
	held, and the entry is asked for the state wanted at that moment, not the one `settle` read for all its targets
	at the start of the round."""
	import frappe

	from stempelwerk.kimai.client import KimaiError

	lock = frappe.cache.lock(entry_lock_key(target.timesheet), timeout=ENTRY_LOCK_SECONDS, blocking=False)
	try:
		acquired = lock.acquire()
	except Exception:
		# The cache cannot be reached, so another round asking at this moment cannot be ruled out: the entry waits.
		# Unlike a lock held by another round, no round is known to settle it, so this one is reported (the job's
		# Error Log and notice). The error class belongs to the Redis client under Frappe's cache, which the app does
		# not import.
		return export_rules.unattempted(target, export_rules.LOCK_UNAVAILABLE)
	if not acquired:
		return export_rules.unattempted(target, export_rules.BUSY)
	try:
		current = _current(target)
		if current is None:
			# Another round cleared the flag after this one read its targets, under the lock now held: it set Kimai to
			# the state the invoices asked for and confirmed that state before clearing. Nothing is left to do, and
			# asking Kimai for the state read before would undo it.
			attempt = export_rules.succeeded(target, changed=False)
		else:
			try:
				result = client.set_exported(current.entry_id, current.exported)
			except KimaiError as error:
				attempt = export_rules.failed(current, error.code.value)
			else:
				attempt = export_rules.succeeded(current, changed=result.changed)
			if attempt.settled:
				attempt = _write_flag(attempt)
	finally:
		# A lock that expired already refuses the release, and so it is free either way.
		with contextlib.suppress(Exception):
			lock.release()
	return attempt


def _current(target: export_rules.Target) -> export_rules.Target | None:
	"""The target as it stands now, read once the entry's cache lock is held: None when its flag is no longer set (or
	the Timesheet is no longer one the round would pick), otherwise with the state the invoices ask for now.

	`settle` reads all its targets before the first request, and a round works them one by one, so a target can be
	minutes old when its turn comes: in between, its invoice may have been cancelled and the cancel's job may have
	set Kimai and cleared the flag. Asking Kimai for the old state would undo that, and the flag the other round
	cleared would no longer say that Kimai is wrong. Every round clears a flag only while it holds the entry's cache
	lock and commits before releasing it (`_end_entry`, then the release in `_settle_one`), so this read, taken
	under that lock, sees every clearing such a round did.

	It must see it in a read view that starts after the lock was taken: InnoDB's REPEATABLE READ, Frappe's default
	on MariaDB, gives every plain read of a transaction the view of its first read, which here may be the round's own
	`_targets` or the last entry that wrote nothing. So the transaction is ended first; nothing has written to it,
	as the docstring of `_end_entry` says. In a test that is no commit, and the one transaction sees every change of
	the test anyway. The read takes no lock: Kimai is asked next, and `_write_flag` re-checks under a lock."""
	_end_entry()
	current = _targets([target.timesheet])
	return current[0] if current else None


def _write_flag(attempt: export_rules.Attempt) -> export_rules.Attempt:
	"""Re-check the invoices of a settled entry under a short lock and write its flag: cleared while the state Kimai
	was set to is still the wanted one, set otherwise. When the Timesheet row or the invoices cannot be locked in
	time, the flag is set again by a write that never waits (`_keep_pending`). Answer the attempt as it stands after
	the re-check.

	The lock order. The paths of the app that lock both tables take the Timesheet first and the invoices that list
	it after: create_draft (stempelwerk.billing.drafts._lock) and exclude/include. ERPNext's submit and cancel take
	the other order: Document.check_if_latest calls load_doc_before_save, which reads the invoice for_update
	(frappe/model/document.py:1364 and :1710 at v16.61.0), and only then update_time_sheet writes each Timesheet
	(erpnext/accounts/doctype/sales_invoice/sales_invoice.py:596 in on_submit, :697 in before_cancel, :940-950,
	db_update_all, at v16.61.0). No single order suits both, so only one lock here is ever waited for: the Timesheet
	row, taken first as the app's own paths take it. A submit or cancel waiting for it holds the invoice and nothing
	this round waits for. The invoices and their lines are then read with FOR UPDATE NOWAIT (MariaDB since 10.3): a
	lock a submit, a cancel or a draft holds on one of them fails the read at once instead of waiting, so no cycle
	can form, and the flag stays set for the next round (export_rules.LOCKED). Both reads are locking reads, which
	see the newest committed rows instead of the transaction's snapshot, so an invoice created or changed after the
	round's first read is seen. With snapshot isolation (innodb_snapshot_isolation, on by default since MariaDB
	11.6), a locking read of a row changed after that first read fails instead, which Frappe raises as
	QueryDeadlockError (is_deadlocked in frappe/database/mariadb/database.py:26-28 at v16.61.0); it leaves the flag
	set the same way. No lock is held while Kimai answers: both are taken after the request.

	When a lock cannot be had, the attempt is LOCKED and the flag is set to 1 once more, by a write that fails at once
	instead of waiting (`_keep_pending`). `_current` read the flag set under the entry's cache lock, and while that
	lock is held only a submit or a cancel writes the flag, which sets it (`_flag_and_queue`); so the flag is set
	already, and this write only covers a cache lock that was lost meanwhile (expired, or the cache restarted), after
	which another round may have cleared the flag while this one set Kimai to a state that is no longer wanted. If
	that write cannot be had either, nothing is written: the flag may then be 0 while Kimai shows the wrong state, but
	only if another round cleared it in between and both the re-check and the write failed. That residue is corrected
	by the next submit or cancel of an invoice listing the Timesheet, which sets the flag again, or by a person. No lock
	wait timeout and no deadlock leaves this function, so one entry never ends the job's round or the fetch."""
	import frappe

	from stempelwerk.timesheet_fields import EXPORT_PENDING

	timesheet = attempt.target.timesheet
	try:
		frappe.db.get_value("Timesheet", timesheet, "name", for_update=True)
		listings = frappe.db.sql(
			"""select invoice.docstatus, invoice.is_return
			from `tabSales Invoice Timesheet` line
			join `tabSales Invoice` invoice on invoice.name = line.parent
			where line.parenttype = 'Sales Invoice' and line.time_sheet = %(timesheet)s
			for update nowait""",
			{"timesheet": timesheet},
		)
		checked = export_rules.rechecked(attempt, export_rules.wanted_exported(listings))
		# Both locks are held here, so this write waits for nothing.
		frappe.db.set_value(
			"Timesheet", timesheet, EXPORT_PENDING, 0 if checked.settled else 1, update_modified=False
		)
	except frappe.QueryTimeoutError, frappe.QueryDeadlockError:
		checked = export_rules.locked(attempt)
		_keep_pending(timesheet)
	_end_entry()
	return checked


# One Timesheet row, locked or refused at once. MariaDB accepts NOWAIT (and WAIT n) on SELECT ... FOR UPDATE, LOCK
# TABLES and some DDL, not on UPDATE (https://mariadb.com/kb/en/wait-and-nowait/, MariaDB 10.3 and later), so the
# write that must not wait locks the row with this statement first, as the invoices are read in `_write_flag`.
LOCK_TIMESHEET_AT_ONCE = """select name from `tabTimesheet` where name = %(timesheet)s for update nowait"""


def _keep_pending(timesheet: str) -> None:
	"""Set the flag of a Timesheet whose re-check failed on a lock, without waiting for anything: the row is locked
	with NOWAIT, and only once it is held is the flag written, which then waits for nothing.

	The re-check failed in one of two ways. A lock wait timeout, also NOWAIT's refusal (ER_LOCK_WAIT_TIMEOUT), ends
	only the statement in InnoDB, so a Timesheet row locked before stays held and is granted again at once; a row
	another transaction holds is refused at once again. A deadlock, or a row changed since the read view under
	snapshot isolation, which Frappe raises as QueryDeadlockError as well, has rolled the whole transaction back:
	this write then starts a new one, which held nothing and wrote nothing, as the round's own writes before were
	committed by `_end_entry`, and `_end_entry` commits it after this function. Either way a second refusal is
	caught here and the flag stays as it is (see `_write_flag` for what that leaves)."""
	import frappe

	from stempelwerk.timesheet_fields import EXPORT_PENDING

	with contextlib.suppress(frappe.QueryTimeoutError, frappe.QueryDeadlockError):
		frappe.db.sql(LOCK_TIMESHEET_AT_ONCE, {"timesheet": timesheet})
		frappe.db.set_value("Timesheet", timesheet, EXPORT_PENDING, 1, update_modified=False)


def _end_entry() -> None:
	"""End the transaction after the flag of one entry, so that its row locks last only for that write: InnoDB keeps
	the lock of a locking read or of an update until the transaction ends, not until the statement does. It ends it
	before the entry is read again as well (`_current`), so that read starts a read view of its own.

	Both callers own a transaction that nothing before this has written to. The job runs in a worker, which commits
	after it returns (frappe/utils/background_jobs.py:305, execute_job, at v16.61.0). The catch-up comes first in a
	fetch run, which until then has read the settings and the mappings only and registers the release of its run
	lock only after the run (stempelwerk/kimai/fetch.py, fetch_and_log); a commit here fires none of the fetch's
	callbacks and makes durable only flags whose Kimai side is done already, which the fetch keeps on a refused read
	as well. In a test the job runs inline inside the submit (now=frappe.in_test, frappe/utils/background_jobs.py:152)
	and the fetch inside the test's transaction, which the test case rolls back afterwards
	(frappe/tests/classes/integration_test_case.py:72); a commit there would keep the test's data."""
	import frappe

	if frappe.in_test:
		return
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- ends the row locks of one entry's flag, see the docstring


def _targets(names: list[str]) -> tuple[export_rules.Target, ...]:
	"""The pending Timesheets among `names`, each with the state the invoices listing it ask for, read without a
	lock: Kimai is asked next, and `_write_flag` reads the invoices again under a short lock before the flag is
	written, so a state that changes in between is caught there."""
	import frappe

	from stempelwerk.timesheet_fields import EXPORT_PENDING, KIMAI_ID

	if not names:
		return ()
	timesheet = frappe.qb.DocType("Timesheet")
	rows = (
		frappe.qb.from_(timesheet)
		.select(timesheet.name, timesheet[KIMAI_ID])
		.where(timesheet.name.isin(sorted(set(names))))
		.where(timesheet[EXPORT_PENDING] == 1)
		.where(timesheet.docstatus < 2)
		.run()
	)
	if not rows:
		return ()
	line = frappe.qb.DocType("Sales Invoice Timesheet")
	invoice = frappe.qb.DocType("Sales Invoice")
	listings = (
		frappe.qb.from_(line)
		.join(invoice)
		.on(line.parent == invoice.name)
		.select(line.time_sheet, invoice.docstatus, invoice.is_return)
		.where(line.parenttype == "Sales Invoice")
		.where(line.time_sheet.isin([name for name, _stored in rows]))
		.run()
	)
	return export_rules.targets(rows, listings)


def _client():
	"""The client, or None and the code that leaves everything pending: settings switched off or incomplete, or an
	address or token the client refuses. Checked here instead of in site.client, whose refusal would also put a
	message in front of the person."""
	import frappe

	from stempelwerk.kimai import site
	from stempelwerk.kimai.client import KimaiError

	settings = frappe.get_single(site.SETTINGS)
	if not settings.enabled:
		return None, export_rules.SETTINGS_DISABLED
	token = settings.get_password("api_token", raise_exception=False)
	if not (settings.kimai_url or "").strip() or not (token or "").strip():
		return None, export_rules.SETTINGS_INCOMPLETE
	try:
		return site.client(), None
	except KimaiError as error:
		return None, error.code.value


def _log(attempts) -> None:
	"""One Error Log for the round: Timesheet, Kimai id and stable code of each pending entry, nothing of Kimai's."""
	import frappe

	lines = []
	for attempt in attempts:
		if attempt.settled:
			continue
		target = attempt.target
		wanted = "mark" if target.exported else "release"
		lines.append(f"{target.timesheet}: Kimai entry {target.entry_id}, {wanted} pending ({attempt.code})")
	frappe.log_error(title=ERROR_TITLE, message="\n".join(lines))


def _notify(summary: export_rules.Summary, requester: str) -> None:
	"""One notice to the person who submitted or cancelled, shown by the desk like frappe.msgprint. The job runs
	after the response has gone, so frappe.msgprint's message log would reach no one, and msgprint with
	realtime=True publishes to no user in particular (frappe/utils/messages.py:115-116); the same message is
	published to the person instead."""
	import frappe
	from frappe import _

	lines = []
	if summary.to_mark:
		lines.append(
			_("{0} time entries of the invoice could not be marked as exported in Kimai yet.").format(
				summary.to_mark
			)
		)
	if summary.to_release:
		lines.append(
			_("{0} time entries of the invoice could not be released in Kimai yet.").format(
				summary.to_release
			)
		)
	if summary.pending:
		lines.append(_("The next fetch from Kimai tries again."))
	if summary.gone:
		lines.append(
			_("{0} time entries no longer exist in Kimai, so nothing was left to change there.").format(
				summary.gone
			)
		)
	message = {"message": "<br>".join(lines), "title": _("Kimai not updated"), "indicator": "orange"}
	frappe.publish_realtime("msgprint", message, user=requester)
