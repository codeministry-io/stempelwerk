"""The log of the master data sync: one record per run that had something to do, with the time of the run, how
many records it created, changed, hid, mapped and failed for, and for each failed record the reason.

The run under its lock writes the record (stempelwerk.sync.run.run_locked); nobody else can make or change one, only
a System Manager reads it, and no text of it holds the API token. A run the queue stops for its time writes a failed
record and frees its lock. All data is invented."""

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import get_datetime, get_system_timezone, now_datetime
from frappe.utils.background_jobs import JobTimeoutException

from stempelwerk import install
from stempelwerk.kimai import fetch
from stempelwerk.mapping import site as mapping_site
from stempelwerk.stempelwerk.doctype.kimai_sync_log import kimai_sync_log as sync_log
from stempelwerk.sync import run
from stempelwerk.sync.result import ADOPTED, CREATED, FAILED, HIDDEN, MAX_DETAILS, UPDATED, Outcome, Result
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import TOKEN
from stempelwerk.tests.test_sync_activity import SyncActivityCase
from stempelwerk.tests.test_sync_customer import ERROR_LOG, SyncCustomerCase
from stempelwerk.tests.test_sync_switch import ACTIVITY_TYPES, ALL, CUSTOMERS

DOCTYPE = "Kimai Sync Log"
DETAIL = "Kimai Sync Log Detail"
COUNTERS = ("records_created", "records_updated", "records_hidden", "records_mapped", "records_failed")
RIGHTS = ("read", "write", "create", "delete", "submit", "cancel", "amend")
PERMISSIONS = {"System Manager": {"read", "delete"}}
READER = "kimai-sync-log-reader@example.com"
STARTED = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)


def system_time(moment: datetime) -> datetime:
	return moment.astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None)


def result(started: datetime = STARTED, **values) -> Result:
	return Result(**{"started": started, "finished": started + timedelta(seconds=4), **values})


def reader(*roles: str) -> str:
	if not frappe.db.exists("User", READER):
		frappe.get_doc(
			{"doctype": "User", "email": READER, "first_name": "Sync Log Reader", "send_welcome_email": 0}
		).insert(ignore_permissions=True)
	user = frappe.get_doc("User", READER)
	user.set("roles", [])
	user.add_roles(*roles)
	return READER


class SyncLogCase(SyncCustomerCase):
	def setUp(self):
		super().setUp()
		frappe.db.delete(DOCTYPE)
		frappe.db.delete(DETAIL)

	def logs(self) -> list:
		return [
			frappe.get_doc(DOCTYPE, name)
			for name in frappe.get_all(DOCTYPE, pluck="name", order_by="creation asc")
		]

	def log(self):
		(doc,) = self.logs()
		return doc

	def counters(self, doc) -> tuple[int, ...]:
		return tuple(doc.get(fieldname) for fieldname in COUNTERS)

	def details(self, doc) -> list[tuple[str, str, str]]:
		return [(row.kind, row.record, row.error_code) for row in doc.details]


