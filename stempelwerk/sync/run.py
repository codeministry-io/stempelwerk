"""The run of the master data sync: it works off the notes the saves left (stempelwerk.sync.hooks) and sends each
noted record to Kimai, outside any save.

So far a run sends customers and activity types that Kimai does not know yet. A note of a project, a note that asks
to hide a record, and a record that has its mapping already are left as they are; their handling is not built
yet, and a note left alone costs nothing but its row.

For a record without a mapping the run first looks in Kimai for a record of the same name that no Kimai Mapping
names (rules.adoption) and takes that one over instead of creating a second one. Kimai has no call that creates a
record only when its name is free, and it cannot be rolled back with the site's database: a run that stops between
the create in Kimai and the mapping on the site leaves a record in Kimai that nothing here points at. The next run
finds it by its name and maps it. Only when Kimai has none of the name is one created; several free ones of the
name are left alone, since taking one would be a guess.

An Activity Type of ERPNext belongs to no project, so it becomes a global activity of Kimai, one without a project,
and only a global activity is taken over for it (`_candidates`): an activity of the same name that belongs to a
project serves that project alone.

The mapping is written by the mapping's own code (stempelwerk.mapping.site.write_synced), so the Timesheets that
wait for the customer are resolved the moment it exists. The note is deleted with it, in the same transaction, and
the run then commits: what Kimai holds is on the site before the next record is sent.

A failure of a record never raises out of a run. The record keeps its note, the outcome of the note carries the
code and the sentence of the reason, without the token (the client cuts it out of every text), and the run goes on
with the next note. It ends early when the next note would fail the same way: the list of Kimai cannot be read, a
token Kimai refuses, a Kimai that does not answer (rules.ends_run), or the time of its job is used up
(rules.deadline). Only what no rule foresaw goes to the Error Log, as a traceback, which holds no values. The one
exception a run lets pass is the timeout of the queue (stempelwerk.kimai.site.queue_timeout): swallowed, it would
let the job run on without a limit.

The run under its lock (`run_locked`) writes one record of the Kimai Sync Log per run that had something to do
(stempelwerk.sync.result.Result.worth_a_record): the time, the counters and the reason of each failed record. A run
the queue stops, and one that ends at an error of its own, write a failed record with what they did before, and the
lock is freed on every path.

One run at a time, under a lock of the sync's own in Frappe's Redis cache, taken without waiting and freed on every
path out of the run. It is not the lock of the fetch: the two write different things, the fetch Timesheets and the
sync Kimai Mappings, and a mapping written while a fetch runs is what happens whenever a person saves a mapping on
the page during a fetch, which the mapping code is built for (stempelwerk.mapping.site). Sharing the lock would make
a save wait for a fetch of minutes, or drop its run.

Frappe is imported inside the functions, so the package stays importable without a bench."""

import contextlib
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

from stempelwerk.kimai import fetch, site
from stempelwerk.kimai.client import KimaiError
from stempelwerk.mapping import site as mapping_site
from stempelwerk.sync import fields, rules
from stempelwerk.sync import result as sync_result
from stempelwerk.sync.result import (
	ADOPTED,
	CREATED,
	FAILED,
	JOB_TIMEOUT,
	LEFT,
	NOT_CONFIGURED,
	SKIPPED,
	TIME_BUDGET,
	UNEXPECTED,
	Outcome,
	Result,
)

# The method and the id of the queued job; Frappe prefixes the id with the site (create_job_id in
# frappe/utils/background_jobs.py at v16.61.0), so one id serves every site of a bench.
JOB_METHOD = "stempelwerk.sync.run.job"
JOB_ID = "stempelwerk_sync"
# The name of the lock, made a key of the site by Frappe's cache.
LOCK = "stempelwerk_sync_lock"
# How long the lock outlives a worker that died while holding it: longer than the timeout Frappe gives a job on the
# short and default queues (300 seconds), so a living run never loses it.
LOCK_SECONDS = 15 * 60
# The title of the Error Log of a failure.
ERROR_TITLE = "Stempelwerk master data sync"
# The flag of the request that says the run is queued for the commit of its transaction already.
QUEUED_FLAG = "stempelwerk_sync_queued"
_SAVEPOINT = "stempelwerk_sync_note"
_LOG_SAVEPOINT = "stempelwerk_sync_log"

# The field of each DocType of ERPNext that holds the name a person reads, which is the name Kimai gets. The name
# of the document itself may be a number of a naming series.
NAME_FIELDS = {"Customer": "customer_name", "Project": "project_name", "Activity Type": "activity_type"}

# The calls of the client that list and create the records of a kind in Kimai. A kind that is not here is not built
# yet.
CLIENT_CALLS = {
	rules.Kind.CUSTOMER: ("customers", "create_customer"),
	rules.Kind.ACTIVITY: ("activities", "create_activity"),
}

