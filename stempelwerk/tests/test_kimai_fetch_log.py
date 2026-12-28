"""The DocType Kimai Fetch Log on a site: one record per fetch run, stored field by field from a FetchResult, a
failed run with its error but never with the API token, records no person can make or change, and the retention
rule that keeps the log from growing without bound."""

import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import get_datetime, get_system_timezone, now_datetime

from stempelwerk import install
from stempelwerk.kimai.fetch_result import Counters, Detail, FetchResult, Reason
from stempelwerk.stempelwerk.doctype.kimai_fetch_log import kimai_fetch_log as fetch_log
from stempelwerk.tests import site_data

DOCTYPE = install.FETCH_LOG
DETAIL = install.FETCH_LOG_DETAIL
RIGHTS = ("read", "write", "create", "delete", "submit", "cancel", "amend")
PERMISSIONS = {
	"System Manager": {"read", "delete"},
	"Accounts Manager": {"read", "delete"},
	"Accounts User": {"read"},
}
READER = "kimai-fetch-log-reader@example.com"
# Invented, never the token of a real Kimai.
TOKEN = "invented-kimai-token-0817"
STARTED = datetime(2026, 11, 30, 8, 0, tzinfo=UTC)
COUNTERS = Counters(
	read=12,
	created=5,
	updated=2,
	unchanged=1,
	removed=1,
	skipped_running=1,
	refused=1,
	not_saved=1,
	unmapped=3,
	marked=6,
	export_caught_up=4,
	export_pending=2,
	export_changed=7,
	users=3,
)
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
	"undistributed": "entries_undistributed",
	"own_only": "own_entries_only",
}


def system_time(moment: datetime) -> datetime:
	return moment.astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None)


def run(started: datetime = STARTED, **values) -> FetchResult:
	return FetchResult(**{"started": started, "finished": started + timedelta(seconds=37), **values})


