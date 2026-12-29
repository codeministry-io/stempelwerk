"""The page with and without a company: the numbers per company add up to the numbers of all, and each connection has a
state of its own."""

from unittest.mock import patch

import frappe

from stempelwerk import api
from stempelwerk.kimai import fetch
from stempelwerk.kimai.client import ErrorCode
from stempelwerk.tests.two_connections import TwoConnectionsCase
from stempelwerk.timesheet_fields import COMPANY

PERIOD = "2026-11-01..2026-12-31"
USER = "limited-to-one-doctype@example.com"


class OverviewCompanyTest(TwoConnectionsCase):
	def test_the_totals_and_the_entries_per_company_add_up_to_all(self):
		for side, number in ((self.a, 2), (self.b, 3)):
			for _ in range(number):
				side.entry()
		self.fetch()

		whole = api.overview(period=PERIOD)
		parts = [api.overview(period=PERIOD, company=side.company) for side in self.sides]

		self.assertEqual(
			(whole["company"], [part["company"] for part in parts]), (None, [s.company for s in self.sides])
		)
		self.assertEqual([part["totals"]["all"]["entries"] for part in parts], [2, 3])
		for state, total in whole["totals"].items():
			for key in ("entries", "hours"):
				self.assertAlmostEqual(total[key], sum(part["totals"][state][key] for part in parts))
		self.assertEqual({row["customer"] for row in parts[0]["customers"]}, {self.a.customer})

		listed = api.entries(period=PERIOD)["entries"]
		for side in self.sides:
			own = api.entries(period=PERIOD, company=side.company)["entries"]
			self.assertEqual({row["company"] for row in own}, {side.company})
			self.assertEqual(
				sorted(row["timesheet"] for row in own),
				sorted(row["timesheet"] for row in listed if row["company"] == side.company),
			)

	def test_each_connection_has_the_state_of_its_own_last_fetch(self):
		self.a.kimai.fail_next(ErrorCode.UNREACHABLE)
		self.b.entry()
		for side in self.sides:
			with patch.object(frappe, "publish_realtime"):
				fetch.fetch_and_log(side.company)
			frappe.cache.delete(fetch.lock_key(side.company))
		states = {one["company"]: one for one in api.fetch_status()["connections"]}
		self.assertEqual(
			[states[side.company]["last_run"]["status"] for side in self.sides], ["failed", "success"]
		)
		(one,) = api.fetch_status(self.b.company)["connections"]
		self.assertEqual(one, states[self.b.company])

	def test_fetch_now_queues_the_chosen_company_or_every_one(self):
		with patch.object(frappe, "enqueue") as enqueue:
			api.fetch_now(self.a.company)
			self.assertEqual([call.kwargs["company"] for call in enqueue.call_args_list], [self.a.company])
			enqueue.reset_mock()
			answer = api.fetch_now()
		self.assertEqual({one["company"] for one in answer["connections"]}, {s.company for s in self.sides})


class LimitedPermissionTest(TwoConnectionsCase):
	"""A User Permission on a company that applies to one DocType alone. Frappe leaves it out for every other DocType, the
	app counts it as one on the company (stempelwerk.companies)."""

	def setUp(self):
		super().setUp()
		for side, number in ((self.a, 3), (self.b, 2)):
			for _ in range(number):
				side.entry()
		self.fetch()
		frappe.get_doc(
			{
				"doctype": "User",
				"email": USER,
				"first_name": "Invented Limited",
				"send_welcome_email": 0,
				"roles": [
					{"role": role} for role in ("Accounts Manager", "Projects Manager", "Projects User")
				],
			}
		).insert(ignore_permissions=True)

	def limit_to(self, doctype: str) -> None:
		frappe.set_user("Administrator")
		frappe.db.delete("User Permission", {"user": USER})
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": USER,
				"allow": "Company",
				"for_value": self.a.company,
				"apply_to_all_doctypes": 0,
				"applicable_for": doctype,
			}
		).insert(ignore_permissions=True)
		frappe.set_user(USER)

	def check_shown(self, expected: set[str]) -> None:
		"""What both methods show, without a company and with the own one: these Timesheets and no other."""
		for company in (None, self.a.company):
			with self.subTest(company=company):
				whole = api.overview(period=PERIOD, company=company)
				self.assertEqual(whole["totals"]["all"]["entries"], len(expected))
				self.assertEqual(sum(row["entries"] for row in whole["customers"]), len(expected))
				self.assertEqual({row["customer"] for row in whole["customers"]}, {self.a.customer})
				page = api.entries(period=PERIOD, company=company)
				self.assertEqual({row["timesheet"] for row in page["entries"]}, expected)
				self.assertEqual(page["total"], len(expected))
				self.assertEqual(sum(day["entries"] for day in page["days"]), len(expected))
				# A state that is asked for by one of two conditions opens nothing either.
				open_ones = api.entries(period=PERIOD, state="unmapped", company=company)
				self.assertEqual(open_ones["total"], 0)

	def test_no_entry_and_no_number_of_another_company_is_shown(self):
		own = {doc.name for doc in self.timesheets(self.a)}
		frappe.db.set_value("Timesheet", self.timesheets(self.b)[0].name, "stempelwerk_state", "Unmapped")
		for doctype in ("Project", "Timesheet", "Kimai Mapping"):
			with self.subTest(applicable_for=doctype):
				self.limit_to(doctype)
				self.check_shown(own)

	def test_a_timesheet_whose_own_company_was_changed_is_not_shown(self):
		"""One another connection imported that stands in the books of the own company by now, and one the own
		connection imported that stands in the books of another one."""
		moved = self.timesheets(self.a)[0].name
		frappe.db.set_value("Timesheet", moved, "company", self.b.company)
		frappe.db.set_value("Timesheet", self.timesheets(self.b)[0].name, "company", self.a.company)
		own = {doc.name for doc in self.timesheets(self.a)} - {moved}
		for doctype in ("Project", "Timesheet"):
			with self.subTest(applicable_for=doctype):
				self.limit_to(doctype)
				self.check_shown(own)

	def test_an_entry_that_waits_for_its_connection_is_judged_by_its_own_company(self):
		"""An entry of version 0.3.0 names no connection until its migration went through."""
		for side in self.sides:
			frappe.db.set_value("Timesheet", self.timesheets(side)[0].name, COMPANY, None)
		waiting = frappe.get_all(
			"Timesheet",
			filters={
				COMPANY: ["is", "not set"],
				"company": self.a.company,
				"stempelwerk_kimai_id": ["is", "set"],
			},
			pluck="name",
		)
		self.assertEqual(len(waiting), 1)
		own = {doc.name for doc in self.timesheets(self.a)} | set(waiting)
		self.limit_to("Project")
		listed = api.entries(period=PERIOD)["entries"]
		self.assertEqual({row["timesheet"] for row in listed}, own)