# Why a note was skipped, left or failed, beyond the codes of the client, of the rules and of the result
# (stempelwerk.sync.result).
SWITCHED_OFF = "switched_off"
RECORD_GONE = "record_gone"
RECORD_DISABLED = "record_disabled"
NOT_BUILT = "not_built"
AMBIGUOUS_NAME = "ambiguous_name"


@dataclass(slots=True)
class _State:
	"""What a run keeps between its notes: the client, the list of Kimai of each kind, read once and kept up with
	what the run itself creates, and the code and the sentence of what ended the run early."""

	client: object = None
	lists: dict = field(default_factory=dict)
	stopped: str | None = None
	stopped_text: str | None = None
	taken: set = field(default_factory=set)


class _NotConfigured(Exception):
	"""The settings hold no address or no token to build a client from."""


def clock() -> float:
	"""The clock the time of a run is read on: seconds that only move forward, whatever the wall clock does."""
	return time.monotonic()


def queue() -> None:
	"""Queue one run for after the commit of the transaction at hand, called by the save that wrote a note.

	Nothing is queued before the commit: a job that started earlier would not see the note, and a save that is
	rolled back has none. One transaction queues once, however many records it saves (QUEUED_FLAG, which the
	commit and the rollback take back). The queue itself holds the job once: a run that is queued or started
	already is not queued again (`deduplicate` of frappe.enqueue, frappe/utils/background_jobs.py:119-129 at
	v16.61.0). A run takes the notes that arrive while it works (`run`), so the save behind a started run is
	served by it, unless it arrives in the last moment of that run; such a note waits for the next run."""
	import frappe

	if frappe.flags.get(QUEUED_FLAG):
		return
	frappe.flags[QUEUED_FLAG] = True
	frappe.db.after_commit.add(_enqueue)
	frappe.db.after_rollback.add(_forget)


def _forget() -> None:
	import frappe

	frappe.flags.pop(QUEUED_FLAG, None)


def _enqueue() -> None:
	"""After the commit: hand the job to the queue. The save is committed by now, so a queue that cannot be
	reached must not fail it; the note stays and the reason goes to the Error Log."""
	import frappe

	_forget()
	try:
		frappe.enqueue(JOB_METHOD, queue="short", job_id=JOB_ID, deduplicate=True)
	except site.queue_timeout():
		raise
	except Exception:
		frappe.log_error(title=ERROR_TITLE)


def job() -> None:
	"""The queued job: one run under the lock."""
	run_locked()


def lock_key() -> bytes:
	"""The site's key of the lock in Frappe's cache."""
	import frappe

	return frappe.cache.make_key(LOCK)


def run_locked() -> Result | None:
	"""One run under the lock of the sync, with its record in the Kimai Sync Log, or None when another run holds
	the lock: that run takes the notes this one was queued for, and writes its own record. The lock is freed on
	every path out of the run, the timeout of the queue among them; a run commits what it wrote note by note, so
	nothing of it is open when the lock goes.

	A run the queue stops (site.queue_timeout) and a run that ends at an error of its own leave a failed record
	with what the run did before (`_broken`), and the exception goes on to the runner of the job, which reports the
	job as failed and, for the error, writes the Error Log."""
	import frappe

	lock = frappe.cache.lock(lock_key(), timeout=LOCK_SECONDS, blocking=False)
	if not lock.acquire():
		return None
	started = datetime.now(UTC)
	outcomes: list[Outcome] = []
	try:
		result = run(outcomes)
		_store(result)
		return result
	except site.queue_timeout():
		_broken(started, outcomes, JOB_TIMEOUT)
		raise
	except Exception:
		# Where the error came up is not known, so whatever the run wrote and did not commit is taken back.
		frappe.db.rollback()
		_broken(started, outcomes, UNEXPECTED)
		raise
	finally:
		_release(lock)


def _store(result: Result) -> None:
	"""Write the record of a run that had something to do, and make it durable. A record that cannot be written
	takes nothing of the run back: what the run did is committed note by note, and the reason goes to the Error
	Log. In a test nothing commits."""
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_sync_log import kimai_sync_log

	if not result.worth_a_record:
		return
	frappe.db.savepoint(_LOG_SAVEPOINT)
	try:
		kimai_sync_log.store(result)
	except site.queue_timeout():
		frappe.db.rollback(save_point=_LOG_SAVEPOINT)
		raise
	except Exception:
		frappe.db.rollback(save_point=_LOG_SAVEPOINT)
		frappe.clear_messages()
		frappe.log_error(title=ERROR_TITLE)
		return
	frappe.db.release_savepoint(_LOG_SAVEPOINT)
	_commit()


