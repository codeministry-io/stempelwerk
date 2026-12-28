"""A record of ERPNext never becomes two records of Kimai: not when it is saved twice, not when the run comes
twice, not when two runs meet, and not when a run stops between the create in Kimai and the mapping on the site.

Each case is asked of a customer, a project and an activity type, and what is counted are the records the fake Kimai
holds and the creating requests it received. Two runs at once are shown three ways: with the lock held by another,
with a second run that starts in the same thread while the first one waits for the answer of Kimai, and with a
second run in a thread of its own at that very moment. No test waits for a clock.

A record saved again while a run works on it keeps its note: the run read the values before that save, so the save
is a change Kimai has not seen. All data is invented."""

import threading
from unittest.mock import patch

import frappe
from frappe.utils.background_jobs import JobTimeoutException

from stempelwerk.kimai import site
from stempelwerk.mapping import site as mapping_site
from stempelwerk.sync import reconcile, run
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import SYNC_PERMISSIONS
from stempelwerk.tests.test_reconcile import out_of_use
from stempelwerk.tests.test_sync_switch import ALL, KINDS, NOTE, RELEASED_ONLY, SWITCHES, SyncSwitchCase

MAPPING = "Kimai Mapping"
LOG = "Kimai Sync Log"
ERROR_LOG = "Error Log"
# The route of each kind in Kimai and the name of the fake's records of it.
ROUTES = {"Customer": "/api/customers", "Project": "/api/projects", "Activity": "/api/activities"}
STORES = {"Customer": "customers", "Project": "projects", "Activity": "activities"}
DOCTYPES = {kind: doctype for doctype, kind in KINDS.items()}
# A field of each DocType and the value a person gives it in the desk while a run is at work.
CHANGES = {
	"Customer": ("customer_name", "Invented Customer Changed Meanwhile Ltd"),
	"Project": ("project_name", "Invented Project Changed Meanwhile"),
	"Activity": ("costing_rate", 12),
}
ONE_OF_EACH = {"Customer": 1, "Project": 1, "Activity": 1}


class NoDuplicatesCase(SyncSwitchCase):
	"""Every kind switched on, a token that may create all three, and no trace of an earlier run."""

	def setUp(self):
		super().setUp()
		self.kimai.permissions |= SYNC_PERMISSIONS
		frappe.db.delete(MAPPING, {"kind": ["in", list(ROUTES)]})
		frappe.db.delete(LOG)
		frappe.db.delete(ERROR_LOG)
		self.switch(**dict.fromkeys(SWITCHES.values(), ALL))
		self.addCleanup(frappe.cache.delete_value, run.LOCK)

	def one_of_each(self, label: str) -> dict[str, str]:
		"""A customer, a project of that customer and an activity type, each saved as a person saves it in the
		desk: the kind and the name of each."""
		customer = site_data.customer(f"Invented {label} Customer Ltd")
		return {
			"Customer": customer,
			"Project": site_data.project(f"Invented {label} Project", customer),
			"Activity": site_data.activity_type(f"Invented {label} Consulting"),
		}

	def held_in_kimai(self) -> dict[str, int]:
		"""How many records of each kind the fake Kimai holds."""
		return {kind: len(getattr(self.kimai, store)) for kind, store in STORES.items()}

	def creates(self) -> dict[str, int]:
		"""How many creating requests of each kind reached the fake Kimai."""
		counts = self.kimai.counts()
		return {kind: counts[("POST", route)] for kind, route in ROUTES.items()}

	def mapped(self) -> dict[str, list[str]]:
		"""The records of ERPNext the mappings of each kind name."""
		return {
			kind: frappe.get_all(MAPPING, filters={"kind": kind}, pluck="target", order_by="target asc")
			for kind in ROUTES
		}

	def noted(self) -> list[tuple[str, str]]:
		return [(note["kind"], note["record"]) for note in self.notes()]

	def during_the_create(self, action) -> None:
		"""Call `action(kind)` once per kind at the moment the first create of that kind has reached Kimai and is
		not answered yet: the run that sent it is in the middle of its work on that record."""
		answer = self.kimai.transport()
		kinds = {route: kind for kind, route in ROUTES.items()}
		seen: set[str] = set()

		def transport(request):
			route = "/api/" + request.url.split("/api/", 1)[1].split("?", 1)[0]
			if request.method == "POST" and route in kinds and route not in seen:
				seen.add(route)
				action(kinds[route])
			return answer(request)

		hook = patch.object(site, "transport", transport)
		hook.start()
		self.addCleanup(hook.stop)


