"""The run of the master data sync: it works off the notes the saves left (stempelwerk.sync.hooks) and sends each
noted record to Kimai, outside any save.

A run sends the customers, projects and activity types that Kimai does not know yet, and brings a record that has
its mapping up to date there (`_update`). A note that asks to hide a record of Kimai, left by the delete of a
mapped record in ERPNext (stempelwerk.sync.hooks.on_trash), is worked off by a PATCH that names `visible` alone
(`_hide`): the name the record has in Kimai stays, and nothing is ever deleted there. The notes of a kind that ask
to send a record come before those that ask to hide one, so a record made anew under the name of a deleted one
takes the record of Kimai over before its hiding is looked at, and a record of Kimai that a mapping names again
is not hidden.

What a run may do in Kimai is switched per action in the connection (settings_rules.SYNC_ACTIONS, asked through
site.sync_action): a create is a POST, an update is a PATCH that names the name of a record and for a project its
customer, a hide is a PATCH that names `visible`, in either direction. An action that is off sends no call of its
kind. Taking over a record Kimai holds already sends nothing and goes on with create off. A change of a mapped
record that would carry both a name and a visibility sends only the part whose action is on (rules.parts,
`_change`). What an action that is off keeps from Kimai stays noted as refused with the code of the action, so it
is reported once and sent by the first run after the switch is on.

A run works for the connection of one company: its notes, its mappings, its switches, its client. Only a record that
was released for that company goes there (site.released), and nothing is derived from another record or another
connection. A record that was sent before and whose release is taken away is hidden in Kimai and keeps its mapping,
and is shown again when it is released again (rules.shown), unless another connection to the same Kimai still needs it
(`_held_elsewhere`). With the kind off nothing is sent. A record the sync never sent, one mapped by hand among them, is
left alone while it is not released.

Whether Kimai shows a mapped record goes before a refusal of the rest: a record out of use whose name does not
fit, or a project whose customer is gone or cannot go to Kimai, is hidden first and refused then
(`_visibility_first`), so that nothing stays bookable in Kimai for a reason that has nothing to do with it.

A record with a mapping is changed, never created: the name, whether Kimai shows it and, for a project, its
customer go as one PATCH to the record of Kimai its mapping names. Kimai shows a record while it is in use in
ERPNext (rules.visible): a disabled customer or activity type and an inactive, completed or cancelled project are
hidden by the same PATCH, and shown again once they are in use again; the run counts the change that hid a record
as hidden and every other one as updated. Hiding a customer leaves its projects as they are: Kimai asks for no
order and stops listing them by itself (docs/kimai.md). One rule holds for all three kinds about a record that is
out of use before Kimai ever held it: it is not created there only to be hidden, and its note is taken away; taking
it into use is a save, which notes it again. Nothing is sent while what Kimai should hold is
what it holds already: the mapping keeps a fingerprint of the values Kimai answered last (`sent_fingerprint` of the
Kimai Mapping, which outlives the note), and a save that changed none of the three leaves the run with nothing to
do. A record of Kimai that is taken over while Kimai hides it is shown at once (`_send`, `_show`). The name on the mapping follows the name Kimai answers. A mapped record that Kimai no longer has, a 404 the
list of Kimai confirms (`_gone`), is refused with a code of its own and nothing is created in its place; a record
that several records of Kimai are mapped to changes none of them, since choosing one would be a guess. A mapping a
person made by hand has no fingerprint, so the first save of its record brings Kimai to the values of ERPNext.

For a record without a mapping the run first looks in Kimai for a record of the same name that no Kimai Mapping
names (rules.adoption) and takes that one over instead of creating a second one. Kimai has no call that creates a
record only when its name is free, and it cannot be rolled back with the site's database: a run that stops between
the create in Kimai and the mapping on the site leaves a record in Kimai that nothing here points at. The next run
finds it by its name and maps it. Only when Kimai has none of the name is one created; several free ones of the
name are left alone, since taking one would be a guess.

An Activity Type of ERPNext belongs to no project, so it becomes a global activity of Kimai, one without a project,
and only a global activity is taken over for it (`_candidates`): an activity of the same name that belongs to a
project serves that project alone.

A project of Kimai belongs to a customer, so a project is sent under the Kimai customer of its customer and takes
over only a project of that customer. A customer that was not released for the connection is not taken along: the
project waits, says so once, and goes with the run that finds its customer in Kimai. A released customer Kimai does not
hold yet is sent first, in the same step (`_customer_in_kimai`). A project without a customer is not sent either. Kimai takes a new project, and
one that moves, only under a customer it shows, so a customer in use that the mapping says Kimai hides is shown
before its project is sent (`_show_customer`); a project that would be created under a customer left hidden is
refused with a code of its own before Kimai is asked, and the run that finds the customer shown sends it.

The period, the hours and the numbers of a project go in a step and a request of their own (`_fields`), for the groups
the connection has switched on, once the name, the customer and the visibility are settled and committed. So neither a
field Kimai does not take nor an outage in between holds the project itself up, and the fingerprint of the record stays
what it was. Which value goes, and which cannot, is decided by stempelwerk.sync.project_fields. The mapping keeps a
second fingerprint of what was sent (`sent_fields_fingerprint`).

What keeps a record from Kimai is one of two things, and a note says which (`state`). An outage says nothing about
the record: Kimai does not answer, answers with an error of its own, or the token lacks a permission. The note
stays pending with the code of the reason, and every run tries again; the scheduler starts one in the cadence of
the fetch (`scheduled`), so what failed is caught up without a save. A refusal is about the record or about what it
depends on: a name the app's own rule turns down (rules.name_problem), a record Kimai answers with 400 and the
errors of its form (ErrorCode.RECORD_REFUSED), a project without a customer or with one that cannot go to Kimai,
several records of Kimai with the name. The note is set to refused with the code and a fingerprint of what was
refused (`_refuse`). Every run looks at a refused note again and goes the same way with it, up to the point where
it was refused: where it meets the same refusal with the same fingerprint it says nothing and writes nothing, so
the log names a refusal once; where the way is free, because the record, another record, a mapping or the connection
changed, the record is sent. Looking again costs reads of the site and, for a name with several namesakes, the
list of Kimai. A record Kimai itself refused is the one case where looking again would send: there the
fingerprint of the values to send (rules.fingerprint) is held against the note before anything is sent, and the
same values are not sent a second time; for a project it holds what the mapping of its customer says as well
(`_refused_by_kimai`). A customer that went ahead of a project without a note of its own gets
one when it is refused, for the same reason.

The mapping is written by the mapping's own code (stempelwerk.mapping.site.write_synced), so the Timesheets that
wait for the customer are resolved the moment it exists. The note is deleted with it, in the same transaction, and
the run then commits: what Kimai holds is on the site before the next record is sent. A note whose record was saved
again while the run worked on it is not deleted (`_forget_note`): it stands for a change Kimai has not seen.

No record is created twice: there is one note per kind and record (the name of a Kimai Sync Item), one run at a
time (the lock below), a record that has a mapping is never created (`_work`), and one that has none takes
over the record of its name before anything is created.

A failure of a record never raises out of a run. The record keeps its note, the outcome of the note carries the
code and the sentence of the reason, without the token (the client cuts it out of every text), and the run goes on
with the next note. It ends early when the next note would fail the same way: the list of Kimai cannot be read, a
token Kimai refuses, a Kimai that does not answer (rules.ends_run), or the time of its job is used up
(rules.deadline). A call that Kimai refused for a missing permission three notes in a row does not end the run: that
call is sent no more in this run, and a note that would need it is left for the next one, while every other call,
of the same kind as well, whose permission may exist, is still sent (rules.refusals_in_a_row, `_left`). The sentence of a missing permission names
the permission of the refused call (stempelwerk.kimai.messages.permission_text), on the record and on the run.
Only what no rule foresaw goes to the Error Log, as a traceback with the API token cut out of it (`_log_error`). The
one exception a run lets pass is the timeout of the queue (stempelwerk.kimai.site.queue_timeout): swallowed, it
would let the job run on without a limit. Every handler that catches `Exception` on the way of a run, the one of
the mapping it writes among them (stempelwerk.mapping.site.apply_mapping), lets it pass first
(stempelwerk/tests/test_sync_timeout_passes.py).

The run under its lock (`run_locked`) writes one record of the Kimai Sync Log per run that had something to do
(stempelwerk.sync.result.Result.worth_a_record): the time, the counters and the reason of each failed record. A run
the queue stops, and one that ends at an error of its own, write a failed record with what they did before, and the
lock is freed on every path.

One run per instance at a time, under a lock of the sync's own in Frappe's Redis cache, taken without waiting and freed on every
path out of the run. It is not the lock of the fetch: the two write different things, the fetch Timesheets and the
sync Kimai Mappings, and a mapping written while a fetch runs is what happens whenever a person saves a mapping on
the page during a fetch, which the mapping code is built for (stempelwerk.mapping.site). Sharing the lock would make
a save wait for a fetch of minutes, or drop its run.

Frappe is imported inside the functions, so the package stays importable without a bench."""

import dataclasses
import functools
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from stempelwerk import settings_rules
from stempelwerk.api_contract import SyncQueued
from stempelwerk.keys import KIMAI
from stempelwerk.kimai import fetch, site
from stempelwerk.kimai.client import MASK, Call, ErrorCode, KimaiError
from stempelwerk.mapping import site as mapping_site
from stempelwerk.sync import hooks as sync_hooks
from stempelwerk.sync import project_fields, project_sources, rules
from stempelwerk.sync import result as sync_result
from stempelwerk.sync.result import (
	ADOPTED,
	CREATED,
	FAILED,
	HIDDEN,
	JOB_TIMEOUT,
	MIGRATION_PENDING,
	NOT_CONFIGURED,
	SKIPPED,
	TIME_BUDGET,
	UNEXPECTED,
	UPDATED,
	Outcome,
	Result,
)

# The method and the id of the queued job; Frappe prefixes the id with the site (create_job_id in
# frappe/utils/background_jobs.py at v16.61.0), so one id serves every site of a bench.
JOB_METHOD = "stempelwerk.sync.run.job"
JOB_ID = "stempelwerk_sync"
# The name of the lock, made a key of the site by Frappe's cache.
LOCK = "stempelwerk_sync_lock"
# The queues a job of the sync runs in: `short` for the run a save or "Sync now" queues, `default` for the cron
# entry (`scheduled`), and the timeout Frappe gives a job of either unless the site names another.
JOB_QUEUES = ("short", "default")
# How many records one scheduled run notes at most because Kimai shows them and should not, the other way round, or
# because a project has other fields than were sent (`note_drift`); the rest is found by the next one.
DRIFT_NOTES = 100
# The title of the Error Log of a failure.
ERROR_TITLE = "Stempelwerk master data sync"
# What stands in the Error Log in place of a traceback the token could not be cut out of, and the text of the
# error a job ends with in place of one whose traceback holds the token. Neither is shown in the desk as a message.
WITHHELD_TRACEBACK = "The traceback of this error was withheld: the API token could not be read, so it could not be cut out of it."
WITHHELD_ERROR = (
	"The master data sync ended at an unexpected error. The error was withheld, because its traceback held the "
	"API token; the Error Log has the traceback without it."
)
# The flag of the request that says the run is queued for the commit of its transaction already.
QUEUED_FLAG = "stempelwerk_sync_queued"
# What a run reads of a note.
NOTE_FIELDS = [
	"name",
	"kind",
	"record",
	"kimai_id",
	"action",
	"state",
	"changes",
	"error_code",
	"sent_fingerprint",
]
_SAVEPOINT = "stempelwerk_sync_note"
_LOG_SAVEPOINT = "stempelwerk_sync_log"

# The field of each DocType of ERPNext that holds the name a person reads, which is the name Kimai gets. The name
# of the document itself may be a number of a naming series.
NAME_FIELDS = {"Customer": "customer_name", "Project": "project_name", "Activity Type": "activity_type"}

# The fields of a record of ERPNext that say whether it is in use, by its DocType (rules.visible).
USE_FIELDS = {"Customer": ("disabled",), "Project": ("status", "is_active"), "Activity Type": ("disabled",)}

