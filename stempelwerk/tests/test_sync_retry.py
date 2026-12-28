"""A sync that failed in Kimai never stands in the way of a save in ERPNext, stays open in the sync log and is caught
up by the next run; a record that is refused is reported once with its reason and sent again only after a change.

Two things can keep a record from Kimai. An outage, a Kimai that cannot be reached, a server error or a missing
permission, says nothing about the record: its note stays pending, every run tries again, and the scheduler starts
a run in the cadence of the fetch. A refusal is about the record or what it depends on: a name that the app's own
rule or Kimai turns down, a project without a customer, a customer that cannot go to Kimai, several records of
Kimai with its name. Such a note is set to refused with a fingerprint of what was refused; a run looks at it again
without sending and without a line in the log, until what would be sent or what stood in the way has changed.

The fake Kimai keeps every request, so "not sent again" is counted. All data is invented."""

from unittest.mock import patch

import frappe

from stempelwerk import hooks
from stempelwerk.kimai import site
from stempelwerk.kimai.client import ErrorCode, TransportError
from stempelwerk.sync import rules, run
from stempelwerk.tests import fake_kimai, site_data
from stempelwerk.tests.fake_kimai import SYNC_PERMISSIONS
from stempelwerk.tests.test_sync_switch import (
	ALL,
	CUSTOMERS,
	KINDS,
	NOTE,
	OFF,
	PROJECTS,
	RELEASED,
	RELEASED_ONLY,
	SWITCHES,
	SyncSwitchCase,
)

MAPPING = "Kimai Mapping"
LOG = "Kimai Sync Log"
ERROR_LOG = "Error Log"
CRON = "*/15 * * * *"
ROUTES = {"Customer": "/api/customers", "Project": "/api/projects", "Activity": "/api/activities"}
STORES = {"Customer": "customers", "Project": "projects", "Activity": "activities"}
DOCTYPES = {kind: doctype for doctype, kind in KINDS.items()}
ONE_OF_EACH = {"Customer": 1, "Project": 1, "Activity": 1}
# A limit of a Kimai that is stricter than the app's own rule, so a name passes the app and is refused there.
STRICT_NAME_MAX = 24


