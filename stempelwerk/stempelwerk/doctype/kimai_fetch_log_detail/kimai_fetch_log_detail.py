"""One entry a fetch run did not take, as a row of its Kimai Fetch Log. The parent writes and protects it."""

from frappe.model.document import Document


class KimaiFetchLogDetail(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		entry_id: DF.Int
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		reason: DF.Literal["Unreadable", "Not saved", "Export mark", "Own entries only"]
		text: DF.Data | None
	# end: auto-generated types

	pass
