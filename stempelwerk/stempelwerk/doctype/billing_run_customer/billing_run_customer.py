"""One row of a billing run. Its values are checked by the run, which holds the rules for all its rows."""

from frappe.model.document import Document


class BillingRunCustomer(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		amount: DF.Currency
		customer: DF.Link
		entries: DF.Int
		hours: DF.Float
		invoice: DF.Link | None
		outcome: DF.Literal[
			"Draft created", "Skipped: blocked", "Skipped: nothing open", "Skipped: missing rate", "Failed"
		]
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		reason_code: DF.Data | None
		reason_text: DF.Data | None
	# end: auto-generated types

	pass
