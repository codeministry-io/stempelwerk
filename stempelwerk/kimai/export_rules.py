"""The rules of the export mark in Kimai, without a Frappe import, so every decision is tested without a bench.

stempelwerk.kimai.export does the reading and writing; this module decides:

- which Timesheets stand for a Kimai entry that is to be marked (`targets`): those whose mark is pending and that
  carry a Kimai id the app itself wrote. A value the app would not have written cannot be told apart from one a
  person keyed, so it costs no request.
- whether Kimai still shows the entry a Timesheet was stored from (`stored_of`, `same_entry`): the mark locks an
  entry in Kimai and takes it out of the open set, so an entry edited since is not marked.
- how one attempt ended (`succeeded`, `failed`, `unattempted`, `locked`, `changed_in_kimai`): done, already marked,
  entry gone in Kimai (nothing left to mark, so not pending, but reported), entry changed in Kimai (not marked and
  not pending: it is in the open set, where the next fetch reads it), or pending with the stable code of the
  reason, to be tried again by the next fetch. Only a deleted entry is final; every other failure keeps the
  obligation (fail closed).
- whether a round goes on after an attempt (`refusals_in_a_row`, `ends_round`), what becomes of the entries a
  stopped round did not get to (`left_pending`), and where the next catch-up starts (`resume_after`).
- what a round reports (`summarise`, `details`).
- whether deleting a Timesheet asks Kimai to take the mark back (`release_target`), and whether a failure of that
  request still leaves the entry without a mark (`released`).

A round has one direction: an entry whose Timesheet is stored is exported. The pending flag on the Timesheet means
"Kimai does not show the mark yet", and nothing else is derived or remembered. The mark is taken back in one place
only, when the Timesheet is deleted, and that needs no flag: the delete waits for Kimai's answer.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, tzinfo
from enum import StrEnum

from stempelwerk.kimai.fetch_result import Detail, Reason
from stempelwerk.kimai.fetch_rules import local_naive
from stempelwerk.kimai.records import KimaiRecordError, parse_entry_values
from stempelwerk.timesheet_fields import (
	KimaiReferences,
	ReferencesError,
	description_digest,
	load_references,
	parse_kimai_id,
)

# The code of an attempt whose entry is left to another round: that round was asking Kimai about it at that moment.
BUSY = "busy"
# The code of an attempt that sent no request because the entry's lock could not be asked for at all: the cache
# that holds the locks did not answer. Unlike BUSY, no other round is known to be asking Kimai about the entry.
LOCK_UNAVAILABLE = "lock_unavailable"
# The code of an attempt whose flag is left set because the Timesheet row was locked by another transaction at the
# moment the flag was to be written: Kimai took the mark, and the next round only confirms it and writes the flag.
LOCKED = "locked"

# The code of an attempt that something no rule foresaw stopped, before or after Kimai was asked: the flag stays set,
# and the next round finds out what Kimai shows.
UNEXPECTED = "unexpected_error"

# The client's code of an entry deleted in Kimai (stempelwerk.kimai.client.ErrorCode.ENTRY_GONE).
ENTRY_GONE = "entry_gone"
# The code of an entry that Kimai shows with other values than its Timesheet was stored from.
ENTRY_CHANGED = "entry_changed"
# The client's codes of a request that got no answer at all: the next request would wait for the same Kimai, so the
# round stops and leaves the rest pending instead of waiting out one timeout per entry.
TRANSPORT_CODES = frozenset({"unreachable", "timeout", "tls", "insecure_address"})
# The client's code of an answer that is about the token and not about the entry: Kimai does not know the token
# (401). Every further entry would get the same answer, so the round stops at the first one.
REFUSED_CODES = frozenset({"token_refused"})
# The client's code of a call the role of the token's user lacks the permission for (403). Kimai decides it per
# entry, by its owner and the teams of the token's user (src/Voter/TimesheetVoter.php:155-163 at 2.74.0): a token
# that may export only its own entries is refused the entries of others and nothing else, so one refusal says
# nothing about the next entry and does not end a round.
PERMISSION_MISSING = "permission_missing"
# How many refused permissions in a row end a round (`refusals_in_a_row`, `ends_round`). A role that lacks the
# permission altogether is refused every entry, at two requests each, on every run, inside a queue job with a
# timeout: three in a row cost six short requests, as Kimai answers a refusal at once, and are taken for that
# role. Entries of others between a token's own ones seldom come three in a row without one Kimai takes, which
# starts the count again; where they do, the catch-up goes on behind the entry it stopped at (`resume_after`), so
# each entry behind them still gets its turn.
PERMISSION_REFUSALS = 3
# The code of the entries a round left because its time was up (stempelwerk.kimai.export.settle, `deadline`).
TIME_BUDGET = "time_budget"

# A stable code, as the client's ErrorCode writes them.
_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}")


class Outcome(StrEnum):
	"""How one attempt ended, as a stable value."""

	DONE = "done"
	ALREADY = "already"
	GONE = "entry_gone"
	CHANGED = "entry_changed"
	PENDING = "pending"


@dataclass(frozen=True, slots=True)
class Target:
	"""One Timesheet and the Kimai entry it stands for, which is to be marked as exported."""

	timesheet: str
	entry_id: int


@dataclass(frozen=True, slots=True)
class Attempt:
	"""One attempt at a target: its outcome and a stable code, the outcome's value or the reason it is pending."""

	target: Target
	outcome: Outcome
	code: str
	# The round had stopped before this entry's turn: nothing was asked about it, and the code is that of the stop.
	skipped: bool = False

	@property
	def settled(self) -> bool:
		"""Whether the pending flag of the Timesheet is cleared."""
		return self.outcome is not Outcome.PENDING

	@property
	def marked(self) -> bool:
		"""Whether Kimai shows the mark: it took it now or held it already."""
		return self.outcome in (Outcome.DONE, Outcome.ALREADY)


