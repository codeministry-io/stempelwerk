"""The export mark in Kimai: set for every entry whose Timesheet the fetch has stored, and caught up by the next
fetch when Kimai did not take it at once.

The pending flag on the Timesheet is the only way to a mark. The fetch sets it in the transaction that stores the
Timesheet, ends that transaction and only then calls `settle`; whatever could not be marked keeps its flag, and
every fetch starts with `catch_up`, which tries all flagged Timesheets again. Kimai cannot be rolled back with the
site's database: an entry marked for a Timesheet that was never stored would leave Kimai's open set and never be
fetched again. A flag that is read here belongs to a stored Timesheet.

Kimai's export endpoint toggles the mark, so the client reads the entry first and toggles only an entry that is not
exported (KimaiClient.set_exported). The same read says whether the entry is still the one the Timesheet was stored
from: the mark locks an entry in Kimai and takes it out of the open set, so an entry edited since, between the read
of the open set and its mark or since an earlier run left its mark pending, is not toggled. Its flag is cleared
instead (export_rules.changed_in_kimai, `_stored`), and the next read of the open set brings the Timesheet up to
date and flags it again. Two rounds, a catch-up and the marking after an import of two workers, never
ask Kimai about the same entry at once: a lock in Frappe's Redis cache per Timesheet, taken without waiting and held
until the flag is committed, leaves the entry to the round holding it (export_rules.BUSY), as two interleaved
toggles could leave Kimai without the mark while the flag is cleared. A cache that cannot be asked for the lock
leaves the entry pending as well (export_rules.LOCK_UNAVAILABLE).

No row lock is held while Kimai answers (two requests of up to 15 seconds each per entry): a person saving the
Timesheet would otherwise wait on the lock until the database gives up (innodb_lock_wait_timeout). So `settle` reads
what is pending without a lock, reads each entry once more when its turn comes (`_current`), asks Kimai, and only
then writes the flag and the time of the mark and ends the transaction (`_write_flag`, `_end_entry`).

A failure never raises: the Timesheet is stored already. It leaves the flag set and is answered as an attempt with a
stable code, which the fetch counts and names in its log; no attempt carries the token or a text of Kimai. That holds
for an error no rule foresaw as well (`_settle_guarded`): it goes to the Error Log, and the round goes on with the
next entry. The one exception that does leave a round is the timeout of the queue the fetch runs in
(stempelwerk.kimai.site.queue_timeout): swallowed, it would let the job run on without a limit.

A round does not ask about every entry at any price. Each entry costs two requests of up to the client's timeout,
and the fetch is a queue job with a timeout of its own. So a round ends at a refused token, which is the same
answer for every entry, and at a Kimai that does not answer; it ends after export_rules.PERMISSION_REFUSALS
missing permissions in a row, as Kimai decides a permission per entry and one refusal says nothing about the next
(export_rules.ends_round); and it ends when the time the fetch gives it is up (`deadline`). The entries it did not
get to stay pending and are reported in one row. The next catch-up starts behind the entry the last one stopped at
(`_resume_point`), so that the entries at the front of the order cannot keep the others from their turn for good.
That place belongs to the catch-up alone: the marks after an import are another list of names, and a round of
them that got through says nothing about where the catch-up stands.
Frappe is imported inside the functions, so the pure modules of the package stay importable without a
bench.

The mark is taken back in one place: when a Timesheet is deleted (`release_for_delete`, called by the on_trash hook
in stempelwerk.timesheet_events). There a failure does raise, since the delete it refuses has not happened yet.
"""

import contextlib
import time

from stempelwerk.keys import KIMAI
from stempelwerk.kimai import export_rules

# How long the lock of one entry outlives a dead worker: both requests at the client's full timeout and the flag
# write fit in it with room to spare, so a live round never loses its lock midway.
ENTRY_LOCK_SECONDS = 120
# The title of the Error Log of an attempt that stopped at an error no rule foresaw.
ERROR_TITLE = "Stempelwerk export mark"
# The key in Frappe's cache of the Timesheet the last catch-up stopped at, behind which the next catch-up starts.
# Lost with the cache, it costs nothing but the order: the next catch-up starts with the first name again.
RESUME_KEY = "stempelwerk_export_mark_resume"