class SavedTwiceTest(NoDuplicatesCase):
	def test_a_record_saved_several_times_before_the_run_has_one_note_and_is_created_once(self):
		records = self.one_of_each("Saved Thrice")
		for kind, record in records.items():
			self.touch(DOCTYPES[kind], record)
			self.touch(DOCTYPES[kind], record)
		self.assertEqual(self.noted(), sorted(records.items()))

		run.run_locked(self.company)

		self.assertEqual(self.held_in_kimai(), ONE_OF_EACH)
		self.assertEqual(self.creates(), ONE_OF_EACH)
		self.assertEqual(self.mapped(), {kind: [record] for kind, record in records.items()})
		self.assertEqual(self.notes(), [])

	def test_a_record_saved_again_after_the_run_is_not_created_a_second_time(self):
		records = self.one_of_each("Saved After The Run")
		run.run_locked(self.company)

		for _ in range(2):
			for kind, record in records.items():
				self.touch(DOCTYPES[kind], record)
			run.run_locked(self.company)

		self.assertEqual(self.held_in_kimai(), ONE_OF_EACH)
		self.assertEqual(self.creates(), ONE_OF_EACH)
		self.assertEqual(self.mapped(), {kind: [record] for kind, record in records.items()})


class RunTwiceTest(NoDuplicatesCase):
	def test_a_second_and_a_third_run_create_nothing(self):
		records = self.one_of_each("Run Thrice")

		for _ in range(3):
			run.run_locked(self.company)

		self.assertEqual(self.held_in_kimai(), ONE_OF_EACH)
		self.assertEqual(self.creates(), ONE_OF_EACH)
		self.assertEqual(self.mapped(), {kind: [record] for kind, record in records.items()})

	def test_a_run_after_the_note_came_back_by_hand_creates_nothing(self):
		"""A note for a record that is mapped already, as a save after the run leaves it, or two workers that
		both read the note before either was done."""
		records = self.one_of_each("Noted Again")
		run.run_locked(self.company)
		for kind, record in records.items():
			frappe.get_doc({"doctype": NOTE, "kind": kind, "record": record}).insert(
				ignore_permissions=True, ignore_if_duplicate=True
			)

		run.run_locked(self.company)

		self.assertEqual(self.held_in_kimai(), ONE_OF_EACH)
		self.assertEqual(self.creates(), ONE_OF_EACH)


class TwoRunsAtOnceTest(NoDuplicatesCase):
	def test_a_run_that_finds_the_lock_held_sends_nothing_and_the_next_one_creates_each_record_once(self):
		records = self.one_of_each("Behind A Held Lock")
		lock = frappe.cache.lock(run.lock_key(self.company), timeout=60, blocking=False)
		self.assertTrue(lock.acquire())
		self.addCleanup(lambda: lock.locked() and lock.release())

		self.assertIsNone(run.run_locked(self.company))
		run.job(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.noted(), sorted(records.items()))

		lock.release()
		run.run_locked(self.company)

		self.assertEqual(self.held_in_kimai(), ONE_OF_EACH)
		self.assertEqual(self.creates(), ONE_OF_EACH)

	def test_a_second_run_that_starts_while_the_first_one_creates_a_record_does_nothing(self):
		self.one_of_each("Of Two Runs At Once")
		second: list = []
		self.during_the_create(lambda kind: second.append(run.run_locked(self.company)))

		first = run.run_locked(self.company)

		self.assertEqual(second, [None, None, None])
		self.assertEqual(first.created, 3)
		self.assertEqual(self.held_in_kimai(), ONE_OF_EACH)
		self.assertEqual(self.creates(), ONE_OF_EACH)
		self.assertFalse(frappe.cache.lock(run.lock_key(self.company)).locked())

	def test_a_second_run_in_a_thread_of_its_own_does_nothing_while_the_first_one_creates_a_record(self):
		"""A worker of its own: another thread with its own connection to the database and to the cache, started
		and awaited at the moment the first run waits for Kimai. It finds the lock held; without the lock it would
		answer a result of its own, an empty one, as it cannot see what this test has not committed."""
		self.one_of_each("Of Two Workers")
		site_name = frappe.local.site
		# The worker cannot see the connection either, which this test has not committed; it knows it from here.
		known = site.connection(self.company)
		hook = patch.object(site, "connection", lambda company: known)
		hook.start()
		self.addCleanup(hook.stop)
		answers: list = []

		def worker() -> None:
			frappe.init(site_name)
			frappe.connect()
			try:
				answers.append(run.run_locked(self.company))
			except Exception as error:
				answers.append(error)
			finally:
				frappe.destroy()

		def second_worker(kind: str) -> None:
			thread = threading.Thread(target=worker)
			thread.start()
			thread.join(timeout=60)
			self.assertFalse(thread.is_alive())

		self.during_the_create(second_worker)

		first = run.run_locked(self.company)

		self.assertEqual(answers, [None, None, None])
		self.assertEqual(first.created, 3)
		self.assertEqual(self.held_in_kimai(), ONE_OF_EACH)
		self.assertEqual(self.creates(), ONE_OF_EACH)


