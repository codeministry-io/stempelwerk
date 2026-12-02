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
- A stale entry, a freed Timesheet the fetch found no longer matching Kimai (OpenEntry.stale), is left out with its
  own reason. Its stored record is what Kimai no longer vouches for, so it is named before everything read from that
  record (mapping, company, duration, rate); only a person's exclusion comes first, because it outlasts the mark.
  It never blocks the customer: an entry gone from Kimai must not hold up the work Kimai still has, and the page
  names it, so the person sees it. It is billable again once the fetch finds it matching Kimai and clears the mark.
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

import calendar
import datetime
import decimal
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from zoneinfo import ZoneInfo

from stempelwerk.billing.grouping import (
	DEFAULT_ROUNDING_METHOD,
	QUANTITY_DIGITS,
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
from stempelwerk.mapping.rules import MappingKind, MissingPart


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
	# The Timesheet belongs to another company than the invoice: Stempelwerk bills one company, the settings' one.
	OTHER_COMPANY = "other_company"
	# A freed Timesheet that no longer matches Kimai (OpenEntry.stale); its stored hours are not billed.
	STALE = "stale"


class StaleReason(StrEnum):
	"""How a freed Timesheet went stale, as a stable code the page translates; read from the stored select values of
	timesheet_fields.Stale by open_entries."""

	GONE = "gone"
	CHANGED = "changed"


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
	for an unmapped entry. `missing_parts` names the Kimai value of each of those kinds, as the stored references hold
	it, so the page can offer exactly the mapping that is missing; a kind whose value could not be read has none here,
	since a value is never guessed. `exclusion_reason` is the text a person gave and is non-blank exactly for an excluded one.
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
	missing_parts: tuple[MissingPart, ...] = ()
	# The Timesheet belongs to another company than the invoice (open_entries.read_entries); never billed.
	other_company: bool = False
	# How the fetch found the freed Timesheet no longer matching Kimai, None while it matches; never billed when set.
	stale: StaleReason | None = None

	def __post_init__(self) -> None:
		_name("reference", self.reference)
		if not isinstance(self.other_company, bool):
			raise TypeError(f"other_company is a bool, not {type(self.other_company).__name__}")
		# Only the code read in one place, open_entries; a stored text reaching here skipped that reading.
		if self.stale is not None and not isinstance(self.stale, StaleReason):
			raise TypeError(
				f"the stale mark of an entry is a StaleReason or None, not {type(self.stale).__name__}"
			)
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
		if not isinstance(self.missing_parts, tuple) or not all(
			isinstance(part, MissingPart) for part in self.missing_parts
		):
			raise TypeError(
				"the missing parts of an entry with their Kimai values are a tuple of MissingPart"
			)
		# A value of a kind the entry does not miss, or two values of one kind, were not read from what the fetch
		# stored for this entry, and offering a mapping for them would map the wrong Kimai value.
		kinds = [part.kind for part in self.missing_parts]
		if len(set(kinds)) != len(kinds) or not set(kinds) <= set(self.missing):
			raise ValueError(f"entry {self.reference} names a missing part it does not miss, or one twice")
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

	`hidden` counts the customer's open Timesheets the user may not read: nothing else of them is known or shown, and
	while there is one the customer is blocked, so nobody bills a customer whose open work they cannot see whole.
	"""

	rule: RoundingRule
	grouping: Grouping
	unit: Decimal
	entries: tuple[PreviewEntry, ...]
	invoice: InvoiceLines
	totals: ReportTotals
	report: ActivityReport | None
	left_out: tuple[LeftOutEntry, ...]
	# The precision and rounding method the lines were priced with, so the draft prices its Timesheet rows the same.
	quantity_digits: int = QUANTITY_DIGITS
	method: str | None = DEFAULT_ROUNDING_METHOD
	hidden: int = 0

	@property
	def status(self) -> CustomerStatus:
		# Work of the customer the user may not read: what they see looks complete, and a draft made of it would leave
		# that work out unnoticed.
		if self.hidden:
			return CustomerStatus.BLOCKED
		# An entry of another company blocks like an unmapped one: no draft goes out while it is among the entries.
		if any(value.reason in _BLOCKING for value in self.left_out):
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


_BLOCKING = frozenset({LeftOutReason.UNMAPPED, LeftOutReason.OTHER_COMPANY})


def _reason(entry: OpenEntry, duration: RoundedDuration) -> LeftOutReason | None:
	# A person's exclusion outlasts the stale mark, so it is what the page shows while both hold.
	if entry.state is EntryState.EXCLUDED:
		return LeftOutReason.EXCLUDED
	# Before everything read from the stored record, which Kimai no longer vouches for; and not blocking, unlike an
	# unmapped state or another company the stale record may still carry.
	if entry.stale is not None:
		return LeftOutReason.STALE
	if entry.state is EntryState.UNMAPPED:
		return LeftOutReason.UNMAPPED
	# After the states, which leave the entry out anyway; before everything a person could still fix on the entry.
	if entry.other_company:
		return LeftOutReason.OTHER_COMPANY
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


def billed_entries(entries: Iterable[OpenEntry], rule: RoundingRule) -> tuple[BilledEntry, ...]:
	"""The billed entries of these entries under `rule`, each rounded by `round_entry` as the preview rounds it. The
	print format builds the activity report of a stored draft from them, read back from its Timesheets and the rule
	kept on the invoice, so it is the report the draft was made from."""
	if not isinstance(rule, RoundingRule):
		raise TypeError(f"a rule must be a RoundingRule, not {type(rule).__name__}; use parse_rule")
	values = tuple(entries)
	for value in values:
		if not isinstance(value, OpenEntry):
			raise TypeError(f"billed entries come from OpenEntry values, not {type(value).__name__}")
	return tuple(_billed(value, round_entry(value.seconds, rule)) for value in values)


def build_preview(
	entries: Iterable[OpenEntry],
	*,
	rule: RoundingRule,
	grouping: Grouping,
	unit: Decimal,
	zone: ZoneInfo,
	quantity_digits: int = QUANTITY_DIGITS,
	method: str | None = DEFAULT_ROUNDING_METHOD,
	hidden: int = 0,
) -> Preview:
	"""The preview of one customer's open entries under `rule` and `grouping`, with amounts in multiples of `unit`
	and dates taken in `zone`, the site's time zone. The lines are priced as ERPNext prices them, with the quantity
	digits and rounding method of the site (see grouping.priced_as_erpnext); each entry keeps its exact amount.
	`hidden` is the number of the customer's open Timesheets the user may not read (Preview.hidden).

	The result is the same for any order of the entries. Refused: a rule or grouping that was not parsed, anything
	but a real zone, anything but an `OpenEntry`, and the same reference twice in any states, because one Timesheet
	counted twice is a bug upstream.
	"""
	# Checked up front and not only by the building blocks, which see no entry when nothing is billable.
	if not isinstance(rule, RoundingRule):
		raise TypeError(f"a rule must be a RoundingRule, not {type(rule).__name__}; use parse_rule")
	if not isinstance(zone, ZoneInfo):
		raise TypeError(f"zone must be a zoneinfo.ZoneInfo, not {type(zone).__name__}")
	if _number("count of hidden entries", hidden) < 0:
		raise ValueError(f"the count of hidden entries cannot be negative, got {hidden}")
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
	invoice = group_entries(billable, grouping, unit, quantity_digits=quantity_digits, method=method)
	# The exact amount of each entry. It adds up to the total wherever the total is grouping-independent (see the
	# module docstring of grouping); otherwise the lines, priced as ERPNext prices them, are what is billed.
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
		quantity_digits=quantity_digits,
		method=method,
		hidden=hidden,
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


# The position of each kind, so the Kimai values of the answer come in the fixed order of the kinds.
_KIND_ORDER = {kind: position for position, kind in enumerate(MappingKind)}


def _part_json(part: MissingPart) -> dict:
	return {"kind": MappingKind(part.kind).value, "kimai_id": part.kimai_id, "kimai_name": part.kimai_name}


def _missing_values(left_out: Iterable[LeftOutEntry]) -> list[dict]:
	"""Each Kimai value that is missing a mapping, once, with the number of left-out entries that miss it, so the
	mapping form can say how many entries a mapping takes in. The entries come in chronological order, so a value
	Kimai renamed meanwhile is named as its newest entry names it."""
	names: dict[tuple[MappingKind, int], str] = {}
	counts: Counter[tuple[MappingKind, int]] = Counter()
	for value in left_out:
		for part in value.entry.missing_parts:
			key = (part.kind, part.kimai_id)
			names[key] = part.kimai_name
			counts[key] += 1
	ordered = sorted(names, key=lambda key: (_KIND_ORDER[key[0]], key[1]))
	return [{**_part_json(MissingPart(*key, names[key])), "entries": counts[key]} for key in ordered]


def preview_as_json(preview: Preview) -> dict:
	"""The preview as plain values for the page: dicts, lists, strings, ints and None; Decimals as fixed-point text
	and datetimes as ISO text.

	The activity report is not part of it: it is attached to the draft on the server, from the typed result, and the
	page already shows the same entries under "entries". Everything a line, an amount or a reference holds is kept.

	Each left-out entry names its missing kinds under "missing" and the Kimai value of each under "missing_parts"
	({kind, kimai_id, kimai_name}, the shape of mapping.rules.MissingPart, a kind whose value could not be read left
	out); "missing_values" lists each of those values once with the number of entries that miss it ("entries").
	"stale" names how a left-out entry went stale (StaleReason: "gone" or "changed"), None for every other one.
	counts.hidden is the number of the customer's open Timesheets the user may not read, and all that is said of them.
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
				"missing_parts": [_part_json(part) for part in value.entry.missing_parts],
				"exclusion_reason": value.entry.exclusion_reason,
				"stale": None if value.entry.stale is None else value.entry.stale.value,
				"duration": _duration_json(value.duration),
			}
			for value in preview.left_out
		],
		"missing_values": _missing_values(preview.left_out),
		"counts": {
			"billed": len(preview.entries),
			"left_out": len(preview.left_out),
			**{reason.value: count for reason, count in preview.counts.items()},
			"hidden": preview.hidden,
		},
	}


