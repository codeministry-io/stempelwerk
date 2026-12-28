"""The connection of one company to Kimai, one document per company and named like it.

`connection_id` and `instance_id` are the app's own: the first stays with the connection for good, the second is
shared by every connection that leads to the same Kimai (stempelwerk.keys). Neither they nor the outcome of the last
fetch are taken from a request, although Frappe would store what one names for a read only field."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.rename_doc import rename_doc

from stempelwerk import keys
from stempelwerk.kimai import messages
from stempelwerk.kimai.client import ErrorCode
from stempelwerk.settings_rules import SYNC_SWITCHES, Problem, SyncMode, check

DOCTYPE = "Kimai Connection"
# What only the app writes, past the controller.
OWN_FIELDS = ("connection_id", "instance_id", "last_fetch", "last_outcome")
RENAMING = "stempelwerk_company_renamed"


class KimaiConnection(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from stempelwerk.stempelwerk.doctype.kimai_connection_customer.kimai_connection_customer import (
			KimaiConnectionCustomer,
		)

		api_token: DF.Password | None
		company: DF.Link
		connection_id: DF.Data | None
		enabled: DF.Check
		fetch_interval: DF.Literal["Every 15 minutes", "Hourly", "Every 6 hours", "Daily"]
		instance_id: DF.Data | None
		kimai_customers: DF.Table[KimaiConnectionCustomer]
		kimai_url: DF.Data | None
		last_fetch: DF.Datetime | None
		last_outcome: DF.Literal["", "Success", "Partial", "Failed"]
		mark_after_import: DF.Check
		release_on_delete: DF.Check
		require_employee_mapping: DF.Check
		start_date: DF.Date | None
		sync_activity_types: DF.Check
		sync_create: DF.Check
		sync_customers: DF.Check
		sync_hide: DF.Check
		sync_projects: DF.Check
		sync_update: DF.Check
	# end: auto-generated types

	def validate(self):
		if not self.is_new():
			# Frappe puts the company back to the name after this method, so the rules must see that one.
			self.company = self.name
		before = self.get_doc_before_save()
		self._keep_own_fields(before)
		checked = check(
			enabled=bool(self.enabled),
			address=self.kimai_url,
			token=self.api_token,
			start_date=self.start_date,
			interval=self.fetch_interval,
			stored_address=before.kimai_url if before else None,
			sync_modes=[
				SyncMode.RELEASED_ONLY if self.get(fieldname) else SyncMode.OFF
				for fieldname in SYNC_SWITCHES.values()
			],
		)
		if checked.problems:
			frappe.throw("<br>".join(message(problem) for problem in checked.problems))
		self.kimai_url = checked.address or None
		if not before or not keys.same_instance(before.kimai_url, self.kimai_url):
			self.instance_id = self._instance_id()

	def before_rename(self, old, new, merge=False):
		# The name is the company, so only the company itself is renamed (company_renamed).
		if not frappe.flags.get(RENAMING):
			frappe.throw(_("A Kimai connection is named like its company. Rename the company instead."))

	def _keep_own_fields(self, before):
		for fieldname in OWN_FIELDS:
			self.set(fieldname, before.get(fieldname) if before else None)
		if not self.connection_id:
			self.connection_id = frappe.generate_hash(length=10)

	def _instance_id(self) -> str:
		"""The id another connection to the same Kimai has already, or a new one."""
		for other in frappe.get_all(
			DOCTYPE, filters={"name": ["!=", self.name]}, fields=["kimai_url", "instance_id"]
		):
			if other.instance_id and keys.same_instance(other.kimai_url, self.kimai_url):
				return other.instance_id
		return frappe.generate_hash(length=10)


def company_merging(doc, method, old, new, merge=False):
	"""Before a company is renamed: one that is merged into another would bring a second connection along."""
	if merge and frappe.db.exists(DOCTYPE, old) and frappe.db.exists(DOCTYPE, new):
		frappe.throw(
			_("Both companies have a Kimai connection. Delete the one of {0} before you merge them.").format(
				frappe.bold(old)
			)
		)


def company_renamed(doc, method, old, new, merge=False):
	"""After a company was renamed: its connection takes the new name. Frappe follows the link to the company in every
	document, but leaves a document that is named after that link under its old name."""
	if not frappe.db.exists(DOCTYPE, old):
		return
	frappe.flags[RENAMING] = True
	try:
		rename_doc(DOCTYPE, old, new, force=True, ignore_permissions=True, show_alert=False)
	finally:
		frappe.flags[RENAMING] = False


def message(problem: Problem) -> str:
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
		case Problem.ADDRESS_INSECURE:
			# The very sentence the client's refusal reads as at "Check Connection" (messages.text).
			return messages.text(ErrorCode.INSECURE_ADDRESS, _)
		case Problem.TOKEN_MISSING:
			return _("Enter the API token before you switch fetching on.")
		case Problem.NEW_ADDRESS_NEEDS_TOKEN:
			return _(
				"The Kimai address now points to another server. Enter the API token again in the same save, so that "
				"the token stored for the old server is never sent to the new one."
			)
		case Problem.STORED_TOKEN_NEEDS_ADDRESS:
			return _(
				"Enter the API token again together with the address: a stored token is only used for the address it "
				"was saved with."
			)
		case Problem.TOKEN_INVALID:
			return _(
				"The API token contains a character that no Kimai token has. Copy the token from Kimai again."
			)
		case Problem.INTERVAL_UNKNOWN:
			return _("Choose how often Stempelwerk fetches from Kimai.")
		case Problem.START_DATE_MISSING:
			return _(
				"Enter the start date before you switch fetching on, so that no time entry from before it is fetched."
			)
		case Problem.SYNC_MODE_UNKNOWN:
			return _(
				"Choose for each kind of master data whether none, the released or all records go to Kimai."
			)
		case Problem.SYNC_NEEDS_CONNECTION:
			return _("Enter the Kimai address and the API token before you switch the master data sync on.")