def _kimai_id(stored: object) -> int | None:
	try:
		return parse_kimai_id(stored)
	except ValueError:
		return None


def targets(rows: Iterable[tuple[str, str | None]]) -> tuple[Target, ...]:
	"""The targets of the pending Timesheets given as (Timesheet, stored Kimai id), in name order, each once. A
	Timesheet without a Kimai id the app wrote is no target."""
	ids = {name: _kimai_id(stored) for name, stored in rows}
	return tuple(Target(name, ids[name]) for name in sorted(ids) if ids[name] is not None)


def release_target(
	timesheet: str, stored_id: object, *, exported_at: object, pending: object
) -> Target | None:
	"""The entry whose export mark is taken back before this Timesheet is deleted, or None when Kimai is not asked.

	Kimai is asked when it took the app's mark at some time (`exported_at`) and when the mark is pending: Kimai may
	hold a pending mark the site could not write down, and the delete must not leave such an entry marked. The
	request reads the entry first and toggles only a mark that is there. A Timesheet with neither was never marked
	by the app, and one without a Kimai id the app wrote is not the app's: both are deleted without a request."""
	entry_id = _kimai_id(stored_id)
	if entry_id is None or not (exported_at or pending):
		return None
	return Target(timesheet, entry_id)


def released(code: str) -> bool:
	"""Whether a release that failed with this code of the client still leaves no mark behind: only an entry that
	no longer exists in Kimai does. After every other failure the entry may still be marked, so the Timesheet
	stays (fail closed)."""
	return code == ENTRY_GONE


def _checked(code: object) -> str:
	if not (isinstance(code, str) and _CODE.fullmatch(code)):
		raise ValueError(f"the code of an attempt must be a stable lower-case code, got {code!r}")
	return code


def succeeded(target: Target, *, changed: bool) -> Attempt:
	"""Kimai answered: the mark was set, or the entry was marked already."""
	outcome = Outcome.DONE if changed else Outcome.ALREADY
	return Attempt(target, outcome, outcome.value)