class SyncLogWrittenTest(SyncLogCase):
	def test_a_run_leaves_one_record_with_its_time_its_counters_and_the_reason_of_each_failed_record(self):
		existing = self.kimai.add_customer("Invented Logged Known Customer Ltd")
		self.kimai.add_customer("Invented Logged Twin Customer Ltd")
		self.kimai.add_customer("Invented Logged Twin Customer Ltd")
		created = self.customer("Invented Logged Created Customer Ltd")
		adopted = self.customer("Invented Logged Known Customer Ltd")
		ambiguous = self.customer("Invented Logged Twin Customer Ltd")
		short = self.customer("Y")
		before = now_datetime()

		answer = run.run_locked(self.company)

		doc = self.log()
		after = now_datetime()
		self.assertLessEqual(before.replace(microsecond=0), get_datetime(doc.started))
		self.assertLessEqual(get_datetime(doc.started), get_datetime(doc.finished))
		self.assertLessEqual(get_datetime(doc.finished), after)
		self.assertEqual(doc.status, "Partial")
		# created, updated, hidden, mapped, failed
		self.assertEqual(self.counters(doc), (1, 0, 0, 1, 2))
		self.assertEqual(
			self.details(doc),
			[("Customer", ambiguous, "ambiguous_name"), ("Customer", short, "name_too_short")],
		)
		for row in doc.details:
			self.assertTrue(row.text.strip())
		self.assertNotEqual(doc.details[0].text, doc.details[1].text)
		self.assertEqual((doc.details_omitted, doc.error_code or "", doc.error_message or ""), (0, "", ""))
		self.assertEqual((answer.created, answer.adopted, answer.failed), (1, 1, 2))
		self.assertEqual(sorted(mapping["target"] for mapping in self.mappings()), sorted([created, adopted]))
		self.assertEqual(self.kimai.customer(existing).name, "Invented Logged Known Customer Ltd")

	def test_a_run_that_went_through_is_a_success_without_details(self):
		self.customer("Invented Logged Success Customer Ltd")

		run.run_locked(self.company)

		doc = self.log()
		self.assertEqual(
			(doc.status, self.counters(doc), self.details(doc)), ("Success", (1, 0, 0, 0, 0), [])
		)
		self.assertFalse(doc.error_code)

	def test_the_queued_job_writes_the_record(self):
		self.customer("Invented Logged Customer Of The Job Ltd")

		run.job(self.company)

		self.assertEqual(self.counters(self.log()), (1, 0, 0, 0, 0))

	def test_every_run_with_something_to_do_has_a_record_of_its_own(self):
		self.customer("Invented Logged Customer Of The First Run Ltd")
		run.run_locked(self.company)
		self.customer("Invented Logged Customer Of The Second Run Ltd")
		run.run_locked(self.company)

		self.assertEqual([self.counters(doc) for doc in self.logs()], [(1, 0, 0, 0, 0)] * 2)

	def test_a_run_with_nothing_to_do_leaves_no_record(self):
		run.run_locked(self.company)
		self.assertEqual(self.logs(), [])

		# A note the run passes over, since its kind was switched off after the save, is nothing done either.
		self.customer("Invented Logged Customer Switched Off Ltd")
		self.switch()
		run.run_locked(self.company)

		self.assertEqual(self.logs(), [])
		self.assertEqual(len(self.notes()), 1)

	def test_a_run_that_does_not_get_the_lock_leaves_no_record(self):
		self.customer("Invented Logged Customer Behind A Lock Ltd")
		lock = frappe.cache.lock(run.lock_key(self.company), timeout=60, blocking=False)
		self.assertTrue(lock.acquire())
		self.addCleanup(lambda: lock.locked() and lock.release())

		self.assertIsNone(run.run_locked(self.company))

		self.assertEqual(self.logs(), [])

	def test_the_record_is_written_whoever_the_run_works_for(self):
		self.customer("Invented Logged Customer Of A Plain User Ltd")
		frappe.set_user(reader())

		run.run_locked(self.company)

		frappe.set_user("Administrator")
		self.assertEqual(self.counters(self.log()), (1, 0, 0, 0, 0))

	def test_the_record_names_the_kind_of_each_failed_record(self):
		self.switch(**{CUSTOMERS: ALL, ACTIVITY_TYPES: ALL})
		customer = self.customer("Z")
		activity = SyncActivityCase.activity_type(self, "Q")

		run.run_locked(self.company)

		self.assertEqual(
			self.details(self.log()),
			[("Customer", customer, "name_too_short"), ("Activity", activity, "name_too_short")],
		)


class SyncLogFailureTest(SyncLogCase):
	def test_a_missing_permission_is_the_reason_of_the_record_and_names_the_permission(self):
		name = self.customer("Invented Logged Customer Without Permission Ltd")
		self.kimai.revoke("create_customer")

		run.run_locked(self.company)

		doc = self.log()
		self.assertEqual((doc.status, self.counters(doc)), ("Partial", (0, 0, 0, 0, 1)))
		self.assertEqual(self.details(doc), [("Customer", name, "permission_missing")])
		self.assertIn("create_customer", doc.details[0].text)
		# The reason of a record is in the log of the sync; the Error Log is for what nobody foresaw.
		self.assertEqual(self.error_logs(), [])


