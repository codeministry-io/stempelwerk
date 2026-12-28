"""The decisions of the overview, without a site: which Timesheets a request means, how the stored values of a
Timesheet read as the states of an entry, how grouped counts add up to the totals, and what a page holds.

The site layer (stempelwerk.overview.site) asks the database and nothing else: it hands the filters written here to
Frappe's query engine as they are, groups and counts in SQL, and gives the rows back to the functions below, keyed
as GROUP_KEYS, CUSTOMER_GROUP_KEYS, DAY_GROUP_KEYS and ROW_KEYS name them. So a total and a row of the list are read
by the same function and cannot disagree, and all of it is tested without a bench.

A filter is a triple of field, operator and value, the plain form Frappe's query engine takes (frappe/database/
query.py at v16.62.0, Engine.apply_filters). The engine joins `filters` with AND and adds `or_filters`, joined with
OR among themselves, as one more condition.

Nothing is guessed: an entry is mapped only when its Timesheet says exactly that, a stale reason or a missing kind
the app did not write names nothing, and a Kimai value that cannot be read is left out, never made up. The hours are
added as decimals, which is what the database sums a Float column to, and become a number only in the answer.

No Frappe import.
"""

import datetime
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType

from stempelwerk import timesheet_fields as fields
from stempelwerk.api_contract import (
	NO_CUSTOMER,
	PAGE_SIZE,
	CustomerTotal,
	Day,
	EntriesRequest,
	Entry,
	EntryState,
	KimaiValue,
	Mark,
	OverviewRequest,
	Part,
	Period,
	StaleReason,
	StateFilter,
	Total,
	Totals,
)
from stempelwerk.mapping.rules import MappingError, MappingKind, parse_missing_reason

# The fields of ERPNext's Timesheet the overview reads (erpnext/projects/doctype/timesheet/timesheet.json at
# v16.61.0): the day of its earliest row, which ERPNext sets on every save (timesheet.py, set_dates), its customer
# and the sum of the hours of its rows.
START_DATE = "start_date"
CUSTOMER = "customer"
TOTAL_HOURS = "total_hours"

# The keys of the rows the site hands in. A group is the Timesheets that share the stored values named first; the
# last two keys of each are their number and the sum of their hours.
GROUP_KEYS = ("state", "missing_part", "stale", "pending", "marked", "entries", "hours")
CUSTOMER_GROUP_KEYS = ("customer", "state", "entries", "hours")
DAY_GROUP_KEYS = ("date", "entries", "hours")
ROW_KEYS = (
	"timesheet",
	"kimai_id",
	"date",
	"company",
	"hours",
	"description",
	"customer",
	"project",
	"activity_type",
	"employee",
	"employee_name",
	"state",
	"missing_part",
	"stale",
	"pending",
	"exported_at",
	"references",
)

type Filter = tuple[str, str, object]


@dataclass(frozen=True, slots=True)
class Where:
	"""The Timesheets a request means: every filter of `filters`, and one of `or_filters` when there are any."""

	filters: tuple[Filter, ...]
	or_filters: tuple[Filter, ...]


# --- the period and the filters -------------------------------------------------------------------------------------


def bounds(period: Period) -> tuple[str, str]:
	"""The first and the last day of a period as the database compares them, both included."""
	return period.first.isoformat(), period.last.isoformat()


def _in_period(period: Period) -> tuple[Filter, ...]:
	# An imported entry is a Timesheet with a Kimai id that is not cancelled; it belongs to the day it starts.
	return (
		("docstatus", "<", 2),
		(fields.KIMAI_ID, "is", "set"),
		(START_DATE, "between", bounds(period)),
	)


def _of_customer(customer: str | None) -> tuple[Filter, ...]:
	if customer is None:
		return ()
	if customer == NO_CUSTOMER:
		return ((CUSTOMER, "is", "not set"),)
	return ((CUSTOMER, "=", customer),)


def _of_company(company: str | None) -> tuple[Filter, ...]:
	# The company whose connection imported the entry, which stays when someone changes the one of the Timesheet.
	return () if company is None else ((fields.COMPANY, "=", company),)


# What each state of the filter asks of a Timesheet. Unmapped is everything state_of does not read as mapped: a
# comparison alone would leave out an empty state, so it is one of two conditions.
_IN_STATE: Mapping[StateFilter, Where] = MappingProxyType(
	{
		StateFilter.ALL: Where((), ()),
		StateFilter.MAPPED: Where(((fields.STATE, "=", fields.State.MAPPED.value),), ()),
		StateFilter.UNMAPPED: Where(
			(), ((fields.STATE, "!=", fields.State.MAPPED.value), (fields.STATE, "is", "not set"))
		),
		StateFilter.MARK_SET: Where(((fields.EXPORTED_AT, "is", "set"),), ()),
		StateFilter.MARK_PENDING: Where(
			((fields.EXPORTED_AT, "is", "not set"), (fields.EXPORT_PENDING, "=", 1)), ()
		),
		# The reasons stale_of reads, not every text that is set, so the list holds what the total counts.
		StateFilter.STALE: Where(((fields.STALE, "in", tuple(reason.value for reason in fields.Stale)),), ()),
	}
)