def _broken(started: datetime, outcomes: list[Outcome], code: str) -> None:
	"""The end of a run that did not end by itself: the queue stopped it because it ran longer than its job may,
	or an error came up outside the work on a note. What the note at hand wrote is rolled back by then
	(`_work_guarded`, `run_locked`); here a failed record is written with the outcomes of the notes before it and
	committed on its own, as the runner of the job rolls back after the exception. The record is written before the
	lock is freed (`run_locked`); one that cannot be written is left to the Error Log."""
	import frappe
	from frappe import _

	try:
		_store(
			Result(
				outcomes=tuple(outcomes),
				stopped=code,
				stopped_text=sync_result.run_text(code, _),
				started=started,
				finished=datetime.now(UTC),
			)
		)
	except Exception:
		frappe.log_error(title=ERROR_TITLE)


def _release(lock) -> None:
	# A lock that expired already refuses the release, and so it is free either way. Its error class belongs to the
	# Redis client under Frappe's cache, which the app does not import (test_boundary), hence the broad suppress.
	with contextlib.suppress(Exception):
		lock.release()


def run(outcomes: list[Outcome] | None = None) -> Result:
	"""Work the notes off, customers first, and answer what became of each; never raises for what Kimai, the
	settings or ERPNext refuse about a record. `outcomes` is the list the run fills note by note, for a caller that
	wants what was done before a run that raises.

	The time of a run is a share of the timeout of its job (rules.deadline, with the timeout the fetch reads for
	the same queues, fetch.job_timeout): the clock is read before every note, and a note whose turn came in time is
	finished. When the notes are done the run looks once more, for the ones saved meanwhile, until it finds no new
	one; a note is taken once per run, so one that fails cannot keep the run going."""
	from frappe import _

	started = datetime.now(UTC)
	state = _State()
	until = rules.deadline(clock(), fetch.job_timeout())
	outcomes = [] if outcomes is None else outcomes
	while state.stopped is None:
		notes = [note for note in _notes() if note.name not in state.taken]
		if not notes:
			break
		for note in notes:
			if rules.out_of_time(clock(), until):
				state.stopped = TIME_BUDGET
				state.stopped_text = sync_result.run_text(TIME_BUDGET, _)
				break
			state.taken.add(note.name)
			outcomes.append(_work_guarded(state, note))
			if state.stopped is not None:
				break
	return Result(
		outcomes=tuple(outcomes),
		stopped=state.stopped,
		stopped_text=state.stopped_text,
		started=started,
		finished=datetime.now(UTC),
	)


def _notes() -> list:
	"""The notes of the site in the order of the rules. A note whose kind is none of the three stops the
	ordering; no code of the app writes one."""
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import DOCTYPE

	notes = frappe.get_all(DOCTYPE, fields=["name", "kind", "record", "action", "state"])
	return rules.in_order(notes, kind=lambda note: note.kind, record=lambda note: note.record)


def _work_guarded(state: _State, note) -> Outcome:
	"""One note inside a savepoint of its own: what the site wrote for a note that fails is taken back, and the
	notes before it keep what they wrote. An error no rule foresaw goes to the Error Log and leaves the note."""
	import frappe
	from frappe import _

	frappe.db.savepoint(_SAVEPOINT)
	try:
		outcome = _work(state, note)
	except site.queue_timeout():
		# The job's time is up: what this note wrote is taken back, the run ends here, and `run_locked` writes
		# the record of the run and frees the lock.
		frappe.db.rollback(save_point=_SAVEPOINT)
		raise
	except Exception:
		frappe.db.rollback(save_point=_SAVEPOINT)
		# A refused save leaves its messages behind; they belong to no request of a person.
		frappe.clear_messages()
		frappe.log_error(title=ERROR_TITLE)
		return Outcome(note.kind, note.record, FAILED, UNEXPECTED, sync_result.record_text(UNEXPECTED, _))
	frappe.db.release_savepoint(_SAVEPOINT)
	_commit()
	return outcome


def _commit() -> None:
	"""End the transaction of a note. Kimai cannot be rolled back, so the mapping of a record Kimai holds is made
	durable before the next record is sent. In a test nothing commits."""
	import frappe

	if not frappe.in_test:
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- see the docstring