class SyncRetryCase(SyncSwitchCase):
	"""Every kind switched on, a token that may create all three, and no trace of an earlier run."""

	def setUp(self):
		super().setUp()
		self.kimai.permissions |= SYNC_PERMISSIONS
		frappe.db.delete(MAPPING, {"kind": ["in", list(ROUTES)]})
		frappe.db.delete(LOG)
		frappe.db.delete(ERROR_LOG)
		self.switch(**dict.fromkeys(SWITCHES.values(), ALL))
		self.addCleanup(frappe.cache.delete_value, run.LOCK)
		self.customer_of_projects: tuple[str, int] | None = None

	def mapped_customer(self, name: str) -> tuple[str, int]:
		"""A customer of ERPNext that a person mapped to a customer of Kimai by hand, with no note of its own."""
		customer = site_data.customer(name)
		kimai_id = self.kimai.add_customer(name)
		self.map("Customer", kimai_id, customer)
		frappe.db.delete(NOTE, {"kind": "Customer", "record": customer})
		return customer, kimai_id

	def map(self, kind: str, kimai_id: int, target: str) -> str:
		return (
			frappe.get_doc(
				{
					"doctype": MAPPING,
					"company": self.company,
					"kind": kind,
					"kimai_id": kimai_id,
					"target": target,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def make(self, kind: str, name: str) -> str:
		"""A new record of the kind with this name, saved as a person saves it in the desk. A project belongs to a
		customer that is in Kimai and mapped."""
		if kind == "Customer":
			return site_data.customer(name)
		if kind == "Activity":
			return site_data.activity_type(name)
		if self.customer_of_projects is None:
			self.customer_of_projects = self.mapped_customer("Invented Customer Of Retried Projects Ltd")
		return self.project(name, self.customer_of_projects[0])

	def project(self, name: str, customer: str | None = None, **values) -> str:
		return (
			frappe.get_doc(
				{
					"doctype": "Project",
					"project_name": name,
					"company": self.company,
					"customer": customer,
					**values,
				}
			)
			.insert(ignore_permissions=True, ignore_mandatory=True)
			.name
		)

	def rename(self, kind: str, record: str, name: str) -> str:
		"""Give the record another name, as a person does in the desk, and answer the record it is then. The name
		of an Activity Type is the name of its document, so that one is renamed and saved."""
		if kind == "Activity":
			renamed = frappe.rename_doc("Activity Type", record, name, force=True)
			self.touch("Activity Type", renamed)
			return renamed
		doc = frappe.get_doc(DOCTYPES[kind], record)
		doc.set({"Customer": "customer_name", "Project": "project_name"}[kind], name)
		doc.save(ignore_permissions=True)
		return record

	def one_of_each(self, label: str) -> dict[str, str]:
		customer = site_data.customer(f"Invented {label} Customer Ltd")
		return {
			"Customer": customer,
			"Project": site_data.project(f"Invented {label} Project", customer),
			"Activity": site_data.activity_type(f"Invented {label} Consulting"),
		}

	def held_in_kimai(self) -> dict[str, int]:
		return {kind: len(getattr(self.kimai, store)) for kind, store in STORES.items()}

	def creates(self, kind: str) -> int:
		return self.kimai.counts()[("POST", ROUTES[kind])]

	def logs(self) -> list:
		return [
			frappe.get_doc(LOG, name) for name in frappe.get_all(LOG, pluck="name", order_by="creation asc")
		]

	def details(self, log) -> list[tuple[str, str, str]]:
		return [(row.kind, row.record, row.error_code) for row in log.details]

	def failed(self, result) -> list[tuple[str, str, str]]:
		return [(one.kind, one.record, one.code) for one in result.outcomes if one.result == "failed"]

	def note(self, kind: str, record: str) -> dict:
		(note,) = self.notes(kind=kind, record=record)
		return note

	def states(self) -> list[tuple[str, str, str, str | None]]:
		return [(note["kind"], note["record"], note["state"], note["error_code"]) for note in self.notes()]

	def fail_the_next_create(self, fault) -> None:
		"""Let `fault(fake)` prepare the answer of the next creating request, and of that one alone."""
		answer = self.kimai.transport()
		waiting = [fault]

		def transport(request):
			if request.method == "POST" and waiting:
				waiting.pop()(self.kimai)
			return answer(request)

		hook = patch.object(site, "transport", transport)
		hook.start()
		self.addCleanup(hook.stop)


class SaveWithoutKimaiTest(SyncRetryCase):
	def test_a_save_goes_through_while_kimai_cannot_be_reached_and_asks_it_nothing(self):
		asked: list = []

		def unreachable(request):
			asked.append(request)
			raise TransportError(ErrorCode.UNREACHABLE, "invented: no route to the host")

		with patch.object(site, "transport", unreachable):
			records = self.one_of_each("Saved Without Kimai")
			for kind, record in records.items():
				self.touch(DOCTYPES[kind], record)

		for kind, record in records.items():
			self.assertTrue(frappe.db.exists(DOCTYPES[kind], record))
		self.assertEqual(asked, [])
		self.assertEqual(
			self.states(), [(kind, record, "Pending", None) for kind, record in sorted(records.items())]
		)


class CaughtUpTest(SyncRetryCase):
	def test_records_that_failed_at_an_unreachable_kimai_stay_open_in_the_log_and_the_next_run_sends_them(
		self,
	):
		records = self.one_of_each("Caught Up")
		self.kimai.fail_next(ErrorCode.UNREACHABLE)

		self.scheduled()

		(log,) = self.logs()
		self.assertEqual((log.status, log.error_code, log.records_failed), ("Failed", "unreachable", 1))
		self.assertEqual(self.details(log), [("Customer", records["Customer"], "unreachable")])
		self.assertTrue(log.details[0].text.strip())
		# All three still wait, and the log says how many; the one the run got to carries the reason on its note.
		self.assertEqual(log.records_open, 3)
		self.assertEqual(
			self.states(),
			[
				("Activity", records["Activity"], "Pending", None),
				("Customer", records["Customer"], "Pending", "unreachable"),
				("Project", records["Project"], "Pending", None),
			],
		)
		self.assertEqual(self.held_in_kimai(), {"Customer": 0, "Project": 0, "Activity": 0})

		self.scheduled()

		self.assertEqual(self.held_in_kimai(), ONE_OF_EACH)
		self.assertEqual(self.notes(), [])
		second = self.logs()[1]
		self.assertEqual(
			(second.status, second.records_created, second.records_failed, second.records_open),
			("Success", 3, 0, 0),
		)

	def test_a_record_kimai_answered_with_a_server_error_is_sent_again_by_the_next_run(self):
		for kind in ROUTES:
			with self.subTest(kind=kind):
				record = self.make(kind, f"Invented {kind} Behind A Server Error")
				self.fail_the_next_create(lambda fake: fake.answer_next(500))

				first = run.run_locked(self.company)

				self.assertEqual(self.failed(first), [(kind, record, "server_error")])
				self.assertEqual(self.states(), [(kind, record, "Pending", "server_error")])
				self.assertEqual(self.creates(kind), 1)

				second = run.run_locked(self.company)

				self.assertEqual(self.failed(second), [])
				self.assertEqual(second.created, 1)
				self.assertEqual(self.creates(kind), 2)
				self.assertEqual(self.notes(), [])

	def test_a_record_behind_a_missing_permission_is_tried_by_every_run_until_it_is_granted(self):
		record = self.make("Customer", "Invented Customer Waiting For A Permission Ltd")
		self.kimai.revoke("create_customer")

		for _ in range(2):
			result = run.run_locked(self.company)
			self.assertEqual(self.failed(result), [("Customer", record, "permission_missing")])
		self.assertEqual(self.creates("Customer"), 2)
		self.assertEqual(self.states(), [("Customer", record, "Pending", "permission_missing")])
		self.assertEqual(len(self.logs()), 2)

		self.kimai.grant("create_customer")
		run.run_locked(self.company)

		self.assertEqual(self.held_in_kimai()["Customer"], 1)
		self.assertEqual(self.notes(), [])


class OpenInTheLogTest(SyncRetryCase):
	def test_the_log_has_a_counter_of_the_records_that_still_wait(self):
		field = frappe.get_meta(LOG).get_field("records_open")

		self.assertEqual((field.fieldtype, field.label, field.read_only), ("Int", "Still open", 1))

	def test_a_run_that_leaves_nothing_behind_counts_none_and_a_refused_record_counts_as_open(self):
		self.make("Customer", "Invented Customer That Goes Through Ltd")
		refused = self.make("Customer", "X")

		run.run_locked(self.company)

		(log,) = self.logs()
		self.assertEqual((log.records_created, log.records_failed, log.records_open), (1, 1, 1))
		self.assertEqual(self.states(), [("Customer", refused, "Refused", "name_too_short")])


class ScheduledTest(SyncRetryCase):
	def test_the_scheduler_calls_the_run_of_the_sync_in_the_cadence_of_the_fetch(self):
		self.assertEqual(
			hooks.scheduler_events,
			{"cron": {CRON: ["stempelwerk.kimai.fetch.scheduled", "stempelwerk.sync.run.scheduled"]}},
		)
		self.assertEqual(frappe.get_attr("stempelwerk.sync.run.scheduled"), run.scheduled)

	def test_the_scheduled_run_sends_what_is_noted_and_writes_its_record(self):
		self.one_of_each("Scheduled")

		self.assertIsNone(self.scheduled())

		self.assertEqual(self.held_in_kimai(), ONE_OF_EACH)
		(log,) = self.logs()
		self.assertEqual((log.status, log.records_created), ("Success", 3))
		self.assertFalse(frappe.cache.lock(run.lock_key(self.company)).locked())

	def test_with_every_kind_switched_off_the_scheduled_run_does_nothing(self):
		self.one_of_each("Scheduled While Off")
		self.switch()

		with patch.object(run, "run") as worked:
			self.scheduled()

		worked.assert_not_called()
		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.logs(), [])
		self.assertEqual(len(self.notes()), 3)

	def test_without_a_note_the_scheduled_run_does_nothing(self):
		with patch.object(run, "run") as worked:
			self.scheduled()

		worked.assert_not_called()
		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.logs(), [])

	def test_a_scheduled_run_that_finds_the_lock_held_does_nothing(self):
		self.one_of_each("Scheduled Behind A Lock")
		lock = frappe.cache.lock(run.lock_key(self.company), timeout=60, blocking=False)
		self.assertTrue(lock.acquire())
		self.addCleanup(lambda: lock.locked() and lock.release())

		self.scheduled()

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.logs(), [])


