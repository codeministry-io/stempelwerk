"""The connection of one company to Kimai, one document per company and named like it.

`connection_id` and `instance_id` are the app's own: the first stays with the connection for good, the second is
shared by every connection that leads to the same Kimai (stempelwerk.keys). Neither they nor the outcome of the last
fetch are taken from a request, although Frappe would store what one names for a read only field."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.rename_doc import rename_doc
from frappe.utils import cint, escape_html

from stempelwerk import companies, keys
from stempelwerk.kimai import messages, site
from stempelwerk.kimai.client import Access, Answer, ErrorCode, KimaiError
from stempelwerk.mapping import site as mapping_site
from stempelwerk.settings_rules import (
	PROJECT_FIELD_SWITCHES,
	SYNC_PROJECTS,
	SYNC_SWITCHES,
	Problem,
	SyncMode,
	check,
	is_kept_token,
)
from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import HIDE
from stempelwerk.stempelwerk.doctype.stempelwerk_release import stempelwerk_release
from stempelwerk.sync import hooks
from stempelwerk.sync.project_fields import Group
from stempelwerk.timesheet_fields import (
	COMPANY,
	ENTRY_KEY,
	KIMAI_ID,
	PROVIDER,
	REFERENCES,
	ReferencesError,
	load_references,
)

DOCTYPE = "Kimai Connection"
# What only the app writes, past the controller.
OWN_FIELDS = ("connection_id", "instance_id", "last_fetch", "last_outcome")
RENAMING = "stempelwerk_company_renamed"
MOVING = "stempelwerk_connection_moving"
SWITCHING = "stempelwerk_project_fields_on"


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
		sync_project_hours: DF.Check
		sync_project_numbers: DF.Check
		sync_project_period: DF.Check
		sync_projects: DF.Check
		sync_update: DF.Check
	# end: auto-generated types

	def validate(self):
		if not self.is_new():
			# Frappe puts the company back to the name after this method, so the rules must see that one.
			self.company = self.name
		elif self.name != self.company:
			# Frappe names it by its company, but the second version of the REST API lets a request choose the name,
			# and the company is set to the name after this method: the right was asked about another company then.
			frappe.throw(_("A Kimai connection is named like its company."))
		self.provider = keys.KIMAI
		before = self.get_doc_before_save()
		self._keep_own_fields(before)
		self._check_project_fields(before)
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
		unchanged = before and (
			(before.kimai_url or None) == self.kimai_url
			or keys.same_instance(before.kimai_url, self.kimai_url)
		)
		anew = not unchanged and self._change_instance(before)
		self._check_rows()
		former = {row.kimai_customer_id for row in before.kimai_customers} if before and not anew else set()
		claimed = {row.kimai_customer_id for row in self.kimai_customers} - former
		# Kimai is asked before anything is locked, so that a slow one holds up no other save.
		former_instance = None if before else self._instance_of_former_installation()
		joins = bool(anew and self._shared_instance())
		self._check_claims(claimed, joins=joins)
		if anew:
			shared = self._shared_instance(for_update=True)
			if shared and not joins:
				# Another connection to this Kimai was saved in between.
				self._check_claims(claimed, joins=True)
			if shared and former_instance and shared != former_instance:
				frappe.throw(
					_(
						"This company still has Timesheets of a former installation from this Kimai. Create its connection before the others to the same Kimai."
					)
				)
			if former_instance and not shared:
				self._check_former_companies(former_instance)
			self.instance_id = shared or former_instance or frappe.generate_hash(length=10)
			if shared:
				self._warn_of_empty_lists()
		self._check_taken()

	def on_update(self):
		"""Note what was released while its kind was off, once the kind is switched on. The release wrote no note then,
		and without one no run would look at the record before its next save."""
		before = self.get_doc_before_save()
		for doctype, fieldname in SYNC_SWITCHES.items():
			if self.get(fieldname) and not (before and before.get(fieldname)):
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
			return False
		if before and _in_use(self.name):
			if not before.kimai_url:
				# Its Kimai was never named, as after a migration of settings without an address: it is named now.
				if not self._check_same_kimai(self.kimai_url, self._token()):
					self._leave_former_kimai()
				return False
			frappe.throw(
				_(
					"This connection has imported Timesheets or mappings of its Kimai, so it cannot lead to another one. If the same Kimai has a new address, choose Move to a new Kimai address in the menu."
				)
			)
		if before:
			# The same holds for the ids in the notes that wait to hide a deleted record there.
			frappe.db.delete("Kimai Sync Item", {"company": self.name, "action": HIDE})
			self._switch_project_fields_off(
				_(
					"The project fields in Kimai were switched off, because what they change was shown for the former Kimai. Switch them on again to see what changes in this one."
				)
			)
		if before and self.kimai_customers:
			# Every Kimai counts its customers from 1, so the ids of the former one name others here.
			former = {row.kimai_customer_id for row in before.kimai_customers}
			kept = [row for row in self.kimai_customers if row.kimai_customer_id not in former]
			if len(kept) < len(self.kimai_customers):
				self.set("kimai_customers", kept)
				frappe.msgprint(
					_(
						"The Kimai customers were taken off the list, because they belong to the former Kimai."
					),
					indicator="orange",
					alert=True,
				)
		return True

	def _leave_former_kimai(self):
		"""The Kimai at the new address was not recognised: nothing of the project fields goes on there unseen."""
		mapping_site.forget_former_kimai(self.name)
		self._switch_project_fields_off(_unrecognised())

	def _switch_project_fields_off(self, message: str):
		"""What a person confirmed was a plan of the former Kimai; the new one, or one that may be another, may hold other
		values to overwrite. `message` says why, where one was on."""
		on = [fieldname for fieldname in PROJECT_FIELD_SWITCHES.values() if cint(self.get(fieldname))]
		for fieldname in on:
			self.set(fieldname, 0)
		if on:
			frappe.msgprint(message, indicator="orange", alert=True)

	def _token(self) -> str | None:
		"""The token of this save: the one typed, or the stored one where the form sends its asterisks. An emptied
		field has none: the rules let a new address pass with it, so the stored token must not go there."""
		if is_kept_token(self.api_token):
			return None if self.is_new() else self.get_password("api_token", raise_exception=False)
		return (self.api_token or "").strip() or None

	def _check_claims(self, claimed: set[int], *, joins: bool):
		"""What a connection takes from a Kimai another one may use as well, it has to be allowed to see there: an
		address is no secret, and without this it would be enough to take the entries of another company away. So one
		that joins a Kimai in use needs a token Kimai accepts, and that token has to show each customer it newly
		names."""
		if not claimed and not joins:
			return
		token = self._token()
		if not self.kimai_url or not token:
			frappe.throw(
				_("Enter the API token: Stempelwerk asks this Kimai whether it may use it and its customers.")
			)
		client = _asked(lambda: _answering(site.client_for(self.kimai_url, token)))
		if not claimed:
			return
		seen = {customer.id for customer in _asked(client.customers)}
		if unseen := claimed - seen:
			names = [
				row.kimai_customer_name or row.kimai_customer_id
				for row in self.kimai_customers
				if row.kimai_customer_id in unseen
			]
			frappe.throw(
				_("Kimai does not show these customers to the API token: {0}").format(
					", ".join(escape_html(str(name)) for name in names)
				)
			)

	def _instance_of_former_installation(self) -> str | None:
		"""The instance the Timesheets of this company came from when the app was removed and installed again: they
		keep their fields, their connection is gone. The fetch finds them by their Kimai id, and every Kimai counts
		its entries from 1, so another Kimai would overwrite them. A new connection therefore has to lead to a Kimai
		that knows a customer one of them names, by id and name, and goes on with the keys they have."""
		rows = frappe.get_all(
			"Timesheet",
			filters={PROVIDER: keys.KIMAI, COMPANY: self.company, ENTRY_KEY: ["is", "set"]},
			fields=[ENTRY_KEY, REFERENCES],
		)
		if not rows:
			return None
		token = self._token()
		if not self.kimai_url or not token:
			frappe.throw(
				_(
					"This company still has Timesheets of a former installation. Enter the address and the API token of the Kimai they came from."
				)
			)
		client = _asked(lambda: _answering(site.client_for(self.kimai_url, token)))
		held = {(customer.id, customer.name) for customer in _asked(client.customers)}
		named = set()
		for row in rows:
			try:
				customer = load_references(row[REFERENCES]).customer
			except ReferencesError:
				continue
			named.add((customer.id, customer.name))
		instances = {row[ENTRY_KEY].split(":")[1] for row in rows}
		if len(instances) > 1 or not named & held:
			frappe.throw(
				_(
					"This company still has Timesheets of a former installation, and this Kimai knows none of their customers, so it is a different one."
				)
			)
		return instances.pop()

	def _check_former_companies(self, instance: str):
		"""Connections with one instance trust each other's ids. Whoever takes the one of a former installation along to
		an address no other connection vouches for speaks for every company it still belongs to, as in move_address: at
		a server of their own the fetch would touch the Timesheets of the others."""
		held = frappe.get_all(
			"Timesheet",
			filters={PROVIDER: keys.KIMAI, ENTRY_KEY: ["like", f"{keys.KIMAI}:{instance}:%"]},
			pluck=COMPANY,
			distinct=True,
			order_by=None,
		)
		# A mapping names its connection only, and one with mappings cannot be deleted, so the connections cover them.
		connected = frappe.get_all(DOCTYPE, filters={"instance_id": instance}, pluck="company")
		if not all(companies.may_see(company) for company in {*held, *connected}):
			frappe.throw(
				_(
					"Timesheets of a former installation from this Kimai belong to another company too. Only someone who may see all of these companies can create the connection."
				),
				frappe.PermissionError,
			)

	def _warn_of_empty_lists(self):
		"""Say to whoever makes a Kimai a shared one that a connection to it lists no customers: it needed no list so
		far and imports nothing from now on. Whose it is, is not said."""
		others = frappe.db.get_values(
			DOCTYPE, {"instance_id": self.instance_id, "name": ["!=", self.name or ""]}, "name", pluck=True
		)
		if any(not site.customers_of([other]) for other in others):
			frappe.msgprint(
				_(
					"Another connection to this Kimai lists no Kimai customers yet. It imports nothing from now on until its customers are chosen in it."
				),
				title=_("This Kimai is shared now"),
				indicator="orange",
			)

	def _check_rows(self):
		named = [row.kimai_customer_id for row in self.kimai_customers]
		if any(not kimai_id or kimai_id < 1 for kimai_id in named):
			frappe.throw(_("Choose the Kimai customers with the button, so that each row names one."))
		if len(set(named)) < len(named):
			frappe.throw(_("A Kimai customer stands twice in the list. Remove one of the rows."))

	def _check_taken(self):
		"""A customer of a shared Kimai belongs to one connection. The rows of the other connections are read under a
		lock, so two saves at the same moment cannot both claim one."""
		named = {row.kimai_customer_id for row in self.kimai_customers}
		if not named:
			return
		others = {"instance_id": self.instance_id, "name": ["!=", self.name]}
		held = frappe.db.get_values(DOCTYPE, others, "name", for_update=True, pluck=True)
		taken = site.customers_of(held, for_update=True) & named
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
		there with the new token, no other Kimai of this site has that address, and it knows the mapped customers. Where
		there is no customer to know it by, the person's word is enough to move, but not to go on overwriting the project
		fields there: they go off. The other connections to this Kimai stay at their address and keep theirs."""
		doc = self._stored("write")
		if not isinstance(kimai_url, str) or not isinstance(api_token, str) or not kimai_url.strip():
			frappe.throw(_("Enter the new Kimai address and the API token."))
		if not api_token.strip() or not api_token.strip("*"):
			frappe.throw(
				_("Enter the API token again: the stored one is only used for the address it was saved with.")
			)
		if not all(companies.may_see(other) for other in site.siblings(doc.name)):
			# The connections to one Kimai trust each other's ids. At a server of someone's own this one would speak
			# for the entries, the customers and the sync of the other companies.
			frappe.throw(
				_(
					"Another company uses this Kimai too. Only someone who may see all of its connections can move one of them."
				),
				frappe.PermissionError,
			)
		recognised = doc._check_same_kimai(kimai_url, api_token)
		if not recognised and not keys.same_instance(doc.kimai_url, kimai_url):
			doc._leave_former_kimai()
		doc.update({"kimai_url": kimai_url, "api_token": api_token})
		frappe.flags[MOVING] = doc.name
		try:
			doc.save()
		finally:
			frappe.flags.pop(MOVING, None)
		return {"kimai_url": doc.kimai_url}

	def _check_same_kimai(self, kimai_url: str, token: str | None) -> bool:
		"""Refuse an address that is not the one of the Kimai this connection imported from, as far as that can be told, and
		answer whether the Kimai there was recognised by a mapped customer."""
		others = frappe.get_all(
			DOCTYPE,
			filters={"instance_id": ["!=", self.instance_id], "name": ["!=", self.name]},
			fields=["kimai_url"],
		)
		if any(keys.same_instance(other.kimai_url, kimai_url) for other in others):
			frappe.throw(_("Another connection uses this address for a different Kimai."))
		if not token:
			frappe.throw(_("Enter the new Kimai address and the API token."))
		client = _asked(lambda: _answering(site.client_for(kimai_url, token)))
		known = _knows_mapped_customers(self.name, client)
		if known is Answer.NO:
			frappe.throw(
				_("The Kimai at this address knows none of the mapped customers, so it is a different one.")
			)
		return known is Answer.YES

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
		return _permitted(self.name, right)

	def before_rename(self, old, new, merge=False):
		# The name is the company, so only the company itself is renamed (company_renamed).
		if not frappe.flags.get(RENAMING):
			frappe.throw(_("A Kimai connection is named like its company. Rename the company instead."))

	def _keep_own_fields(self, before):
		for fieldname in OWN_FIELDS:
			self.set(fieldname, before.get(fieldname) if before else None)
		if not self.connection_id:
			self.connection_id = frappe.generate_hash(length=10)

	def _check_project_fields(self, before):
		"""Refuse a switch of the project fields that goes on, whoever saves the document: the form, the REST API and an
		import alike. From then on the fields of Kimai are overwritten and emptied, so a person sees which ones first,
		and only switch_project_fields_on, called for the plan a person confirmed, lets one through. Going off changes
		nothing in Kimai and is left to every save."""
		for fieldname in PROJECT_FIELD_SWITCHES.values():
			# Read as Frappe stores it: a request may send a tick as text.
			if not cint(self.get(fieldname)) or (before and before.get(fieldname)):
				continue
			if frappe.flags.get(SWITCHING) != (self.name, fieldname):
				frappe.throw(
					_(
						"Switch the project fields on with the button in the section Project fields in Kimai: it shows first what changes in Kimai."
					)
				)

	def _shared_instance(self, *, for_update: bool = False) -> str | None:
		"""The id another connection to the same Kimai has already. `for_update` sees one that was saved since this
		transaction began, too, and lets no further one be saved until this one is."""
		for other in frappe.db.get_values(
			DOCTYPE,
			{"name": ["!=", self.name or ""]},
			["kimai_url", "instance_id"],
			as_dict=True,
			for_update=for_update,
		):
			if other.instance_id and keys.same_instance(other.kimai_url, self.kimai_url):
				return other.instance_id
		return None


