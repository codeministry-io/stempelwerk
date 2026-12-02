"""The one place of the Frappe layer that turns the saved Stempelwerk Settings into a `KimaiClient`.

The connection check of the settings form, the fetch and the export all build their client here, so the address and
the token are read the same way everywhere. The token is taken through `get_password` and handed straight to the
client, which keeps it in the Authorization header only: it is never logged, returned or put into a message here.

Frappe is imported inside the functions, so the module can be imported, and its transport hook replaced, without
loading a site first.
"""

from stempelwerk.api_contract import SetupProblem, SetupStatus
from stempelwerk.kimai import messages
from stempelwerk.kimai.client import KimaiClient, KimaiError, Transport

SETTINGS = "Stempelwerk Settings"

# The transport of every client built here; None means the real one, urllib with its timeout. Tests replace it with
# `FakeKimai.transport()`, for instance through `unittest.mock.patch.object(site, "transport", ...)`, so that no test
# opens a socket. It is read on every call, so a replacement applies to the next client built.
transport: Transport | None = None


def client() -> KimaiClient:
	"""A client for the Kimai address and the API token as last saved, whether fetching is switched on or not:
	people check the connection before they switch it on.

	Settings without an address or without a token are refused with a translated `frappe.ValidationError` before
	Kimai is asked. An address or a token the client itself refuses raises its `KimaiError`, which `describe` turns
	into the text for a person."""
	import frappe
	from frappe import _

	settings = frappe.get_single(SETTINGS)
	if not (settings.kimai_url or "").strip():
		frappe.throw(_("Enter and save the Kimai address in the Stempelwerk Settings first."))
	# Without raise_exception, a token that was never saved is None instead of an error that names the field.
	token = settings.get_password("api_token", raise_exception=False)
	if not (token or "").strip():
		frappe.throw(_("Enter and save the API token in the Stempelwerk Settings first."))
	return KimaiClient(settings.kimai_url, token, transport=transport)


def switch(fieldname: str) -> bool:
	"""Whether a switch of the section "Actions in Kimai" is on, as last saved (settings_rules.SWITCHES). The stored
	value is read as it stands in the table of the single documents, where a switch nobody ever saved has no row:
	such a switch is on, as it ships (settings_rules.switch_on)."""
	import frappe

	from stempelwerk import settings_rules

	if fieldname not in settings_rules.SWITCHES:
		raise ValueError(f"not a switch of the settings: {fieldname!r}")
	# The table has no creation time to order by, which the query builder of get_value would add.
	rows = frappe.db.sql(
		"select `value` from `tabSingles` where `doctype` = %s and `field` = %s", (SETTINGS, fieldname)
	)
	return settings_rules.switch_on(rows[0][0] if rows else None)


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


def setup_status() -> SetupStatus:
	"""Whether the import is set up: the settings switched on and holding what the fetch needs, and whether the user
	may open the settings. Cheap reads only. The token is never read: a saved Password field holds asterisks in its
	own column, the token itself stays in Frappe's encrypted store (__Auth), and only whether the column is empty
	counts."""
	import frappe

	settings = frappe.get_cached_doc(SETTINGS)
	problems: set[SetupProblem] = set()
	if not settings.enabled:
		problems.add(SetupProblem.DISABLED)
	for value, problem in (
		(settings.kimai_url, SetupProblem.ADDRESS_MISSING),
		(settings.api_token, SetupProblem.TOKEN_MISSING),
		(settings.start_date, SetupProblem.START_DATE_MISSING),
		(settings.company, SetupProblem.COMPANY_MISSING),
	):
		if not str(value or "").strip():
			problems.add(problem)
	return SetupStatus(
		problems=frozenset(problems), can_open_settings=bool(frappe.has_permission(SETTINGS, "read"))
	)
