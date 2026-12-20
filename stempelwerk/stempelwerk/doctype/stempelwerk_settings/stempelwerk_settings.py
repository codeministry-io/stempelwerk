import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import escape_html

from stempelwerk import about
from stempelwerk.kimai import messages, site
from stempelwerk.kimai.client import Access, Answer, ErrorCode, KimaiError
from stempelwerk.settings_rules import SYNC_SWITCHES, Problem, SyncMode, check

DOCTYPE = "Stempelwerk Settings"


class StempelwerkSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		api_token: DF.Password | None
		company: DF.Link | None
		enabled: DF.Check
		fetch_interval: DF.Literal["Every 15 minutes", "Hourly", "Every 6 hours", "Daily"]
		kimai_url: DF.Data | None
		mark_after_import: DF.Check
		release_on_delete: DF.Check
		require_employee_mapping: DF.Check
		start_date: DF.Date | None
		sync_activity_types: DF.Literal["Off", "Released only", "All"]
		sync_create: DF.Check
		sync_customers: DF.Literal["Off", "Released only", "All"]
		sync_hide: DF.Check
		sync_projects: DF.Literal["Off", "Released only", "All"]
		sync_update: DF.Check
	# end: auto-generated types

	def onload(self):
		# What the tab "About Stempelwerk" shows. It goes with the document to the form, whose script builds it in the
		# HTML field; nothing of it is stored.
		self.set_onload("about", about.block(_, language=frappe.local.lang))

	def validate(self):
		# Frappe runs this before its own mandatory check, so a bookkeeper reads these messages, not the generic one.
		# It runs before _save_passwords too (Document._validate, frappe/model/document.py:1066-1076 at v16.61.0), so
		# api_token still holds what the form sent: the mask of the stored token, a new token or nothing. The rule is
		# the same for every role that may save the settings, whether it may read the token or not.
		# The settings are one document, named like their DocType. A save may send another name, and Frappe would
		# store the token under it (Document._save_passwords, frappe/model/document.py:3412 at v16.61.0), beside the
		# stored one instead of in its place: the old token would stay and follow to the address of that save.
		if self.name != self.doctype:
			frappe.throw(_("The Stempelwerk Settings cannot be saved under another name."))
		before = self.get_doc_before_save()
		checked = check(
			enabled=bool(self.enabled),
			address=self.kimai_url,
			token=self.api_token,
			start_date=self.start_date,
			interval=self.fetch_interval,
			stored_address=before.kimai_url if before else None,
			sync_modes=[self.get(fieldname) for fieldname in SYNC_SWITCHES.values()],
		)
		if checked.problems:
			frappe.throw("<br>".join(_message(problem) for problem in checked.problems))
		self.kimai_url = checked.address or None
		# Settings saved before the master data sync existed hold no value of its fields, and their form sends none;
		# such a kind is off (settings_rules.sync_mode) and is stored as that, so the form shows what the app reads.
		for fieldname in SYNC_SWITCHES.values():
			if not self.get(fieldname):
				self.set(fieldname, SyncMode.OFF.value)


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


@frappe.whitelist(methods=["POST"])
def check_connection() -> dict[str, str]:
	"""Ask Kimai for its version with the saved settings, for the button "Check Connection" of the form, and find
	out with reads only whether the token may read every user's entries (client.KimaiClient.access).

	Returns the version, the answers "yes", "no" or "unknown" for reading all entries and for setting the export
	mark, and the sentences the form shows; refuses with the translated reason when the settings are incomplete or
	Kimai cannot be talked to. It only reads: the check changes nothing in Kimai, saves nothing and writes no log.
	"""
	# The method is reachable by URL, not only through the form, so it checks the permission itself: whoever may
	# edit the settings may try the token stored in them, nobody else.
	frappe.has_permission(DOCTYPE, "write", throw=True)
	try:
		client = site.client()
		version = client.version()
	except KimaiError as error:
		reason = site.describe(error)
	else:
		access = _access(client)
		lines = [
			# The version comes from the answering server, and the desk shows the sentence as HTML.
			_("Connected to Kimai {0}.").format(escape_html(version.version)),
			*messages.access_lines(access, _),
		]
		return {
			"version": version.version,
			"all_entries": access.all_entries.value,
			"export_mark": access.export_mark.value,
			"message": "<br>".join(lines),
		}
	# Raised outside the except block, so the KimaiError is not chained to the refusal: an expected answer, not a
	# fault, and nothing a traceback in a log should carry.
	frappe.throw(reason, title=_("No connection to Kimai"))


def _access(client) -> Access:
	"""What the token may, or "cannot be told" when one of the reads behind it fails: the version already proved
	the connection, and a check that only adds knowledge must not turn a working connection into a refusal."""
	try:
		return client.access()
	except KimaiError:
		return Access(all_entries=Answer.UNKNOWN)
