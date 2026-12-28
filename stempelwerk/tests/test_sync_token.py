"""The API token never leaves the settings through the master data sync: not into the Error Log, the sync log and
its details, a note, a realtime event, a returned value or the exception a job ends with.

Every path of the sync built so far is run once with the token placed where it could leak: in the text of a
transport error, in an answer of Kimai that echoes the Authorization header, in the text of an exception no rule
foresaw, inside a note, outside the notes, while the log is written and while the run is queued. After each, every
place the sync writes to is read as a whole and searched for the token. The site is put into developer mode, where
Frappe writes the local variables of every frame into a traceback (frappe.utils.get_traceback at v16.61.0), which is
the most an Error Log can hold. All data is invented, the token included."""

import json
import traceback
from unittest.mock import patch

import frappe
from frappe.utils.background_jobs import JobTimeoutException

from stempelwerk.kimai import site
from stempelwerk.kimai.client import MASK, ErrorCode, TransportError
from stempelwerk.mapping import site as mapping_site
from stempelwerk.stempelwerk.doctype.kimai_sync_log import kimai_sync_log
from stempelwerk.sync import reconcile, run
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import SYNC_PERMISSIONS, TOKEN
from stempelwerk.tests.test_reconcile import out_of_use
from stempelwerk.tests.test_sync_switch import ALL, NOTE, RELEASED_ONLY, SWITCHES, SyncSwitchCase

MAPPING = "Kimai Mapping"
LOG = "Kimai Sync Log"
ERROR_LOG = "Error Log"
KINDS = ("Customer", "Project", "Activity")
ECHO = f"Authorization: Bearer {TOKEN}"


class SyncTokenCase(SyncSwitchCase):
	"""Every kind switched on, the token of the fake Kimai saved in the settings, developer mode, and every
	realtime event caught."""

	def setUp(self):
		super().setUp()
		self.kimai.permissions |= SYNC_PERMISSIONS
		frappe.db.delete(MAPPING, {"kind": ["in", list(KINDS)]})
		frappe.db.delete(LOG)
		frappe.db.delete(ERROR_LOG)
		self.switch(**dict.fromkeys(SWITCHES.values(), ALL))
		self.assertEqual(frappe.get_doc("Kimai Connection", self.company).get_password("api_token"), TOKEN)
		self.addCleanup(frappe.cache.delete_value, run.LOCK)
		developer_mode = frappe.conf.get("developer_mode")
		frappe.conf.developer_mode = 1
		self.addCleanup(frappe.conf.update, {"developer_mode": developer_mode})
		publish = patch("frappe.publish_realtime")
		self.publish = publish.start()
		self.addCleanup(publish.stop)
		self.returned: list = []

	def one_of_each(self, label: str) -> dict[str, str]:
		customer = site_data.customer(f"Invented {label} Customer Ltd")
		return {
			"Customer": customer,
			"Project": site_data.project(f"Invented {label} Project", customer),
			"Activity": site_data.activity_type(f"Invented {label} Consulting"),
		}

	def keep(self, value):
		"""Remember a value the sync returned, to be searched with everything else."""
		self.returned.append(value)
		return value

	def error_logs(self) -> list[dict]:
		return frappe.get_all(ERROR_LOG, fields=["*"])

	def logs(self) -> list:
		return [
			frappe.get_doc(LOG, name) for name in frappe.get_all(LOG, pluck="name", order_by="creation asc")
		]

	def written(self) -> dict[str, str]:
		"""Everything the sync wrote or answered, each place as one text."""
		return {
			"error log": json.dumps(self.error_logs(), default=str),
			"sync log": json.dumps([log.as_dict() for log in self.logs()], default=str),
			"notes": json.dumps(frappe.get_all(NOTE, fields=["*"]), default=str),
			"realtime events": repr(self.publish.call_args_list),
			"returned values": repr(self.returned),
			"messages": json.dumps(frappe.get_message_log(), default=str),
		}

	def assert_no_token(self) -> None:
		for place, text in self.written().items():
			with self.subTest(place=place):
				self.assertNotIn(TOKEN, text)

	def answering(self, method: str, prepare) -> None:
		"""Let `prepare(fake)` set the answer of the next request of this method, and of that one alone."""
		answer = self.kimai.transport()
		waiting = [prepare]

		def transport(request):
			if request.method == method and waiting:
				waiting.pop()(self.kimai)
			return answer(request)

		self.transport(transport)

	def transport(self, transport) -> None:
		hook = patch.object(site, "transport", transport)
		hook.start()
		self.addCleanup(hook.stop)


