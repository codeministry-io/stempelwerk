"""The preview of one customer's invoice from its open entries.

The billing page shows this preview and the invoice draft is created from it: both call `build_preview` with the
same entries and the same choices, so the lines, quantities, rates and total a user sees are the ones the draft
gets. Everything else is composed from the pure building blocks: `round_entry` rounds each entry, `group_entries`
lays out the lines and their amounts, and `build_report` builds the activity report over exactly the billed entries.

What is billed, and what is left out, is decided here and nowhere else:

- Only a ready entry is ever billed. An unmapped entry is never on a line, because an entry that cannot be mapped
  with certainty is never billed (fail closed); it also blocks the customer, so no draft goes out while part of
  the customer's work still has no home.
- An excluded entry is left out with the reason it was excluded for.
- A ready entry whose billed duration is zero is left out: there is nothing to bill, and a line of zero hours on an
  invoice only raises questions.
- A ready entry without a rate (None) is left out with its own reason rather than billed at zero, because a rate
  that was never set is a gap, not a price. A rate of zero is a price somebody set and is billed as such.

Neither of the last two blocks the customer: the entry stays open and is reported, and the page says why.

Reasons and statuses are stable codes. The sentences a person reads belong to the Frappe layer and its
translations; the error messages raised here are for developers, as in the other billing modules.

The result is computed for one customer. An overview of all customers for a period is that function called once per
customer, so the overview and the preview of any one customer can never disagree either.

No Frappe import, so it is tested completely without a bench.
"""

import datetime
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from zoneinfo import ZoneInfo

from stempelwerk.billing.grouping import (
	BillableEntry,
	Grouping,
	InvoiceLine,
	InvoiceLines,
	entry_amount,
	group_entries,
)
from stempelwerk.billing.report import ActivityReport, BilledEntry, ReportTotals, build_report
from stempelwerk.billing.rounding import (
	RoundedDuration,
	RoundingRule,
	clock,
	hours,
	hours_for_display,
	round_entry,
	signed_clock,
	total,
)
from stempelwerk.mapping.rules import MappingKind


class EntryState(StrEnum):
	"""The state of an open entry. The values are those of the Timesheet's select field, so they never change."""

	READY = "Ready"
	UNMAPPED = "Unmapped"
	EXCLUDED = "Excluded"


class LeftOutReason(StrEnum):
	"""Why an open entry is not on the invoice, as a stable code the page translates."""

	UNMAPPED = "unmapped"
	EXCLUDED = "excluded"
	ZERO_DURATION = "zero_duration"
	NO_RATE = "no_rate"


class CustomerStatus(StrEnum):
	"""The state of a customer on the billing page, as a stable code the page translates."""

	READY = "ready"
	BLOCKED = "blocked"
	NOTHING_OPEN = "nothing_open"


def _text(name: str, value: object) -> str:
	if not isinstance(value, str):
		raise TypeError(f"the {name} of an entry is a string, not {type(value).__name__}")
	return value


def _name(name: str, value: object) -> str:
	if not _text(name, value).strip():
		raise ValueError(f"the {name} of an entry cannot be blank")
	return value


# The parts a ready entry needs: the item for its invoice line, the person, project and activity for its row of the
# activity report. They are checked when the entry is made, so a broken record fails before any line exists.
_READY_PARTS = ("person", "project", "activity", "item")


