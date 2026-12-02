"""The open entries of the site as the pure preview takes them, from the plain rows stempelwerk.billing.site reads.

Every decision about a stored Timesheet that needs no database is made here, so it is tested completely without a
bench: which time log is still open, which rows fall into a period, how a row becomes an `OpenEntry`, which
customer it is filed under, and which rows cannot be read with certainty. Such a row is never billed (fail closed):
it is returned by the name of its Timesheet, and the Frappe layer reports it.

A row is a mapping with the columns the site selects from a Timesheet and its one time log: name, log, customer,
employee, employee_name, state, missing_part, exclusion_reason, references, from_time, billing_rate, project,
project_name, activity_type, description, sales_invoice and stale_reason.

No Frappe import, so it is tested completely without a bench.
"""

import datetime
import math
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from zoneinfo import ZoneInfo

from stempelwerk.billing.preview import EntryState, OpenEntry, Period, StaleReason, UnreadableTimesheet
from stempelwerk.mapping.rules import (
	PROJECT_OF_OTHER_CUSTOMER,
	MappingKind,
	MissingPart,
	parse_missing_reason,
)
from stempelwerk.timesheet_fields import Stale, load_references

# A Currency field of Frappe is a decimal(21,9) column, so no currency can be written finer than nine places.
MAX_PRECISION = 9


class UnreadableReason(StrEnum):
	"""Why a Timesheet cannot be read with certainty, as a stable code the page translates."""

	SEVERAL_TIME_LOGS = "several_time_logs"
	STATE = "state"
	REFERENCES = "references"
	BEGIN = "begin"
	RATE = "rate"
	CUSTOMER = "customer"
	RECORD = "record"


class UnreadableEntry(ValueError):
	"""A row that cannot be turned into an open entry with certainty, with the name of its Timesheet and why."""

	def __init__(self, timesheet: str, why: str, reason: UnreadableReason = UnreadableReason.RECORD):
		super().__init__(f"{timesheet}: {why}")
		self.timesheet = timesheet
		self.reason = reason


class _Unreadable(ValueError):
	# One part of a row that is not what the app writes, with the code of that part.
	def __init__(self, reason: UnreadableReason, why: str):
		super().__init__(why)
		self.reason = reason


def _part(reason: UnreadableReason, read, *values):
	try:
		return read(*values)
	except (TypeError, ValueError) as error:
		raise _Unreadable(reason, str(error)) from None


@dataclass(frozen=True, slots=True)
class ReadEntry:
	"""An open entry and the ERPNext customer it is filed under; None when it has no customer to be filed under.

	`conflict` names the customer of the Timesheet when its mapped project belongs to another customer (the missing
	part mapping.rules.PROJECT_OF_OTHER_CUSTOMER): the entry is filed under no customer, and it blocks this one."""

	customer: str | None
	entry: OpenEntry
	conflict: str | None = None


@dataclass(frozen=True, slots=True)
class Reading:
	"""The open entries of a period, and the Timesheets whose open time log could not be read, sorted by name: as
	names in `unreadable`, and with the customer each names and the code of why in `problems`."""

	entries: tuple[ReadEntry, ...]
	unreadable: tuple[str, ...]
	problems: tuple[UnreadableTimesheet, ...] = ()


def period_bounds(period: Period) -> tuple[datetime.datetime, datetime.datetime]:
	"""The bounds of a query on the time log's from_time: from the first midnight of the period, included, to the
	midnight after its last day, excluded. Frappe stores a Datetime as the naive wall-clock time of the site's zone,
	so its date is the date in that zone, the one `Period.contains` takes."""
	if not isinstance(period, Period):
		raise TypeError(f"a period is a Period, not {type(period).__name__}")
	start = datetime.datetime.combine(period.first, datetime.time())
	end = datetime.datetime.combine(period.last + datetime.timedelta(days=1), datetime.time())
	return start, end


