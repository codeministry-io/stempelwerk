"""Which connections a user may see: the ones of the companies their User Permissions leave them.

A user without a User Permission on Company sees every connection, as Frappe lets them see the documents of every
company. The roles of a call are checked where the call comes in (stempelwerk.api); this is the one place that asks
about the company."""


def permitted(user: str | None = None) -> list[str]:
	"""The companies with a connection that `user`, the session's user when none is named, may see, by name."""
	import frappe

	allowed = _allowed(user)
	names = frappe.get_all("Kimai Connection", pluck="company", order_by="company asc")
	return [name for name in names if allowed is None or name in allowed]


def may_see(company: str, user: str | None = None) -> bool:
	"""Whether `user` may see what belongs to the connection of `company`."""
	allowed = _allowed(user)
	return allowed is None or company in allowed


def has_permission(doc, ptype=None, user=None, debug=False) -> bool:
	"""The hook on every DocType that belongs to a connection. Frappe asks its User Permissions about the document in
	memory, and a save over the API puts into it whatever company the request names. Here the stored company answers,
	so nobody opens a document of another company by naming their own. A new document is judged by the company it is
	made for: Frappe leaves out a User Permission that is limited to another DocType, `_allowed` does not."""
	import frappe

	company = doc.company if doc.is_new() else frappe.db.get_value(doc.doctype, doc.name, "company")
	return not company or may_see(company, user)


def query_conditions(user: str | None = None, doctype: str | None = None):
	"""The same for the lists, reports and links of these DocTypes, which Frappe reads without asking
	`has_permission`: a condition on the company, or None where the user sees every one."""
	import frappe

	allowed = _allowed(user)
	return None if allowed is None else frappe.qb.DocType(doctype).company.isin(sorted(allowed))


def timesheet_condition(user: str | None = None):
	"""The same for the imported Timesheets, which Frappe narrows by the User Permissions that apply to Timesheets alone:
	a condition for a query on them, or None where the user sees every company. A Timesheet names two companies, the
	one whose connection imported it and the one it is booked for, and someone may have changed the second: the user
	has to see both. One that waits for its connection (stempelwerk.kimai.site.migration_pending) is judged by the
	second alone, and one that names neither is nobody's to show."""
	import frappe
	from frappe.query_builder.functions import Coalesce

	from stempelwerk.timesheet_fields import COMPANY

	allowed = _allowed(user)
	if allowed is None:
		return None
	sheet, names = frappe.qb.DocType("Timesheet"), sorted(allowed)
	imported_by, booked_for = Coalesce(sheet[COMPANY], ""), Coalesce(sheet.company, "")
	return (imported_by.isin(names) & booked_for.isin(["", *names])) | (
		(imported_by == "") & booked_for.isin(names)
	)


def _allowed(user: str | None) -> set[str] | None:
	"""The companies the User Permissions of the user name, or None when they name none. A permission limited to one
	DocType counts as well: it is meant to keep other companies away, and showing less is the safe reading."""
	import frappe
	from frappe.core.doctype.user_permission.user_permission import get_user_permissions

	rows = get_user_permissions(user or frappe.session.user).get("Company")
	return {row.get("doc") for row in rows} if rows else None
