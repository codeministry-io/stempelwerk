"""A customer created in ERPNext is afterwards a customer of Kimai with the same name, and a Kimai Mapping ties the
two together.

Saving the customer only notes it (stempelwerk.sync.hooks) and queues the run for after the commit; the run
(stempelwerk.sync.run) works the notes off against the fake Kimai. Before it creates a customer it looks in Kimai for
one of the same name that no mapping names yet and takes that one over, so a run that stopped between the create and
the mapping leaves no second customer behind. The run keeps to the time of its job, lets the timeout of the queue
pass, ends at a refused token and frees its lock on every path. All data is invented."""

from unittest.mock import patch

import frappe
from frappe.utils.background_jobs import JobTimeoutException

from stempelwerk.kimai import fetch
from stempelwerk.kimai.client import ErrorCode
from stempelwerk.mapping import site as mapping_site
from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import DEFAULT_PERMISSIONS, SYNC_PERMISSIONS, TOKEN
from stempelwerk.tests.fetch_case import FetchCase
from stempelwerk.tests.test_sync_switch import ALL, CUSTOMERS, NOTE, PROJECTS, SyncSwitchCase
from stempelwerk.timesheet_fields import MISSING_PART, STATE

MAPPING = "Kimai Mapping"
ERROR_LOG = "Error Log"


class SyncCustomerCase(SyncSwitchCase):
	"""The customers switched on, a token that may create and change them, and no trace of an earlier run."""

	def setUp(self):
		super().setUp()
		self.kimai.permissions |= SYNC_PERMISSIONS
		frappe.db.delete(MAPPING, {"kind": "Customer"})
		frappe.db.delete(ERROR_LOG)
		self.switch(**{CUSTOMERS: ALL})
		self.addCleanup(self.free_lock)

	def free_lock(self) -> None:
		frappe.cache.delete_value(run.LOCK)

	def customer(self, name: str, **values) -> str:
		"""A new customer of ERPNext, saved as a person saves it in the desk; the save notes it."""
		return site_data.customer(name, **values)

	def mappings(self, **filters) -> list[dict]:
		return frappe.get_all(
			MAPPING,
			filters={"kind": "Customer", **filters},
			fields=["name", "kind", "kimai_id", "kimai_name", "target_doctype", "target"],
			order_by="kimai_id asc",
		)

	def kimai_names(self) -> list[str]:
		return [customer.name for customer in self.kimai.customers.values()]

	def sent(self) -> list[tuple[str, str]]:
		return [(request.method, request.route) for request in self.kimai.requests]

	def error_logs(self) -> list[str]:
		return [f"{row.method}\n{row.error}" for row in frappe.get_all(ERROR_LOG, fields=["method", "error"])]