def unit_of(precision: object) -> Decimal:
	"""The smallest amount of a currency written with `precision` decimal places: 2 gives 0.01."""
	if isinstance(precision, bool) or not isinstance(precision, int):
		raise TypeError(f"a precision is an int, not {type(precision).__name__}")
	if not 0 <= precision <= MAX_PRECISION:
		raise ValueError(f"a currency precision lies between 0 and {MAX_PRECISION}, got {precision}")
	return Decimal(1).scaleb(-precision)


def rate_of(stored: object) -> Decimal | None:
	"""The billing rate of a time log as a Decimal, or None for no rate.

	Frappe's MariaDB driver hands a decimal column over as a float. The shortest text that reads back as the same
	float is the decimal the column holds whenever it has at most 15 significant digits, which every rate has, so
	the rate is taken from that text and not from the binary expansion of the float (0.1 stays 0.1).

	Zero is None: ERPNext stores 0 both for a rate that was never found and for a price of zero, and the preview
	bills a zero rate but leaves out an entry without one. Taking the gap for a price would bill work at nothing."""
	if stored is None:
		return None
	if isinstance(stored, bool):
		raise TypeError("a rate is a number, not a bool")
	if isinstance(stored, float):
		if not math.isfinite(stored):
			raise ValueError(f"a rate must be finite, got {stored}")
		value = Decimal(repr(stored))
	elif isinstance(stored, int | Decimal):
		value = Decimal(stored)
	else:
		raise TypeError(f"a rate is a number, not {type(stored).__name__}")
	if not value.is_finite() or value < 0:
		raise ValueError(f"a rate must be finite and not negative, got {value}")
	return None if value == 0 else value


def _state(value: object) -> EntryState:
	try:
		return EntryState(value)
	except ValueError:
		raise ValueError(f"the state {value!r} is none of the states") from None


def _stale(value: object) -> StaleReason | None:
	# An empty select value is a Timesheet that matches Kimai; anything else must be one of the values the fetch
	# writes, or the mark cannot be read and the row is never billed (fail closed).
	if value is None or value == "":
		return None
	if not isinstance(value, str):
		raise TypeError(f"the stale reason is a text, not {type(value).__name__}")
	try:
		stored = Stale(value)
	except ValueError:
		raise ValueError(f"the stale reason {value!r} is none of the reasons") from None
	return StaleReason.GONE if stored is Stale.GONE else StaleReason.CHANGED


def _begin(value: object) -> datetime.datetime:
	if not isinstance(value, datetime.datetime) or value.tzinfo is not None:
		raise TypeError("the from_time of a time log is the naive wall-clock time of the site's zone")
	return value


