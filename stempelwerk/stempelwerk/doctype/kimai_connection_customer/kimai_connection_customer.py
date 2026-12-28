import frappe
from frappe import _
from frappe.model.document import Document

# The flag on a row the master data sync writes for a customer it created or took over. Set by server code only.
SYNC_WRITES = "stempelwerk_sync_writes"


class KimaiConnectionCustomer(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		kimai_customer_id: DF.Int
		kimai_customer_name: DF.Data | None
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
	# end: auto-generated types

	def validate(self):
		self._refuse_alone()

	def on_trash(self):
		self._refuse_alone()

	def _refuse_alone(self):
		"""A row changes with its connection, which checks what it may name (KimaiConnection.validate). Frappe also
		saves and deletes a row by itself, asking for the right to the parent but not running its checks, and calls
		these methods only then: a save of the connection writes its rows without them (Document.update_children,
		frappe/model/document.py at v16.68.0)."""
		if not self.flags.get(SYNC_WRITES):
			frappe.throw(_("The Kimai customers are changed in the Kimai Connection and not on their own."))