class SyncCustomerCreatedTest(SyncCustomerCase):
	def test_a_created_customer_is_a_customer_of_kimai_with_the_same_name_and_mapped(self):
		name = self.customer("Invented Synced Customer Ltd")
		self.assertEqual([note["record"] for note in self.notes()], [name])
		self.assertEqual(self.kimai.requests, [])

		result = run.run(self.company)

		self.assertEqual(self.kimai_names(), ["Invented Synced Customer Ltd"])
		(kimai_id,) = self.kimai.customers
		self.assertEqual(
			self.mappings(),
			[
				{
					"name": self.mapping_name("Customer", kimai_id),
					"kind": "Customer",
					"kimai_id": kimai_id,
					"kimai_name": "Invented Synced Customer Ltd",
					"target_doctype": "Customer",
					"target": name,
				}
			],
		)
		self.assertEqual(self.notes(), [])
		self.assertEqual(self.sent(), [("GET", "/api/customers"), ("POST", "/api/customers")])
		self.assertEqual((result.created, result.adopted, result.failed, result.stopped), (1, 0, 0, None))
		self.assertEqual(self.error_logs(), [])

	def test_the_customer_arrives_visible_and_with_nothing_but_what_kimai_fills_in_itself(self):
		self.customer("  Invented Padded Customer Ltd ")

		run.run(self.company)

		(customer,) = self.kimai.customers.values()
		# The fake Kimai refuses loudly every field of the form it does not model, so the name and visible are all
		# that was sent; the number is Kimai's to give.
		self.assertEqual(
			(customer.name, customer.visible, customer.number), ("Invented Padded Customer Ltd", True, None)
		)

	def test_several_customers_are_created_in_one_run_with_one_read_of_the_list(self):
		names = [self.customer(f"Invented Customer Of Many {number}") for number in range(3)]

		result = run.run(self.company)

		self.assertEqual(sorted(self.kimai_names()), sorted(names))
		self.assertEqual(sorted(mapping["target"] for mapping in self.mappings()), sorted(names))
		self.assertEqual(self.sent().count(("GET", "/api/customers")), 1)
		self.assertEqual(self.sent().count(("POST", "/api/customers")), 3)
		self.assertEqual(result.created, 3)
		self.assertEqual(self.notes(), [])

	def test_a_second_run_sends_nothing(self):
		self.customer("Invented Customer Synced Once Ltd")
		run.run(self.company)
		self.kimai.requests.clear()

		result = run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual((result.created, result.adopted, result.failed), (0, 0, 0))
		self.assertEqual(len(self.kimai.customers), 1)

	def test_two_customers_of_erpnext_with_the_same_name_become_two_customers_of_kimai(self):
		"""Each record of ERPNext has its own record of Kimai: the first one's is mapped by the time the second
		one's turn comes, and so is not taken over a second time."""
		first = self.customer("Invented Twin Customer Ltd")
		second = frappe.copy_doc(frappe.get_doc("Customer", first)).insert(ignore_permissions=True).name
		self.assertNotEqual(first, second)

		run.run(self.company)

		self.assertEqual(self.kimai_names(), ["Invented Twin Customer Ltd"] * 2)
		self.assertEqual(sorted(mapping["target"] for mapping in self.mappings()), sorted([first, second]))

	def test_no_request_of_a_run_deletes_anything(self):
		self.customer("Invented Never Deleted Customer Ltd")

		run.run(self.company)

		self.assertEqual({method for method, _ in self.sent()}, {"GET", "POST"})


