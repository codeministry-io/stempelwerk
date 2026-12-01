"""Billing runs: one draft for every ready customer of a period, as a background job, and undoing a run.

Neither is built yet; until they are, each function refuses with a translated message instead of answering
something made up. Frappe is imported inside each function, so the pure modules of the package stay importable
without a bench."""

from stempelwerk.api_contract import BatchStarted, UndoResult
from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import Period
from stempelwerk.billing.rounding import RoundingRule


def _not_available():
	import frappe
	from frappe import _

	frappe.throw(_("Billing runs are not available yet."), title=_("Not available yet"))


def start(period: Period, rule: RoundingRule, grouping: Grouping) -> BatchStarted:
	"""Record a billing run and queue it; its progress is published to the current user as
	stempelwerk.api_contract.BATCH_EVENT."""
	_not_available()


def undo(run: str) -> UndoResult:
	"""Delete the drafts of the run and free their entries, unless an invoice of the run has been submitted."""
	_not_available()
