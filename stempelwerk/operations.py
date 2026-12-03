"""The operations of the page as plain Python functions, for every caller that is not the page.

The whitelisted methods of stempelwerk.api check who calls, read what the page sent through stempelwerk.api_contract
and then call the function of the same name here; a scheduler job, a console session, a test or another app calls
these directly, with values already read, and gets the same answer the page gets, without HTTP:

	from stempelwerk import api_contract, operations

	request = api_contract.read_mapping("Project", 42, "PROJ-0007")
	operations.map(request)

These functions do not apply the role check of the page: the caller is code of the site and answers for who it runs
as. What the layer below reads and writes is still subject to the permissions of the session user wherever that
layer asks Frappe for them.

Each function delegates to exactly one function of the layer that owns the behaviour and only turns its typed
result into the plain values of the answer, in the shape stempelwerk.api_contract.METHODS documents.

Importing this module loads neither stempelwerk.api nor Frappe, so the functions are there for any code of the
site; calling one needs a site."""

from stempelwerk.api_contract import EntriesRequest, MappingRequest, OverviewRequest
from stempelwerk.kimai import fetch
from stempelwerk.kimai import site as kimai_site
from stempelwerk.mapping import site as mapping_site
from stempelwerk.overview import site as overview_site
from stempelwerk.sync import reconcile
from stempelwerk.sync import run as sync_run


def fetch_now() -> dict:
	"""Queue a fetch from Kimai; the result follows as the realtime event FETCH_EVENT."""
	return fetch.enqueue().as_json()


def fetch_status() -> dict:
	"""The last fetch run, or None before the first, whether a fetch is running or queued, and whether the export
	mark is switched on. The last run is a record of the Kimai Fetch Log: a session user who may not read that
	DocType gets it without the sentence of its error and with the counters of the page's line only
	(stempelwerk.kimai.fetch.status_for)."""
	return fetch.status_for().as_json()


def overview(request: OverviewRequest) -> dict:
	"""The totals per state and the customers of a period, for the request the contract read."""
	return overview_site.overview(request).as_json()


def entries(request: EntriesRequest) -> dict:
	"""One page of the imported entries of a period, for the request the contract read."""
	return overview_site.entries(request).as_json()


def map(request: MappingRequest) -> dict:
	"""Save a mapping and apply it to the open entries of the same Kimai thing."""
	return mapping_site.save_mapping(request).as_json()


def setup_status() -> dict:
	"""Whether the import is set up on this site, each gap a stable code."""
	return kimai_site.setup_status().as_json()


def sync_plan() -> dict:
	"""What a reconciliation of the master data with Kimai would do now: per kind the records to map, to create
	and left open. It asks Kimai for its lists and writes nothing."""
	return reconcile.shown().as_json()


def sync_confirm(plan: str) -> dict:
	"""Carry out the plan of the reconciliation that the checksum names, for the checksum the contract read
	(stempelwerk.api_contract.read_plan); nothing is written when the plan of this moment is another one."""
	return reconcile.confirm(plan).as_json()


def sync_now() -> dict:
	"""Queue a run of the master data sync unless one is queued or running already."""
	return sync_run.enqueue().as_json()