def failed(target: Target, code: str) -> Attempt:
	"""The attempt failed with this code, the client's when it raised KimaiError. A deleted entry has no mark left to
	set; anything else, a lost connection, a server error, a missing permission, a mark someone toggled at the same
	moment or an error no rule foresaw (UNEXPECTED), is tried again."""
	if _checked(code) == ENTRY_GONE:
		return Attempt(target, Outcome.GONE, ENTRY_GONE)
	return Attempt(target, Outcome.PENDING, code)


def changed_in_kimai(target: Target) -> Attempt:
	"""Kimai shows the entry unmarked and with other values than its Timesheet was stored from (`same_entry`), so
	no toggle was sent: the mark would lock in Kimai what the Timesheet does not hold, and no later fetch would read
	the entry again. The attempt is settled without a mark. The flag goes, so that the entry is expected in Kimai's
	open set like every unmarked one: the next read of it brings a draft up to date and flags it again, marks a
	submitted Timesheet stale, and removes a draft whose entry left the open set with the edit. Kept pending
	instead, the flag would only make every catch-up read the entry again and find the same difference, as the
	catch-up comes before the read that updates the Timesheet."""
	return Attempt(target, Outcome.CHANGED, ENTRY_CHANGED)


def unattempted(target: Target, code: str) -> Attempt:
	"""No request was sent for this entry although its turn came: its lock could not be had."""
	return Attempt(target, Outcome.PENDING, _checked(code))


def left_pending(target: Target, code: str) -> Attempt:
	"""An entry the round did not get to, because it had stopped: at an attempt that ends a round (`ends_round`,
	with that attempt's code) or because its time was up (TIME_BUDGET). No request was sent; the next fetch tries."""
	return Attempt(target, Outcome.PENDING, _checked(code), skipped=True)


def refusals_in_a_row(before: int, attempt: Attempt) -> int:
	"""How many attempts in a row, this one included, Kimai refused for a missing permission, given the count
	`before` it. Every other attempt starts the count again: a mark Kimai took shows that the token's role holds
	the permission for some entries, and any other answer is not about the permission."""
	if attempt.outcome is Outcome.PENDING and attempt.code == PERMISSION_MISSING:
		return before + 1
	return 0


def ends_round(attempt: Attempt, refusals: int = 0) -> bool:
	"""Whether the round stops after this attempt and leaves the remaining targets pending with its code: Kimai gave
	no answer at all (TRANSPORT_CODES), it refused the token (REFUSED_CODES), or it refused the permission for
	PERMISSION_REFUSALS entries in a row. `refusals` is the count of `refusals_in_a_row` after this attempt."""
	if attempt.outcome is not Outcome.PENDING:
		return False
	return attempt.code in TRANSPORT_CODES | REFUSED_CODES or refusals >= PERMISSION_REFUSALS


def resume_after(targets: Sequence[Target], after: object) -> tuple[Target, ...]:
	"""The targets in the order a round works them: in name order, starting behind the Timesheet `after`, the one
	the last round stopped at, and around to it. Without one, in name order from the start.

	A round that stops early would otherwise begin every time with the same entries and never reach the ones
	behind them: entries of other persons that Kimai refuses to the token would keep the token's own entries,
	which it may mark, pending for good, and so would a few entries that use up the time budget."""
	ordered = sorted(targets, key=lambda target: target.timesheet)
	if not isinstance(after, str):
		return tuple(ordered)
	behind = [target for target in ordered if target.timesheet > after]
	return (*behind, *(target for target in ordered if target.timesheet <= after))


def locked(attempt: Attempt) -> Attempt:
	"""The attempt as it stands when its Timesheet could not be locked in time to write the flag: the flag stays set,
	and the next round asks Kimai again."""
	return Attempt(attempt.target, Outcome.PENDING, LOCKED)


@dataclass(frozen=True, slots=True)
class Stored:
	"""What a Timesheet holds of its Kimai entry, as far as the single read of an entry can be held against it: the
	begin as the naive wall-clock time of the site, the first time of its one row, and the Kimai references."""

	from_time: datetime
	references: KimaiReferences