# --- the period of the billing page -----------------------------------------------------------------------------


def _day(name: str, value: object) -> datetime.date:
	# A datetime is a date too, but it carries a time and maybe a zone, and which day it means would depend on both.
	if not isinstance(value, datetime.date) or isinstance(value, datetime.datetime):
		raise TypeError(f"the {name} is a date, not {type(value).__name__}")
	return value


@dataclass(frozen=True, slots=True)
class Period:
	"""The days the billing page covers, `first` and `last` both included, as calendar dates in the site's zone.

	A whole month and a custom range are the same value: `calendar_month` and `previous_month` build the first,
	`Period(first, last)` the second. A range that ends before it starts is refused rather than read as empty,
	because it means the two fields were swapped, and an empty page would hide that.
	"""

	first: datetime.date
	last: datetime.date

	def __post_init__(self) -> None:
		_day("first day of a period", self.first)
		_day("last day of a period", self.last)
		if self.last < self.first:
			raise ValueError(f"a period cannot end on {self.last}, before it starts on {self.first}")

	def contains(self, begin: datetime.datetime, zone: ZoneInfo) -> bool:
		"""Whether an entry begun at `begin` falls into the period, its day taken in `zone`, the site's zone.

		The day is the one a person in that zone saw: 23:30 UTC on 31 October is 1 November in Berlin. It is the
		same day the preview dates the entry with, so an entry never shows in one month and is billed in another.
		"""
		if not isinstance(begin, datetime.datetime):
			raise TypeError(f"the begin of an entry is a datetime, not {type(begin).__name__}")
		if begin.tzinfo is None or begin.utcoffset() is None:
			raise ValueError("the begin of an entry has no time zone; a naive datetime is not an instant")
		if not isinstance(zone, ZoneInfo):
			raise TypeError(f"zone must be a zoneinfo.ZoneInfo, not {type(zone).__name__}")
		return self.first <= begin.astimezone(zone).date() <= self.last

	@property
	def month(self) -> tuple[int, int] | None:
		"""Year and number of the calendar month the period is exactly, or None for any other range."""
		if self.first.day == 1 and self.last == calendar_month(self.first.year, self.first.month).last:
			return (self.first.year, self.first.month)
		return None


