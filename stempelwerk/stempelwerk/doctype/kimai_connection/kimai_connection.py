"""The connection of one company to Kimai, one document per company and named like it.

`connection_id` and `instance_id` are the app's own: the first stays with the connection for good, the second is
shared by every connection that leads to the same Kimai (stempelwerk.keys). Neither they nor the outcome of the last
fetch are taken from a request, although Frappe would store what one names for a read only field."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.rename_doc import rename_doc
from frappe.utils import escape_html

from stempelwerk import keys
from stempelwerk.kimai import messages, site
from stempelwerk.kimai.client import Access, Answer, ErrorCode, KimaiError
from stempelwerk.settings_rules import SYNC_SWITCHES, Problem, SyncMode, check
from stempelwerk.sync import hooks
from stempelwerk.timesheet_fields import COMPANY, KIMAI_ID, PROVIDER

DOCTYPE = "Kimai Connection"
# What only the app writes, past the controller.
OWN_FIELDS = ("connection_id", "instance_id", "last_fetch", "last_outcome")
RENAMING = "stempelwerk_company_renamed"
MOVING = "stempelwerk_connection_moving"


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
		self.provider = keys.KIMAI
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
			self._change_instance(before)
		self._check_customers()

	def on_update(self):
		"""Note what was released while its kind was off, once the kind is switched on. The release wrote no note then,
		and without one no run would look at the record before its next save."""
		before = self.get_doc_before_save()
		for doctype, fieldname in SYNC_SWITCHES.items():
			if before and self.get(fieldname) and not before.get(fieldname):
				hooks.note_released(self.name, doctype)

	def on_trash(self):
		"""A connection that has imported or mapped something stays: its Timesheets and mappings are found again only
		through it. One that never did takes its releases and waiting notes along."""
		if _in_use(self.name):
			frappe.throw(
				_(
					"This connection has imported Timesheets or mappings, so it cannot be deleted. Switch fetching and the master data sync off instead."
				)
			)
		for doctype in ("Stempelwerk Release", "Kimai Sync Item"):
			frappe.db.delete(doctype, {"company": self.name})

	def _change_instance(self, before):
		if frappe.flags.get(MOVING) == self.name:
			# The same Kimai at another address (move_address): every key made with the instance stays right.
			return
		if before and _in_use(self.name):
			frappe.throw(
				_(
					"This connection has imported Timesheets or mappings of its Kimai, so it cannot lead to another one. If the same Kimai has a new address, choose Move to a new Kimai address in the menu."
				)
			)
		self.instance_id = self._instance_id()

	def _check_customers(self):
		"""A customer of a shared Kimai belongs to one connection. The rows of the other connections are read under a
		lock, so two saves at the same moment cannot both claim one."""
		named = [row.kimai_customer_id for row in self.kimai_customers]
		if any(not kimai_id or kimai_id < 1 for kimai_id in named):
			frappe.throw(_("Choose the Kimai customers with the button, so that each row names one."))
		if len(set(named)) < len(named):
			frappe.throw(_("A Kimai customer stands twice in the list. Remove one of the rows."))
		if not named:
			return
		others = frappe.db.get_values(
			DOCTYPE,
			{"instance_id": self.instance_id, "name": ["!=", self.name]},
			"name",
			for_update=True,
			pluck=True,
		)
		taken = site.customers_of(others) & set(named)
		if taken:
			names = [
				row.kimai_customer_name or row.kimai_customer_id
				for row in self.kimai_customers
				if row.kimai_customer_id in taken
			]
			frappe.throw(
				_("These Kimai customers already belong to another connection: {0}").format(
					", ".join(escape_html(str(name)) for name in names)
				)
			)

	@frappe.whitelist(methods=["POST"])
	def check_connection(self) -> dict[str, str]:
		"""Ask the Kimai of this connection for its version with the saved values, for the button "Check Connection",
		and find out with reads only whether the token may read every user's entries (client.KimaiClient.access).

		Returns the version, the answers "yes", "no" or "unknown" for reading all entries and for setting the export
		mark, and the sentences the form shows; refuses with the translated reason when the connection is incomplete
		or Kimai cannot be talked to. It changes nothing in Kimai, saves nothing and writes no log."""
		company = self._stored("write").name
		client, version = _asked(lambda: (client := site.client(company), client.version()))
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

	@frappe.whitelist(methods=["POST"])
	def move_address(self, kimai_url: str, api_token: str) -> dict[str, str]:
		"""Take over a new address of the same Kimai, with a token typed for it, and keep everything imported and
		mapped. That it is the same Kimai is what the person confirms; what can be checked is checked: Kimai answers
		there with the new token, no other Kimai of this site has that address, and it knows the mapped customers."""
		doc = self._stored("write")
		if not isinstance(kimai_url, str) or not isinstance(api_token, str) or not kimai_url.strip():
			frappe.throw(_("Enter the new Kimai address and the API token."))
		if not api_token.strip() or not api_token.strip("*"):
			frappe.throw(
				_("Enter the API token again: the stored one is only used for the address it was saved with.")
			)
		others = frappe.get_all(
			DOCTYPE, filters={"instance_id": ["!=", doc.instance_id]}, fields=["kimai_url"]
		)
		if any(keys.same_instance(other.kimai_url, kimai_url) for other in others):
			frappe.throw(_("Another connection uses this address for a different Kimai."))
		client = _asked(lambda: _answering(site.client_for(kimai_url, api_token)))
		if not _knows_mapped_customers(doc.name, client):
			frappe.throw(
				_("The Kimai at this address knows none of the mapped customers, so it is a different one.")
			)
		doc.update({"kimai_url": kimai_url, "api_token": api_token})
		frappe.flags[MOVING] = doc.name
		try:
			doc.save()
		finally:
			frappe.flags.pop(MOVING, None)
		return {"kimai_url": doc.kimai_url}

	@frappe.whitelist()
	def sharing(self) -> dict[str, bool]:
		"""Whether another connection leads to the same Kimai; which one is not said."""
		return {"shared": bool(site.siblings(self._stored("read").name))}

	@frappe.whitelist(methods=["POST"])
	def kimai_customer_choices(self) -> list[dict]:
		"""The customers of this Kimai for the list of the form. `taken` marks one another connection names, `hidden`
		one Kimai does not offer for booking."""
		company = self._stored("write").name
		held = _asked(lambda: site.client(company).customers())
		_own, taken = site.shared_customers(company)
		return [
			{"id": one.id, "name": one.name, "hidden": not one.visible, "taken": one.id in taken}
			for one in sorted(held, key=lambda one: (one.name.casefold(), one.id))
		]

	def _stored(self, right: str):
		"""The document as it is saved, once the user has the right to it. Frappe builds the document of a called
		method from what the form sends, and neither its address nor its name is taken from there unasked."""
		if not self.name or not frappe.db.exists(DOCTYPE, self.name):
			raise frappe.PermissionError
		doc = frappe.get_doc(DOCTYPE, self.name)
		doc.check_permission(right)
		return doc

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


def _in_use(company: str) -> bool:
	"""Whether anything imported or mapped hangs on the connection of a company."""
	return bool(
		frappe.db.exists("Timesheet", {COMPANY: company, PROVIDER: keys.KIMAI, KIMAI_ID: ["is", "set"]})
		or frappe.db.exists("Kimai Mapping", {"company": company})
	)


def _asked(work):
	"""What Kimai answered, or its refusal as the sentence a person reads. Raised outside the except block, so the
	KimaiError is not chained to it: an expected answer, not a fault, and nothing a traceback should carry."""
	try:
		return work()
	except KimaiError as error:
		reason = site.describe(error)
	frappe.throw(reason, title=_("No connection to Kimai"))


def _answering(client):
	client.version()
	return client


def _knows_mapped_customers(company: str, client) -> bool:
	"""Whether a Kimai holds at least one customer this connection has mapped, under its id and the name it had
	then. Every Kimai counts its customers from 1, so an id alone proves nothing. Without a named mapping, or where
	the token may not list customers, there is nothing to compare, and the person's word stands."""
	mapped = {
		row.kimai_id: row.kimai_name
		for row in frappe.get_all(
			"Kimai Mapping",
			filters={"company": company, "kind": "Customer", "kimai_name": ["is", "set"]},
			fields=["kimai_id", "kimai_name"],
		)
	}
	if not mapped:
		return True
	try:
		held = client.customers()
	except KimaiError as error:
		if error.code is ErrorCode.PERMISSION_MISSING:
			return True
		return _asked(client.customers)
	return any(mapped.get(customer.id) == customer.name for customer in held)


def _access(client) -> Access:
	"""What the token may, or "cannot be told" when one of the reads behind it fails: the version already proved
	the connection, and a check that only adds knowledge must not turn a working connection into a refusal."""
	try:
		return client.access()
	except KimaiError:
		return Access(all_entries=Answer.UNKNOWN)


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
			return _("Choose for each kind of master data whether its released records go to Kimai.")
		case Problem.SYNC_NEEDS_CONNECTION:
			return _("Enter the Kimai address and the API token before you switch the master data sync on.")
