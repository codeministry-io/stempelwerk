"""Reads what the rules for the period, the hours and the numbers of a project need (stempelwerk.sync.project_fields)
from ERPNext: the project and the order it is linked to. The run and the plan a person confirms both read it here, so
they judge the same values.

It reads whatever the user may see: what goes to Kimai is decided by the release of the project and not by who saved it.
Frappe is imported inside the function, as in the other site modules."""

from collections.abc import Iterable

from stempelwerk.project_fields import HOURS_BUDGET, HOURS_MONTHLY
from stempelwerk.sync.project_fields import Order, Source


def sources(projects: Iterable[str]) -> dict[str, Source]:
	"""The projects of these names as the rules take them; one that does not exist is left out. An order that is gone
	counts as none, and of an order of another company than that of its project nothing is handed on but that it is one:
	ERPNext offers only orders of the same company in the form, but takes any."""
	import frappe

	names = sorted(set(projects))
	if not names:
		return {}
	rows = frappe.get_all(
		"Project",
		filters={"name": ["in", names]},
		fields=[
			"name",
			"company",
			"expected_start_date",
			"expected_end_date",
			"sales_order",
			HOURS_BUDGET,
			HOURS_MONTHLY,
		],
		order_by="name asc",
	)
	linked = sorted({row.sales_order for row in rows if row.sales_order})
	orders = (
		{
			order.name: order
			for order in frappe.get_all(
				"Sales Order",
				filters={"name": ["in", linked]},
				fields=["name", "company", "docstatus", "po_no", "po_date"],
			)
		}
		if linked
		else {}
	)
	return {
		row.name: Source(
			name=row.name,
			start=row.expected_start_date,
			end=row.expected_end_date,
			hours=row[HOURS_BUDGET],
			monthly=bool(row[HOURS_MONTHLY]),
			order=_order(orders.get(row.sales_order), row.company),
		)
		for row in rows
	}


def foreign(order_company: str | None, project_company: str | None) -> bool:
	"""Whether an order belongs to another company than a project linked to it, so that nothing of it goes to Kimai. A
	project without a company has no order of its own."""
	return not project_company or order_company != project_company


def _order(order, company: str | None) -> Order | None:
	if order is None:
		return None
	if foreign(order.company, company):
		return Order(order.docstatus, foreign=True)
	return Order(order.docstatus, order.po_no, order.po_date)
