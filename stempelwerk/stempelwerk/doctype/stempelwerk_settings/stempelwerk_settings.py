import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import escape_html

from stempelwerk import about
from stempelwerk.kimai import messages, site
from stempelwerk.kimai.client import Access, Answer, KimaiError
from stempelwerk.settings_rules import SYNC_SWITCHES, SyncMode, check
from stempelwerk.stempelwerk.doctype.kimai_connection.kimai_connection import message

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
			frappe.throw("<br>".join(message(problem) for problem in checked.problems))
		self.kimai_url = checked.address or None
		# Settings saved before the master data sync existed hold no value of its fields, and their form sends none;
		# such a kind is off (settings_rules.sync_mode) and is stored as that, so the form shows what the app reads.
		for fieldname in SYNC_SWITCHES.values():
			if not self.get(fieldname):
				self.set(fieldname, SyncMode.OFF.value)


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