class StoppedBetweenCreateAndMappingTest(NoDuplicatesCase):
	def stopping(self, kind: str, error: Exception):
		"""The mapping code as it is, but for the records of one kind, where it raises: Kimai holds the record by
		then, and the site does not get to write its mapping."""
		real = mapping_site.write_synced

		def write(company, written_kind, kimai_id, kimai_name, target):
			if written_kind == kind:
				raise error
			return real(company, written_kind, kimai_id, kimai_name, target)

		return patch.object(mapping_site, "write_synced", side_effect=write)

	def test_the_next_run_takes_the_record_over_instead_of_creating_a_second_one(self):
		for kind in ROUTES:
			with self.subTest(kind=kind):
				record = self.one_of_each(f"Stopped At The {kind}")[kind]
				with self.stopping(kind, RuntimeError("invented crash")):
					run.run_locked(self.company)
				before = len(getattr(self.kimai, STORES[kind]))
				creates = self.creates()[kind]
				self.assertNotIn(record, self.mapped()[kind])
				self.assertIn((kind, record), self.noted())

				result = run.run_locked(self.company)

				self.assertEqual(len(getattr(self.kimai, STORES[kind])), before)
				self.assertEqual(self.creates()[kind], creates)
				self.assertIn(record, self.mapped()[kind])
				self.assertIn(
					(kind, record, "adopted"), [(one.kind, one.record, one.result) for one in result.outcomes]
				)
				self.assertEqual(self.notes(), [])

	def test_a_job_the_queue_stopped_there_leaves_no_second_record_either(self):
		for kind in ROUTES:
			with self.subTest(kind=kind):
				record = self.one_of_each(f"Timed Out At The {kind}")[kind]
				timeout = JobTimeoutException("Task exceeded maximum timeout value (300 seconds)")
				with self.stopping(kind, timeout), self.assertRaises(JobTimeoutException):
					run.job(self.company)
				before = len(getattr(self.kimai, STORES[kind]))
				creates = self.creates()[kind]
				self.assertNotIn(record, self.mapped()[kind])

				run.job(self.company)

				self.assertEqual(len(getattr(self.kimai, STORES[kind])), before)
				self.assertEqual(self.creates()[kind], creates)
				self.assertIn(record, self.mapped()[kind])
				self.assertEqual(self.notes(), [])

	def test_after_all_of_it_each_record_of_erpnext_is_one_record_of_kimai(self):
		records = self.one_of_each("Stopped Everywhere")
		for kind in ROUTES:
			with self.stopping(kind, RuntimeError("invented crash")):
				run.run_locked(self.company)
		run.run_locked(self.company)

		self.assertEqual(self.held_in_kimai(), ONE_OF_EACH)
		self.assertEqual(self.creates(), ONE_OF_EACH)
		self.assertEqual(self.mapped(), {kind: [record] for kind, record in records.items()})


