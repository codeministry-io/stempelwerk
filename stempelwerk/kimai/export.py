"""The export mark in Kimai: set for every entry whose Timesheet the fetch has stored, and caught up by the next
fetch when Kimai did not take it at once.

The pending flag on the Timesheet is the only way to a mark. The fetch sets it in the transaction that stores the
Timesheet, ends that transaction and only then calls `settle`; whatever could not be marked keeps its flag, and
every fetch starts with `catch_up`, which tries all flagged Timesheets again. Kimai cannot be rolled back with the
site's database: an entry marked for a Timesheet that was never stored would leave Kimai's open set and never be
fetched again. A flag that is read here belongs to a stored Timesheet.

Kimai's export endpoint toggles the mark, so the client reads the entry first and toggles only an entry that is not
exported (KimaiClient.set_exported). Two rounds, a catch-up and the marking after an import of two workers, never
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
next entry. Frappe is imported inside the functions, so the pure modules of the package stay importable without a
bench.
"""

import contextlib

from stempelwerk.kimai import export_rules

# How long the lock of one entry outlives a dead worker: both requests at the client's full timeout and the flag
# write fit in it with room to spare, so a live round never loses its lock midway.
ENTRY_LOCK_SECONDS = 120
# The title of the Error Log of an attempt that stopped at an error no rule foresaw.
ERROR_TITLE = "Stempelwerk export mark"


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
	return settle(names, client)


def settle(names: list[str], client) -> tuple[export_rules.Attempt, ...]:
	"""Mark the Kimai entry of each pending Timesheet among `names` as exported, and clear the flag of each one that
	is settled. The caller's transaction holds nothing that is not committed: the flag of each entry is committed on
	its own (`_end_entry`). Never raises for what Kimai answers."""
	stopped = None
	attempts = []
	for target in _targets(names):
		if stopped:
			attempt = export_rules.unattempted(target, stopped)
		else:
			attempt = _settle_guarded(client, target)
			if export_rules.ends_round(attempt):
				stopped = attempt.code
		attempts.append(attempt)
	return tuple(attempts)


def entry_lock_key(timesheet: str) -> bytes:
	"""The site's key of the lock that one round holds on a Timesheet while it asks Kimai about its entry."""
	import frappe

	return frappe.cache.make_key(f"stempelwerk_export_mark|{timesheet}")


def _settle_guarded(client, target: export_rules.Target) -> export_rules.Attempt:
	"""One entry, with whatever no rule foresaw answered as a pending attempt instead of raised.

	The Timesheets of a round are committed before it starts, so an error here must not reach a caller that would
	take it for a failed run and roll back: the stored Timesheets stay, the flag of this entry stays set whether Kimai
	took the mark or not, and the next round asks Kimai what it shows. Nothing is rolled back here either: the only
	write of an entry is its flag, sent after Kimai answered. The traceback goes to the Error Log, which never sees
	the token."""
	import frappe

	try:
		return _settle_one(client, target)
	except Exception:
		frappe.log_error(title=ERROR_TITLE)
		return export_rules.failed(target, export_rules.UNEXPECTED)


def _settle_one(client, target: export_rules.Target) -> export_rules.Attempt:
	"""Ask Kimai about one entry under its cache lock, then write the flag. The lock is released only after the
	flag is committed, so the next round reads the flag this one wrote: `_current` reads it again once the lock is
	held."""
	import frappe

	from stempelwerk.kimai.client import KimaiError

	lock = frappe.cache.lock(entry_lock_key(target.timesheet), timeout=ENTRY_LOCK_SECONDS, blocking=False)
	try:
		acquired = lock.acquire()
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
		try:
			result = client.set_exported(target.entry_id, True)
		except KimaiError as error:
			attempt = export_rules.failed(target, error.code.value)
		else:
			attempt = export_rules.succeeded(target, changed=result.changed)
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


def _write_flag(attempt: export_rules.Attempt) -> export_rules.Attempt:
	"""Clear the flag of a settled entry and, when Kimai shows the mark, write when it was taken; then end the
	transaction. Answer the attempt as it stands after the write.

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
