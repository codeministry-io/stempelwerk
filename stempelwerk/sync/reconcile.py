"""The reconciliation of one connection on the site: it reads the customers, projects and activity types of ERPNext and of Kimai,
asks the rules for the plan (stempelwerk.sync.reconcile_rules) and carries the plan out: a record whose name exactly
one free record of Kimai has is mapped to it, and a record Kimai lacks is created there.

It is no second sync. Every record of the plan goes the way a noted record without a mapping goes in the run
(stempelwerk.sync.run, `_send`): the record of Kimai of its name that no mapping names is taken over, or one is
created, the mapping is written by the mapping's own code, and the run's guard around one record, its failures, its
end at a refused token or at three missing permissions in a row and its record in the Kimai Sync Log are the run's
own functions, called here. A record whose create Kimai refuses with the errors of its form gets the note of a
refused record, as in the run; a record of the plan that was noted by a save loses its note once it is mapped.

What the reconciliation adds is the plan. The run decides record by record and creates where it finds no free
namesake; the reconciliation compares both sides as a whole first, so it can leave open what the names do not say
with certainty, and a person can look at the plan before it is carried out (`plan`). Carrying out reads both sides
again, under the lock of the sync, and does what that reading says: a run cannot start in between, and no run is
under way.

A plan of the site is a part of what the rules find: of each list the first rows, as many as an answer lists
(stempelwerk.api_contract.MAX_SYNC_ROWS, reconcile_rules.Plan.first). What is shown, what the checksum names and
what is carried out are these rows and no other; a site with more records is reconciled plan by plan, each one
holding what the ones before it left.

It heeds the connection like the run: a kind that is switched off takes no part, and its list is not even read
from Kimai; a record that is not released for the connection takes no part; with Create in Kimai off nothing is created. It
sends no change of a record Kimai holds, so the switches for changing and hiding say nothing here.

A reconciliation is carried out inside the request of the person who confirmed it, so its time is a share of the
time a request may take (`request_seconds`). The clock is read before every record; when the time is used up it
stops, and what it did not get to is offered by the next plan, since a record that is mapped is no longer part of
one. Reading Kimai fails as a whole: a list that cannot be read raises the error of the client before anything is
written.

Frappe is imported inside the functions, so the package stays importable without a bench."""

import dataclasses
import functools
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime

from stempelwerk import api_contract, company_restriction, settings_rules
from stempelwerk.api_contract import SyncConfirmed, SyncFailure, SyncKind, SyncPlan, SyncRow
from stempelwerk.kimai import site
from stempelwerk.kimai.client import MASK
from stempelwerk.sync import reconcile_rules, rules, run
from stempelwerk.sync.reconcile_rules import Held, Plan, Record, Row, Side
from stempelwerk.sync.result import FAILED, TIME_BUDGET, Outcome, Result

# How long a request may take when the site says nothing else: the timeout bench gives the web workers and the
# proxy before them (`http_timeout`, 120 seconds in bench/config/supervisor.py:47 and
# bench/config/templates/nginx.conf:99 at bench 5.31.1), which Frappe reads from the same key of the site's
# configuration (frappe/database/database.py:1699 at v16.61.0).
REQUEST_SECONDS = 120


@dataclass(frozen=True, slots=True)
class _Read:
	"""Both sides as they were read: the plan, and the state of a run that holds the client and the lists of Kimai
	the plan was made from, so that carrying it out reads no list a second time."""

	plan: Plan
	state: object


def request_seconds() -> float:
	"""The seconds a request of this site may take (REQUEST_SECONDS unless the site sets `http_timeout`)."""
	import frappe

	return float(frappe.conf.get("http_timeout") or REQUEST_SECONDS)


def plan(company: str) -> Plan:
	"""What a reconciliation would do now: the part of it one confirmation carries out. It reads ERPNext and asks
	Kimai for the lists of the kinds that take part, and writes nothing, on the site or in Kimai. Settings without
	an address or a token are refused with the sentence of the connection (stempelwerk.kimai.site.client); a Kimai
	that cannot be read raises the error of the client."""
	return _read(company).plan


def shown(company: str) -> SyncPlan:
	"""The plan as the form of the connection shows it (stempelwerk.api_contract.SyncPlan): the checksum that names
	it and per kind its three lists, each row left open with the sentence of its reason, and how many rows each
	list leaves for the plans after it. A name that holds the API
	token is not answered, on either side: the mask of the client stands in its place."""
	from frappe import _

	found = plan(company)
	token = run.configured_token(company)

	def clean(text: object) -> object:
		return MASK if token and isinstance(text, str) and token in text else text

	def row(one: Row) -> SyncRow:
		return SyncRow(
			record=clean(one.record),
			name=clean(one.name),
			kimai_id=one.kimai_id,
			kimai_name=clean(one.kimai_name),
			kimai_customer=one.kimai_customer,
			hidden=one.hidden,
			reason=one.reason,
			text=reconcile_rules.reason_text(one.reason, _) if one.reason else None,
		)

	return SyncPlan(
		plan=found.digest,
		kinds=tuple(
			SyncKind(
				kind=one.kind.value,
				takes_part=one.takes_part,
				map=tuple(row(each) for each in one.map),
				create=tuple(row(each) for each in one.create),
				open=tuple(row(each) for each in one.open),
				left=one.left,
			)
			for one in found.kinds
		),
	)