def switch_project_fields_on(company: str, group: Group) -> int:
	"""Switch a group of project fields on in the connection of a company, and answer how many released projects were
	noted for the next run. The one way to do it (KimaiConnection._check_project_fields), for the plan a person
	confirmed; it checks neither the plan nor the role of the caller, only the right to change the connection.

	Every project of the connection is held against Kimai anew, also when the group is on already: the plan said
	what changes there, and an earlier checksum would keep a project from being looked at."""
	fieldname = Group(group).switch
	doc = _permitted(company, "write")
	if not doc.get(SYNC_PROJECTS):
		frappe.throw(_('Switch "Sync released projects" on first: without it no project goes to Kimai.'))
	doc.set(fieldname, 1)
	frappe.flags[SWITCHING] = (doc.name, fieldname)
	try:
		doc.save()
	finally:
		frappe.flags.pop(SWITCHING, None)
	mapping_site.forget_fields_sent(doc.name)
	return hooks.note_released(doc.name, "Project")


def switch_project_fields_off(company: str, group: Group) -> bool:
	"""Switch a group of project fields off in the connection of a company, and answer whether it was on. Kimai keeps
	the values it has."""
	fieldname = Group(group).switch
	doc = _permitted(company, "write")
	if not doc.get(fieldname):
		return False
	doc.set(fieldname, 0)
	doc.save()
	return True