class SuccessTest(SyncTokenCase):
	def test_a_run_that_creates_and_takes_over_holds_no_token_whoever_started_it(self):
		self.kimai.add_activity("Invented Known Consulting")
		site_data.activity_type("Invented Known Consulting")
		self.one_of_each("Sent By The Run")
		self.keep(run.run_locked(self.company))
		self.one_of_each("Sent By The Job")
		self.keep(run.job(self.company))
		self.one_of_each("Sent By The Scheduler")
		self.keep(self.scheduled())
		self.keep(run.run(self.company))

		self.assertEqual(len(self.kimai.customers), 3)
		self.assertEqual(len(self.logs()), 3)
		self.assert_no_token()


class FailureTest(SyncTokenCase):
	def test_a_transport_error_whose_text_holds_the_token(self):
		for code in (ErrorCode.UNREACHABLE, ErrorCode.TIMEOUT, ErrorCode.TLS):
			with self.subTest(code=code):
				frappe.db.delete(NOTE)
				record = site_data.customer(f"Invented Customer Behind A {code.value} Ltd")

				def failing(request, code=code):
					raise TransportError(
						code, f"invented: {ECHO} to https://kimai.example.com/?token={TOKEN}"
					)

				with patch.object(site, "transport", failing):
					result = self.keep(run.run_locked(self.company))

				self.assertEqual((result.stopped, result.failed), (code.value, 1))
				self.assertEqual(result.outcomes[0].record, record)
		self.assertEqual(len(self.logs()), 3)
		self.assert_no_token()

	def test_an_answer_of_kimai_that_echoes_the_authorization_header(self):
		"""Each status the client reads differently, on the list and on the create, with the header in the
		message, in the errors of the form, in a header of the answer and in the place of a record."""
		body = {
			"code": 0,
			"message": ECHO,
			"errors": {
				"errors": [ECHO],
				"children": {"name": {"errors": [ECHO]}, TOKEN: {"errors": [TOKEN]}},
			},
		}
		headers = {"location": f"/login?token={TOKEN}", "www-authenticate": ECHO}
		answers = [
			(method, status, payload)
			for method in ("GET", "POST")
			for status in (302, 400, 401, 403, 404, 409, 500, 503)
			for payload in (body,)
		] + [
			("GET", 200, [{"id": TOKEN, "name": TOKEN, "visible": TOKEN}]),
			("GET", 200, {"token": TOKEN}),
			("POST", 200, {"id": TOKEN, "name": TOKEN, "visible": True}),
			("POST", 200, [ECHO]),
		]
		for number, (method, status, payload) in enumerate(answers):
			with self.subTest(method=method, status=status):
				frappe.db.delete(NOTE)
				site_data.customer(f"Invented Customer Behind An Echo {number} Ltd")
				self.answering(method, lambda fake, s=status, p=payload: fake.answer_next(s, p, headers))

				result = self.keep(run.run_locked(self.company))

				self.assertEqual((result.failed, result.created), (1, 0))
		refused = [
			log for log in self.logs() if log.details and log.details[0].error_code == "record_refused"
		]
		# The reasons of the refused form were read, and the token in them is what was cut out.
		self.assertEqual(len(refused), 1)
		self.assertIn(MASK, refused[0].details[0].text)
		self.assertEqual(len(self.logs()), len(answers))
		self.assertEqual(self.error_logs(), [])
		self.assert_no_token()

	def test_the_refusals_of_the_app_and_a_missing_permission(self):
		site_data.customer("X")
		site_data.project("Invented Project Without A Customer")
		for number in range(4):
			site_data.activity_type(f"Invented Work Without Permission {number}")
		self.kimai.revoke("create_activity")

		result = self.keep(run.run_locked(self.company))
		self.keep(self.scheduled())

		# The fourth activity is left after three refusals of the call; the run itself does not end for them.
		self.assertEqual((result.failed, result.stopped), (5, None))
		self.assertEqual(result.outcomes[-1].code, "permission_missing")
		self.assert_no_token()

	def test_a_refused_token_and_settings_without_an_address(self):
		site_data.customer("Invented Customer Behind A Refused Token Ltd")
		self.kimai.token = "another-invented-token-that-kimai-knows-instead"
		refused = self.keep(run.run_locked(self.company))
		frappe.db.set_value("Kimai Connection", self.company, "kimai_url", "")
		unconfigured = self.keep(run.run_locked(self.company))

		self.assertEqual((refused.stopped, unconfigured.stopped), ("token_refused", "not_configured"))
		self.assert_no_token()


