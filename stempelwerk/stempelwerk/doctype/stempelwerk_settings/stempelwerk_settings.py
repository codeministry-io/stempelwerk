import frappe
from frappe import _
from frappe.model.document import Document

from stempelwerk.settings_rules import Problem, check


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
