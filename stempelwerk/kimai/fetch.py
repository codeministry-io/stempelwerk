"""The fetch from Kimai as the site runs it: queued from the billing page or by the scheduler, one run at a time,
each run written to the fetch log.

`run` is the fetch itself: it reads the complete open set of Kimai and keeps one draft Timesheet per entry, and it
answers a FetchResult instead of raising, so a run is never lost to an exception. Storing that result and queueing
the run are `enqueue` and `last_run`, which refuse until they are built. Frappe is imported inside each function, as
in stempelwerk.mapping.site, so the pure modules of the package stay importable without a bench.

Transactions: `run` never commits. Both runners of Frappe commit after the method returns and roll back when it
raises (frappe/utils/background_jobs.py:303-304, execute_job, and
frappe/core/doctype/scheduled_job_type/scheduled_job_type.py:156-157, execute, at v16.0.0), and a test keeps its
transaction. Each entry is written inside a savepoint of its own, so one Timesheet ERPNext refuses rolls back
alone and the others stay.
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from stempelwerk.api_contract import FetchQueued

_SAVEPOINT = "stempelwerk_fetch_entry"


def _not_available():
	import frappe
	from frappe import _

	frappe.throw(_("Fetching from Kimai is not available yet."), title=_("Not available yet"))


def enqueue() -> FetchQueued:
	"""Queue one fetch for the current user unless one is queued or running already, and answer whether it was
	queued and the id of its job. When the run ends, its fetch_status answer is published to that user as
	stempelwerk.api_contract.FETCH_EVENT."""
	_not_available()


def last_run() -> dict | None:
	"""The last run of the fetch log with the keys of stempelwerk.api_contract.LAST_RUN_KEYS, or None before the
	first run."""
	_not_available()


def run():
	"""Fetch the open set of Kimai into draft Timesheets and answer the FetchResult of the run; never raises for
	what Kimai, the settings or ERPNext refuse."""
	import frappe
	from frappe import _

	from stempelwerk.kimai import site

	started = datetime.now(UTC)
	settings = frappe.get_single(site.SETTINGS)
	token = settings.get_password("api_token", raise_exception=False)
	try:
		result = _run(settings, token, started)
	except Exception:
		# Something no rule foresaw, such as a lost database connection: what this run wrote is undone, and the
		# run still ends with a result. The traceback goes to the Error Log, which never sees the token.
		frappe.db.rollback()
		frappe.log_error(title="Stempelwerk fetch")
		result = _failed(
			started,
			"unexpected_error",
			_("The fetch stopped at an unexpected error; nothing of it was kept."),
		)
	return result.withholding(token, _("This text was withheld because it contained the API token."))


def _failed(started, code: str, message: str):
	from stempelwerk.kimai.fetch_result import FetchResult

	return FetchResult(started=started, finished=datetime.now(UTC), error_code=code, error_message=message)


def _run(settings, token, started):
	from frappe import _
	from frappe.utils import getdate

	from stempelwerk.kimai import fetch_rules, site
	from stempelwerk.kimai.client import KimaiError
	from stempelwerk.kimai.fetch_result import Counters, FetchResult
	from stempelwerk.kimai.records import parse_page
	from stempelwerk.mapping.rules import MappingError
	from stempelwerk.mapping.site import mapping_table

	refused = fetch_rules.refusal(
		enabled=bool(settings.enabled),
		address=settings.kimai_url,
		token=token,
		start_date=settings.start_date,
		company=settings.company,
		default_item=settings.default_item,
		interval=settings.fetch_interval,
	)
	if refused is fetch_rules.Refusal.DISABLED:
		return _failed(
			started, refused.value, _("Fetching from Kimai is switched off in the Stempelwerk Settings.")
		)
	if refused is not None:
		return _failed(
			started,
			refused.value,
			_(
				"The Stempelwerk Settings are incomplete: fetching needs the Kimai address, the API token, the start date, the company and the default item."
			),
		)
	try:
		table = mapping_table()
	except MappingError:
		return _failed(
			started,
			"mapping_invalid",
			_("A Kimai Mapping record breaks the rules of the mapping; correct it before fetching."),
		)

	start_date = getdate(settings.start_date)
	try:
		client = site.client()
		collected = fetch_rules.collect(
			parse_page(page.entries) for page in client.timesheet_pages(fetch_rules.query(start_date))
		)
		# Only the first page: its total is the count, and reading on would ask for a page per running entry.
		first = next(client.timesheet_pages(fetch_rules.running_query(start_date)), None)
		running = first.total_count if first is not None else 0
	except KimaiError as error:
		# A read that did not get through writes nothing: half a set cannot tell which drafts to remove, and the
		# next run reads the whole set again anyway.
		return _failed(started, error.code.value, site.describe(error))

	tally = dict.fromkeys(
		("created", "updated", "unchanged", "removed", "not_saved", "unmapped"),
		0,
	)
	details = [fetch_rules.unreadable(error) for error in collected.refused]
	writer = _Writer(settings, table, tally, details)
	for entry in collected.entries:
		writer.keep(entry)
	writer.remove_vanished(collected)

	counters = Counters(
		read=len(collected.entries),
		skipped_running=max(running, collected.running),
		refused=len(collected.refused),
		**tally,
	)
	return FetchResult(started=started, finished=datetime.now(UTC), counters=counters, details=details)


class _Writer:
	"""Writes the Timesheets of one run, entry by entry, and counts what it did."""

	def __init__(self, settings, table, tally: dict, details: list):
		import frappe
		from frappe.utils import get_system_timezone, now_datetime

		from stempelwerk.timesheet_fields import KIMAI_ID, STATE

		self.table = table
		self.tally = tally
		self.details = details
		self.settings_company = settings.company
		self.employee_required = bool(settings.require_employee_mapping)
		# Frappe keeps every Datetime as the naive wall-clock time of the site's zone.
		self.zone = ZoneInfo(get_system_timezone())
		self.now = now_datetime()
		self.projects: dict[str, tuple[str | None, str | None]] = {}
		# Every Timesheet that carries a Kimai id, drafts and submitted and cancelled ones alike: the id is unique,
		# so a cancelled Timesheet still holds it.
		self.existing = {
			row[KIMAI_ID]: row
			for row in frappe.get_all(
				"Timesheet", filters={KIMAI_ID: ["is", "set"]}, fields=["name", "docstatus", KIMAI_ID, STATE]
			)
		}

	def _project(self, project: str | None) -> tuple[str | None, str | None]:
		"""The customer and the company of a mapped project, read once per run."""
		if project not in self.projects:
			self.projects[project] = project_values(project)
		return self.projects[project]

	def keep(self, entry):
		from stempelwerk.kimai import fetch_rules
		from stempelwerk.mapping.rules import resolve
		from stempelwerk.timesheet_fields import STATE, State, kimai_id_value

		result = resolve(entry, self.table, employee_required=self.employee_required)
		project_customer, project_company = self._project(result.project)
		row = self.existing.get(kimai_id_value(entry.id))
		try:
			draft = fetch_rules.draft_for(
				entry,
				result,
				zone=self.zone,
				settings_company=self.settings_company,
				project_company=project_company,
				project_customer=project_customer,
				kept_state=row.get(STATE) if row else None,
			)
		except ValueError:
			# References the app could not store with certainty: never written, only reported.
			self._refuse(entry.id, fetch_rules.Problem.ERROR)
			return
		if row and row.docstatus != 0:
			self._report_closed(entry.id, row, draft)
			return
		outcome = self._save(entry.id, row, draft)
		if outcome is not None:
			self.tally[outcome] += 1
			if draft.state is State.UNMAPPED:
				self.tally["unmapped"] += 1

	def _report_closed(self, entry_id: int, row, draft):
		"""A submitted Timesheet is on an invoice and a cancelled one is history: neither is touched (spec
		decision: a change to an entry already on an invoice is reported, not applied)."""
		import frappe

		from stempelwerk.kimai import fetch_rules

		if row.docstatus == 2:
			self._refuse(entry_id, fetch_rules.Problem.CANCELLED)
			return
		if fetch_rules.changed(draft, stored_values(frappe.get_doc("Timesheet", row.name))):
			self._refuse(entry_id, fetch_rules.Problem.BILLED_CHANGED)
		else:
			self.tally["unchanged"] += 1

	def _save(self, entry_id: int, row, draft) -> str | None:
		"""Create or update the draft inside its own savepoint; the counter it adds to, or None when refused."""
		import frappe

		from stempelwerk.kimai import fetch_rules
		from stempelwerk.timesheet_fields import LAST_SEEN

		frappe.db.savepoint(_SAVEPOINT)
		try:
			if row is None:
				doc = frappe.new_doc("Timesheet")
				_fill(doc, draft, self.now)
				doc.insert(ignore_permissions=True)
				outcome = "created"
			else:
				doc = frappe.get_doc("Timesheet", row.name)
				if fetch_rules.changed(draft, stored_values(doc)):
					_fill(doc, draft, self.now)
					doc.save(ignore_permissions=True)
					outcome = "updated"
				else:
					# Only the time the entry was last seen; no validation, no new modified, no version.
					frappe.db.set_value("Timesheet", row.name, LAST_SEEN, self.now, update_modified=False)
					outcome = "unchanged"
		except Exception as error:
			frappe.db.rollback(save_point=_SAVEPOINT)
			# A refused save leaves its messages behind; they may name people and must not reach a response.
			frappe.clear_messages()
			self._refuse(entry_id, _problem(error))
			return None
		frappe.db.release_savepoint(_SAVEPOINT)
		return outcome

	def remove_vanished(self, collected):
		"""Delete the drafts of entries that left Kimai's open set, after a clean read only (spec decision of
		T17: deleted, exported elsewhere or no longer billable)."""
		import frappe

		from stempelwerk.kimai import fetch_rules
		from stempelwerk.timesheet_fields import parse_kimai_id

		drafts = {kimai_id: row for kimai_id, row in self.existing.items() if row.docstatus == 0}
		gone = fetch_rules.vanished(drafts, (entry.id for entry in collected.entries), clean=collected.clean)
		for kimai_id in gone:
			frappe.db.savepoint(_SAVEPOINT)
			try:
				frappe.delete_doc("Timesheet", drafts[kimai_id].name, ignore_permissions=True)
			except Exception:
				frappe.db.rollback(save_point=_SAVEPOINT)
				frappe.clear_messages()
				self._refuse(parse_kimai_id(kimai_id), fetch_rules.Problem.NOT_REMOVED)
				continue
			frappe.db.release_savepoint(_SAVEPOINT)
			self.tally["removed"] += 1

	def _refuse(self, entry_id: int, problem):
		from stempelwerk.kimai import fetch_rules

		self.tally["not_saved"] += 1
		self.details.append(fetch_rules.not_saved(entry_id, problem))


def _problem(error: Exception):
	"""The stable code of what ERPNext refused; its message is never kept, as it may name a person."""
	import frappe
	from erpnext.projects.doctype.timesheet.timesheet import OverlapError

	from stempelwerk.kimai.fetch_rules import Problem

	if isinstance(error, OverlapError):
		return Problem.OVERLAP
	if isinstance(error, frappe.LinkValidationError):
		return Problem.MISSING_LINK
	if isinstance(error, frappe.MandatoryError):
		return Problem.MANDATORY
	if isinstance(error, frappe.ValidationError):
		return Problem.VALIDATION
	return Problem.ERROR


def stored_values(doc) -> dict:
	"""The compared values of a stored Timesheet, keyed as fetch_rules.COMPARED names them."""
	from frappe.utils import get_datetime

	from stempelwerk.timesheet_fields import MISSING_PART, REFERENCES, STATE

	row = doc.time_logs[0] if len(doc.time_logs) == 1 else None
	if row is None:
		# Not the one row the app writes: whatever the values, the draft is rewritten.
		return {}
	return {
		"employee": doc.employee,
		"customer": doc.customer,
		"company": doc.company,
		"state": doc.get(STATE),
		"missing_part": doc.get(MISSING_PART),
		"references": doc.get(REFERENCES),
		"from_time": get_datetime(row.from_time) if row.from_time else None,
		"activity_type": row.activity_type,
		"project": row.project,
		"description": row.description,
		"is_billable": row.is_billable,
	}


def project_values(project: str | None) -> tuple[str | None, str | None]:
	"""The customer and the company of a mapped project, (None, None) without one or when it is gone."""
	import frappe

	if not project:
		return None, None
	values = frappe.db.get_value("Project", project, ["customer", "company"])
	return tuple(values) if values else (None, None)


def _fill(doc, draft, now):
	"""Write the draft into the Timesheet and its one row. The exclusion reason is never written here: it is a
	person's."""
	from stempelwerk.timesheet_fields import KIMAI_ID, LAST_SEEN, REFERENCES

	doc.update({KIMAI_ID: draft.kimai_id, REFERENCES: draft.references, LAST_SEEN: now})
	values = {
		"from_time": draft.from_time,
		"to_time": draft.to_time,
		"hours": draft.hours,
		"billing_hours": draft.hours,
		"description": draft.description,
		"is_billable": draft.is_billable,
	}
	if len(doc.time_logs) == 1:
		doc.time_logs[0].update(values)
	else:
		doc.set("time_logs", [values])
	write_resolution(doc, draft)


def write_resolution(doc, resolution) -> None:
	"""Write what the mapping decides onto a Timesheet with exactly one row: the fetch passes its Draft, a saved
	mapping row a fetch_rules.Resolution, which share these names, so both put a resolution on a Timesheet the same
	way. Only the app's fields; the exclusion reason is a person's and stays. The rates are cleared so that ERPNext
	fills them anew from Activity Cost or Activity Type (timesheet_detail.py:74-89, update_cost, keeps a rate that
	is already set), as the spec decides; a new activity type or employee therefore brings its own rate."""
	from stempelwerk.timesheet_fields import MISSING_PART, STATE

	doc.update(
		{
			"employee": resolution.employee,
			"customer": resolution.customer,
			"company": resolution.company,
			STATE: resolution.state.value,
			MISSING_PART: resolution.missing_part,
		}
	)
	doc.time_logs[0].update(
		{
			"activity_type": resolution.activity_type,
			"project": resolution.project,
			"billing_rate": 0,
			"costing_rate": 0,
		}
	)