# The calls of the client that list, create, change and show or hide the records of a kind in Kimai.
CLIENT_CALLS = {
	rules.Kind.CUSTOMER: (
		"customers",
		"create_customer",
		"update_customer",
		"set_customer_visible",
		"rename_customer",
	),
	rules.Kind.PROJECT: (
		"projects",
		"create_project",
		"update_project",
		"set_project_visible",
		"rename_project",
	),
	rules.Kind.ACTIVITY: (
		"activities",
		"create_activity",
		"update_activity",
		"set_activity_visible",
		"rename_activity",
	),
}

# The call Kimai names a missing permission by (KimaiError.call) for the create of a record of each kind and for
# every change of one: the whole record, its name or `visible` alone all ask for the same permission of Kimai.
PERMISSION_CALLS = {
	rules.Kind.CUSTOMER: (Call.CREATE_CUSTOMER, Call.UPDATE_CUSTOMER),
	rules.Kind.PROJECT: (Call.CREATE_PROJECT, Call.UPDATE_PROJECT),
	rules.Kind.ACTIVITY: (Call.CREATE_ACTIVITY, Call.UPDATE_ACTIVITY),
}

# Why a note was skipped, left or failed, beyond the codes of the client, of the rules and of the result
# (stempelwerk.sync.result).
SWITCHED_OFF = "switched_off"
RECORD_GONE = "record_gone"
RECORD_DISABLED = "record_disabled"
# A record of Kimai that was noted to be hidden and that a mapping names again by now.
MAPPED_AGAIN = "mapped_again"
AMBIGUOUS_NAME = "ambiguous_name"
# Why a project was not sent: it has no customer, or its customer is not in Kimai and cannot be sent there, because
# the connection sends no customers, because it is disabled, or because sending it failed, or several customers of
# Kimai are mapped to its customer.
PROJECT_WITHOUT_CUSTOMER = "project_without_customer"
CUSTOMER_SWITCHED_OFF = "customer_switched_off"
CUSTOMER_DISABLED = "customer_disabled"
CUSTOMER_NOT_SYNCED = "customer_not_synced"
# A project that would be created under a customer the mapping says Kimai hides, which Kimai would refuse.
CUSTOMER_HIDDEN = "customer_hidden"
# What a project waits for when its customer is not released for this connection.
CUSTOMER_NOT_RELEASED = "customer_not_released"
# Why the note of a record is taken away that is not released any more and was never sent.
NOT_RELEASED = "not_released"
CUSTOMER_AMBIGUOUS = "customer_ambiguous"
# A customer that another connection named, or may be naming, while this one took it over (`_claim_customer`).
CUSTOMER_CONTESTED = "customer_contested"
# The customer of a project is mapped here and stands in the list of another connection to the same Kimai.
CUSTOMER_ELSEWHERE = "customer_elsewhere"
# A record with a mapping whose values are what Kimai holds already: nothing is sent and nothing is reported.
UNCHANGED = "unchanged"
# The fields of a project Kimai holds already are to change, and "Change in Kimai" is off.
FIELDS_SWITCHED_OFF = "project_fields_switched_off"
# Fields of a project that Kimai answered with 400 although no rule of the app held them back, and fields that Kimai
# took and answered with another value.
FIELD_REFUSED = "project_field_refused"
FIELD_NOT_STORED = "project_field_not_stored"
# What a note says of a project that is in Kimai but for some of its fields.
_FIELD_CODES = (
	project_fields.END_BEFORE_START,
	project_fields.HOURS_OUT_OF_RANGE,
	project_fields.NUMBER_TOO_LONG,
	project_fields.NUMBER_CHARACTERS,
	project_fields.ORDER_NUMBER_TOO_LONG,
	project_fields.ORDER_OF_OTHER_COMPANY,
	*project_fields.KIMAI_DECIDES,
	FIELD_REFUSED,
	FIELD_NOT_STORED,
)
# The record of Kimai a mapping names is gone there, and several records of Kimai are mapped to one of ERPNext.
KIMAI_RECORD_GONE = "kimai_record_gone"
MAPPED_AMBIGUOUS = "mapped_ambiguous"
# A refused note that a run looked at again and found as it was: nothing is sent and nothing is reported.
REFUSED_UNCHANGED = "refused_unchanged"
# Kimai answered the record with 400 and the errors of its form.
RECORD_REFUSED = ErrorCode.RECORD_REFUSED.value


@dataclass(slots=True)
class _State:
	"""What a run keeps between its notes: the company whose connection it works for, the client, the list of Kimai of each kind, read once and kept up with
	what the run itself creates, and the code and the sentence of what ended the run early."""

	company: str
	client: object = None
	lists: dict = field(default_factory=dict)
	stopped: str | None = None
	stopped_text: str | None = None
	taken: set = field(default_factory=set)
	# The outcomes of the customers that the note at hand sent ahead of its project, and the customers this run
	# could not send, which no project of the run tries again.
	along: list = field(default_factory=list)
	# How many of `along` are durable already, whatever becomes of the note at hand (`_keep`).
	kept: int = 0
	# Whether the note at hand took the lock on the connections to a shared Kimai (`_claim_customer`).
	claimed: bool = False
	failed_customers: set = field(default_factory=set)
	# How many notes in a row Kimai refused each call for a missing permission (rules.refusals_in_a_row), by the
	# kind and the call; the calls it refused for the note at hand (`_describe`); and the calls, by the kind as
	# well, that a run sends no more for the rest of its time, because Kimai refused them too often (`_left`).
	refusals: dict = field(default_factory=dict)
	denied: list = field(default_factory=list)
	left: set = field(default_factory=set)
	# Whether the projects of Kimai were read a second time for one that is not among them (`_project_in_kimai`).
	projects_read_again: bool = False
	# The project of Kimai whose name, customer and visibility the note at hand settled and whose fields are next.
	fields: int | None = None


@dataclass(frozen=True, slots=True)
class _Unsent:
	"""Why the customer of a project is not in Kimai and could not be sent there: the code of the reason, whether
	it is a refusal, which waits for a change, or an outage, which the next run tries again, and what the refusal
	was about."""

	code: str
	refusal: bool = False
	facts: dict = field(default_factory=dict)


class Withheld(RuntimeError):
	"""The error a job of the sync ends with in place of one whose traceback holds the API token."""


class _NotConfigured(Exception):
	"""There is no client to be had: the connection holds no address or no token, or the migration from 0.3.0 waits.
	`code` says which."""

	def __init__(self, code: str = NOT_CONFIGURED):
		super().__init__(code)
		self.code = code


class _Contested(Exception):
	"""Another connection to the same Kimai names a customer by now that this one was about to name, or its list is being
	saved at this moment."""


def clock() -> float:
	"""The clock the time of a run is read on: seconds that only move forward, whatever the wall clock does."""
	return time.monotonic()


def queue(company: str) -> None:
	"""Queue one run of the connection of a company for after the commit of the transaction at hand, called by the
	save that wrote a note.

	Nothing is queued before the commit: a job that started earlier would not see the note, and a save that is
	rolled back has none. One transaction queues once per connection, however many records it saves (QUEUED_FLAG,
	which the commit and the rollback take back). The queue itself holds the job of a connection once: a run that is
	queued or started already is not queued again (`deduplicate` of frappe.enqueue,
	frappe/utils/background_jobs.py:119-129 at v16.61.0). A run takes the notes that arrive while it works (`run`),
	so the save behind a started run is served by it, unless it arrives in the last moment of that run; such a note
	waits for the next run."""
	import frappe

	queued = frappe.flags.get(QUEUED_FLAG)
	if queued is None:
		queued = frappe.flags[QUEUED_FLAG] = set()
		frappe.db.after_rollback.add(_forget)
	if company in queued:
		return
	queued.add(company)
	frappe.db.after_commit.add(functools.partial(_enqueue, company))


def _forget() -> None:
	import frappe

	frappe.flags.pop(QUEUED_FLAG, None)


def _enqueue(company: str, queue: str = "short") -> None:
	"""After the commit: hand the job of a connection to the queue. The save is committed by now, so a queue that
	cannot be reached must not fail it; the note stays and the reason goes to the Error Log."""
	import frappe

	_forget()
	try:
		frappe.enqueue(JOB_METHOD, queue=queue, job_id=job_id(company), deduplicate=True, company=company)
	except site.queue_timeout():
		raise
	except Exception:
		_log_error(company)


def job_id(company: str) -> str:
	"""The id of the job of a connection, which keeps it when its company is renamed."""
	return f"{JOB_ID}-{site.connection(company).connection_id}"


def catch_up(company: str) -> None:
	"""Queue one run of a connection for after the commit of the transaction at hand when a note is there by then, called by the
	reconciliation once it freed the lock (stempelwerk.sync.reconcile).

	While the reconciliation holds the lock, the job a save queued finds the lock held and ends (`run_locked`),
	in the belief that a run holds it, which takes the note. The reconciliation works off no note, so without
	this the record would wait for the scheduled run. The notes are counted after the commit and not before: a
	note saved while the reconciliation worked may lie behind what its transaction can see."""
	import frappe

	frappe.db.after_commit.add(functools.partial(_enqueue_noted, company))


def _enqueue_noted(company: str, queue: str = "short") -> None:
	if _open(company):
		_enqueue(company, queue)


def enqueue(company: str) -> SyncQueued:
	"""Queue one run of a connection now, for a person who asks for it in its form, unless one is queued or
	running already, and answer whether it was queued, the id of its job and how many records are noted. The run
	is the one a save queues: it works off what is noted and does nothing while nothing is, and it writes a
	record in the Kimai Sync Log only when it had something to do, so the count is what tells the person whether
	to expect one."""
	import frappe
	from frappe.utils.background_jobs import is_job_enqueued

	noted, job = _open(company), job_id(company)
	if is_job_enqueued(job):
		return SyncQueued(queued=False, job=job, noted=noted)
	# deduplicate repeats the check inside enqueue and answers None when the job arrived in between.
	queued = frappe.enqueue(JOB_METHOD, queue="short", job_id=job, deduplicate=True, company=company)
	return SyncQueued(queued=queued is not None, job=job, noted=noted)


def job(company: str) -> None:
	"""The queued job: one run of a connection under the lock."""
	run_locked(company)


def scheduled() -> None:
	"""The cron entry, in the cadence of the fetch (hooks.scheduler_events): for each connection one job for what the
	saves noted and no run has sent, because the queue did not take the job of a save, a run ran out of time, or
	Kimai did not answer. Before that it notes the mapped records that went out of use or into use without a save
	(`note_drift`), and the projects whose period, hours or numbers changed so. A connection with every kind switched
	off, or with nothing noted, gets no job. Each has a job of its own, in the queue `default`, so that a Kimai that does not answer holds back no other connection."""
	import frappe

	from stempelwerk import settings_rules

	for connection in site.connections():
		company = connection.company
		if not any(site.sync_on(company, doctype) for doctype in settings_rules.SYNC_SWITCHES):
			continue
		note_drift(company)
		# Behind the commit of the notes: a job that started before would not see them.
		frappe.db.after_commit.add(functools.partial(_enqueue_noted, company, "default"))


