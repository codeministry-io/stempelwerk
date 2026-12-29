"""The operations of the page as plain Python functions, for every caller that is not the page.

The whitelisted methods of stempelwerk.api check who calls, read what the page sent through stempelwerk.api_contract
and then call the function of the same name here; a scheduler job, a console session, a test or another app calls
these directly, with values already read, and gets the same answer the page gets, without HTTP:

	from stempelwerk import api_contract, operations

	request = api_contract.read_mapping("Invented Ltd", "Project", 42, "PROJ-0007")
	operations.map(request)

These functions do not apply the role check of the page: the caller is code of the site and answers for who it runs
as. What the layer below reads and writes is still subject to the permissions of the session user wherever that
layer asks Frappe for them.

Each function delegates to exactly one function of the layer that owns the behaviour and only turns its typed
result into the plain values of the answer, in the shape stempelwerk.api_contract.METHODS documents.

Importing this module loads neither stempelwerk.api nor Frappe, so the functions are there for any code of the
site; calling one needs a site."""

from stempelwerk.api_contract import EntriesRequest, MappingRequest, OverviewRequest, ReleaseRequest
from stempelwerk.kimai import fetch
from stempelwerk.kimai import site as kimai_site
from stempelwerk.mapping import site as mapping_site
from stempelwerk.overview import site as overview_site
from stempelwerk.sync import project_fields_plan as fields_plan
from stempelwerk.sync import reconcile
from stempelwerk.sync import release as sync_release
from stempelwerk.sync import run as sync_run


def fetch_now(company: str | None = None) -> dict:
	"""Queue a fetch of one company, or of every connection the user may see that is switched on; each result follows
	as the realtime event FETCH_EVENT."""
	return {"connections": [one.as_json() for one in fetch.enqueue_all(company)]}


def fetch_status(company: str | None = None) -> dict:
	"""Per connection the user may see, or for the one of a company: the last fetch run, or None before the first,
	whether a fetch is running or queued, and whether the export mark is switched on. The last run is a record of the
	Kimai Fetch Log: a session user who may not read that DocType gets it without the sentence of its error and with
	the counters of the page's line only (stempelwerk.kimai.fetch.status_for)."""
	return {"connections": [one.as_json() for one in fetch.statuses(company)]}


def overview(request: OverviewRequest) -> dict:
	"""The totals per state and the customers of a period, for the request the contract read."""
	return overview_site.overview(request).as_json()


def entries(request: EntriesRequest) -> dict:
	"""One page of the imported entries of a period, for the request the contract read."""
	return overview_site.entries(request).as_json()


def map(request: MappingRequest) -> dict:
	"""Save a mapping and apply it to the open entries of the same Kimai thing."""
	return mapping_site.save_mapping(request).as_json()


def setup_status(company: str | None = None) -> dict:
	"""Whether the import is set up, per connection the user may see, each gap a stable code, and whether the user may
	make a connection."""
	return kimai_site.setup(company)


def sync_plan(company: str) -> dict:
	"""What a reconciliation of the master data of a company with its Kimai would do now: per kind the records to map,
	to create and left open. It asks Kimai for its lists and writes nothing."""
	return reconcile.shown(company).as_json()


def sync_confirm(company: str, plan: str) -> dict:
	"""Carry out the plan of the reconciliation that the checksum names, for the checksum the contract read
	(stempelwerk.api_contract.read_plan); nothing is written when the plan of this moment is another one."""
	return reconcile.confirm(company, plan).as_json()


def sync_now(company: str) -> dict:
	"""Queue a run of the master data sync of a company unless one is queued or running already."""
	return sync_run.enqueue(company).as_json()


def release(request: ReleaseRequest) -> dict:
	"""Release records for the connection of a company, for the request the contract read."""
	return sync_release.release(request).as_json()


def withdraw(request: ReleaseRequest) -> dict:
	"""Take the release of records for the connection of a company back."""
	return sync_release.withdraw(request).as_json()


def releases(record_type: str, records: tuple[str, ...]) -> dict:
	"""What the records are released for, as far as the session user may see it."""
	return sync_release.releases(record_type, records).as_json()


def project_fields_plan(company: str, group: str) -> dict:
	"""What switching a group of project fields on would change in the Kimai of a company now. It asks Kimai for its
	projects and writes nothing."""
	return fields_plan.shown(company, group).as_json()


def project_fields_on(company: str, group: str, plan: str) -> dict:
	"""Switch a group of project fields on for the plan the checksum names; nothing is written when the plan of this
	moment is another one."""
	return fields_plan.confirm(company, group, plan).as_json()


def project_fields_off(company: str, group: str) -> dict:
	"""Switch a group of project fields off. Kimai keeps the values it has."""
	return fields_plan.switch_off(company, group).as_json()