def carry_out(company: str) -> Result | None:
	"""Read both sides, make the plan and carry it out, under the lock of the sync, as a confirmation does that
	names the plan of this moment; answer what became of each record, or None when a run or another
	reconciliation holds the lock, in which case nothing was read or written. One record of the Kimai Sync Log is
	written when something was mapped, created or failed, as for a run."""
	return _locked(company, None)[1]


def confirm(company: str, named: str) -> SyncConfirmed:
	"""Carry out the plan a person looked at and confirmed, named by its checksum (Plan.digest), and answer what
	became of it (stempelwerk.api_contract.SyncConfirmed).

	The plan is made anew under the lock, from both sides as they are now, and carried out only when its checksum
	is the one named: then what is written is what was shown, row for row, since the plan holds no row its answer
	did not list. When a record of the plan, a mapping or a setting changed in
	between, the plans differ, nothing is written, and the person is asked to look again. While a run holds the
	lock nothing is read or written either. A text that holds the API token is withheld as in the sync log."""
	from frappe import _

	status, result = _locked(company, named)
	if status == "busy":
		return SyncConfirmed(
			status,
			message=_(
				"A run of the master data sync is under way, so nothing was written. Try again in a moment."
			),
		)
	if status == "stale":
		return SyncConfirmed(
			status,
			message=_(
				"The records of ERPNext or of Kimai, or the connection, changed since this plan was shown, so "
				"nothing was written. Look at the plan as it is now and confirm again."
			),
		)
	result = result.withholding(
		run.configured_token(company), _("Withheld, because the text contained the API token.")
	)
	return SyncConfirmed(
		status,
		mapped=result.mapped,
		created=result.created,
		failed=result.failed,
		stopped=result.stopped,
		message=result.error_message,
		failures=tuple(
			SyncFailure(one.kind, one.record, one.code, one.text)
			for one in result.outcomes
			if one.result == FAILED
		),
	)


def _locked(company: str, named: str | None) -> tuple[str, Result | None]:
	"""Under the lock of the sync: read both sides and carry the plan out, unless a checksum is named and the plan
	has another one. Answers how it went, as a state of api_contract.SYNC_STATES, and the result when the plan was
	carried out. Once the lock is free again, a run is queued for the notes that are there after the commit of
	the request (run.catch_up)."""
	import frappe

	# The lock outlives the request, however long the site lets one take (rules.lock_seconds).
	seconds = request_seconds()
	lock = frappe.cache.lock(run.lock_key(company), timeout=rules.lock_seconds([seconds]), blocking=False)
	if not lock.acquire():
		return "busy", None
	try:
		until = rules.deadline(run.clock(), seconds)
		read = _read(company)
		if named is not None and read.plan.digest != named:
			return "stale", None
		return "done", _carry_out(read, until)
	finally:
		run._release(lock)
		run._wake_waiting(company)
		# A record saved meanwhile queued a job that found this lock held and ended; its note waits.
		run.catch_up(company)


def _read(company: str) -> _Read:
	state = run._State(company)
	sides = {}
	for kind in rules.Kind:
		doctype = rules.doctype_of(kind)
		if not site.sync_on(company, doctype):
			# The mappings of a kind that takes no part are read all the same: a project is compared under the
			# customer of Kimai its customer is mapped to, whether customers go to Kimai or not.
			sides[kind] = Side(False, mapped=_mapped(company, kind))
			continue
		if state.client is None:
			state.client = site.client(company)
		sides[kind] = Side(True, _records(company, kind, doctype), _held(state, kind), _mapped(company, kind))
	found = reconcile_rules.plan(
		dataclasses.replace(sides[rules.Kind.CUSTOMER], elsewhere=site.customers_named_elsewhere(company)),
		sides[rules.Kind.PROJECT],
		sides[rules.Kind.ACTIVITY],
		create=site.sync_action(company, settings_rules.SYNC_CREATE),
	)
	# The bound is read here and nowhere after: what an answer lists and what is carried out are one plan.
	return _Read(found.first(api_contract.MAX_SYNC_ROWS), state)