def stored_of(from_times: Sequence[object], references: object) -> Stored | None:
	"""The stored values of a Timesheet from the first times of its rows and the text of its references, or None
	when it is not the one row the app writes with references the app wrote. Such a Timesheet confirms no entry:
	the fetch rewrites a draft like that anyway (stempelwerk.kimai.fetch.stored_values)."""
	if len(from_times) != 1 or not isinstance(from_times[0], datetime):
		return None
	try:
		return Stored(from_times[0], load_references(references))
	except ReferencesError:
		return None


def same_entry(data: object, stored: Stored | None, zone: tzinfo) -> bool:
	"""Whether the entry Kimai answers a single read with (`data`, the decoded JSON of `GET /api/timesheets/{id}`)
	is still the one the Timesheet was stored from. `zone` is the site's, in which the Timesheet keeps its times.

	Compared is everything of the entry the Timesheet holds and the single read shows: the begin, the duration
	computed from begin, end and break and the one Kimai reports (which stand for the end), the ids of user,
	project and activity, the description by its digest, and that the entry is finished and billable, as every
	entry of the open set is. The customer is not in the single read (it belongs to the project), and the names are
	no part of the entry. An answer that cannot be read, a Timesheet without readable stored values and references
	without the digest of the description confirm nothing: the answer is False, and nothing is guessed."""
	if stored is None:
		return False
	try:
		entry = parse_entry_values(data)
	except KimaiRecordError:
		return False
	references = stored.references
	return (
		entry.end is not None
		and entry.billable
		and local_naive(entry.begin, zone) == stored.from_time
		and entry.duration == references.seconds
		and entry.reported_duration == references.reported_seconds
		and entry.user_id == references.user.id
		and entry.project_id == references.project.id
		and entry.activity_id == references.activity.id
		and references.description_digest == description_digest(entry.description)
	)


@dataclass(frozen=True, slots=True)
class Summary:
	"""What one round did, for the counters of the fetch."""

	done: int
	already: int
	gone: int
	pending: int
	# Entries left without the mark because Kimai shows them changed: their flag is cleared, so they are settled
	# like an entry that is gone, and not marked. The fetch counts them on their own (Counters.export_changed).
	changed: int = 0

	@property
	def marked(self) -> int:
		return self.done + self.already

	@property
	def settled(self) -> int:
		return self.done + self.already + self.gone + self.changed


def summarise(attempts: Iterable[Attempt]) -> Summary:
	attempts = tuple(attempts)

	def count(outcome: Outcome) -> int:
		return sum(attempt.outcome is outcome for attempt in attempts)

	return Summary(
		done=count(Outcome.DONE),
		already=count(Outcome.ALREADY),
		gone=count(Outcome.GONE),
		pending=count(Outcome.PENDING),
		changed=count(Outcome.CHANGED),
	)


def details(attempts: Iterable[Attempt]) -> tuple[Detail, ...]:
	"""One detail of the fetch log per entry that is still pending, that is gone in Kimai or that changed there: its
	id and the stable code, never a text of Kimai, which might echo a request. The entries a stopped round did not
	ask about share one detail per code, without an id."""
	found = []
	left: dict[str, int] = {}
	for attempt in attempts:
		if attempt.skipped:
			left[attempt.code] = left.get(attempt.code, 0) + 1
			continue
		if attempt.outcome is Outcome.GONE:
			text = f"{ENTRY_GONE}: the entry no longer exists in Kimai, so its export mark is settled"
		elif attempt.outcome is Outcome.CHANGED:
			text = f"{ENTRY_CHANGED}: changed in Kimai since it was stored, so it was not marked; the next fetch reads it again"
		elif attempt.outcome is Outcome.PENDING:
			text = f"{attempt.code}: not yet marked as exported in Kimai; the next fetch tries again"
		else:
			continue
		found.append(Detail(attempt.target.entry_id, Reason.EXPORT, text))
	# The entries a stopped round did not get to are counted as pending one by one and named in one row.
	for code, count in left.items():
		text = f"{code}: the round stopped; {count} more not asked about and still pending; the next fetch tries again"
		found.append(Detail(None, Reason.EXPORT, text))
	return tuple(found)
