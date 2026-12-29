"""The one place of the Frappe layer that turns the saved Kimai connection of a company into a `KimaiClient`.

The connection check of the form, the fetch and the export all build their client here, so the address and
the token are read the same way everywhere. The token is taken through `get_password` and handed straight to the
client, which keeps it in the Authorization header only: it is never logged, returned or put into a message here.

Frappe is imported inside the functions, so the module can be imported, and its transport hook replaced, without
loading a site first.
"""

from stempelwerk.api_contract import SetupProblem, SetupStatus
from stempelwerk.kimai import messages
from stempelwerk.kimai.client import KimaiClient, KimaiError, Transport

CONNECTION = "Kimai Connection"
RELEASE = "Stempelwerk Release"
CONNECTION_CUSTOMER = "Kimai Connection Customer"

# The transport of every client built here; None means the real one, urllib with its timeout. Tests replace it with
# `FakeKimai.transport()`, for instance through `unittest.mock.patch.object(site, "transport", ...)`, so that no test
# opens a socket. It is read on every call, so a replacement applies to the next client built.
transport: Transport | None = None


def connection(company: str):
	"""The connection of a company as last saved, or a translated `frappe.ValidationError` when it has none."""
	import frappe
	from frappe import _

	if not company or not frappe.db.exists(CONNECTION, company):
		frappe.throw(_("The company {0} has no Kimai connection.").format(frappe.bold(company or "")))
	return frappe.get_doc(CONNECTION, company)


def client(company: str) -> KimaiClient:
	"""A client for the Kimai address and the API token of a company's connection as last saved, whether fetching is
	switched on or not: people check the connection before they switch it on. Both are read from one document at one
	moment, so a token never travels to the address of another connection. The company has no default on purpose.

	A connection without an address or without a token is refused with a translated `frappe.ValidationError` before
	Kimai is asked. An address or a token the client itself refuses raises its `KimaiError`, which `describe` turns
	into the text for a person."""
	import frappe
	from frappe import _

	if migration_pending():
		frappe.throw(messages.migration_pending_text(_))
	doc = connection(company)
	if not (doc.kimai_url or "").strip():
		frappe.throw(
			_("Enter and save the Kimai address in the Kimai connection of {0} first.").format(
				frappe.bold(company)
			)
		)
	# Without raise_exception, a token that was never saved is None instead of an error that names the field.
	token = doc.get_password("api_token", raise_exception=False)
	if not (token or "").strip():
		frappe.throw(
			_("Enter and save the API token in the Kimai connection of {0} first.").format(
				frappe.bold(company)
			)
		)
	return client_for(doc.kimai_url, token)


def migration_pending() -> bool:
	"""Whether the site holds a Timesheet or a mapping of version 0.3.0 that belongs to no connection yet, because its
	migration found no company. Whoever talked to Kimai then would import, create or hide what is there already."""
	import frappe

	from stempelwerk.timesheet_fields import ENTRY_KEY, KIMAI_ID

	return bool(
		frappe.db.exists("Timesheet", {KIMAI_ID: ["is", "set"], ENTRY_KEY: ["is", "not set"]})
		or frappe.db.exists("Kimai Mapping", {"mapping_key": ["is", "not set"]})
	)


def client_for(address: str, token: str) -> KimaiClient:
	"""A client for an address and a token a person typed together, before either is saved."""
	return KimaiClient(address, token, transport=transport)


def connections(*, enabled: bool = False) -> list:
	"""The connections of the site with what decides about their runs, by company; `enabled` keeps those that fetch."""
	import frappe

	return frappe.get_all(
		CONNECTION,
		filters={"enabled": 1} if enabled else None,
		fields=["name", "company", "enabled", "connection_id", "fetch_interval", "last_fetch"],
		order_by="company asc",
	)


def siblings(company: str) -> list[str]:
	"""The companies whose connections lead to the same instance as the one of `company`, without it. A connection
	that is gone by now has none."""
	import frappe

	instance = frappe.db.get_value(CONNECTION, company, "instance_id")
	if not instance:
		return []
	return frappe.get_all(
		CONNECTION,
		filters={"instance_id": instance, "name": ["!=", company]},
		pluck="company",
		order_by="company asc",
	)


def customers_of(companies: list[str], *, for_update: bool = False) -> frozenset[int]:
	"""The ids of the Kimai customers the connections of these companies name. `for_update` reads what is committed by
	now, under a lock, rather than what the transaction saw at its start."""
	import frappe

	if not companies:
		return frozenset()
	return frozenset(
		frappe.db.get_values(
			CONNECTION_CUSTOMER,
			{"parenttype": CONNECTION, "parent": ["in", companies]},
			"kimai_customer_id",
			for_update=for_update,
			pluck=True,
		)
	)


def shared_customers(company: str) -> tuple[frozenset[int] | None, frozenset[int]]:
	"""The Kimai customers the connection of a company names and those the other connections to the same Kimai name,
	as fetch_rules.split takes them: None for the own ones while no other connection leads there."""
	others = siblings(company)
	return (customers_of([company]), customers_of(others)) if others else (None, frozenset())


def customers_named_elsewhere(company: str) -> frozenset[int]:
	"""The customers of a shared Kimai that stand in the list of another connection and not in the one of this company."""
	own, others = shared_customers(company)
	return frozenset() if own is None else others - own