def _number(name: str, value: object) -> int:
	# bool is a subclass of int, but True for a month is a bug upstream, never January.
	if isinstance(value, bool) or not isinstance(value, int):
		raise TypeError(f"the {name} is an int, not {type(value).__name__}")
	return value


def calendar_month(year: int, number: int) -> Period:
	"""The calendar month `number` (1 to 12) of `year`, from its first to its last day."""
	_number("year", year)
	if not 1 <= _number("month", number) <= 12:
		raise ValueError(f"a month is numbered 1 to 12, got {number}")
	_weekday, days = calendar.monthrange(year, number)
	return Period(datetime.date(year, number, 1), datetime.date(year, number, days))


def previous_month(today: datetime.date) -> Period:
	"""The calendar month before the one `today` lies in: what the billing page opens on, since work is billed
	once the month is over. `today` is a date the caller took in the site's zone, never a datetime."""
	last = _day("day the previous month is counted from", today).replace(day=1) - datetime.timedelta(days=1)
	return Period(last.replace(day=1), last)


def period_as_json(period: Period) -> dict:
	"""The period as plain values for the page: ISO dates, and the month when it is exactly one, so the picker can
	show "November 2026" and step to the neighbouring months instead of showing two dates."""
	month = period.month
	return {
		"first": period.first.isoformat(),
		"last": period.last.isoformat(),
		"month": None if month is None else {"year": month[0], "number": month[1]},
	}


