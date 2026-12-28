"""A Customer, a Project or an Activity Type that has its mapping and is deleted in ERPNext: its record of Kimai
is afterwards hidden, its mapping is removed, and the delete in ERPNext is not held up by either.

The delete notes the Kimai id on a note of its own, which outlives the record, and takes the mapping away before
Frappe looks for what still links to the record. Nothing is ever deleted in Kimai. What ERPNext itself refuses, a
record that other documents still name, stays refused, and then nothing of the app's is changed. All data is
invented."""

import frappe

from stempelwerk.kimai import site
from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.test_sync_switch import ALL, NOTE, OFF, SWITCHES
from stempelwerk.tests.test_sync_update import DOCTYPES, MAPPING, STORES, SyncedCase


class DeletedCase(SyncedCase):
	def delete(self, kind: str, record: str) -> None:
		"""Delete a record as the desk does, with Frappe's check of what links to it."""
		frappe.delete_doc(DOCTYPES[kind], record, ignore_permissions=True)

	def hide_notes(self) -> list[tuple[str, str, int, str]]:
		return [
			(note["kind"], note["record"], note["kimai_id"], note["action"])
			for note in self.notes()
			if note["action"] == "Hide"
		]


class DeletedTest(DeletedCase):
	def test_a_deleted_record_of_each_kind_is_hidden_in_kimai_and_its_mapping_is_removed(self):
		records = self.synced("Deleted")
		ids = {kind: self.kimai_id(kind, record) for kind, record in records.items()}
		before = self.count()

		# The project first: ERPNext keeps a customer that a project still names.
		for kind in ("Activity", "Project", "Customer"):
			self.delete(kind, records[kind])

		for kind, record in records.items():
			with self.subTest(kind=kind, step="deleted"):
				self.assertFalse(frappe.db.exists(DOCTYPES[kind], record))
				self.assertFalse(frappe.db.exists(MAPPING, {"kind": kind, "kimai_id": ids[kind]}))
		self.assertEqual(
			self.hide_notes(), [(kind, records[kind], ids[kind], "Hide") for kind in sorted(records)]
		)
		# The delete itself asks Kimai nothing.
		self.assertEqual(self.kimai.requests, [])

		result = run.run_locked(self.company)

		for kind, kimai_id in ids.items():
			with self.subTest(kind=kind, step="hidden"):
				self.assertFalse(getattr(self.kimai, STORES[kind])[kimai_id].visible)
		self.assertEqual(self.count(), before)
		self.assertEqual(self.methods(), {"PATCH"})
		self.assertEqual(len(self.kimai.requests), 3)
		self.assertEqual(
			self.outcomes(result), [(kind, record, "hidden", None) for kind, record in records.items()]
		)
		self.assertEqual((result.hidden, result.open), (3, 0))
		self.assertEqual(self.notes(), [])

	def test_hiding_a_deleted_record_sends_visible_alone_and_keeps_its_name_in_kimai(self):
		records = self.synced("Deleted Keeps Name")
		held = self.held("Activity", records["Activity"])
		bodies = self.bodies()

		self.delete("Activity", records["Activity"])
		run.run(self.company)

		self.assertEqual(bodies, [{"visible": False}])
		self.assertEqual((held.name, held.visible), ("Invented Deleted Keeps Name Consulting", False))

	def test_a_record_with_a_note_of_a_change_that_is_deleted_leaves_the_note_to_hide_alone(self):
		records = self.synced("Deleted While Noted")
		kimai_id = self.kimai_id("Activity", records["Activity"])
		self.touch("Activity Type", records["Activity"])

		self.delete("Activity", records["Activity"])

		self.assertEqual(
			[(note["kind"], note["record"], note["kimai_id"], note["action"]) for note in self.notes()],
			[("Activity", records["Activity"], kimai_id, "Hide")],
		)

	def test_a_record_of_the_same_name_made_after_the_delete_is_a_new_record_of_kimai(self):
		records = self.synced("Deleted And Made Anew")
		old = self.kimai_id("Activity", records["Activity"])
		self.delete("Activity", records["Activity"])

		again = site_data.activity_type(records["Activity"])
		result = run.run(self.company)

		self.assertEqual(
			sorted(self.outcomes(result)),
			[("Activity", again, "adopted", None), ("Activity", again, "skipped", "mapped_again")],
		)
		# The record of the name that no mapping names any more is taken over first, and what was noted to hide it
		# is dropped for a record that stands for one of ERPNext again.
		self.assertEqual(self.kimai_id("Activity", again), old)
		self.assertTrue(self.kimai.activities[old].visible)
		self.assertEqual(len(self.kimai.activities), 1)
		self.assertEqual(self.notes(), [])

	def test_a_record_several_records_of_kimai_are_mapped_to_hides_each_of_them(self):
		records = self.synced("Deleted Mapped Twice")
		first = self.kimai_id("Activity", records["Activity"])
		second = self.kimai.add_activity("Invented Second Record Of One Activity")
		frappe.get_doc(
			{
				"doctype": MAPPING,
				"company": self.company,
				"kind": "Activity",
				"kimai_id": second,
				"target": records["Activity"],
			}
		).insert(ignore_permissions=True)

		self.delete("Activity", records["Activity"])
		result = run.run(self.company)

		self.assertEqual(result.hidden, 2)
		self.assertEqual(
			(self.kimai.activities[first].visible, self.kimai.activities[second].visible), (False, False)
		)
		self.assertEqual(frappe.db.count(MAPPING, {"kind": "Activity"}), 0)

	def bodies(self) -> list[dict]:
		"""The bodies of the requests that change something, collected from now on."""
		import json
		from unittest.mock import patch

		from stempelwerk.kimai import site

		answer = self.kimai.transport()
		seen: list[dict] = []

		def transport(request):
			if request.body is not None:
				seen.append(json.loads(request.body))
			return answer(request)

		hook = patch.object(site, "transport", transport)
		hook.start()
		self.addCleanup(hook.stop)
		return seen