def _entry(row: Mapping, zone: ZoneInfo, item: str, company: str | None = None) -> ReadEntry:
	state = _part(UnreadableReason.STATE, _state, row["state"])
	# Only the reader of open entries selects the mark; a row read for the report of an invoice has none, and a
	# Timesheet on an invoice is not open to go stale.
	stale = _part(UnreadableReason.STATE, _stale, row.get("stale_reason"))
	references = _part(UnreadableReason.REFERENCES, load_references, row["references"])
	if state is EntryState.READY and row["missing_part"]:
		raise _Unreadable(UnreadableReason.STATE, "a ready entry names a missing mapping")
	# An exclusion is a person's and outlasts the fetch, which still records what it found missing; the excluded
	# entry is left out for its reason either way, so the missing part is not carried along.
	missing = (
		_part(UnreadableReason.STATE, parse_missing_reason, row["missing_part"] or "")
		if state is EntryState.UNMAPPED
		else ()
	)
	# The Kimai value of each missing kind, from the references the fetch stored with the entry, so the page offers
	# the mapping of exactly that value. They were read in full above, so every kind has its value here.
	missing_parts = tuple(
		MissingPart(kind, reference.id, reference.name)
		for kind in missing
		for reference in (references.of(kind),)
	)
	begin = _part(UnreadableReason.BEGIN, _begin, row["from_time"])
	rate = _part(UnreadableReason.RATE, rate_of, row["billing_rate"])
	employee_name = row["employee_name"] or ""
	person = employee_name if row["employee"] and employee_name.strip() else references.user.name
	# The project's own name, which a person reads, not the name of its record, which a naming series may make;
	# without a project, the name it has in Kimai, so an unmapped entry still says what it was recorded on.
	project = (row["project_name"] or row["project"]) if row["project"] else references.project.name
	activity = row["activity_type"] or references.activity.name
	entry = OpenEntry(
		reference=row["name"],
		begin=begin.replace(tzinfo=zone),
		person=person,
		project=project,
		activity=activity,
		item=item,
		description=row["description"] or "",
		seconds=references.seconds,
		rate=rate,
		state=state,
		missing=missing,
		exclusion_reason=(row["exclusion_reason"] or "") if state is EntryState.EXCLUDED else "",
		missing_parts=missing_parts,
		# A Timesheet the fetch gave another company's project (or no company at all) is not the invoice's to bill.
		other_company=company is not None and row.get("company") != company,
		# Left out by the preview (LeftOutReason.STALE); the entry stays filed under its customer, so its row names it.
		stale=stale,
	)
	# An entry missing its customer mapping belongs to no customer, also when its project names another customer
	# than the mapping: then the Timesheet's customer is exactly what is in doubt. That customer is kept apart as
	# the one the conflict blocks, so the doubt shows where a person looks for it.
	customer = None if MappingKind.CUSTOMER in missing else (row["customer"] or None)
	if customer is None and MappingKind.CUSTOMER not in missing and state is not EntryState.EXCLUDED:
		raise _Unreadable(
			UnreadableReason.CUSTOMER, "the entry has no customer, yet it does not miss its customer mapping"
		)
	conflict = (
		(row["customer"] or None)
		if state is EntryState.UNMAPPED and row["missing_part"] == PROJECT_OF_OTHER_CUSTOMER
		else None
	)
	return ReadEntry(customer, entry, conflict)


def read_entry(row: Mapping, *, zone: ZoneInfo, item: str, company: str | None = None) -> ReadEntry:
	"""The open entry of one row, its begin in `zone`, the site's zone, and `item` the item of the settings; an
	UnreadableEntry naming the Timesheet and the code of the part for anything that is not exactly what the app
	writes, UnreadableReason.RECORD when the parts read but contradict each other. With `company`, the company of
	the invoice, an entry whose Timesheet names another company is marked so (OpenEntry.other_company)."""
	try:
		return _entry(row, zone, item, company)
	except _Unreadable as error:
		raise UnreadableEntry(row["name"], str(error), error.reason) from None
	except (TypeError, ValueError) as error:
		raise UnreadableEntry(row["name"], str(error)) from None


def is_invoiced(row: Mapping, invoiced: frozenset[tuple[str, str]]) -> bool:
	"""Whether the time log of a row is on a draft or submitted Sales Invoice. `invoiced` holds the pairs of
	Timesheet and time log of those invoices' Timesheet tables, '' for a row that names no time log."""
	if row["sales_invoice"]:
		return True
	return (row["name"], row["log"]) in invoiced or (row["name"], "") in invoiced


def read_entries(
	rows: Iterable[Mapping],
	invoiced: Iterable[Mapping],
	*,
	period: Period,
	zone: ZoneInfo,
	item: str,
	company: str | None = None,
) -> Reading:
	"""The open entries of `rows` in `period`. `invoiced` are the rows of the Timesheet tables (time_sheet,
	timesheet_detail) of every Sales Invoice that is a draft or submitted.

	A Timesheet with more than one open time log is unreadable: the recorded seconds of its references belong to the
	one entry the app wrote, and splitting them over two logs would be a guess."""
	if not isinstance(period, Period):
		raise TypeError(f"a period is a Period, not {type(period).__name__}")
	_check_choices(zone, item)
	found, problems = _open(rows, invoiced, zone, item, company)
	entries = [value for value in found if period.contains(value.entry.begin, zone)]
	names = tuple(sorted(problems))
	return Reading(entries=tuple(entries), unreadable=names, problems=tuple(problems[name] for name in names))


