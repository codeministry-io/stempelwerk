"""The methods the billing page calls, one per method of stempelwerk.api_contract.METHODS.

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

# The roles of the billing page. The app creates no role of its own (stempelwerk.install); the page is meant for the
# accounting roles of ERPNext. The System Manager is not among them on purpose: administering a site is not billing.
PAGE_ROLES = ("Accounts Manager", "Accounts User")

# What each kind of call needs beyond a role of the page: a right on the DocType the work lands in, as the site's
# permissions grant it. So a site that takes the right to create Kimai Mappings from the Accounts User (by default it
# may read and create, but not write) takes the mapping on the page from them too, and nothing here overrides it.
# "page" needs a role of the page and nothing more: whether billing is set up is what the page shows everyone who may
# open it, so that it can say why there is nothing to see.
NEEDS: MappingProxyType[str, tuple[str, str] | None] = MappingProxyType(
	{
		"page": None,
		"read": ("Timesheet", "read"),
		"fetch": ("Timesheet", "create"),
		"change": ("Timesheet", "write"),
		"map": ("Kimai Mapping", "create"),
		"draft": ("Sales Invoice", "create"),
		"undo": ("Sales Invoice", "delete"),
	}
)

# The texts are literal calls of _ inside functions rather than entries of tables at module level: a function looks
# each text up when it is asked, in the language of the current request and site, whereas module state outlives both
# (the multitenancy rule of the Frappe semgrep rules). The translation guard finds each one as a literal.


def _refusal(need: str) -> str:
	"""Why the current user may not make a call of the kind `need`; LookupError for a kind NEEDS does not name."""
	match need:
		case "read":
			return _("You may not read Timesheets, so the billing page has nothing to show you.")
		case "fetch":
			return _("You may not create Timesheets, so you cannot fetch time entries from Kimai.")
		case "change":
			return _("You may not change Timesheets, so you cannot exclude or include entries.")
		case "map":
			return _("You may not create Kimai Mappings, so you cannot map Kimai data here.")
		case "draft":
			return _("You may not create Sales Invoices, so you cannot create invoice drafts.")
		case "undo":
			return _("You may not delete Sales Invoices, so you cannot undo a billing run.")
	raise LookupError(f"no refusal for the kind of call {need!r}")


def _label(field: Field) -> str:
	"""The translated label of a field the contract names; LookupError for a value that is no field."""
	match field:
		case Field.MONTH:
			return _("Month")
		case Field.FIRST:
			return _("First day")
		case Field.LAST:
			return _("Last day")
		case Field.CUSTOMER:
			return _("Customer")
		case Field.RULE:
			return _("Rounding")
		case Field.GROUPING:
			return _("Grouping")
		case Field.TIMESHEETS:
			return _("Entries")
		case Field.REASON:
			return _("Reason")
		case Field.KIND:
			return _("Kind")
		case Field.KIMAI_ID:
			return _("Kimai ID")
		case Field.TARGET:
			return _("Target")
		case Field.RUN:
			return _("Billing run")
	raise LookupError(f"no label for the field {field!r}")


def _template(code: Code) -> str:
	"""The translated sentence for a contract code, with {0} for the label or the limit; LookupError for a value
	that is no code."""
	match code:
		case Code.MISSING:
			return _("{0} is missing.")
		case Code.NOT_TEXT:
			return _("{0} must be text.")
		case Code.BLANK:
			return _("{0} must not be blank.")
		case Code.TOO_LONG:
			return _("{0} is too long.")
		case Code.NOT_A_MONTH:
			return _("{0} must be a month in the form YYYY-MM.")
		case Code.NOT_A_DATE:
			return _("{0} must be a date in the form YYYY-MM-DD.")
		case Code.BOTH_PERIODS:
			return _("Choose either a month or a first and last day, not both.")
		case Code.REVERSED:
			return _("The period ends before it starts.")
		case Code.UNKNOWN_CHOICE:
			return _("{0} is not one of the choices.")
		case Code.NOT_A_LIST:
			return _("{0} must be a list of Timesheet names.")
		case Code.EMPTY_LIST:
			return _("Select at least one entry.")
		case Code.TOO_MANY:
			return _("Select at most {0} entries at once.")
		case Code.DUPLICATE:
			return _("The same entry was selected twice.")
		case Code.NOT_AN_ID:
			return _("{0} must be a whole number above zero.")
	raise LookupError(f"no message for the code {code!r}")


def check_access(need: str) -> None:
	"""Refuse the current user unless they hold a role of the page and the right NEEDS names for this kind of call.
	A guest holds neither."""
	right = NEEDS[need]
	if not set(PAGE_ROLES) & set(frappe.get_roles()):
		frappe.throw(
			_(
				"The billing page of Stempelwerk is open to the roles Accounts Manager and Accounts User. Ask your administrator for one of them."
			),
			frappe.PermissionError,
		)
	if right is not None and not frappe.has_permission(*right):
		frappe.throw(_refusal(need), frappe.PermissionError)


def message(error: api_contract.ContractError) -> str:
	"""The translated sentence for a field the contract refused."""
	if error.code is Code.TOO_LONG and error.field is Field.LAST:
		return _("A period can cover at most a year.")
	if error.code is Code.TOO_MANY:
		return _template(error.code).format(error.limit or api_contract.MAX_TIMESHEETS)
	return _template(error.code).format(_label(error.field))


@contextmanager
def contract():
	"""Turn a field the contract refuses into a translated validation error for the page."""
	try:
		yield
	except api_contract.ContractError as error:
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


@frappe.whitelist(methods=["POST"])
def fetch_now() -> dict:
	"""Queue a fetch from Kimai; the result follows as the realtime event api_contract.FETCH_EVENT."""
	check_access("fetch")
	return operations.fetch_now()


@frappe.whitelist(methods=["GET"])
def fetch_status() -> dict:
	"""The last fetch run with its counts and error, or None before the first."""
	check_access("read")
	return operations.fetch_status()


@frappe.whitelist(methods=["GET"])
def overview(
	month: str | None = None,
	first: str | None = None,
	last: str | None = None,
	rule: str | None = None,
	grouping: str | None = None,
) -> dict:
	"""Every customer with open entries in the period, with the totals; no period at all is the site's last month."""
	check_access("read")
	with contract():
		period = api_contract.read_period_or_default(month, first, last)
		chosen_rule = api_contract.read_rule(rule)
		chosen_grouping = api_contract.read_grouping(grouping)
	return operations.overview(period, chosen_rule, chosen_grouping)


