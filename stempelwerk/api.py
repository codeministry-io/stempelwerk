"""The methods the page calls, and the three the form of the Stempelwerk Settings calls for the master data sync,
one per method of stempelwerk.api_contract.METHODS.

Each one names the single HTTP verb it accepts (a read GET, anything that changes something POST, so a link or an
image tag can never change data), starts with check_access, reads its arguments only through the contract, and then
calls the function of the same name in stempelwerk.operations, which callers without the page use directly. A field
the contract refuses becomes a translated message here; the contract itself carries only codes.

Frappe validates the type hints of a whitelisted function in a request (frappe/__init__.py at v16.61.0), so they
name every form an argument may arrive in, and the contract decides what is meant. Every argument defaults to None:
a missing one is refused by the contract with its field, not by Python with a TypeError the page cannot show."""

from contextlib import contextmanager
from types import MappingProxyType

import frappe
from frappe import _

from stempelwerk import api_contract, operations
from stempelwerk.api_contract import Code, Field
from stempelwerk.kimai import site as kimai_site
from stempelwerk.kimai.client import KimaiError

# The roles of the page, as the contract names them. The app creates no role of its own (stempelwerk.install); the
# page is meant for the accounting and the project roles of ERPNext. The System Manager is not among them on
# purpose: administering a site is neither.
PAGE_ROLES = api_contract.PAGE_ROLES

# What each kind of call needs beyond a role of the page: a right on the DocType the work lands in, as the site's
# permissions grant it. So a site that takes the right to create Kimai Mappings from the Accounts User (by default it
# may read and create, but not write) takes the mapping on the page from them too, and nothing here overrides it.
# "page" needs a role of the page and nothing more: whether the import is set up is what the page shows everyone who
# may open it, so that it can say why there is nothing to see.
NEEDS: MappingProxyType[str, tuple[str, str] | None] = MappingProxyType(
	{
		"page": None,
		"read": ("Timesheet", "read"),
		"fetch": ("Timesheet", "create"),
		"map": ("Kimai Mapping", "create"),
	}
)
# The kind of call of the master data sync, which no role of the page may make: it asks for the role
# api_contract.SYNC_ROLE and for nothing else. An Accounts Manager may write the Stempelwerk Settings and so choose
# what goes to Kimai; reconciling and starting the sync write to Kimai and name records whatever the caller may
# read, which is the administrator's matter like the sync log.
SYNC = "sync"

# The texts are literal calls of _ inside functions rather than entries of tables at module level: a function looks
# each text up when it is asked, in the language of the current request and site, whereas module state outlives both
# (the multitenancy rule of the Frappe semgrep rules). The translation guard finds each one as a literal.


def _refusal(need: str) -> str:
	"""Why the current user may not make a call of the kind `need`; LookupError for a kind NEEDS does not name."""
	match need:
		case "read":
			return _("You may not read Timesheets, so Stempelwerk has nothing to show you.")
		case "fetch":
			return _("You may not create Timesheets, so you cannot fetch time entries from Kimai.")
		case "map":
			return _("You may not create Kimai Mappings, so you cannot map Kimai data here.")
	raise LookupError(f"no refusal for the kind of call {need!r}")


def _label(field: Field) -> str:
	"""The translated label of a field the contract names; LookupError for a value that is no field."""
	match field:
		case Field.KIND:
			return _("Kind")
		case Field.KIMAI_ID:
			return _("Kimai ID")
		case Field.TARGET:
			return _("Target")
		case Field.PERIOD:
			return _("Period")
		case Field.CUSTOMER:
			return _("Customer")
		case Field.STATE:
			return _("State")
		case Field.PAGE:
			return _("Page")
		case Field.PLAN:
			return _("Plan")
	raise LookupError(f"no label for the field {field!r}")


def _template(code: Code) -> str:
	"""The translated sentence for a contract code, with {0} for the label; LookupError for a value that is no
	code."""
	match code:
		case Code.MISSING:
			return _("{0} is missing.")
		case Code.NOT_TEXT:
			return _("{0} must be text.")
		case Code.BLANK:
			return _("{0} must not be blank.")
		case Code.TOO_LONG:
			return _("{0} is too long.")
		case Code.UNKNOWN_CHOICE:
			return _("{0} is not one of the choices.")
		case Code.NOT_AN_ID | Code.NOT_A_PAGE:
			return _("{0} must be a whole number above zero.")
		case Code.NOT_A_PERIOD:
			return _("{0} must be a month such as 2026-12 or two days such as 2026-12-01..2026-12-31.")
		case Code.PERIOD_REVERSED:
			return _("{0} must not end before it starts.")
		case Code.PERIOD_TOO_LONG:
			return _("{0} must not cover more than 366 days.")
		case Code.NOT_A_PLAN:
			return _("{0} must be the checksum the reconciliation answered. Open the reconciliation again.")
	raise LookupError(f"no message for the code {code!r}")


