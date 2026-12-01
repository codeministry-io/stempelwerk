"""The fetch from Kimai as the site runs it: queued from the billing page or by the scheduler, one run at a time,
each run written to the fetch log.

This module holds the signatures the billing page is built against; the fetch itself is not built yet, and until it
is, each function refuses with a translated message instead of answering something made up. Frappe is imported
inside each function, as in stempelwerk.mapping.site, so the pure modules of the package stay importable without a
bench."""

from stempelwerk.api_contract import FetchQueued


def _not_available():
	import frappe
	from frappe import _

	frappe.throw(_("Fetching from Kimai is not available yet."), title=_("Not available yet"))


def enqueue() -> FetchQueued:
	"""Queue one fetch for the current user unless one is queued or running already, and answer whether it was
	queued and the id of its job. When the run ends, its fetch_status answer is published to that user as
	stempelwerk.api_contract.FETCH_EVENT."""
	_not_available()


def last_run() -> dict | None:
	"""The last run of the fetch log with the keys of stempelwerk.api_contract.LAST_RUN_KEYS, or None before the
	first run."""
	_not_available()