class KimaiFetchLogTest(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.company = site_data.company()
		site_data.connection(self.company)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		super().tearDown()

	def stored(self, result: FetchResult):
		return frappe.get_doc(DOCTYPE, fetch_log.store(result, self.company))

	def reader(self, *roles: str) -> str:
		if not frappe.db.exists("User", READER):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": READER,
					"first_name": "Fetch Log Reader",
					"send_welcome_email": 0,
				}
			).insert(ignore_permissions=True)
		user = frappe.get_doc("User", READER)
		user.set("roles", [])
		user.add_roles(*roles)
		return READER

	def set_token(self, token: str | None):
		site_data.connection(self.company, api_token=token)

	def test_the_doctype_belongs_to_the_module_is_named_by_a_series_and_sorted_newest_first(self):
		meta = frappe.get_meta(DOCTYPE)
		self.assertEqual((meta.module, meta.istable, meta.issingle), (install.MODULE, 0, 0))
		self.assertTrue(meta.autoname.startswith(install.FETCH_LOG_SERIES))
		self.assertEqual((meta.sort_field, meta.sort_order), ("started", "DESC"))
		self.assertEqual(frappe.get_meta(DETAIL).istable, 1)

	def test_a_result_is_stored_field_by_field(self):
		details = (
			Detail(41, Reason.UNREADABLE, "begin is missing"),
			Detail(42, Reason.NOT_SAVED, "Timesheet refused by ERPNext"),
		)
		doc = self.stored(run(counters=COUNTERS, details=details, details_omitted=2))

		self.assertTrue(doc.name.startswith(install.FETCH_LOG_SERIES))
		self.assertEqual(get_datetime(doc.started), system_time(STARTED))
		self.assertEqual(get_datetime(doc.finished), system_time(STARTED + timedelta(seconds=37)))
		self.assertEqual(doc.outcome, "Partial")
		for counter, fieldname in COUNTER_FIELDS.items():
			with self.subTest(counter=counter):
				self.assertEqual(doc.get(fieldname), getattr(COUNTERS, counter))
		self.assertEqual(
			[(row.entry_id, row.reason, row.text) for row in doc.details],
			[(41, "Unreadable", "begin is missing"), (42, "Not saved", "Timesheet refused by ERPNext")],
		)
		self.assertEqual(doc.details_omitted, 2)
		self.assertFalse(doc.error_code)
		self.assertFalse(doc.error_message)

	def test_every_counter_of_the_result_has_its_field(self):
		self.assertEqual(fetch_log.COUNTER_FIELDS, COUNTER_FIELDS)
		meta = frappe.get_meta(DOCTYPE)
		for fieldname in COUNTER_FIELDS.values():
			with self.subTest(fieldname=fieldname):
				self.assertEqual(meta.get_field(fieldname).fieldtype, "Int")
		changed = meta.get_field("exports_changed")
		self.assertEqual((changed.read_only, changed.non_negative, changed.hidden), (1, 1, 0))
		self.assertTrue(changed.label and changed.description)

	def test_a_successful_run_reads_back_as_success(self):
		self.assertEqual(self.stored(run(counters=Counters(read=3, created=3))).outcome, "Success")

	def test_a_failed_run_keeps_its_error(self):
		doc = self.stored(
			run(
				counters=Counters(read=0), error_code="timeout", error_message="Kimai did not answer in time."
			)
		)
		self.assertEqual(
			(doc.outcome, doc.error_code, doc.error_message),
			("Failed", "timeout", "Kimai did not answer in time."),
		)

	def test_a_text_with_the_configured_token_is_withheld_and_never_stored(self):
		self.set_token(TOKEN)
		doc = self.stored(
			run(
				counters=Counters(read=1, refused=1),
				error_code="server_error",
				error_message=f"Kimai refused Bearer {TOKEN}",
				details=[Detail(7, Reason.UNREADABLE, f"header {TOKEN} was echoed")],
			)
		)
		self.assertNotIn(TOKEN, json.dumps(doc.as_dict(), default=str))
		self.assertEqual(doc.error_code, "server_error")
		self.assertTrue(doc.error_message)
		self.assertTrue(doc.details[0].text)

	def test_without_a_configured_token_the_texts_are_stored_as_given(self):
		self.set_token(None)
		doc = self.stored(run(counters=Counters(refused=1), details=[Detail(8, Reason.UNREADABLE, "no end")]))
		self.assertEqual(doc.details[0].text, "no end")

	def test_the_roles_may_read_and_delete_but_never_create_or_change(self):
		meta = frappe.get_meta(DOCTYPE)
		self.assertEqual(meta.in_create, 1)
		granted = {
			perm.role: {right for right in RIGHTS if perm.get(right)}
			for perm in meta.permissions
			if perm.permlevel == 0
		}
		self.assertEqual(granted, PERMISSIONS)
		for role, rights in PERMISSIONS.items():
			user = self.reader(role)
			for right in ("create", "write", "delete", "read"):
				with self.subTest(role=role, right=right):
					self.assertEqual(bool(frappe.has_permission(DOCTYPE, right, user=user)), right in rights)

	def test_every_field_is_read_only_in_the_form(self):
		for doctype in (DOCTYPE, DETAIL):
			for field in frappe.get_meta(doctype).fields:
				if field.fieldtype in ("Section Break", "Column Break", "Tab Break"):
					continue
				with self.subTest(doctype=doctype, field=field.fieldname):
					self.assertEqual(field.read_only, 1)

	def test_a_desk_user_cannot_create_a_record(self):
		frappe.set_user(self.reader("Accounts Manager"))
		doc = frappe.get_doc({"doctype": DOCTYPE, "started": "2026-11-30 09:00:00", "outcome": "Success"})
		with self.assertRaises(frappe.PermissionError):
			doc.insert()

	def test_a_desk_user_cannot_change_a_record(self):
		name = fetch_log.store(run(counters=Counters(read=2, created=2)), self.company)
		frappe.set_user(self.reader("Accounts Manager"))
		doc = frappe.get_doc(DOCTYPE, name)
		doc.entries_read = 99
		with self.assertRaises(frappe.PermissionError):
			doc.save()

	def test_even_past_the_permissions_a_stored_record_is_never_changed(self):
		doc = self.stored(run(counters=Counters(read=2, created=2)))
		doc.entries_read = 99
		with self.assertRaises(frappe.PermissionError):
			doc.save(ignore_permissions=True)

	def test_a_record_is_made_only_by_the_store_function(self):
		doc = frappe.get_doc({"doctype": DOCTYPE, "started": "2026-11-30 09:00:00", "outcome": "Success"})
		with self.assertRaises(frappe.PermissionError):
			doc.insert(ignore_permissions=True)

	def test_retention_deletes_old_records_and_their_details_only(self):
		now = now_datetime().astimezone(ZoneInfo(get_system_timezone()))
		# Every store first deletes what is past the retention, so the old record is stored last of the two: stored
		# first, the store of the younger one would already delete it, before the newest run is the one to do so.
		kept = fetch_log.store(run(now - timedelta(days=fetch_log.RETENTION_DAYS - 1)), self.company)
		old = fetch_log.store(
			run(
				now - timedelta(days=fetch_log.RETENTION_DAYS + 3),
				counters=Counters(refused=1),
				details=[Detail(3, Reason.UNREADABLE, "no begin")],
			),
			self.company,
		)
		self.assertTrue(frappe.db.exists(DOCTYPE, old))
		self.assertTrue(frappe.db.exists(DETAIL, {"parent": old}))
		self.assertTrue(frappe.db.exists(DOCTYPE, kept))

		newest = fetch_log.store(run(now - timedelta(minutes=5)), self.company)

		self.assertFalse(frappe.db.exists(DOCTYPE, old))
		self.assertFalse(frappe.db.exists(DETAIL, {"parent": old}))
		self.assertTrue(frappe.db.exists(DOCTYPE, kept))
		self.assertTrue(frappe.db.exists(DOCTYPE, newest))
		# The rule deletes without leaving a copy behind, so the log does not move into Deleted Document.
		self.assertFalse(frappe.db.exists("Deleted Document", {"deleted_name": old}))

	def test_removal_takes_the_copies_of_deleted_records_and_the_series(self):
		name = fetch_log.store(run(counters=Counters(read=1, created=1)), self.company)
		frappe.delete_doc(DOCTYPE, name, ignore_permissions=True)
		self.assertTrue(frappe.db.exists("Deleted Document", {"deleted_doctype": DOCTYPE}))

		install.remove_fetch_log_traces()

		self.assertFalse(frappe.db.exists("Deleted Document", {"deleted_doctype": DOCTYPE}))
		series = frappe.qb.DocType("Series")
		left = (
			frappe.qb.from_(series)
			.select(series.name)
			.where(series.name.like(f"{install.FETCH_LOG_SERIES}%"))
			.run(pluck=True)
		)
		self.assertEqual(left, [])
