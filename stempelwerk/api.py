"""The methods the billing page calls, one per method of stempelwerk.api_contract.METHODS.

Each one names the single HTTP verb it accepts (a read GET, anything that changes something POST, so a link or an
image tag can never change data), starts with check_access, reads its arguments only through the contract, and then
calls the function of the same name in stempelwerk.operations, which callers without the page use directly. A field
the contract refuses becomes a translated message here; the contract itself carries only codes.

Frappe validates the type hints of a whitelisted function in a request (frappe/__init__.py at v16.61.0), so they
name every form an argument may arrive in, and the contract decides what is meant. Every argument defaults to None:
a missing one is refused by the contract with its field, not by Python with a TypeError the page cannot show."""

from collections.abc import Callable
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
NEEDS: MappingProxyType[str, tuple[str, str]] = MappingProxyType(
	{
		"read": ("Timesheet", "read"),
		"fetch": ("Timesheet", "create"),
		"change": ("Timesheet", "write"),
		"map": ("Kimai Mapping", "create"),
		"draft": ("Sales Invoice", "create"),
		"undo": ("Sales Invoice", "delete"),
	}
)

# The texts are written out in each lambda so the translation is looked up in the language of the request, and so
# the translation guard finds each one as a literal.
_REFUSALS: dict[str, Callable[[], str]] = {
	"read": lambda: _("You may not read Timesheets, so the billing page has nothing to show you."),
	"fetch": lambda: _("You may not create Timesheets, so you cannot fetch time entries from Kimai."),
	"change": lambda: _("You may not change Timesheets, so you cannot exclude or include entries."),
	"map": lambda: _("You may not create Kimai Mappings, so you cannot map Kimai data here."),
	"draft": lambda: _("You may not create Sales Invoices, so you cannot create invoice drafts."),
	"undo": lambda: _("You may not delete Sales Invoices, so you cannot undo a billing run."),
}

_LABELS: dict[Field, Callable[[], str]] = {
	Field.MONTH: lambda: _("Month"),
	Field.FIRST: lambda: _("First day"),
	Field.LAST: lambda: _("Last day"),
	Field.CUSTOMER: lambda: _("Customer"),
	Field.RULE: lambda: _("Rounding"),
	Field.GROUPING: lambda: _("Grouping"),
	Field.TIMESHEETS: lambda: _("Entries"),
	Field.REASON: lambda: _("Reason"),
	Field.KIND: lambda: _("Kind"),
	Field.KIMAI_ID: lambda: _("Kimai ID"),
	Field.TARGET: lambda: _("Target"),
	Field.RUN: lambda: _("Billing run"),
}

_MESSAGES: dict[Code, Callable[[], str]] = {
	Code.MISSING: lambda: _("{0} is missing."),
	Code.NOT_TEXT: lambda: _("{0} must be text."),
	Code.BLANK: lambda: _("{0} must not be blank."),
	Code.TOO_LONG: lambda: _("{0} is too long."),
	Code.NOT_A_MONTH: lambda: _("{0} must be a month in the form YYYY-MM."),
	Code.NOT_A_DATE: lambda: _("{0} must be a date in the form YYYY-MM-DD."),
	Code.BOTH_PERIODS: lambda: _("Choose either a month or a first and last day, not both."),
	Code.REVERSED: lambda: _("The period ends before it starts."),
	Code.UNKNOWN_CHOICE: lambda: _("{0} is not one of the choices."),
	Code.NOT_A_LIST: lambda: _("{0} must be a list of Timesheet names."),
	Code.EMPTY_LIST: lambda: _("Select at least one entry."),
	Code.TOO_MANY: lambda: _("Select at most {0} entries at once."),
	Code.DUPLICATE: lambda: _("The same entry was selected twice."),
	Code.NOT_AN_ID: lambda: _("{0} must be a whole number above zero."),
}


def check_access(need: str) -> None:
	"""Refuse the current user unless they hold a role of the page and the right NEEDS names for this kind of call.
	A guest holds neither."""
	doctype, right = NEEDS[need]
	if not set(PAGE_ROLES) & set(frappe.get_roles()):
		frappe.throw(
			_(
				"The billing page of Stempelwerk is open to the roles Accounts Manager and Accounts User. Ask your administrator for one of them."
			),
			frappe.PermissionError,
		)
	if not frappe.has_permission(doctype, right):
		frappe.throw(_REFUSALS[need](), frappe.PermissionError)


def message(error: api_contract.ContractError) -> str:
	"""The translated sentence for a field the contract refused."""
	if error.code is Code.TOO_LONG and error.field is Field.LAST:
		return _("A period can cover at most a year.")
	if error.code is Code.TOO_MANY:
		return _MESSAGES[error.code]().format(api_contract.MAX_TIMESHEETS)
	return _MESSAGES[error.code]().format(_LABELS[error.field]())


@contextmanager
def contract():
	"""Turn a field the contract refuses into a translated validation error for the page."""
	try:
		yield
	except api_contract.ContractError as error:
		frappe.throw(message(error), frappe.ValidationError, title=_("Request not accepted"))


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
	"""Every customer with open entries in the period, with the totals."""
	check_access("read")
	with contract():
		period = api_contract.read_period(month, first, last)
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
	"""The open entries of one customer in the period."""
	check_access("read")
	with contract():
		name = api_contract.read_customer(customer)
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
	return operations.exclude(names, why)


@frappe.whitelist(methods=["POST"])
def include(timesheets: str | list | None = None) -> dict:
	"""Take the excluded entries of these Timesheets back in."""
	check_access("change")
	with contract():
		names = api_contract.read_timesheets(timesheets)
	return operations.include(names)


@frappe.whitelist(methods=["POST"])
def map(kind: str | None = None, kimai_id: str | int | None = None, target: str | None = None) -> dict:
	"""Save a mapping and apply it to the open entries of the same Kimai thing."""
	check_access("map")
	with contract():
		request = api_contract.read_mapping(kind, kimai_id, target)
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
	return operations.create_batch(period, chosen_rule, chosen_grouping)


@frappe.whitelist(methods=["POST"])
def undo_batch(run: str | None = None) -> dict:
	"""Delete the drafts of a billing run, or answer why the run is locked."""
	check_access("undo")
	with contract():
		name = api_contract.read_run(run)
	return operations.undo_batch(name)