class NotHeldUpTest(DeletedCase):
	def test_the_mapping_does_not_hold_the_delete_up_and_frappe_names_no_kimai_mapping(self):
		records = self.synced("Not Held Up")

		# Without force: Frappe's own check of the links runs, and finds no Kimai Mapping.
		self.delete("Activity", records["Activity"])

		self.assertFalse(frappe.db.exists("Activity Type", records["Activity"]))

	def test_a_record_erpnext_itself_keeps_is_not_deleted_and_nothing_of_the_app_changes(self):
		records = self.synced("Kept By ERPNext")
		kimai_id = self.kimai_id("Customer", records["Customer"])
		frappe.db.savepoint("stempelwerk_test_refused_delete")

		# The project still names the customer, so ERPNext refuses.
		with self.assertRaises(frappe.LinkExistsError):
			self.delete("Customer", records["Customer"])
		# What a request does with the error: everything it wrote is taken back.
		frappe.db.rollback(save_point="stempelwerk_test_refused_delete")

		self.assertTrue(frappe.db.exists("Customer", records["Customer"]))
		self.assertEqual(self.kimai_id("Customer", records["Customer"]), kimai_id)
		self.assertEqual(self.notes(), [])

	def test_with_the_kind_switched_off_the_delete_is_as_before_the_sync(self):
		records = self.synced("Deleted While Off")
		self.switch(**{**dict.fromkeys(SWITCHES.values(), ALL), SWITCHES["Activity Type"]: OFF})

		with self.assertRaises(frappe.LinkExistsError):
			self.delete("Activity", records["Activity"])

		self.assertTrue(frappe.db.exists("Activity Type", records["Activity"]))
		self.assertTrue(self.kimai_id("Activity", records["Activity"]))
		self.assertEqual(self.notes(), [])
		self.assertEqual(self.kimai.requests, [])

	def test_a_record_without_a_mapping_is_deleted_without_a_note(self):
		activity = site_data.activity_type("Invented Never Sent And Deleted Consulting")
		self.assertEqual(len(self.notes()), 1)

		self.delete("Activity", activity)
		result = run.run(self.company)

		self.assertEqual(self.notes(), [])
		self.assertEqual(self.outcomes(result), [])
		self.assertEqual(self.kimai.requests, [])