def note_drift(company: str) -> int:
	"""Note the records the sync sent to the Kimai of a company or took over there whose mapping says Kimai shows them while they should be
	hidden, or hides them while they should be shown, and answer how many were noted; the run that follows sends
	the change like that of a saved record.

	A save notes its record, but not every change is a save. ERPNext sets the status of a project to Completed
	when its last task is completed and writes it with `db_update`, which runs no `on_update` (Project.
	update_project and update_percent_complete, erpnext/projects/doctype/project/project.py:231-235 and 248-286,
	called by Task.on_update and Task.update_project, erpnext/projects/doctype/task/task.py:352-357 and 389-391, at
	v16.61.0); a field may be set by an import or a script; and a change that showed a record may have failed with no
	note left. So the scheduled run compares, for every kind that is switched on, what Kimai should show
	(`wants_shown`) with "Hidden in Kimai" of the mapping.

	Only a mapping that holds the fingerprint of the sync is compared: one a person made by hand says nothing about
	Kimai. A record that has a note already is left to that note, a refused one among them, so a difference that
	may not be sent is reported once and not noted again. No more than DRIFT_NOTES records are noted per run.

	A project Kimai should show is noted as well when the period, the hours or the numbers it has in ERPNext are not
	those that were sent last (`_fields_differ`): the order it is linked to may have changed past its events, and a
	project the reconciliation created has none yet."""
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import DOCTYPE, UPSERT

	noted = 0
	for kind in rules.Kind:
		doctype = rules.doctype_of(kind)
		if not site.sync_on(company, doctype):
			continue
		mappings = frappe.get_all(
			mapping_site.DOCTYPE,
			filters={"company": company, "kind": kind.value, "sent_fingerprint": ["is", "set"]},
			fields=["target", "kimai_id", "hidden_in_kimai", "sent_fields_fingerprint"],
			order_by="kimai_id asc",
		)
		if not mappings:
			continue
		records = {
			record.name: record
			for record in frappe.get_all(
				doctype,
				filters={"name": ["in", [mapping.target for mapping in mappings]]},
				fields=["name", *USE_FIELDS[doctype]],
			)
		}
		waiting = set(
			frappe.get_all(
				DOCTYPE, filters={"company": company, "kind": kind.value, "action": UPSERT}, pluck="record"
			)
		)
		elsewhere = site.customers_named_elsewhere(company) if kind is rules.Kind.CUSTOMER else ()
		others = (
			_fields_differ(company, [mapping for mapping in mappings if mapping.target not in waiting])
			if kind is rules.Kind.PROJECT
			else ()
		)
		for mapping in mappings:
			values = records.get(mapping.target)
			if not values or mapping.target in waiting or mapping.kimai_id in elsewhere:
				continue
			shown = wants_shown(company, kind.value, mapping.target, mapping.kimai_id, values)
			if shown != bool(mapping.hidden_in_kimai) and not (
				shown and mapping.target in others and site.released(company, doctype, mapping.target)
			):
				continue
			if noted >= DRIFT_NOTES:
				return noted
			sync_hooks.note(company, kind.value, mapping.target)
			waiting.add(mapping.target)
			noted += 1
	return noted


def _fields_differ(company: str, mappings: list) -> set[str]:
	"""The projects of these mappings, none of which has a note, whose period, hours or numbers are not those the sync
	sent last, for the groups that are on. Kimai is not asked. One that waits for a change in Kimai (`project_fields.Sent.waiting`) and
	lost its note is among them, and so is one with a value that cannot be read: the run tells it."""
	groups = site.project_field_groups(company)
	if not groups:
		return set()
	sources = project_sources.sources(mapping.target for mapping in mappings)
	found = set()
	for mapping in mappings:
		source = sources.get(mapping.target)
		sent = project_fields.Sent.read(mapping.sent_fields_fingerprint)
		if source is None:
			continue
		try:
			target = project_fields.wanted(source, groups)
			as_sent = sent.covers(project_fields.digests(source, groups)) and not sent.waiting.intersection(
				dict(target.values)
			)
		except rules.SyncRuleError:
			as_sent = False
		if not as_sent:
			found.add(mapping.target)
	return found


def wants_shown(company: str, kind: str, record: str, kimai_id: int, values) -> bool:
	"""Whether Kimai should show a record that has its mapping: while it is in use in ERPNext (rules.visible) and
	released for this connection (rules.shown), or while another connection to the same Kimai still needs the very
	record of Kimai (`_held_elsewhere`)."""
	in_use = rules.visible(
		kind,
		disabled=values.get("disabled"),
		status=values.get("status"),
		is_active=values.get("is_active"),
	)
	released = site.released(company, rules.doctype_of(kind), record)
	return rules.shown(in_use, released=released) or _held_elsewhere(company, kind, kimai_id)


def _held_elsewhere(company: str, kind: str, kimai_id: int) -> bool:
	"""Whether another connection to the same instance has a mapping to this record of Kimai and wants it shown. Two
	companies may share a customer or an activity in one Kimai; what one of them gives up is still in use for the
	other. A mapping the other made by hand counts as well: whoever books on it would lose it."""
	import frappe

	if kind == rules.Kind.CUSTOMER and kimai_id in site.customers_named_elsewhere(company):
		return True
	for other in site.siblings(company):
		target = frappe.db.get_value(
			mapping_site.DOCTYPE, {"company": other, "kind": kind, "kimai_id": kimai_id}, "target"
		)
		if not target:
			continue
		doctype = rules.doctype_of(kind)
		values = frappe.db.get_value(doctype, target, USE_FIELDS[doctype], as_dict=True)
		if not values or not rules.visible(
			kind,
			disabled=values.get("disabled"),
			status=values.get("status"),
			is_active=values.get("is_active"),
		):
			continue
		if not sync_hooks.synced(other, kind, target) or site.released(other, doctype, target):
			return True
	return False


def _customers_elsewhere(company: str) -> set[int]:
	"""The customers of a shared Kimai that belong to another connection: the ones it names, and the ones it maps
	while this connection does not name them. Each company keeps a customer of its own there, also for the same
	customer of ERPNext, since the customer is what tells whose the time entries are."""
	import frappe

	own, others = site.shared_customers(company)
	if own is None:
		return set()
	mapped = frappe.get_all(
		mapping_site.DOCTYPE,
		filters={"company": ["in", site.siblings(company)], "kind": rules.Kind.CUSTOMER.value},
		pluck="kimai_id",
	)
	return (others | set(mapped)) - own


def _claim_customer(company: str, kimai_id: int, kimai_name: str) -> bool:
	"""Name a customer this connection created or took over in a shared Kimai, or while it has a list, as one of its own, so that its time
	entries are imported here and by no other company. The connection counts as changed, so a form a person has open
	cannot save the customer away unseen.

	The connections to this Kimai and their lists are read under a lock, as a save of the form reads them
	(KimaiConnection._check_taken), so that a person who names the customer elsewhere at this moment either comes
	first or finds it taken. The lock is not waited for: the save that holds it wants the row of this connection
	next, and two that wait for each other end in a deadlock. Whoever comes second here gives way (`_Contested`).
	Answers whether the lock was taken, which lasts until the commit (`_keep`)."""
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_connection_customer.kimai_connection_customer import (
		SYNC_WRITES,
	)

	own = site.customers_of([company])
	if kimai_id in own or not (own or site.siblings(company)):
		# Alone with its Kimai a connection needs no list; one it has must be whole when a second one joins.
		return False
	instance = frappe.db.get_value(site.CONNECTION, company, "instance_id")
	try:
		connections = frappe.db.get_values(
			site.CONNECTION, {"instance_id": instance}, "name", for_update=True, wait=False, pluck=True
		)
		own = site.customers_of([company], for_update=True)
		others = site.customers_of([name for name in connections if name != company], for_update=True)
	except frappe.QueryTimeoutError, frappe.QueryDeadlockError:
		# A save is under way, or one was committed since this transaction began, which MariaDB reports like a deadlock
		# where innodb_snapshot_isolation is on (error 1020).
		raise _Contested from None
	if kimai_id in own:
		return True
	if kimai_id in others:
		raise _Contested
	row = frappe.get_doc(
		{
			"doctype": site.CONNECTION_CUSTOMER,
			"parenttype": site.CONNECTION,
			"parentfield": "kimai_customers",
			"parent": company,
			"idx": len(own) + 1,
			"kimai_customer_id": kimai_id,
			"kimai_customer_name": kimai_name[:140],
		}
	)
	row.flags[SYNC_WRITES] = True
	row.insert(ignore_permissions=True)
	frappe.db.set_value(site.CONNECTION, company, "modified", frappe.utils.now())
	return True


def lock_seconds() -> int:
	"""How long the lock of a run outlives a worker that died while holding it: longer, by a margin, than the
	longest timeout of the queues a job of the sync runs in, read as Frappe reads them (get_queues_timeout,
	frappe/utils/background_jobs.py:54-73 at v16.61.0), and 15 minutes at least (rules.lock_seconds). A site may
	raise the timeout of a queue; with a fixed lifetime the lock of a run that still works could expire there, and
	a second run beside it could create a record twice. The time of a run is a share of the shorter timeout
	(`run`), so the lock always outlives it."""
	from frappe.utils.background_jobs import get_queues_timeout

	timeouts = get_queues_timeout()
	return rules.lock_seconds(timeouts.get(queue) or fetch.DEFAULT_JOB_TIMEOUT for queue in JOB_QUEUES)


def lock_key(company: str) -> bytes:
	"""The key of the lock in Frappe's cache, one per instance: two connections to the same Kimai would otherwise both
	find a name free there and create it twice."""
	import frappe

	return frappe.cache.make_key(f"{LOCK}|{site.connection(company).instance_id}")


def _waiting_key(company: str) -> str:
	return f"{LOCK}_waiting|{company}"


def _wake_waiting(company: str) -> None:
	"""Queue the run of each other connection to the same instance that found the lock held meanwhile. A run takes
	only the notes of its own connection, so without this those would wait for the scheduler."""
	import frappe

	for other in site.siblings(company):
		if frappe.cache.get_value(_waiting_key(other)):
			frappe.cache.delete_value(_waiting_key(other))
			_enqueue(other)


def run_locked(company: str) -> Result | None:
	"""One run of a connection under the lock of the sync, with its record in the Kimai Sync Log, or None when another run holds
	the lock: that run takes the notes this one was queued for, and writes its own record; one of another
	connection to the same instance queues this one again when it is done (`_wake_waiting`). The lock is freed on
	every path out of the run, the timeout of the queue among them; a run commits what it wrote note by note, so
	nothing of it is open when the lock goes.

	A run the queue stops (site.queue_timeout) and a run that ends at an error of its own leave a failed record
	with what the run did before (`_broken`), and the exception goes on to the runner of the job, which reports the
	job as failed and, for the error, writes the Error Log.

	The runner writes the traceback of that exception as it is. An error whose traceback holds the API token is
	therefore not handed on: the sync writes the traceback itself, with the token cut out (`_log_error`), and
	the job ends with an error of the sync's own that says so (`Withheld`), raised outside the handler, so that
	the first error does not travel with it."""
	import frappe

	lock = frappe.cache.lock(lock_key(company), timeout=lock_seconds(), blocking=False)
	if not lock.acquire():
		frappe.cache.set_value(_waiting_key(company), 1, expires_in_sec=lock_seconds())
		return None
	frappe.cache.delete_value(_waiting_key(company))
	started = datetime.now(UTC)
	outcomes: list[Outcome] = []
	try:
		result = dataclasses.replace(run(company, outcomes), open=_open(company))
		_store(company, result)
		return result
	except site.queue_timeout():
		_broken(company, started, outcomes, JOB_TIMEOUT)
		raise
	except Exception:
		# The traceback is read before the rollback, which may take back the very connection the token is read from.
		cut, withheld = _traceback(company)
		# Where the error came up is not known, so whatever the run wrote and did not commit is taken back.
		frappe.db.rollback()
		if withheld:
			# Before the record of the run, whose commit makes both durable.
			_log_error(company, cut)
		_broken(company, started, outcomes, UNEXPECTED)
		if not withheld:
			raise
	finally:
		_release(lock)
		_wake_waiting(company)
	raise Withheld(WITHHELD_ERROR)


def configured_token(company: str) -> str | None:
	"""The API token as it is saved in the connection of a company, or None when none is: read to be cut out of a text, compared
	in memory and never returned further, logged or stored."""
	from frappe.utils.password import get_decrypted_password

	return get_decrypted_password(site.CONNECTION, company, "api_token", raise_exception=False)


def _traceback(company: str) -> tuple[str | None, bool]:
	"""The traceback of the exception at hand with the API token cut out, and whether it held the token. When the
	token could not be read, the answer is None and True: nothing can be cut out then, and a traceback that may
	hold the token is not passed on.

	The traceback is the fullest Frappe makes, the one its Error Log gets: in developer mode it lists the local
	variables of every frame (frappe.utils.get_traceback with `with_context`, frappe/utils/__init__.py:391-411 at
	v16.61.0). Frappe blanks the variables and the keys of a dict whose names sound like a secret (lines 414-455),
	the Authorization header among them; the text of an exception and any other variable are written as they are,
	which is what is cut here."""
	import frappe

	text = frappe.get_traceback(with_context=True)
	try:
		token = configured_token(company)
	except site.queue_timeout():
		raise
	except Exception:
		return None, True
	if token and token in text:
		return text.replace(token, MASK), True
	return text, False


def _log_error(company: str, *cut: str | None) -> None:
	"""Write the exception at hand to the Error Log, as Frappe's own call does, but with the API token cut out of
	the traceback. Where the token could not be read, the traceback is withheld as a whole and the Error Log says
	so. A caller that read the traceback already hands it in (`cut`, the answer of `_traceback`)."""
	import frappe

	text = cut[0] if cut else _traceback(company)[0]
	frappe.log_error(title=ERROR_TITLE, message=text or WITHHELD_TRACEBACK)