def _check_choices(zone: object, item: object) -> None:
	if not isinstance(zone, ZoneInfo):
		raise TypeError(f"zone must be a zoneinfo.ZoneInfo, not {type(zone).__name__}")
	if not isinstance(item, str):
		raise TypeError(f"the item is a string, not {type(item).__name__}")
	if not item.strip():
		raise ValueError("the item of the settings cannot be blank")


def _open(
	rows: Iterable[Mapping],
	invoiced: Iterable[Mapping],
	zone: ZoneInfo,
	item: str,
	company: str | None = None,
) -> tuple[list[ReadEntry], dict[str, UnreadableTimesheet]]:
	"""The open entries of the rows that read with certainty, whatever their period, and the Timesheets that do not,
	by name: the one reading behind read_entries and read_selection."""
	pairs = frozenset((value["time_sheet"], value["timesheet_detail"] or "") for value in invoiced)
	open_rows = [value for value in rows if not is_invoiced(value, pairs)]
	logs = Counter(value["name"] for value in open_rows)
	entries: list[ReadEntry] = []
	# The customer a Timesheet's record names is all that is known of an unreadable one; it is the customer whose
	# answer would otherwise look complete, so it is the one blocked (fail closed).
	problems: dict[str, UnreadableTimesheet] = {}
	for value in open_rows:
		if logs[value["name"]] > 1:
			reason: UnreadableReason | None = UnreadableReason.SEVERAL_TIME_LOGS
		else:
			try:
				found = read_entry(value, zone=zone, item=item, company=company)
				reason = None
			except UnreadableEntry as error:
				reason = error.reason
		if reason is not None:
			customer = (
				value["customer"]
				if isinstance(value["customer"], str) and value["customer"].strip()
				else None
			)
			problems.setdefault(value["name"], UnreadableTimesheet(value["name"], customer, reason.value))
			continue
		entries.append(found)
	return entries, problems


class NotOpen(ValueError):
	"""Names of a selection that are no open entry read with certainty, sorted, so a message names them in a fixed
	order."""

	def __init__(self, names: Iterable[str]):
		self.names = tuple(sorted(names))
		super().__init__(", ".join(self.names))


def read_selection(
	rows: Iterable[Mapping],
	invoiced: Iterable[Mapping],
	names: Iterable[str],
	*,
	zone: ZoneInfo,
	item: str,
) -> tuple[OpenEntry, ...]:
	"""The open entries of the Timesheets `names`, in that order and whatever period they fall into: what the page
	adds up for a selection. `rows` are the rows of those Timesheets as the site selects them, without a period, and
	`invoiced` as for read_entries. Every name that is no open entry read with certainty raises NotOpen naming all of
	them: a Timesheet the site does not hold, one cancelled or not from Kimai (no row), one whose time log is on an
	invoice, one that cannot be read, and one marked stale, whose stored hours are not Kimai's and never billed (the
	preview's LeftOutReason.STALE). A sum over part of a selection would show a figure the person did not ask for.

	An excluded entry is taken whatever its stale mark: the page shows it as excluded, since a person's exclusion
	outlasts the mark, and offers to take it back in, so it can be selected. It adds up as every excluded entry does,
	its recorded seconds rounded by the rule; none of it is billed either way."""
	_check_choices(zone, item)
	found, _problems = _open(rows, invoiced, zone, item)
	by_name = {
		value.entry.reference: value.entry
		for value in found
		if value.entry.stale is None or value.entry.state is EntryState.EXCLUDED
	}
	wanted = tuple(names)
	not_open = [name for name in wanted if name not in by_name]
	if not_open:
		raise NotOpen(not_open)
	return tuple(by_name[name] for name in wanted)


