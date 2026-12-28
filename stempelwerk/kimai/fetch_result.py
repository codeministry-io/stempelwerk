"""The result of one fetch run from Kimai, as the fetch task fills it and the DocType Kimai Fetch Log stores it.

It holds no Frappe import, so every rule about it is tested without a bench. The outcome is never given, only derived
from the counters and the error, so a log record cannot call a run successful that refused entries or ended with an
error. The details name the entries that were refused or not saved, but only up to MAX_DETAILS of them: a run over a
broken Kimai could refuse thousands, and one log record per run has to stay small enough to open in the desk.
"""

import dataclasses
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

# The most details one result keeps; the rest is only counted in details_omitted.
MAX_DETAILS = 50
# A detail's text fits a Data field of Frappe, which holds 140 characters.
MAX_DETAIL_TEXT = 140
# The person-readable error of a failed run; the messages of the Kimai client are far shorter.
MAX_ERROR_TEXT = 1000

# A stable code, as ErrorCode of the Kimai client writes them: lower case, digits and underscores.
_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_ELLIPSIS = "…"


class FetchResultError(ValueError):
	"""A result that would contradict itself or could not be stored as given."""


class Outcome(StrEnum):
	"""How a run ended, as a stable value the log and the translations key on."""

	SUCCESS = "success"
	# Some entries were refused as unreadable or ERPNext refused their Timesheet; the rest went through.
	PARTIAL = "partial"
	# The run ended with an error before it got through.
	FAILED = "failed"


class Reason(StrEnum):
	"""Why an entry is named in the details."""

	UNREADABLE = "unreadable"
	NOT_SAVED = "not_saved"
	# An export mark in Kimai that is still pending after the run, that was settled because the entry is gone, or
	# that was not set because the entry changed in Kimai.
	EXPORT = "export"
	# A warning rather than an entry: every entry a clean read found belongs to the API token's own Kimai user, so
	# the token may see only its own entries (fetch_rules.sole_user). It names no entry and is given once per run.
	OWN_ONLY = "own_only"
	# A Kimai customer of a Kimai several connections share that none of them names, given once per customer: its
	# entries are neither imported nor marked. It names no entry.
	UNDISTRIBUTED = "undistributed"


def _whole(value: object) -> bool:
	# bool is a subclass of int, but True is no count.
	return type(value) is int and value >= 0


def _clip(text: str, limit: int) -> str:
	return text if len(text) <= limit else text[: limit - 1] + _ELLIPSIS


@dataclass(frozen=True, slots=True)
class Counters:
	"""What one run did, each a count of entries or Timesheets."""

	read: int = 0
	created: int = 0
	updated: int = 0
	unchanged: int = 0
	# Timesheets of entries that are no longer in Kimai's open set.
	removed: int = 0
	skipped_running: int = 0
	refused: int = 0
	not_saved: int = 0
	# Entries still waiting for a mapping after this run.
	unmapped: int = 0
	# Entries this run stored and Kimai then showed as exported: it took the mark of the app or held one already.
	marked: int = 0
	# Export marks Kimai did not take before and this run settled (stempelwerk.kimai.export): Kimai shows the mark
	# now, or the entry is gone there. An entry the catch-up found changed is not among them (export_changed).
	export_caught_up: int = 0
	# Export marks still pending after this run.
	export_pending: int = 0
	# Entries this run left without the mark because Kimai showed them with other values than their Timesheet was
	# stored from (export_rules.changed_in_kimai), in the marks after the import and in the catch-up alike. Their
	# mark is not pending: they are in Kimai's open set, where the next read brings the Timesheet up to date.
	export_changed: int = 0
	# The distinct Kimai users the entries read belong to.
	users: int = 0
	# The entries read when every one of them belongs to the API token's own Kimai user (fetch_rules.sole_user),
	# otherwise 0; the page shows the warning from it, as the fetch status carries the counters and no details.
	own_only: int = 0
	# The entries of a shared Kimai whose customer no connection names. They wait in Kimai's open set, and the next
	# run after a person added the customer to a connection reads them.
	undistributed: int = 0

	def __post_init__(self):
		for counter in dataclasses.fields(self):
			value = getattr(self, counter.name)
			if not _whole(value):
				raise FetchResultError(f"{counter.name} must be a non-negative whole number, got {value!r}")


@dataclass(frozen=True, slots=True)
class Detail:
	"""One entry that was refused or not saved: its Kimai id, if it had a readable one, why, and a short text."""

	entry_id: int | None
	reason: Reason
	text: str

	def __post_init__(self):
		if self.entry_id is not None and not (_whole(self.entry_id) and self.entry_id > 0):
			raise FetchResultError(f"the entry id must be a positive whole number, got {self.entry_id!r}")
		try:
			reason = Reason(self.reason)
		except ValueError:
			raise FetchResultError(f"unknown reason {self.reason!r}") from None
		if not isinstance(self.text, str) or not self.text.strip():
			raise FetchResultError("a detail needs a text")
		object.__setattr__(self, "reason", reason)
		object.__setattr__(self, "text", _clip(self.text.strip(), MAX_DETAIL_TEXT))


