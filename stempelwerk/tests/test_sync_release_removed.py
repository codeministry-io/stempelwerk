"""The visibility in Kimai of a record that has its mapping follows its release for the connection: taken back, the
record is hidden in Kimai and stays mapped, and released again it is shown again. With the kind off nothing is sent.

The release of a customer is its own: a released project neither brings its customer to Kimai nor keeps one shown
whose release was taken back. All data is invented."""

import frappe

from stempelwerk import api
from stempelwerk.sync import hooks as sync_hooks
from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.test_sync_switch import OFF, RELEASED, RELEASED_ONLY, SWITCHES
from stempelwerk.tests.test_sync_update import DOCTYPES, MAPPING, SyncedCase

FIELD = RELEASED


class ReleaseCase(SyncedCase):
	def modes(self, mode: str, **others) -> None:
		self.switch(**{**dict.fromkeys(SWITCHES.values(), mode), **others})

	def released(self, label: str) -> dict[str, str]:
		"""A customer, a project of it and an activity type, each released, that a run sent to Kimai while only
		released records go."""
		self.modes(RELEASED_ONLY)
		customer = site_data.customer(f"Invented {label} Customer Ltd")
		records = {
			"Customer": customer,
			"Project": site_data.project(f"Invented {label} Project", customer),
			"Activity": site_data.activity_type(f"Invented {label} Consulting"),
		}
		for kind, record in records.items():
			self.set(kind, record, **{FIELD: 1})
		self.assertEqual([one.result for one in run.run(self.company).outcomes], ["created"] * 3)
		self.kimai.requests.clear()
		return records

	def visible(self, records: dict[str, str]) -> list[bool]:
		return [self.held(kind, record).visible for kind, record in records.items()]


class ReleaseRemovedTest(ReleaseCase):
	def test_a_record_of_each_kind_whose_release_is_taken_away_is_hidden_stays_mapped_and_is_shown_again(
		self,
	):
		records = self.released("Unreleased")
		ids = {kind: self.kimai_id(kind, record) for kind, record in records.items()}
		before = self.count()

		for kind in ("Activity", "Project", "Customer"):
			self.set(kind, records[kind], **{FIELD: 0})
		hidden = run.run(self.company)

		self.assertEqual(self.visible(records), [False, False, False])
		self.assertEqual([one[2:] for one in self.outcomes(hidden)], [("hidden", None)] * 3)
		self.assertEqual({kind: self.kimai_id(kind, record) for kind, record in records.items()}, ids)
		self.assertEqual(self.notes(), [])

		for kind, record in records.items():
			self.set(kind, record, **{FIELD: 1})
		shown = run.run(self.company)

		self.assertEqual(self.visible(records), [True, True, True])
		self.assertEqual([one[2:] for one in self.outcomes(shown)], [("updated", None)] * 3)
		self.assertEqual(self.count(), before)
		self.assertEqual(self.methods(), {"PATCH"})
		self.assertEqual(frappe.db.count(MAPPING, {"kind": ["in", list(records)]}), 3)

	def test_a_record_hidden_for_its_release_is_not_hidden_again_and_its_name_stays_in_erpnext(self):
		records = self.released("Unreleased Once")
		self.set("Activity", records["Activity"], **{FIELD: 0})
		run.run(self.company)
		self.kimai.requests.clear()

		self.touch("Activity Type", records["Activity"])
		again = run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.outcomes(again), [("Activity", records["Activity"], "skipped", "unchanged")])

		before = self.held("Activity", records["Activity"]).name
		activity = self.rename("Activity", records["Activity"], "Invented Unreleased Once Renamed")
		run.run(self.company)

		held = self.held("Activity", activity)
		self.assertEqual((held.name, held.visible), (before, False))
		self.assertEqual(self.kimai.requests, [])

	def test_a_released_record_out_of_use_stays_hidden(self):
		records = self.released("Released Out Of Use")
		self.set("Activity", records["Activity"], disabled=1)
		run.run(self.company)

		self.assertFalse(self.held("Activity", records["Activity"]).visible)

	def test_with_the_kind_off_a_release_taken_away_sends_nothing(self):
		records = self.released("Unreleased While Off")
		self.modes(OFF)

		for kind, record in records.items():
			self.set(kind, record, **{FIELD: 0})
		result = run.run(self.company)

		self.assertEqual(self.notes(), [])
		self.assertEqual(self.outcomes(result), [])
		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.visible(records), [True, True, True])

	def test_a_kind_switched_off_and_on_again_shows_no_record_hidden_for_its_release(self):
		records = self.released("Unreleased Then On Again")
		self.set("Activity", records["Activity"], **{FIELD: 0})
		run.run(self.company)
		self.modes(OFF)
		self.modes(RELEASED_ONLY)

		self.touch("Activity Type", records["Activity"])
		run.run(self.company)

		self.assertFalse(self.held("Activity", records["Activity"]).visible)

	def test_a_record_mapped_by_hand_that_was_never_released_is_left_alone(self):
		self.modes(RELEASED_ONLY)
		kimai_id = self.kimai.add_activity("Invented Mapped By Hand Only")
		activity = site_data.activity_type("Invented Mapped By Hand Consulting")
		frappe.get_doc(
			{
				"doctype": MAPPING,
				"company": self.company,
				"kind": "Activity",
				"kimai_id": kimai_id,
				"target": activity,
			}
		).insert(ignore_permissions=True)

		self.touch("Activity Type", activity)
		result = run.run(self.company)

		self.assertEqual(self.notes(), [])
		self.assertEqual(self.outcomes(result), [])
		self.assertEqual(self.kimai.requests, [])
		self.assertTrue(self.kimai.activities[kimai_id].visible)

	def test_an_unreleased_record_that_is_deleted_is_hidden_and_its_mapping_removed(self):
		records = self.released("Unreleased And Deleted")
		kimai_id = self.kimai_id("Activity", records["Activity"])
		self.set("Activity", records["Activity"], **{FIELD: 0})

		frappe.delete_doc(DOCTYPES["Activity"], records["Activity"], ignore_permissions=True)
		run.run(self.company)

		self.assertFalse(self.kimai.activities[kimai_id].visible)
		self.assertFalse(frappe.db.exists(MAPPING, {"kind": "Activity", "kimai_id": kimai_id}))
		self.assertNotIn("DELETE", self.methods())


