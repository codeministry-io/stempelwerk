"""What the page "About Stempelwerk" shows: the block of stempelwerk.about in the language of the user."""

import frappe
from frappe import _

from stempelwerk import about

PAGE = "stempelwerk-about"


@frappe.whitelist(methods=["GET"])
def content() -> dict:
	"""The texts and links of the page, for everyone who may open it: the roles are those of the page itself."""
	if not frappe.get_doc("Page", PAGE).is_permitted():
		raise frappe.PermissionError
	return about.block(_, language=frappe.local.lang)
