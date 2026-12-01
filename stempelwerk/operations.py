"""The operations of the billing page as plain Python functions, for every caller that is not the page.

The whitelisted methods of stempelwerk.api check who calls, read what the page sent through stempelwerk.api_contract
and then call the function of the same name here; a scheduler job, a console session, a test or another app calls
these directly, with values already read, and gets the same answer the page gets, without HTTP:

	from stempelwerk import api_contract, operations

	period = api_contract.read_period("2026-11")
	operations.create_draft("Example Customer Ltd", period, RoundingRule.FIFTEEN, Grouping.PROJECT)

These functions do not apply the role check of the page: the caller is code of the site and answers for who it runs
as. What the layer below reads and writes is still subject to the permissions of the session user wherever that
layer asks Frappe for them.

Each function delegates to exactly one function of the layer that owns the behaviour and only turns its typed
result into the plain values of the answer, in the shape stempelwerk.api_contract.METHODS documents."""

from stempelwerk.api_contract import MappingRequest, timesheets_as_json
from stempelwerk.billing import batch, drafts, site
from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import Period, overview_as_json, period_as_json, preview_as_json
from stempelwerk.billing.rounding import RoundingRule
from stempelwerk.kimai import fetch
from stempelwerk.mapping import site as mapping_site


def fetch_now() -> dict:
	"""Queue a fetch from Kimai; the result follows as the realtime event FETCH_EVENT."""
	return fetch.enqueue().as_json()


def fetch_status() -> dict:
	"""The last fetch run, or None before the first."""
	return {"last_run": fetch.last_run()}


def overview(period: Period, rule: RoundingRule, grouping: Grouping) -> dict:
	"""Every customer with open entries in the period, with hours, amount, counts and status, and the totals."""
	return {"period": period_as_json(period), **overview_as_json(site.overview(period, rule, grouping))}


def entries(customer: str, period: Period, rule: RoundingRule) -> dict:
	"""The open entries of one customer in the period with state, recorded and billed duration and missing parts."""
	answer = preview_as_json(site.entries(customer, period, rule))
	return {
		"period": period_as_json(period),
		"customer": customer,
		"rule": rule.value,
		"entries": answer["entries"],
		"left_out": answer["left_out"],
		"counts": answer["counts"],
	}


def preview(customer: str, period: Period, rule: RoundingRule, grouping: Grouping) -> dict:
	"""The invoice of one customer for the period, exactly as create_draft would create it."""
	return {
		"period": period_as_json(period),
		"customer": customer,
		**preview_as_json(site.preview(customer, period, rule, grouping)),
	}


def exclude(timesheets: tuple[str, ...], reason: str) -> dict:
	"""Exclude the entries of these Timesheets with the reason."""
	return timesheets_as_json(drafts.exclude(timesheets, reason))


def include(timesheets: tuple[str, ...]) -> dict:
	"""Take the excluded entries of these Timesheets back in."""
	return timesheets_as_json(drafts.include(timesheets))


def map(request: MappingRequest) -> dict:
	"""Save a mapping and apply it to the open entries of the same Kimai thing."""
	return mapping_site.save_mapping(request).as_json()


def create_draft(customer: str, period: Period, rule: RoundingRule, grouping: Grouping) -> dict:
	"""Create the Sales Invoice draft of one customer for the period."""
	return drafts.create_draft(customer, period, rule, grouping).as_json()


def create_batch(period: Period, rule: RoundingRule, grouping: Grouping) -> dict:
	"""Start a billing run over every ready customer of the period; progress follows as BATCH_EVENT."""
	return batch.start(period, rule, grouping).as_json()


def undo_batch(run: str) -> dict:
	"""Delete the drafts of a billing run, or answer why the run is locked."""
	return batch.undo(run).as_json()
