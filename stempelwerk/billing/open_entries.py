"""The open entries of the site as the pure preview takes them, from the plain rows stempelwerk.billing.site reads.

Every decision about a stored Timesheet that needs no database is made here, so it is tested completely without a
bench: which time log is still open, which rows fall into a period, how a row becomes an `OpenEntry`, which
customer it is filed under, and which rows cannot be read with certainty. Such a row is never billed (fail closed):
it is returned by the name of its Timesheet, and the Frappe layer reports it.

A row is a mapping with the columns the site selects from a Timesheet and its one time log: name, log, customer,
employee, employee_name, state, missing_part, exclusion_reason, references, from_time, billing_rate, project,
project_name, activity_type, description and sales_invoice.

No Frappe import, so it is tested completely without a bench.
"""

import datetime
import math
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from zoneinfo import ZoneInfo

from stempelwerk.billing.preview import EntryState, OpenEntry, Period
from stempelwerk.mapping.rules import MappingKind, parse_missing_reason
from stempelwerk.timesheet_fields import load_references

# A Currency field of Frappe is a decimal(21,9) column, so no currency can be written finer than nine places.
MAX_PRECISION = 9


class UnreadableEntry(ValueError):
	"""A row that cannot be turned into an open entry with certainty, with the name of its Timesheet."""

	def __init__(self, timesheet: str, why: str):
		super().__init__(f"{timesheet}: {why}")
		self.timesheet = timesheet


@dataclass(frozen=True, slots=True)
class ReadEntry:
	"""An open entry and the ERPNext customer it is filed under; None when it has no customer to be filed under."""

	customer: str | None
	entry: OpenEntry


@dataclass(frozen=True, slots=True)
class Reading:
	"""The open entries of a period, and the Timesheets whose open time log could not be read, sorted by name."""

	entries: tuple[ReadEntry, ...]
	unreadable: tuple[str, ...]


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


def _entry(row: Mapping, zone: ZoneInfo, item: str) -> ReadEntry:
	try:
		state = EntryState(row["state"])
	except ValueError:
		raise ValueError(f"the state {row['state']!r} is none of the states") from None
	references = load_references(row["references"])
	if state is EntryState.READY and row["missing_part"]:
		raise ValueError("a ready entry names a missing mapping")
	# An exclusion is a person's and outlasts the fetch, which still records what it found missing; the excluded
	# entry is left out for its reason either way, so the missing part is not carried along.
	missing = parse_missing_reason(row["missing_part"] or "") if state is EntryState.UNMAPPED else ()
	begin = row["from_time"]
	if not isinstance(begin, datetime.datetime) or begin.tzinfo is not None:
		raise TypeError("the from_time of a time log is the naive wall-clock time of the site's zone")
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
		rate=rate_of(row["billing_rate"]),
		state=state,
		missing=missing,
		exclusion_reason=(row["exclusion_reason"] or "") if state is EntryState.EXCLUDED else "",
	)
	# An entry missing its customer mapping belongs to no customer, also when its project names another customer
	# than the mapping: then the Timesheet's customer is exactly what is in doubt.
	customer = None if MappingKind.CUSTOMER in missing else (row["customer"] or None)
	if customer is None and MappingKind.CUSTOMER not in missing and state is not EntryState.EXCLUDED:
		raise ValueError("the entry has no customer, yet it does not miss its customer mapping")
	return ReadEntry(customer, entry)


def read_entry(row: Mapping, *, zone: ZoneInfo, item: str) -> ReadEntry:
	"""The open entry of one row, its begin in `zone`, the site's zone, and `item` the item of the settings; an
	UnreadableEntry naming the Timesheet for anything that is not exactly what the app writes."""
	try:
		return _entry(row, zone, item)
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
) -> Reading:
	"""The open entries of `rows` in `period`. `invoiced` are the rows of the Timesheet tables (time_sheet,
	timesheet_detail) of every Sales Invoice that is a draft or submitted.

	A Timesheet with more than one open time log is unreadable: the recorded seconds of its references belong to the
	one entry the app wrote, and splitting them over two logs would be a guess."""
	if not isinstance(period, Period):
		raise TypeError(f"a period is a Period, not {type(period).__name__}")
	if not isinstance(zone, ZoneInfo):
		raise TypeError(f"zone must be a zoneinfo.ZoneInfo, not {type(zone).__name__}")
	if not isinstance(item, str):
		raise TypeError(f"the item is a string, not {type(item).__name__}")
	if not item.strip():
		raise ValueError("the item of the settings cannot be blank")
	pairs = frozenset((value["time_sheet"], value["timesheet_detail"] or "") for value in invoiced)
	open_rows = [value for value in rows if not is_invoiced(value, pairs)]
	logs = Counter(value["name"] for value in open_rows)
	entries: list[ReadEntry] = []
	unreadable: set[str] = set()
	for value in open_rows:
		if logs[value["name"]] > 1:
			unreadable.add(value["name"])
			continue
		try:
			found = read_entry(value, zone=zone, item=item)
		except UnreadableEntry as error:
			unreadable.add(error.timesheet)
			continue
		if period.contains(found.entry.begin, zone):
			entries.append(found)
	return Reading(entries=tuple(entries), unreadable=tuple(sorted(unreadable)))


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