# --- the overview of all customers ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CustomerRow:
	"""One customer of the overview, every figure taken from its preview.

	`duration` is the rounding total of the billed entries, so its billed seconds are the hours on the invoice.
	`billed` counts the entries on the invoice and the four counts after it those left out per reason; together
	they are `entries`, every open entry of the customer.
	"""

	customer: str
	status: CustomerStatus
	duration: RoundedDuration
	amount: Decimal
	billed: int
	unmapped: int
	excluded: int
	zero_duration: int
	no_rate: int
	# What blocks the customer without being one of its entries: entries filed with the unassigned whose project
	# belongs to another customer while their Timesheet names this one, and Timesheets naming it that cannot be read.
	conflicts: int = 0
	unreadable: int = 0
	other_company: int = 0
	stale: int = 0
	# The customer's open Timesheets the user may not read; not among its entries, and blocking it (Preview.hidden).
	hidden: int = 0

	@property
	def entries(self) -> int:
		return (
			self.billed
			+ self.unmapped
			+ self.excluded
			+ self.zero_duration
			+ self.no_rate
			+ self.other_company
			+ self.stale
		)


@dataclass(frozen=True, slots=True)
class UnassignedRow:
	"""The entries whose Kimai customer has no ERPNext customer yet: how many, and the seconds recorded on them.
	`conflicts` counts those among them whose project belongs to another customer than their Timesheet names;
	`excluded` the excluded entries without a customer and `unreadable` the unreadable Timesheets without one, which
	are not among the entries but have nowhere else to show.

	There is no amount and no billed duration: nothing unmapped is ever priced, and without a customer there is not
	even a rate to price it with.
	"""

	entries: int
	recorded: int
	conflicts: int = 0
	excluded: int = 0
	unreadable: int = 0
	# The open Timesheets without a customer the user may not read.
	hidden: int = 0


# How many unreadable Timesheets the overview names; the totals count all of them, so the page can say how many more.
MAX_UNREADABLE = 50


@dataclass(frozen=True, slots=True)
class UnreadableTimesheet:
	"""A Timesheet whose open time log cannot be read with certainty: its name, the customer its record names (None
	for none), and the stable code of why (open_entries.UnreadableReason). Nothing of it is ever billed."""

	timesheet: str
	customer: str | None
	reason: str

	def __post_init__(self) -> None:
		_name("timesheet", self.timesheet)
		if self.customer is not None:
			_name("customer", self.customer)
		_name("reason", self.reason)


@dataclass(frozen=True, slots=True)
class OverviewTotals:
	"""The figures of the KPI bar. `unmapped` counts the unmapped entries of the customers and every entry without a
	customer, because both wait for the same thing: a mapping somebody still has to add."""

	duration: RoundedDuration
	amount: Decimal
	ready: int
	blocked: int
	nothing_open: int
	unmapped: int
	unreadable: int = 0
	# The stale entries of the customers: left out, blocking nothing, waiting for Kimai and ERPNext to agree again.
	stale: int = 0
	# The open Timesheets the user may not read, of the customers listed and without a customer.
	hidden: int = 0


# Blocked customers first, because they need somebody to act; then the ready ones, which can be billed; customers
# with nothing open last, where the page folds them away.
_STATUS_ORDER = {CustomerStatus.BLOCKED: 0, CustomerStatus.READY: 1, CustomerStatus.NOTHING_OPEN: 2}