def outcome_of(counters: Counters, error_code: str | None) -> Outcome:
	"""The outcome the counters and the error allow, and no other."""
	if error_code:
		return Outcome.FAILED
	# A pending export mark is work the run left undone: Kimai does not yet show what the site has stored. A token that
	# saw only its own entries is no outcome of its own: every entry it read was kept, and a team of one, whose only
	# Kimai user is the token's, would otherwise get a partial run for good and stop noticing the real ones. The
	# warning stays in the details and the page shows it from the own_only counter. Nor is an entry left unmarked
	# because it changed in Kimai (export_changed): its mark is not pending, the entry is in the open set again,
	# and the next run reads it like every other; that run is partial should the Timesheet not follow. Nor is an
	# entry of a customer no connection names: customers that belong to none of the companies may stay for good.
	if counters.refused or counters.not_saved or counters.export_pending:
		return Outcome.PARTIAL
	return Outcome.SUCCESS


@dataclass(frozen=True, slots=True)
class FetchResult:
	"""One run: when it started and finished, what it counted, the error that ended it, and the details."""

	started: datetime
	finished: datetime
	counters: Counters = field(default_factory=Counters)
	error_code: str | None = None
	error_message: str | None = None
	details: Iterable[Detail] = ()
	# Details the caller or the cap left out, so the log says how many more there were.
	details_omitted: int = 0

	def __post_init__(self):
		for name in ("started", "finished"):
			moment = getattr(self, name)
			# A naive moment would be read in whatever zone the server runs in.
			if not isinstance(moment, datetime) or moment.utcoffset() is None:
				raise FetchResultError(f"{name} must be a datetime with a time zone, got {moment!r}")
		if self.finished < self.started:
			raise FetchResultError("finished lies before started")
		if not isinstance(self.counters, Counters):
			raise FetchResultError(f"counters must be Counters, got {self.counters!r}")
		self._check_error()
		self._cap_details()

	def _check_error(self):
		if self.error_code is not None and not (
			isinstance(self.error_code, str) and _CODE.fullmatch(self.error_code)
		):
			raise FetchResultError(
				f"the error code must be a stable lower-case code, got {self.error_code!r}"
			)
		if self.error_message is None:
			if self.error_code is not None:
				raise FetchResultError("a failed run needs the person-readable message of its error")
			return
		if not isinstance(self.error_message, str) or not self.error_message.strip():
			raise FetchResultError("the error message must be a text")
		if self.error_code is None:
			raise FetchResultError("an error message needs the error code it belongs to")
		object.__setattr__(self, "error_message", _clip(self.error_message.strip(), MAX_ERROR_TEXT))

	def _cap_details(self):
		details = tuple(self.details)
		for detail in details:
			if not isinstance(detail, Detail):
				raise FetchResultError(f"a detail must be a Detail, got {detail!r}")
		if not _whole(self.details_omitted):
			raise FetchResultError(
				f"details omitted must be a non-negative whole number, got {self.details_omitted!r}"
			)
		# A detail names an entry the counters counted; more details than counted would be invented.
		for reason, counted in (
			(Reason.UNREADABLE, self.counters.refused),
			(Reason.NOT_SAVED, self.counters.not_saved),
			(
				Reason.EXPORT,
				self.counters.export_pending + self.counters.export_caught_up + self.counters.export_changed,
			),
			# The warning about the token's own entries is one sentence for the whole run.
			(Reason.OWN_ONLY, min(self.counters.own_only, 1)),
			(Reason.UNDISTRIBUTED, self.counters.undistributed),
		):
			if sum(detail.reason is reason for detail in details) > counted:
				raise FetchResultError(f"more {reason} details than the counter says")
		object.__setattr__(self, "details", details[:MAX_DETAILS])
		object.__setattr__(self, "details_omitted", self.details_omitted + max(0, len(details) - MAX_DETAILS))

	@property
	def outcome(self) -> Outcome:
		return outcome_of(self.counters, self.error_code)

	def mentions(self, secret: str | None) -> bool:
		"""Whether the error message or a detail's text contains the secret. The codes are checked by pattern and
		the counters are numbers, so only the texts can carry one."""
		if not secret:
			return False
		return secret in (self.error_message or "") or any(secret in detail.text for detail in self.details)

	def withholding(self, secret: str | None, replacement: str) -> FetchResult:
		"""The same result with every text that contains the secret replaced. The run keeps its record and its
		counts; only the text that would have leaked is lost."""
		if not self.mentions(secret):
			return self
		if secret in replacement:
			raise FetchResultError("the replacement must not contain the secret either")
		return dataclasses.replace(
			self,
			error_message=replacement if secret in (self.error_message or "") else self.error_message,
			details=tuple(
				dataclasses.replace(detail, text=replacement) if secret in detail.text else detail
				for detail in self.details
			),
		)