class SyncCustomerAdoptedTest(SyncCustomerCase):
	def test_a_customer_of_kimai_with_the_same_name_is_taken_over_instead_of_created_twice(self):
		existing = self.kimai.add_customer("Invented Known Customer Ltd ", number="C-0007")
		self.kimai.add_customer("Invented Other Customer Ltd")
		name = self.customer("Invented Known Customer Ltd")

		result = run.run(self.company)

		self.assertEqual(len(self.kimai.customers), 2)
		self.assertEqual(
			[(mapping["kimai_id"], mapping["target"]) for mapping in self.mappings()], [(existing, name)]
		)
		self.assertEqual(self.sent(), [("GET", "/api/customers")])
		self.assertEqual(self.kimai.customer(existing).number, "C-0007")
		self.assertEqual((result.created, result.adopted), (0, 1))
		self.assertEqual(self.notes(), [])

	def test_a_hidden_customer_of_kimai_is_found_and_taken_over_as_well(self):
		existing = self.kimai.add_customer("Invented Hidden Known Customer Ltd", visible=False)
		name = self.customer("Invented Hidden Known Customer Ltd")

		run.run(self.company)

		self.assertEqual(
			[(mapping["kimai_id"], mapping["target"]) for mapping in self.mappings()], [(existing, name)]
		)
		self.assertEqual(len(self.kimai.customers), 1)

	def test_a_name_that_differs_in_case_or_inside_is_another_customer(self):
		self.kimai.add_customer("invented exact customer ltd")
		self.kimai.add_customer("Invented  Exact Customer Ltd")
		self.customer("Invented Exact Customer Ltd")

		result = run.run(self.company)

		self.assertEqual(len(self.kimai.customers), 3)
		self.assertEqual(result.created, 1)

	def test_a_customer_of_kimai_that_a_mapping_names_already_is_not_taken_over(self):
		taken = self.kimai.add_customer("Invented Taken Customer Ltd")
		other = self.customer("Invented Owner Of The Taken Customer Ltd")
		self.switch()
		frappe.db.delete(NOTE)
		frappe.get_doc(
			{
				"doctype": MAPPING,
				"company": self.company,
				"kind": "Customer",
				"kimai_id": taken,
				"target": other,
			}
		).insert(ignore_permissions=True)
		self.switch(**{CUSTOMERS: ALL})
		name = self.customer("Invented Taken Customer Ltd")

		run.run(self.company)

		self.assertEqual(len(self.kimai.customers), 2)
		created = max(self.kimai.customers)
		self.assertEqual(
			[(mapping["kimai_id"], mapping["target"]) for mapping in self.mappings()],
			[(taken, other), (created, name)],
		)

	def test_several_free_customers_of_the_same_name_are_left_alone_and_none_is_created(self):
		self.kimai.add_customer("Invented Ambiguous Customer Ltd")
		self.kimai.add_customer("Invented Ambiguous Customer Ltd")
		name = self.customer("Invented Ambiguous Customer Ltd")

		result = run.run(self.company)

		self.assertEqual(len(self.kimai.customers), 2)
		self.assertEqual(self.mappings(), [])
		self.assertEqual([note["record"] for note in self.notes()], [name])
		self.assertEqual(self.sent(), [("GET", "/api/customers")])
		self.assertEqual((result.created, result.adopted, result.failed), (0, 0, 1))
		self.assertEqual([outcome.code for outcome in result.outcomes], ["ambiguous_name"])

	def test_a_run_that_stopped_between_the_create_and_the_mapping_leaves_no_second_customer(self):
		name = self.customer("Invented Customer Of A Stopped Run Ltd")
		with patch.object(mapping_site, "write_synced", side_effect=RuntimeError("invented crash")):
			first = run.run(self.company)
		self.assertEqual(len(self.kimai.customers), 1)
		self.assertEqual(self.mappings(), [])
		self.assertEqual([note["record"] for note in self.notes()], [name])
		self.assertEqual(first.failed, 1)

		second = run.run(self.company)

		(kimai_id,) = self.kimai.customers
		self.assertEqual(
			[(mapping["kimai_id"], mapping["target"]) for mapping in self.mappings()], [(kimai_id, name)]
		)
		self.assertEqual(self.sent().count(("POST", "/api/customers")), 1)
		self.assertEqual((second.created, second.adopted), (0, 1))
		self.assertEqual(self.notes(), [])


class SyncCustomerLeftTest(SyncCustomerCase):
	def test_a_kind_switched_off_since_the_note_sends_nothing_and_keeps_the_note(self):
		name = self.customer("Invented Customer Switched Off Later Ltd")
		self.switch()

		result = run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual([note["record"] for note in self.notes()], [name])
		self.assertEqual(self.mappings(), [])
		self.assertEqual((result.created, result.failed), (0, 0))

	def test_a_customer_deleted_since_the_note_sends_nothing_and_the_note_goes(self):
		name = self.customer("Invented Customer Deleted Before The Run Ltd")
		frappe.delete_doc("Customer", name, ignore_permissions=True, force=True)

		run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.notes(), [])

	def test_a_disabled_customer_is_not_created_in_kimai(self):
		self.customer("Invented Disabled Customer Ltd", disabled=True)

		result = run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.kimai.customers, {})
		self.assertEqual(self.notes(), [])
		self.assertEqual(result.created, 0)

	def test_a_name_kimai_would_refuse_is_not_sent_and_stays_noted(self):
		name = self.customer("X")

		result = run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual([note["record"] for note in self.notes()], [name])
		self.assertEqual([outcome.code for outcome in result.outcomes], ["name_too_short"])
		self.assertEqual(result.failed, 1)

	def test_a_project_without_a_customer_beside_a_customer_asks_kimai_for_customers_alone(self):
		self.switch(**{CUSTOMERS: ALL, PROJECTS: ALL})
		customer = self.customer("Invented Customer Beside Other Kinds Ltd")
		site_data.project("Invented Project Without A Customer Beside A Customer")

		run.run(self.company)

		self.assertEqual(self.kimai_names(), [customer])
		self.assertEqual(sorted(note["kind"] for note in self.notes()), ["Project"])
		self.assertEqual({route for _, route in self.sent()}, {"/api/customers"})


