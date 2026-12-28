"""A record that goes out of use, or into use again, without a save is still hidden or shown in Kimai: the
scheduled run compares what Kimai should show with what the mapping says Kimai shows and notes the difference.

ERPNext changes the status of a project without saving it. A task that is completed runs `update_project` of its
project (Task.on_update and Task.update_project, erpnext/projects/doctype/task/task.py:352-357 and 389-391 at
v16.61.0), which sets the status to Completed once every task is done and writes the project with `db_update`
(Project.update_project and update_percent_complete, erpnext/projects/doctype/project/project.py:231-235 and
248-286): no `on_update` runs, so no hook of the app hears of it. The first test goes that very way. All data is
invented."""

from unittest.mock import patch

import frappe

from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.test_sync_actions import HIDE, ActionsCase
from stempelwerk.tests.test_sync_switch import NOTE, OFF, RELEASED, RELEASED_ONLY, SWITCHES
from stempelwerk.tests.test_sync_update import DOCTYPES, LOG, MAPPING

# What takes a record of each kind out of use, written past its save.
OUT_OF_USE = {"Customer": {"disabled": 1}, "Project": {"status": "Cancelled"}, "Activity": {"disabled": 1}}
IN_USE = {"Customer": {"disabled": 0}, "Project": {"status": "Open"}, "Activity": {"disabled": 0}}


class DriftCase(ActionsCase):
	def past_the_save(self, records: dict[str, str], values: dict[str, dict]) -> None:
		for kind, record in records.items():
			frappe.db.set_value(DOCTYPES[kind], record, values[kind])
		self.assertEqual(self.notes(), [])

	def visible(self, records: dict[str, str]) -> list[bool]:
		return [self.held(kind, record).visible for kind, record in records.items()]


class CompletedByItsTasksTest(DriftCase):
	def test_a_project_erpnext_completes_through_its_last_task_is_hidden_by_the_scheduled_run(self):
		records = self.synced("Completed By Tasks")
		project = records["Project"]
		task = frappe.get_doc({"doctype": "Task", "subject": "Invented Last Task", "project": project})
		task.insert(ignore_permissions=True)
		frappe.db.delete(NOTE)
		self.kimai.requests.clear()

		task.status = "Completed"
		task.save(ignore_permissions=True)

		# ERPNext completed the project and told no hook: there is no note.
		self.assertEqual(frappe.db.get_value("Project", project, "status"), "Completed")
		self.assertEqual(self.notes(), [])

		self.scheduled()

		self.assertFalse(self.held("Project", project).visible)
		self.assertEqual(self.sent(), [("PATCH", "/api/projects/{id}")])
		(log,) = frappe.get_all(LOG, fields=["records_hidden", "records_open"])
		self.assertEqual((log.records_hidden, log.records_open), (1, 0))

		task.reload()
		task.status = "Open"
		task.save(ignore_permissions=True)
		self.assertEqual(frappe.db.get_value("Project", project, "status"), "Open")
		self.assertEqual(self.notes(), [])

		self.scheduled()

		self.assertTrue(self.held("Project", project).visible)


class ComparedByTheScheduledRunTest(DriftCase):
	def test_a_record_of_each_kind_taken_out_of_use_past_its_save_is_hidden_and_shown_again(self):
		records = self.synced("Drifted")

		self.past_the_save(records, OUT_OF_USE)
		self.scheduled()

		self.assertEqual(self.visible(records), [False] * 3)
		self.assertEqual(self.notes(), [])

		self.past_the_save(records, IN_USE)
		self.scheduled()

		self.assertEqual(self.visible(records), [True] * 3)
		self.assertEqual(self.methods(), {"PATCH"})
		self.assertEqual(len(self.kimai.requests), 6)

	def test_while_nothing_differs_the_scheduled_run_notes_nothing_and_does_not_run(self):
		self.synced("Not Drifted")

		with patch.object(run, "run") as worked:
			self.scheduled()

		worked.assert_not_called()
		self.assertEqual(self.notes(), [])
		self.assertEqual(self.kimai.requests, [])

	def test_one_scheduled_run_notes_no_more_than_its_bound_and_the_next_goes_on(self):
		first = self.synced("Drifted One")
		second = self.synced("Drifted Two")
		customers = {first["Customer"], second["Customer"]}
		for customer in customers:
			frappe.db.set_value("Customer", customer, "disabled", 1)
		frappe.db.set_value("Activity Type", first["Activity"], "disabled", 1)

		with patch.object(run, "DRIFT_NOTES", 2):
			self.scheduled()
			self.assertEqual(sum(1 for request in self.kimai.requests if request.method == "PATCH"), 2)
			self.scheduled()

		self.assertEqual(sum(1 for request in self.kimai.requests if request.method == "PATCH"), 3)
		self.assertEqual(self.notes(), [])

	def test_a_difference_that_may_not_be_sent_is_noted_and_reported_once(self):
		records = self.synced("Drifted Hide Off")
		customer = records["Customer"]
		self.actions(**{HIDE: 0})
		frappe.db.set_value("Customer", customer, "disabled", 1)

		self.scheduled()
		self.scheduled()

		self.assertEqual(self.kimai.requests, [])
		(log,) = frappe.get_all(LOG, fields=["name"])
		self.assertEqual(
			[(row.record, row.error_code) for row in frappe.get_doc(LOG, log.name).details],
			[(customer, "hide_switched_off")],
		)
		self.assertEqual(len(self.notes()), 1)

	def test_a_record_a_person_mapped_by_hand_is_left_alone(self):
		customer = site_data.customer("Invented Hand Mapped Drift Customer Ltd")
		kimai_id = self.kimai.add_customer("Invented Hand Mapped Drift Customer Ltd")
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
		frappe.db.set_value("Customer", customer, "disabled", 1)

		self.scheduled()

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.notes(), [])
		self.assertTrue(self.kimai.customers[kimai_id].visible)

	def test_a_kind_that_is_switched_off_is_not_compared(self):
		records = self.synced("Drifted Kind Off")
		self.actions(**{SWITCHES["Customer"]: OFF})
		frappe.db.set_value("Customer", records["Customer"], "disabled", 1)

		self.scheduled()

		self.assertEqual(self.notes(), [])
		self.assertTrue(self.held("Customer", records["Customer"]).visible)

	def test_a_record_whose_release_changed_past_every_note_is_hidden_and_shown_by_the_scheduled_run(self):
		self.actions(**dict.fromkeys(SWITCHES.values(), RELEASED_ONLY))
		activity = site_data.activity_type("Invented Release Changed Unseen Consulting")
		self.set("Activity", activity, **{RELEASED: 1})
		run.run(self.company)

		for give, shown in ((self.take_release, False), (self.give_release, True)):
			give("Activity Type", activity)
			self.assertEqual(self.notes(), [])
			self.scheduled()
			self.assertEqual(self.held("Activity", activity).visible, shown)

	def test_a_record_the_reconciliation_mapped_while_kimai_hides_it_is_shown_by_the_scheduled_run(self):
		from stempelwerk.sync import reconcile

		self.kimai.add_customer("Invented Reconciled Hidden Customer Ltd", visible=False)
		customer = site_data.customer("Invented Reconciled Hidden Customer Ltd")
		frappe.db.delete(NOTE)
		reconcile.carry_out(self.company)
		self.assertFalse(self.held("Customer", customer).visible)

		self.scheduled()

		self.assertTrue(self.held("Customer", customer).visible)
