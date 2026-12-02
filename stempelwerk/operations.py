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

from stempelwerk.api_contract import MappingRequest, runs_as_json, timesheets_as_json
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


def overview(period: Period | None, rule: RoundingRule, grouping: Grouping) -> dict:
	"""Every customer with open entries in the period, with hours, amount, counts and status, the totals, the
	Timesheets that cannot be read, and the currency. No period means the previous calendar month of the site's
	today; the answer names the period it used. The currency is read beside the overview, from the same company the
	draft takes it from, so every answer that shows an amount says what it is in."""
	period = period or site.default_period()
	return {
		"period": period_as_json(period),
		**overview_as_json(site.overview(period, rule, grouping)),
		"currency": site.currency().as_json(),
	}


def entries(customer: str | None, period: Period, rule: RoundingRule) -> dict:
	"""The open entries of one customer in the period with state, recorded and billed duration and missing parts;
	for None the entries without a customer, every one of them left out, since nothing unmapped is priced."""
	answer = preview_as_json(site.entries(customer, period, rule))
	return {
		"period": period_as_json(period),
		"customer": customer,
		"rule": rule.value,
		"entries": answer["entries"],
		"left_out": answer["left_out"],
		"missing_values": answer["missing_values"],
		"counts": answer["counts"],
		"currency": site.currency().as_json(),
	}


def preview(customer: str, period: Period, rule: RoundingRule, grouping: Grouping) -> dict:
	"""The invoice of one customer for the period, exactly as create_draft would create it."""
	return {
		"period": period_as_json(period),
		"customer": customer,
		**preview_as_json(site.preview(customer, period, rule, grouping)),
		"currency": site.currency().as_json(),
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
	"""Delete the drafts of a billing run, or answer why it cannot be undone."""
	return batch.undo(run).as_json()


def batch_status(run: str) -> dict:
	"""A billing run read again: its options, totals and rows, and whether it may be undone or retried."""
	return batch.status(run).as_json()


def batch_runs() -> dict:
	"""The newest billing runs, at most api_contract.MAX_RUNS, with their counts."""
	return runs_as_json(batch.runs())


def retry_batch(run: str) -> dict:
	"""Work the failed customers of a run that finished with errors again; progress follows as BATCH_EVENT."""
	return batch.retry(run).as_json()


def setup_status() -> dict:
	"""Whether billing is set up on this site, each gap a stable code."""
	return site.setup_status().as_json()


def selection_total(timesheets: tuple[str, ...], rule: RoundingRule) -> dict:
	"""How many of these open entries there are, and their recorded and billed duration under the rule, rounded as
	the preview rounds; a name that is no open Kimai Timesheet refuses the whole selection."""
	return site.selection_total(timesheets, rule).as_json()
