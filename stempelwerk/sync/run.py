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

A failure never raises out of a run. The record keeps its note, the reason goes to the Error Log without the token
(the client cuts it out of every text, and a traceback holds no values), and the run goes on with the next note. It
ends early when the next note would fail the same way: the list of Kimai cannot be read, a token Kimai refuses, a
Kimai that does not answer (rules.ends_run), or the time of its job is used up (rules.deadline). The one exception
it lets pass is the timeout of the queue (stempelwerk.kimai.site.queue_timeout): swallowed, it would let the job run
on without a limit.

One run at a time, under a lock of the sync's own in Frappe's Redis cache, taken without waiting and freed on every
path out of the run. It is not the lock of the fetch: the two write different things, the fetch Timesheets and the
sync Kimai Mappings, and a mapping written while a fetch runs is what happens whenever a person saves a mapping on
the page during a fetch, which the mapping code is built for (stempelwerk.mapping.site). Sharing the lock would make
a save wait for a fetch of minutes, or drop its run.

Frappe is imported inside the functions, so the package stays importable without a bench."""

import contextlib
import time
from dataclasses import dataclass, field

from stempelwerk.kimai import fetch, site
from stempelwerk.kimai.client import KimaiError
from stempelwerk.mapping import site as mapping_site
from stempelwerk.sync import fields, rules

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

# The field of each DocType of ERPNext that holds the name a person reads, which is the name Kimai gets. The name
# of the document itself may be a number of a naming series.
NAME_FIELDS = {"Customer": "customer_name", "Project": "project_name", "Activity Type": "activity_type"}

# The calls of the client that list and create the records of a kind in Kimai. A kind that is not here is not built
# yet.
CLIENT_CALLS = {
	rules.Kind.CUSTOMER: ("customers", "create_customer"),
	rules.Kind.ACTIVITY: ("activities", "create_activity"),
}

# What became of a note in a run.
CREATED = "created"
ADOPTED = "adopted"
SKIPPED = "skipped"
LEFT = "left"
FAILED = "failed"

# Why a note was skipped, left or failed, beyond the codes of the client and of the rules.
SWITCHED_OFF = "switched_off"
RECORD_GONE = "record_gone"
RECORD_DISABLED = "record_disabled"
NOT_BUILT = "not_built"
AMBIGUOUS_NAME = "ambiguous_name"
UNEXPECTED = "unexpected_error"
NOT_CONFIGURED = "not_configured"
TIME_BUDGET = "time_budget"


@dataclass(frozen=True, slots=True)
class Outcome:
	"""What a run did with one note: the kind and the record it names, what became of it, and the code of the
	reason when it was not sent."""

	kind: str
	record: str
	result: str
	code: str | None = None


@dataclass(frozen=True, slots=True)
class Result:
	"""What one run did: every note it took, in the order it took them, and the code that ended it early, if one
	did. The notes a run did not get to are not listed; they wait."""

	outcomes: tuple[Outcome, ...] = ()
	stopped: str | None = None

	def _count(self, result: str) -> int:
		return sum(1 for outcome in self.outcomes if outcome.result == result)

	@property
	def created(self) -> int:
		return self._count(CREATED)

	@property
	def adopted(self) -> int:
		return self._count(ADOPTED)

	@property
	def failed(self) -> int:
		return self._count(FAILED)


@dataclass(slots=True)
class _State:
	"""What a run keeps between its notes: the client, and the list of Kimai of each kind, read once and kept up
	with what the run itself creates."""

	client: object = None
	lists: dict = field(default_factory=dict)
	stopped: str | None = None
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
	"""One run under the lock of the sync, or None when another run holds it: that run takes the notes this one
	was queued for. The lock is freed on every path out of the run, the timeout of the queue among them; a run
	commits what it wrote note by note, so nothing of it is open when the lock goes."""
	import frappe

	lock = frappe.cache.lock(lock_key(), timeout=LOCK_SECONDS, blocking=False)
	if not lock.acquire():
		return None
	try:
		return run()
	finally:
		_release(lock)


def _release(lock) -> None:
	# A lock that expired already refuses the release, and so it is free either way. Its error class belongs to the
	# Redis client under Frappe's cache, which the app does not import (test_boundary), hence the broad suppress.
	with contextlib.suppress(Exception):
		lock.release()


def run() -> Result:
	"""Work the notes off, customers first, and answer what became of each; never raises for what Kimai, the
	settings or ERPNext refuse.

	The time of a run is a share of the timeout of its job (rules.deadline, with the timeout the fetch reads for
	the same queues, fetch.job_timeout): the clock is read before every note, and a note whose turn came in time is
	finished. When the notes are done the run looks once more, for the ones saved meanwhile, until it finds no new
	one; a note is taken once per run, so one that fails cannot keep the run going."""
	state = _State()
	until = rules.deadline(clock(), fetch.job_timeout())
	outcomes: list[Outcome] = []
	while state.stopped is None:
		notes = [note for note in _notes() if note.name not in state.taken]
		if not notes:
			break
		for note in notes:
			if rules.out_of_time(clock(), until):
				state.stopped = TIME_BUDGET
				break
			state.taken.add(note.name)
			outcomes.append(_work_guarded(state, note))
			if state.stopped is not None:
				break
	return Result(outcomes=tuple(outcomes), stopped=state.stopped)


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

	frappe.db.savepoint(_SAVEPOINT)
	try:
		outcome = _work(state, note)
	except site.queue_timeout():
		# The job's time is up: the run ends here, and `run_locked` frees the lock.
		raise
	except Exception:
		frappe.db.rollback(save_point=_SAVEPOINT)
		# A refused save leaves its messages behind; they belong to no request of a person.
		frappe.clear_messages()
		frappe.log_error(title=ERROR_TITLE)
		return Outcome(note.kind, note.record, FAILED, UNEXPECTED)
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

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import UPSERT

	def outcome(result: str, code: str | None = None) -> Outcome:
		return Outcome(note.kind, note.record, result, code)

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
		_log(note, error.code)
		return outcome(FAILED, error.code)

	try:
		records = _listed(state, note.kind)
		found = rules.adoption(
			payload.name,
			[(record.id, record.name) for record in _candidates(note.kind, records)],
			mapped=_mapped_ids(note.kind),
		)
		if found.ambiguous:
			_log(note, AMBIGUOUS_NAME)
			return outcome(FAILED, AMBIGUOUS_NAME)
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
		_log(note, code, error)
		if note.kind not in state.lists or rules.ends_run(code):
			# Without the list no record of the kind can be sent in this run, and a failure of this kind meets the
			# next note as well.
			state.stopped = code
		return outcome(FAILED, code)
	except _NotConfigured:
		state.stopped = NOT_CONFIGURED
		return outcome(FAILED, NOT_CONFIGURED)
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
			frappe.log_error(title=ERROR_TITLE)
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


def _log(note, code: str, error: KimaiError | None = None) -> None:
	"""The reason a record was not sent, in the Error Log: the kind, the record, the code, and for an answer of
	Kimai its status, the sentence of the code and the detail, which the client keeps free of the token."""
	import frappe

	lines = [f"{note.kind} {note.record}: {code}"]
	if error is not None:
		lines += [f"status: {error.status}", error.message, error.detail]
	frappe.log_error(title=ERROR_TITLE, message="\n".join(line for line in lines if line))