def _amount_total(amounts: Iterable[Decimal], unit: Decimal) -> Decimal:
	# As grouping sums lines: from zero in the unit's exponent, so an empty sum still prints with the currency's
	# decimals, and in a context of its own that refuses to round, since a sum of whole units is always exact.
	context = decimal.Context(prec=50, traps=[decimal.InvalidOperation, decimal.Overflow, decimal.Inexact])
	result = context.multiply(unit, Decimal(0))
	for amount in amounts:
		result = context.add(result, amount)
	return result


@dataclass(frozen=True, slots=True)
class Overview:
	"""All customers of a period: one row each in the page's order, the entries without a customer, and the totals.

	The totals are derived from the rows, not stored, so the KPI bar always equals the list beneath it.
	"""

	rule: RoundingRule
	grouping: Grouping
	unit: Decimal
	rows: tuple[CustomerRow, ...]
	unassigned: UnassignedRow
	unreadable: tuple[UnreadableTimesheet, ...] = ()

	@property
	def totals(self) -> OverviewTotals:
		statuses = [row.status for row in self.rows]
		return OverviewTotals(
			duration=total(row.duration for row in self.rows),
			amount=_amount_total((row.amount for row in self.rows), self.unit),
			ready=statuses.count(CustomerStatus.READY),
			blocked=statuses.count(CustomerStatus.BLOCKED),
			nothing_open=statuses.count(CustomerStatus.NOTHING_OPEN),
			unmapped=sum(row.unmapped for row in self.rows) + self.unassigned.entries,
			unreadable=len(self.unreadable),
			stale=sum(row.stale for row in self.rows),
			hidden=sum(row.hidden for row in self.rows) + self.unassigned.hidden,
		)


def _customer(value: object) -> str:
	if not isinstance(value, str):
		raise TypeError(f"a customer name is a string, not {type(value).__name__}")
	if not value.strip():
		raise ValueError("a customer name cannot be blank")
	return value


def _lacks_customer(entry: OpenEntry) -> bool:
	return MappingKind.CUSTOMER in entry.missing


def _row(customer: str, preview: Preview, conflicts: int = 0, unreadable: int = 0) -> CustomerRow:
	counts = preview.counts
	return CustomerRow(
		customer=customer,
		# A conflict or an unreadable Timesheet is work of the customer the preview cannot see; it blocks as an
		# unmapped entry does, so no draft goes out while part of the customer's work is in doubt.
		status=CustomerStatus.BLOCKED if conflicts or unreadable else preview.status,
		conflicts=conflicts,
		unreadable=unreadable,
		duration=preview.totals.duration,
		amount=preview.invoice.total,
		billed=len(preview.entries),
		unmapped=counts[LeftOutReason.UNMAPPED],
		excluded=counts[LeftOutReason.EXCLUDED],
		zero_duration=counts[LeftOutReason.ZERO_DURATION],
		no_rate=counts[LeftOutReason.NO_RATE],
		other_company=counts[LeftOutReason.OTHER_COMPANY],
		stale=counts[LeftOutReason.STALE],
		hidden=preview.hidden,
	)


