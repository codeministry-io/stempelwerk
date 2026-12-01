"""The mapping as the site keeps it, read into the pure table of stempelwerk.mapping.rules.

Frappe is imported inside each function, as in stempelwerk.install, so the pure modules of the package stay
importable without a bench."""

from stempelwerk.mapping.rules import MappingTable


def mapping_table() -> MappingTable:
	"""Every Kimai Mapping row of the site. Each fetch reads the table anew, so a row saved now applies to every
	later fetch, and a row that breaks the rules of the table stops the fetch rather than being skipped."""
	import frappe

	rows = frappe.get_all("Kimai Mapping", fields=["kind", "kimai_id", "target"], order_by="name asc")
	return MappingTable.from_rows((row.kind, row.kimai_id, row.target) for row in rows)
