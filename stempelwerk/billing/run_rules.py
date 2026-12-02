"""The rules of a billing run: the batch that creates one invoice draft per ready customer of a period.

A run is a record of what the batch did, kept so that its result list and its undo are still there after the page
is closed. This module decides everything about that record that needs no site, so it is tested without a bench:

- the life cycle of a run as a closed set of states and the only moves between them;
- the outcome of one customer, with what each outcome carries;
- how a retry records a new outcome for a customer that failed;
- the totals of a run, always derived from its customer rows and never written by hand;
- whether a run may be undone, given the document status of each of its invoices.

The values of the enums are what the DocType stores, so they never change. States and outcomes are words because
the desk shows them translated; reason codes and refusals are codes that a caller matches on.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from stempelwerk.billing.preview import CustomerStatus, LeftOutReason


class RunError(ValueError):
	"""A value a run cannot hold. The controller turns it into a validation message; nothing is written."""


class RunState(StrEnum):
	QUEUED = "Queued"
	RUNNING = "Running"
	FINISHED = "Finished"
	FINISHED_WITH_ERRORS = "Finished with errors"
	UNDONE = "Undone"


# A run that finished with errors may run again, for the customers that failed: the result list offers a retry.
# A run that could not start at all ends with errors straight from the queue, so it is never left queued forever.
# An undone run is final: its drafts are gone, and a new run is the way to bill the period again.
ALLOWED_MOVES: Mapping[RunState, frozenset[RunState]] = {
	RunState.QUEUED: frozenset({RunState.RUNNING, RunState.FINISHED_WITH_ERRORS}),
	RunState.RUNNING: frozenset({RunState.FINISHED, RunState.FINISHED_WITH_ERRORS}),
	RunState.FINISHED: frozenset({RunState.UNDONE}),
	RunState.FINISHED_WITH_ERRORS: frozenset({RunState.RUNNING, RunState.UNDONE}),
	RunState.UNDONE: frozenset(),
}


class IllegalMove(RunError):
	def __init__(self, current: RunState, target: RunState):
		super().__init__(f"a run cannot move from {current} to {target}")
		self.current = current
		self.target = target


def read_state(value: object) -> RunState:
	"""The state a record stores, refused when it is none of the closed set."""
	if isinstance(value, str) and value in tuple(RunState):
		return RunState(value)
	raise RunError(f"{value!r} is not a state of a run")


def allowed_moves(state: RunState) -> frozenset[RunState]:
	return ALLOWED_MOVES[state]


def move(current: object, target: object) -> RunState:
	"""The target state when the run may move there from `current`; any other move is refused, staying put too,
	since a caller that sets the state it already has has lost track of the run."""
	current, target = read_state(current), read_state(target)
	if target not in ALLOWED_MOVES[current]:
		raise IllegalMove(current, target)
	return target


class Outcome(StrEnum):
	DRAFT_CREATED = "Draft created"
	BLOCKED = "Skipped: blocked"
	NOTHING_OPEN = "Skipped: nothing open"
	NO_RATE = "Skipped: missing rate"
	FAILED = "Failed"


# Each skip has one reason, so its code is fixed; the codes are those of the preview, which made the decision.
SKIP_REASONS: Mapping[Outcome, str] = {
	Outcome.BLOCKED: CustomerStatus.BLOCKED.value,
	Outcome.NOTHING_OPEN: CustomerStatus.NOTHING_OPEN.value,
	Outcome.NO_RATE: LeftOutReason.NO_RATE.value,
}
# A skip may name a second code instead of its fixed one: a customer blocked by entries of another company
# (draft_plan.DraftRefusal.OTHER_COMPANY) or by open entries the person running the run may not read
# (draft_plan.DraftRefusal.HIDDEN_ENTRIES), so the run's row says why in its own words.
OTHER_SKIP_CODES: Mapping[Outcome, frozenset[str]] = {
	Outcome.BLOCKED: frozenset({LeftOutReason.OTHER_COMPANY.value, "hidden_entries"}),
}
# The reason text is stored in a Data field, which Frappe keeps in a column of 140 characters.
REASON_TEXT_LIMIT = 140
_CODE = re.compile(r"[a-z][a-z0-9_]*")


def shorten(text: str | None, limit: int = REASON_TEXT_LIMIT) -> str:
	"""A text that fits the reason field: whitespace collapsed, and cut with an ellipsis when it is too long, so an
	error message from deep inside ERPNext can be stored without being refused."""
	text = " ".join((text or "").split())
	return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _quantity(name: str, value: object) -> Decimal:
	# bool is a subclass of int, but True reaching here is a bug upstream, never one hour or one euro.
	# str() first: a float read back from a Currency field is the decimal that was stored, not its binary image.
	if isinstance(value, bool) or not isinstance(value, int | float | Decimal | str):
		raise RunError(f"the {name} must be a number, got {value!r}")
	try:
		number = Decimal(str(value))
	except InvalidOperation:
		raise RunError(f"the {name} must be a number, got {value!r}") from None
	if not number.is_finite() or number < 0:
		raise RunError(f"the {name} must be a finite number of at least zero, got {value!r}")
	return number


@dataclass(frozen=True)
class CustomerOutcome:
	"""What the run did for one customer. A created draft carries its invoice and no reason; every other outcome
	carries a stable reason code and a short text, and no invoice. Amount, hours and entries are those of the draft,
	or, for a skip, what was left open, so the result list can say how much was skipped."""

	customer: str
	outcome: Outcome
	invoice: str = ""
	reason_code: str = ""
	reason_text: str = ""
	amount: Decimal = field(default=Decimal(0))
	hours: Decimal = field(default=Decimal(0))
	entries: int = 0

	def __post_init__(self) -> None:
		if not isinstance(self.customer, str) or not self.customer.strip():
			raise RunError(f"an outcome names its customer, got {self.customer!r}")
		if not (isinstance(self.outcome, str) and self.outcome in tuple(Outcome)):
			raise RunError(f"{self.outcome!r} is not an outcome of a customer")
		outcome = Outcome(self.outcome)
		object.__setattr__(self, "outcome", outcome)
		object.__setattr__(self, "amount", _quantity("amount", self.amount))
		object.__setattr__(self, "hours", _quantity("hours", self.hours))
		if isinstance(self.entries, bool) or not isinstance(self.entries, int) or self.entries < 0:
			raise RunError(f"the entries must be a whole number of at least zero, got {self.entries!r}")
		invoice = self.invoice or ""
		object.__setattr__(self, "invoice", invoice)
		if outcome is Outcome.DRAFT_CREATED:
			if not invoice.strip():
				raise RunError("a created draft names its invoice")
			if self.reason_code or self.reason_text:
				raise RunError("a created draft carries no reason")
			return
		if invoice:
			raise RunError(f"a customer that got no draft names no invoice, got {invoice!r}")
		self._check_reason(outcome)

	def _check_reason(self, outcome: Outcome) -> None:
		code = self.reason_code or ""
		fixed = SKIP_REASONS.get(outcome)
		if fixed is not None:
			if code and code != fixed and code not in OTHER_SKIP_CODES.get(outcome, frozenset()):
				raise RunError(f"the reason code of {outcome} is {fixed}, got {code!r}")
			code = code or fixed
		elif not (isinstance(code, str) and _CODE.fullmatch(code)):
			raise RunError(f"a failure needs a reason code in lower snake case, got {self.reason_code!r}")
		object.__setattr__(self, "reason_code", code)
		text = self.reason_text
		if not isinstance(text, str) or not text.strip():
			raise RunError("a customer that got no draft needs a short reason text")
		if len(text) > REASON_TEXT_LIMIT:
			raise RunError(f"the reason text holds at most {REASON_TEXT_LIMIT} characters; shorten it first")

	@property
	def skipped(self) -> bool:
		return self.outcome in SKIP_REASONS

	@property
	def failed(self) -> bool:
		return self.outcome is Outcome.FAILED


def record(outcomes: Iterable[CustomerOutcome], new: CustomerOutcome) -> tuple[CustomerOutcome, ...]:
	"""The rows of a run with `new` recorded: appended for a customer the run has not met yet, or in place of the
	failed row of a retried customer. A settled row is never overwritten, since a created draft would lose its
	invoice reference and with it the undo."""
	rows = list(outcomes)
	for index, row in enumerate(rows):
		if row.customer != new.customer:
			continue
		if not row.failed:
			raise RunError(f"the run has already recorded {row.outcome} for {row.customer}")
		rows[index] = new
		return tuple(rows)
	return (*rows, new)


def finished_state(outcomes: Iterable[CustomerOutcome]) -> RunState:
	"""The state a run ends in: with errors as soon as one customer failed, so the retry stays on offer."""
	failed = any(row.failed for row in outcomes)
	return RunState.FINISHED_WITH_ERRORS if failed else RunState.FINISHED


@dataclass(frozen=True)
class Totals:
	"""Counts over every customer; amount, hours and entries over the created drafts only, which is what the run
	billed."""

	customers: int
	drafts: int
	skipped: int
	failed: int
	amount: Decimal
	hours: Decimal
	entries: int


def totals(outcomes: Iterable[CustomerOutcome]) -> Totals:
	rows = list(outcomes)
	drafts = [row for row in rows if row.outcome is Outcome.DRAFT_CREATED]
	return Totals(
		customers=len(rows),
		drafts=len(drafts),
		skipped=sum(1 for row in rows if row.skipped),
		failed=sum(1 for row in rows if row.failed),
		amount=sum((row.amount for row in drafts), Decimal(0)),
		hours=sum((row.hours for row in drafts), Decimal(0)),
		entries=sum(row.entries for row in drafts),
	)


class RetryRefusal(StrEnum):
	"""Why a run cannot be retried, as a stable code the page translates."""

	NOT_FINISHED_WITH_ERRORS = "not_finished_with_errors"
	NOTHING_FAILED = "nothing_failed"
	# A failed customer of the run is one the person may not read: a retry would work only part of what failed.
	NOT_ALL_VISIBLE = "not_all_visible"


def hidden_customers(
	customers: Iterable[str], existing: Iterable[str], readable: Iterable[str]
) -> frozenset[str]:
	"""The customers among `customers` that still exist and that the reader may not read. A row of a run keeps the
	name of a customer deleted since (hooks.py lists Billing Run under ignore_links_on_delete): no permission can be
	read for it any more, it hides nothing from anyone, and a retry records it as having nothing open, so it never
	keeps a reader of the rest from a retry or an undo."""
	return frozenset(customers) & frozenset(existing) - frozenset(readable)


def failed_customers(outcomes: Iterable[CustomerOutcome]) -> tuple[str, ...]:
	"""The customers a retry attempts again: those whose row failed, in the order of the run."""
	return tuple(row.customer for row in outcomes if row.failed)


def retry_refusal(
	state: object, outcomes: Iterable[CustomerOutcome], hidden: object = 0
) -> RetryRefusal | None:
	"""Why the run cannot be retried, or None when it can. Only a run that finished with errors moves back to
	running (ALLOWED_MOVES), and a retry attempts only failed customers, so a run that ended with errors but has no
	failed row, one closed as dead before its first customer for example, has nothing to retry: a new run bills it.

	`hidden` counts the failed customers the person may not read, whose rows are not among `outcomes` as they see
	them: while there is one, the retry is theirs to leave to someone who may read every failed customer."""
	if isinstance(hidden, bool) or not isinstance(hidden, int) or hidden < 0:
		raise RunError(
			f"the count of hidden failed customers is a whole number of at least zero, got {hidden!r}"
		)
	if read_state(state) is not RunState.FINISHED_WITH_ERRORS:
		return RetryRefusal.NOT_FINISHED_WITH_ERRORS
	if hidden:
		return RetryRefusal.NOT_ALL_VISIBLE
	if not failed_customers(outcomes):
		return RetryRefusal.NOTHING_FAILED
	return None


class UndoRefusal(StrEnum):
	NOT_FINISHED = "not_finished"
	ALREADY_UNDONE = "already_undone"
	INVOICE_SUBMITTED = "invoice_submitted"
	# The run made a draft for a customer the person may not read: the undo would delete it unseen.
	NOT_ALL_VISIBLE = "not_all_visible"


# Frappe's document status: 0 draft, 1 submitted, 2 cancelled. None stands for an invoice that no longer exists.
_DRAFT, _SUBMITTED, _CANCELLED = 0, 1, 2


@dataclass(frozen=True)
class UndoDecision:
	"""Whether the run may be undone, and if not, why and which invoice blocks it. When it may, `to_delete` names
	the drafts the undo deletes and `already_deleted` the drafts a person deleted by hand before."""

	allowed: bool
	refusal: UndoRefusal | None
	blocking_invoice: str | None
	to_delete: tuple[str, ...]
	already_deleted: tuple[str, ...]


def _refused(refusal: UndoRefusal, invoice: str | None = None) -> UndoDecision:
	return UndoDecision(False, refusal, invoice, (), ())


def may_undo(
	state: object, outcomes: Iterable[CustomerOutcome], statuses: Mapping[str, int | None]
) -> UndoDecision:
	"""Decide whether a run may be undone, from its state, its rows and the document status of every invoice its
	rows name (`statuses`, by invoice name, None for an invoice that no longer exists).

	Only a finished run may be undone, once, and only while none of its invoices has been submitted; a cancelled
	invoice was submitted before, so it blocks as well. The first such invoice in the order of the rows is named.

	A draft that a person deleted by hand does not block the undo: the bookkeeper may delete a draft at any time,
	and there is nothing left to take back. The undo deletes the drafts that are still there and leaves the row of
	a deleted draft as it is, outcome and invoice name included, because the row records what the run created; the
	undo reports such drafts as already gone instead of failing on them.

	A row whose invoice has no status in `statuses` stops the decision: that is a gap in what the caller read, not
	a deleted draft, and an undo must never delete on a guess.
	"""
	current = read_state(state)
	if current is RunState.UNDONE:
		return _refused(UndoRefusal.ALREADY_UNDONE)
	if current not in (RunState.FINISHED, RunState.FINISHED_WITH_ERRORS):
		return _refused(UndoRefusal.NOT_FINISHED)
	to_delete: list[str] = []
	gone: list[str] = []
	for row in outcomes:
		if row.outcome is not Outcome.DRAFT_CREATED:
			continue
		if row.invoice not in statuses:
			raise RunError(f"no document status was given for invoice {row.invoice}")
		status = statuses[row.invoice]
		if status is None:
			gone.append(row.invoice)
		elif isinstance(status, bool) or status not in (_DRAFT, _SUBMITTED, _CANCELLED):
			raise RunError(f"{status!r} is not a document status of invoice {row.invoice}")
		elif status == _DRAFT:
			to_delete.append(row.invoice)
		else:
			return _refused(UndoRefusal.INVOICE_SUBMITTED, row.invoice)
	return UndoDecision(True, None, None, tuple(to_delete), tuple(gone))


def undo_for_reader(
	decision: UndoDecision, outcomes: Iterable[CustomerOutcome], readable: Iterable[str]
) -> UndoDecision:
	"""The decision as a reader of the customers `readable` may take it: a run is undone only by someone who may read
	every customer it made a draft for, since the undo deletes every draft of the run and the reader would otherwise
	delete drafts they cannot see, counted nowhere in what they are shown. Anyone else is refused with
	UndoRefusal.NOT_ALL_VISIBLE and no invoice named, a submitted one included, since its name says which customer
	was billed. A run not finished or undone already keeps its own refusal, which names no invoice and is the same
	for every reader."""
	if decision.refusal in (UndoRefusal.NOT_FINISHED, UndoRefusal.ALREADY_UNDONE):
		return decision
	visible = set(readable)
	if all(row.customer in visible for row in outcomes if row.outcome is Outcome.DRAFT_CREATED):
		return decision
	return _refused(UndoRefusal.NOT_ALL_VISIBLE)