def build_overview(
	entries_by_customer: Mapping[str, Iterable[OpenEntry]],
	unassigned: Iterable[OpenEntry],
	*,
	rule: RoundingRule,
	grouping: Grouping,
	unit: Decimal,
	zone: ZoneInfo,
	quantity_digits: int = QUANTITY_DIGITS,
	method: str | None = DEFAULT_ROUNDING_METHOD,
	excluded: Iterable[OpenEntry] = (),
	conflicts: Mapping[str, Iterable[str]] | None = None,
	unreadable: Iterable[UnreadableTimesheet] = (),
	hidden: Mapping[str | None, int] | None = None,
) -> Overview:
	"""The overview of the billing page: one row per ERPNext customer in `entries_by_customer`, computed by calling
	`build_preview` with that customer's open entries and the same choices, and the entries in `unassigned`, whose
	customer mapping is still missing, counted apart.

	What no customer's preview holds is shown as well, and never priced: `excluded`, the excluded entries without a
	customer, counted on the unassigned row; `conflicts`, by customer the references of entries in `unassigned`
	whose project belongs to another customer while their Timesheet names this one, counted on that customer's row,
	which they block; `unreadable`, the Timesheets that cannot be read, each blocking the customer it names or
	counted on the unassigned row; `hidden`, by customer the number of open Timesheets the user may not read (None
	for those without a customer, counted on the unassigned row), each count blocking its customer. A customer named
	only in one of these gets a row of its own.

	A customer given with no entries gets a row with nothing open. Rows are ordered blocked, ready, nothing open,
	each by name ignoring case, then by the exact name, so the result is the same for any order of the input.

	Refused, besides what `build_preview` refuses: anything but a mapping, a blank customer name, the same reference
	twice anywhere, an entry missing its customer filed under a customer, and an entry in `unassigned` that does not
	miss its customer. A misfiled entry would leave a row that does not say its customer is blocked. Refused as
	well: an excluded entry that is not excluded, a conflict that names no entry of `unassigned` or one twice, and
	anything but an UnreadableTimesheet, or the same Timesheet twice, in `unreadable`, and a hidden count that is no
	whole number above zero.
	"""
	# Checked by the same function that checks them for every row, so they are refused even without a customer.
	build_preview(
		(), rule=rule, grouping=grouping, unit=unit, zone=zone, quantity_digits=quantity_digits, method=method
	)
	if not isinstance(entries_by_customer, Mapping):
		raise TypeError(
			f"the entries by customer are a mapping from name to entries, not {type(entries_by_customer).__name__}"
		)

	seen: set[str] = set()

	def once(entry: OpenEntry) -> None:
		if entry.reference in seen:
			raise ValueError(f"entry {entry.reference!r} appears twice")
		seen.add(entry.reference)

	without: list[OpenEntry] = []
	for entry in unassigned:
		if not isinstance(entry, OpenEntry):
			raise TypeError(f"an overview is built from OpenEntry values, not {type(entry).__name__}")
		if not _lacks_customer(entry):
			raise ValueError(f"entry {entry.reference} has a customer and belongs in that customer's row")
		once(entry)
		without.append(entry)

	kept_apart = 0
	for entry in excluded:
		if not isinstance(entry, OpenEntry):
			raise TypeError(f"an overview is built from OpenEntry values, not {type(entry).__name__}")
		if entry.state is not EntryState.EXCLUDED:
			raise ValueError(f"entry {entry.reference} is not excluded")
		once(entry)
		kept_apart += 1

	unassigned_references = {entry.reference for entry in without}
	in_conflict: set[str] = set()
	conflicting: dict[str, int] = {}
	for name, references in (conflicts or {}).items():
		customer = _customer(name)
		for reference in references:
			if reference not in unassigned_references or reference in in_conflict:
				raise ValueError(f"the conflict {reference!r} names no entry of the unassigned, or one twice")
			in_conflict.add(reference)
			conflicting[customer] = conflicting.get(customer, 0) + 1

	problems: dict[str, UnreadableTimesheet] = {}
	blocking: dict[str | None, int] = {}
	for value in unreadable:
		if not isinstance(value, UnreadableTimesheet):
			raise TypeError(f"an unreadable Timesheet is an UnreadableTimesheet, not {type(value).__name__}")
		if value.timesheet in problems:
			raise ValueError(f"Timesheet {value.timesheet!r} is unreadable twice")
		problems[value.timesheet] = value
		blocking[value.customer] = blocking.get(value.customer, 0) + 1

	if not isinstance(hidden or {}, Mapping):
		raise TypeError(
			f"the hidden entries are a mapping from customer to count, not {type(hidden).__name__}"
		)
	for name, count in (hidden or {}).items():
		if name is not None:
			_customer(name)
		# A customer listed with nothing hidden would be a row nobody asked for.
		if _number("count of hidden entries", count) < 1:
			raise ValueError(f"a count of hidden entries is above zero, got {count} for {name!r}")
	hiding = dict(hidden or {})

	rows = []
	named = [
		*entries_by_customer,
		*conflicting,
		*(name for name in blocking if name is not None),
		*(name for name in hiding if name is not None),
	]
	for name in dict.fromkeys(named):
		customer = _customer(name)
		preview = build_preview(
			entries_by_customer.get(name, ()),
			rule=rule,
			grouping=grouping,
			unit=unit,
			zone=zone,
			quantity_digits=quantity_digits,
			method=method,
			hidden=hiding.get(name, 0),
		)
		for value in (*preview.entries, *preview.left_out):
			if _lacks_customer(value.entry):
				raise ValueError(f"entry {value.entry.reference} has no customer, yet it was filed under one")
			once(value.entry)
		rows.append(_row(customer, preview, conflicting.get(name, 0), blocking.get(name, 0)))

	rows.sort(key=lambda row: (_STATUS_ORDER[row.status], row.customer.casefold(), row.customer))
	return Overview(
		rule=rule,
		grouping=grouping,
		unit=unit,
		rows=tuple(rows),
		unassigned=UnassignedRow(
			entries=len(without),
			recorded=sum(entry.seconds for entry in without),
			conflicts=len(in_conflict),
			excluded=kept_apart,
			unreadable=blocking.get(None, 0),
			hidden=hiding.get(None, 0),
		),
		unreadable=tuple(problems[name] for name in sorted(problems)),
	)


