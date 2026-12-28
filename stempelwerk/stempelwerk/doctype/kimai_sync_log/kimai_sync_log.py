"""The log of the master data sync: one record per run that had something to do, written by `store` and never by a
person.

What a run counted and how it ended is decided in stempelwerk.sync.result, without a bench; this module only turns
a Result into a record, keeps the API token out of it and deletes records past the retention period.

Only a System Manager reads the log. It names customers and projects of ERPNext whatever the reader may see of
those, and it holds what Kimai answered to the user of the API token; the sync is the administrator's matter like
the settings that switch it on and the notes it works off (Kimai Sync Item). A System Manager may delete a record,
as with the log of the fetch; no role creates or changes one.

The name of a record is a hash and no number of a series: the log then leaves no counter in the table Series that
the removal of the app would have to find.

The details have a child table of their own, Kimai Sync Log Detail, and do not share the one of the fetch log: a
row there names a time entry of Kimai by its number and gives one of the reasons of a fetch, while a row here names
a record of ERPNext by its kind and name and gives the code of its reason."""

from datetime import datetime
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, get_system_timezone, now_datetime
from frappe.utils.password import get_decrypted_password

from stempelwerk import install
from stempelwerk.keys import KIMAI
from stempelwerk.sync.result import Result, Status

DOCTYPE = install.SYNC_LOG
DETAIL = install.SYNC_LOG_DETAIL

# How long a record of a run is kept: as long as one of the fetch log, for the same reasons
# (kimai_fetch_log.RETENTION_DAYS).
RETENTION_DAYS = 90

# The labels of the status as the form shows them; the stable values stay in stempelwerk.sync.result.
STATUS_LABELS = {Status.SUCCESS: "Success", Status.PARTIAL: "Partial", Status.FAILED: "Failed"}
# Each counter of the result and the field that stores it.
COUNTER_FIELDS = {
	"created": "records_created",
	"updated": "records_updated",
	"hidden": "records_hidden",
	"mapped": "records_mapped",
	"failed": "records_failed",
	"open": "records_open",
}


class KimaiSyncLog(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from stempelwerk.stempelwerk.doctype.kimai_sync_log_detail.kimai_sync_log_detail import (
			KimaiSyncLogDetail,
		)

		company: DF.Link | None
		details: DF.Table[KimaiSyncLogDetail]
		details_omitted: DF.Int
		error_code: DF.Data | None
		error_message: DF.SmallText | None
		finished: DF.Datetime | None
		provider: DF.Data | None
		records_created: DF.Int
		records_failed: DF.Int
		records_hidden: DF.Int
		records_mapped: DF.Int
		records_open: DF.Int
		records_updated: DF.Int
		started: DF.Datetime
		status: DF.Literal["Success", "Partial", "Failed"]
		title: DF.Data | None
	# end: auto-generated types

	def before_insert(self):
		# The permissions keep every role from creating a record, but the Administrator passes every permission
		# check, and so does a call with ignore_permissions. A record that `store` did not write is no log of a run.
		if not self.flags.stored_by_sync:
			frappe.throw(_("Only the master data sync writes a sync log record."), frappe.PermissionError)

	def validate(self):
		# Read-only fields bind the form only; a log that could be edited later would prove nothing.
		if not self.is_new():
			frappe.throw(_("A sync log record cannot be changed."), frappe.PermissionError)


def store(result: Result, company: str) -> str:
	"""Store one run of the connection of a company as a record and return its name, after deleting the records past the retention period.

	The record is written with ignore_permissions, because the run works for whoever saved a record, or for the
	scheduler, and no role may create one. A text that contains the configured API token is replaced before it is
	stored, the name of a record among them: the run passes texts of Kimai through. The token is read here, compared
	in memory and never returned, logged or stored. A result that does not say when its run started and finished is
	refused."""
	if result.started is None or result.finished is None:
		raise ValueError("a run is stored with the time it started and finished")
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
			"status": STATUS_LABELS[result.status],
			**{fieldname: getattr(result, counter) for counter, fieldname in COUNTER_FIELDS.items()},
			"error_code": result.stopped,
			"error_message": result.error_message,
			"details": [
				{"kind": detail.kind, "record": detail.record, "error_code": detail.code, "text": detail.text}
				for detail in result.details
			],
			"details_omitted": result.details_omitted,
		}
	)
	doc.flags.stored_by_sync = True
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


def _system_time(moment: datetime) -> datetime:
	"""Frappe stores a Datetime without a zone, read in the time zone of the system."""
	return moment.astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None)


def _configured_token(company: str) -> str | None:
	return get_decrypted_password(install.CONNECTION, company, "api_token", raise_exception=False)