class SyncLogFailedRunTest(SyncLogCase):
	def test_a_refused_token_fails_the_run_as_a_whole_with_its_code_and_sentence(self):
		names = [
			self.customer(f"Invented Logged Customer Behind A Refused Token {number}") for number in range(2)
		]
		self.kimai.token = "another-invented-token-that-kimai-knows-instead"

		run.run_locked(self.company)

		doc = self.log()
		self.assertEqual((doc.status, doc.error_code), ("Failed", "token_refused"))
		self.assertTrue(doc.error_message.strip())
		self.assertEqual(self.counters(doc), (0, 0, 0, 0, 1))
		self.assertEqual(self.details(doc), [("Customer", sorted(names)[0], "token_refused")])
		self.assertEqual(self.error_logs(), [])

	def test_settings_without_an_address_fail_the_run_as_a_whole(self):
		self.customer("Invented Logged Customer Without An Address Ltd")
		frappe.db.set_value("Kimai Connection", self.company, "kimai_url", "")

		run.run_locked(self.company)

		doc = self.log()
		self.assertEqual((doc.status, doc.error_code), ("Failed", "not_configured"))
		self.assertTrue(doc.error_message.strip())
		self.assertEqual(self.kimai.requests, [])

	def test_a_run_that_used_up_its_time_is_partial_and_says_so(self):
		for number in range(2):
			self.customer(f"Invented Logged Customer In The Budget {number}")
		readings = iter([1000.0, 1001.0, 1070.0, 1070.0])

		with (
			patch.object(fetch, "job_timeout", return_value=100),
			patch.object(run, "clock", side_effect=lambda: next(readings)),
		):
			run.run_locked(self.company)

		doc = self.log()
		self.assertEqual((doc.status, doc.error_code), ("Partial", "time_budget"))
		self.assertTrue(doc.error_message.strip())
		self.assertEqual(self.counters(doc), (1, 0, 0, 0, 0))

	def test_an_error_nobody_foresaw_is_the_reason_of_its_record_and_stays_in_the_error_log(self):
		name = self.customer("Invented Logged Customer Of A Crash Ltd")

		with patch.object(mapping_site, "write_synced", side_effect=RuntimeError("invented crash")):
			run.run_locked(self.company)

		doc = self.log()
		self.assertEqual((doc.status, self.counters(doc)), ("Partial", (0, 0, 0, 0, 1)))
		self.assertEqual(self.details(doc), [("Customer", name, "unexpected_error")])
		self.assertNotIn("invented crash", doc.details[0].text)
		self.assertTrue(any("invented crash" in log for log in self.error_logs()))

	def test_a_run_that_raises_leaves_a_failed_record_and_frees_the_lock(self):
		self.customer("Invented Logged Customer Of A Raising Run Ltd")

		self.committed()
		with (
			patch.object(run, "_notes", side_effect=RuntimeError("invented crash of the run")),
			self.assertRaises(RuntimeError),
		):
			run.run_locked(self.company)

		doc = self.log()
		self.assertEqual((doc.status, doc.error_code), ("Failed", "unexpected_error"))
		self.assertTrue(doc.error_message.strip())
		self.assertNotIn("invented crash", doc.error_message)
		self.assertFalse(frappe.cache.lock(run.lock_key(self.company)).locked())

	def test_a_run_the_queue_stops_leaves_a_failed_record_with_what_it_did_and_frees_the_lock(self):
		good = self.customer("Invented Logged Customer A Before The Timeout Ltd")
		late = self.customer("Invented Logged Customer B At The Timeout Ltd")
		real = mapping_site.write_synced

		def timing_out(company, kind, kimai_id, kimai_name, target):
			if target == late:
				raise JobTimeoutException("Task exceeded maximum timeout value (300 seconds)")
			return real(company, kind, kimai_id, kimai_name, target)

		with (
			patch.object(mapping_site, "write_synced", side_effect=timing_out),
			self.assertRaises(JobTimeoutException),
		):
			run.job(self.company)

		doc = self.log()
		self.assertEqual((doc.status, doc.error_code), ("Failed", "job_timeout"))
		self.assertTrue(doc.error_message.strip())
		self.assertEqual(self.counters(doc), (1, 0, 0, 0, 0))
		self.assertTrue(doc.finished)
		self.assertEqual([mapping["target"] for mapping in self.mappings()], [good])
		self.assertEqual([note["record"] for note in self.notes()], [late])
		self.assertFalse(frappe.cache.lock(run.lock_key(self.company)).locked())

	def test_a_log_that_cannot_be_written_does_not_keep_the_lock_or_undo_the_run(self):
		name = self.customer("Invented Logged Customer Of An Unwritten Log Ltd")

		with patch.object(sync_log, "store", side_effect=RuntimeError("invented: no log")):
			answer = run.run_locked(self.company)

		self.assertEqual(answer.created, 1)
		self.assertEqual([mapping["target"] for mapping in self.mappings()], [name])
		self.assertFalse(frappe.cache.lock(run.lock_key(self.company)).locked())
		self.assertTrue(any("invented: no log" in log for log in self.error_logs()))


