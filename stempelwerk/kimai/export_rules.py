"""The rules of the export mark in Kimai, without a Frappe import, so every decision is tested without a bench.

stempelwerk.kimai.export does the reading and writing; this module decides:

- which Timesheets stand for a Kimai entry that is to be marked (`targets`): those whose mark is pending and that
  carry a Kimai id the app itself wrote. A value the app would not have written cannot be told apart from one a
  person keyed, so it costs no request.
- how one attempt ended (`succeeded`, `failed`, `unattempted`, `locked`): done, already marked, entry gone in Kimai
  (nothing left to mark, so not pending, but reported), or pending with the stable code of the reason, to be tried
  again by the next fetch. Only a deleted entry is final; every other failure keeps the obligation (fail closed).
- whether a round goes on after an attempt (`ends_round`).
- what a round reports (`summarise`, `details`).
- whether deleting a Timesheet asks Kimai to take the mark back (`release_target`), and whether a failure of that
  request still leaves the entry without a mark (`released`).

A round has one direction: an entry whose Timesheet is stored is exported. The pending flag on the Timesheet means
"Kimai does not show the mark yet", and nothing else is derived or remembered. The mark is taken back in one place
only, when the Timesheet is deleted, and that needs no flag: the delete waits for Kimai's answer.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from stempelwerk.kimai.fetch_result import Detail, Reason
from stempelwerk.timesheet_fields import parse_kimai_id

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
# The client's codes of a request that got no answer at all: the next request would wait for the same Kimai, so the
# round stops and leaves the rest pending instead of waiting out one timeout per entry.
TRANSPORT_CODES = frozenset({"unreachable", "timeout", "tls", "insecure_address"})

# A stable code, as the client's ErrorCode writes them.
_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}")


class Outcome(StrEnum):
	"""How one attempt ended, as a stable value."""

	DONE = "done"
	ALREADY = "already"
	GONE = "entry_gone"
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


def unattempted(target: Target, code: str) -> Attempt:
	"""No request was sent: the round stopped at an unreachable Kimai, or the entry's lock could not be had."""
	return Attempt(target, Outcome.PENDING, _checked(code))


def ends_round(attempt: Attempt) -> bool:
	"""Whether the round stops after this attempt and leaves the remaining targets pending with its code."""
	return attempt.outcome is Outcome.PENDING and attempt.code in TRANSPORT_CODES


def locked(attempt: Attempt) -> Attempt:
	"""The attempt as it stands when its Timesheet could not be locked in time to write the flag: the flag stays set,
	and the next round asks Kimai again."""
	return Attempt(attempt.target, Outcome.PENDING, LOCKED)


@dataclass(frozen=True, slots=True)
class Summary:
	"""What one round did, for the counters of the fetch."""

	done: int
	already: int
	gone: int
	pending: int

	@property
	def marked(self) -> int:
		return self.done + self.already

	@property
	def settled(self) -> int:
		return self.done + self.already + self.gone


def summarise(attempts: Iterable[Attempt]) -> Summary:
	attempts = tuple(attempts)

	def count(outcome: Outcome) -> int:
		return sum(attempt.outcome is outcome for attempt in attempts)

	return Summary(
		done=count(Outcome.DONE),
		already=count(Outcome.ALREADY),
		gone=count(Outcome.GONE),
		pending=count(Outcome.PENDING),
	)


def details(attempts: Iterable[Attempt]) -> tuple[Detail, ...]:
	"""One detail of the fetch log per entry that is still pending or that is gone in Kimai: its id and the stable
	code, never a text of Kimai, which might echo a request."""
	found = []
	for attempt in attempts:
		if attempt.outcome is Outcome.GONE:
			text = f"{ENTRY_GONE}: the entry no longer exists in Kimai, so its export mark is settled"
		elif attempt.outcome is Outcome.PENDING:
			text = f"{attempt.code}: not yet marked as exported in Kimai; the next fetch tries again"
		else:
			continue
		found.append(Detail(attempt.target.entry_id, Reason.EXPORT, text))
	return tuple(found)
