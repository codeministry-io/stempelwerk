"""A refusal that was reported stays reported through an outage: a note that is Refused keeps its state, its code
and its checksum while Kimai does not answer, so the run after the outage says nothing about it a second time.

All data is invented."""

import frappe

from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.test_sync_update import LOG, SyncedCase

NAME = "Invented Customer Kimai Holds Twice Ltd"


class RefusedThroughAnOutageTest(SyncedCase):
	def details(self) -> list[list[tuple[str, str]]]:
		"""The failed records of each record of the log, oldest first."""
		return [
			[(row.record, row.error_code) for row in frappe.get_doc(LOG, name).details]
			for name in frappe.get_all(LOG, pluck="name", order_by="creation asc, name asc")
		]

	def test_a_refused_note_is_left_as_it_is_by_an_outage_and_not_reported_again_after_it(self):
		for _number in range(2):
			self.kimai.add_customer(NAME)
		customer = site_data.customer(NAME)
		first = run.run_locked(self.company)
		(refused,) = self.notes()
		self.assertEqual((refused["state"], refused["error_code"]), ("Refused", "ambiguous_name"))

		self.kimai.fail_next()
		down = run.run_locked(self.company)

		self.assertEqual(self.notes(), [refused])

		back = run.run_locked(self.company)

		self.assertEqual(self.outcomes(first), [("Customer", customer, "failed", "ambiguous_name")])
		self.assertEqual(self.outcomes(down), [("Customer", customer, "failed", "unreachable")])
		self.assertEqual(self.outcomes(back), [("Customer", customer, "skipped", "refused_unchanged")])
		self.assertEqual(len(self.details()), 2)

	def test_a_pending_note_still_takes_the_code_of_the_outage(self):
		customer = site_data.customer("Invented Customer Sent Into An Outage Ltd")
		self.kimai.fail_next()

		down = run.run_locked(self.company)

		self.assertEqual(self.outcomes(down), [("Customer", customer, "failed", "unreachable")])
		self.assertEqual(
			[(note["state"], note["error_code"]) for note in self.notes()], [("Pending", "unreachable")]
		)