def customers_where(request: OverviewRequest) -> Where:
	"""The Timesheets the customers of the filter are counted from: those of the period and the company,
	whatever customer is chosen."""
	return Where((*_in_period(request.period), *_of_company(request.company)), ())


def overview_where(request: OverviewRequest) -> Where:
	"""The Timesheets the totals are counted from: those of the period and the customer, in every state."""
	return Where(
		(*_in_period(request.period), *_of_company(request.company), *_of_customer(request.customer)), ()
	)


def entries_where(request: EntriesRequest) -> Where:
	"""The Timesheets the list holds on all its pages: those of the period, the customer and the state."""
	state = _IN_STATE[StateFilter(request.state)]
	return Where(
		(
			*_in_period(request.period),
			*_of_company(request.company),
			*_of_customer(request.customer),
			*state.filters,
		),
		state.or_filters,
	)


# --- the stored values of a Timesheet as the states of an entry -----------------------------------------------------


def state_of(stored: object) -> EntryState:
	"""The state of an entry: mapped only when the Timesheet says exactly that."""
	return EntryState.MAPPED if stored == fields.State.MAPPED.value else EntryState.UNMAPPED


def stale_of(stored: object) -> StaleReason | None:
	"""The stale reason of a stored text, or None for an empty one and for one the app does not write."""
	if stored == fields.Stale.GONE.value:
		return StaleReason.GONE
	if stored == fields.Stale.CHANGED.value:
		return StaleReason.CHANGED
	return None


def mark_of(exported_at: object, pending: object) -> Mark:
	"""The export mark of an entry: set once the Timesheet holds the time Kimai took it, pending while only the flag
	is set, and none otherwise."""
	if exported_at:
		return Mark.SET
	return Mark.PENDING if pending else Mark.NONE


def missing_of(state: object, stored: object) -> tuple[MappingKind, ...]:
	"""The kinds an unmapped entry has no mapping for, in the order of MappingKind. A mapped entry misses nothing,
	and a reason the app did not write names no kind."""
	if state_of(state) is EntryState.MAPPED or not isinstance(stored, str):
		return ()
	try:
		return parse_missing_reason(stored)
	except MappingError:
		return ()


# --- the totals -----------------------------------------------------------------------------------------------------


def _hours(value: object) -> Decimal:
	# The database sums a Float column, a decimal(21,9) in Frappe, to a Decimal, and to NULL when it adds nothing.
	if value is None:
		return Decimal(0)
	return value if isinstance(value, Decimal) else Decimal(str(value))


class _Sum:
	"""A number of entries and their hours while they are added."""

	__slots__ = ("entries", "hours")

	def __init__(self):
		self.entries = 0
		self.hours = Decimal(0)

	def add(self, group: Mapping[str, object]) -> None:
		self.entries += int(group["entries"])  # type: ignore[call-overload]
		self.hours += _hours(group["hours"])

	def total(self) -> Total:
		return Total(self.entries, float(self.hours))


def totals(groups: Iterable[Mapping[str, object]]) -> Totals:
	"""The totals per state of grouped Timesheets, each group keyed as GROUP_KEYS: `marked` says whether the
	Timesheets of the group hold the time Kimai took the mark."""
	sums = {key: _Sum() for key in ("all", "mapped", "unmapped", "stale", "mark_set", "mark_pending")}
	for group in groups:
		sums["all"].add(group)
		sums[state_of(group["state"]).value].add(group)
		if stale_of(group["stale"]) is not None:
			sums["stale"].add(group)
		mark = mark_of(group["marked"], group["pending"])
		if mark is not Mark.NONE:
			sums[f"mark_{mark.value}"].add(group)
	return Totals(**{key: value.total() for key, value in sums.items()})


def missing(groups: Iterable[Mapping[str, object]]) -> dict[MappingKind, int]:
	"""How many unmapped entries miss a mapping of each kind, from the same groups as the totals. An entry that
	misses two kinds is counted under both."""
	counts = dict.fromkeys(MappingKind, 0)
	for group in groups:
		for kind in missing_of(group["state"], group["missing_part"]):
			counts[kind] += int(group["entries"])  # type: ignore[call-overload]
	return counts


# --- the customers of the period ------------------------------------------------------------------------------------


