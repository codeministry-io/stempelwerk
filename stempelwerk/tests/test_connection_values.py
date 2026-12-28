"""Two connections with different values: every setting is read for its own company, and the check of the connection
asks the opened one alone."""

from datetime import datetime

import frappe

from stempelwerk import settings_rules
from stempelwerk.kimai import export, site
from stempelwerk.tests.two_connections import TwoConnectionsCase
from stempelwerk.timesheet_fields import STATE

ONE = {
	"fetch_interval": "Hourly",
	"start_date": "2026-11-01",
	"require_employee_mapping": 1,
	"mark_after_import": 1,
	"release_on_delete": 0,
	"sync_customers": 1,
	"sync_projects": 0,
	"sync_activity_types": 1,
	"sync_create": 0,
	"sync_update": 1,
	"sync_hide": 0,
}
OTHER = {
	"fetch_interval": "Daily",
	"start_date": "2026-10-01",
	**{field: 1 - value for field, value in ONE.items() if isinstance(value, int)},
}


class ConnectionValuesTest(TwoConnectionsCase):
	def setUp(self):
		super().setUp()
		self.values = {self.a.company: ONE, self.b.company: OTHER}
		for side in self.sides:
			self.change(side, **self.values[side.company])

	def test_every_value_is_the_one_of_its_connection(self):
		for company, values in self.values.items():
			doc = site.connection(company)
			self.assertEqual(
				{field: str(doc.get(field)) for field in values}, {f: str(v) for f, v in values.items()}
			)
			self.assertEqual(export.marks_after_import(company), bool(values["mark_after_import"]))
			self.assertEqual(export.releases_on_delete(company), bool(values["release_on_delete"]))
			for doctype, field in settings_rules.SYNC_SWITCHES.items():
				self.assertEqual(site.sync_on(company, doctype), bool(values[field]))
			for field in settings_rules.SYNC_ACTIONS:
				self.assertEqual(site.sync_action(company, field), bool(values[field]))

	def test_a_run_uses_the_values_of_its_connection(self):
		early = [side.entry() for side in self.sides]
		unmapped = {side.company: side.kimai.add_user("invented.nobody") for side in self.sides}
		# At different times: without an employee ERPNext checks the overlap by the user who runs the fetch.
		nobody = [
			side.entry(user=unmapped[side.company], begin=datetime(2026, 11, day, 8))
			for day, side in enumerate(self.sides, 9)
		]
		for result in self.fetch():
			self.assertEqual((result.error_code, result.counters.created), (None, 2), result.details)
		# Side a marks what it stored, side b does not.
		self.assertEqual(
			[side.kimai.entry(entry).exported for side, entry in zip(self.sides, early, strict=True)],
			[True, False],
		)
		# Only side a insists on an employee.
		self.assertEqual(
			[self.timesheet(side, entry).get(STATE) for side, entry in zip(self.sides, nobody, strict=True)],
			["Unmapped", "Mapped"],
		)

	def test_the_check_asks_the_opened_connection_alone(self):
		for side, other in ((self.a, self.b), (self.b, self.a)):
			for one in self.sides:
				one.kimai.requests.clear()
			answer = frappe.get_doc("Kimai Connection", side.company).check_connection()
			self.assertTrue(answer["version"])
			self.assertTrue(side.kimai.requests)
			self.assertEqual(other.kimai.requests, [])