def _store(company: str, result: Result) -> None:
	"""Write the record of a run that had something to do, and make it durable. A record that cannot be written
	takes nothing of the run back: what the run did is committed note by note, and the reason goes to the Error
	Log. In a test nothing commits."""
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_sync_log import kimai_sync_log

	if not result.worth_a_record:
		return
	frappe.db.savepoint(_LOG_SAVEPOINT)
	try:
		kimai_sync_log.store(result, company)
	except site.queue_timeout():
		frappe.db.rollback(save_point=_LOG_SAVEPOINT)
		raise
	except Exception:
		frappe.db.rollback(save_point=_LOG_SAVEPOINT)
		frappe.clear_messages()
		_log_error(company)
		return
	frappe.db.release_savepoint(_LOG_SAVEPOINT)
	_commit()


def _broken(company: str, started: datetime, outcomes: list[Outcome], code: str) -> None:
	"""The end of a run that did not end by itself: the queue stopped it because it ran longer than its job may,
	or an error came up outside the work on a note. What the note at hand wrote is rolled back by then
	(`_work_guarded`, `run_locked`); here a failed record is written with the outcomes of the notes before it and
	committed on its own, as the runner of the job rolls back after the exception. The record is written before the
	lock is freed (`run_locked`); one that cannot be written is left to the Error Log."""
	from frappe import _

	try:
		_store(
			company,
			Result(
				outcomes=tuple(outcomes),
				stopped=code,
				stopped_text=sync_result.run_text(code, _),
				started=started,
				finished=datetime.now(UTC),
				open=_open(company),
			),
		)
	except site.queue_timeout():
		raise
	except Exception:
		_log_error(company)


def _open(company: str) -> int:
	"""How many notes a connection holds: the records that still wait for its Kimai, the refused ones among them."""
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import DOCTYPE

	return frappe.db.count(DOCTYPE, {"company": company})


def _release(lock) -> None:
	# A lock that expired already refuses the release, and so it is free either way. Its error class belongs to the
	# Redis client under Frappe's cache, which the app does not import (test_boundary), hence the broad handler,
	# which the timeout of the queue passes first like every other one of a run.
	try:
		lock.release()
	except site.queue_timeout():
		raise
	except Exception:
		return


def run(company: str, outcomes: list[Outcome] | None = None) -> Result:
	"""Work the notes of a connection off, customers first, and answer what became of each; never raises for what Kimai, the
	settings or ERPNext refuse about a record. `outcomes` is the list the run fills note by note, for a caller that
	wants what was done before a run that raises.

	The time of a run is a share of the timeout of its job (rules.deadline, with the timeout the fetch reads for
	the same queues, fetch.job_timeout): the clock is read before every note, and a note whose turn came in time is
	finished. When the notes are done the run looks once more, for the ones saved meanwhile, until it finds no new
	one; a note is taken once per run, so one that fails cannot keep the run going."""
	from frappe import _

	started = datetime.now(UTC)
	state = _State(company)
	until = rules.deadline(clock(), fetch.job_timeout())
	outcomes = [] if outcomes is None else outcomes
	while state.stopped is None:
		notes = [note for note in _notes(company) if note.name not in state.taken]
		if not notes:
			break
		for note in notes:
			if rules.out_of_time(clock(), until):
				state.stopped = TIME_BUDGET
				state.stopped_text = sync_result.run_text(TIME_BUDGET, _)
				break
			state.taken.add(note.name)
			state.fields = None
			try:
				outcome = _work_guarded(state, note)
			except site.queue_timeout():
				outcomes.extend(state.along)
				raise
			# A customer sent ahead of its project stands before the project, as it was sent.
			done = [*state.along, outcome]
			state.along.clear()
			if state.fields:
				# Under a guard of its own: what Kimai took before is committed, whatever becomes of the fields.
				try:
					sent = _work_guarded(state, note, _fields)
				except site.queue_timeout():
					outcomes.extend(done)
					raise
				done = _with_fields(done, [*state.along, sent])
				state.along.clear()
			outcomes.extend(done)
			state.failed_customers.update(
				one.record for one in done if one.kind == rules.Kind.CUSTOMER and one.result == FAILED
			)
			# A note passed over for a call that is left says nothing about any permission, and the counts of the
			# other calls stay as they are, unless Kimai refused a call on the way to it, the show of the customer
			# of a project (`_show`): that refusal is counted like any other, and it starts no other count again.
			if state.denied or not all(_passed_over(one) for one in done):
				state.refusals = rules.refusals_in_a_row(
					state.refusals, state.denied, (one.code for one in done)
				)
			state.denied.clear()
			# A call refused too often is left for the rest of the run; every other call goes on, those of the
			# same kind among them, whose permissions may exist.
			state.left.update(rules.refused_too_often(state.refusals))
			if state.stopped is not None:
				break
	return Result(
		outcomes=tuple(outcomes),
		stopped=state.stopped,
		stopped_text=state.stopped_text,
		started=started,
		finished=datetime.now(UTC),
	)


def _left(state: _State, kind: str, *, create: bool = False) -> bool:
	"""Whether the run sends no more creates, or no more changes, of a kind: Kimai refused that call three notes in
	a row, so the token lacks the permission, and asking once more per note would bring the same answer. Asked
	where the call would be made, so a note that needs another call of the kind is still worked."""
	return (str(kind), PERMISSION_CALLS[kind][0 if create else 1]) in state.left


def _left_out(kind: str, record: str) -> Outcome:
	"""What becomes of a note whose call is left (`_left`): nothing is sent, and the note stays as it is for the
	next run."""
	return Outcome(kind, record, SKIPPED, rules.PERMISSION_MISSING)


def _passed_over(outcome: Outcome) -> bool:
	return outcome.result == SKIPPED and outcome.code == rules.PERMISSION_MISSING


def _notes(company: str) -> list:
	"""The notes of a connection in the order of the rules, the refused ones among them: a run looks at each again
	(`_refuse`). A note whose kind is none of the three stops the ordering; no code of the app writes one."""
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import DOCTYPE, HIDE

	notes = frappe.get_all(DOCTYPE, filters={"company": company}, fields=NOTE_FIELDS)
	# Inside a kind the notes that send a record come before those that hide one.
	return rules.in_order(
		notes, kind=lambda note: note.kind, record=lambda note: (note.action == HIDE, note.record)
	)


def _note_of(company: str, kind: str, record: str):
	"""The note of a record, or None when it has none."""
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import DOCTYPE, name_of

	return frappe.db.get_value(
		DOCTYPE, name_of(site.connection(company).connection_id, kind, record), NOTE_FIELDS, as_dict=True
	)


def _work_guarded(state: _State, note, work=None) -> Outcome:
	"""One note inside a savepoint of its own: what the site wrote for a note that fails is taken back, and the
	notes before it keep what they wrote. An error no rule foresaw goes to the Error Log and leaves the note.

	`work` is what is done with the note, the work of the run unless another is given: the reconciliation
	(stempelwerk.sync.reconcile) carries each record of its plan out under the same guard, with the kind and the
	name of the record in the place of a note."""
	import frappe
	from frappe import _

	state.kept, state.claimed = 0, False
	frappe.db.savepoint(_SAVEPOINT)
	try:
		outcome = (work or _work)(state, note)
	except site.queue_timeout():
		# The job's time is up: what this note wrote is taken back, the run ends here, and `run_locked` writes
		# the record of the run and frees the lock.
		_take_back(state)
		raise
	except _Contested:
		# Nothing is mapped, and the note stays: the next run sees whose the customer is.
		_take_back(state)
		return Outcome(
			note.kind, note.record, FAILED, CUSTOMER_CONTESTED, sync_result.record_text(CUSTOMER_CONTESTED, _)
		)
	except Exception:
		_take_back(state)
		# A refused save leaves its messages behind; they belong to no request of a person.
		frappe.clear_messages()
		_log_error(state.company)
		return Outcome(note.kind, note.record, FAILED, UNEXPECTED, sync_result.record_text(UNEXPECTED, _))
	frappe.db.release_savepoint(_SAVEPOINT)
	_commit()
	return outcome


def _take_back(state: _State) -> None:
	"""Undo what the note at hand wrote, and forget what was to be told of it; a customer sent ahead of its project
	is durable by then and stays (`_keep`). A deadlock this run lost took the whole transaction back already, and the
	savepoint with it; the notes before were committed."""
	import frappe

	del state.along[state.kept :]
	try:
		frappe.db.rollback(save_point=_SAVEPOINT)
	except frappe.db.OperationalError:
		frappe.db.rollback()


def _commit() -> None:
	"""End the transaction of a note. Kimai cannot be rolled back, so the mapping of a record Kimai holds is made
	durable before the next record is sent. In a test nothing commits."""
	import frappe

	if not frappe.in_test:
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- see the docstring


def _keep(state: _State) -> None:
	"""Make durable what the note at hand did so far, before it asks Kimai for more. A customer that goes to a shared
	Kimai is claimed under a lock on every connection to it (`_claim_customer`); held during the next request, it
	would keep a person from saving one of them for as long as Kimai takes to answer. Without that lock nothing is
	held, and the note stays whole."""
	import frappe

	if not state.claimed:
		return
	frappe.db.release_savepoint(_SAVEPOINT)
	_commit()
	frappe.db.savepoint(_SAVEPOINT)
	# The note counts as claimed until its end, so that what comes later of the customer is kept as well.
	state.kept = len(state.along)


def _work(state: _State, note) -> Outcome:
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import HIDE

	def outcome(result: str, code: str | None = None) -> Outcome:
		return Outcome(note.kind, note.record, result, code)

	if note.action == HIDE:
		return _hide(state, note)
	doctype = rules.doctype_of(note.kind)
	values = frappe.db.get_value(
		doctype, note.record, [NAME_FIELDS[doctype], *USE_FIELDS[doctype]], as_dict=True
	)
	if not values:
		# Deleted since the note was written, and never sent: there is nothing to create.
		_forget_note(note)
		return outcome(SKIPPED, RECORD_GONE)
	# Asked again here, as the save asked: the switch of the kind and the release of the record may both have changed
	# since the note was written.
	if not site.sync_on(state.company, doctype):
		# The note waits for the switch, as no save notes the record until then.
		return outcome(SKIPPED, SWITCHED_OFF)
	mapped = _kimai_ids_of(state.company, note.kind, note.record)
	# A record that was sent before and is no longer released is still looked at: the release that was taken away hides
	# it (rules.shown). One the sync never sent stays out of it.
	released = site.released(state.company, doctype, note.record)
	if not released and not (mapped and sync_hooks.synced(state.company, note.kind, note.record)):
		# Noted while it was released, and not released any more before a run sent it: there is nothing to send, and
		# no run could ever work the note off. A new release notes the record again.
		_forget_note(note)
		return outcome(SKIPPED, NOT_RELEASED)
	visible = rules.visible(
		note.kind,
		disabled=values.get("disabled"),
		status=values.get("status"),
		is_active=values.get("is_active"),
	)
	if not mapped and not visible:
		# A record out of use that Kimai never held is not created there only to be hidden, whatever its kind, and
		# a Kimai Mapping refuses a disabled target. Taking it into use again is a save, which notes it again.
		_forget_note(note)
		return outcome(SKIPPED, RECORD_DISABLED)
	# The connection that names a customer alone decides what Kimai shows of it; two that did would undo each other's
	# change at every run.
	if note.kind == rules.Kind.CUSTOMER and site.customers_named_elsewhere(state.company).intersection(
		mapped
	):
		_forget_note(note)
		return outcome(SKIPPED, MAPPED_AGAIN)
	if mapped:
		visible = wants_shown(state.company, note.kind, note.record, mapped[0], values)
	if not released:
		if len(mapped) > 1:
			return _refuse(state.company, note.kind, note.record, note, MAPPED_AMBIGUOUS, {"mapped": mapped})
		return _visibility_only(state, note, mapped[0], visible)

	def first() -> Outcome | None:
		# Whether Kimai shows a mapped record goes before a refusal of the rest (`_visibility_first`).
		return _visibility_first(state, note, mapped[0], visible) if len(mapped) == 1 else None

	name = values[NAME_FIELDS[doctype]]
	problem = rules.name_problem(name)
	if problem:
		# Before anything else is sent, the customer of a project among it.
		return first() or _refuse(state.company, note.kind, note.record, note, problem, {"name": name})
	if len(mapped) > 1:
		# Which of them the change belongs to is open, and the same name on all of them would be a guess.
		return _refuse(state.company, note.kind, note.record, note, MAPPED_AMBIGUOUS, {"mapped": mapped})

	customer = None
	if note.kind == rules.Kind.PROJECT:
		erpnext_customer = frappe.db.get_value(doctype, note.record, "customer")
		if not erpnext_customer:
			# Kimai has no project without a customer, and nothing a run could send changes that.
			return first() or _refuse(
				state.company, note.kind, note.record, note, PROJECT_WITHOUT_CUSTOMER, {}
			)
		customer = _customer_in_kimai(state, erpnext_customer)
		if isinstance(customer, _Unsent):
			ended = first()
			if ended:
				return ended
			if customer.refusal:
				return _refuse(state.company, note.kind, note.record, note, customer.code, customer.facts)
			return _pending(state.company, note.kind, note.record, note, customer.code)

	if mapped:
		return _update(state, note, name, visible, mapped[0], customer)
	return _send(state, note, note.kind, note.record, name, customer)