class RefusedByTheNameRuleTest(SyncRetryCase):
	"""A name of one character: the app's own rule turns it down before anything is sent."""

	def reported_once_and_sent_after_a_change(self, kind: str) -> None:
		record = self.make(kind, "X")

		first = run.run_locked(self.company)

		self.assertEqual(self.failed(first), [(kind, record, "name_too_short")])
		(log,) = self.logs()
		self.assertEqual((log.status, log.records_failed, log.records_open), ("Partial", 1, 1))
		self.assertEqual(self.details(log), [(kind, record, "name_too_short")])
		self.assertIn("2 characters", log.details[0].text)
		refused = self.note(kind, record)
		self.assertEqual((refused["state"], refused["error_code"]), ("Refused", "name_too_short"))
		self.assertRegex(refused["sent_fingerprint"], r"\A[0-9a-f]{64}\Z")

		# Neither a later run nor a save that changes nothing reports it again.
		run.run_locked(self.company)
		self.touch(DOCTYPES[kind], record)
		again = run.run_locked(self.company)

		self.assertEqual(self.failed(again), [])
		self.assertEqual(len(self.logs()), 1)
		self.assertEqual(self.note(kind, record)["sent_fingerprint"], refused["sent_fingerprint"])
		self.assertEqual(self.note(kind, record)["state"], "Refused")

		# Another name that does not fit is another refusal, reported anew.
		record = self.rename(kind, record, "Y")
		changed = run.run_locked(self.company)

		self.assertEqual(self.failed(changed), [(kind, record, "name_too_short")])
		self.assertEqual(len(self.logs()), 2)
		self.assertNotEqual(self.note(kind, record)["sent_fingerprint"], refused["sent_fingerprint"])
		self.assertEqual(self.kimai.requests, [])

		record = self.rename(kind, record, f"Invented {kind} With A Fitting Name")
		sent = run.run_locked(self.company)

		self.assertEqual((sent.created, self.failed(sent)), (1, []))
		self.assertEqual(self.held_in_kimai()[kind], 1)
		self.assertEqual(self.creates(kind), 1)
		self.assertEqual(self.notes(), [])
		self.assertEqual(self.logs()[-1].records_open, 0)

	def test_a_customer(self):
		self.reported_once_and_sent_after_a_change("Customer")

	def test_a_project(self):
		self.reported_once_and_sent_after_a_change("Project")

	def test_an_activity_type(self):
		self.reported_once_and_sent_after_a_change("Activity")