def clock() -> float:
	"""The clock a deadline of `settle` is read on: seconds that only move forward, whatever the wall clock does."""
	return time.monotonic()


def catch_up(client, company: str, *, deadline: float | None = None) -> tuple[export_rules.Attempt, ...]:
	"""The fetch's retry of every pending Timesheet, with the fetch's client. The flag of each entry is committed on
	its own (`_end_entry`), so the fetch calls this before it writes anything of its own. `deadline` is that of
	`settle`.

	With the mark switched off nothing is tried and Kimai is not asked (`settle`): the flags stay as they are, and
	the first fetch after the mark is switched on again catches them up.

	A Timesheet whose Kimai customer another connection names by now is left out: its entry goes to that company, and
	a mark would take it out of what that one reads."""
	import frappe

	from stempelwerk.kimai import site
	from stempelwerk.timesheet_fields import COMPANY, EXPORT_PENDING, KIMAI_ID, PROVIDER, REFERENCES

	rows = frappe.get_all(
		"Timesheet",
		filters={
			PROVIDER: KIMAI,
			COMPANY: company,
			EXPORT_PENDING: 1,
			KIMAI_ID: ["is", "set"],
			"docstatus": ["<", 2],
		},
		fields=["name", REFERENCES],
		order_by="name asc",
	)
	foreign = site.customers_named_elsewhere(company)
	names = [row.name for row in rows if not (foreign and _customer_of(row[REFERENCES]) in foreign)]
	return settle(names, client, company, deadline=deadline, resume=True)


def _customer_of(references: str | None) -> int | None:
	"""The Kimai customer the stored references of a Timesheet name, or None when they cannot be read."""
	from stempelwerk.timesheet_fields import ReferencesError, load_references

	try:
		return load_references(references).customer.id
	except ReferencesError:
		return None


def settle(
	names: list[str], client, company: str, *, deadline: float | None = None, resume: bool = False
) -> tuple[export_rules.Attempt, ...]:
	"""Mark the Kimai entry of each pending Timesheet among `names` as exported, and clear the flag of each one that
	is settled. The caller's transaction holds nothing that is not committed: the flag of each entry is committed on
	its own (`_end_entry`). Never raises for what Kimai answers.

	This is the one way to a request that sets a mark, so the switch of the settings is asked here once more, for
	the catch-up and for a round alike: switched off, there is no attempt, no request and no change of a flag.

	The round ends early at an attempt that would repeat for the entries behind it, or at the last of too many
	missing permissions in a row (export_rules.ends_round), and, when `deadline` is given, a reading of `clock`,
	as soon as the clock has reached it before an entry's turn. An entry whose turn has come is finished, which
	takes two requests of the client's timeout at most. The entries the round did not get to are answered as left
	pending, with the code of the stop and without a request.

	`resume` is the catch-up's alone, which works all pending Timesheets: it starts behind the Timesheet the last
	catch-up stopped at, notes the last one it asked about when it stops, and forgets the note when it got
	through, so the order is that of the names again. Every other round, the marks after an import, works its own
	names from the front and neither reads nor writes that note: what it did not get to is pending, and so the
	catch-up's from the next fetch on."""
	if not marks_after_import(company):
		return ()
	after = _resume_point(company) if resume else None
	stopped = None
	last = None
	refusals = 0
	attempts = []
	for target in export_rules.resume_after(_targets(names), after):
		if stopped is None and deadline is not None and clock() >= deadline:
			stopped = export_rules.TIME_BUDGET
		if stopped:
			attempt = export_rules.left_pending(target, stopped)
		else:
			attempt = _settle_guarded(client, target)
			last = target
			refusals = export_rules.refusals_in_a_row(refusals, attempt)
			if export_rules.ends_round(attempt, refusals):
				stopped = attempt.code
		attempts.append(attempt)
	if not resume:
		return tuple(attempts)
	if stopped and last is not None:
		_note_resume_point(company, last.timesheet)
	elif not stopped and after is not None:
		_note_resume_point(company, None)
	return tuple(attempts)


