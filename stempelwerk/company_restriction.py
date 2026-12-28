"""Which customers ERPNext keeps to other companies.

A Customer may be restricted to some companies: `restrict_to_companies` with the table `allowed_companies` of Company
Restriction (erpnext/stock/doctype/company_restriction/company_restriction.py at v16.64.1). ERPNext then refuses every
document of another company that names the customer, a Timesheet, a Kimai Mapping and a Stempelwerk Release among them
(validate_transaction_company, a hook on every DocType). The app asks before it writes, so time is kept unmapped with
its reason instead of being refused.

Items and suppliers have the same fields; the app writes neither. An ERPNext before the feature has none of the
fields, and there nothing is restricted.

Frappe is imported inside the functions, so the module stays importable without a bench."""

from collections.abc import Collection

FIELD, TABLE = "restrict_to_companies", "allowed_companies"
CUSTOMER = "Customer"


def elsewhere(company: str, customers: Collection[str | None] | None = None) -> set[str]:
	"""The customers that are restricted to companies without this one: among `customers`, or of all when none are
	named."""
	import frappe

	named = None if customers is None else sorted({name for name in customers if name})
	if named == [] or not frappe.get_meta(CUSTOMER).has_field(FIELD):
		return set()
	filters = {FIELD: 1} if named is None else {FIELD: 1, "name": ["in", named]}
	restricted = frappe.get_all(CUSTOMER, filters=filters, pluck="name")
	if not restricted:
		return set()
	allowed = frappe.get_all(
		"Company Restriction",
		filters={
			"parenttype": CUSTOMER,
			"parentfield": TABLE,
			"parent": ["in", restricted],
			"company": company,
		},
		pluck="parent",
	)
	return set(restricted) - set(allowed)


def is_elsewhere(company: str, customer: str | None) -> bool:
	"""Whether this customer is restricted to companies without this one."""
	return bool(elsewhere(company, [customer]))


def allowed_by(doc) -> frozenset[str] | None:
	"""The companies a Customer document is restricted to, None when it is open to all."""
	return frozenset(row.company for row in doc.get(TABLE) or []) if doc.get(FIELD) else None