def _records(company: str, kind: rules.Kind, doctype: str) -> tuple[Record, ...]:
	"""Every record of a DocType of ERPNext as the rules compare it, read with the fields the run reads of a noted
	record."""
	import frappe

	named = run.NAME_FIELDS[doctype]
	wanted = ["name", named, *run.USE_FIELDS[doctype]]
	if kind is rules.Kind.PROJECT:
		wanted += ["customer", "company"]
	releases = set(
		frappe.get_all(
			site.RELEASE, filters={"company": company, "reference_doctype": doctype}, pluck="reference_name"
		)
	)
	restricted = company_restriction.elsewhere(company) if kind is rules.Kind.CUSTOMER else set()
	return tuple(
		Record(
			record=row.name,
			name=row[named],
			in_use=rules.visible(
				kind, disabled=row.get("disabled"), status=row.get("status"), is_active=row.get("is_active")
			),
			released=settings_rules.is_released(
				release=row.name in releases,
				company=company,
				record_company=row.get("company"),
				restricted=row.name in restricted,
			),
			customer=row.get("customer") or None,
		)
		for row in frappe.get_all(doctype, fields=wanted)
	)


def _held(state, kind: rules.Kind) -> tuple[Held, ...]:
	"""The records of a kind as Kimai lists them, the hidden ones among them, each with the customer of a project
	or the project of an activity as its parent. A customer of a shared Kimai that belongs to another connection is
	left out: it is none this company could take over."""
	elsewhere = run._customers_elsewhere(state.company) if kind is rules.Kind.CUSTOMER else ()
	parent = {rules.Kind.PROJECT: "customer", rules.Kind.ACTIVITY: "project"}.get(kind, "")
	return tuple(
		Held(id=held.id, name=held.name, visible=held.visible, parent=getattr(held, parent, None))
		for held in run._listed(state, kind)
		if held.id not in elsewhere
	)


def _mapped(company: str, kind: rules.Kind) -> dict[int, str]:
	import frappe

	from stempelwerk.mapping import site as mapping_site

	rows = frappe.get_all(
		mapping_site.DOCTYPE, filters={"company": company, "kind": kind.value}, fields=["kimai_id", "target"]
	)
	return {row.kimai_id: row.target for row in rows}


def _rows(found: Plan) -> Iterator[tuple[str, Row]]:
	"""The records to carry out, in the order of the plan: customers before projects, and inside a kind the
	records to map before the ones to create."""
	for one in found.kinds:
		for row in (*one.map, *one.create):
			yield one.kind.value, row


def _carry_out(read: _Read, until: float) -> Result:
	import frappe
	from frappe import _

	started = datetime.now(UTC)
	state = read.state
	outcomes: list[Outcome] = []
	for kind, row in _rows(read.plan):
		if rules.out_of_time(run.clock(), until):
			state.stopped = TIME_BUDGET
			state.stopped_text = _(
				"The reconciliation used up the time of its request and stopped. Start it again for the records "
				"it did not get to."
			)
			break
		outcome = run._work_guarded(
			state, frappe._dict(kind=kind, record=row.record), functools.partial(_one, row=row)
		)
		outcomes.append(outcome)
		state.refusals = rules.refusals_in_a_row(state.refusals, state.denied, [outcome.code])
		state.denied.clear()
		# A plan a person waits for ends where the token lacks a permission; a run only leaves the call.
		if state.stopped is None and rules.refused_too_often(state.refusals):
			state.stopped, state.stopped_text = outcome.code, outcome.text
		if state.stopped is not None:
			break
	result = Result(
		outcomes=tuple(outcomes),
		stopped=state.stopped,
		stopped_text=state.stopped_text,
		started=started,
		finished=datetime.now(UTC),
	)
	result = dataclasses.replace(result, open=run._open(state.company))
	run._store(state.company, result)
	return result


def _one(state, note, *, row: Row) -> Outcome:
	"""One record of the plan, by the steps of the run for a record without a mapping. A project goes under the
	customer of Kimai its customer is mapped to by now, which the plan carried out before it; without that one
	mapping it is not sent, and neither when the mapping names another customer of Kimai than the plan showed for
	the project, which only a mapping made by hand at this very moment brings about, or when that customer stands in
	the list of another connection.

	The record is sent whatever its note says: a person asked for it, so a refusal the run would not repeat is
	tried again and reported again (`again` of run._send). The note a save left for the record is the note of
	this attempt as well: a refusal is written to it, so the run behind the reconciliation knows it and neither
	sends the same values once more nor reports them a second time, and an outage leaves a refused note refused.
	Once the record is mapped its note has nothing left to say and is taken away, unless the record was saved
	meanwhile (run._forget_note)."""
	kind, record = note.kind, note.record
	customer = None
	if kind == rules.Kind.PROJECT:
		mapped = run._kimai_ids_of(state.company, rules.Kind.CUSTOMER, row.customer)
		if len(mapped) != 1 or row.kimai_customer not in (None, mapped[0]):
			return run._pending(state.company, kind, record, None, run.CUSTOMER_NOT_SYNCED)
		if mapped[0] in site.customers_named_elsewhere(state.company):
			return run._pending(state.company, kind, record, None, run.CUSTOMER_ELSEWHERE)
		customer = mapped[0]
	return run._send(
		state,
		run._note_of(state.company, kind, record),
		kind,
		record,
		row.name,
		customer,
		show=False,
		again=True,
	)