def resume_key(company: str) -> str:
	return f"{RESUME_KEY}|{company}"


def _resume_point(company: str) -> str | None:
	"""The Timesheet the last catch-up stopped at, or None: after one that got through, or when the cache cannot
	be asked, which costs only the order."""
	import frappe

	from stempelwerk.kimai import site

	try:
		return frappe.cache.get_value(resume_key(company))
	except site.queue_timeout():
		raise
	except Exception:
		# The error class belongs to the Redis client under Frappe's cache, which the app does not import.
		return None


def _note_resume_point(company: str, timesheet: str | None) -> None:
	import frappe

	from stempelwerk.kimai import site

	try:
		if timesheet is None:
			frappe.cache.delete_value(resume_key(company))
		else:
			frappe.cache.set_value(resume_key(company), timesheet)
	except site.queue_timeout():
		raise
	except Exception:
		# As in `_resume_point`: a note that cannot be written costs only the order of the next catch-up.
		return


def marks_after_import(company: str | None) -> bool:
	"""Whether a fetch marks the entries whose Timesheets it stored as exported in Kimai: the switch "Mark entries as
	exported after import" of the settings, on as shipped. Switched off, an entry stays in Kimai's open set, and
	every later fetch follows it there: it takes over what changes and removes what vanishes."""
	from stempelwerk import settings_rules
	from stempelwerk.kimai import site

	return site.switch(company, settings_rules.MARK_AFTER_IMPORT)


def releases_on_delete(company: str | None) -> bool:
	"""Whether deleting a Timesheet takes the export mark of its entry back in Kimai: the switch "Release the mark
	when a Timesheet is deleted" of the settings, on as shipped. Switched off, a Timesheet is deleted without a
	request and its entry stays marked."""
	from stempelwerk import settings_rules
	from stempelwerk.kimai import site

	return site.switch(company, settings_rules.RELEASE_ON_DELETE)


def release_for_delete(doc) -> None:
	"""Take the export mark of the Kimai entry of a Timesheet back before the Timesheet is deleted, or raise
	`frappe.ValidationError` with the reason, so that the delete does not happen: an entry that stayed marked in
	Kimai without a Timesheet would never be fetched again.

	What the Timesheet says about its mark is read from the database with a locking read, which answers the last
	committed values whatever read view the transaction has (`frappe.delete_doc` holds the row lock already): the
	copy in memory may be older than a flag a round committed in between.

	The entry's cache lock keeps a marking round away, as in `_settle_one`: a round that holds it refuses the delete
	(export_rules.BUSY there, a sentence here). Once Kimai shows no mark the lock is kept until the transaction of
	the delete ends (`_hold`): a round reading the still committed pending flag of a Timesheet that is about to go
	would otherwise mark its entry again, and the delete would then leave it marked. A delete that is refused frees
	the lock at once. A release whose delete is rolled back afterwards, by a link another document holds for
	instance, leaves a Timesheet whose entry is back in Kimai's open set: the next fetch finds both and marks the
	entry again.

	The two switches of the settings decide together. With the release switched off, the Timesheet is deleted
	without a request and its entry stays marked. With the release on and the mark off, a Timesheet that carries a
	mark or a pending one is not deleted and Kimai is not asked: switched off, the mark means that the app changes
	no time entry in Kimai, and the release switched on means that no Timesheet goes while its entry stays marked.
	A Timesheet that carries neither is deleted without a request, whatever the switches say.

	Nothing is written and nothing is committed here. Kimai is asked while the row lock of the delete is held, two
	requests of up to the client's timeout each; a round that wants to write the flag of this Timesheet meanwhile
	answers export_rules.LOCKED and tries again."""
	import frappe
	from frappe import _

	from stempelwerk.kimai import messages
	from stempelwerk.timesheet_fields import COMPANY, EXPORT_PENDING, EXPORTED_AT, KIMAI_ID, PROVIDER

	stored = frappe.db.get_value(
		"Timesheet",
		doc.name,
		[PROVIDER, COMPANY, KIMAI_ID, EXPORTED_AT, EXPORT_PENDING],
		as_dict=True,
		for_update=True,
	)
	if not stored or stored[PROVIDER] not in (None, "", KIMAI):
		return
	company = stored[COMPANY]
	if not releases_on_delete(company):
		return
	target = export_rules.release_target(
		doc.name, stored[KIMAI_ID], exported_at=stored[EXPORTED_AT], pending=stored[EXPORT_PENDING]
	)
	if target is None:
		return
	# With the mark switched off the app changes no time entry in Kimai, and taking a mark back is such a change.
	# The release is switched on, so the Timesheet is not deleted with its entry left marked either: the delete
	# waits for one of the two switches, and Kimai is not asked.
	reason = _release(target, company) if marks_after_import(company) else messages.release_mark_off_text(_)
	if reason is not None:
		frappe.throw(messages.release_refused_text(reason, _), title=messages.release_title(_))