@frappe.whitelist(methods=["GET"])
def entries(
	customer: str | None = None,
	month: str | None = None,
	first: str | None = None,
	last: str | None = None,
	rule: str | None = None,
) -> dict:
	"""The open entries of one customer in the period; without a customer, the entries that have none."""
	check_access("read")
	with contract():
		name = api_contract.read_customer_or_unassigned(customer)
		period = api_contract.read_period(month, first, last)
		chosen_rule = api_contract.read_rule(rule)
	return operations.entries(name, period, chosen_rule)


@frappe.whitelist(methods=["GET"])
def preview(
	customer: str | None = None,
	month: str | None = None,
	first: str | None = None,
	last: str | None = None,
	rule: str | None = None,
	grouping: str | None = None,
) -> dict:
	"""The invoice of one customer for the period, as create_draft would create it."""
	check_access("read")
	with contract():
		name = api_contract.read_customer(customer)
		period = api_contract.read_period(month, first, last)
		chosen_rule = api_contract.read_rule(rule)
		chosen_grouping = api_contract.read_grouping(grouping)
	return operations.preview(name, period, chosen_rule, chosen_grouping)


@frappe.whitelist(methods=["POST"])
def exclude(timesheets: str | list | None = None, reason: str | None = None) -> dict:
	"""Exclude the entries of these Timesheets with the reason."""
	check_access("change")
	with contract():
		names = api_contract.read_timesheets(timesheets)
		why = api_contract.read_reason(reason)
	with refusal_codes():
		return operations.exclude(names, why)


@frappe.whitelist(methods=["POST"])
def include(timesheets: str | list | None = None) -> dict:
	"""Take the excluded entries of these Timesheets back in."""
	check_access("change")
	with contract():
		names = api_contract.read_timesheets(timesheets)
	with refusal_codes():
		return operations.include(names)


@frappe.whitelist(methods=["POST"])
def map(kind: str | None = None, kimai_id: str | int | None = None, target: str | None = None) -> dict:
	"""Save a mapping and apply it to the open entries of the same Kimai thing."""
	check_access("map")
	with contract():
		request = api_contract.read_mapping(kind, kimai_id, target)
	with refusal_codes():
		return operations.map(request)


@frappe.whitelist(methods=["POST"])
def create_draft(
	customer: str | None = None,
	month: str | None = None,
	first: str | None = None,
	last: str | None = None,
	rule: str | None = None,
	grouping: str | None = None,
) -> dict:
	"""Create the Sales Invoice draft of one customer for the period."""
	check_access("draft")
	with contract():
		name = api_contract.read_customer(customer)
		period = api_contract.read_period(month, first, last)
		chosen_rule = api_contract.read_rule(rule)
		chosen_grouping = api_contract.read_grouping(grouping)
	with refusal_codes():
		return operations.create_draft(name, period, chosen_rule, chosen_grouping)


@frappe.whitelist(methods=["POST"])
def create_batch(
	month: str | None = None,
	first: str | None = None,
	last: str | None = None,
	rule: str | None = None,
	grouping: str | None = None,
) -> dict:
	"""Start a billing run over every ready customer of the period."""
	check_access("draft")
	with contract():
		period = api_contract.read_period(month, first, last)
		chosen_rule = api_contract.read_rule(rule)
		chosen_grouping = api_contract.read_grouping(grouping)
	with refusal_codes():
		return operations.create_batch(period, chosen_rule, chosen_grouping)


@frappe.whitelist(methods=["POST"])
def undo_batch(run: str | None = None) -> dict:
	"""Delete the drafts of a billing run, or answer why the run is locked."""
	check_access("undo")
	with contract():
		name = api_contract.read_run(run)
	return operations.undo_batch(name)


@frappe.whitelist(methods=["GET"])
def batch_status(run: str | None = None) -> dict:
	"""A billing run read again, with its rows and whether it may be undone or retried."""
	check_access("read")
	with contract():
		name = api_contract.read_run(run)
	return operations.batch_status(name)


@frappe.whitelist(methods=["GET"])
def batch_runs() -> dict:
	"""The newest billing runs with their counts."""
	check_access("read")
	return operations.batch_runs()


@frappe.whitelist(methods=["POST"])
def retry_batch(run: str | None = None) -> dict:
	"""Work the failed customers of a run that finished with errors again."""
	check_access("draft")
	with contract():
		name = api_contract.read_run(run)
	with refusal_codes():
		return operations.retry_batch(name)


@frappe.whitelist(methods=["GET"])
def setup_status() -> dict:
	"""Whether billing is set up, as codes the page translates."""
	check_access("page")
	return operations.setup_status()


@frappe.whitelist(methods=["GET"])
def selection_total(timesheets: str | list | None = None, rule: str | None = None) -> dict:
	"""How many entries are selected, and their recorded and billed duration under the rule."""
	check_access("read")
	with contract():
		names = api_contract.read_selection(timesheets)
		chosen_rule = api_contract.read_rule(rule)
	return operations.selection_total(names, chosen_rule)