def _visibility_only(state: _State, note, kimai_id: int, visible: bool) -> Outcome:
	"""Hide a record that is no longer released in Kimai, or show it while another connection needs it, and send
	nothing else of it: its name and its customer may have changed since, for a project that went to another company
	to what is no business of this Kimai."""
	if visible != bool(_known(state.company, note.kind, kimai_id).hidden_in_kimai):
		_forget_note(note)
		return Outcome(note.kind, note.record, SKIPPED, UNCHANGED)
	if not site.sync_action(state.company, settings_rules.SYNC_HIDE):
		return _refuse(state.company, note.kind, note.record, note, rules.HIDE_SWITCHED_OFF, {})
	ended = _visibility_first(state, note, kimai_id, visible)
	if ended:
		return ended
	_forget_note(note)
	# The one change was the whole work on this note, not something sent ahead of it.
	return state.along.pop()


def _visibility_first(state: _State, note, kimai_id: int, visible: bool) -> Outcome | None:
	"""Hide a mapped record in Kimai, or show it again, before the rest of it is refused: a name that does not
	fit, a project without a customer or with one that cannot go to Kimai say nothing about whether the record is
	in use, and a disabled customer or a completed project must not stay bookable in Kimai for them. One PATCH that
	names `visible` alone, sent only when the mapping says Kimai has it the other way round and "Hide and show in
	Kimai" is on. The change is counted before the refusal (`_State.along`).

	Answers None when the refusal may follow, and otherwise what ends the work on the note: an outage, which leaves
	the note pending so that the next run tries again, a change the run sends no more (`_left`), which leaves the
	note as it is, or a refusal of this very change by Kimai, which is reported once and held against the note like
	any other."""
	from frappe import _

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import REFUSED

	kind, record = note.kind, note.record
	if visible != bool(_known(state.company, kind, kimai_id).hidden_in_kimai):
		return None
	if not site.sync_action(state.company, settings_rules.SYNC_HIDE):
		return None
	about = {"kimai_id": kimai_id, "visible": visible}
	refused = rules.refusal_fingerprint(kind, RECORD_REFUSED, about)
	gone = rules.refusal_fingerprint(kind, KIMAI_RECORD_GONE, about)
	if note.state == REFUSED and (note.error_code, note.sent_fingerprint) in (
		(RECORD_REFUSED, refused),
		(KIMAI_RECORD_GONE, gone),
	):
		return Outcome(kind, record, SKIPPED, REFUSED_UNCHANGED)
	if _left(state, kind):
		return _left_out(kind, record)
	try:
		changed = getattr(_client(state), CLIENT_CALLS[kind][3])(kimai_id, visible)
	except KimaiError as error:
		return _change_failed(state, note, kimai_id, error, refused, gone)
	except _NotConfigured as error:
		return _outage(state, note, error.code, sync_result.run_text(error.code, _))
	mapping_site.note_sent(
		state.company, kind, kimai_id, changed.name, _held(kind, changed), hidden=not changed.visible
	)
	state.along.append(Outcome(kind, record, UPDATED if changed.visible else HIDDEN))
	return None


def _change_failed(state: _State, note, kimai_id: int, error: KimaiError, refused: str, gone: str) -> Outcome:
	"""What becomes of a note whose change of a mapped record Kimai did not take: a 400 is a refusal of the record,
	held against the note by `refused`; a 404 the list of Kimai confirms is a record that is gone, by `gone`, and
	never a create, since the mapping still says which record of Kimai this one was and a person decides what
	takes its place; everything else is an outage."""
	kind, record = note.kind, note.record
	code = error.code.value
	text = _describe(state, kind, error)
	if error.code is ErrorCode.RECORD_REFUSED:
		return _refuse(state.company, kind, record, note, code, {}, text=text, fingerprint=refused)
	if error.code is ErrorCode.NOT_FOUND and _gone(state, kind, kimai_id):
		return _refuse(state.company, kind, record, note, KIMAI_RECORD_GONE, {}, fingerprint=gone)
	return _outage(state, note, code, text)


def _update(state: _State, note, name: object, visible: bool, kimai_id: int, customer: int | None) -> Outcome:
	"""Bring the record of Kimai that the mapping of a noted record names to the values of ERPNext: one PATCH with
	the name, whether Kimai shows it and, for a project, the Kimai id of its customer. Kimai lets a project move to
	another customer and its time entries go with it, since an entry names its project and no customer
	(docs/kimai.md); a customer Kimai hides takes no project it does not have already, which Kimai answers with
	400 and the run reports as any refused record.

	Nothing is sent when the fingerprint of these values is the one the mapping holds, or when a refusal of these
	very values stands on the note. After the change the mapping holds the name and the fingerprint of what Kimai
	answered, so the next save is compared with what Kimai really has."""
	from frappe import _

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import REFUSED

	kind, record = note.kind, note.record
	try:
		payload = rules.payload(kind, name, visible=visible, customer=customer)
	except rules.SyncRuleError as error:
		return _refuse(state.company, kind, record, note, error.code, {"name": name})
	fingerprint = rules.fingerprint(payload)
	before = _known(state.company, kind, kimai_id)
	if before.sent_fingerprint == fingerprint:
		_settled(state, note, kimai_id, shown=visible)
		return Outcome(kind, record, SKIPPED, UNCHANGED)
	# What a refusal of a record that is gone is about: the record of Kimai and the values it should have got.
	gone = rules.refusal_fingerprint(kind, KIMAI_RECORD_GONE, {"kimai_id": kimai_id, "sent": fingerprint})
	refused = _refused_by_kimai(state.company, kind, fingerprint, customer)
	if note.state == REFUSED and (note.error_code, note.sent_fingerprint) in (
		(RECORD_REFUSED, refused),
		(KIMAI_RECORD_GONE, gone),
	):
		return Outcome(kind, record, SKIPPED, REFUSED_UNCHANGED)

	parts = rules.parts(
		payload,
		known=before.sent_fingerprint,
		hidden=bool(before.hidden_in_kimai),
		update=site.sync_action(state.company, settings_rules.SYNC_UPDATE),
		hide=site.sync_action(state.company, settings_rules.SYNC_HIDE),
	)
	if not (parts.name or parts.visible):
		# Nothing of what changed may go; the note waits, refused, until the switch or the record changes.
		return _refuse(state.company, kind, record, note, parts.off, {})
	if _left(state, kind):
		return _left_out(kind, record)

	try:
		changed = _change(state, kind, kimai_id, payload, parts)
	except KimaiError as error:
		return _change_failed(state, note, kimai_id, error, refused, gone)
	except _NotConfigured as error:
		return _outage(state, note, error.code, sync_result.run_text(error.code, _))
	held = _held(kind, changed)
	mapping_site.note_sent(state.company, kind, kimai_id, changed.name, held, hidden=not changed.visible)
	# Hidden is the change that took the record out of sight; every other one, showing it again among them, is an
	# update.
	hidden = parts.visible and not changed.visible and not before.hidden_in_kimai
	done = Outcome(kind, record, HIDDEN if hidden else UPDATED)
	# Kimai answers a change with the whole record. A mapping made by hand said nothing about Kimai, so both
	# parts counted as changed (rules.parts); where the answer shows that Kimai holds what it should, the action
	# that is off kept nothing back, and nothing is refused.
	if parts.off and held != fingerprint:
		# The other part stays away from Kimai: what was sent is counted, and the note stays for the rest.
		state.along.append(done)
		return _refuse(state.company, kind, record, note, parts.off, {})
	_settled(state, note, kimai_id, shown=bool(changed.visible))
	return done


def _change(state: _State, kind: str, kimai_id: int, payload, parts):
	"""Send the parts of a change that may go, with the call of the client that names them and nothing else: the
	whole record, `visible` alone, or the name and for a project its customer alone."""
	client, calls = _client(state), CLIENT_CALLS[kind]
	if parts.name and parts.visible:
		return getattr(client, calls[2])(kimai_id, **payload.values())
	if parts.visible:
		return getattr(client, calls[3])(kimai_id, payload.visible)
	values = payload.values()
	del values["visible"]
	return getattr(client, calls[4])(kimai_id, **values)


def _hide(state: _State, note) -> Outcome:
	"""Hide the record of Kimai that a note names by its id: the record of ERPNext it stood for is deleted and its
	mapping removed. One PATCH with `visible` alone; the record keeps its name, its projects and its time entries,
	and nothing is deleted.

	Nothing is sent while the kind is switched off; the note waits. A record of Kimai that a mapping names again,
	because a person mapped it or a record made anew took it over, stands for a record of ERPNext and is left to
	that one. A record Kimai no longer has leaves nothing to hide, and the note goes without a word."""
	import frappe
	from frappe import _

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import REFUSED

	kind, record, kimai_id = note.kind, note.record, note.kimai_id
	if not site.sync_on(state.company, rules.doctype_of(kind)):
		return Outcome(kind, record, SKIPPED, SWITCHED_OFF)
	users = [state.company, *site.siblings(state.company)]
	if frappe.db.exists(
		mapping_site.DOCTYPE, {"company": ["in", users], "kind": kind, "kimai_id": kimai_id}
	) or (kind == rules.Kind.CUSTOMER and kimai_id in _customers_elsewhere(state.company)):
		_forget_note(note)
		return Outcome(kind, record, SKIPPED, MAPPED_AGAIN)
	if not site.sync_action(state.company, settings_rules.SYNC_HIDE):
		return _refuse(state.company, kind, record, note, rules.HIDE_SWITCHED_OFF, {})
	refused = rules.refusal_fingerprint(kind, RECORD_REFUSED, {"kimai_id": kimai_id})
	if (note.state, note.error_code, note.sent_fingerprint) == (REFUSED, RECORD_REFUSED, refused):
		return Outcome(kind, record, SKIPPED, REFUSED_UNCHANGED)
	if _left(state, kind):
		return _left_out(kind, record)
	try:
		getattr(_client(state), CLIENT_CALLS[kind][3])(kimai_id, False)
	except KimaiError as error:
		code = error.code.value
		text = _describe(state, kind, error)
		if error.code is ErrorCode.RECORD_REFUSED:
			return _refuse(state.company, kind, record, note, code, {}, text=text, fingerprint=refused)
		if error.code is ErrorCode.NOT_FOUND and _gone(state, kind, kimai_id):
			_forget_note(note)
			return Outcome(kind, record, SKIPPED, KIMAI_RECORD_GONE)
		return _outage(state, note, code, text)
	except _NotConfigured as error:
		return _outage(state, note, error.code, sync_result.run_text(error.code, _))
	_forget_note(note)
	return Outcome(kind, record, HIDDEN)


def _outage(state: _State, note, code: str, text: str) -> Outcome:
	"""A change of a record of Kimai that failed for a reason that says nothing about the record: the note stays
	pending, and a failure the next note would meet as well ends the run (rules.ends_run, a connection without an
	address or a token, and a migration that waits)."""
	if code in (NOT_CONFIGURED, MIGRATION_PENDING) or rules.ends_run(code):
		state.stopped, state.stopped_text = code, text
	return _pending(state.company, note.kind, note.record, note, code, text)