def free_held() -> None:
	"""Free the cache locks of the entries whose mark this transaction took back. It runs when the transaction ends,
	by commit or rollback (`_hold`)."""
	held = _held()
	while held:
		_name, lock = held.popitem()
		# A lock that expired already refuses the release, and so it is free either way.
		with contextlib.suppress(Exception):
			lock.release()


def _held() -> dict:
	"""The cache locks this transaction keeps, by Timesheet. They live in the flags of the request or job, which
	holds one transaction at a time."""
	import frappe

	if frappe.flags.stempelwerk_released is None:
		frappe.flags.stempelwerk_released = {}
	return frappe.flags.stempelwerk_released


def _hold(timesheet: str, lock) -> None:
	"""Keep the lock of a released entry until the transaction ends. Exactly one of the two callbacks runs, as a
	commit drops the rollback callbacks and a rollback the commit ones (frappe/database/database.py:1227-1268 at
	v16.61.0); a rollback to a savepoint runs neither, so the lock outlives it, and a second delete in the same
	transaction finds it in `_held`. The lock expires after ENTRY_LOCK_SECONDS should the worker die."""
	import frappe

	held = _held()
	if timesheet in held:
		return
	held[timesheet] = lock
	frappe.db.after_commit.add(free_held)
	frappe.db.after_rollback.add(free_held)


def _release(target: export_rules.Target, company: str | None) -> str | None:
	"""Ask Kimai to take the mark of one entry back, under the entry's cache lock. None when Kimai shows no mark
	afterwards, else the translated reason why that is not certain. Settings without an address or a token raise
	their own `frappe.ValidationError` (stempelwerk.kimai.site.client), which refuses the delete as well."""
	import frappe
	from frappe import _

	from stempelwerk.kimai import messages, site
	from stempelwerk.kimai.client import KimaiError

	lock = _held().get(target.timesheet)
	if lock is None:
		lock = frappe.cache.lock(entry_lock_key(target.timesheet), timeout=ENTRY_LOCK_SECONDS, blocking=False)
		try:
			acquired = lock.acquire()
		except Exception:
			# The error class belongs to the Redis client under Frappe's cache, which the app does not import.
			return messages.release_lock_text(_)
		if not acquired:
			return messages.release_busy_text(_)
	done = False
	try:
		try:
			site.client(company).set_exported(target.entry_id, False)
		except KimaiError as error:
			if not export_rules.released(error.code.value):
				return site.describe(error)
		done = True
		return None
	finally:
		if done:
			_hold(target.timesheet, lock)
		elif target.timesheet not in _held():
			with contextlib.suppress(Exception):
				lock.release()


def entry_lock_key(timesheet: str) -> bytes:
	"""The site's key of the lock that one round holds on a Timesheet while it asks Kimai about its entry."""
	import frappe

	return frappe.cache.make_key(f"stempelwerk_export_mark|{timesheet}")