class SavedDuringTheRunTest(NoDuplicatesCase):
	def change(self, kind: str, record: str) -> None:
		"""Change the record and save it, as a person does in the desk while the run is at work."""
		doc = frappe.get_doc(DOCTYPES[kind], record)
		doc.set(*CHANGES[kind])
		doc.save(ignore_permissions=True)

	def test_a_record_saved_while_the_run_sends_it_keeps_its_note(self):
		"""The run read the note and the values of the record before the save. Kimai holds the record as it was;
		the note of the save is what tells a later run that there is something newer."""
		records = self.one_of_each("Saved During The Run")
		self.during_the_create(lambda kind: self.change(kind, records[kind]))

		result = run.run_locked(self.company)

		self.assertEqual(result.created, 3)
		self.assertEqual(self.mapped(), {kind: [record] for kind, record in records.items()})
		self.assertEqual(
			[(note["kind"], note["record"], note["state"]) for note in self.notes()],
			[(kind, record, "Pending") for kind, record in sorted(records.items())],
		)

		run.run_locked(self.company)

		self.assertEqual(self.held_in_kimai(), ONE_OF_EACH)
		self.assertEqual(self.creates(), ONE_OF_EACH)

	def test_a_record_saved_before_the_run_took_its_note_leaves_none_behind(self):
		records = self.one_of_each("Saved Before The Run")
		for kind, record in records.items():
			self.change(kind, record)

		run.run_locked(self.company)

		self.assertEqual(self.notes(), [])
		self.assertEqual(self.held_in_kimai(), ONE_OF_EACH)

	def test_every_save_of_a_noted_record_is_counted_on_its_note(self):
		"""What the run holds against the note before it takes it away: a number that every save raises."""
		records = self.one_of_each("Counted")
		first = {(note.kind, note.record): note.changes for note in frappe.get_all(NOTE, fields=["*"])}

		for kind, record in records.items():
			self.touch(DOCTYPES[kind], record)

		second = {(note.kind, note.record): note.changes for note in frappe.get_all(NOTE, fields=["*"])}
		self.assertEqual(set(first), set(records.items()))
		for key, count in first.items():
			self.assertEqual(second[key], count + 1)


class ChangedAfterTheCreateTest(NoDuplicatesCase):
	def test_a_record_changed_and_renamed_after_its_create_stays_one_record_of_kimai(self):
		records = self.one_of_each("Changed Later")
		run.run(self.company)
		held, created = self.held_in_kimai(), self.creates()

		frappe.db.set_value(
			"Customer", records["Customer"], "customer_name", "Invented Changed Later Name Ltd"
		)
		frappe.db.set_value("Project", records["Project"], "project_name", "Invented Changed Later Name")
		for kind, record in records.items():
			for _ in range(2):
				self.touch(DOCTYPES[kind], record)
		activity = frappe.rename_doc(
			"Activity Type", records["Activity"], "Invented Changed Later Consulting Two", force=True
		)
		first = run.run(self.company)
		for kind, record in {**records, "Activity": activity}.items():
			self.touch(DOCTYPES[kind], record)
		second = run.run(self.company)

		self.assertEqual(first.updated, 3)
		self.assertEqual((second.updated, second.created, second.adopted), (0, 0, 0))
		self.assertEqual(self.held_in_kimai(), held)
		self.assertEqual(self.creates(), created)
		self.assertEqual({kind: len(targets) for kind, targets in self.mapped().items()}, held)
		self.assertEqual(self.noted(), [])

	def test_a_record_hidden_and_shown_again_stays_one_record_of_kimai(self):
		records = self.one_of_each("Hidden Later")
		run.run(self.company)
		held, created = self.held_in_kimai(), self.creates()
		out_of_use = {"Customer": ("disabled", 1, 0), "Project": ("is_active", "No", "Yes")}
		out_of_use["Activity"] = out_of_use["Customer"]

		counted = []
		for step in (1, 2):
			for kind, record in records.items():
				frappe.db.set_value(DOCTYPES[kind], record, out_of_use[kind][0], out_of_use[kind][step])
				self.touch(DOCTYPES[kind], record)
			result = run.run(self.company)
			counted.append((result.hidden, result.updated, result.created, result.adopted))

		self.assertEqual(counted, [(3, 0, 0, 0), (0, 3, 0, 0)])
		self.assertEqual(self.held_in_kimai(), held)
		self.assertEqual(self.creates(), created)
		self.assertEqual(self.noted(), [])

	def test_a_deleted_record_is_hidden_once_and_never_made_anew_in_kimai(self):
		records = self.one_of_each("Deleted Later")
		run.run(self.company)
		held, created = self.held_in_kimai(), self.creates()

		frappe.delete_doc("Activity Type", records["Activity"], ignore_permissions=True)
		frappe.delete_doc("Project", records["Project"], ignore_permissions=True)
		first = run.run(self.company)
		second = run.run(self.company)

		self.assertEqual((first.hidden, first.created, second.hidden, second.created), (2, 0, 0, 0))
		self.assertEqual(self.held_in_kimai(), held)
		self.assertEqual(self.creates(), created)
		self.assertEqual(self.mapped(), {"Customer": [records["Customer"]], "Project": [], "Activity": []})
		self.assertEqual(self.noted(), [])

	def test_a_record_kept_back_while_create_is_off_is_created_once_when_it_is_on(self):
		self.switch(**dict.fromkeys(SWITCHES.values(), ALL), sync_create=0)
		self.one_of_each("Created Later")
		for _ in range(2):
			run.run(self.company)
		self.assertEqual(self.held_in_kimai(), {"Customer": 0, "Project": 0, "Activity": 0})

		self.switch(**dict.fromkeys(SWITCHES.values(), ALL), sync_create=1)
		for _ in range(2):
			run.run(self.company)

		self.assertEqual(self.held_in_kimai(), {"Customer": 1, "Project": 1, "Activity": 1})
		self.assertEqual(self.creates(), {"Customer": 1, "Project": 1, "Activity": 1})
		self.assertEqual(self.noted(), [])

	def test_a_release_taken_away_and_set_again_leaves_one_record_of_kimai(self):
		self.switch(**dict.fromkeys(SWITCHES.values(), RELEASED_ONLY))
		records = self.one_of_each("Released And Not")
		doctypes = {"Customer": "Customer", "Project": "Project", "Activity": "Activity Type"}
		for released in (1, 0, 1, 0, 1):
			for kind, record in records.items():
				(self.give_release if released else self.take_release)(doctypes[kind], record)
				frappe.get_doc(doctypes[kind], record).save(ignore_permissions=True)
			for _ in range(2):
				run.run(self.company)

		self.assertEqual(self.held_in_kimai(), {"Customer": 1, "Project": 1, "Activity": 1})
		self.assertEqual(self.creates(), {"Customer": 1, "Project": 1, "Activity": 1})
		self.assertEqual(self.noted(), [])