def _describe(state: _State, kind: str, error: KimaiError) -> str:
	"""The sentence of a failed call for a person (site.describe), with the permission of a refused call or the
	reasons Kimai gave; the client keeps the token out of it. A call Kimai refused for a missing permission is
	kept for the count of the run (`_State.denied`)."""
	if error.code is ErrorCode.PERMISSION_MISSING:
		state.denied.append((str(kind), error.call))
	return site.describe(error)


def _gone(state: _State, kind: str, kimai_id: int) -> bool:
	"""Whether a record of Kimai that a change was answered with 404 for is gone for certain: the list of its kind
	can be read and does not hold it. A 404 alone may come from an address that is no Kimai, or from a proxy
	before it, and then every mapped record would look deleted; the list is read once per run at most. An
	activity of a project is not in the list the client reads, so one mapped by hand counts as gone here once
	Kimai answers its id with 404."""
	try:
		return all(listed.id != kimai_id for listed in _listed(state, kind))
	except KimaiError:
		return False


def _held(kind: str, held) -> str | None:
	"""The fingerprint of a record as Kimai holds it, from a row of its list or the answer of a change, or None
	when the rules cannot read it; the next save of the record then sends its values."""
	try:
		return rules.fingerprint(
			rules.payload(kind, held.name, visible=held.visible, customer=getattr(held, "customer", None))
		)
	except rules.SyncRuleError:
		return None


def _known(company: str, kind: str, kimai_id: int):
	"""What the mapping of a record of Kimai says the sync last knew Kimai to hold: the fingerprint of the values
	and whether Kimai hid the record. A mapping made by hand says neither."""
	import frappe

	return frappe.db.get_value(
		mapping_site.DOCTYPE,
		{"company": company, "kind": kind, "kimai_id": kimai_id},
		["sent_fingerprint", "hidden_in_kimai"],
		as_dict=True,
	)


def _customer_in_kimai(state: _State, customer: str) -> int | _Unsent:
	"""The Kimai id of a customer of ERPNext for a project that is sent under it, or the reason the project cannot
	be sent.

	A customer with a mapping has its id there. One without is sent only by its own release for this connection: a
	released project brings none along, it waits for its customer and says so. A released customer that no run has sent
	yet is sent now, ahead of the project, by the same steps as a noted one (`_send`); its outcome joins those of the
	run (`_State.along`). With customers switched off the app writes no customer to Kimai, whatever asks for it. A
	disabled customer is not created in Kimai either, and a customer this run could not send before is not tried a
	second time. A customer that several customers of Kimai are mapped to, which a person may do by hand, leaves open
	under which of them the project belongs; none is guessed. A customer another connection to the same Kimai names is
	that company's: what is booked under it is imported there, and it alone decides whether Kimai shows it, so no
	project of this one goes under it.

	Each of these is a refusal of the project, reported once, and none of them is final: the next run asks here
	again and finds the mapping a person made, the release, the switch, or the customer in use again. Only a customer that failed at an outage leaves the project pending."""
	import frappe

	barred = _customer_barred(state.company, customer)
	if barred:
		return barred
	mapped = _kimai_ids_of(state.company, rules.Kind.CUSTOMER, customer)
	if mapped:
		_show_customer(state, customer, mapped[0])
		return mapped[0]
	doctype = rules.doctype_of(rules.Kind.CUSTOMER)
	if customer in state.failed_customers:
		return _customer_unsent(state.company, customer)
	# The note before the values, as the run reads them of every record (`_forget_note`).
	note = _note_of(state.company, rules.Kind.CUSTOMER, customer)
	values = frappe.db.get_value(doctype, customer, [NAME_FIELDS[doctype], "disabled"], as_dict=True)
	if not values:
		return _Unsent(CUSTOMER_NOT_SYNCED)
	if not rules.visible(rules.Kind.CUSTOMER, disabled=values.disabled):
		return _Unsent(CUSTOMER_DISABLED, True, {"customer": customer})
	sent = _send(state, note, rules.Kind.CUSTOMER, customer, values[NAME_FIELDS[doctype]])
	# A customer the run said nothing new about is not listed with the project: one refused as before, and one
	# whose create Kimai refused the token three notes in a row, which this run asks for no more (`_left`). The
	# project then waits for its customer like one whose customer failed at an outage.
	if sent.result != SKIPPED:
		state.along.append(sent)
	if sent.result in (CREATED, ADOPTED):
		_keep(state)
		return _kimai_ids_of(state.company, rules.Kind.CUSTOMER, customer)[0]
	return _customer_unsent(state.company, customer)


def _show_customer(state: _State, customer: str, kimai_id: int) -> None:
	"""Show the customer of a project in Kimai before the project is sent, when the mapping says Kimai hides it
	and it should be shown: it is in use and released (rules.shown). Kimai takes a new project, and one that moves, only under a customer it shows (docs/kimai.md),
	so a customer left hidden would keep its projects away. The change is counted as one of the customer
	(`_State.along`).

	Nothing is sent while the connection sends no customers, while "Hide and show in Kimai" is off (`_show`), or for a
	customer whose own change failed in this run already, the change sent here among them: a customer that could
	not be shown is remembered (`_State.failed_customers`), so each further project of it in the run sends no
	second request. The project then meets the hidden customer: a create is
	refused before Kimai is asked (CUSTOMER_HIDDEN), and Kimai answers a move."""
	import frappe

	known = _known(state.company, rules.Kind.CUSTOMER, kimai_id)
	if not (known and known.hidden_in_kimai) or customer in state.failed_customers:
		return
	doctype = rules.doctype_of(rules.Kind.CUSTOMER)
	values = frappe.db.get_value(doctype, customer, USE_FIELDS[doctype], as_dict=True)
	if not values or not site.sync_on(state.company, doctype):
		return
	if not wants_shown(state.company, rules.Kind.CUSTOMER, customer, kimai_id, values):
		return
	if _show(state, rules.Kind.CUSTOMER, kimai_id):
		state.along.append(Outcome(rules.Kind.CUSTOMER, customer, UPDATED))
	else:
		# Not shown, whatever the reason: the next project of the customer in this run does not ask again.
		state.failed_customers.add(customer)


def _show(state: _State, kind: str, kimai_id: int) -> bool:
	"""Show a record of Kimai that the mapping says Kimai hides, with a PATCH that names `visible` alone, and keep
	on the mapping what Kimai answered; whether Kimai shows the record now. Nothing is sent while "Hide and show in
	Kimai" is off, or once the run sends no more changes of the kind (`_left`). A failure says nothing here and leaves the record hidden and the mapping as it was: the note of
	the record, or the comparison of the scheduled run, brings it up again and reports it. A call Kimai refused
	for a missing permission is kept for the count of the run all the same (`_State.denied`), as one the note at
	hand met."""
	if not site.sync_action(state.company, settings_rules.SYNC_HIDE) or _left(state, kind):
		return False
	try:
		changed = getattr(_client(state), CLIENT_CALLS[kind][3])(kimai_id, True)
	except KimaiError as error:
		if error.code is ErrorCode.PERMISSION_MISSING:
			state.denied.append((str(kind), error.call))
		return False
	except _NotConfigured:
		return False
	mapping_site.note_sent(
		state.company, kind, kimai_id, changed.name, _held(kind, changed), hidden=not changed.visible
	)
	return bool(changed.visible)


def _refused_by_kimai(company: str, kind: str, fingerprint: str, customer: int | None) -> str:
	"""What a note keeps of a record Kimai answered with 400: the fingerprint of the values sent and, for a
	project, what the mapping of its customer says Kimai holds of the customer. Kimai refuses a project for its
	customer as well, one it hides for instance, so a project Kimai refused is sent again when its own values
	changed or when the mapping of its customer says something else than at the refusal."""
	if kind != rules.Kind.PROJECT:
		return fingerprint
	known = _known(company, rules.Kind.CUSTOMER, customer) or {}
	about = [known.get("sent_fingerprint"), int(known.get("hidden_in_kimai") or 0)]
	return rules.refusal_fingerprint(kind, RECORD_REFUSED, {"sent": fingerprint, "customer": about})


def _customer_barred(company: str, customer: str) -> _Unsent | None:
	"""Why no project goes under a customer, as far as the site alone tells it (`_customer_in_kimai`)."""
	mapped = _kimai_ids_of(company, rules.Kind.CUSTOMER, customer)
	if len(mapped) > 1:
		return _Unsent(CUSTOMER_AMBIGUOUS, True, {"customer": customer, "mapped": mapped})
	if mapped:
		if mapped[0] in site.customers_named_elsewhere(company):
			return _Unsent(CUSTOMER_ELSEWHERE, True, {"customer": customer, "mapped": mapped})
		return None
	doctype = rules.doctype_of(rules.Kind.CUSTOMER)
	if not site.sync_on(company, doctype):
		return _Unsent(CUSTOMER_SWITCHED_OFF, True, {"customer": customer})
	if not site.released(company, doctype, customer):
		return _Unsent(CUSTOMER_NOT_RELEASED, True, {"customer": customer})
	return None


def refused_before_fields(
	company: str, record: str, name: object, held, customers: Callable[[], Iterable]
) -> str | None:
	"""Why a run would refuse a released project that is mapped to `held`, one of the list of Kimai, before it comes to
	its period, its hours and its numbers, as the code of the refusal; None when it would come to them. For the plan a
	person confirms (stempelwerk.sync.project_fields_plan): nothing is sent or written here, and `customers` reads the
	customers of Kimai only for a project whose customer has no mapping yet. It follows `_work`
	and `_update`. A change that "Change in Kimai" holds back is no refusal here (`waits_before_fields`), and what Kimai
	answers to a change of the project that was never sent cannot be known."""
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import REFUSED

	kind = rules.Kind.PROJECT
	problem = rules.name_problem(name)
	if problem:
		return problem
	customer = frappe.db.get_value(rules.doctype_of(kind), record, "customer")
	if not customer:
		return PROJECT_WITHOUT_CUSTOMER
	barred = _customer_barred(company, customer)
	if barred:
		return barred.code
	under = _kimai_ids_of(company, rules.Kind.CUSTOMER, customer)
	if not under:
		doctype = rules.doctype_of(rules.Kind.CUSTOMER)
		values = frappe.db.get_value(doctype, customer, [NAME_FIELDS[doctype], "disabled"], as_dict=True)
		if values and values.disabled:
			return CUSTOMER_DISABLED
		if not values or not _customer_can_go(company, customer, values[NAME_FIELDS[doctype]], customers):
			return CUSTOMER_NOT_SYNCED
	known = _known(company, kind, held.id)
	# A mapping made by hand says nothing about what Kimai shows; the list does.
	hidden = known.hidden_in_kimai if known.sent_fingerprint else not held.visible
	if hidden and not site.sync_action(company, settings_rules.SYNC_HIDE):
		return rules.HIDE_SWITCHED_OFF
	if under:
		fingerprint = rules.fingerprint(rules.payload(kind, name, visible=True, customer=under[0]))
		note = _note_of(company, kind, record)
		if (
			note
			and known.sent_fingerprint != fingerprint
			and (note.state, note.error_code, note.sent_fingerprint)
			== (REFUSED, RECORD_REFUSED, _refused_by_kimai(company, kind, fingerprint, under[0]))
		):
			return RECORD_REFUSED
	return None


def waits_before_fields(
	company: str, record: str, name: str, kimai_id: int, customers: Callable[[], Iterable]
) -> bool:
	"""Whether a run ends at the name or the customer of a project that is mapped, because they changed and "Change in
	Kimai" is off (`_update`), and so sends none of its fields. For a project `refused_before_fields` has no reason
	against."""
	import frappe

	kind = rules.Kind.PROJECT
	update = site.sync_action(company, settings_rules.SYNC_UPDATE)
	if update:
		return False
	customer = frappe.db.get_value(rules.doctype_of(kind), record, "customer")
	under = _kimai_ids_of(company, rules.Kind.CUSTOMER, customer)
	if not under:
		# The run brings the customer to Kimai first. That may be the one the project is under already.
		doctype = rules.doctype_of(rules.Kind.CUSTOMER)
		name_of_customer = frappe.db.get_value(doctype, customer, NAME_FIELDS[doctype])
		found = _customer_found(company, name_of_customer, customers).kimai_id
		if found is None:
			return True
		under = [found]
	known = _known(company, kind, kimai_id)
	parts = rules.parts(
		rules.payload(kind, name, visible=True, customer=under[0]),
		known=known.sent_fingerprint,
		hidden=bool(known.hidden_in_kimai),
		update=update,
		hide=site.sync_action(company, settings_rules.SYNC_HIDE),
	)
	return parts.off == rules.UPDATE_SWITCHED_OFF