@frappe.whitelist()
def sharing(connection: str) -> dict[str, bool]:
	"""Whether another connection leads to the same Kimai; which one is not said. No method of the document: Frappe
	answers one with the document as well (run_doc_method in frappe/handler.py at v16.68.0), and the form would take
	that over what was typed while it asked."""
	return {"shared": bool(site.siblings(_permitted(connection, "read").name))}


def _permitted(name: str | None, right: str):
	if not name or not frappe.db.exists(DOCTYPE, name):
		raise frappe.PermissionError
	doc = frappe.get_doc(DOCTYPE, name)
	doc.check_permission(right)
	return doc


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


def _unrecognised() -> str:
	return _(
		"The project fields in Kimai were switched off, because no mapped customer shows that the Kimai at this address is the same one. Switch them on again to see what changes there."
	)


def _knows_mapped_customers(company: str, client) -> Answer:
	"""Whether a Kimai holds at least one customer this connection has mapped, under its id and the name it had
	then. Every Kimai counts its customers from 1, so an id alone proves nothing. Without a named mapping, or where
	the token may not list customers, there is nothing to compare, which is UNKNOWN: the person's word stands then."""
	mapped = {
		row.kimai_id: row.kimai_name
		for row in frappe.get_all(
			"Kimai Mapping",
			filters={"company": company, "kind": "Customer", "kimai_name": ["is", "set"]},
			fields=["kimai_id", "kimai_name"],
		)
	}
	if not mapped:
		return Answer.UNKNOWN
	try:
		held = client.customers()
	except KimaiError as error:
		if error.code is ErrorCode.PERMISSION_MISSING:
			return Answer.UNKNOWN
		held = _asked(client.customers)
	known = any(mapped.get(customer.id) == customer.name for customer in held)
	return Answer.YES if known else Answer.NO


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
	stempelwerk_release.follow_company(new)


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
