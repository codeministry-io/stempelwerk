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
	counts as none."""
	import frappe

	names = sorted(set(projects))
	if not names:
		return {}
	rows = frappe.get_all(
		"Project",
		filters={"name": ["in", names]},
		fields=[
			"name",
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
			order.name: Order(order.docstatus, order.po_no, order.po_date)
			for order in frappe.get_all(
				"Sales Order",
				filters={"name": ["in", linked]},
				fields=["name", "docstatus", "po_no", "po_date"],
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
			order=orders.get(row.sales_order),
		)
		for row in rows
	}
