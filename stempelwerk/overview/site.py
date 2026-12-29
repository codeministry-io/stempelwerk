"""The overview read from a site: the imported Timesheets of a period, counted and listed with the rights of the
user who asks.

What a request means and how a stored value reads is decided in stempelwerk.overview.rules; this module asks the
database and nothing else. Frappe is imported inside each function, as in the other site modules, so that importing
the operations loads no site.

The rights of the user. Which Timesheets a user may read is decided by Frappe: `frappe.qb.get_query` with
`ignore_permissions=False` builds the query of the names with the filters of the rules and adds the conditions of the
session user to it (frappe/database/query.py at v16.62.0, Engine.get_query, which is what frappe.get_list runs
through frappe/model/qb_query.py): it refuses a user without the right to read or select Timesheets and without a
shared one (check_select_permission, get_permission_conditions), and narrows the others to their own documents
where the role says so, by their user permissions on every link field of the Timesheet (get_user_permission_conditions;
a link left empty passes unless the site applies user permissions strictly), by the permission query conditions of
hooks and server scripts, and widens them by the documents shared with them. The app then narrows them to the
companies the user may see, by the company of the connection and the one of the Timesheet: a User Permission on Company
that is limited to one DocType counts for Frappe there alone, and for the app everywhere
(stempelwerk.companies.timesheet_condition). Every statement below reads only Timesheets whose name is in that query,
so no count and no row comes from a Timesheet the user may not read. The fields read are all of permission level 0
(timesheet.json and timesheet_detail.json of ERPNext v16.61.0).

The size of a period. Nothing is loaded to be counted: the totals, the customers and the days are grouped and summed
by the database and come back as a handful of rows, and a page reads its hundred Timesheets with their one row in a
single statement. An answer takes a fixed number of statements, however many entries the period holds.
"""

from collections.abc import Iterable

from stempelwerk.api_contract import PAGE_SIZE, EntriesPage, EntriesRequest, Overview, OverviewRequest
from stempelwerk.mapping.rules import MappingKind
from stempelwerk.overview import rules

DOCTYPE = "Timesheet"
ROWS = "Timesheet Detail"
# The DocType and the field of the name to show for the parts that have one of their own: the title fields of
# customer.json and project.json in ERPNext v16.61.0. An Activity Type is named by its text, and the name of the
# employee stands on the Timesheet itself.
_TITLES = {
	MappingKind.CUSTOMER: ("Customer", "customer_name"),
	MappingKind.PROJECT: ("Project", "project_name"),
}


def export_mark_on(company: str | None) -> bool:
	"""Whether the export mark is switched on for the company of a request, or for any connection the user may see
	when it names none (stempelwerk.kimai.export.marks_after_import). Switched off, the app sets no mark, so the page
	hides what belongs to it; the marks the Timesheets hold are counted either way."""
	from stempelwerk import companies
	from stempelwerk.kimai import export

	named = companies.permitted() if company is None else [company]
	return any(export.marks_after_import(one) for one in named)


def overview(request: OverviewRequest) -> Overview:
	"""The totals per state and the missing kinds of the period and the customer, the customers of the period and
	the total without one."""
	groups = _groups(rules.overview_where(request))
	by_customer = _customer_groups(rules.customers_where(request))
	labels = _labels(MappingKind.CUSTOMER, (group["customer"] for group in by_customer))
	customers, without_customer = rules.customers(by_customer, labels)
	return Overview(
		request=request,
		export_mark=export_mark_on(request.company),
		totals=rules.totals(groups),
		missing=rules.missing(groups),
		customers=customers,
		without_customer=without_customer,
	)


def entries(request: EntriesRequest) -> EntriesPage:
	"""One page of the entries of the period, the customer and the state, with the count of all pages and the total
	of every day on the page."""
	where = rules.entries_where(request)
	day_groups = _day_groups(where)
	total = rules.matching(day_groups)
	start = rules.offset(request.page)
	# A page after the last is answered empty, without asking for its rows.
	rows = _rows(where, start) if start < total else []
	labels = {kind: _labels(kind, (row[kind.value.lower()] for row in rows)) for kind in _TITLES}
	return EntriesPage(
		request=request,
		total=total,
		entries=tuple(rules.entry(row, labels) for row in rows),
		days=rules.days(day_groups, (row["date"] for row in rows)),
	)


def _permitted(where: rules.Where):
	"""The query of the names of the Timesheets a request means, as far as the session user may read them."""
	import frappe

	from stempelwerk import companies

	def plain(conditions):
		return [
			[field, operator, list(value) if isinstance(value, tuple) else value]
			for field, operator, value in conditions
		]

	query = frappe.qb.get_query(
		DOCTYPE,
		fields=["name"],
		filters=plain(where.filters),
		or_filters=plain(where.or_filters) or None,
		ignore_permissions=False,
	)
	own = companies.timesheet_condition()
	return query if own is None else query.where(own)


def _counted(sheet):
	from frappe.query_builder.functions import Count, Sum

	return Count("*").as_("entries"), Sum(sheet[rules.TOTAL_HOURS]).as_("hours")