@dataclass(frozen=True, slots=True)
class OpenEntry:
	"""One open entry of a customer as the Frappe layer reads it from a Timesheet.

	`seconds` is the recorded duration; the rule decides what is billed. `begin` must be timezone-aware, for the
	same reason as in the report: a naive datetime is no instant and its calendar date would depend on the reader.
	`missing` is what the stored "missing part" names, parsed with `parse_missing_reason`; it is non-empty exactly
	for an unmapped entry. `exclusion_reason` is the text a person gave and is non-blank exactly for an excluded one.
	An unmapped or excluded entry may lack project, activity, item, person or rate: that is often why it is not ready.
	"""

	reference: str
	begin: datetime.datetime
	person: str
	project: str
	activity: str
	item: str
	description: str
	seconds: int
	rate: Decimal | None
	state: EntryState
	missing: tuple[MappingKind, ...] = ()
	exclusion_reason: str = ""

	def __post_init__(self) -> None:
		_name("reference", self.reference)
		if not isinstance(self.begin, datetime.datetime):
			raise TypeError(f"the begin of an entry is a datetime, not {type(self.begin).__name__}")
		# A tzinfo that cannot tell its offset leaves the datetime just as naive as no tzinfo at all.
		if self.begin.tzinfo is None or self.begin.utcoffset() is None:
			raise ValueError(
				f"the begin of {self.reference} has no time zone; a naive datetime is not an instant"
			)
		for name in ("person", "project", "activity", "item", "description", "exclusion_reason"):
			_text(name, getattr(self, name))
		# bool is a subclass of int, but True reaching here is a bug upstream, never one second of work.
		if isinstance(self.seconds, bool) or not isinstance(self.seconds, int):
			raise TypeError(f"the seconds of an entry are an int, not {type(self.seconds).__name__}")
		if self.seconds < 0:
			raise ValueError(f"the seconds of an entry cannot be negative, got {self.seconds}")
		if self.rate is not None:
			# A float or a string means the Frappe layer skipped the conversion of the currency field.
			if not isinstance(self.rate, Decimal):
				raise TypeError(f"the rate of an entry is a Decimal or None, not {type(self.rate).__name__}")
			if not self.rate.is_finite() or self.rate < 0:
				raise ValueError(f"the rate of an entry must be finite and not negative, got {self.rate}")
		# Only a real state is taken, so the stored select value is converted in one place, in the Frappe layer.
		if not isinstance(self.state, EntryState):
			raise TypeError(f"the state of an entry is an EntryState, not {type(self.state).__name__}")
		if not isinstance(self.missing, tuple) or not all(
			isinstance(kind, MappingKind) for kind in self.missing
		):
			raise TypeError("the missing parts of an entry are a tuple of MappingKind")
		# The state and its detail must agree; a record where they do not was written wrong and is not guessed at.
		if (self.state is EntryState.UNMAPPED) != bool(self.missing):
			raise ValueError(f"entry {self.reference} has missing parts exactly when it is unmapped")
		if (self.state is EntryState.EXCLUDED) != bool(self.exclusion_reason.strip()):
			raise ValueError(f"entry {self.reference} has an exclusion reason exactly when it is excluded")
		if self.state is EntryState.READY:
			for name in _READY_PARTS:
				_name(name, getattr(self, name))


@dataclass(frozen=True, slots=True)
class PreviewEntry:
	"""A billed entry: the entry, its begin in the site's zone and calendar date there, its rounded duration and its
	amount, which is what the lines it lands on sum to."""

	entry: OpenEntry
	begin: datetime.datetime
	date: datetime.date
	duration: RoundedDuration
	amount: Decimal


@dataclass(frozen=True, slots=True)
class LeftOutEntry:
	"""An entry that is not billed, with the reason. Its rounded duration is kept, so the page can show what it
	would have been."""

	entry: OpenEntry
	begin: datetime.datetime
	date: datetime.date
	duration: RoundedDuration
	reason: LeftOutReason


