"""A run sends the fields of a project once: saving without a change and running again asks Kimai for nothing, whatever
Kimai answered. All data is invented."""

from datetime import date
from unittest.mock import patch
from zoneinfo import ZoneInfo

import frappe

from stempelwerk.kimai.client import KimaiClient
from stempelwerk.mapping import site as mapping_site
from stempelwerk.stempelwerk.doctype.kimai_connection import kimai_connection
from stempelwerk.sync import run
from stempelwerk.sync.project_fields import Group
from stempelwerk.tests.project_fields_case import ProjectFieldsCase
from stempelwerk.tests.release_case import NOTE
from stempelwerk.tests.shared_connections import SharedKimaiCase

VALUES = {
	"expected_start_date": date(2026, 3, 29),
	"expected_end_date": date(2026, 10, 25),
	"stempelwerk_hours_budget": 8.2,
	"stempelwerk_hours_monthly": 1,
}


class SyncProjectFieldsRepeatTest(ProjectFieldsCase):
	def again(self, *sides) -> None:
		"""A save without a change, the comparison of the scheduled run, and two runs, for each side."""
		for side in sides or (self.a,):
			for _ in range(2):
				self.save(side.project)
				run.note_drift(side.company)
				self.sync(side)

	def test_a_project_saved_without_a_change_asks_kimai_for_nothing(self):
		self.save(self.a.project, **VALUES)
		self.on(*Group)
		self.run_a()
		self.assertEqual(len(self.named()), 1)
		self.forget_requests()

		self.again()

		self.assertEqual(self.a.kimai.requests, [])
		self.assertEqual(frappe.db.count(NOTE), 0)

	def test_a_project_kimai_holds_already_as_it_should_gets_no_request_that_changes_it(self):
		self.save(self.a.project, **VALUES)
		self.on(*Group)
		self.run_a()
		self.on(Group.PERIOD)
		self.forget_requests()

		self.run_a()

		self.assertEqual([request.method for request in self.a.kimai.requests], ["GET"])
		self.forget_requests()
		self.again()
		self.assertEqual(self.a.kimai.requests, [])

	def test_many_projects_read_the_list_of_kimai_once_a_run(self):
		for number in range(4):
			self.new_project(f"Invented Project {number}", **VALUES)
		self.run_a()
		self.on(*Group)
		self.forget_requests()

		self.run_a()

		self.assertEqual([request.method for request in self.a.kimai.requests].count("GET"), 1)
		self.assertEqual(len(self.named()), 5)

	def test_a_project_another_user_saves_in_another_zone_is_not_sent_again(self):
		self.save(self.a.project, **VALUES)
		self.on(Group.PERIOD)
		self.run_a()
		theirs = self.a.kimai.project(self.mapped_id())
		theirs.zone = ZoneInfo("Pacific/Auckland")
		self.assertNotEqual(self.held().end, VALUES["expected_end_date"])
		self.forget_requests()

		self.again()

		self.assertEqual(self.a.kimai.requests, [])

	def test_fields_that_cannot_go_are_neither_sent_nor_read_again(self):
		self.save(self.a.project, **{**VALUES, "stempelwerk_hours_budget": 600000})
		self.on(*Group)
		self.assertEqual(self.run_a().failed, 1)
		self.forget_requests()

		self.again()

		self.assertEqual(self.a.kimai.requests, [])

	def test_a_field_that_waits_for_kimai_costs_one_reading_of_the_list_a_run(self):
		self.a.kimai.permissions.discard("time_project")
		for number in range(3):
			self.new_project(f"Invented Project {number}", **VALUES)
		self.save(self.a.project, **VALUES)
		self.on(*Group)
		self.assertEqual(self.run_a().failed, 4)
		self.forget_requests()

		for _ in range(2):
			self.run_a()

		self.assertEqual([request.method for request in self.a.kimai.requests], ["GET", "GET"])


class SharedProjectFieldsRepeatTest(SharedKimaiCase):
	def test_two_connections_that_map_one_project_of_a_shared_kimai_send_their_fields_once_each(self):
		self.kimai.permissions.add("time_project")
		frappe.db.delete(
			"Kimai Mapping", {"company": self.b.company, "kind": "Project", "target": self.b.project}
		)
		# A row by hand is refused here since 0.4.2. One made before stays, and is written past that check.
		mapping_site.write_synced(
			self.b.company, "Project", self.a.kimai_project, "Invented Project a", self.b.project
		)
		for number, side in enumerate(self.sides, start=1):
			self.change(side, sync_customers=1, sync_projects=1)
			self.release(side, "Project", side.project)
			frappe.db.set_value(
				"Project", side.project, {**VALUES, "expected_end_date": date(2026, 12, number)}
			)
			for group in (Group.PERIOD, Group.HOURS):
				kimai_connection.switch_project_fields_on(side.company, group)
		for side in self.sides:
			self.assertEqual(self.sync(side).failed, 0)
		self.assertEqual(self.kimai.client().projects()[0].end, date(2026, 12, 2))

		# What is asked of the fields alone: the name of a project two connections map is a matter of the first part.
		with patch.object(KimaiClient, "change_project_fields") as change:
			for _ in range(2):
				for side in self.sides:
					frappe.get_doc("Project", side.project).save()
					run.note_drift(side.company)
					self.sync(side)

		change.assert_not_called()
