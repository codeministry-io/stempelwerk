"""The record of a run that stopped at an error no rule foresaw says truthfully what may be left of it. The catch-up
of pending export marks commits each mark on its own before the run reads anything, and the run commits its
Timesheets before it marks their entries, so such a run may well have kept a part: the record does not claim that
nothing was kept, and it carries the counters of the marks the catch-up had settled."""

from unittest.mock import patch

import frappe

from stempelwerk.kimai import fetch, fetch_rules
from stempelwerk.stempelwerk.doctype.kimai_fetch_log import kimai_fetch_log
from stempelwerk.tests.mark_case import MarkCase

FETCH_LOG = "Kimai Fetch Log"
KEPT = "may have been kept"


class FetchFailedRecordTest(MarkCase):
	def test_a_run_that_stops_after_the_catch_up_says_that_a_part_may_have_been_kept_and_counts_it(self):
		ids = self.stored_pending()

		# The catch-up marks both entries and commits their flags; then the read of the open set breaks down.
		with patch.object(fetch_rules, "collect", side_effect=RuntimeError("invented breakdown")):
			result = self.run_fetch()

		self.assertEqual(result.error_code, "unexpected_error")
		# Kimai keeps the marks whatever the site does. On a site the flags are committed one by one as well; in a
		# test nothing commits, and the rollback of the failed run takes the test's own Timesheets with it.
		for entry_id in ids:
			self.assertTrue(self.exported(entry_id))
		self.assertNotIn("nothing of it was kept", result.error_message)
		self.assertIn(KEPT, result.error_message)
		self.assertEqual((result.counters.export_caught_up, result.counters.export_pending), (2, 0))

	def test_a_run_that_stops_after_the_catch_up_counts_the_entry_it_found_changed_as_changed(self):
		edited, untouched = self.stored_pending()
		entry = self.kimai.entry(edited)
		self.kimai.update_entry(edited, description="Invented second text")
		self.assertFalse(entry.exported)

		with patch.object(fetch_rules, "collect", side_effect=RuntimeError("invented breakdown")):
			result = self.run_fetch()

		self.assertEqual(result.error_code, "unexpected_error")
		self.assertTrue(self.exported(untouched))
		self.assertFalse(self.exported(edited))
		self.assertEqual(
			(
				result.counters.export_caught_up,
				result.counters.export_changed,
				result.counters.export_pending,
			),
			(1, 1, 0),
		)
		self.assertEqual(
			[(detail.entry_id, detail.text.split(":")[0]) for detail in result.details],
			[(edited, "entry_changed")],
		)

	def test_a_run_that_stops_before_anything_was_settled_counts_nothing(self):
		self.entry()

		with patch.object(fetch_rules, "collect", side_effect=RuntimeError("invented breakdown")):
			result = self.run_fetch()

		self.assertEqual(result.error_code, "unexpected_error")
		self.assertIn(KEPT, result.error_message)
		self.assertEqual((result.counters.export_caught_up, result.counters.export_pending), (0, 0))
		self.assertEqual(self.kimai_timesheets(), 0)

	def test_a_run_whose_record_cannot_be_stored_leaves_a_failed_record_that_does_not_claim_nothing_was_kept(
		self,
	):
		self.entry()
		frappe.cache.delete(fetch.lock_key(self.company))
		self.addCleanup(frappe.cache.delete, fetch.lock_key(self.company))
		store = kimai_fetch_log.store
		calls = []

		def failing_once(result, company):
			calls.append(result)
			if len(calls) == 1:
				raise RuntimeError("invented breakdown")
			return store(result, company)

		with patch.object(kimai_fetch_log, "store", side_effect=failing_once):
			name = fetch.fetch_and_log(self.company)

		record = frappe.db.get_value(
			FETCH_LOG, name, ["outcome", "error_code", "error_message"], as_dict=True
		)
		self.assertEqual((record.outcome, record.error_code), ("Failed", "unexpected_error"))
		self.assertNotIn("nothing of it was kept", record.error_message)
		self.assertIn(KEPT, record.error_message)