class CustomerOfAProjectTest(ReleaseCase):
	def test_a_customer_whose_release_is_taken_back_is_hidden_though_a_released_project_is_under_it(self):
		records = self.released("Unreleased Above")

		self.set("Customer", records["Customer"], **{FIELD: 0})
		result = run.run(self.company)

		self.assertEqual(self.outcomes(result), [("Customer", records["Customer"], "hidden", None)])
		self.assertEqual(self.visible(records), [False, True, True])

	def test_what_becomes_of_a_project_leaves_its_released_customer_shown(self):
		records = self.released("Left By Its Project")
		other = site_data.customer("Invented Left By Its Project Next Customer Ltd")
		self.set("Customer", other, **{FIELD: 1})
		run.run(self.company)

		for values in (
			{FIELD: 0},
			{FIELD: 1},
			{"status": "Completed"},
			{"status": "Open"},
			{"customer": other},
		):
			with self.subTest(values=values):
				self.set("Project", records["Project"], **values)
				run.run(self.company)
				self.assertTrue(self.held("Customer", records["Customer"]).visible)
		frappe.delete_doc("Project", records["Project"], ignore_permissions=True)
		run.run(self.company)

		self.assertTrue(self.held("Customer", records["Customer"]).visible)
		self.assertTrue(self.held("Customer", other).visible)

	def test_a_customer_out_of_use_is_hidden_though_a_released_project_needs_it(self):
		records = self.released("Disabled Above")

		self.set("Customer", records["Customer"], disabled=1)
		run.run(self.company)

		self.assertEqual(self.visible(records), [False, True, True])

	def test_the_customer_follows_its_release_while_projects_are_off(self):
		records = self.released("Projects Off")
		self.modes(RELEASED_ONLY, **{SWITCHES["Project"]: OFF})

		self.set("Customer", records["Customer"], **{FIELD: 0})
		run.run(self.company)

		self.assertEqual(self.visible(records), [False, True, True])