def count_hidden(
	rows: Iterable[Mapping],
	invoiced: Iterable[Mapping],
	readable: Iterable[str],
	customers: Iterable[str],
) -> dict[str | None, int]:
	"""The open Timesheets among `rows` the user may not read, counted once each by the customer their record names:
	`readable` are the Timesheets the user may read, `customers` the customers they may read, and `invoiced` as for
	read_entries, so a Timesheet that is no longer open counts for nothing. A Timesheet without a customer counts
	under None, with the unassigned. One of a customer the user may not read is counted nowhere: naming that customer
	would tell the user of work they may not know of, and they cannot bill that customer at all."""
	allowed, known = set(readable), set(customers)
	pairs = frozenset((value["time_sheet"], value["timesheet_detail"] or "") for value in invoiced)
	found: dict[str | None, set[str]] = {}
	for value in rows:
		if value["name"] in allowed or is_invoiced(value, pairs):
			continue
		named = value["customer"]
		customer = named if isinstance(named, str) and named.strip() else None
		if customer is not None and customer not in known:
			continue
		found.setdefault(customer, set()).add(value["name"])
	return {customer: len(names) for customer, names in found.items()}


@dataclass(frozen=True, slots=True)
class Sorted:
	"""The entries of a reading as build_overview takes them: by customer; those missing their customer mapping;
	the excluded ones without a customer, which are shown and never billed; and per customer the references of the
	entries among the unassigned whose project belongs to another customer than the one their Timesheet names."""

	customers: dict[str, list[OpenEntry]]
	unassigned: list[OpenEntry]
	excluded: list[OpenEntry]
	conflicts: dict[str, list[str]]


def sort_out(entries: Iterable[ReadEntry]) -> Sorted:
	"""The entries sorted for the overview, see Sorted."""
	values = list(entries)
	customers, unassigned = by_customer(values)
	conflicts: dict[str, list[str]] = {}
	for value in values:
		if value.conflict is not None:
			conflicts.setdefault(value.conflict, []).append(value.entry.reference)
	excluded = [
		value.entry
		for value in values
		if value.customer is None and MappingKind.CUSTOMER not in value.entry.missing
	]
	return Sorted(customers, unassigned, excluded, conflicts)


def for_customer(entries: Iterable[ReadEntry], customer: str) -> list[OpenEntry]:
	"""The entries of a customer's preview and draft: those filed under it, and those whose project belongs to
	another customer while their Timesheet names this one. The latter are unmapped, so they are left out and block
	the draft, as they block the customer's row of the overview: no draft goes out while its work is in doubt."""
	return [value.entry for value in entries if customer in (value.customer, value.conflict)]


def without_customer(entries: Iterable[ReadEntry]) -> list[OpenEntry]:
	"""The entries without a customer: those missing their customer mapping and the excluded ones without one.
	None of them is ever billed; the page lists them to offer the mapping."""
	return [value.entry for value in entries if value.customer is None]


def by_customer(entries: Iterable[ReadEntry]) -> tuple[dict[str, list[OpenEntry]], list[OpenEntry]]:
	"""The entries filed by customer, and apart from them those missing their customer mapping, as build_overview
	takes them. An excluded entry without a customer is in neither: no row can show it, and it is never billed."""
	customers: dict[str, list[OpenEntry]] = {}
	unassigned: list[OpenEntry] = []
	for value in entries:
		if value.customer is not None:
			customers.setdefault(value.customer, []).append(value.entry)
		elif MappingKind.CUSTOMER in value.entry.missing:
			unassigned.append(value.entry)
	return customers, unassigned


def of_customer(entries: Iterable[ReadEntry], customer: str) -> list[OpenEntry]:
	"""The entries filed under one customer, the same ones its row of the overview counts."""
	return [value.entry for value in entries if value.customer == customer]