class ReconciliationTest(NoDuplicatesCase):
	"""The reconciliation and the run beside each other: whichever comes first, a record of ERPNext is one record of
	Kimai."""

	def setUp(self):
		super().setUp()
		out_of_use()

	def test_a_reconciliation_twice_and_a_run_behind_it_create_each_record_once(self):
		records = self.one_of_each("Reconciled Before The Run")

		reconcile.carry_out(self.company)
		reconcile.carry_out(self.company)
		run.run_locked(self.company)

		self.assertEqual(self.held_in_kimai(), ONE_OF_EACH)
		self.assertEqual(self.creates(), ONE_OF_EACH)
		self.assertEqual(self.mapped(), {kind: [record] for kind, record in records.items()})
		self.assertEqual(self.notes(), [])

	def test_a_reconciliation_behind_a_run_creates_nothing(self):
		records = self.one_of_each("Reconciled After The Run")
		run.run_locked(self.company)

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, result.created), (0, 0))
		self.assertEqual(self.held_in_kimai(), ONE_OF_EACH)
		self.assertEqual(self.creates(), ONE_OF_EACH)
		self.assertEqual(self.mapped(), {kind: [record] for kind, record in records.items()})

	def test_a_reconciliation_maps_what_a_run_that_stopped_before_the_mapping_left_in_kimai(self):
		records = self.one_of_each("Reconciled After A Stop")
		timeout = JobTimeoutException("Task exceeded maximum timeout value (300 seconds)")
		with (
			patch.object(mapping_site, "write_synced", side_effect=timeout),
			self.assertRaises(JobTimeoutException),
		):
			run.job(self.company)
		self.assertEqual(self.held_in_kimai()["Customer"], 1)

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, result.created), (1, 2))
		self.assertEqual(self.held_in_kimai(), ONE_OF_EACH)
		self.assertEqual(self.creates(), ONE_OF_EACH)
		self.assertEqual(self.mapped(), {kind: [record] for kind, record in records.items()})

	def test_a_reconciliation_that_stops_before_the_mapping_is_made_good_by_the_next_one(self):
		records = self.one_of_each("Reconciled And Stopped")
		with patch.object(mapping_site, "write_synced", side_effect=RuntimeError("invented stop")):
			reconcile.carry_out(self.company)
		self.assertEqual(self.mapped(), {"Customer": [], "Project": [], "Activity": []})

		reconcile.carry_out(self.company)

		self.assertEqual(self.held_in_kimai(), ONE_OF_EACH)
		self.assertEqual(self.creates(), ONE_OF_EACH)
		self.assertEqual(self.mapped(), {kind: [record] for kind, record in records.items()})