class SyncLogTokenTest(SyncLogCase):
	def test_no_record_of_a_failed_run_holds_the_token(self):
		self.customer("Invented Logged Customer Of A Failing Run Ltd")
		self.kimai.answer_next(302, {}, {"location": f"/login?token={TOKEN}"})
		run.run_locked(self.company)
		self.kimai.answer_next(200, [{"id": TOKEN, "name": TOKEN, "visible": TOKEN}])
		run.run_locked(self.company)

		docs = self.logs()

		self.assertEqual(len(docs), 2)
		for doc in docs:
			self.assertEqual(doc.status, "Failed")
			self.assertTrue(doc.error_message.strip())
			self.assertNotIn(TOKEN, json.dumps(doc.as_dict(), default=str))
		for log in self.error_logs():
			self.assertNotIn(TOKEN, log)

	def test_a_text_with_the_configured_token_is_withheld_and_never_stored(self):
		doc = frappe.get_doc(
			DOCTYPE,
			sync_log.store(
				result(
					outcomes=(
						Outcome(
							"Customer", "Invented Clean", FAILED, "server_error", f"header {TOKEN} echoed"
						),
						Outcome("Project", f"Invented {TOKEN}", FAILED, "name_blank", "a clean text"),
					),
					stopped="server_error",
					stopped_text=f"Kimai refused Bearer {TOKEN}",
				),
				self.company,
			),
		)

		self.assertNotIn(TOKEN, json.dumps(doc.as_dict(), default=str))
		self.assertEqual((doc.status, doc.error_code, doc.records_failed), ("Failed", "server_error", 2))
		self.assertTrue(doc.error_message)
		self.assertEqual([row.error_code for row in doc.details], ["server_error", "name_blank"])
		self.assertEqual(doc.details[1].text, "a clean text")
		for row in doc.details:
			self.assertTrue(row.text and row.record)

	def test_without_a_configured_token_the_texts_are_stored_as_given(self):
		frappe.db.set_value("Kimai Connection", self.company, "api_token", None)
		frappe.db.delete(
			"__Auth", {"doctype": "Kimai Connection", "name": self.company, "fieldname": "api_token"}
		)

		doc = frappe.get_doc(
			DOCTYPE,
			sync_log.store(
				result(outcomes=(Outcome("Customer", "Invented", FAILED, "name_blank", "no name"),)),
				self.company,
			),
		)

		self.assertEqual(doc.details[0].text, "no name")


