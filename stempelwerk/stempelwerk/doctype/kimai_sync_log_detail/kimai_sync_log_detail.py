"""One record a run of the master data sync could not send, as a row of its Kimai Sync Log. The parent writes and
protects it."""

from frappe.model.document import Document


class KimaiSyncLogDetail(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		error_code: DF.Data | None
		kind: DF.Literal["Customer", "Project", "Activity"]
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		record: DF.Data | None
		text: DF.SmallText | None
	# end: auto-generated types

	pass
