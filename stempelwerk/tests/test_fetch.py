"""A fetch from the fake Kimai creates one draft Timesheet with one row for every stopped, billable, not exported
entry since the start date, with the Kimai id, the person, the project, the activity type, the begin, the duration
and the description, and reports what it did in its FetchResult."""

import json
from datetime import datetime, timedelta

import frappe

from stempelwerk.kimai.client import ErrorCode
from stempelwerk.kimai.fetch_result import Outcome, Reason
from stempelwerk.tests.fake_kimai import PLUS_ONE, TOKEN
from stempelwerk.tests.fetch_case import FetchCase
from stempelwerk.timesheet_fields import (
	KIMAI_ID,
	LAST_SEEN,
	MISSING_PART,
	REFERENCES,
	STATE,
	State,
	load_references,
)


class FetchCreatesTimesheetsTest(FetchCase):
	def test_an_entry_becomes_one_draft_timesheet_with_one_row_and_each_field(self):
		begin = datetime(2026, 11, 3, 9, 0, tzinfo=PLUS_ONE)
		entry_id = self.entry(
			begin=begin, minutes=90, break_minutes=15, description="Invented workshop preparation"
		)

		result = self.run_fetch()

		self.assertIsNone(result.error_code)
		doc = self.timesheet(entry_id)
		self.assertEqual(doc.docstatus, 0)
		self.assertEqual(len(doc.time_logs), 1)
		self.assertEqual(doc.get(KIMAI_ID), str(entry_id))
		self.assertEqual(doc.employee, self.employee)
		self.assertEqual(doc.customer, self.customer)
		self.assertEqual(doc.company, self.company)
		self.assertEqual(doc.get(STATE), State.MAPPED)
		self.assertFalse(doc.get(MISSING_PART))
		self.assertIsNotNone(doc.get(LAST_SEEN))

		row = doc.time_logs[0]
		from_time = self.site_time(begin)
		self.assertEqual(frappe.utils.get_datetime(row.from_time), from_time)
		# The row spans the working time: 90 minutes from the begin, the break of 15 minutes is not billed.
		self.assertEqual(frappe.utils.get_datetime(row.to_time), from_time + timedelta(minutes=90))
		self.assertAlmostEqual(row.hours, 1.5, places=6)
		self.assertAlmostEqual(row.billing_hours, 1.5, places=6)
		self.assertEqual(row.activity_type, self.activity_type)
		self.assertEqual(row.project, self.project)
		self.assertEqual(row.description, "Invented workshop preparation")
		self.assertEqual(row.is_billable, 1)

		references = load_references(doc.get(REFERENCES))
		self.assertEqual((references.seconds, references.reported_seconds), (5400, 5400))
		self.assertEqual(
			(references.user.id, references.project.id, references.activity.id, references.customer.id),
			(self.kimai_user, self.kimai_project, self.kimai_activity, self.kimai_customer),
		)

	def test_each_entry_gets_a_timesheet_of_its_own(self):
		ids = [self.entry() for _ in range(3)]

		result = self.run_fetch()

		names = {self.timesheet(entry_id).name for entry_id in ids}
		self.assertEqual(len(names), 3)
		self.assertEqual(self.kimai_timesheets(), 3)
		self.assertEqual((result.counters.read, result.counters.created), (3, 3))

	def test_not_billable_and_exported_entries_are_not_fetched(self):
		kept = self.entry()
		not_billable = self.entry(billable=False)
		exported = self.entry(exported=True)

		result = self.run_fetch()

		self.assertTrue(self.has_timesheet(kept))
		self.assertFalse(self.has_timesheet(not_billable))
		self.assertFalse(self.has_timesheet(exported))
		self.assertEqual(result.counters.read, 1)

	def test_entries_before_the_start_date_are_not_fetched(self):
		# The start date counts from midnight in the zone of the Kimai API user, here +01:00.
		before = self.entry(begin=datetime(2026, 10, 31, 23, 0), minutes=30)
		at_midnight = self.entry(begin=datetime(2026, 11, 1, 0, 0), minutes=30)

		self.run_fetch()

		self.assertFalse(self.has_timesheet(before))
		self.assertTrue(self.has_timesheet(at_midnight))

	def test_the_result_of_a_first_run(self):
		self.entry()
		self.entry()

		result = self.run_fetch()

		self.assertEqual(result.outcome, Outcome.SUCCESS)
		counters = result.counters
		self.assertEqual(
			(counters.read, counters.created, counters.updated, counters.unchanged, counters.removed),
			(2, 2, 0, 0, 0),
		)
		self.assertEqual(
			(counters.skipped_running, counters.refused, counters.not_saved, counters.unmapped), (0, 0, 0, 0)
		)
		self.assertEqual(tuple(result.details), ())
		self.assertLessEqual(result.started, result.finished)

	def test_the_app_bills_its_own_duration_and_keeps_kimais_beside_it(self):
		entry_id = self.entry(minutes=61, reported_duration=3600)

		self.run_fetch()

		doc = self.timesheet(entry_id)
		self.assertAlmostEqual(doc.time_logs[0].hours, 61 / 60, places=6)
		references = load_references(doc.get(REFERENCES))
		self.assertEqual((references.seconds, references.reported_seconds), (3660, 3600))

	def test_overlapping_entries_without_an_employee_are_reported_not_lost(self):
		# Without an Employee, ERPNext checks overlaps per user, and that user is whoever runs the fetch
		# (erpnext/projects/doctype/timesheet/timesheet.py:158-159 and 269-272 at v16.61.0).
		self.settings(require_employee_mapping=0)
		# Two people of Kimai without an Employee mapping, working at the same time.
		one = self.kimai.add_user("bo.example")
		another = self.kimai.add_user("cy.example")
		begin = datetime(2026, 11, 4, 9, 0)
		first = self.entry(user=one, begin=begin)
		second = self.entry(user=another, begin=begin + timedelta(minutes=30))

		result = self.run_fetch()

		self.assertTrue(self.has_timesheet(first))
		self.assertFalse(self.has_timesheet(second))
		self.assertEqual((result.counters.created, result.counters.not_saved), (1, 1))
		self.assertEqual(result.outcome, Outcome.PARTIAL)
		[detail] = result.details
		self.assertEqual((detail.entry_id, detail.reason), (second, Reason.NOT_SAVED))
		self.assertTrue(detail.text.startswith("overlap: "))

	def test_switched_off_settings_refuse_without_asking_kimai(self):
		self.entry()
		self.settings(enabled=0)

		result = self.run_fetch()

		self.assertEqual(result.error_code, "fetch_disabled")
		self.assertEqual(result.outcome, Outcome.FAILED)
		self.assertTrue(result.error_message)
		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.kimai_timesheets(), 0)

	def test_incomplete_settings_refuse_without_asking_kimai(self):
		self.entry()
		# The form refuses this, so it is written past it, as an older version or a repair on the database may leave it.
		frappe.db.set_value("Kimai Connection", self.company, "start_date", None)

		result = self.run_fetch()

		self.assertEqual(result.error_code, "settings_incomplete")
		self.assertEqual(self.kimai.requests, [])

	def test_an_unreachable_kimai_fails_the_run_without_writing(self):
		self.entry()
		self.kimai.fail_next(ErrorCode.UNREACHABLE)

		result = self.run_fetch()

		self.assertEqual(result.error_code, ErrorCode.UNREACHABLE.value)
		self.assertEqual(result.outcome, Outcome.FAILED)
		self.assertEqual(self.kimai_timesheets(), 0)

	def test_the_token_appears_nowhere_in_the_result(self):
		self.entry()
		self.kimai.answer_next(401)

		result = self.run_fetch()

		self.assertEqual(result.error_code, ErrorCode.TOKEN_REFUSED.value)
		self.assertFalse(result.mentions(TOKEN))
		self.assertNotIn(TOKEN, json.dumps(repr(result)))