class SyncLogStoredTest(SyncLogCase):
	def stored(self, given: Result):
		return frappe.get_doc(DOCTYPE, sync_log.store(given, self.company))

	def test_a_result_is_stored_field_by_field(self):
		outcomes = (
			Outcome("Customer", "Invented Created", CREATED),
			Outcome("Customer", "Invented Updated A", UPDATED),
			Outcome("Customer", "Invented Updated B", UPDATED),
			Outcome("Project", "Invented Hidden A", HIDDEN),
			Outcome("Project", "Invented Hidden B", HIDDEN),
			Outcome("Project", "Invented Hidden C", HIDDEN),
			*(Outcome("Activity", f"Invented Adopted {number}", ADOPTED) for number in range(4)),
			Outcome("Activity", "Invented Failed", FAILED, "name_too_long", "The name is too long."),
		)

		doc = self.stored(result(outcomes=outcomes))

		self.assertEqual(get_datetime(doc.started), system_time(STARTED))
		self.assertEqual(get_datetime(doc.finished), system_time(STARTED + timedelta(seconds=4)))
		self.assertEqual(doc.title, system_time(STARTED).strftime("%Y-%m-%d %H:%M:%S"))
		self.assertEqual(doc.status, "Partial")
		self.assertEqual(self.counters(doc), (1, 2, 3, 4, 1))
		self.assertEqual(
			[(row.kind, row.record, row.error_code, row.text) for row in doc.details],
			[("Activity", "Invented Failed", "name_too_long", "The name is too long.")],
		)

	def test_the_details_are_capped_and_the_rest_is_counted(self):
		outcomes = tuple(
			Outcome("Customer", f"Invented Failed {number:03}", FAILED, "name_blank", "No name.")
			for number in range(MAX_DETAILS + 3)
		)

		doc = self.stored(result(outcomes=outcomes))

		self.assertEqual((len(doc.details), doc.details_omitted), (MAX_DETAILS, 3))
		self.assertEqual(doc.records_failed, MAX_DETAILS + 3)

	def test_retention_deletes_old_records_and_their_details_only(self):
		now = now_datetime().astimezone(ZoneInfo(get_system_timezone()))
		failed = (Outcome("Customer", "Invented Old", FAILED, "name_blank", "No name."),)
		kept = sync_log.store(result(now - timedelta(days=sync_log.RETENTION_DAYS - 1)), self.company)
		old = sync_log.store(
			result(now - timedelta(days=sync_log.RETENTION_DAYS + 3), outcomes=failed), self.company
		)
		self.assertTrue(frappe.db.exists(DETAIL, {"parent": old}))

		newest = sync_log.store(result(now - timedelta(minutes=5)), self.company)

		self.assertFalse(frappe.db.exists(DOCTYPE, old))
		self.assertFalse(frappe.db.exists(DETAIL, {"parent": old}))
		self.assertTrue(frappe.db.exists(DOCTYPE, kept))
		self.assertTrue(frappe.db.exists(DOCTYPE, newest))
		self.assertFalse(frappe.db.exists("Deleted Document", {"deleted_name": old}))