def switch(company: str | None, fieldname: str) -> bool:
	"""Whether a switch of the section "Actions in Kimai" is on in the connection of a company, as last saved
	(settings_rules.SWITCHES). Without a connection it is on, as it ships: what the switch guards then asks for the
	client, which refuses with the reason."""
	import frappe

	from stempelwerk import settings_rules

	if fieldname not in settings_rules.SWITCHES:
		raise ValueError(f"not a switch of a connection: {fieldname!r}")
	return settings_rules.switch_on(frappe.db.get_value(CONNECTION, company, fieldname) if company else None)


def sync_on(company: str, doctype: str) -> bool:
	"""Whether the released records of this DocType of ERPNext, Customer, Project or Activity Type, go to the Kimai of
	a company, as the field of its kind was last saved (settings_rules.SYNC_SWITCHES). Without a connection, none do."""
	import frappe

	from stempelwerk import settings_rules

	if doctype not in settings_rules.SYNC_SWITCHES:
		raise ValueError(f"no kind of master data the app syncs: {doctype!r}")
	return settings_rules.kind_on(
		frappe.db.get_value(CONNECTION, company, settings_rules.SYNC_SWITCHES[doctype])
	)


def project_field_groups(company: str) -> frozenset:
	"""The groups of project fields (stempelwerk.sync.project_fields.Group) the connection of a company sends, as last
	saved. Without a connection, none."""
	import frappe

	from stempelwerk import settings_rules
	from stempelwerk.sync.project_fields import Group

	switches = settings_rules.PROJECT_FIELD_SWITCHES
	stored = frappe.db.get_value(CONNECTION, company, list(switches.values()), as_dict=True) or {}
	return frozenset(
		Group(group) for group, fieldname in switches.items() if settings_rules.kind_on(stored.get(fieldname))
	)


def released(company: str, doctype: str, record: str) -> bool:
	"""Whether a record goes to the Kimai of a company by its own release (settings_rules.is_released). A project
	belongs to one company, so a release for another one counts for nothing, and so does one of a customer that is
	restricted to other companies."""
	import frappe

	from stempelwerk import company_restriction, settings_rules

	return settings_rules.is_released(
		release=frappe.db.exists(
			RELEASE, {"company": company, "reference_doctype": doctype, "reference_name": record}
		),
		company=company,
		record_company=frappe.db.get_value(doctype, record, "company") if doctype == "Project" else None,
		restricted=doctype == company_restriction.CUSTOMER
		and company_restriction.is_elsewhere(company, record),
	)


def syncs(company: str, doctype: str, record: str) -> bool:
	"""Whether a record goes to the Kimai of a company now: its kind is switched on there and it is released for it."""
	return sync_on(company, doctype) and released(company, doctype, record)


def sync_action(company: str, fieldname: str) -> bool:
	"""Whether an action of the master data sync is on in the connection of a company: creating, changing, or hiding
	and showing in Kimai (settings_rules.SYNC_ACTIONS), read like a switch of the section "Actions in Kimai"."""
	import frappe

	from stempelwerk import settings_rules

	if fieldname not in settings_rules.SYNC_ACTIONS:
		raise ValueError(f"not an action of the master data sync: {fieldname!r}")
	return settings_rules.switch_on(frappe.db.get_value(CONNECTION, company, fieldname))


def queue_timeout() -> type[Exception]:
	"""The exception the queue raises inside a job that runs longer than its timeout.

	rq 2.6.1, the version Frappe v16.61.0 pins (pyproject.toml:80), runs a job under a death penalty that raises
	`JobTimeoutException` once, from the handler of an alarm signal, wherever the job stands at that moment
	(rq/worker.py:1436-1437, rq/timeouts.py:61-68). It is a subclass of `Exception`
	(rq/timeouts.py:6-17, `JobTimeoutException(BaseTimeoutException(Exception))`), so every `except Exception` of
	the fetch would take it for a failure of its own, go on, and leave the job running without a limit until the
	worker kills its process a minute later (rq/worker.py:1635-1637). Each such handler on the way of a run lets
	this one pass first. The app imports nothing of rq; Frappe names the class in the module of its queue
	(frappe/utils/background_jobs.py:22)."""
	from frappe.utils.background_jobs import JobTimeoutException

	return JobTimeoutException


def describe(error: KimaiError) -> str:
	"""The translated text of `error` for a person, as HTML for the desk, with the helpful part of its detail."""
	from frappe import _

	return messages.describe(error, _)


def setup_status(company: str) -> SetupStatus:
	"""Whether the import of a company is set up: its connection switched on and holding what the fetch needs, and
	whether the user may open it. Cheap reads only. The token is never read: a saved Password field holds asterisks in
	its own column, the token itself stays in Frappe's encrypted store (__Auth), and only whether the column is empty
	counts."""
	import frappe

	doc = connection(company)
	problems: set[SetupProblem] = set()
	if not doc.enabled:
		problems.add(SetupProblem.DISABLED)
	for value, problem in (
		(doc.kimai_url, SetupProblem.ADDRESS_MISSING),
		(doc.api_token, SetupProblem.TOKEN_MISSING),
		(doc.start_date, SetupProblem.START_DATE_MISSING),
	):
		if not str(value or "").strip():
			problems.add(problem)
	return SetupStatus(
		company=company,
		problems=frozenset(problems),
		can_open_settings=bool(frappe.has_permission(CONNECTION, "read")),
	)


def setup(company: str | None = None) -> dict:
	"""The state of every connection the session user may see, or of the one of a company, and whether they may make
	one, which is all there is to say on a site without any."""
	import frappe

	from stempelwerk import companies

	return {
		"connections": [
			setup_status(name).as_json() for name in companies.permitted() if company in (None, name)
		],
		"can_create": bool(frappe.has_permission(CONNECTION, "create")),
	}