class RefusedByKimaiTest(SyncRetryCase):
	"""A name the app lets through and Kimai turns down, here a Kimai with a shorter limit: the refusal is Kimai's
	answer 400 with the errors of its form."""

	def setUp(self):
		super().setUp()
		limit = patch.object(fake_kimai, "NAME_MAX", STRICT_NAME_MAX)
		limit.start()
		self.addCleanup(limit.stop)

	def reported_once_and_sent_after_a_change(self, kind: str) -> None:
		long_name = f"Invented {kind} With A Name Kimai Finds Too Long"
		record = self.make(kind, long_name)
		customer = self.customer_of_projects[1] if kind == "Project" else None

		first = run.run_locked(self.company)

		self.assertEqual(self.failed(first), [(kind, record, "record_refused")])
		self.assertEqual((self.creates(kind), len(getattr(self.kimai, STORES[kind]))), (1, 0))
		(log,) = self.logs()
		self.assertEqual((log.status, log.records_failed, log.records_open), ("Partial", 1, 1))
		self.assertEqual(self.details(log), [(kind, record, "record_refused")])
		# The reason is the one Kimai gave.
		self.assertIn("too long", log.details[0].text)
		self.assertIn(str(STRICT_NAME_MAX), log.details[0].text)
		refused = self.note(kind, record)
		self.assertEqual((refused["state"], refused["error_code"]), ("Refused", "record_refused"))
		sent = rules.fingerprint(rules.payload(kind, long_name, visible=True, customer=customer))
		if kind == "Project":
			# Of a project the note keeps what the mapping of its customer said as well: Kimai refuses a project
			# for its customer too, and a change there makes the project due again.
			held = frappe.db.get_value(
				"Kimai Mapping", {"kind": "Customer", "kimai_id": customer}, "sent_fingerprint"
			)
			sent = rules.refusal_fingerprint(kind, "record_refused", {"sent": sent, "customer": [held, 0]})
		self.assertEqual(refused["sent_fingerprint"], sent)

		# Neither a later run nor a save that changes nothing sends it again.
		run.run_locked(self.company)
		self.touch(DOCTYPES[kind], record)
		again = run.run_locked(self.company)

		self.assertEqual(self.failed(again), [])
		self.assertEqual(self.creates(kind), 1)
		self.assertEqual(len(self.logs()), 1)
		self.assertEqual(self.note(kind, record)["state"], "Refused")

		# A change is sent, and refused anew while it still does not fit.
		record = self.rename(kind, record, f"Invented {kind} With Another Name Too Long")
		changed = run.run_locked(self.company)

		self.assertEqual(self.failed(changed), [(kind, record, "record_refused")])
		self.assertEqual(self.creates(kind), 2)
		self.assertEqual(len(self.logs()), 2)

		record = self.rename(kind, record, f"Invented Short {kind}")
		sent = run.run_locked(self.company)

		self.assertEqual((sent.created, self.failed(sent)), (1, []))
		self.assertEqual((self.creates(kind), len(getattr(self.kimai, STORES[kind]))), (3, 1))
		self.assertEqual(self.notes(), [])

	def test_a_customer(self):
		self.reported_once_and_sent_after_a_change("Customer")

	def test_a_project(self):
		self.reported_once_and_sent_after_a_change("Project")

	def test_an_activity_type(self):
		self.reported_once_and_sent_after_a_change("Activity")

	def test_the_error_log_holds_nothing_of_a_refusal(self):
		self.make("Customer", "Invented Customer With A Name Kimai Finds Too Long")

		run.run_locked(self.company)

		self.assertEqual(frappe.get_all(ERROR_LOG), [])