class SyncCustomerFailureTest(SyncCustomerCase):
	def test_a_refused_token_ends_the_run_at_once(self):
		names = [self.customer(f"Invented Customer Behind A Refused Token {number}") for number in range(3)]
		self.kimai.token = "another-invented-token-that-kimai-knows-instead"

		result = run.run(self.company)

		self.assertEqual(self.sent(), [("GET", "/api/customers")])
		self.assertEqual(result.stopped, ErrorCode.TOKEN_REFUSED.value)
		self.assertEqual(sorted(note["record"] for note in self.notes()), sorted(names))
		self.assertEqual(self.mappings(), [])

	def test_a_kimai_that_does_not_answer_ends_the_run_at_once(self):
		for number in range(3):
			self.customer(f"Invented Customer Behind A Silent Kimai {number}")
		self.kimai.fail_next(ErrorCode.TIMEOUT)

		result = run.run(self.company)

		self.assertEqual(len(self.kimai.requests), 1)
		self.assertEqual(result.stopped, ErrorCode.TIMEOUT.value)
		self.assertEqual(len(self.notes()), 3)

	def test_a_missing_permission_leaves_the_note_and_the_run_goes_on_to_the_next(self):
		names = [self.customer(f"Invented Customer Without Permission {number}") for number in range(2)]
		self.kimai.revoke("create_customer")

		result = run.run(self.company)

		self.assertEqual(self.sent().count(("POST", "/api/customers")), 2)
		self.assertEqual(self.kimai.customers, {})
		self.assertEqual(sorted(note["record"] for note in self.notes()), sorted(names))
		self.assertEqual((result.failed, result.stopped), (2, None))
		self.assertEqual({outcome.code for outcome in result.outcomes}, {"permission_missing"})
		# The reason of a record goes with its outcome, into the log of the sync, and not to the Error Log.
		for outcome in result.outcomes:
			self.assertIn("create_customer", outcome.text)
		self.assertEqual(self.error_logs(), [])

	def test_no_text_and_no_error_log_of_a_failed_run_holds_the_token(self):
		self.customer("Invented Customer Of A Failing Run Ltd")
		self.kimai.answer_next(302, {}, {"location": f"/login?token={TOKEN}"})
		redirected = run.run(self.company)
		self.kimai.answer_next(200, [{"id": TOKEN, "name": TOKEN, "visible": TOKEN}])
		foreign = run.run(self.company)
		with patch.object(mapping_site, "write_synced", side_effect=RuntimeError("invented crash")):
			crashed = run.run(self.company)

		logs = self.error_logs()

		# The two answers of Kimai are reasons of the run and of its record; only the crash is in the Error Log.
		self.assertEqual(len(logs), 1)
		for failed in (redirected, foreign, crashed):
			self.assertEqual(failed.failed, 1)
			self.assertTrue(failed.outcomes[0].text.strip())
			self.assertNotIn(TOKEN, repr(failed))
		for log in logs:
			self.assertNotIn(TOKEN, log)

	def test_settings_without_a_token_end_the_run_before_any_request(self):
		name = self.customer("Invented Customer Without A Token Ltd")
		frappe.db.set_value("Kimai Connection", self.company, "kimai_url", "")

		result = run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(result.stopped, "not_configured")
		self.assertEqual([note["record"] for note in self.notes()], [name])

	def test_a_failure_of_one_customer_keeps_what_the_run_did_for_the_others(self):
		good = self.customer("Invented Customer A That Goes Through Ltd")
		bad = self.customer("Invented Customer B That Fails Ltd")
		real = mapping_site.write_synced

		def failing(company, kind, kimai_id, kimai_name, target):
			if target == bad:
				raise RuntimeError("invented crash")
			return real(company, kind, kimai_id, kimai_name, target)

		with patch.object(mapping_site, "write_synced", side_effect=failing):
			result = run.run(self.company)

		self.assertEqual([mapping["target"] for mapping in self.mappings()], [good])
		self.assertEqual([note["record"] for note in self.notes()], [bad])
		self.assertEqual((result.created, result.failed), (1, 1))


