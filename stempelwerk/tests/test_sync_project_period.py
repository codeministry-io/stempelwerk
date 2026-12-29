"""The expected start and end of a project of ERPNext stand in Kimai to the day, whatever zone the user of the token
lives in. All data is invented."""

from datetime import date
from unittest.mock import patch
from zoneinfo import ZoneInfo

import frappe
from frappe.utils.background_jobs import JobTimeoutException

from stempelwerk.kimai.client import Call, ErrorCode, KimaiClient, KimaiError
from stempelwerk.sync import reconcile, run
from stempelwerk.sync.project_fields import Group
from stempelwerk.tests.project_fields_case import ProjectFieldsCase
from stempelwerk.tests.release_case import NOTE

ZONES = ("Europe/Berlin", "Pacific/Auckland", "America/Los_Angeles")
# The clocks change in one of the zones on or beside most of these days.
PERIODS = (
	(date(2026, 3, 29), date(2026, 10, 25)),
	(date(2026, 4, 5), date(2026, 9, 27)),
	(date(2026, 3, 8), date(2026, 11, 1)),
	(date(2026, 12, 31), date(2027, 1, 1)),
	(date(2028, 2, 29), date(2028, 2, 29)),
)


class SyncProjectPeriodTest(ProjectFieldsCase):
	def period(self, project: str | None = None) -> tuple:
		held = self.held(project)
		return held.start, held.end

	def test_a_change_of_the_period_stands_in_kimai_to_the_day_in_every_zone(self):
		self.on(Group.PERIOD)
		for zone in ZONES:
			self.a.kimai.api_user_zone = ZoneInfo(zone)
			for start, end in PERIODS:
				with self.subTest(zone=zone, start=start, end=end):
					self.save(self.a.project, expected_start_date=start, expected_end_date=end)

					result = self.run_a()

					self.assertEqual(self.period(), (start, end))
					self.assertEqual((result.updated, result.failed), (1, 0))
					self.assertEqual(frappe.db.count(NOTE), 0)

	def test_a_new_project_gets_its_period_in_every_zone(self):
		self.on(Group.PERIOD)
		self.run_a()
		for number, zone in enumerate(ZONES):
			self.a.kimai.api_user_zone = ZoneInfo(zone)
			for start, end in PERIODS:
				with self.subTest(zone=zone, start=start, end=end):
					project = self.new_project(
						f"Invented Period {number} {start}", expected_start_date=start, expected_end_date=end
					)

					result = self.run_a()

					self.assertEqual(self.period(project), (start, end))
					# One project, counted as the one thing that happened to it.
					self.assertEqual((result.created, result.updated, result.failed), (1, 0, 0))

	def test_a_project_saved_in_kimai_by_a_user_of_another_zone_keeps_the_days_of_erpnext(self):
		for zone in ZONES:
			for theirs in ZONES:
				with self.subTest(zone=zone, theirs=theirs):
					self.a.kimai.api_user_zone = ZoneInfo(zone)
					kimai_id = self.a.kimai.add_project(
						f"Invented Zone {zone} {theirs}",
						customer=self.a.kimai.project(self.mapped_id()).customer,
						start=date(2026, 3, 1),
						end=date(2026, 5, 31),
						zone=ZoneInfo(theirs),
					)
					project = self.new_project(
						self.a.kimai.project(kimai_id).name,
						expected_start_date=date(2026, 3, 1),
						expected_end_date=date(2026, 6, 30),
					)
					self.on(Group.PERIOD)

					result = self.run_a()

					self.assertEqual(self.period(project), (date(2026, 3, 1), date(2026, 6, 30)))
					self.assertEqual((result.adopted, result.failed), (1, 0))

	def test_a_project_kept_from_kimai_keeps_its_fields_as_well(self):
		self.on(Group.PERIOD)
		self.run_a()
		self.forget_requests()
		for what, values in {
			"a name Kimai refuses": {"project_name": "Invented = Project"},
			"out of use": {"is_active": "No"},
		}.items():
			with self.subTest(what):
				self.save(
					self.a.project,
					**{
						"project_name": "Two Test Project a",
						"is_active": "Yes",
						"expected_end_date": date(2027, 3, 31),
						**values,
					},
				)

				self.run_a()

				self.assertEqual(self.named(), [])

		self.save(self.a.project, project_name="Two Test Project a", is_active="Yes")
		self.run_a()

		self.assertEqual(self.period(), (None, date(2027, 3, 31)))

	def test_a_project_that_is_not_released_any_more_keeps_its_fields_from_kimai(self):
		self.on(Group.PERIOD)
		self.run_a()
		self.forget_requests()
		self.save(self.a.project, expected_end_date=date(2027, 3, 31))
		self.withdraw(self.a, "Project", self.a.project)

		self.run_a()

		self.assertEqual(self.named(), [])

	def test_without_change_in_kimai_the_fields_of_an_existing_project_wait_and_a_new_one_gets_them(self):
		self.change(self.a, sync_update=0)
		self.on(Group.PERIOD)
		end = date(2027, 3, 31)
		self.save(self.a.project, expected_end_date=end)
		new = self.new_project("Invented New Project", expected_end_date=end)

		first, second = self.run_a(), self.run_a()

		self.assertEqual(self.period(), (None, None))
		self.assertEqual(self.period(new), (None, end))
		self.assertEqual([one.record for one in first.outcomes if one.result == "failed"], [self.a.project])
		self.assertEqual((first.created, second.failed), (1, 0))

		self.change(self.a, sync_update=1)
		self.run_a()

		self.assertEqual(self.period(), (None, end))
		self.assertEqual(frappe.db.count(NOTE), 0)

	def test_a_project_that_was_there_before_the_run_waits_for_change_in_kimai_as_well(self):
		self.change(self.a, sync_update=0)
		self.on(Group.PERIOD)
		self.run_a()
		self.a.kimai.add_project(
			"Invented Kept Project", customer=self.a.kimai.project(self.mapped_id()).customer
		)
		project = self.new_project("Invented Kept Project", expected_end_date=date(2027, 3, 31))

		result = self.run_a()

		self.assertEqual((result.adopted, result.failed), (1, 1))
		self.assertEqual(self.period(project), (None, None))

	def test_a_failure_of_the_fields_keeps_what_kimai_took_before_and_the_fields_go_later(self):
		self.on(Group.PERIOD)
		self.run_a()
		unreachable, refused = ErrorCode.UNREACHABLE, ErrorCode.PERMISSION_MISSING
		for number, (error, ends) in enumerate(
			(
				(KimaiError(unreachable), True),
				(KimaiError(refused, status=403, call=Call.UPDATE_PROJECT), False),
				(KimaiError(ErrorCode.SERVER_ERROR, status=502), False),
				(RuntimeError("an invented error no rule foresaw"), False),
			),
			start=1,
		):
			with self.subTest(repr(error)):
				name, end = f"Invented Renamed {number}", date(2027, 1, number)
				self.save(self.a.project, project_name=name, expected_end_date=end)

				with patch.object(KimaiClient, "change_project_fields", side_effect=error):
					result = self.run_a()

				self.assertEqual((result.updated, result.failed, bool(result.stopped)), (1, 1, ends))
				self.assertEqual(self.held().name, name)
				self.assertEqual(frappe.db.count(NOTE), 1)
				self.bodies.clear()

				result = self.run_a()

				self.assertEqual((result.updated, result.failed), (1, 0))
				self.assertEqual(self.period(), (None, end))
				self.assertEqual([sorted(body) for _, _, body in self.bodies], [["end", "start"]])
				self.assertEqual(frappe.db.count(NOTE), 0)

	def test_the_timeout_of_the_queue_in_the_fields_loses_nothing_of_the_first_part(self):
		self.on(Group.PERIOD)
		new = self.new_project("Invented New Project", expected_end_date=date(2027, 3, 31))
		outcomes = []

		with (
			patch.object(
				KimaiClient, "change_project_fields", side_effect=JobTimeoutException("invented timeout")
			),
			self.assertRaises(JobTimeoutException),
		):
			run.run(self.a.company, outcomes)

		self.assertIn((new, "created"), [(one.record, one.result) for one in outcomes])
		self.assertEqual(self.held(new).name, "Invented New Project")
		self.run_a()
		self.assertEqual(self.period(new), (None, date(2027, 3, 31)))
		self.assertEqual(
			[one.name for one in self.a.kimai.projects.values()].count("Invented New Project"), 1
		)

	def test_the_reconciliation_sends_no_field(self):
		self.on(Group.PERIOD)
		self.run_a()
		self.forget_requests()
		self.new_project("Invented Reconciled Project", expected_end_date=date(2027, 3, 31))

		result = reconcile.carry_out(self.a.company)

		self.assertEqual((result.created, self.named()), (1, []))
