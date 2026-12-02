"""The record of one billing run: its options, its state and what it did for each customer.

Every decision that needs no site lives in stempelwerk.billing.run_rules; this controller feeds it the values of the
record. Nobody writes a run in the desk: the roles may read it, and a manager may delete it. The functions at the
end of this module are the only way the batch and its undo write a run, each with ignore_permissions, each refusing
what the rules refuse.

A row names the Sales Invoice draft the run created, and a bookkeeper may delete that draft at any time. Frappe
would refuse the deletion while a Link points at the draft, unless the linking DocType is listed under the hook
`ignore_links_on_delete` (get_linked_docs in frappe/model/delete_doc.py at v16.61.0), which hooks.py does for this
DocType and its rows. The row then keeps the name of the deleted draft as the record of what the run created, so
the run skips Frappe's link check once a row is recorded: the invoice was checked when it was recorded, and a
later save must not fail because a person deleted it since."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, now_datetime

from stempelwerk.billing import run_rules
from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import Period
from stempelwerk.billing.rounding import RoundingRule
from stempelwerk.billing.run_rules import CustomerOutcome, RunError, RunState, UndoDecision

DOCTYPE = "Billing Run"
# What a run is created with and keeps for good: the result list and the undo refer to exactly these options.
IMMUTABLE = (
	"from_date",
	"to_date",
	"rounding",
	"grouping",
	"company",
	"currency",
	"started_by",
	"started_on",
)


class BillingRun(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from stempelwerk.stempelwerk.doctype.billing_run_customer.billing_run_customer import (
			BillingRunCustomer,
		)

		company: DF.Link
		currency: DF.Link | None
		customers: DF.Table[BillingRunCustomer]
		customers_count: DF.Int
		drafts_count: DF.Int
		entries_count: DF.Int
		failed_count: DF.Int
		finished_on: DF.Datetime | None
		from_date: DF.Date
		grouping: DF.Literal["project", "activity", "project_activity", "entry"]
		rounding: DF.Literal["none", "6", "15"]
		skipped_count: DF.Int
		started_by: DF.Link | None
		started_on: DF.Datetime | None
		state: DF.Literal["Queued", "Running", "Finished", "Finished with errors", "Undone"]
		to_date: DF.Date
		total_amount: DF.Currency
		total_hours: DF.Float
	# end: auto-generated types

	def validate(self):
		before = None if self.is_new() else self.get_doc_before_save()
		self.check_options()
		self.check_unchanged(before)
		self.check_state(before)
		self.set_totals()

	def check_options(self):
		try:
			Period(getdate(self.from_date), getdate(self.to_date))
		except TypeError, ValueError:
			frappe.throw(
				_("The period of a billing run must end on or after its first day."), frappe.ValidationError
			)
		if self.rounding not in tuple(RoundingRule):
			frappe.throw(
				_("The rounding rule {0} is not one the billing page offers.").format(
					frappe.bold(self.rounding)
				),
				frappe.ValidationError,
			)
		if self.grouping not in tuple(Grouping):
			frappe.throw(
				_("The grouping {0} is not one the billing page offers.").format(frappe.bold(self.grouping)),
				frappe.ValidationError,
			)

	def check_unchanged(self, before):
		"""Frappe refuses a changed set-only-once field only after validate; this names the cause first, and holds
		the fields that are not marked so as well."""
		if not before:
			return
		for fieldname in IMMUTABLE:
			if str(self.get(fieldname) or "") != str(before.get(fieldname) or ""):
				# The label is a text of the DocType, which has its own row in the translation file.
				label = self.meta.get_label(fieldname)
				frappe.throw(
					_("The {0} of a billing run cannot be changed once it is created.").format(_(label)),
					frappe.CannotChangeConstantError,
				)

	def check_state(self, before):
		if not before:
			if self.state != RunState.QUEUED:
				frappe.throw(_("A billing run starts queued."), frappe.ValidationError)
		elif self.state != before.state:
			try:
				run_rules.move(before.state, self.state)
			except RunError:
				frappe.throw(
					_("A billing run cannot move from {0} to {1}.").format(_(before.state), _(self.state)),
					frappe.ValidationError,
				)
		if self.state == RunState.FINISHED and run_rules.finished_state(self.outcomes()) != RunState.FINISHED:
			frappe.throw(
				_("A billing run with a failed customer finishes with errors."), frappe.ValidationError
			)

	def outcomes(self) -> list[CustomerOutcome]:
		"""The rows as outcomes of the pure rules, each checked by them, and every customer once."""
		outcomes = []
		seen = set()
		for row in self.customers:
			if row.customer in seen:
				frappe.throw(
					_("Customer {0} appears twice in the billing run.").format(frappe.bold(row.customer)),
					frappe.ValidationError,
				)
			seen.add(row.customer)
			try:
				outcomes.append(_outcome_of(row))
			except RunError as error:
				frappe.throw(
					_("The result for customer {0} is not valid: {1}").format(
						frappe.bold(row.customer), str(error)
					),
					frappe.ValidationError,
				)
		return outcomes

	def set_totals(self):
		"""The totals always follow from the rows, so the list view can never show other numbers than the rows."""
		totals = run_rules.totals(self.outcomes())
		self.customers_count = totals.customers
		self.drafts_count = totals.drafts
		self.skipped_count = totals.skipped
		self.failed_count = totals.failed
		self.total_amount = float(totals.amount)
		self.total_hours = float(totals.hours)
		self.entries_count = totals.entries


def _outcome_of(row) -> CustomerOutcome:
	return CustomerOutcome(
		row.customer,
		row.outcome,
		invoice=row.invoice or "",
		reason_code=row.reason_code or "",
		reason_text=row.reason_text or "",
		amount=row.amount or 0,
		hours=row.hours or 0,
		entries=row.entries or 0,
	)


def _row_of(outcome: CustomerOutcome) -> dict:
	return {
		"customer": outcome.customer,
		"outcome": outcome.outcome.value,
		"invoice": outcome.invoice or None,
		"reason_code": outcome.reason_code or None,
		"reason_text": outcome.reason_text or None,
		"amount": float(outcome.amount),
		"hours": float(outcome.hours),
		"entries": outcome.entries,
	}


def _locked(name: str) -> BillingRun:
	# The batch writes one row per customer while the undo or a retry may start; the row lock keeps two writers
	# from saving over each other.
	return frappe.get_doc(DOCTYPE, name, for_update=True)


def _save(run: BillingRun):
	# The desk user who started the batch has no write permission on a run, by design.
	run.flags.ignore_permissions = True
	# See the module docstring: a recorded draft may since have been deleted by a person.
	run.flags.ignore_links = True
	run.save()


def create_run(*, period: Period, rounding: RoundingRule, grouping: Grouping, company: str) -> str:
	"""Create a queued run with its options, started by the session user now, and return its name."""
	run = frappe.get_doc(
		{
			"doctype": DOCTYPE,
			"from_date": period.first,
			"to_date": period.last,
			"rounding": RoundingRule(rounding).value,
			"grouping": Grouping(grouping).value,
			"company": company,
			"currency": frappe.get_cached_value("Company", company, "default_currency"),
			"state": RunState.QUEUED.value,
			"started_by": frappe.session.user,
			"started_on": now_datetime(),
		}
	)
	run.insert(ignore_permissions=True)
	return run.name


def record_outcome(name: str, outcome: CustomerOutcome):
	"""Record what the run did for one customer: a new row, or the row of a failed customer replaced on retry.
	Only a running run takes outcomes, and only for an invoice that exists now and a customer that exists now or
	already has a row in this run: a customer deleted since the run failed for it is recorded as having nothing
	open on a retry, so that the rest of the run can still be retried."""
	run = _locked(name)
	if run.state != RunState.RUNNING:
		frappe.throw(_("A billing run records results only while it is running."), frappe.ValidationError)
	recorded = {row.customer for row in run.customers}
	if outcome.customer not in recorded and not frappe.db.exists("Customer", outcome.customer):
		frappe.throw(
			_("{0} {1} does not exist.").format(_("Customer"), frappe.bold(outcome.customer)),
			frappe.LinkValidationError,
		)
	if outcome.invoice and not frappe.db.exists("Sales Invoice", outcome.invoice):
		frappe.throw(
			_("{0} {1} does not exist.").format(_("Sales Invoice"), frappe.bold(outcome.invoice)),
			frappe.LinkValidationError,
		)
	try:
		rows = run_rules.record(run.outcomes(), outcome)
	except RunError:
		frappe.throw(
			_("The billing run has already recorded a result for customer {0}.").format(
				frappe.bold(outcome.customer)
			),
			frappe.ValidationError,
		)
	run.set("customers", [_row_of(row) for row in rows])
	_save(run)


def move_state(name: str, target: RunState):
	"""Move a run to `target` when the rules allow it. Finishing stamps the time; a retry clears it again."""
	run = _locked(name)
	try:
		target = run_rules.move(run.state, target)
	except RunError:
		frappe.throw(
			_("A billing run cannot move from {0} to {1}.").format(_(run.state), _(target)),
			frappe.ValidationError,
		)
	run.state = target.value
	if target in (RunState.FINISHED, RunState.FINISHED_WITH_ERRORS):
		run.finished_on = now_datetime()
	elif target is RunState.RUNNING:
		run.finished_on = None
	_save(run)


def finish_run(name: str) -> RunState:
	"""Finish a running run in the state its rows call for, with errors as soon as one customer failed."""
	run = frappe.get_doc(DOCTYPE, name)
	target = run_rules.finished_state(run.outcomes())
	move_state(name, target)
	return target


def undo_decision(name: str) -> UndoDecision:
	"""Whether the run may be undone, from the document status each of its invoices has on the site right now; an
	invoice that is no longer there counts as a draft a person deleted."""
	run = frappe.get_doc(DOCTYPE, name)
	outcomes = run.outcomes()
	invoices = [outcome.invoice for outcome in outcomes if outcome.invoice]
	found = {}
	if invoices:
		found = dict(
			frappe.get_all(
				"Sales Invoice",
				filters={"name": ["in", invoices]},
				fields=["name", "docstatus"],
				as_list=True,
			)
		)
	return run_rules.may_undo(run.state, outcomes, {invoice: found.get(invoice) for invoice in invoices})