def customers(
	groups: Iterable[Mapping[str, object]], labels: Mapping[str, str]
) -> tuple[tuple[CustomerTotal, ...], Total]:
	"""The customers of the filter and the total of the entries without a customer, from Timesheets grouped by
	customer and state and keyed as CUSTOMER_GROUP_KEYS. `labels` holds the name to show for a customer; one without
	is shown by its own name. The customers are in the order of the name shown, whatever its case."""
	sums: dict[str, _Sum] = {}
	unmapped: dict[str, int] = {}
	without = _Sum()
	for group in groups:
		name = group["customer"]
		if not name:
			without.add(group)
			continue
		sums.setdefault(str(name), _Sum()).add(group)
		if state_of(group["state"]) is EntryState.UNMAPPED:
			unmapped[str(name)] = unmapped.get(str(name), 0) + int(group["entries"])  # type: ignore[call-overload]
	listed = [
		CustomerTotal(name, labels.get(name) or name, value.total(), unmapped.get(name, 0))
		for name, value in sums.items()
	]
	listed.sort(key=lambda customer: (customer.label.casefold(), customer.customer))
	return tuple(listed), without.total()


# --- the pages ------------------------------------------------------------------------------------------------------


def offset(page: int) -> int:
	"""How many entries come before a page, which counts from 1."""
	if type(page) is not int or page < 1:
		raise ValueError(f"a page must be a whole number from 1, got {page!r}")
	return (page - 1) * PAGE_SIZE


def matching(day_groups: Iterable[Mapping[str, object]]) -> int:
	"""How many entries match a request on all pages, from the Timesheets grouped by day (DAY_GROUP_KEYS)."""
	return sum(int(group["entries"]) for group in day_groups)  # type: ignore[call-overload]


def days(day_groups: Iterable[Mapping[str, object]], on_page: Iterable[datetime.date]) -> tuple[Day, ...]:
	"""The days of the entries on a page, latest first, each with the total of all its matching entries, also those
	on another page. A day on the page that the count does not hold is refused: the two were read apart."""
	counted = {group["date"]: group for group in day_groups}
	found = []
	for date in sorted(set(on_page), reverse=True):
		if date not in counted:
			raise ValueError(f"no total for {date.isoformat()}, a day on the page")
		total = _Sum()
		total.add(counted[date])
		found.append(Day(date, total.total()))
	return tuple(found)


# --- an entry of the list -------------------------------------------------------------------------------------------


def _references(stored: object) -> fields.KimaiReferences | None:
	try:
		return fields.load_references(stored)  # type: ignore[arg-type]
	except fields.ReferencesError:
		return None


def _kimai_id(stored: object) -> int:
	# 0 is no Kimai id: Kimai counts from 1.
	try:
		return fields.parse_kimai_id(stored)  # type: ignore[arg-type]
	except ValueError:
		return 0


def _part(kind: MappingKind, value: object, label: object, references: fields.KimaiReferences | None) -> Part:
	kimai = None
	if references is not None:
		reference = references.of(kind)
		kimai = KimaiValue(reference.id, reference.name)
	if not value:
		return Part(None, None, kimai)
	return Part(str(value), str(label or value), kimai)


def entry(row: Mapping[str, object], labels: Mapping[MappingKind, Mapping[str, str]]) -> Entry:
	"""One entry of the list, from a Timesheet and the one row the app writes, keyed as ROW_KEYS. `labels` holds the
	names to show for the customers and the projects; a document without one is shown by its own name. The employee
	is shown by the name its Timesheet carries, the activity type by its own.

	A Kimai id the app did not write reads as 0, which is no id in Kimai, and references that cannot be read leave
	the Kimai values out; the row stays in the list either way, since it was counted."""
	references = _references(row["references"])
	shown = {kind: labels.get(kind, {}) for kind in (MappingKind.CUSTOMER, MappingKind.PROJECT)}
	return Entry(
		timesheet=str(row["timesheet"]),
		kimai_id=_kimai_id(row["kimai_id"]),
		date=row["date"],  # type: ignore[arg-type]
		company=row["company"] or None,  # type: ignore[arg-type]
		hours=float(_hours(row["hours"])),
		description=str(row["description"] or ""),
		customer=_part(
			MappingKind.CUSTOMER,
			row["customer"],
			shown[MappingKind.CUSTOMER].get(row["customer"]),  # type: ignore[arg-type]
			references,
		),
		project=_part(
			MappingKind.PROJECT,
			row["project"],
			shown[MappingKind.PROJECT].get(row["project"]),  # type: ignore[arg-type]
			references,
		),
		activity=_part(MappingKind.ACTIVITY, row["activity_type"], None, references),
		user=_part(MappingKind.USER, row["employee"], row["employee_name"], references),
		state=state_of(row["state"]),
		missing=missing_of(row["state"], row["missing_part"]),
		stale=stale_of(row["stale"]),
		mark=mark_of(row["exported_at"], row["pending"]),
		marked_at=row["exported_at"] or None,  # type: ignore[arg-type]
	)
