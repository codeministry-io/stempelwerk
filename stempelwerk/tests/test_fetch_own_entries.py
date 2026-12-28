"""A fetch through a token that sees only its own entries says so. Kimai 2.74.0 answers `user=all` without the
permission view_other_timesheet with the API user's own entries and no error (TimesheetController.php:141-166), so a
run would read one person's work and report success; the guard adds one warning to the log when a clean read of at
least fetch_rules.OWN_ONLY_MINIMUM entries names only the token's own Kimai user. It never changes what is saved and
never fails the run."""

from unittest.mock import patch

import frappe

from stempelwerk.kimai import fetch_rules
from stempelwerk.kimai.client import ErrorCode, KimaiClient, KimaiError
from stempelwerk.kimai.fetch_result import Outcome, Reason
from stempelwerk.stempelwerk.doctype.kimai_fetch_log.kimai_fetch_log import DOCTYPE, store
from stempelwerk.tests.fake_kimai import TOKEN
from stempelwerk.tests.fetch_case import FetchCase


class FetchOwnEntriesTest(FetchCase):
	def own_entries(self, count: int) -> list[int]:
		return [self.entry(user=self.kimai.api_user) for _ in range(count)]

	def warnings(self, result) -> list:
		return [detail for detail in result.details if detail.reason is Reason.OWN_ONLY]

	def asked_for_me(self) -> int:
		return sum(request.path.endswith("users/me") for request in self.kimai.requests)

	def test_a_token_that_sees_only_its_own_entries_is_warned_about_and_the_entries_are_still_saved(self):
		self.kimai.revoke("view_other_timesheet")
		own = self.own_entries(fetch_rules.OWN_ONLY_MINIMUM + 1)
		# Work of another person this token cannot list: exactly what would never be billed.
		hidden = self.entry()

		result = self.run_fetch()

		self.assertIsNone(result.error_code)
		self.assertIs(result.outcome, Outcome.SUCCESS)
		self.assertEqual((result.counters.read, result.counters.users, result.counters.own_only), (6, 1, 6))
		(warning,) = self.warnings(result)
		self.assertIsNone(warning.entry_id)
		self.assertIn("view_other_timesheet", warning.text)
		self.assertNotIn(TOKEN, warning.text)
		self.assertFalse(result.mentions(TOKEN))
		self.assertTrue(all(self.has_timesheet(entry_id) for entry_id in own))
		self.assertFalse(self.has_timesheet(hidden))
		self.assertEqual(self.asked_for_me(), 1)

		doc = frappe.get_doc(DOCTYPE, store(result, self.company))
		self.assertEqual((doc.outcome, doc.kimai_users, doc.own_entries_only), ("Success", 1, 6))
		self.assertEqual(
			[(row.reason, row.text) for row in doc.details], [("Own entries only", warning.text)]
		)
		self.assertNotIn(TOKEN, frappe.as_json(doc.as_dict()))

	def test_entries_of_two_users_raise_no_warning_and_cost_no_extra_request(self):
		self.own_entries(1)
		for _ in range(fetch_rules.OWN_ONLY_MINIMUM):
			self.entry()

		result = self.run_fetch()

		self.assertEqual((result.counters.users, result.counters.own_only), (2, 0))
		self.assertEqual(self.warnings(result), [])
		self.assertEqual(self.asked_for_me(), 0)

	def test_entries_of_one_other_user_raise_no_warning(self):
		# A team of one whose time is recorded by a user other than the token's: the token sees others' entries.
		for _ in range(fetch_rules.OWN_ONLY_MINIMUM + 1):
			self.entry()

		result = self.run_fetch()

		self.assertEqual((result.counters.users, result.counters.own_only), (1, 0))
		self.assertEqual(self.warnings(result), [])
		self.assertEqual(self.asked_for_me(), 1)

	def test_fewer_entries_than_the_minimum_raise_no_warning(self):
		self.kimai.revoke("view_other_timesheet")
		self.own_entries(fetch_rules.OWN_ONLY_MINIMUM - 1)

		result = self.run_fetch()

		self.assertEqual((result.counters.read, result.counters.users, result.counters.own_only), (4, 1, 0))
		self.assertEqual(self.warnings(result), [])
		self.assertEqual(self.asked_for_me(), 0)

	def test_a_failing_me_leaves_the_guard_silent_and_the_run_clean(self):
		self.kimai.revoke("view_other_timesheet")
		own = self.own_entries(fetch_rules.OWN_ONLY_MINIMUM + 1)

		with patch.object(KimaiClient, "me", side_effect=KimaiError(ErrorCode.SERVER_ERROR, status=500)):
			result = self.run_fetch()

		self.assertIsNone(result.error_code)
		self.assertIs(result.outcome, Outcome.SUCCESS)
		self.assertEqual((result.counters.read, result.counters.users, result.counters.own_only), (6, 1, 0))
		self.assertEqual(self.warnings(result), [])
		self.assertTrue(all(self.has_timesheet(entry_id) for entry_id in own))