class SyncCustomerBudgetTest(SyncCustomerCase):
	def test_the_run_stops_taking_notes_once_its_share_of_the_job_timeout_is_used(self):
		"""The clock is read before every note. With a timeout of 100 seconds the run may take notes for 70; the
		third reading is past that, so the third customer waits for the next run without a request."""
		names = [self.customer(f"Invented Customer In The Budget {number}") for number in range(3)]
		readings = iter([1000.0, 1001.0, 1069.9, 1070.0, 1070.0, 1070.0])

		with (
			patch.object(fetch, "job_timeout", return_value=100),
			patch.object(run, "clock", side_effect=lambda: next(readings)),
		):
			result = run.run(self.company)

		self.assertEqual(self.sent().count(("POST", "/api/customers")), 2)
		self.assertEqual(result.stopped, "time_budget")
		self.assertEqual(result.created, 2)
		self.assertEqual([note["record"] for note in self.notes()], [names[2]])

	def test_the_budget_is_the_timeout_of_the_queue_of_the_job(self):
		self.customer("Invented Customer Of A Short Queue Ltd")
		readings = iter([500.0, 507.0, 507.0])

		with (
			patch.object(fetch, "job_timeout", return_value=10) as timeout,
			patch.object(run, "clock", side_effect=lambda: next(readings)),
		):
			result = run.run(self.company)

		timeout.assert_called_once_with()
		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(result.stopped, "time_budget")

	def test_the_timeout_of_the_queue_is_never_taken_for_a_failure_of_a_customer(self):
		names = [self.customer(f"Invented Customer In A Timed Out Job {number}") for number in range(2)]
		timeout = JobTimeoutException("Task exceeded maximum timeout value (300 seconds)")

		with (
			patch.object(mapping_site, "write_synced", side_effect=timeout),
			self.assertRaises(JobTimeoutException),
		):
			run.run(self.company)

		# The run ended at the first customer instead of going on to the second.
		self.assertEqual(self.sent().count(("POST", "/api/customers")), 1)
		self.assertEqual(len(self.notes()), len(names))

	def test_the_timeout_of_the_queue_passes_while_kimai_is_asked_as_well(self):
		self.customer("Invented Customer In A Job Timed Out At Kimai Ltd")

		def timing_out(request):
			raise JobTimeoutException("Task exceeded maximum timeout value (300 seconds)")

		with (
			patch.object(run.site, "transport", timing_out),
			self.assertRaises(JobTimeoutException),
		):
			run.job(self.company)

		self.assertFalse(frappe.cache.lock(run.lock_key(self.company)).locked())