def _settle_guarded(client, target: export_rules.Target) -> export_rules.Attempt:
	"""One entry, with whatever no rule foresaw answered as a pending attempt instead of raised.

	The Timesheets of a round are committed before it starts, so an error here must not reach a caller that would
	take it for a failed run and roll back (the timeout of the queue is the one that must, see below): the stored Timesheets stay, the flag of this entry stays set whether Kimai
	took the mark or not, and the next round asks Kimai what it shows. Nothing is rolled back here either: the only
	write of an entry is its flag, sent after Kimai answered. The traceback goes to the Error Log, which never sees
	the token."""
	import frappe

	from stempelwerk.kimai import site

	try:
		return _settle_one(client, target)
	except site.queue_timeout():
		# Not an error of this entry: the job's time is up, and the run has to end (site.queue_timeout).
		raise
	except Exception:
		frappe.log_error(title=ERROR_TITLE)
		return export_rules.failed(target, export_rules.UNEXPECTED)


def _settle_one(client, target: export_rules.Target) -> export_rules.Attempt:
	"""Ask Kimai about one entry under its cache lock, then write the flag. The lock is released only after the
	flag is committed, so the next round reads the flag this one wrote: `_current` reads it again once the lock is
	held."""
	import frappe

	from stempelwerk.kimai import site
	from stempelwerk.kimai.client import KimaiError

	lock = frappe.cache.lock(entry_lock_key(target.timesheet), timeout=ENTRY_LOCK_SECONDS, blocking=False)
	try:
		acquired = lock.acquire()
	except site.queue_timeout():
		raise
	except Exception:
		# The cache cannot be reached, so another round asking at this moment cannot be ruled out: the entry waits.
		# The error class belongs to the Redis client under Frappe's cache, which the app does not import.
		return export_rules.unattempted(target, export_rules.LOCK_UNAVAILABLE)
	if not acquired:
		return export_rules.unattempted(target, export_rules.BUSY)
	try:
		if not _current(target):
			# Another round cleared the flag after this one read its targets, under the lock now held: Kimai took
			# the mark from it. Nothing is left to do.
			return export_rules.succeeded(target, changed=False)
		stored = _stored(target)
		zone = _site_zone()
		try:
			# The toggle is sent only for the entry the Timesheet was stored from (export_rules.same_entry).
			result = client.set_exported(
				target.entry_id, True, confirm=lambda data: export_rules.same_entry(data, stored, zone)
			)
		except KimaiError as error:
			attempt = export_rules.failed(target, error.code.value)
		else:
			if result.exported:
				attempt = export_rules.succeeded(target, changed=result.changed)
			else:
				attempt = export_rules.changed_in_kimai(target)
		if attempt.settled:
			attempt = _write_flag(attempt)
		return attempt
	finally:
		# A lock that expired already refuses the release, and so it is free either way.
		with contextlib.suppress(Exception):
			lock.release()


def _current(target: export_rules.Target) -> bool:
	"""Whether the target's flag is still set, read once the entry's cache lock is held.

	`settle` reads all its targets before the first request, and a round works them one by one, so a target can be
	minutes old when its turn comes: in between, another round may have marked the entry and cleared the flag. Every
	round clears a flag only while it holds the entry's cache lock and commits before releasing it (`_end_entry`,
	then the release in `_settle_one`), so this read, taken under that lock, sees every clearing such a round did.

	It must see it in a read view that starts after the lock was taken: InnoDB's REPEATABLE READ, Frappe's default
	on MariaDB, gives every plain read of a transaction the view of its first read, which here may be the round's own
	`_targets` or the last entry that wrote nothing. So the transaction is ended first; nothing has written to it,
	as the docstring of `_end_entry` says. In a test that is no commit, and the one transaction sees every change of
	the test anyway. The read takes no lock: Kimai is asked next."""
	_end_entry()
	return bool(_targets([target.timesheet]))


