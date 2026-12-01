"""The mapping as the site keeps it, read into the pure table of stempelwerk.mapping.rules.

Frappe is imported inside each function, as in stempelwerk.install, so the pure modules of the package stay
importable without a bench."""

from stempelwerk.api_contract import MappingRequest, MapResult
from stempelwerk.mapping.rules import MappingTable


def mapping_table() -> MappingTable:
	"""Every Kimai Mapping row of the site. Each fetch reads the table anew, so a row saved now applies to every
	later fetch, and a row that breaks the rules of the table stops the fetch rather than being skipped."""
	import frappe

	rows = frappe.get_all("Kimai Mapping", fields=["kind", "kimai_id", "target"], order_by="name asc")
	return MappingTable.from_rows((row.kind, row.kimai_id, row.target) for row in rows)


def save_mapping(request: MappingRequest) -> MapResult:
	"""Save the Kimai Mapping record of the request and apply it to every open entry of the same Kimai thing, so
	those entries become billable without a new fetch; answer the record and how many entries it mapped.

	Not built yet; until it is, it refuses with a translated message instead of answering something made up."""
	import frappe
	from frappe import _

	frappe.throw(
		_("Saving a mapping from the billing page is not available yet."), title=_("Not available yet")
	)
