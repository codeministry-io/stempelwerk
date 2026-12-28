"""The records the mapping form of the page offers for a Kimai value: the ones a mapping of that company may name. The
mapping itself refuses the others (KimaiMapping.check_target); here they are not offered in the first place."""

import frappe
from frappe.desk.search import search_widget

from stempelwerk import api, api_contract, company_restriction
from stempelwerk.mapping.rules import TARGET_DOCTYPES


@frappe.whitelist(methods=["GET", "POST"])
@frappe.validate_and_sanitize_search_inputs
def targets(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | list | str | None
):
	"""A search query of a Link field (frappe/desk/search.py at v16.68.0), which calls it with these arguments. The
	search itself is Frappe's own, with the rights of the user; only the filter of the company is added."""
	api.check_access("map")
	with api.contract():
		if doctype not in TARGET_DOCTYPES.values():
			raise api_contract.ContractError(api_contract.Code.UNKNOWN_CHOICE, api_contract.Field.RECORD_TYPE)
		company = api_contract.read_company(filters.get("company") if isinstance(filters, dict) else None)
	api.check_company(company)
	own = {}
	if doctype in ("Project", "Employee"):
		own["company"] = company
	elif doctype == company_restriction.CUSTOMER:
		elsewhere = company_restriction.elsewhere(company)
		if elsewhere:
			own["name"] = ["not in", sorted(elsewhere)]
	return search_widget(
		doctype, txt, searchfield=searchfield, start=start, page_length=page_len, filters=own
	)