def check_access(need: str) -> None:
	"""Refuse the current user unless they hold a role of the page and the right NEEDS names for this kind of call.
	A guest holds neither. The error response carries the code of the refusal, as refusal_codes delivers one.

	A call of the master data sync (SYNC) asks for the System Manager instead, and a role of the page does not
	open it."""
	if need == SYNC:
		if api_contract.SYNC_ROLE not in frappe.get_roles():
			frappe.local.response.update({"refusal": api_contract.Refusal.NOT_PERMITTED.value})
			frappe.throw(
				_(
					"Only a System Manager may reconcile the master data with Kimai or start the master data sync."
				),
				frappe.PermissionError,
			)
		return
	right = NEEDS[need]
	if not set(PAGE_ROLES) & set(frappe.get_roles()):
		frappe.local.response.update({"refusal": api_contract.Refusal.NOT_PERMITTED.value})
		frappe.throw(
			_(
				"Stempelwerk is open to the roles Accounts Manager, Accounts User, Projects Manager and Projects User. Ask your administrator for one of them."
			),
			frappe.PermissionError,
		)
	if right is not None and not frappe.has_permission(*right):
		frappe.local.response.update({"refusal": api_contract.Refusal.NOT_PERMITTED.value})
		frappe.throw(_refusal(need), frappe.PermissionError)


def message(error: api_contract.ContractError) -> str:
	"""The translated sentence for a field the contract refused."""
	return _template(error.code).format(_label(error.field))


@contextmanager
def contract():
	"""Turn a field the contract refuses into a translated validation error for the page, with the code of the
	refusal in the error response, as refusal_codes delivers one."""
	try:
		yield
	except api_contract.ContractError as error:
		frappe.local.response.update(api_contract.refusal_of(error))
		frappe.throw(message(error), frappe.ValidationError, title=_("Request not accepted"))


@contextmanager
def refusal_codes():
	"""Deliver the stable code of a refusal with the error response, and let the error go on as it was raised.

	The layers below set the code as attributes of the raised error (`refusal`, and `refused` by Timesheet), and
	Frappe serialises no attribute of an exception. It serialises frappe.local.response, whole: the request handler
	catches the exception and builds the reply in handle_exception (frappe/app.py:156-157 at v16.61.0), which for a
	JSON request calls report_error (:380-383); report_error adds exc_type and builds the JSON response
	(frappe/utils/response.py:39-64), and as_json dumps frappe.local.response as it stands, with the translated
	message added as _server_messages (:146-156, :200-203). So the keys of api_contract.REFUSAL_KEYS set here reach
	the browser at the top level of the response, beside exc_type and _server_messages. The exception is raised again
	unchanged, so the request still rolls back (frappe/app.py:158-159) and its message still shows."""
	try:
		yield
	except Exception as error:
		frappe.local.response.update(api_contract.refusal_of(error))
		raise


@contextmanager
def kimai_errors():
	"""Turn a failed call to Kimai into a translated refusal with the sentence of its reason, which holds no
	token (stempelwerk.kimai.site.describe). The refusal is raised after the handler, so the error of the client
	does not travel with it into a log."""
	reason = None
	try:
		yield
	except KimaiError as error:
		reason = kimai_site.describe(error)
	if reason is not None:
		frappe.throw(reason, title=_("No connection to Kimai"))


@frappe.whitelist(methods=["POST"])
def fetch_now() -> dict:
	"""Queue a fetch from Kimai; the result follows as the realtime event api_contract.FETCH_EVENT."""
	check_access("fetch")
	return operations.fetch_now()


@frappe.whitelist(methods=["GET"])
def fetch_status() -> dict:
	"""The last fetch run, or None before the first, and whether a fetch is under way. A user who may read the Kimai
	Fetch Log gets the run with all its counts and its error; every other user of the page gets the counts the page
	draws its line from and the code of the error without its sentence."""
	check_access("read")
	return operations.fetch_status()


@frappe.whitelist(methods=["GET"])
def overview(period: str | None = None, customer: str | None = None) -> dict:
	"""The totals per state and the customers of a period."""
	check_access("read")
	with contract():
		request = api_contract.read_overview(period, customer)
	with refusal_codes():
		return operations.overview(request)


@frappe.whitelist(methods=["GET"])
def entries(
	period: str | None = None,
	customer: str | None = None,
	state: str | None = None,
	page: str | int | None = None,
) -> dict:
	"""One page of the imported entries of a period, a customer and a state."""
	check_access("read")
	with contract():
		request = api_contract.read_entries(period, customer, state, page)
	with refusal_codes():
		return operations.entries(request)


@frappe.whitelist(methods=["POST"])
def map(kind: str | None = None, kimai_id: str | int | None = None, target: str | None = None) -> dict:
	"""Save a mapping and apply it to the open entries of the same Kimai thing."""
	check_access("map")
	with contract():
		request = api_contract.read_mapping(kind, kimai_id, target)
	with refusal_codes():
		return operations.map(request)


@frappe.whitelist(methods=["GET"])
def setup_status() -> dict:
	"""Whether the import is set up, as codes the page translates."""
	check_access("page")
	return operations.setup_status()


@frappe.whitelist(methods=["POST"])
def sync_plan() -> dict:
	"""What a reconciliation of the master data with Kimai would do now; it writes nothing. A POST although it
	only reads: it asks Kimai with the stored token, which no link may start."""
	check_access(SYNC)
	with kimai_errors():
		return operations.sync_plan()


@frappe.whitelist(methods=["POST"])
def sync_confirm(plan: str | None = None) -> dict:
	"""Carry out the plan that `plan` names, unless it is no longer the plan of this moment."""
	check_access(SYNC)
	with contract():
		named = api_contract.read_plan(plan)
	with kimai_errors():
		return operations.sync_confirm(named)


@frappe.whitelist(methods=["POST"])
def sync_now() -> dict:
	"""Queue a run of the master data sync."""
	check_access(SYNC)
	return operations.sync_now()
