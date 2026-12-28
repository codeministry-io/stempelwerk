"""A Customer, a Project or an Activity Type that has its mapping and is renamed, or changed in what the sync
sends, is afterwards changed on the record of Kimai its mapping names, and no second record arises there.

What the sync sends is the name, whether Kimai shows the record and, for a project, its customer. A save that
changes none of these sends nothing, a rename keeps the mapping and takes the note along, a project moved to another
customer moves in Kimai with its time entries, and a mapped record that Kimai no longer has is reported and never
created anew. All data is invented."""

import frappe

from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import SYNC_PERMISSIONS
from stempelwerk.tests.test_sync_switch import ALL, NOTE, OFF, SWITCHES, SyncSwitchCase

MAPPING = "Kimai Mapping"
LOG = "Kimai Sync Log"
ERROR_LOG = "Error Log"
# The store of the fake Kimai and the route of each kind.
STORES = {"Customer": "customers", "Project": "projects", "Activity": "activities"}
DOCTYPES = {"Customer": "Customer", "Project": "Project", "Activity": "Activity Type"}
NAME_FIELDS = {"Customer": "customer_name", "Project": "project_name", "Activity": "activity_type"}


class SyncedCase(SyncSwitchCase):
	"""Every kind switched on, a token that may create and change all three, and no trace of an earlier run."""

	def setUp(self):
		super().setUp()
		self.kimai.permissions |= SYNC_PERMISSIONS
		frappe.db.delete(MAPPING, {"kind": ["in", list(STORES)]})
		frappe.db.delete(LOG)
		frappe.db.delete(ERROR_LOG)
		self.switch(**dict.fromkeys(SWITCHES.values(), ALL))
		self.addCleanup(frappe.cache.delete_value, run.LOCK)

	def synced(self, label: str) -> dict[str, str]:
		"""A customer, a project of it and an activity type that a run sent to Kimai: the record of each kind. The
		requests of that run are forgotten, so a test reads only what came after."""
		customer = site_data.customer(f"Invented {label} Customer Ltd")
		records = {
			"Customer": customer,
			"Project": site_data.project(f"Invented {label} Project", customer),
			"Activity": site_data.activity_type(f"Invented {label} Consulting"),
		}
		self.assertEqual([one.result for one in run.run(self.company).outcomes], ["created"] * 3)
		self.assertEqual(self.notes(), [])
		self.kimai.requests.clear()
		return records

	def kimai_id(self, kind: str, record: str) -> int:
		return frappe.db.get_value(MAPPING, {"kind": kind, "target": record}, "kimai_id")

	def held(self, kind: str, record: str):
		"""The record of the fake Kimai that the mapping of a record of ERPNext names."""
		return getattr(self.kimai, STORES[kind])[self.kimai_id(kind, record)]

	def count(self) -> dict[str, int]:
		return {kind: len(getattr(self.kimai, store)) for kind, store in STORES.items()}

	def sent(self) -> list[tuple[str, str]]:
		return [(request.method, request.route) for request in self.kimai.requests]

	def methods(self) -> set[str]:
		return {request.method for request in self.kimai.requests}

	def outcomes(self, result) -> list[tuple[str, str, str, str | None]]:
		return [(one.kind, one.record, one.result, one.code) for one in result.outcomes]

	def set(self, kind: str, record: str, **values) -> None:
		"""Change fields of a record and save it, as a person does in the desk."""
		doc = frappe.get_doc(DOCTYPES[kind], record)
		doc.update(values)
		doc.save(ignore_permissions=True)

	def rename(self, kind: str, record: str, new: str) -> str:
		return frappe.rename_doc(DOCTYPES[kind], record, new, force=True, rebuild_search=False)


