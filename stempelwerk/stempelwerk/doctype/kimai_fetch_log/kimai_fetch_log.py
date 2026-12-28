"""The log of the fetch from Kimai: one record per run, written by `store` and never by a person.

What a run counted and how it ended is decided in stempelwerk.kimai.fetch_result, without a bench; this module only
turns a FetchResult into a record, keeps the API token out of it and deletes records past the retention period.

The details of a run are a child table rather than a JSON text: the form shows them as a grid a bookkeeper reads
row by row (entry, reason, text), the report view can filter them, and Frappe validates each column, whereas a JSON
text would show as code in the form and hide its rows from the report."""

from datetime import datetime
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, get_system_timezone, now_datetime
from frappe.utils.password import get_decrypted_password

from stempelwerk import install
from stempelwerk.keys import KIMAI
from stempelwerk.kimai.fetch_result import Counters, FetchResult, Outcome, Reason

DOCTYPE = install.FETCH_LOG
DETAIL = install.FETCH_LOG_DETAIL

# How long a record of a run is kept. Ninety days cover the questions of a quarter; at the shortest interval of
# fifteen minutes that is under nine thousand small records. It stays a constant until a bookkeeper needs another
# period: a setting would be one more thing to explain for a number nobody has asked to change.
RETENTION_DAYS = 90

# The labels of the closed sets as the form shows them; the stable values stay in fetch_result.
OUTCOME_LABELS = {Outcome.SUCCESS: "Success", Outcome.PARTIAL: "Partial", Outcome.FAILED: "Failed"}
REASON_LABELS = {
	Reason.UNREADABLE: "Unreadable",
	Reason.NOT_SAVED: "Not saved",
	Reason.EXPORT: "Export mark",
	Reason.OWN_ONLY: "Own entries only",
	Reason.UNDISTRIBUTED: "Customer in no connection",
}
# Each counter of the result and the field that stores it.
COUNTER_FIELDS = {
	"read": "entries_read",
	"created": "timesheets_created",
	"updated": "timesheets_updated",
	"unchanged": "timesheets_unchanged",
	"removed": "timesheets_removed",
	"skipped_running": "skipped_running",
	"refused": "refused_unreadable",
	"not_saved": "not_saved",
	"unmapped": "unmapped",
	"marked": "entries_marked",
	"export_caught_up": "exports_caught_up",
	"export_pending": "exports_pending",
	"export_changed": "exports_changed",
	"users": "kimai_users",
	"own_only": "own_entries_only",
	"undistributed": "entries_undistributed",
}


class KimaiFetchLog(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from stempelwerk.stempelwerk.doctype.kimai_fetch_log_detail.kimai_fetch_log_detail import (
			KimaiFetchLogDetail,
		)

		company: DF.Link | None
		details: DF.Table[KimaiFetchLogDetail]
		details_omitted: DF.Int
		entries_marked: DF.Int
		entries_read: DF.Int
		error_code: DF.Data | None
		error_message: DF.SmallText | None
		exports_caught_up: DF.Int
		exports_changed: DF.Int
		exports_pending: DF.Int
		finished: DF.Datetime | None
		kimai_users: DF.Int
		not_saved: DF.Int
		outcome: DF.Literal["Success", "Partial", "Failed"]
		own_entries_only: DF.Int
		provider: DF.Data | None
		refused_unreadable: DF.Int
		skipped_running: DF.Int
		started: DF.Datetime
		timesheets_created: DF.Int
		timesheets_removed: DF.Int
		timesheets_unchanged: DF.Int
		timesheets_updated: DF.Int
		title: DF.Data | None
		unmapped: DF.Int
	# end: auto-generated types

	def before_insert(self):
		# The permissions keep every role from creating a record, but the Administrator passes every permission
		# check, and so does a call with ignore_permissions. A record that `store` did not write is no log of a run.
		if not self.flags.stored_by_fetch:
			frappe.throw(_("Only the fetch from Kimai writes a fetch log record."), frappe.PermissionError)

	def validate(self):
		# Read-only fields bind the form only; a log that could be edited later would prove nothing.
		if not self.is_new():
			frappe.throw(_("A fetch log record cannot be changed."), frappe.PermissionError)


def store(result: FetchResult, company: str) -> str:
	"""Store one run of the connection of a company as a record and return its name, after deleting the records past the retention period.

	The record is written with ignore_permissions, because the fetch runs as a scheduled job and no role may create
	one. A text that contains the configured API token is replaced before it is stored: the fetch passes texts of
	Kimai and ERPNext through, and an echoed header must not end up in a record every Accounts User can read. The
	token is read here, compared in memory and never returned, logged or stored."""
	result = result.withholding(
		_configured_token(company), _("Withheld, because the text contained the API token.")
	)
	delete_expired()
	doc = frappe.get_doc(
		{
			"doctype": DOCTYPE,
			"company": company,
			"provider": KIMAI,
			"title": _system_time(result.started).strftime("%Y-%m-%d %H:%M:%S"),
			"started": _system_time(result.started),
			"finished": _system_time(result.finished),
			"outcome": OUTCOME_LABELS[result.outcome],
			**_counter_values(result.counters),
			"error_code": result.error_code,
			"error_message": result.error_message,
			"details": [
				{"entry_id": detail.entry_id, "reason": REASON_LABELS[detail.reason], "text": detail.text}
				for detail in result.details
			],
			"details_omitted": result.details_omitted,
		}
	)
	doc.flags.stored_by_fetch = True
	doc.insert(ignore_permissions=True)
	return doc.name


def delete_expired(now: datetime | None = None) -> int:
	"""Delete the records of runs that started more than RETENTION_DAYS ago, with their details, and return how
	many. frappe.db.delete leaves no Deleted Document behind, so the log does not grow there instead."""
	cutoff = add_days(now or now_datetime(), -RETENTION_DAYS)
	names = frappe.get_all(DOCTYPE, filters={"started": ["<", cutoff]}, pluck="name")
	if names:
		frappe.db.delete(DETAIL, {"parenttype": DOCTYPE, "parent": ["in", names]})
		frappe.db.delete(DOCTYPE, {"name": ["in", names]})
	return len(names)


def _counter_values(counters: Counters) -> dict[str, int]:
	return {fieldname: getattr(counters, counter) for counter, fieldname in COUNTER_FIELDS.items()}


def _system_time(moment: datetime) -> datetime:
	"""Frappe stores a Datetime without a zone, read in the time zone of the system."""
	return moment.astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None)


def _configured_token(company: str) -> str | None:
	return get_decrypted_password(install.CONNECTION, company, "api_token", raise_exception=False)