def _groups(where: rules.Where) -> list[dict]:
	"""The permitted Timesheets grouped by the stored values the totals are read from (rules.GROUP_KEYS)."""
	import frappe
	from frappe.query_builder import Case

	from stempelwerk.timesheet_fields import EXPORT_PENDING, EXPORTED_AT, MISSING_PART, STALE, STATE

	sheet = frappe.qb.DocType(DOCTYPE)
	marked = Case().when(sheet[EXPORTED_AT].isnull(), 0).else_(1)
	grouped = (sheet[STATE], sheet[MISSING_PART], sheet[STALE], sheet[EXPORT_PENDING], marked)
	return (
		frappe.qb.from_(sheet)
		.select(
			sheet[STATE].as_("state"),
			sheet[MISSING_PART].as_("missing_part"),
			sheet[STALE].as_("stale"),
			sheet[EXPORT_PENDING].as_("pending"),
			marked.as_("marked"),
			*_counted(sheet),
		)
		.where(sheet.name.isin(_permitted(where)))
		.groupby(*grouped)
		.run(as_dict=True)
	)


def _customer_groups(where: rules.Where) -> list[dict]:
	"""The permitted Timesheets grouped by customer and state (rules.CUSTOMER_GROUP_KEYS)."""
	import frappe

	from stempelwerk.timesheet_fields import STATE

	sheet = frappe.qb.DocType(DOCTYPE)
	return (
		frappe.qb.from_(sheet)
		.select(sheet[rules.CUSTOMER].as_("customer"), sheet[STATE].as_("state"), *_counted(sheet))
		.where(sheet.name.isin(_permitted(where)))
		.groupby(sheet[rules.CUSTOMER], sheet[STATE])
		.run(as_dict=True)
	)


def _day_groups(where: rules.Where) -> list[dict]:
	"""The permitted Timesheets grouped by the day they start (rules.DAY_GROUP_KEYS)."""
	import frappe

	sheet = frappe.qb.DocType(DOCTYPE)
	return (
		frappe.qb.from_(sheet)
		.select(sheet[rules.START_DATE].as_("date"), *_counted(sheet))
		.where(sheet.name.isin(_permitted(where)))
		.groupby(sheet[rules.START_DATE])
		.run(as_dict=True)
	)


def _rows(where: rules.Where, start: int) -> list[dict]:
	"""One page of the permitted Timesheets, latest day and start first, each with its first row (rules.ROW_KEYS).

	The app writes exactly one row per Timesheet, and its begin is the start of the entry. The row is joined by its
	position, so a Timesheet someone gave more rows is still listed once, and one without a row is listed too. The
	name settles the order of two entries that start at the same moment, so no entry moves between two pages."""
	import frappe
	from frappe.query_builder import Order

	from stempelwerk.timesheet_fields import (
		COMPANY,
		EXPORT_PENDING,
		EXPORTED_AT,
		KIMAI_ID,
		MISSING_PART,
		REFERENCES,
		STALE,
		STATE,
	)

	sheet, row = frappe.qb.DocType(DOCTYPE), frappe.qb.DocType(ROWS)
	return (
		frappe.qb.from_(sheet)
		.left_join(row)
		.on((row.parent == sheet.name) & (row.parenttype == DOCTYPE) & (row.idx == 1))
		.select(
			sheet.name.as_("timesheet"),
			sheet[KIMAI_ID].as_("kimai_id"),
			sheet[rules.START_DATE].as_("date"),
			sheet[COMPANY].as_("company"),
			sheet[rules.TOTAL_HOURS].as_("hours"),
			row.description.as_("description"),
			sheet[rules.CUSTOMER].as_("customer"),
			row.project.as_("project"),
			row.activity_type.as_("activity_type"),
			sheet.employee.as_("employee"),
			sheet.employee_name.as_("employee_name"),
			sheet[STATE].as_("state"),
			sheet[MISSING_PART].as_("missing_part"),
			sheet[STALE].as_("stale"),
			sheet[EXPORT_PENDING].as_("pending"),
			sheet[EXPORTED_AT].as_("exported_at"),
			sheet[REFERENCES].as_("references"),
		)
		.where(sheet.name.isin(_permitted(where)))
		.orderby(sheet[rules.START_DATE], order=Order.desc)
		.orderby(row.from_time, order=Order.desc)
		.orderby(sheet.name, order=Order.desc)
		.limit(PAGE_SIZE)
		.offset(start)
		.run(as_dict=True)
	)


def _labels(kind: MappingKind, names: Iterable[object]) -> dict[str, str]:
	"""The name to show for each of the named documents of a kind, as far as the session user may see it.

	Frappe's list query decides that as well: it gives the title of the documents their user permissions leave them
	to a user who may read the DocType, and to one who may only select it where the DocType shows its title in links
	(frappe/model/__init__.py at v16.62.0, get_permitted_fields), and drops the field otherwise. Without a name to
	show, the page shows the name of the document, which the Timesheet itself holds."""
	import frappe

	doctype, title = _TITLES[kind]
	wanted = sorted({str(name) for name in names if name})
	# Asked first, as Engine.check_select_permission asks it, because the list query refuses with a message.
	if not wanted or not frappe.has_permission(doctype, "select"):
		return {}
	found = frappe.get_list(
		doctype, fields=["name", title], filters={"name": ["in", wanted]}, limit=len(wanted)
	)
	return {document["name"]: document[title] for document in found if document.get(title)}