class QueueTimeoutTest(SyncTokenCase):
	def test_a_job_the_queue_stops_while_kimai_is_asked(self):
		"""The timeout comes up below the client, in the frame that holds the request with its headers."""
		self.one_of_each("Timed Out At Kimai")
		answer = self.kimai.transport()

		def timing_out(request):
			if request.method == "POST":
				raise JobTimeoutException("Task exceeded maximum timeout value (300 seconds)")
			return answer(request)

		self.transport(timing_out)

		with self.assertRaises(JobTimeoutException) as stopped:
			run.job(self.company)

		self.keep("".join(traceback.format_exception(stopped.exception)))
		(log,) = self.logs()
		self.assertEqual((log.status, log.error_code), ("Failed", "job_timeout"))
		self.assert_no_token()

	def test_a_job_the_queue_stops_while_the_mapping_is_written(self):
		self.one_of_each("Timed Out At The Mapping")
		timeout = JobTimeoutException("Task exceeded maximum timeout value (300 seconds)")

		with (
			patch.object(mapping_site, "write_synced", side_effect=timeout),
			self.assertRaises(JobTimeoutException),
		):
			run.job(self.company)

		self.assertEqual([log.error_code for log in self.logs()], ["job_timeout"])
		self.assert_no_token()


class UnforeseenTest(SyncTokenCase):
	"""An exception no rule foresaw, with the token in its text: what a library might raise that was handed the
	request, its headers or the settings."""

	def crash(self) -> Exception:
		return RuntimeError(f"invented crash that quotes its request: {ECHO}")

	def test_inside_a_note_it_is_a_failed_record_and_a_traceback_without_the_token(self):
		records = self.one_of_each("Crashing")

		with patch.object(mapping_site, "write_synced", side_effect=self.crash()):
			result = self.keep(run.run_locked(self.company))

		self.assertEqual(result.failed, 3)
		self.assertEqual({one.code for one in result.outcomes}, {"unexpected_error", "customer_not_synced"})
		logs = self.error_logs()
		# The tracebacks are there, with what they say apart from the token.
		self.assertEqual(len(logs), 2)
		for log in logs:
			self.assertIn("invented crash that quotes its request", log.error)
			self.assertIn(MASK, log.error)
		self.assertEqual(len(records), 3)
		self.assert_no_token()

	def test_below_the_client_it_leaves_no_token_of_the_request_either(self):
		self.one_of_each("Crashing At Kimai")
		crash = self.crash()

		def crashing(request):
			raise crash

		self.transport(crashing)

		result = self.keep(run.run_locked(self.company))

		self.assertEqual(result.outcomes[0].code, "unexpected_error")
		self.assertTrue(self.error_logs())
		self.assert_no_token()

	def test_outside_the_notes_the_job_ends_with_an_error_that_does_not_hold_the_token(self):
		self.one_of_each("Of A Crashing Run")

		self.committed()
		with patch.object(run, "run", side_effect=self.crash()), self.assertRaises(Exception) as ended:
			run.job(self.company)

		# What the runner of the job gets, and writes to the Error Log with its traceback.
		self.keep(str(ended.exception))
		self.keep("".join(traceback.format_exception(ended.exception)))
		self.keep(repr(ended.exception.__context__) + repr(ended.exception.__cause__))
		(log,) = self.logs()
		self.assertEqual((log.status, log.error_code), ("Failed", "unexpected_error"))
		# The traceback is kept by the sync itself, without the token.
		(kept,) = self.error_logs()
		self.assertIn("invented crash that quotes its request", kept.error)
		self.assertFalse(frappe.cache.lock(run.lock_key(self.company)).locked())
		self.assert_no_token()

	def test_an_error_without_the_token_ends_the_job_as_it_is(self):
		self.one_of_each("Of A Run Crashing Without The Token")
		crash = RuntimeError("invented crash")

		with patch.object(run, "run", side_effect=crash), self.assertRaises(RuntimeError) as ended:
			run.job(self.company)

		self.assertIs(ended.exception, crash)
		self.assert_no_token()

	def test_while_the_record_of_the_run_is_written(self):
		self.one_of_each("Of A Run Whose Log Fails")

		with patch.object(kimai_sync_log, "store", side_effect=self.crash()):
			result = self.keep(run.run_locked(self.company))

		self.assertEqual(result.created, 3)
		self.assertEqual(self.logs(), [])
		(kept,) = self.error_logs()
		self.assertIn("invented crash that quotes its request", kept.error)
		self.assert_no_token()

	def test_while_the_record_of_a_stopped_run_is_written(self):
		self.one_of_each("Of A Stopped Run Whose Log Fails")
		timeout = JobTimeoutException("Task exceeded maximum timeout value (300 seconds)")

		with (
			patch.object(run, "run", side_effect=timeout),
			patch.object(run, "_store", side_effect=self.crash()),
			self.assertRaises(JobTimeoutException),
		):
			run.job(self.company)

		(kept,) = self.error_logs()
		self.assertIn("invented crash that quotes its request", kept.error)
		self.assert_no_token()

	def test_while_the_run_is_queued_after_a_save(self):
		frappe.db.after_commit.reset()
		frappe.flags.pop(run.QUEUED_FLAG, None)
		self.addCleanup(frappe.db.after_commit.reset)
		self.one_of_each("Of A Queue That Fails")

		with patch.object(frappe, "enqueue", side_effect=ConnectionError(f"invented: no queue for {ECHO}")):
			frappe.db.after_commit.run()

		(kept,) = self.error_logs()
		self.assertIn("invented: no queue", kept.error)
		self.assert_no_token()

	def test_a_token_that_cannot_be_read_withholds_the_traceback_as_a_whole(self):
		"""Without the token nothing can be cut out of a traceback, so none is written: the Error Log says that
		an error came up and that its traceback was withheld."""
		self.one_of_each("Of A Crash Without A Readable Token")

		with (
			patch.object(mapping_site, "write_synced", side_effect=self.crash()),
			patch.object(
				run, "configured_token", side_effect=RuntimeError("invented: no access to the settings")
			),
		):
			result = self.keep(run.run_locked(self.company))

		self.assertEqual(result.failed, 3)
		logs = self.error_logs()
		self.assertEqual(len(logs), 2)
		for log in logs:
			self.assertNotIn("invented crash", log.error)
			self.assertIn("withheld", log.error)
		self.assert_no_token()