class SyncCustomerLockTest(SyncCustomerCase):
	def held(self, key: bytes):
		lock = frappe.cache.lock(key, timeout=60, blocking=False)
		self.assertTrue(lock.acquire())
		self.addCleanup(lambda: lock.locked() and lock.release())
		return lock

	def test_a_run_while_another_one_holds_the_lock_does_nothing(self):
		name = self.customer("Invented Customer Behind A Lock Ltd")
		self.held(run.lock_key(self.company))

		self.assertIsNone(run.run_locked(self.company))

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual([note["record"] for note in self.notes()], [name])

	def test_the_lock_is_the_syncs_own_and_a_running_fetch_does_not_hold_it_up(self):
		self.customer("Invented Customer Beside A Fetch Ltd")
		self.assertNotEqual(run.lock_key(self.company), fetch.lock_key(self.company))
		self.held(fetch.lock_key(self.company))

		result = run.run_locked(self.company)

		self.assertEqual(result.created, 1)

	def test_the_lock_is_free_after_a_run(self):
		self.customer("Invented Customer Of A Finished Run Ltd")

		result = run.run_locked(self.company)

		self.assertEqual(result.created, 1)
		self.assertFalse(frappe.cache.lock(run.lock_key(self.company)).locked())
		self.assertEqual(run.run_locked(self.company).created, 0)

	def test_the_lock_is_free_after_a_run_that_failed(self):
		self.customer("Invented Customer Of A Failed Run Ltd")
		self.kimai.token = "another-invented-token-that-kimai-knows-instead"

		self.assertEqual(run.run_locked(self.company).stopped, ErrorCode.TOKEN_REFUSED.value)

		self.assertFalse(frappe.cache.lock(run.lock_key(self.company)).locked())

	def test_the_lock_is_free_after_a_run_that_raised(self):
		self.customer("Invented Customer Of A Raising Run Ltd")

		self.committed()
		with (
			patch.object(run, "run", side_effect=RuntimeError("invented crash")),
			self.assertRaises(RuntimeError),
		):
			run.run_locked(self.company)

		self.assertFalse(frappe.cache.lock(run.lock_key(self.company)).locked())

	def test_the_lock_is_free_after_the_queue_stopped_the_job(self):
		self.customer("Invented Customer Of A Stopped Job Ltd")
		timeout = JobTimeoutException("Task exceeded maximum timeout value (300 seconds)")

		self.committed()
		with (
			patch.object(mapping_site, "write_synced", side_effect=timeout),
			self.assertRaises(JobTimeoutException),
		):
			run.job(self.company)

		self.assertFalse(frappe.cache.lock(run.lock_key(self.company)).locked())

	def test_the_job_is_one_run_under_the_lock(self):
		name = self.customer("Invented Customer Of The Job Ltd")

		run.job(self.company)

		self.assertEqual([mapping["target"] for mapping in self.mappings()], [name])
		self.assertFalse(frappe.cache.lock(run.lock_key(self.company)).locked())


