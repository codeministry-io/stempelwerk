import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import escape_html

from stempelwerk.kimai import site
from stempelwerk.kimai.client import KimaiError
from stempelwerk.settings_rules import Problem, check

DOCTYPE = "Stempelwerk Settings"


class StempelwerkSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		api_token: DF.Password | None
		company: DF.Link | None
		default_item: DF.Link | None
		enabled: DF.Check
		fetch_interval: DF.Literal["Every 15 minutes", "Hourly", "Every 6 hours", "Daily"]
		kimai_url: DF.Data | None
		require_employee_mapping: DF.Check
		start_date: DF.Date | None
	# end: auto-generated types

	def validate(self):
		# Frappe runs this before its own mandatory check, so a bookkeeper reads these messages, not the generic one.
		checked = check(
			enabled=bool(self.enabled),
			address=self.kimai_url,
			token=self.api_token,
			start_date=self.start_date,
			default_item=self.default_item,
			interval=self.fetch_interval,
		)
		if checked.problems:
			frappe.throw("<br>".join(_message(problem) for problem in checked.problems))
		self.kimai_url = checked.address or None


def _message(problem: Problem) -> str:
	"""The translated text of a problem. Each text is written out in its own call, so the translation guard and
	Frappe's extraction both see it."""
	match problem:
		case Problem.ADDRESS_MISSING:
			return _("Enter the Kimai address before you switch fetching on.")
		case Problem.ADDRESS_INVALID:
			return _(
				"The Kimai address is not a complete web address. Enter it the way you open Kimai in the browser, "
				"for example https://kimai.example.com."
			)
		case Problem.TOKEN_MISSING:
			return _("Enter the API token before you switch fetching on.")
		case Problem.INTERVAL_UNKNOWN:
			return _("Choose how often Stempelwerk fetches from Kimai.")
		case Problem.START_DATE_MISSING:
			return _(
				"Enter the start date before you switch fetching on, so that no time entry from before it is fetched."
			)
		case Problem.DEFAULT_ITEM_MISSING:
			return _("Choose the default invoice item before you switch fetching on.")


@frappe.whitelist(methods=["POST"])
def check_connection() -> dict[str, str]:
	"""Ask Kimai for its version with the saved settings, for the button "Check Connection" of the form.

	Returns the version and the sentence the form shows; refuses with the translated reason when the settings are
	incomplete or Kimai cannot be talked to. It only reads: the check saves nothing and writes no log.
	"""
	# The method is reachable by URL, not only through the form, so it checks the permission itself: whoever may
	# edit the settings may try the token stored in them, nobody else.
	frappe.has_permission(DOCTYPE, "write", throw=True)
	try:
		version = site.client().version()
	except KimaiError as error:
		reason = site.describe(error)
	else:
		return {
			"version": version.version,
			# The version comes from the answering server, and the desk shows the sentence as HTML.
			"message": _("Connected to Kimai {0}.").format(escape_html(version.version)),
		}
	# Raised outside the except block, so the KimaiError is not chained to the refusal: an expected answer, not a
	# fault, and nothing a traceback in a log should carry.
	frappe.throw(reason, title=_("No connection to Kimai"))