class ChangeOfAMappedRecordTest(SyncTokenCase):
	def test_a_change_kimai_refuses_fails_or_answers_with_the_token_in_its_text(self):
		records = self.one_of_each("Changed With A Token")
		self.keep(run.run_locked(self.company))
		frappe.db.set_value("Customer", records["Customer"], "customer_name", "Invented Token Renamed Ltd")
		frappe.db.set_value("Project", records["Project"], "project_name", "Invented Token Renamed Project")
		for doctype, kind in (("Customer", "Customer"), ("Project", "Project")):
			frappe.get_doc(doctype, records[kind]).save(ignore_permissions=True)
		activity = frappe.rename_doc(
			"Activity Type", records["Activity"], "Invented Token Renamed Consulting", force=True
		)
		answers = [
			lambda fake: fake.answer_next(
				400,
				{
					"code": 400,
					"message": f"Validation Failed for Bearer {TOKEN}",
					"errors": {"children": {"name": {"errors": [f"Refused with {TOKEN}"]}}},
				},
			),
			lambda fake: fake.answer_next(500, {"code": 500, "message": f"Broken with {TOKEN}"}),
			lambda fake: fake.answer_next(404, {"code": 404, "message": f"Nothing for {TOKEN}"}),
		]
		answer = self.kimai.transport()

		def transport(request):
			if request.method == "PATCH" and answers:
				answers.pop(0)(self.kimai)
			return answer(request)

		self.transport(transport)

		result = self.keep(run.run_locked(self.company))

		self.assertEqual(
			[(one.kind, one.result, one.code) for one in result.outcomes],
			[
				("Customer", "failed", "record_refused"),
				("Project", "failed", "server_error"),
				("Activity", "failed", "not_found"),
			],
		)
		self.assertTrue(frappe.db.exists(NOTE, {"kind": "Activity", "record": activity}))
		self.assertNotIn(TOKEN, json.dumps(frappe.get_all(MAPPING, fields=["*"]), default=str))
		self.assert_no_token()

	def test_a_hide_kimai_refuses_with_the_token_in_its_text(self):
		"""Two refusals of a hide, each with the token in every text of the answer. The 400 is the one the client
		reads a text of Kimai from, the reasons of the form, which reach the sentence of the record: without the
		mask of the client the token would stand there, so this is the part of the test that can fail. Of a 403 the
		client reads the status alone, whatever its body and its headers say."""
		records = self.one_of_each("Hidden With A Token")
		self.keep(run.run_locked(self.company))
		for doctype, kind in (("Customer", "Customer"), ("Activity Type", "Activity")):
			frappe.db.set_value(doctype, records[kind], "disabled", 1)
			frappe.get_doc(doctype, records[kind]).save(ignore_permissions=True)
		answers = [
			lambda fake: fake.answer_next(
				400,
				{
					"code": 400,
					"message": f"Validation Failed for Bearer {TOKEN}",
					"errors": {"children": {"visible": {"errors": [f"Refused with {TOKEN}"]}}},
				},
			),
			lambda fake: fake.answer_next(
				403,
				{"code": 403, "message": f"Forbidden for Bearer {TOKEN}"},
				{"location": f"/login?token={TOKEN}"},
			),
		]
		answer = self.kimai.transport()

		def transport(request):
			if request.method == "PATCH" and answers:
				answers.pop(0)(self.kimai)
			return answer(request)

		self.transport(transport)

		result = self.keep(run.run_locked(self.company))

		self.assertEqual(
			[(one.kind, one.result, one.code) for one in result.outcomes],
			[("Customer", "failed", "record_refused"), ("Activity", "failed", "permission_missing")],
		)
		# The reason Kimai gave is in the sentence, with the mask where the token stood.
		self.assertIn(f"Refused with {MASK}", result.outcomes[0].text)
		self.assertNotIn(TOKEN, json.dumps(frappe.get_all(MAPPING, fields=["*"]), default=str))
		self.assert_no_token()

	def test_a_hide_of_a_deleted_record_that_fails_with_the_token_in_its_text(self):
		records = self.one_of_each("Deleted With A Token")
		self.keep(run.run_locked(self.company))
		frappe.delete_doc("Activity Type", records["Activity"], ignore_permissions=True)
		self.answering(
			"PATCH",
			lambda fake: fake.answer_next(500, {"code": 500, "message": f"Broken for Bearer {TOKEN}"}),
		)

		result = self.keep(run.run_locked(self.company))

		self.assertEqual(
			[(one.kind, one.result, one.code) for one in result.outcomes],
			[("Activity", "failed", "server_error")],
		)
		self.assertEqual([note["action"] for note in self.notes()], ["Hide"])
		self.assert_no_token()

	def test_a_part_of_a_change_that_fails_with_the_token_in_its_text_and_the_refusals_of_the_switches(self):
		records = self.one_of_each("Parts With A Token")
		self.keep(run.run_locked(self.company))
		self.switch(**dict.fromkeys(SWITCHES.values(), ALL), sync_create=0, sync_hide=0)
		site_data.activity_type("Invented Uncreated With A Token Consulting")
		frappe.db.set_value(
			"Customer", records["Customer"], {"customer_name": "Invented Part Renamed", "disabled": 1}
		)
		frappe.get_doc("Customer", records["Customer"]).save(ignore_permissions=True)
		self.answering(
			"PATCH",
			lambda fake: fake.answer_next(
				400,
				{
					"code": 400,
					"message": f"Validation Failed for Bearer {TOKEN}",
					"errors": {"children": {"name": {"errors": [f"Refused with {TOKEN}"]}}},
				},
			),
		)

		result = self.keep(run.run_locked(self.company))

		self.assertEqual(
			[(one.kind, one.result, one.code) for one in result.outcomes],
			[("Customer", "failed", "record_refused"), ("Activity", "failed", "create_switched_off")],
		)
		self.assertIn(MASK, result.outcomes[0].text)
		self.assert_no_token()

	def test_a_hide_for_a_release_taken_away_that_fails_with_the_token_in_its_text(self):
		self.switch(**dict.fromkeys(SWITCHES.values(), RELEASED_ONLY))
		activity = site_data.activity_type("Invented Unreleased With A Token Consulting")
		self.give_release("Activity Type", activity)
		frappe.get_doc("Activity Type", activity).save(ignore_permissions=True)
		self.keep(run.run_locked(self.company))
		self.take_release("Activity Type", activity)
		frappe.get_doc("Activity Type", activity).save(ignore_permissions=True)
		self.answering(
			"PATCH",
			lambda fake: fake.answer_next(500, {"code": 500, "message": f"Broken for Bearer {TOKEN}"}),
		)

		result = self.keep(run.run_locked(self.company))

		self.assertEqual(
			[(one.kind, one.result, one.code) for one in result.outcomes],
			[("Activity", "failed", "server_error")],
		)
		self.assert_no_token()