class RefusedForWhatItDependsOnTest(SyncRetryCase):
	"""Refusals whose cause lies beside the record: they are reported once, looked at again by every run without a
	line in the log, and sent as soon as the cause is gone, whoever took it away."""

	def silent(self) -> None:
		"""Two more runs report nothing and leave the log as it is."""
		logs = len(self.logs())
		for _ in range(2):
			self.assertEqual(self.failed(run.run_locked(self.company)), [])
		self.assertEqual(len(self.logs()), logs)

	def test_a_project_without_a_customer_waits_for_its_customer_and_no_other_save(self):
		name = self.project("Invented Project Waiting For A Customer")

		first = run.run_locked(self.company)

		self.assertEqual(self.failed(first), [("Project", name, "project_without_customer")])
		self.assertEqual(self.states(), [("Project", name, "Refused", "project_without_customer")])
		self.touch("Project", name)
		self.silent()
		self.assertEqual(self.kimai.requests, [])

		customer, kimai_customer = self.mapped_customer("Invented Customer Given To A Project Ltd")
		doc = frappe.get_doc("Project", name)
		doc.customer = customer
		doc.save(ignore_permissions=True)
		sent = run.run_locked(self.company)

		self.assertEqual(sent.created, 1)
		(project,) = self.kimai.projects.values()
		self.assertEqual(project.customer, kimai_customer)
		self.assertEqual(self.notes(), [])

	def test_a_project_behind_the_switched_off_customers_is_sent_once_the_settings_send_customers(self):
		customer = site_data.customer("Invented Customer Behind The Switch Ltd")
		self.switch(**{CUSTOMERS: OFF, PROJECTS: ALL})
		frappe.db.delete(NOTE)
		name = self.project("Invented Project Behind The Switch", customer)

		first = run.run_locked(self.company)

		self.assertEqual(self.failed(first), [("Project", name, "customer_switched_off")])
		self.assertEqual(self.states(), [("Project", name, "Refused", "customer_switched_off")])
		self.silent()
		self.assertEqual(self.kimai.requests, [])

		# No save of the project and none of the customer: the settings alone change.
		self.switch(**{CUSTOMERS: RELEASED_ONLY, PROJECTS: ALL})
		sent = run.run_locked(self.company)

		self.assertEqual(sent.created, 2)
		self.assertEqual((len(self.kimai.customers), len(self.kimai.projects)), (1, 1))
		self.assertEqual(self.notes(), [])

	def test_a_project_behind_the_switched_off_customers_is_sent_once_its_customer_is_mapped_by_hand(self):
		customer = site_data.customer("Invented Customer Mapped Later Ltd")
		self.switch(**{CUSTOMERS: OFF, PROJECTS: ALL})
		frappe.db.delete(NOTE)
		name = self.project("Invented Project Of A Customer Mapped Later", customer)
		run.run_locked(self.company)
		self.silent()

		kimai_customer = self.kimai.add_customer("Invented Customer Mapped Later Ltd")
		self.map("Customer", kimai_customer, customer)
		sent = run.run_locked(self.company)

		self.assertEqual(sent.created, 1)
		(project,) = self.kimai.projects.values()
		self.assertEqual(
			(project.name, project.customer),
			(frappe.db.get_value("Project", name, "project_name"), kimai_customer),
		)
		self.assertEqual(self.notes(), [])

	def test_a_project_of_a_disabled_customer_is_sent_once_the_customer_is_in_use_again(self):
		customer = site_data.customer("Invented Customer Disabled For A While Ltd")
		name = self.project("Invented Project Of A Customer Disabled For A While", customer)
		frappe.db.set_value("Customer", customer, "disabled", 1)
		frappe.db.delete(NOTE, {"kind": "Customer"})

		first = run.run_locked(self.company)

		self.assertEqual(self.failed(first), [("Project", name, "customer_disabled")])
		self.assertEqual(self.states(), [("Project", name, "Refused", "customer_disabled")])
		self.silent()
		self.assertEqual(self.kimai.requests, [])

		# Written past the form, so the customer is not noted and the project not saved: the run finds it out.
		frappe.db.set_value("Customer", customer, "disabled", 0)
		sent = run.run_locked(self.company)

		self.assertEqual(sent.created, 2)
		self.assertEqual(self.notes(), [])

	def test_a_project_of_a_customer_mapped_twice_is_sent_once_one_mapping_is_left(self):
		customer, _ = self.mapped_customer("Invented Customer Mapped Twice For A While Ltd")
		second = self.map(
			"Customer", self.kimai.add_customer("Invented Second Customer Mapped For A While Ltd"), customer
		)
		name = self.project("Invented Project Of A Customer Mapped Twice", customer)

		first = run.run_locked(self.company)

		self.assertEqual(self.failed(first), [("Project", name, "customer_ambiguous")])
		self.assertEqual(self.states(), [("Project", name, "Refused", "customer_ambiguous")])
		self.silent()

		frappe.delete_doc(MAPPING, second, ignore_permissions=True, force=True)
		sent = run.run_locked(self.company)

		self.assertEqual(sent.created, 1)
		self.assertEqual(self.notes(), [])

	def test_a_record_with_several_namesakes_in_kimai_is_taken_over_once_one_is_left(self):
		for kind in ("Customer", "Activity"):
			with self.subTest(kind=kind):
				add = {"Customer": self.kimai.add_customer, "Activity": self.kimai.add_activity}[kind]
				label = f"Invented {kind} With Namesakes"
				first_id, second_id = add(label), add(label)
				record = self.make(kind, label)

				first = run.run_locked(self.company)

				self.assertEqual(self.failed(first), [(kind, record, "ambiguous_name")])
				self.assertEqual(self.states(), [(kind, record, "Refused", "ambiguous_name")])
				self.silent()
				self.assertEqual(self.creates(kind), 0)

				getattr(self.kimai, STORES[kind])[second_id].name = f"{label} Renamed In Kimai"
				sent = run.run_locked(self.company)

				self.assertEqual((sent.adopted, sent.created), (1, 0))
				self.assertEqual(
					frappe.db.get_value(MAPPING, {"kind": kind, "target": record}, "kimai_id"), first_id
				)
				self.assertEqual(self.notes(), [])

	def test_a_project_behind_a_refused_customer_is_reported_once_with_it_and_sent_once_the_customer_fits(
		self,
	):
		customer = site_data.customer("X")
		name = self.project("Invented Project Behind A Badly Named Customer", customer)

		first = run.run_locked(self.company)

		self.assertEqual(
			self.failed(first),
			[("Customer", customer, "name_too_short"), ("Project", name, "customer_not_synced")],
		)
		self.assertEqual(
			self.states(),
			[
				("Customer", customer, "Refused", "name_too_short"),
				("Project", name, "Refused", "customer_not_synced"),
			],
		)
		self.silent()
		self.assertEqual(self.kimai.requests, [])

		self.rename("Customer", customer, "Invented Customer With A Fitting Name At Last Ltd")
		sent = run.run_locked(self.company)

		self.assertEqual((sent.created, self.failed(sent)), (2, []))
		self.assertEqual(self.notes(), [])

	def test_a_released_customer_without_a_note_that_was_refused_is_not_sent_again_until_it_changes(self):
		"""The customer was released past its save and has no note of its own; its refusal is
		kept all the same, so the project behind it does not send it again with every run."""
		limit = patch.object(fake_kimai, "NAME_MAX", STRICT_NAME_MAX)
		limit.start()
		self.addCleanup(limit.stop)
		self.switch(**{CUSTOMERS: RELEASED_ONLY, PROJECTS: RELEASED_ONLY})
		customer = site_data.customer("Invented Unnoted Customer With A Name Too Long Ltd")
		self.give_release("Customer", customer)
		# A name of the project that fits the shorter limit, so only the customer is refused.
		name = self.project("Invented Released Work", customer, **{RELEASED: 1})
		self.assertEqual([(note["kind"], note["record"]) for note in self.notes()], [("Project", name)])

		first = run.run_locked(self.company)

		self.assertEqual(
			self.failed(first),
			[("Customer", customer, "record_refused"), ("Project", name, "customer_not_synced")],
		)
		self.assertEqual(self.creates("Customer"), 1)
		self.silent()
		self.assertEqual(self.creates("Customer"), 1)

		self.rename("Customer", customer, "Invented Short Customer")
		sent = run.run_locked(self.company)

		self.assertEqual((sent.created, self.failed(sent)), (2, []))
		self.assertEqual((self.creates("Customer"), self.creates("Project")), (2, 1))
		self.assertEqual(self.notes(), [])

	def test_a_refused_record_that_meets_an_outage_stays_refused_and_is_not_reported_again(self):
		self.kimai.add_customer("Invented Customer With A Namesake And An Outage Ltd")
		self.kimai.add_customer("Invented Customer With A Namesake And An Outage Ltd")
		record = self.make("Customer", "Invented Customer With A Namesake And An Outage Ltd")
		run.run_locked(self.company)
		self.assertEqual(self.states(), [("Customer", record, "Refused", "ambiguous_name")])

		self.kimai.fail_next(ErrorCode.TIMEOUT)
		outage = run.run_locked(self.company)

		# The outage is reported; the note keeps the refusal it holds.
		self.assertEqual(self.failed(outage), [("Customer", record, "timeout")])
		self.assertEqual(self.states(), [("Customer", record, "Refused", "ambiguous_name")])

		back = run.run_locked(self.company)

		self.assertEqual(self.failed(back), [])
		self.assertEqual(self.states(), [("Customer", record, "Refused", "ambiguous_name")])
		self.assertEqual(len(self.logs()), 2)
