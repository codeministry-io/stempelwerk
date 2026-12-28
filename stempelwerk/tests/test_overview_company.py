"""The page with and without a company: the numbers per company add up to the numbers of all, and each connection has a
state of its own."""

from unittest.mock import patch

import frappe

from stempelwerk import api
from stempelwerk.kimai import fetch
from stempelwerk.kimai.client import ErrorCode
from stempelwerk.tests.two_connections import TwoConnectionsCase

PERIOD = "2026-11-01..2026-12-31"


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