class SyncLogDocTypeTest(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.company = site_data.company()
		site_data.connection(self.company)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		super().tearDown()

	def test_the_log_and_its_details_belong_to_the_module_and_to_what_the_removal_takes(self):
		meta = frappe.get_meta(DOCTYPE)
		self.assertEqual((meta.module, meta.istable, meta.issingle), (install.MODULE, 0, 0))
		self.assertEqual((meta.sort_field, meta.sort_order), ("started", "DESC"))
		self.assertEqual(frappe.get_meta(DETAIL).istable, 1)
		self.assertEqual((install.SYNC_LOG, install.SYNC_LOG_DETAIL), (DOCTYPE, DETAIL))
		self.assertIn(DOCTYPE, install.DOCTYPES)
		self.assertIn(DETAIL, install.DOCTYPES)
		self.assertEqual(meta.get_field("details").options, DETAIL)
		# No counter of a naming series is left behind: the name is a hash.
		self.assertEqual(meta.autoname, "hash")

	def test_the_log_shows_the_time_the_status_and_every_counter(self):
		meta = frappe.get_meta(DOCTYPE)
		self.assertEqual(
			[
				(meta.get_field(name).fieldtype, meta.get_field(name).label)
				for name in ("started", "finished")
			],
			[("Datetime", "Started"), ("Datetime", "Finished")],
		)
		self.assertEqual(meta.get_field("status").options, "Success\nPartial\nFailed")
		self.assertEqual(
			[(meta.get_field(name).fieldtype, meta.get_field(name).label) for name in COUNTERS],
			[("Int", "Created"), ("Int", "Updated"), ("Int", "Hidden"), ("Int", "Mapped"), ("Int", "Failed")],
		)
		detail = frappe.get_meta(DETAIL)
		self.assertEqual(
			[(field.fieldname, field.fieldtype) for field in detail.fields],
			[("kind", "Select"), ("record", "Data"), ("error_code", "Data"), ("text", "Small Text")],
		)
		self.assertEqual(detail.get_field("kind").options, "Customer\nProject\nActivity")

	def test_every_field_is_read_only_in_the_form(self):
		for doctype in (DOCTYPE, DETAIL):
			for field in frappe.get_meta(doctype).fields:
				if field.fieldtype in ("Section Break", "Column Break", "Tab Break"):
					continue
				with self.subTest(doctype=doctype, field=field.fieldname):
					self.assertEqual(field.read_only, 1)

	def test_only_a_system_manager_reads_the_log_and_nobody_creates_or_changes_a_record(self):
		meta = frappe.get_meta(DOCTYPE)
		self.assertEqual(meta.in_create, 1)
		granted = {
			perm.role: {right for right in RIGHTS if perm.get(right)}
			for perm in meta.permissions
			if perm.permlevel == 0
		}
		self.assertEqual(granted, PERMISSIONS)
		for role, rights in (
			("System Manager", {"read", "delete"}),
			("Accounts Manager", set()),
			("Projects Manager", set()),
		):
			user = reader(role)
			for right in ("create", "write", "delete", "read"):
				with self.subTest(role=role, right=right):
					self.assertEqual(bool(frappe.has_permission(DOCTYPE, right, user=user)), right in rights)

	def test_a_desk_user_cannot_create_a_record(self):
		frappe.set_user(reader("System Manager"))
		doc = frappe.get_doc({"doctype": DOCTYPE, "started": "2026-12-01 09:00:00", "status": "Success"})
		with self.assertRaises(frappe.PermissionError):
			doc.insert()

	def test_a_record_is_made_only_by_the_store_function(self):
		doc = frappe.get_doc({"doctype": DOCTYPE, "started": "2026-12-01 09:00:00", "status": "Success"})
		with self.assertRaises(frappe.PermissionError):
			doc.insert(ignore_permissions=True)

	def test_a_stored_record_is_never_changed_not_even_past_the_permissions(self):
		name = sync_log.store(result(outcomes=(Outcome("Customer", "Invented", CREATED),)), self.company)
		doc = frappe.get_doc(DOCTYPE, name)
		doc.records_created = 99
		with self.assertRaises(frappe.PermissionError):
			doc.save(ignore_permissions=True)
		frappe.set_user(reader("System Manager"))
		doc = frappe.get_doc(DOCTYPE, name)
		doc.records_created = 98
		with self.assertRaises(frappe.PermissionError):
			doc.save()

	def test_a_result_without_its_times_is_not_stored(self):
		with self.assertRaises(ValueError):
			sync_log.store(Result(outcomes=(Outcome("Customer", "Invented", CREATED),)), self.company)

	def test_the_error_log_is_left_alone_by_a_stored_record(self):
		before = frappe.db.count(ERROR_LOG)
		sync_log.store(
			result(outcomes=(Outcome("Customer", "Invented", FAILED, "name_blank", "No name."),)),
			self.company,
		)
		self.assertEqual(frappe.db.count(ERROR_LOG), before)