@dataclass(frozen=True, slots=True)
class Preview:
	"""Everything the billing page and the invoice draft need for one customer.

	`entries` and `left_out` are in chronological order, then by reference. `totals` are the rounding totals of the
	billed entries only, so their billed seconds equal the seconds of the lines. `report` is None when nothing is
	billed, because a report of nothing is never attached. Status and counts are derived, not stored, so they can
	never disagree with the entries they describe.
	"""

	rule: RoundingRule
	grouping: Grouping
	unit: Decimal
	entries: tuple[PreviewEntry, ...]
	invoice: InvoiceLines
	totals: ReportTotals
	report: ActivityReport | None
	left_out: tuple[LeftOutEntry, ...]

	@property
	def status(self) -> CustomerStatus:
		if any(value.reason is LeftOutReason.UNMAPPED for value in self.left_out):
			return CustomerStatus.BLOCKED
		if self.entries:
			return CustomerStatus.READY
		return CustomerStatus.NOTHING_OPEN

	@property
	def counts(self) -> dict[LeftOutReason, int]:
		"""The number of left-out entries per reason, every reason present, zero included."""
		result = dict.fromkeys(LeftOutReason, 0)
		for value in self.left_out:
			result[value.reason] += 1
		return result


def _reason(entry: OpenEntry, duration: RoundedDuration) -> LeftOutReason | None:
	match entry.state:
		case EntryState.UNMAPPED:
			return LeftOutReason.UNMAPPED
		case EntryState.EXCLUDED:
			return LeftOutReason.EXCLUDED
	# A zero duration is named before a missing rate: nothing would be billed whatever the rate.
	if duration.billed == 0:
		return LeftOutReason.ZERO_DURATION
	if entry.rate is None:
		return LeftOutReason.NO_RATE
	return None


def _billable(entry: OpenEntry, date: datetime.date, duration: RoundedDuration) -> BillableEntry:
	return BillableEntry(
		reference=entry.reference,
		date=date,
		project=entry.project,
		activity=entry.activity,
		item=entry.item,
		description=entry.description,
		seconds=duration.billed,
		rate=entry.rate,
	)


def _billed(entry: OpenEntry, duration: RoundedDuration) -> BilledEntry:
	return BilledEntry(
		reference=entry.reference,
		begin=entry.begin,
		person=entry.person,
		project=entry.project,
		activity=entry.activity,
		description=entry.description,
		duration=duration,
	)


def build_preview(
	entries: Iterable[OpenEntry],
	*,
	rule: RoundingRule,
	grouping: Grouping,
	unit: Decimal,
	zone: ZoneInfo,
) -> Preview:
	"""The preview of one customer's open entries under `rule` and `grouping`, with amounts in multiples of `unit`
	and dates taken in `zone`, the site's time zone.

	The result is the same for any order of the entries. Refused: a rule or grouping that was not parsed, anything
	but a real zone, anything but an `OpenEntry`, and the same reference twice in any states, because one Timesheet
	counted twice is a bug upstream.
	"""
	# Checked up front and not only by the building blocks, which see no entry when nothing is billable.
	if not isinstance(rule, RoundingRule):
		raise TypeError(f"a rule must be a RoundingRule, not {type(rule).__name__}; use parse_rule")
	if not isinstance(zone, ZoneInfo):
		raise TypeError(f"zone must be a zoneinfo.ZoneInfo, not {type(zone).__name__}")
	values = tuple(entries)
	seen: set[str] = set()
	for value in values:
		if not isinstance(value, OpenEntry):
			raise TypeError(f"a preview is built from OpenEntry values, not {type(value).__name__}")
		if value.reference in seen:
			raise ValueError(f"entry {value.reference!r} appears twice")
		seen.add(value.reference)

	billed: list[tuple[OpenEntry, datetime.datetime, datetime.date, RoundedDuration]] = []
	left_out: list[LeftOutEntry] = []
	# Aware datetimes compare by instant, so entries written in different offsets still sort correctly.
	for value in sorted(values, key=lambda value: (value.begin, value.reference)):
		duration = round_entry(value.seconds, rule)
		begin = value.begin.astimezone(zone)
		reason = _reason(value, duration)
		if reason is None:
			billed.append((value, begin, begin.date(), duration))
		else:
			left_out.append(LeftOutEntry(value, begin, begin.date(), duration, reason))

	billable = [_billable(entry, date, duration) for entry, _begin, date, duration in billed]
	invoice = group_entries(billable, grouping, unit)
	# The amount per entry is the one the lines are summed from, so the page's per-entry figures add up to the total.
	priced = tuple(
		PreviewEntry(entry, begin, date, duration, entry_amount(line_entry, unit))
		for (entry, begin, date, duration), line_entry in zip(billed, billable, strict=True)
	)
	report = (
		build_report((_billed(value.entry, value.duration) for value in priced), zone) if priced else None
	)
	return Preview(
		rule=rule,
		grouping=grouping,
		unit=unit,
		entries=priced,
		invoice=invoice,
		totals=ReportTotals(total(value.duration for value in priced)),
		report=report,
		left_out=tuple(left_out),
	)