def _work(state: _State, note) -> Outcome:
	import frappe
	from frappe import _

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import UPSERT

	def outcome(result: str, code: str | None = None) -> Outcome:
		return Outcome(note.kind, note.record, result, code)

	def failed(code: str, text: str | None = None) -> Outcome:
		"""The record was not sent: the code of the reason and its sentence, the one of the rules unless the
		caller has the one of Kimai."""
		return Outcome(note.kind, note.record, FAILED, code, text or sync_result.record_text(code, _))

	if note.kind not in CLIENT_CALLS or note.action != UPSERT:
		# Projects and hiding a record are not built yet.
		return outcome(LEFT, NOT_BUILT)
	doctype = rules.doctype_of(note.kind)
	values = frappe.db.get_value(
		doctype, note.record, [NAME_FIELDS[doctype], "disabled", fields.FIELD], as_dict=True
	)
	if not values:
		# Deleted since the note was written, and never sent: there is nothing to create.
		_forget_note(note)
		return outcome(SKIPPED, RECORD_GONE)
	# Asked again here, as the save asked: the mode of the kind and the release of the record may both have changed
	# since the note was written. The note stays, as the record is still not in Kimai; nothing is sent for it while
	# the settings do not let it through.
	if not site.syncs(doctype, values[fields.FIELD]):
		return outcome(SKIPPED, SWITCHED_OFF)
	if _mapped_to(note.kind, note.record):
		# Bringing a record up to date that Kimai holds already is not built yet.
		return outcome(LEFT, NOT_BUILT)
	if not rules.visible(note.kind, disabled=values.disabled):
		# A disabled record that Kimai never held is not created there only to be hidden, and a Kimai Mapping
		# refuses a disabled target. Enabling it is a save, which notes it again.
		_forget_note(note)
		return outcome(SKIPPED, RECORD_DISABLED)
	try:
		payload = rules.payload(note.kind, values[NAME_FIELDS[doctype]], visible=True)
	except rules.SyncRuleError as error:
		return failed(error.code)

	try:
		records = _listed(state, note.kind)
		found = rules.adoption(
			payload.name,
			[(record.id, record.name) for record in _candidates(note.kind, records)],
			mapped=_mapped_ids(note.kind),
		)
		if found.ambiguous:
			return failed(AMBIGUOUS_NAME)
		if found.kimai_id is None:
			created = getattr(state.client, CLIENT_CALLS[note.kind][1])(**payload.values())
			records.append(created)
			kimai_id, kimai_name, result = created.id, created.name, CREATED
		else:
			# The name as Kimai holds it, which may carry spaces around it that the comparison cut off.
			kimai_name = next(record.name for record in records if record.id == found.kimai_id)
			kimai_id, result = found.kimai_id, ADOPTED
	except KimaiError as error:
		code = error.code.value
		# The sentence of the code with the permission of the refused call; the client keeps the token out of it.
		text = site.describe(error)
		if note.kind not in state.lists or rules.ends_run(code):
			# Without the list no record of the kind can be sent in this run, and a failure of this kind meets the
			# next note as well.
			state.stopped, state.stopped_text = code, text
		return failed(code, text)
	except _NotConfigured:
		state.stopped = NOT_CONFIGURED
		state.stopped_text = sync_result.run_text(NOT_CONFIGURED, _)
		return failed(NOT_CONFIGURED, state.stopped_text)
	mapping_site.write_synced(note.kind, kimai_id, kimai_name, note.record)
	_forget_note(note)
	return outcome(result)


def _candidates(kind: str, records: list) -> list:
	"""The records of Kimai a record of ERPNext of this kind may take over. For an Activity Type only the global
	activities, those without a project: the client asks for them alone (KimaiClient.activities), and a row of a
	project that an answer holds all the same is passed over here."""
	if kind == rules.Kind.ACTIVITY:
		return [record for record in records if record.project is None]
	return records


def _listed(state: _State, kind: str) -> list:
	"""The records of a kind in Kimai, read once per run with the client built on the way."""
	import frappe

	if state.client is None:
		try:
			state.client = site.client()
		except frappe.ValidationError:
			frappe.clear_messages()
			raise _NotConfigured from None
	if kind not in state.lists:
		state.lists[kind] = list(getattr(state.client, CLIENT_CALLS[kind][0])())
	return state.lists[kind]


def _mapped_to(kind: str, record: str) -> bool:
	import frappe

	return bool(frappe.db.exists(mapping_site.DOCTYPE, {"kind": kind, "target": record}))


def _mapped_ids(kind: str) -> set[int]:
	"""The Kimai ids every Kimai Mapping of the kind names, read anew for each note: a mapping this run wrote, or
	one a person saved meanwhile, takes its record of Kimai out of the ones to take over."""
	import frappe

	return set(frappe.get_all(mapping_site.DOCTYPE, filters={"kind": kind}, pluck="kimai_id"))


def _forget_note(note) -> None:
	"""Delete a note for good. No copy is kept as a Deleted Document: a note is the app's own bookkeeping, and a
	copy per synced record would only pile up."""
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import DOCTYPE

	frappe.delete_doc(DOCTYPE, note.name, ignore_permissions=True, force=True, delete_permanently=True)