def overview_as_json(overview: Overview) -> dict:
	"""The overview as plain values for the page, in the same form as `preview_as_json`: Decimals as fixed-point
	text, durations with their seconds, exact and display hours and clock text. Every row keeps its counts per
	reason, so a filter chip and the row it filters always show the same numbers.

	What blocks a row without being one of its entries is kept apart from its counts, under "blocks": "conflict",
	entries filed with the unassigned whose project belongs to another customer while their Timesheet names this one,
	and "unreadable", its Timesheets that cannot be read. "unassigned_counts" splits the unassigned row by reason:
	"unmapped" (customer mapping missing) and "conflict" add up to its entries, "excluded" and "unreadable" are the
	excluded entries and unreadable Timesheets without a customer. "unreadable" names at most MAX_UNREADABLE
	Timesheets, by name, each with the customer its record names and the code of why; totals.unreadable counts all.
	"hidden" counts the open Timesheets the user may not read: per row under "counts" (not among its "entries"), in
	"unassigned_counts" for those without a customer, and over both in "totals"; nothing else is said of them."""
	totals = overview.totals
	unassigned = overview.unassigned
	recorded = unassigned.recorded
	return {
		"rule": overview.rule.value,
		"grouping": overview.grouping.value,
		"unit": _decimal(overview.unit),
		"customers": [
			{
				"customer": row.customer,
				"status": row.status.value,
				"amount": _decimal(row.amount),
				"duration": _duration_json(row.duration),
				"counts": {
					"entries": row.entries,
					"billed": row.billed,
					"left_out": row.entries - row.billed,
					LeftOutReason.UNMAPPED.value: row.unmapped,
					LeftOutReason.EXCLUDED.value: row.excluded,
					LeftOutReason.ZERO_DURATION.value: row.zero_duration,
					LeftOutReason.NO_RATE.value: row.no_rate,
					LeftOutReason.OTHER_COMPANY.value: row.other_company,
					LeftOutReason.STALE.value: row.stale,
					"hidden": row.hidden,
				},
				"blocks": {"conflict": row.conflicts, "unreadable": row.unreadable},
			}
			for row in overview.rows
		],
		"unassigned": {
			"entries": overview.unassigned.entries,
			"recorded": recorded,
			"recorded_text": clock(recorded),
			"recorded_hours": _decimal(hours(recorded)),
			"recorded_hours_display": _decimal(hours_for_display(recorded)),
		},
		"totals": {
			"duration": _duration_json(totals.duration),
			"amount": _decimal(totals.amount),
			"customers": {
				CustomerStatus.READY.value: totals.ready,
				CustomerStatus.BLOCKED.value: totals.blocked,
				CustomerStatus.NOTHING_OPEN.value: totals.nothing_open,
			},
			"unmapped": totals.unmapped,
			"unreadable": totals.unreadable,
			"stale": totals.stale,
			"hidden": totals.hidden,
		},
		"unassigned_counts": {
			LeftOutReason.UNMAPPED.value: unassigned.entries - unassigned.conflicts,
			"conflict": unassigned.conflicts,
			LeftOutReason.EXCLUDED.value: unassigned.excluded,
			"unreadable": unassigned.unreadable,
			"hidden": unassigned.hidden,
		},
		"unreadable": [
			{"timesheet": value.timesheet, "customer": value.customer, "reason": value.reason}
			for value in overview.unreadable[:MAX_UNREADABLE]
		],
	}