class ReconciliationTest(SyncTokenCase):
	"""The reconciliation, with the token placed where its paths could carry it out: the plan, the result, the sync
	log, the Error Log and the error it ends with."""

	def setUp(self):
		super().setUp()
		out_of_use()

	def test_a_plan_and_a_reconciliation_that_maps_and_creates_hold_no_token(self):
		self.kimai.add_customer("Invented Reconciled With A Token Customer Ltd")
		self.one_of_each("Reconciled With A Token")

		self.keep(repr(reconcile.plan(self.company)))
		result = self.keep(reconcile.carry_out(self.company))

		self.assertEqual((result.mapped, result.created), (1, 2))
		self.assertEqual(len(self.logs()), 1)
		self.assert_no_token()

	def test_a_create_kimai_refuses_or_fails_with_the_token_in_its_text(self):
		self.one_of_each("Reconciled And Refused")
		answers = [
			lambda fake: fake.answer_next(
				400,
				{
					"code": 400,
					"message": f"Validation Failed for Bearer {TOKEN}",
					"errors": {"children": {"name": {"errors": [f"Refused with {TOKEN}"]}}},
				},
			),
			lambda fake: fake.answer_next(500, {"code": 500, "message": f"Broken with {TOKEN}"}),
		]
		answer = self.kimai.transport()

		def transport(request):
			if request.method == "POST" and answers:
				answers.pop(0)(self.kimai)
			return answer(request)

		self.transport(transport)

		result = self.keep(reconcile.carry_out(self.company))

		self.assertEqual(
			[(one.kind, one.result, one.code) for one in result.outcomes],
			[
				("Customer", "failed", "record_refused"),
				("Project", "failed", "customer_not_synced"),
				("Activity", "failed", "server_error"),
			],
		)
		# The reason Kimai gave is in the sentence, with the mask where the token stood.
		self.assertIn(f"Refused with {MASK}", result.outcomes[0].text)
		self.assert_no_token()

	def test_a_list_that_cannot_be_read_ends_it_with_an_error_that_holds_no_token(self):
		self.one_of_each("Reconciled And Unread")

		def failing(request):
			raise TransportError(
				ErrorCode.UNREACHABLE, f"invented: {ECHO} to https://kimai.example.com/?t={TOKEN}"
			)

		self.transport(failing)

		for call in (reconcile.plan, reconcile.carry_out):
			with self.assertRaises(Exception) as ended:
				call(self.company)
			self.keep(str(ended.exception) + repr(ended.exception) + str(vars(ended.exception)))
			self.keep("".join(traceback.format_exception(ended.exception)))
		self.keep(site.describe(ended.exception))

		self.assertEqual(self.logs(), [])
		self.assert_no_token()

	def test_an_error_no_rule_foresaw_is_a_failed_record_and_a_traceback_without_the_token(self):
		self.one_of_each("Reconciled And Crashing")
		crash = RuntimeError(f"invented crash that quotes its request: {ECHO}")

		with patch.object(mapping_site, "write_synced", side_effect=crash):
			result = self.keep(reconcile.carry_out(self.company))

		self.assertEqual({one.code for one in result.outcomes}, {"unexpected_error", "customer_not_synced"})
		logs = self.error_logs()
		self.assertEqual(len(logs), 2)
		for log in logs:
			self.assertIn("invented crash that quotes its request", log.error)
			self.assertIn(MASK, log.error)
		self.assert_no_token()
