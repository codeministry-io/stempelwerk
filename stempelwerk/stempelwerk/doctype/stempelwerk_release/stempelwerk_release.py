"""The release of one record of ERPNext for the connection of one company. It is a document of its own rather than a
row on the record: Frappe checks the User Permissions of a reader on the links of child tables as well
(frappe/permissions.py at v16.68.0), so a reader limited to one company would lose a customer that is released for
another one too."""

import frappe
from frappe import _
from frappe.model.document import Document

from stempelwerk import company_restriction, keys
from stempelwerk.kimai import site
from stempelwerk.sync import hooks

DOCTYPE = "Stempelwerk Release"
KINDS = ("Customer", "Project", "Activity Type")


class StempelwerkRelease(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		company: DF.Link
		provider: DF.Data
		reference_doctype: DF.Link
		reference_name: DF.DynamicLink
		release_key: DF.Data | None
	# end: auto-generated types

	def validate(self):
		if self.reference_doctype not in KINDS:
			frappe.throw(_("Only a customer, a project or an activity type can be released."))
		self._check_record()
		if self.reference_doctype == "Project" and self.company != frappe.db.get_value(
			"Project", self.reference_name, "company"
		):
			frappe.throw(_("A project can be released only for the connection of its own company."))
		if self.reference_doctype == company_restriction.CUSTOMER and company_restriction.is_elsewhere(
			self.company, self.reference_name
		):
			frappe.throw(_("A customer that is restricted to other companies cannot be released here."))
		self.provider = keys.KIMAI
		self.release_key = keys.release_key(
			self.provider, self.company, self.reference_doctype, self.reference_name
		)

	def on_trash(self):
		self._check_record()

	def _check_record(self):
		"""Releasing a record and taking the release back need the right to change that record, whichever way it is
		done. The app's own calls have asked already, or follow a change of the record itself."""
		if self.flags.ignore_permissions or not frappe.db.exists(self.reference_doctype, self.reference_name):
			return
		frappe.has_permission(self.reference_doctype, "write", doc=self.reference_name, throw=True)

	def after_insert(self):
		self._tell()

	def after_delete(self):
		# The row is gone by now, so the run finds the record without its release.
		self._tell()

	def _tell(self):
		"""Note the record for the run of this connection, whichever way the release came or went: a method of the app,
		its list or the REST API. A record that is not released any more and never was sent has nothing to tell."""
		if site.sync_on(self.company, self.reference_doctype) and (
			site.released(self.company, self.reference_doctype, self.reference_name)
			or hooks.synced(self.company, hooks.KINDS[self.reference_doctype], self.reference_name)
		):
			hooks.note_for(self.company, self.reference_doctype, self.reference_name)


def follow_company(company: str) -> None:
	"""After a company was renamed: the key of each of its releases names it and is built anew."""
	for row in frappe.get_all(
		DOCTYPE,
		filters={"company": company},
		fields=["name", "provider", "reference_doctype", "reference_name"],
	):
		key = keys.release_key(row.provider, company, row.reference_doctype, row.reference_name)
		frappe.db.set_value(DOCTYPE, row.name, "release_key", key, update_modified=False)


def follow(doctype: str, name: str) -> None:
	"""After a record was renamed, or merged into `name`: Frappe moved the link of its releases along, the key of each
	is built anew, and of two releases for the same company, which only a merge brings about, one is left."""
	kept = set()
	for row in _releases(doctype, name):
		if (row.provider, row.company) in kept:
			frappe.db.delete(DOCTYPE, {"name": row.name})
			continue
		kept.add((row.provider, row.company))
		key = keys.release_key(row.provider, row.company, doctype, name)
		if row.release_key != key:
			# One of the merged record may hold this key and come later in the list.
			frappe.db.delete(DOCTYPE, {"release_key": key, "name": ["!=", row.name]})
			frappe.db.set_value(DOCTYPE, row.name, "release_key", key, update_modified=False)


def forget(doctype: str, name: str) -> None:
	"""Take away the releases of a record that is deleted; a delete ERPNext refuses brings them back."""
	frappe.db.delete(DOCTYPE, {"reference_doctype": doctype, "reference_name": name})


def _releases(doctype: str, name: str) -> list:
	return frappe.get_all(
		DOCTYPE,
		filters={"reference_doctype": doctype, "reference_name": name},
		fields=["name", "provider", "company", "release_key"],
		order_by="creation asc, name asc",
	)
