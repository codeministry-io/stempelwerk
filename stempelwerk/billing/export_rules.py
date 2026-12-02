"""The rules of the export mark in Kimai, without a Frappe import, so every decision is tested without a bench.

stempelwerk.billing.export does the reading and writing; this module decides:

- which Timesheets of an invoice stand for a Kimai entry (`app_timesheets`, `targets`): only those with a Kimai id
  the app itself wrote. An invoice without one is none of the app's business and costs no request.
- which state an entry must have in Kimai (`wanted_exported`): exported exactly while its Timesheet is listed on a
  submitted invoice that is no credit note. The state is derived from the invoices at the moment Kimai is asked,
  never remembered from the event that asked, so the pending flag on the Timesheet needs no direction of its own: it
  means "make Kimai show the derived state", which is "mark" after a submit and "release" after a cancel.
- how one attempt ended (`succeeded`, `failed`, `unattempted`): done, already in that state, entry gone in Kimai
  (nothing left to mark, so not pending, but reported), or pending with the stable code of the reason, to be tried
  again by the next fetch. Only a deleted entry is final; every other failure keeps the obligation (fail closed).
- what a round reports (`summarise`, `details`).

A credit note (Sales Invoice with is_return) never changes the mark. ERPNext lets it clear `sales_invoice` on the
time logs of the invoice it returns (erpnext/accounts/doctype/sales_invoice/sales_invoice.py:596 and :971-990 at
v16.61.0), but the returned invoice stays submitted and lists the Timesheets, so the reader of
stempelwerk.billing.site still sees them as billed. A credit note may be partial or a price correction; whether the
work is to be billed again is a person's decision, made by cancelling the invoice, not one the app guesses.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from stempelwerk.kimai.fetch_result import Detail, Reason
from stempelwerk.timesheet_fields import parse_kimai_id

# The codes of an attempt that sent no request because the settings allow none at that moment.
SETTINGS_DISABLED = "settings_disabled"
SETTINGS_INCOMPLETE = "settings_incomplete"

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
	"""One Timesheet, the Kimai entry it stands for and the export mark that entry must have."""

	timesheet: str
	entry_id: int
	exported: bool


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


def _kimai_id(stored: object) -> int | None:
	try:
		return parse_kimai_id(stored)
	except ValueError:
		return None


def app_timesheets(rows: Iterable[tuple[str | None, str | None]]) -> tuple[str, ...]:
	"""The names of the listed Timesheets, given as (Timesheet, stored Kimai id), that carry a Kimai id the app
	wrote, each once and in name order. A value the app would not have written cannot be told apart from one a
	person keyed, so it is left alone."""
	return tuple(sorted({name for name, stored in rows if name and _kimai_id(stored) is not None}))


def wanted_exported(listings: Iterable[tuple[int, bool]]) -> bool:
	"""Whether an entry must be exported in Kimai, from the (docstatus, is_return) of every invoice that lists its
	Timesheet: only a submitted invoice that is no credit note bills it."""
	return any(docstatus == 1 and not is_return for docstatus, is_return in listings)


def targets(
	rows: Iterable[tuple[str, str | None]], listings: Iterable[tuple[str, int, bool]]
) -> tuple[Target, ...]:
	"""The targets of the Timesheets given as (Timesheet, stored Kimai id), each with the state its invoices, given
	as (Timesheet, docstatus, is_return), ask for; in name order, each once. The fetch hands in every Timesheet
	whose flag is pending, which is exactly what it must retry."""
	by_timesheet: dict[str, list[tuple[int, bool]]] = {}
	for name, docstatus, is_return in listings:
		by_timesheet.setdefault(name, []).append((docstatus, bool(is_return)))
	ids = {name: _kimai_id(stored) for name, stored in rows}
	return tuple(
		Target(name, ids[name], wanted_exported(by_timesheet.get(name, ())))
		for name in sorted(ids)
		if ids[name] is not None
	)


def _checked(code: object) -> str:
	if not (isinstance(code, str) and _CODE.fullmatch(code)):
		raise ValueError(f"the code of an attempt must be a stable lower-case code, got {code!r}")
	return code


def succeeded(target: Target, *, changed: bool) -> Attempt:
	"""Kimai answered: the mark was toggled, or the entry had the wanted state already."""
	outcome = Outcome.DONE if changed else Outcome.ALREADY
	return Attempt(target, outcome, outcome.value)


def failed(target: Target, code: str) -> Attempt:
	"""The client raised KimaiError with this code. A deleted entry has no mark left to set; anything else, a lost
	connection, a server error, a missing permission or a mark someone toggled at the same moment, is tried again."""
	if _checked(code) == ENTRY_GONE:
		return Attempt(target, Outcome.GONE, ENTRY_GONE)
	return Attempt(target, Outcome.PENDING, code)


def unattempted(target: Target, code: str) -> Attempt:
	"""No request was sent, because of the settings or because the round stopped at an unreachable Kimai."""
	return Attempt(target, Outcome.PENDING, _checked(code))


def ends_round(attempt: Attempt) -> bool:
	"""Whether the round stops after this attempt and leaves the remaining targets pending with its code."""
	return attempt.outcome is Outcome.PENDING and attempt.code in TRANSPORT_CODES


@dataclass(frozen=True, slots=True)
class Summary:
	"""What one round did, for the notice to the person and the fetch log."""

	done: int
	already: int
	gone: int
	to_mark: int
	to_release: int

	@property
	def pending(self) -> int:
		return self.to_mark + self.to_release

	@property
	def settled(self) -> int:
		return self.done + self.already + self.gone

	@property
	def needs_notice(self) -> bool:
		return bool(self.pending or self.gone)


def summarise(attempts: Iterable[Attempt]) -> Summary:
	attempts = tuple(attempts)

	def count(outcome: Outcome, exported: bool | None = None) -> int:
		return sum(
			attempt.outcome is outcome and exported in (None, attempt.target.exported) for attempt in attempts
		)

	return Summary(
		done=count(Outcome.DONE),
		already=count(Outcome.ALREADY),
		gone=count(Outcome.GONE),
		to_mark=count(Outcome.PENDING, True),
		to_release=count(Outcome.PENDING, False),
	)


def details(attempts: Iterable[Attempt]) -> tuple[Detail, ...]:
	"""One detail of the fetch log per entry that is still pending or that is gone in Kimai: its id and the stable
	code, never a text of Kimai, which might echo a request."""
	found = []
	for attempt in attempts:
		if attempt.outcome is Outcome.GONE:
			text = f"{ENTRY_GONE}: the entry no longer exists in Kimai, so its export mark is settled"
		elif attempt.outcome is Outcome.PENDING:
			wanted = "marked as exported" if attempt.target.exported else "released"
			text = f"{attempt.code}: not yet {wanted} in Kimai; the next fetch tries again"
		else:
			continue
		found.append(Detail(attempt.target.entry_id, Reason.EXPORT, text))
	return tuple(found)
