"""One row of the mapping: which ERPNext document a customer, project, activity or user of Kimai stands for.

Every decision that needs no site lives in stempelwerk.mapping.rules; this controller only feeds it the values of
the record and checks what only the site can tell, whether the target exists and may still be used. Once a row is
saved with a new target or deleted, it applies the change to the open drafts (stempelwerk.mapping.site), so a row
edited in the desk acts as one saved from the page."""

import frappe
from frappe import _
from frappe.model.document import Document

from stempelwerk import company_restriction, keys
from stempelwerk.kimai import site as kimai_site
from stempelwerk.kimai.client import KimaiError
from stempelwerk.mapping import rules, site
from stempelwerk.sync import run


class KimaiMapping(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		company: DF.Link
		hidden_in_kimai: DF.Check
		kimai_id: DF.Int
		kimai_name: DF.Data | None
		kind: DF.Literal["Customer", "Project", "Activity", "User"]
		mapping_key: DF.Data | None
		provider: DF.Data | None
		sent_fields_fingerprint: DF.Data | None
		sent_fingerprint: DF.Data | None
		target: DF.DynamicLink
		target_doctype: DF.Link | None
	# end: auto-generated types

	def autoname(self):
		# Runs before validate; what cannot be a name yet is refused there with its reason.
		try:
			kimai_id = rules.read_kimai_id(self.kimai_id)
			self.name = rules.document_name(self._connection_id(), self.kind, kimai_id)
		except rules.MappingError:
			self.name = frappe.generate_hash(length=10)

	def _connection_id(self) -> str:
		return kimai_site.connection(self.company).connection_id

	def check_if_latest(self):
		# On insert and save this is the step after Frappe checked the right to the row, and the one that locks a saved
		# row (load_doc_before_save, frappe/model/document.py at v16.68.0). Kimai is asked before that, so that a slow
		# one holds up nobody else.
		self.check_customer_in_kimai()
		super().check_if_latest()

	def _validate_links(self):
		# Frappe checks the links on insert and save before any hook of the controller runs, and the Dynamic Link
		# is checked against the DocType in target_doctype; it must be the one of the kind by then, never a value
		# from the request (frappe/model/document.py, insert and _save, at v16.61.0).
		self.set_target_doctype()
		super()._validate_links()

	def validate(self):
		self.keep_what_the_sync_wrote()
		self.check_kind_and_kimai_id_unchanged()
		self.set_target_doctype()
		try:
			self.kimai_id = rules.read_kimai_id(self.kimai_id)
		except rules.MappingError:
			frappe.throw(
				_("Kimai ID must be a positive whole number without leading zeros."), frappe.ValidationError
			)
		if not (self.target or "").strip():
			frappe.throw(_("Choose the record in ERPNext this row points at."), frappe.MandatoryError)
		# Kind, Kimai ID and target are checked by now; the row of the pure table holds them to the same rules
		# the fetch applies when it reads the table.
		row = rules.MappingRow(self.kind, self.kimai_id, self.target)
		connection_id = self._connection_id()
		self.provider = keys.KIMAI
		self.mapping_key = keys.mapping_key(connection_id, row.kind.value, row.kimai_id)
		name = rules.document_name(connection_id, row.kind, row.kimai_id)
		if self.is_new() and self.name != name:
			# The name is the primary key that keeps one row per Kimai thing; a row named otherwise, by an import
			# or a posted name, would slip past it.
			frappe.throw(
				_("This row must be named {0}, after its connection, kind and Kimai ID.").format(
					frappe.bold(name)
				),
				frappe.ValidationError,
			)
		self.check_unique()
		self.check_target()

	def on_update(self):
		# Frappe runs on_update after an insert as well as after every save (run_post_save_methods, called by
		# insert and _save), and has_value_changed is True for a row without a version before it
		# (frappe/model/document.py at v16.61.0). A save that leaves the target as it was changes no draft.
		if self.has_value_changed("target"):
			self.flags[site.APPLIED_FLAG] = site.apply_mapping(self.company, self.kind, self.kimai_id)

	def after_delete(self):
		# Not on_trash: frappe.delete_doc runs on_trash while the row is still in the table and after_delete once it
		# is gone (frappe/model/delete_doc.py:178 and 197-198 at v16.61.0), and the drafts must be resolved against
		# the table without it.
		site.apply_mapping(self.company, self.kind, self.kimai_id)

	def keep_what_the_sync_wrote(self):
		"""Take "Sent Fingerprint", "Sent Fields Fingerprint" and "Hidden in Kimai" back to what the row holds in the
		database, whatever the document names; empty and untick them for a new row, and empty the fingerprints of a
		row whose target changes.

		All three are the master data sync's own knowledge of Kimai, and the sync reads the fingerprint as "the sync sent
		this record" (stempelwerk.sync.hooks.synced). The fields are read only, but that is a property of the form
		alone: Frappe stores the value of a read only field that an insert or a save over the API names
		(Document._validate and validate_set_only_once, frappe/model/document.py:1066 and 1141 at v16.61.0, look at
		no `read_only`). The sync never writes them through this controller: it sets them past it
		(stempelwerk.mapping.site.note_sent and note_fields_sent, `frappe.db.set_value`), so no save has a reason to change them, and
		none is let through.

		The fingerprint was said about the record the row pointed at. A person who points the row at another record
		makes a row by hand: the sync never sent that record, and with the fingerprint kept it would count as sent,
		so that a run would rename the record of Kimai after it and, where only released records go, hide it for a
		release nobody ever gave. Whether Kimai hides the record is said about the record of Kimai, and the kind
		and the Kimai id of a saved row never change (`check_kind_and_kimai_id_unchanged`): it stays, so that a
		customer Kimai hides is still shown before a project goes under it."""
		kept = (
			None
			if self.is_new()
			else frappe.db.get_value(
				self.doctype,
				self.name,
				["target", "sent_fingerprint", "sent_fields_fingerprint", "hidden_in_kimai"],
				as_dict=True,
			)
		)
		if not kept:
			self.sent_fingerprint, self.sent_fields_fingerprint, self.hidden_in_kimai = None, None, 0
			return
		same = kept.target == self.target
		self.sent_fingerprint = kept.sent_fingerprint if same else None
		self.sent_fields_fingerprint = kept.sent_fields_fingerprint if same else None
		self.hidden_in_kimai = kept.hidden_in_kimai

	def set_target_doctype(self):
		try:
			self.target_doctype = rules.target_doctype(self.kind)
		except rules.MappingError:
			frappe.throw(
				_("Kind must be one of Customer, Project, Activity or User."), frappe.ValidationError
			)

	def check_kind_and_kimai_id_unchanged(self):
		"""Frappe refuses a changed set-only-once field only after validate, so a changed kind would first be
		refused for its target; this names the real cause."""
		before = None if self.is_new() else self.get_doc_before_save()
		if not before:
			return
		messages = {
			"company": _(
				"The company cannot be changed once the row is saved. Delete the row and make a new one."
			),
			"kind": _("The kind cannot be changed once the row is saved. Delete the row and make a new one."),
			"kimai_id": _(
				"The Kimai ID cannot be changed once the row is saved. Delete the row and make a new one."
			),
		}
		for fieldname, message in messages.items():
			# str(): the REST API may send the Kimai ID as text, which is the same number.
			if str(self.get(fieldname)) != str(before.get(fieldname)):
				frappe.throw(message, frappe.CannotChangeConstantError)

	def check_unique(self):
		"""The primary key decides a race; this names the cause before it, with the row that is already there."""
		if not self.is_new():
			return
		existing = frappe.db.get_value(
			"Kimai Mapping",
			{"company": self.company, "kind": self.kind, "kimai_id": self.kimai_id},
			["name", "target"],
			as_dict=True,
		)
		if existing:
			frappe.throw(
				_("{0} {1} of Kimai is already mapped to {2} in row {3}. Change that row instead.").format(
					_(self.kind), self.kimai_id, frappe.bold(existing.target), existing.name
				),
				frappe.DuplicateEntryError,
			)

	def check_customer_in_kimai(self):
		"""Refuse a new row, or one with another target, for a Kimai project whose customer belongs to another connection
		to the same Kimai, as the sync puts no project under such a customer. A row does not know the customer of its
		project, so Kimai is asked, and only where a second connection leads there. Without an answer about this very
		project the row is refused. A row that is there stays, and the sync does not ask again (write_synced)."""
		if self.flags.get(site.SYNC_WRITES):
			return
		row = self
		if not self.is_new():
			# What the request names for a saved row besides its target is refused later (check_kind_and_kimai_id_unchanged).
			row = frappe.db.get_value(
				self.doctype, self.name, ["company", "kind", "kimai_id", "target"], as_dict=True
			)
			if not row or row.target == self.target:
				return
		if row.kind != rules.MappingKind.PROJECT or not kimai_site.siblings(row.company):
			return
		try:
			kimai_id = rules.read_kimai_id(row.kimai_id)
		except rules.MappingError:
			return  # validate refuses it with its reason
		# A request for a method of the controller comes here too, with a document of its own making and only the right
		# to read a stored row of its name (run_doc_method, frappe/handler.py:310-332 at v16.68.0).
		self.check_permission("create" if self.is_new() else "write")
		customer = _customer_in_kimai(row.company, kimai_id)
		if customer in run._customers_elsewhere(row.company):
			frappe.throw(
				_(
					"Project {0} of Kimai belongs to a customer of another connection to the same Kimai, so it cannot be mapped in this one."
				).format(kimai_id),
				frappe.ValidationError,
			)

	def check_target(self):
		"""The target exists in the DocType of the kind and is not disabled, so no later fetch books time on a
		record nobody may use any more. Frappe's own link check is skipped with ignore_links, this one is not."""
		# Customer and Activity Type carry the flag. Project and Employee carry a status instead, which this row
		# does not judge: a completed project or a former employee may still have time left to bill.
		meta = frappe.get_meta(self.target_doctype)
		fields = ["name", *(field for field in ("disabled", "company") if meta.has_field(field))]
		values = frappe.db.get_value(self.target_doctype, self.target, fields, as_dict=True)
		if not values:
			frappe.throw(
				_("{0} {1} does not exist.").format(_(self.target_doctype), frappe.bold(self.target)),
				frappe.LinkValidationError,
			)
		# A project and an employee belong to one company; a Timesheet never leaves the one of its connection.
		if self.has_value_changed("target") and rules.of_other_company(self.company, values.get("company")):
			frappe.throw(
				_("{0} {1} belongs to another company than this connection.").format(
					_(self.target_doctype), frappe.bold(self.target)
				),
				frappe.ValidationError,
			)
		if (
			self.has_value_changed("target")
			and self.target_doctype == company_restriction.CUSTOMER
			and company_restriction.is_elsewhere(self.company, self.target)
		):
			frappe.throw(
				_("Customer {0} is restricted to other companies than this connection.").format(
					frappe.bold(self.target)
				),
				frappe.ValidationError,
			)
		if values.get("disabled"):
			frappe.throw(
				_("{0} {1} is disabled. Choose a record that is in use.").format(
					_(self.target_doctype), frappe.bold(self.target)
				),
				frappe.ValidationError,
			)


def _customer_in_kimai(company: str, project: int) -> int:
	"""The Kimai id of the customer a project of Kimai has there, or the refusal of the mapping with its reason. Raised
	outside the except block, so that no traceback carries the KimaiError."""
	try:
		projects = kimai_site.client(company).projects()
	except KimaiError as error:
		reason = kimai_site.describe(error)
	else:
		for held in projects:
			if held.id == project:
				return held.customer
		reason = _("Kimai does not show project {0} to the API token of this connection.").format(project)
	frappe.throw(
		_(
			"Another connection leads to the same Kimai, so a project is mapped only once Kimai has said whose customer it belongs to. {0}"
		).format(reason),
		frappe.ValidationError,
	)
