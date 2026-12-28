"""The release of one record of ERPNext for the connection of one company. It is a document of its own rather than a
row on the record: Frappe checks the User Permissions of a reader on the links of child tables as well
(frappe/permissions.py at v16.68.0), so a reader limited to one company would lose a customer that is released for
another one too."""

import frappe
from frappe import _
from frappe.model.document import Document

from stempelwerk import keys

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
		self.provider = keys.KIMAI
		self.release_key = keys.release_key(
			self.provider, self.company, self.reference_doctype, self.reference_name
		)