# --- the plain projection for the page --------------------------------------------------------------------------


def _decimal(value: Decimal) -> str:
	# Fixed-point text, never an exponent: "100", not "1E+2", so the page can show it and parse it back exactly.
	return format(value, "f")


def _optional_decimal(value: Decimal | None) -> str | None:
	return None if value is None else _decimal(value)


def _duration_json(duration: RoundedDuration) -> dict:
	result: dict = {
		"recorded": duration.recorded,
		"billed": duration.billed,
		"difference": duration.difference,
		"recorded_text": clock(duration.recorded),
		"billed_text": clock(duration.billed),
		"difference_text": signed_clock(duration.difference),
	}
	for name in ("recorded", "billed", "difference"):
		seconds = result[name]
		result[f"{name}_hours"] = _decimal(hours(seconds))
		result[f"{name}_hours_display"] = _decimal(hours_for_display(seconds))
	return result


def _entry_json(entry: OpenEntry, begin: datetime.datetime, date: datetime.date) -> dict:
	return {
		"reference": entry.reference,
		"begin": begin.isoformat(),
		"date": date.isoformat(),
		"person": entry.person,
		"project": entry.project,
		"activity": entry.activity,
		"item": entry.item,
		"description": entry.description,
		"rate": _optional_decimal(entry.rate),
	}


def _line_json(line: InvoiceLine) -> dict:
	return {
		"project": line.project,
		"activity": line.activity,
		"date": None if line.date is None else line.date.isoformat(),
		"description": line.description,
		"item": line.item,
		"rate": _decimal(line.rate),
		"seconds": line.seconds,
		"quantity": _decimal(line.quantity),
		"quantity_display": _decimal(hours_for_display(line.seconds)),
		"amount": _decimal(line.amount),
		"entries": list(line.entries),
	}


def preview_as_json(preview: Preview) -> dict:
	"""The preview as plain values for the page: dicts, lists, strings, ints and None; Decimals as fixed-point text
	and datetimes as ISO text.

	The activity report is not part of it: it is attached to the draft on the server, from the typed result, and the
	page already shows the same entries under "entries". Everything a line, an amount or a reference holds is kept.
	"""
	totals = _duration_json(preview.totals.duration)
	return {
		"status": preview.status.value,
		"rule": preview.rule.value,
		"grouping": preview.grouping.value,
		"unit": _decimal(preview.unit),
		"entries": [
			{
				**_entry_json(value.entry, value.begin, value.date),
				"amount": _decimal(value.amount),
				"duration": _duration_json(value.duration),
			}
			for value in preview.entries
		],
		"lines": [_line_json(line) for line in preview.invoice.lines],
		"total": _decimal(preview.invoice.total),
		"totals": totals,
		"left_out": [
			{
				**_entry_json(value.entry, value.begin, value.date),
				"state": value.entry.state.value,
				"reason": value.reason.value,
				"missing": [kind.value for kind in value.entry.missing],
				"exclusion_reason": value.entry.exclusion_reason,
				"duration": _duration_json(value.duration),
			}
			for value in preview.left_out
		],
		"counts": {
			"billed": len(preview.entries),
			"left_out": len(preview.left_out),
			**{reason.value: count for reason, count in preview.counts.items()},
		},
	}