class ChangedNameTest(SyncedCase):
	def test_a_changed_name_of_each_kind_is_on_the_mapped_record_and_no_second_one_arises(self):
		records = self.synced("Renamed")
		ids = {kind: self.kimai_id(kind, record) for kind, record in records.items()}
		before = self.count()

		self.set("Customer", records["Customer"], customer_name="Invented Name After Customer Ltd")
		self.set("Project", records["Project"], project_name="Invented Name After Project")
		records["Activity"] = self.rename("Activity", records["Activity"], "Invented Name After Consulting")
		result = run.run_locked(self.company)

		wanted = {
			"Customer": "Invented Name After Customer Ltd",
			"Project": "Invented Name After Project",
			"Activity": "Invented Name After Consulting",
		}
		for kind, record in records.items():
			with self.subTest(kind=kind):
				self.assertEqual(self.kimai_id(kind, record), ids[kind])
				self.assertEqual(self.held(kind, record).name, wanted[kind])
				self.assertEqual(
					frappe.db.get_value(MAPPING, {"kind": kind, "target": record}, "kimai_name"), wanted[kind]
				)
		self.assertEqual(self.count(), before)
		self.assertEqual(self.methods(), {"PATCH"})
		self.assertEqual(len(self.kimai.requests), 3)
		self.assertEqual([one[2:] for one in self.outcomes(result)], [("updated", None)] * 3)
		self.assertEqual((result.updated, result.created, result.failed), (3, 0, 0))
		self.assertEqual(self.notes(), [])
		(log,) = frappe.get_all(LOG, fields=["records_updated", "records_created", "records_failed"])
		self.assertEqual((log.records_updated, log.records_created, log.records_failed), (3, 0, 0))

	def test_a_save_that_changes_nothing_of_what_is_sent_sends_nothing_and_leaves_no_note(self):
		records = self.synced("Saved Unchanged")
		frappe.db.delete(LOG)

		for kind, record in records.items():
			self.touch(DOCTYPES[kind], record)
		self.set("Customer", records["Customer"], website="https://changed.example.com")
		self.assertEqual(len(self.notes()), 3)
		result = run.run_locked(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual([one[2:] for one in self.outcomes(result)], [("skipped", "unchanged")] * 3)
		self.assertEqual(self.notes(), [])
		self.assertEqual(result.open, 0)
		self.assertEqual(frappe.db.count(LOG), 0)

	def test_the_mapping_keeps_the_fingerprint_of_what_kimai_holds_and_only_the_app_writes_it(self):
		records = self.synced("Fingerprinted")

		field = frappe.get_meta(MAPPING).get_field("sent_fingerprint")
		self.assertEqual((field.fieldtype, field.read_only, field.no_copy), ("Data", 1, 1))
		for kind, record in records.items():
			with self.subTest(kind=kind):
				stored = frappe.db.get_value(MAPPING, {"kind": kind, "target": record}, "sent_fingerprint")
				self.assertRegex(stored, r"^[0-9a-f]{64}$")

	def test_a_record_mapped_by_hand_is_brought_to_the_name_of_erpnext_by_its_first_save_alone(self):
		customer = site_data.customer("Invented Hand Mapped Customer Ltd")
		kimai_id = self.kimai.add_customer("Invented Other Name In Kimai")
		frappe.get_doc(
			{
				"doctype": MAPPING,
				"company": self.company,
				"kind": "Customer",
				"kimai_id": kimai_id,
				"target": customer,
			}
		).insert(ignore_permissions=True)
		frappe.db.delete(NOTE)

		self.touch("Customer", customer)
		first = run.run(self.company)
		self.touch("Customer", customer)
		second = run.run(self.company)

		self.assertEqual(self.kimai.customers[kimai_id].name, "Invented Hand Mapped Customer Ltd")
		self.assertEqual(self.sent(), [("PATCH", "/api/customers/{id}")])
		self.assertEqual(self.outcomes(first), [("Customer", customer, "updated", None)])
		self.assertEqual(self.outcomes(second), [("Customer", customer, "skipped", "unchanged")])
		self.assertEqual(len(self.kimai.customers), 1)


class RenamedTest(SyncedCase):
	def test_rename_doc_moves_the_target_of_the_mapping_and_the_note_follows_the_new_name(self):
		records = self.synced("Renamed Document")
		ids = {kind: self.kimai_id(kind, record) for kind, record in records.items()}
		before = self.count()
		for kind, record in records.items():
			self.touch(DOCTYPES[kind], record)

		renamed = {
			kind: self.rename(kind, record, f"Invented New Document Name {kind}")
			for kind, record in records.items()
		}

		for kind, record in renamed.items():
			with self.subTest(kind=kind):
				self.assertEqual(self.kimai_id(kind, record), ids[kind])
				self.assertFalse(frappe.db.exists(MAPPING, {"kind": kind, "target": records[kind]}))
		self.assertEqual(
			sorted((note["kind"], note["record"]) for note in self.notes()),
			sorted((kind, record) for kind, record in renamed.items()),
		)
		self.assertEqual(self.kimai.requests, [])

		result = run.run(self.company)

		self.assertEqual(self.count(), before)
		self.assertNotIn("POST", self.methods())
		self.assertEqual(result.failed, 0)
		self.assertEqual(self.notes(), [])
		for kind, record in renamed.items():
			with self.subTest(kind=kind):
				# The name Kimai shows is the name a person reads in ERPNext, whatever the rename did to it.
				self.assertEqual(
					self.held(kind, record).name,
					frappe.db.get_value(DOCTYPES[kind], record, NAME_FIELDS[kind]),
				)
		self.assertEqual(
			self.held("Activity", renamed["Activity"]).name, "Invented New Document Name Activity"
		)

	def test_a_rename_of_a_record_without_a_note_notes_it_and_one_of_a_kind_switched_off_does_not(self):
		records = self.synced("Renamed Unnoted")

		activity = self.rename("Activity", records["Activity"], "Invented Renamed Unnoted Consulting Two")
		self.assertEqual([(note["kind"], note["record"]) for note in self.notes()], [("Activity", activity)])

		self.touch("Customer", records["Customer"])
		self.switch(**{**dict.fromkeys(SWITCHES.values(), ALL), SWITCHES["Customer"]: OFF})
		customer = self.rename("Customer", records["Customer"], "Invented Renamed While Off Ltd")

		self.assertEqual(self.notes(kind="Customer"), [])
		self.assertTrue(self.kimai_id("Customer", customer))
		self.assertEqual(self.kimai.requests, [])


class MovedProjectTest(SyncedCase):
	def test_a_project_moved_to_another_customer_moves_in_kimai_with_its_entries(self):
		records = self.synced("Moved")
		project = self.held("Project", records["Project"])
		entry = self.kimai.add_entry(project=project.id)
		other = site_data.customer("Invented Next Customer Of A Project Ltd")
		run.run(self.company)
		self.kimai.requests.clear()

		self.set("Project", records["Project"], customer=other)
		result = run.run(self.company)

		self.assertEqual(project.customer, self.kimai_id("Customer", other))
		self.assertEqual(self.kimai.entry(entry).project, project.id)
		self.assertEqual(self.sent(), [("PATCH", "/api/projects/{id}")])
		self.assertEqual(self.outcomes(result), [("Project", records["Project"], "updated", None)])
		self.assertEqual(len(self.kimai.projects), 1)

	def test_a_customer_kimai_does_not_hold_yet_goes_ahead_of_the_project_that_moves_to_it(self):
		records = self.synced("Moved Ahead")
		other = site_data.customer("Invented Unsent Customer Of A Project Ltd")
		frappe.db.delete(NOTE)
		self.kimai.requests.clear()

		self.set("Project", records["Project"], customer=other)
		result = run.run(self.company)

		self.assertEqual(
			self.outcomes(result),
			[("Customer", other, "created", None), ("Project", records["Project"], "updated", None)],
		)
		self.assertEqual(self.held("Project", records["Project"]).customer, self.kimai_id("Customer", other))
		self.assertEqual(len(self.kimai.projects), 1)

	def test_a_move_under_a_customer_kimai_hides_is_refused_once_and_the_project_stays_where_it_was(self):
		records = self.synced("Moved Hidden")
		other = site_data.customer("Invented Hidden Customer Of A Project Ltd")
		run.run(self.company)
		self.kimai.customers[self.kimai_id("Customer", other)].visible = False
		before = self.held("Project", records["Project"]).customer
		self.kimai.requests.clear()

		self.set("Project", records["Project"], customer=other)
		first = run.run(self.company)
		second = run.run(self.company)

		self.assertEqual(self.outcomes(first), [("Project", records["Project"], "failed", "record_refused")])
		self.assertEqual(
			self.outcomes(second), [("Project", records["Project"], "skipped", "refused_unchanged")]
		)
		self.assertEqual(self.sent(), [("PATCH", "/api/projects/{id}")])
		self.assertEqual(self.held("Project", records["Project"]).customer, before)
		self.assertEqual([note["state"] for note in self.notes()], ["Refused"])


class GoneInKimaiTest(SyncedCase):
	def test_a_mapped_record_kimai_no_longer_has_is_reported_once_and_never_created_anew(self):
		records = self.synced("Gone")
		gone = {kind: self.kimai_id(kind, record) for kind, record in records.items()}
		del self.kimai.activities[gone["Activity"]]
		del self.kimai.projects[gone["Project"]]
		del self.kimai.customers[gone["Customer"]]

		self.set("Customer", records["Customer"], customer_name="Invented Gone Renamed Customer Ltd")
		self.set("Project", records["Project"], project_name="Invented Gone Renamed Project")
		records["Activity"] = self.rename("Activity", records["Activity"], "Invented Gone Renamed Consulting")
		first = run.run_locked(self.company)
		requests = len(self.kimai.requests)
		second = run.run_locked(self.company)

		self.assertEqual(
			self.outcomes(first),
			[(kind, record, "failed", "kimai_record_gone") for kind, record in records.items()],
		)
		self.assertEqual(self.count(), {"Customer": 0, "Project": 0, "Activity": 0})
		self.assertNotIn("POST", self.methods())
		self.assertEqual(
			[(note["state"], note["error_code"]) for note in self.notes()],
			[("Refused", "kimai_record_gone")] * 3,
		)
		# The mapping stays: it still says which record of Kimai this one was.
		for kind, record in records.items():
			self.assertEqual(self.kimai_id(kind, record), gone[kind])
		# Looked at again, the same refusal says nothing and asks Kimai nothing.
		self.assertEqual([one[2:] for one in self.outcomes(second)], [("skipped", "refused_unchanged")] * 3)
		self.assertEqual(len(self.kimai.requests), requests)
		(log,) = [frappe.get_doc(LOG, name) for name in frappe.get_all(LOG, pluck="name")]
		self.assertEqual(log.records_failed, 3)
		self.assertEqual({detail.error_code for detail in log.details}, {"kimai_record_gone"})
		self.assertTrue(all("no longer exists" in detail.text for detail in log.details))

	def test_a_404_for_a_record_the_list_of_kimai_still_holds_leaves_the_note_pending(self):
		records = self.synced("Not Gone")
		self.set("Customer", records["Customer"], customer_name="Invented Not Gone Renamed Customer Ltd")
		self.kimai.answer_next(404)

		first = run.run(self.company)
		second = run.run(self.company)

		self.assertEqual(self.outcomes(first), [("Customer", records["Customer"], "failed", "not_found")])
		self.assertEqual(self.outcomes(second), [("Customer", records["Customer"], "updated", None)])
		self.assertEqual(
			self.held("Customer", records["Customer"]).name, "Invented Not Gone Renamed Customer Ltd"
		)
		self.assertEqual(len(self.kimai.customers), 1)

	def test_a_404_while_the_list_cannot_be_read_either_leaves_the_note_pending(self):
		records = self.synced("Wrong Address")
		self.set("Customer", records["Customer"], customer_name="Invented Wrong Address Renamed Ltd")
		self.kimai.answer_next(404)
		self.kimai.answer_next(404)

		result = run.run(self.company)

		self.assertEqual(self.outcomes(result), [("Customer", records["Customer"], "failed", "not_found")])
		self.assertEqual([note["state"] for note in self.notes()], ["Pending"])


class FailedChangeTest(SyncedCase):
	def test_a_change_kimai_does_not_answer_stays_noted_and_the_next_run_sends_it(self):
		records = self.synced("Outage")
		self.set("Customer", records["Customer"], customer_name="Invented Outage Renamed Customer Ltd")
		self.set("Project", records["Project"], project_name="Invented Outage Renamed Project")
		self.kimai.fail_next()

		first = run.run(self.company)

		self.assertEqual(self.outcomes(first), [("Customer", records["Customer"], "failed", "unreachable")])
		self.assertEqual(first.stopped, "unreachable")
		self.assertEqual(
			[(note["kind"], note["state"], note["error_code"]) for note in self.notes()],
			[("Customer", "Pending", "unreachable"), ("Project", "Pending", None)],
		)

		second = run.run(self.company)

		self.assertEqual([one[2] for one in self.outcomes(second)], ["updated", "updated"])
		self.assertEqual(
			self.held("Customer", records["Customer"]).name, "Invented Outage Renamed Customer Ltd"
		)
		self.assertEqual(self.notes(), [])

	def test_a_name_kimai_refuses_is_reported_once_and_sent_again_after_a_change(self):
		records = self.synced("Refused Name")
		self.kimai.revoke("edit_activity")
		self.set("Customer", records["Customer"], customer_name="Invented Refused = Customer Ltd")
		activity = self.rename("Activity", records["Activity"], "Invented Refused Name Consulting Two")

		first = run.run(self.company)
		second = run.run(self.company)

		self.assertEqual(
			self.outcomes(first),
			[
				("Customer", records["Customer"], "failed", "name_forbidden_character"),
				("Activity", activity, "failed", "permission_missing"),
			],
		)
		self.assertIn("edit_activity", first.outcomes[1].text)
		self.assertEqual(self.outcomes(second)[0][2:], ("skipped", "refused_unchanged"))
		self.assertEqual(
			self.held("Customer", records["Customer"]).name, "Invented Refused Name Customer Ltd"
		)

		self.kimai.grant("edit_activity")
		self.set("Customer", records["Customer"], customer_name="Invented Accepted Customer Ltd")
		third = run.run(self.company)

		self.assertEqual([one[2] for one in self.outcomes(third)], ["updated", "updated"])
		self.assertEqual(self.held("Customer", records["Customer"]).name, "Invented Accepted Customer Ltd")

	def test_a_change_without_an_address_in_the_settings_ends_the_run_and_stays_noted(self):
		records = self.synced("Unconfigured")
		self.set("Customer", records["Customer"], customer_name="Invented Unconfigured Renamed Ltd")
		frappe.db.set_value("Kimai Connection", self.company, "kimai_url", "")

		result = run.run(self.company)

		self.assertEqual(
			self.outcomes(result), [("Customer", records["Customer"], "failed", "not_configured")]
		)
		self.assertEqual(result.stopped, "not_configured")
		self.assertEqual(self.kimai.requests, [])

	def test_a_record_that_several_records_of_kimai_are_mapped_to_changes_none_of_them(self):
		records = self.synced("Mapped Twice")
		second = self.kimai.add_customer("Invented Second Record Of One Customer")
		frappe.get_doc(
			{
				"doctype": MAPPING,
				"company": self.company,
				"kind": "Customer",
				"kimai_id": second,
				"target": records["Customer"],
			}
		).insert(ignore_permissions=True)
		frappe.db.delete(NOTE)

		self.set("Customer", records["Customer"], customer_name="Invented Mapped Twice Renamed Ltd")
		first = run.run(self.company)
		again = run.run(self.company)

		self.assertEqual(
			self.outcomes(first), [("Customer", records["Customer"], "failed", "mapped_ambiguous")]
		)
		self.assertEqual(
			self.outcomes(again), [("Customer", records["Customer"], "skipped", "refused_unchanged")]
		)
		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.kimai.customers[second].name, "Invented Second Record Of One Customer")