def _stored(target: export_rules.Target) -> export_rules.Stored | None:
	"""What the Timesheet of a target holds of its Kimai entry, read in the read view `_current` has just started,
	without a lock: Kimai is asked next. None when the Timesheet is not the one row the app writes."""
	import frappe

	from stempelwerk.timesheet_fields import REFERENCES

	rows = frappe.get_all(
		"Timesheet Detail",
		filters={"parent": target.timesheet, "parenttype": "Timesheet", "parentfield": "time_logs"},
		pluck="from_time",
		limit=2,
	)
	references = frappe.db.get_value("Timesheet", target.timesheet, REFERENCES)
	return export_rules.stored_of(rows, references)


def _site_zone():
	"""The zone every Datetime of the site is kept in as naive wall-clock time, as the fetch writes them."""
	from zoneinfo import ZoneInfo

	from frappe.utils import get_system_timezone

	return ZoneInfo(get_system_timezone())


def _write_flag(attempt: export_rules.Attempt) -> export_rules.Attempt:
	"""Clear the flag of a settled entry and, when Kimai shows the mark, write when it was taken; then end the
	transaction. Answer the attempt as it stands after the write. An entry Kimai shows changed loses the flag and
	the time of an earlier mark alike (export_rules.changed_in_kimai).

	The write is the only statement of the entry that waits for a row lock, and it is sent after Kimai answered. A
	person saving the Timesheet at that moment holds its row; when the write cannot have it in time (a lock wait
	timeout, a deadlock, or a row changed since the read view under snapshot isolation, which Frappe raises as
	QueryDeadlockError, is_deadlocked in frappe/database/mariadb/database.py:26-28 at v16.61.0), the attempt is
	answered as export_rules.LOCKED and the flag stays set: the next round finds the entry marked in Kimai, toggles
	nothing and writes the flag then. Neither error leaves this function, so one entry never ends a round or a
	fetch. Only fields that may change on a submitted Timesheet are written, without a new modified time, so a form
	a person has open does not go stale."""
	import frappe
	from frappe.utils import now_datetime

	from stempelwerk.timesheet_fields import EXPORT_PENDING, EXPORTED_AT

	values = {EXPORT_PENDING: 0}
	if attempt.marked:
		values[EXPORTED_AT] = now_datetime()
	elif attempt.outcome is export_rules.Outcome.CHANGED:
		# Kimai has just shown the entry without a mark, so a time of a mark kept from before no longer holds; left
		# standing, it would keep the Timesheet from being expected in the open set (fetch_rules.marked).
		values[EXPORTED_AT] = None
	try:
		frappe.db.set_value("Timesheet", attempt.target.timesheet, values, update_modified=False)
	except frappe.QueryTimeoutError, frappe.QueryDeadlockError:
		attempt = export_rules.locked(attempt)
	_end_entry()
	return attempt


def _end_entry() -> None:
	"""End the transaction after the flag of one entry, so that its row lock lasts only for that write: InnoDB keeps
	the lock of an update until the transaction ends, not until the statement does. It ends it before the entry is
	read again as well (`_current`), so that read starts a read view of its own.

	The caller's transaction holds nothing uncommitted at this point. The catch-up comes first in a fetch run, which
	until then has read the settings and the mappings only; the marking after an import comes after the run has
	committed what it stored. The fetch registers the release of its run lock only after the run
	(stempelwerk/kimai/fetch.py, fetch_and_log), so a commit here fires none of its callbacks and makes durable only
	flags whose Kimai side is done already. In a test the fetch runs inside the test's transaction, which the test
	case rolls back afterwards (frappe/tests/classes/integration_test_case.py:72 at v16.61.0); a commit there would
	keep the test's data."""
	import frappe

	if frappe.in_test:
		return
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- ends the row lock of one entry's flag, see the docstring


def _targets(names: list[str]) -> tuple[export_rules.Target, ...]:
	"""The pending Timesheets among `names`, read without a lock: Kimai is asked next."""
	import frappe

	from stempelwerk.timesheet_fields import EXPORT_PENDING, KIMAI_ID

	if not names:
		return ()
	rows = frappe.get_all(
		"Timesheet",
		filters={"name": ["in", sorted(set(names))], EXPORT_PENDING: 1, "docstatus": ["<", 2]},
		fields=["name", KIMAI_ID],
		as_list=True,
	)
	return export_rules.targets(rows)