def _customer_can_go(company: str, customer: str, name: object, customers: Callable[[], Iterable]) -> bool:
	"""Whether `_send` would take over or create a released customer without a mapping, as far as it can be told without
	sending it."""
	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import REFUSED

	kind = rules.Kind.CUSTOMER
	if rules.name_problem(name):
		return False
	payload = rules.payload(kind, name, visible=True)
	note = _note_of(company, kind, customer)
	refused = (REFUSED, RECORD_REFUSED, rules.fingerprint(payload))
	if note and (note.state, note.error_code, note.sent_fingerprint) == refused:
		return False
	found = _customer_found(company, payload.name, customers)
	if found.ambiguous:
		return False
	return found.kimai_id is not None or site.sync_action(company, settings_rules.SYNC_CREATE)


def _customer_found(company: str, name: str, customers: Callable[[], Iterable]) -> rules.Adoption:
	"""The customer of Kimai `_send` would take over for one of this name that has no mapping."""
	kind = rules.Kind.CUSTOMER
	elsewhere = _customers_elsewhere(company)
	return rules.adoption(
		rules.payload(kind, name, visible=True).name,
		[(listed.id, listed.name) for listed in customers() if listed.id not in elsewhere],
		mapped=_mapped_ids(company, kind),
	)


def _customer_unsent(company: str, customer: str) -> _Unsent:
	"""Why a project waits for a customer that could not be sent: a refused customer is a refusal of the project
	as well, about that very refusal, so the project is reported once with it and again when the customer is
	refused for another reason; a customer that failed at an outage leaves the project pending."""
	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import REFUSED

	note = _note_of(company, rules.Kind.CUSTOMER, customer)
	if note and note.state == REFUSED:
		return _Unsent(
			CUSTOMER_NOT_SYNCED,
			True,
			{"customer": customer, "code": note.error_code, "fingerprint": note.sent_fingerprint},
		)
	return _Unsent(CUSTOMER_NOT_SYNCED)


def _send(
	state: _State,
	note,
	kind: str,
	record: str,
	name: object,
	customer: int | None = None,
	*,
	show: bool = True,
	again: bool = False,
) -> Outcome:
	"""Bring one record of ERPNext that has no mapping to Kimai and write its mapping: take over the record of
	Kimai with its name that no mapping names yet, or create one. `note` is the note of the record, or None for a
	customer that goes ahead of a project without one; `customer` is the Kimai id of the customer of a project.
	Answers what became of the record; a failure that would meet the next record as well ends the run
	(`_State.stopped`).

	The values Kimai refused before are not sent again: the fingerprint of what would be sent is held against
	the note first, before Kimai is asked anything (`_refused_by_kimai`).

	`show` says whether a record that is taken over while Kimai hides it is shown at once, which the run does. The
	reconciliation does not: it sends no change of a record Kimai holds.

	`again` says that a person asked for this record, as the reconciliation does: a refusal the note holds
	already is neither a reason to leave the record unsent nor one to keep quiet about it. The record is sent
	whatever its note says, and a refusal is written to the note and reported, also when it is the one the note
	held."""
	from frappe import _

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import REFUSED

	refuse = functools.partial(_refuse, state.company, kind, record, note, again=again)
	try:
		payload = rules.payload(kind, name, visible=True, customer=customer)
	except rules.SyncRuleError as error:
		return refuse(error.code, {"name": name})
	fingerprint = rules.fingerprint(payload)
	refused = _refused_by_kimai(state.company, kind, fingerprint, customer)
	if (
		not again
		and note
		and (note.state, note.error_code, note.sent_fingerprint) == (REFUSED, RECORD_REFUSED, refused)
	):
		return Outcome(kind, record, SKIPPED, REFUSED_UNCHANGED)

	try:
		records = _listed(state, kind)
		elsewhere = _customers_elsewhere(state.company) if kind == rules.Kind.CUSTOMER else ()
		found = rules.adoption(
			payload.name,
			[
				(listed.id, listed.name)
				for listed in _candidates(kind, records, customer)
				if listed.id not in elsewhere
			],
			mapped=_mapped_ids(state.company, kind),
		)
		if found.ambiguous:
			# About the values that would be sent: the same ones meet the same namesakes, or none any more.
			return refuse(AMBIGUOUS_NAME, {}, fingerprint=fingerprint)
		if found.kimai_id is None:
			if not site.sync_action(state.company, settings_rules.SYNC_CREATE):
				# Taking a record over above sends nothing and is no create; this would be one.
				return refuse(rules.CREATE_SWITCHED_OFF, {})
			if kind == rules.Kind.PROJECT and (
				_known(state.company, rules.Kind.CUSTOMER, customer) or {}
			).get("hidden_in_kimai"):
				# Kimai takes no new project under a customer it hides. The run asks here again and creates the
				# project once the mapping of the customer says that Kimai shows it.
				return refuse(CUSTOMER_HIDDEN, {"customer": customer})
			if _left(state, kind, create=True):
				return _left_out(kind, record)
			created = getattr(_client(state), CLIENT_CALLS[kind][1])(**payload.values())
			records.append(created)
			held, result = created, CREATED
		else:
			held = next(listed for listed in records if listed.id == found.kimai_id)
			result = ADOPTED
	except KimaiError as error:
		code = error.code.value
		text = _describe(state, kind, error)
		if error.code is ErrorCode.RECORD_REFUSED:
			return refuse(code, {}, text=text, fingerprint=refused)
		if kind not in state.lists or rules.ends_run(code):
			# Without the list no record of the kind can be sent in this run, and a failure of this kind meets the
			# next note as well.
			state.stopped, state.stopped_text = code, text
		return _pending(state.company, kind, record, note, code, text)
	except _NotConfigured as error:
		state.stopped = error.code
		state.stopped_text = sync_result.run_text(error.code, _)
		return _pending(state.company, kind, record, note, error.code, state.stopped_text)
	# The name as Kimai holds it, which may carry spaces around it that the comparison cut off, and the
	# fingerprint of what Kimai holds.
	mapping_site.write_synced(state.company, kind, held.id, held.name, record)
	if kind == rules.Kind.CUSTOMER:
		state.claimed = _claim_customer(state.company, held.id, held.name)
	mapping_site.note_sent(
		state.company, kind, held.id, held.name, _held(kind, held), hidden=not held.visible
	)
	if kind == rules.Kind.PROJECT and result == CREATED and site.project_field_groups(state.company):
		mapping_site.note_fields_sent(state.company, held.id, project_fields.CREATED)
	ahead = kind == rules.Kind.CUSTOMER and show and not held.visible
	if ahead:
		# The show below asks Kimai. Should it end the note, the customer is told all the same.
		state.along.append(Outcome(kind, record, result))
		_keep(state)
	# A record taken over while Kimai hides it is shown at once: the record of ERPNext is in use, or it would not
	# be sent. Where that does not happen its note stays, and the next run goes the way of a mapped record, which
	# shows it or says why not.
	in_line = bool(held.visible) or (show and _show(state, kind, held.id))
	if ahead:
		state.along.pop()
	if note and not show:
		_forget_note(note)
	elif note and in_line:
		_settled(state, note, held.id, shown=True)
	return Outcome(kind, record, result)


def _settled(state: _State, note, kimai_id: int, *, shown: bool) -> None:
	"""The end of the work on a record that Kimai holds as it should: its note is taken away. That of a project Kimai
	shows, where a group of project fields is on, stays for the step that is next (`_fields`), so that a run that
	ends in between leaves the project noted."""
	if note.kind == rules.Kind.PROJECT and shown and site.project_field_groups(state.company):
		state.fields = kimai_id
	else:
		_forget_note(note)


def _fields(state: _State, note) -> Outcome:
	"""Bring the period, the hours and the numbers of a project to Kimai, for the groups that are switched on
	(stempelwerk.sync.project_fields): one PATCH that names these fields alone, after the name, the customer and the
	visibility of the project are settled there. Those have a fingerprint of their own (`_update`), so a field that
	cannot go holds none of them up.

	Nothing is asked while the mapping holds the fingerprint of the fields as they are in ERPNext. Otherwise the list
	of Kimai, read once per run, says what differs, and nothing is sent when nothing does. With "Change in Kimai" off
	the fields of a project that was there before wait like a changed name; one the sync created gets those that never
	went, in this run or a later one, as they belong to the create (`project_fields.Sent.due`).

	A field that cannot go is left out of the request and told once, the rest is sent (`_send_fields`). The note then
	stays, refused, with a checksum of what the rules hold back, so that it is told again only when that is another
	field, value or reason. The mapping gets the fingerprint all the same, as nothing more can be sent, and no later
	run asks Kimai, until a value changes in ERPNext. Only where Kimai has to change, because the token lacks a right or
	the number is taken there, the mapping names these fields (`project_fields.Sent.waiting`) and every run looks at the list again.
	Once Kimai changed only they go, and what was sent before stays as Kimai holds it (`still_due`). The mark
	is on the mapping and not on the note, since another refusal of the project may take the place of this one there."""
	from frappe import _

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import REFUSED

	kind, record, kimai_id = note.kind, note.record, state.fields
	groups = site.project_field_groups(state.company)
	source = project_sources.sources([record]).get(record)
	if source is None:
		# Deleted at this moment; the note of its delete hides it.
		_forget_note(note)
		return Outcome(kind, record, SKIPPED, RECORD_GONE)
	try:
		target = project_fields.wanted(source, groups)
		digests = project_fields.digests(source, groups)
	except rules.SyncRuleError as error:
		return _refuse(state.company, kind, record, note, error.code, {"source": repr(source)})
	stored = project_fields.Sent.read(mapping_site.fields_sent(state.company, kimai_id))
	sent = stored.for_groups(groups)
	settled = sent.covers(digests)
	waited = sent.waiting.intersection(dict(target.values))
	due = sent.due(target)
	if settled and sent != stored:
		# A group was switched off since, or on again. What is on was sent as it is, and what the note says may be about
		# the other one.
		mapping_site.note_fields_sent(state.company, kimai_id, str(sent))
		if not waited:
			_forget_note(note)
			return Outcome(kind, record, SKIPPED, UNCHANGED)
	if settled and not waited:
		if note.state == REFUSED and note.error_code in _FIELD_CODES:
			return Outcome(kind, record, SKIPPED, REFUSED_UNCHANGED)
		_forget_note(note)
		return Outcome(kind, record, SKIPPED, UNCHANGED)
	may_change = site.sync_action(state.company, settings_rules.SYNC_UPDATE)

	# Whether Kimai refused this very number before, and not the one the project had then.
	refused = bool(sent.taken) and sent.taken == target.number_mark

	def planned(sent, taken: bool):
		found = project_fields.plan(target, held, numbers, ask_taken=not taken)
		return project_fields.next_step(found, target, digests, sent, may_change)

	fingerprint = target.fingerprint
	about = {"kimai_id": kimai_id, "fields": fingerprint}
	gone = rules.refusal_fingerprint(kind, KIMAI_RECORD_GONE, about)
	held_back = not due and not may_change
	off = rules.refusal_fingerprint(kind, FIELDS_SWITCHED_OFF, about)
	if held_back and (note.state, note.error_code, note.sent_fingerprint) == (
		REFUSED,
		FIELDS_SWITCHED_OFF,
		off,
	):
		return Outcome(kind, record, SKIPPED, REFUSED_UNCHANGED)

	refusals: list[tuple[list, KimaiError]] = []
	try:
		held = _project_in_kimai(state, kimai_id)
		if held is None:
			# Told once, and looked for again by every run: a project the token could not see for a while is back
			# without a change in ERPNext.
			return _refuse(state.company, kind, record, note, KIMAI_RECORD_GONE, about)
		numbers = project_fields.numbers_held(_listed(state, kind))
		step = planned(sent, refused)
		plan = step.plan
		blocked, told = _said_of_fields(note, step)
		if told and (step.waits or (settled and not plan.changes)):
			# What waited for Kimai or for the switch still does, and the rest was sent before or refused as it is.
			return Outcome(kind, record, SKIPPED, REFUSED_UNCHANGED)
		if step.waits and held_back:
			return _refuse(state.company, kind, record, note, FIELDS_SWITCHED_OFF, about)
		if plan.changes:
			if _left(state, kind):
				return _left_out(kind, record)
			held = _send_fields(state, kimai_id, record, plan, refusals)
	except KimaiError as error:
		if kind in state.lists:
			return _change_failed(state, note, kimai_id, error, fingerprint, gone)
		# Without the list the fields of no project can be compared, as with a record to create (`_send`).
		state.stopped, state.stopped_text = error.code.value, _describe(state, kind, error)
		return _pending(state.company, kind, record, note, state.stopped, state.stopped_text)
	except _NotConfigured as error:
		return _outage(state, note, error.code, sync_result.run_text(error.code, _))

	number = project_fields.Field.NUMBER
	taken = refused
	if plan.taken and any(number in fields and number in error.fields for fields, error in refusals):
		# Asked, Kimai allows no second project of this number. It waits, and Kimai is not asked again.
		taken = True
		refusals = [one for one in refusals if number not in one[0]]
	after = planned(sent, taken)
	cannot = after.plan.blocked
	named = {field for fields, _error in refusals for field in fields}
	lost = [one.field for one in after.plan.changes if one.field not in named]
	switched = {one.field for one in step.waits}
	waiting = {one.field for one in cannot if one.reason in project_fields.KIMAI_DECIDES}
	# What the create still owes: what this run did not look at, what could not go and what Kimai did not store.
	owed = due & ((due - step.looked) | {one.field for one in cannot} | named | set(lost))
	# A group with a value that waits for the switch keeps the checksum it had, so that it counts as changed.
	stands = digests | {field.group: sent.groups[field.group] for field in switched}
	kept = sent.renewed(
		stands, waiting | (switched & sent.waiting), owed, taken=target.number_mark if taken else ""
	)
	mapping_site.note_fields_sent(state.company, kimai_id, str(kept))
	# What the next run finds when nothing changes until then.
	blocked, told = _said_of_fields(note, planned(kept, taken))
	failed = [] if told else [(one.reason, None) for one in cannot]
	failed += [
		(FIELD_REFUSED, sync_result.fields_refused_text(fields, error.detail, _))
		for fields, error in refusals
	]
	if lost:
		failed.append((FIELD_NOT_STORED, sync_result.fields_not_stored_text(lost, _)))
	if switched and not told:
		failed.append((FIELDS_SWITCHED_OFF, None))
	codes = [one.reason for one in cannot] + [code for code, _text in failed]
	if switched and not owed:
		# Nothing goes any more before the switch is on, and no run asks Kimai until then.
		_mark(state.company, kind, record, note, REFUSED, FIELDS_SWITCHED_OFF, off)
	elif codes or switched:
		codes = codes or [FIELDS_SWITCHED_OFF]
		_mark(state.company, kind, record, note, REFUSED, codes[0], blocked)
	else:
		_forget_note(note)
	# One outcome for each reason: a reason may be that of two fields, the start and the end for instance.
	state.along.extend(
		Outcome(kind, record, FAILED, code, text or sync_result.record_text(code, _))
		for code, text in dict.fromkeys(failed)
	)
	if state.along:
		return state.along.pop()
	return Outcome(kind, record, SKIPPED, REFUSED_UNCHANGED if codes or switched else UNCHANGED)


