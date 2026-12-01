"""The open entries of the site, read from the Timesheets Stempelwerk keeps, and handed to the pure preview.

The overview, the entries of a customer and the preview all come from here, so the page and the invoice draft see
the same entries. Reading them is not built yet; until it is, each function refuses with a translated message
instead of answering something made up. Frappe is imported inside each function, so the pure modules of the
package stay importable without a bench."""

from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import Overview, Period, Preview
from stempelwerk.billing.rounding import RoundingRule


def _not_available():
	import frappe
	from frappe import _

	frappe.throw(_("Reading open entries from the site is not available yet."), title=_("Not available yet"))


def overview(period: Period, rule: RoundingRule, grouping: Grouping) -> Overview:
	"""build_overview over every open entry of the period the current user may read."""
	_not_available()


def entries(customer: str, period: Period, rule: RoundingRule) -> Preview:
	"""build_preview over the open entries of one customer in the period, laid out one line per entry; the page
	shows its entries and left-out entries, not its lines."""
	_not_available()


def preview(customer: str, period: Period, rule: RoundingRule, grouping: Grouping) -> Preview:
	"""build_preview over the open entries of one customer in the period: the invoice create_draft would create."""
	_not_available()
