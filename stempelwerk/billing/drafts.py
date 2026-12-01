"""Sales Invoice drafts for a customer and a period, and excluding entries from billing and taking them back in.

The app creates drafts and never submits one. Neither is built yet; until they are, each function refuses with a
translated message instead of answering something made up. Frappe is imported inside each function, so the pure
modules of the package stay importable without a bench."""

from stempelwerk.api_contract import Draft, TimesheetState
from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import Period
from stempelwerk.billing.rounding import RoundingRule


def _drafts_not_available():
	import frappe
	from frappe import _

	frappe.throw(_("Creating invoice drafts is not available yet."), title=_("Not available yet"))


def _exclusion_not_available():
	import frappe
	from frappe import _

	frappe.throw(_("Excluding and including entries is not available yet."), title=_("Not available yet"))


def create_draft(customer: str, period: Period, rule: RoundingRule, grouping: Grouping) -> Draft:
	"""Create the Sales Invoice draft of the customer's preview for the period, link its Timesheets and attach the
	activity report; refuse while the customer is blocked or has nothing to bill."""
	_drafts_not_available()


def exclude(timesheets: tuple[str, ...], reason: str) -> tuple[TimesheetState, ...]:
	"""Exclude the open entries of these Timesheets with the reason, all or none, and answer their new state."""
	_exclusion_not_available()


def include(timesheets: tuple[str, ...]) -> tuple[TimesheetState, ...]:
	"""Take the excluded entries of these Timesheets back in, all or none, and answer their new state."""
	_exclusion_not_available()