def _said_of_fields(note, step) -> tuple[str, bool]:
	"""The checksum of what a note says of the fields that do not go, and whether the note says that already."""
	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import REFUSED

	said = {"blocked": [(one.field, str(one.value), one.reason) for one in step.plan.blocked]}
	if step.waits:
		said["waits"] = [(one.field, str(one.new)) for one in step.waits]
		# The group of what waits counts as changed, so what Kimai refused or did not keep would be sent by every run.
		said["undone"] = [(one.field, str(one.new)) for one in step.plan.changes]
	fingerprint = rules.refusal_fingerprint(rules.Kind.PROJECT, FIELD_REFUSED, said)
	told = (
		note.state == REFUSED
		and note.error_code in (*_FIELD_CODES, FIELDS_SWITCHED_OFF)
		and note.sent_fingerprint == fingerprint
	)
	return fingerprint, told


def _send_fields(state: _State, kimai_id: int, record: str, plan, refusals: list):
	"""Send the fields of a project that may go, and answer the project as Kimai holds it then. Kimai takes all fields
	of a request or none, so after a refusal each part goes alone (Plan.parts), as a number another project has does from
	the start (Plan.apart); the parts Kimai refuses even so are
	added to `refusals`, each with its fields and the answer. What Kimai took is counted once as a change of the
	project (`_State.along`), also when a later part ends at an outage."""
	client, kind = _client(state), rules.Kind.PROJECT
	held = _project_in_kimai(state, kimai_id)
	changed = {change.field for change in plan.changes}

	def send(fields) -> None:
		nonlocal held
		held = client.change_project_fields(kimai_id, fields)
		# In its place in the list, so that the next project of the run meets the numbers that are taken by now.
		records = _listed(state, kind)
		records[:] = [held if listed.id == kimai_id else listed for listed in records]
		if not state.along:
			state.along.append(Outcome(kind, record, UPDATED))

	parts = plan.parts
	if len(parts) > 1:
		try:
			send(plan.send)
			parts = ()
		except KimaiError as error:
			if error.code is not ErrorCode.RECORD_REFUSED:
				raise
	for part in (*parts, *([plan.apart] if plan.apart else [])):
		try:
			send(part)
		except KimaiError as error:
			if error.code is not ErrorCode.RECORD_REFUSED:
				raise
			# All of the part, whichever of them Kimai names: none of them went.
			refusals.append(([field for field in part if field in changed], error))
	return held


def _with_fields(done: list[Outcome], fields: list[Outcome]) -> list[Outcome]:
	"""What became of a project, given what the run did with its name, its customer and its visibility (the last of
	`done`) and with its fields. A project counts once for what Kimai took of it, as created or taken over where it
	was; one of which nothing but the fields was sent counts as updated."""
	if done[-1].result == SKIPPED:
		return [*done[:-1], *fields]
	return [*done, *(one for one in fields if one.result not in (UPDATED, SKIPPED))]


def _project_in_kimai(state: _State, kimai_id: int):
	"""A project as the list of Kimai holds it, or None. A list read earlier in the run is read once more for one that
	is not in it: a person may have mapped a project that is newer than the list. Once a run, however many are missing,
	or a run whose token no longer sees many of them would spend its time on the list alone."""
	kind = rules.Kind.PROJECT
	read_before = kind in state.lists

	def listed():
		return next((one for one in _listed(state, kind) if one.id == kimai_id), None)

	found = listed()
	if found is None and read_before and not state.projects_read_again:
		state.projects_read_again = True
		del state.lists[kind]
		found = listed()
	return found


def _refuse(
	company: str,
	kind: str,
	record: str,
	note,
	code: str,
	facts: dict,
	*,
	text: str | None = None,
	fingerprint: str | None = None,
	again: bool = False,
) -> Outcome:
	"""A record that is refused, by a rule of the app or by Kimai: it is not sent, its note is set to refused with
	the code and the fingerprint of the refusal, and the outcome is a failed one with the sentence of the reason.
	The fingerprint is the one given, that of the values to send, or one of the code and `facts`
	(rules.refusal_fingerprint).

	A note that holds this very refusal already was reported by the run that set it: the outcome then is a
	skipped one, which no log lists, and nothing is written; unless a person asked for the record (`again`), who
	is told the reason once more. A record without a note, a customer that went ahead of a project, gets one
	here, so that its refusal is known to the next run as well."""
	from frappe import _

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import REFUSED

	fingerprint = fingerprint or rules.refusal_fingerprint(kind, code, facts)
	if (
		not again
		and note
		and (note.state, note.error_code, note.sent_fingerprint) == (REFUSED, code, fingerprint)
	):
		return Outcome(kind, record, SKIPPED, REFUSED_UNCHANGED)
	_mark(company, kind, record, note, REFUSED, code, fingerprint)
	return Outcome(kind, record, FAILED, code, text or sync_result.record_text(code, _))


def _pending(company: str, kind: str, record: str, note, code: str, text: str | None = None) -> Outcome:
	"""A record that was not sent for a reason that says nothing about it: its note stays, or becomes, pending
	with the code of the reason, the next run tries again, and the outcome is a failed one with the sentence of
	the reason. A customer that went ahead of a project without a note gets none for it.

	A note that is refused is left as it is: every run looks at it again anyway, and its code and its checksum are
	what keeps the refusal from being reported a second time once Kimai answers again."""
	from frappe import _

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import PENDING, REFUSED

	if note and note.state != REFUSED:
		_mark(company, kind, record, note, PENDING, code)
	return Outcome(kind, record, FAILED, code, text or sync_result.record_text(code, _))


def _mark(
	company: str, kind: str, record: str, note, state: str, code: str, fingerprint: str | None = None
) -> None:
	"""Write the state of a note with the code of its reason, and the fingerprint of a refusal, when they are not
	what the note holds already; without a note, write one. The number of saves on the note is left alone."""
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import DOCTYPE, UPSERT

	values = {"state": state, "error_code": code, "sent_fingerprint": fingerprint}
	if note is None:
		frappe.get_doc(
			{
				"doctype": DOCTYPE,
				"company": company,
				"provider": KIMAI,
				"connection_id": site.connection(company).connection_id,
				"kind": kind,
				"record": record,
				"action": UPSERT,
				**values,
			}
		).insert(ignore_permissions=True, ignore_if_duplicate=True)
		return
	if all(note.get(fieldname) == value for fieldname, value in values.items()):
		return
	frappe.db.set_value(DOCTYPE, note.name, values, update_modified=False)


def _candidates(kind: str, records: list, customer: int | None = None) -> list:
	"""The records of Kimai a record of ERPNext of this kind may take over. For an Activity Type only the global
	activities, those without a project: the client asks for them alone (KimaiClient.activities), and a row of a
	project that an answer holds all the same is passed over here. For a project only the projects of its own
	customer in Kimai (`customer`): a project of the same name under another customer is another project."""
	if kind == rules.Kind.ACTIVITY:
		return [record for record in records if record.project is None]
	if kind == rules.Kind.PROJECT:
		return [record for record in records if record.customer == customer]
	return records


def _client(state: _State):
	"""The client of the run, built from the connection the first time a note needs it."""
	import frappe

	if state.client is None:
		if site.migration_pending():
			# The client refuses this as well, but its sentence would read as one about the connection here.
			raise _NotConfigured(MIGRATION_PENDING)
		try:
			state.client = site.client(state.company)
		except frappe.ValidationError:
			frappe.clear_messages()
			raise _NotConfigured from None
	return state.client


def _listed(state: _State, kind: str) -> list:
	"""The records of a kind in Kimai, read once per run."""
	if kind not in state.lists:
		state.lists[kind] = list(getattr(_client(state), CLIENT_CALLS[kind][0])())
	return state.lists[kind]


def _kimai_ids_of(company: str, kind: str, record: str) -> list[int]:
	"""The Kimai ids the mappings of the kind give for a record of ERPNext: one as a rule, several when a person
	mapped several records of Kimai to it."""
	import frappe

	return frappe.get_all(
		mapping_site.DOCTYPE,
		filters={"company": company, "kind": kind, "target": record},
		pluck="kimai_id",
		order_by="kimai_id asc",
	)


def _mapped_ids(company: str, kind: str) -> set[int]:
	"""The Kimai ids the mappings of the kind in this connection name, read anew for each note: a mapping this run wrote, or
	one a person saved meanwhile, takes its record of Kimai out of the ones to take over."""
	import frappe

	return set(
		frappe.get_all(mapping_site.DOCTYPE, filters={"company": company, "kind": kind}, pluck="kimai_id")
	)


def _forget_note(note) -> None:
	"""Delete a note for good, unless its record was saved again since the run read the note: every such save
	raises the number on the note (stempelwerk.sync.hooks.note), and the run read the values of the record after
	the note, so a higher number may stand for values Kimai did not get. The note then stays for the next run. The
	number is read with a lock on the row: a save that is counting at this moment is waited for.

	No copy is kept as a Deleted Document: a note is the app's own bookkeeping, and a copy per synced record would
	only pile up."""
	import frappe

	from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import DOCTYPE

	now = frappe.db.get_value(DOCTYPE, note.name, ["name", "changes"], as_dict=True, for_update=True)
	if not now or (now.changes or 0) != (note.changes or 0):
		return
	frappe.delete_doc(DOCTYPE, note.name, ignore_permissions=True, force=True, delete_permanently=True)