class TimesheetsOfADeletedMappingTest(DeletedCase):
	def test_removing_the_mapping_is_the_mapping_codes_own_delete_which_resolves_the_open_drafts_again(self):
		from unittest.mock import patch

		from stempelwerk.mapping import site as mapping_site

		records = self.synced("Deleted With Drafts")
		kimai_id = self.kimai_id("Activity", records["Activity"])

		with patch.object(mapping_site, "apply_mapping", wraps=mapping_site.apply_mapping) as applied:
			self.delete("Activity", records["Activity"])

		# KimaiMapping.after_delete: the drafts that named this Kimai activity are resolved against the table
		# without the row, and so become Unmapped; a submitted Timesheet is marked stale by the same code.
		applied.assert_called_once_with(self.company, "Activity", kimai_id)


class HideFailsTest(DeletedCase):
	def test_a_hide_kimai_does_not_answer_stays_noted_and_the_next_run_sends_it(self):
		records = self.synced("Hide Outage")
		kimai_id = self.kimai_id("Activity", records["Activity"])
		self.delete("Activity", records["Activity"])
		self.kimai.fail_next()

		first = run.run(self.company)

		self.assertEqual(self.outcomes(first), [("Activity", records["Activity"], "failed", "unreachable")])
		self.assertEqual(
			[(note["action"], note["state"], note["error_code"]) for note in self.notes()],
			[("Hide", "Pending", "unreachable")],
		)

		second = run.run(self.company)

		self.assertEqual(self.outcomes(second), [("Activity", records["Activity"], "hidden", None)])
		self.assertFalse(self.kimai.activities[kimai_id].visible)
		self.assertEqual(self.notes(), [])

	def test_a_hide_without_the_permission_names_it_and_stays_noted(self):
		records = self.synced("Hide Refused")
		self.delete("Activity", records["Activity"])
		self.kimai.revoke("edit_activity")

		result = run.run(self.company)

		self.assertEqual(
			self.outcomes(result), [("Activity", records["Activity"], "failed", "permission_missing")]
		)
		self.assertIn("edit_activity", result.outcomes[0].text)
		self.assertEqual(len(self.hide_notes()), 1)

	def test_a_record_kimai_no_longer_has_either_leaves_nothing_to_hide(self):
		records = self.synced("Hide Gone")
		del self.kimai.activities[self.kimai_id("Activity", records["Activity"])]
		self.delete("Activity", records["Activity"])

		result = run.run(self.company)

		self.assertEqual(
			self.outcomes(result), [("Activity", records["Activity"], "skipped", "kimai_record_gone")]
		)
		self.assertEqual(self.notes(), [])
		self.assertNotIn("POST", self.methods())

	def test_with_the_kind_switched_off_after_the_delete_nothing_is_sent_and_the_note_waits(self):
		records = self.synced("Hide While Off")
		kimai_id = self.kimai_id("Activity", records["Activity"])
		self.delete("Activity", records["Activity"])
		self.switch(**{**dict.fromkeys(SWITCHES.values(), ALL), SWITCHES["Activity Type"]: OFF})

		result = run.run(self.company)

		self.assertEqual(
			self.outcomes(result), [("Activity", records["Activity"], "skipped", "switched_off")]
		)
		self.assertEqual(self.kimai.requests, [])
		self.assertTrue(self.kimai.activities[kimai_id].visible)
		self.assertEqual(len(self.hide_notes()), 1)

	def test_a_note_to_hide_is_named_after_the_record_of_kimai_and_nobody_writes_one_by_hand(self):
		records = self.synced("Hide Note")
		kimai_id = self.kimai_id("Activity", records["Activity"])
		self.delete("Activity", records["Activity"])

		(name,) = frappe.get_all(NOTE, pluck="name")
		again = frappe.get_doc(
			{
				"doctype": NOTE,
				"company": self.company,
				"connection_id": site.connection(self.company).connection_id,
				"kind": "Activity",
				"record": "Invented Other Name",
				"kimai_id": kimai_id,
				"action": "Hide",
			}
		)
		again.insert(ignore_permissions=True, ignore_if_duplicate=True)

		self.assertEqual(frappe.get_all(NOTE, pluck="name"), [name])