class SyncCustomerQueuedTest(SyncCustomerCase):
	def setUp(self):
		super().setUp()
		# What an earlier save of this transaction registered is not what these tests count.
		frappe.db.after_commit.reset()
		frappe.db.after_rollback.reset()
		frappe.flags.pop(run.QUEUED_FLAG, None)
		self.addCleanup(frappe.flags.pop, run.QUEUED_FLAG, None)
		self.addCleanup(frappe.db.after_commit.reset)

	def commit_callbacks(self) -> list:
		"""Run what the transaction registered for after its commit, as the commit of the save would, with the
		queue replaced; answer the calls that reached the queue."""
		with patch.object(frappe, "enqueue") as enqueue:
			frappe.db.after_commit.run()
		return self.of_the_sync(enqueue)

	def of_the_sync(self, enqueue) -> list:
		"""The calls of the queue that name the job of the sync; a save may queue other things of Frappe."""
		return [call for call in enqueue.call_args_list if call.args[:1] == (run.JOB_METHOD,)]

	def test_saving_a_customer_queues_the_run_for_after_the_commit_and_not_before(self):
		with patch.object(frappe, "enqueue") as enqueue:
			self.customer("Invented Customer That Queues The Run Ltd")
		self.assertEqual(self.of_the_sync(enqueue), [])
		self.assertEqual(self.kimai.requests, [])

		(queued,) = self.commit_callbacks()

		self.assertEqual(queued.args, (run.JOB_METHOD,))
		self.assertEqual(
			queued.kwargs,
			{
				"queue": "short",
				"job_id": run.job_id(self.company),
				"deduplicate": True,
				"company": self.company,
			},
		)
		self.assertEqual(frappe.get_attr(run.JOB_METHOD), run.job)

	def test_several_saves_of_one_transaction_queue_the_run_once(self):
		for number in range(3):
			self.customer(f"Invented Customer Of One Transaction {number}")

		self.assertEqual(len(self.commit_callbacks()), 1)

	def test_the_next_transaction_queues_the_run_again(self):
		self.customer("Invented Customer Of The First Transaction Ltd")
		self.assertEqual(len(self.commit_callbacks()), 1)

		self.customer("Invented Customer Of The Second Transaction Ltd")

		self.assertEqual(len(self.commit_callbacks()), 1)

	def test_a_save_that_notes_nothing_queues_nothing(self):
		self.switch()

		self.customer("Invented Customer Saved While Off Ltd")

		self.assertEqual(self.commit_callbacks(), [])

	def test_a_transaction_rolled_back_queues_nothing_and_the_next_one_queues_again(self):
		self.customer("Invented Customer Of A Rolled Back Save Ltd")

		frappe.db.after_rollback.run()
		frappe.db.after_commit.reset()

		self.assertEqual(self.commit_callbacks(), [])
		self.customer("Invented Customer Saved After The Rollback Ltd")
		self.assertEqual(len(self.commit_callbacks()), 1)

	def test_a_queue_that_cannot_be_reached_does_not_fail_the_commit(self):
		name = self.customer("Invented Customer Of An Unreachable Queue Ltd")

		with patch.object(frappe, "enqueue", side_effect=ConnectionError("invented: no queue")):
			frappe.db.after_commit.run()

		self.assertEqual([note["record"] for note in self.notes()], [name])
		self.assertTrue(any("invented: no queue" in log for log in self.error_logs()))


class SyncCustomerTimesheetTest(FetchCase):
	"""A Timesheet that waits for the mapping of its customer is resolved the moment the sync writes that mapping."""

	marks_after_import = False

	def test_a_timesheet_waiting_for_the_customer_is_mapped_once_the_sync_wrote_the_mapping(self):
		self.kimai.permissions |= DEFAULT_PERMISSIONS | SYNC_PERMISSIONS
		self.unmap("Customer", self.kimai_customer)
		entry = self.entry()
		self.assertIsNone(self.run_fetch().error_code)
		waiting = self.timesheet(entry)
		self.assertEqual((waiting.get(STATE), waiting.get(MISSING_PART)), ("Unmapped", "Customer"))
		# The customer of Kimai carries the name of the customer of ERPNext, as after a person named both alike.
		self.kimai.customer(self.kimai_customer).name = frappe.db.get_value(
			"Customer", self.customer, "customer_name"
		)
		frappe.db.delete(NOTE)
		self.settings(sync_customers=1)
		frappe.get_doc(
			{
				"doctype": "Stempelwerk Release",
				"company": self.company,
				"reference_doctype": "Customer",
				"reference_name": self.customer,
			}
		).insert(ignore_permissions=True)
		frappe.get_doc("Customer", self.customer).save(ignore_permissions=True)

		result = run.run(self.company)

		self.assertEqual(result.adopted, 1)
		self.assertEqual(
			frappe.db.get_value(MAPPING, self.mapping_name("Customer", self.kimai_customer), "target"),
			self.customer,
		)
		resolved = self.timesheet(entry)
		self.assertEqual((resolved.get(STATE), resolved.get(MISSING_PART) or ""), ("Mapped", ""))
		self.assertEqual(resolved.customer, self.customer)