class MappedToAnotherRecordTest(ReleaseCase):
	"""A person points the row of a customer the sync sent at another customer, one nobody released. The fingerprint
	the row remembered was said about the customer before, so the row is one made by hand from then on, and no run
	renames or hides the record of Kimai for a customer that was never sent. Whether Kimai hides the record is said
	about the record of Kimai, which the row still names, and stays as it is."""

	def moved(self, label: str, move, *, hidden: bool = False) -> tuple[int, str]:
		records = self.released(label)
		kimai_id = self.kimai_id("Customer", records["Customer"])
		other = site_data.customer(f"Invented {label} Other Customer Ltd")
		if hidden:
			# Nobody wants the customer in Kimai any more, and a run hides it there.
			for kind in ("Project", "Customer"):
				self.set(kind, records[kind], **{FIELD: 0})
			run.run(self.company)
			self.assertFalse(self.kimai.customers[kimai_id].visible)
		self.assertTrue(sync_hooks.synced(self.company, "Customer", records["Customer"]))
		self.assertEqual(
			frappe.db.get_value(MAPPING, {"kind": "Customer", "kimai_id": kimai_id}, "hidden_in_kimai"),
			int(hidden),
		)

		move(kimai_id, other)

		self.assertEqual(
			frappe.db.get_value(MAPPING, {"kind": "Customer", "kimai_id": kimai_id}, "target"), other
		)
		self.kimai.requests.clear()
		return kimai_id, other

	def assert_left_alone(self, label: str, kimai_id: int, other: str, *, hidden: bool = False) -> None:
		self.assertEqual(
			frappe.db.get_value(
				MAPPING, {"kind": "Customer", "kimai_id": kimai_id}, ["sent_fingerprint", "hidden_in_kimai"]
			),
			(None, int(hidden)),
		)
		self.assertFalse(sync_hooks.synced(self.company, "Customer", other))
		self.assertEqual(self.notes(), [])

		self.scheduled()

		self.assertEqual(self.kimai.requests, [])
		held = self.kimai.customers[kimai_id]
		self.assertEqual((held.name, held.visible), (f"Invented {label} Customer Ltd", not hidden))
		self.assertEqual(self.notes(), [])
		self.assertEqual(
			frappe.db.get_value(
				MAPPING, {"kind": "Customer", "kimai_id": kimai_id}, ["sent_fingerprint", "hidden_in_kimai"]
			),
			(None, int(hidden)),
		)

	def on_the_page(self, kimai_id: int, other: str) -> None:
		api.map(company=self.company, kind="Customer", kimai_id=str(kimai_id), target=other)

	def by_a_save(self, kimai_id: int, other: str) -> None:
		row = frappe.get_doc(MAPPING, {"kind": "Customer", "kimai_id": kimai_id})
		row.target = other
		row.save()

	def test_a_row_the_page_points_at_another_record_is_one_made_by_hand_and_the_scheduled_run_sends_nothing(
		self,
	):
		kimai_id, other = self.moved("Moved On The Page", self.on_the_page)

		self.assert_left_alone("Moved On The Page", kimai_id, other)

	def test_a_row_saved_with_another_target_is_one_made_by_hand_and_the_scheduled_run_sends_nothing(self):
		kimai_id, other = self.moved("Moved By A Save", self.by_a_save)

		self.assert_left_alone("Moved By A Save", kimai_id, other)

	def test_a_row_of_a_record_kimai_hides_still_says_so_once_it_points_at_another_record(self):
		for label, move in (("Hidden On The Page", self.on_the_page), ("Hidden By A Save", self.by_a_save)):
			with self.subTest(label=label):
				kimai_id, other = self.moved(label, move, hidden=True)

				self.assert_left_alone(label, kimai_id, other, hidden=True)

	def test_a_project_of_the_record_the_row_points_at_now_has_its_hidden_customer_shown_first(self):
		kimai_id, other = self.moved("Hidden Then Needed", self.by_a_save, hidden=True)
		project = site_data.project("Invented Hidden Then Needed Next Project", other)

		self.set("Project", project, **{FIELD: 1})
		self.give_release("Customer", other)
		result = run.run(self.company)

		self.assertEqual(
			self.outcomes(result),
			[("Customer", other, "updated", None), ("Project", project, "created", None)],
		)
		self.assertTrue(self.kimai.customers[kimai_id].visible)
		self.assertEqual(self.held("Project", project).customer, kimai_id)
		# The show of the customer, the list a run reads before it creates a record, and the create.
		self.assertEqual(
			self.sent(),
			[("PATCH", "/api/customers/{id}"), ("GET", "/api/projects"), ("POST", "/api/projects")],
		)
		self.assertEqual(self.notes(), [])

	def test_a_row_saved_with_the_target_it_has_keeps_what_the_sync_remembered(self):
		records = self.released("Saved As It Was")
		row = frappe.get_doc(MAPPING, {"kind": "Customer", "target": records["Customer"]})
		before = (row.sent_fingerprint, row.hidden_in_kimai)

		row.save()

		self.assertTrue(before[0])
		self.assertEqual(
			frappe.db.get_value(MAPPING, row.name, ["sent_fingerprint", "hidden_in_kimai"]), before
		)
		self.assertTrue(sync_hooks.synced(self.company, "Customer", records["Customer"]))
