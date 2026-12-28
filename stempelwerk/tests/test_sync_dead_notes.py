"""No note stays behind that no run can ever work off.

Where only released records of a kind go to Kimai, a record that was noted and whose release was taken away before
any run sent it has nothing to send: its note is taken away, and the save that releases it again writes a new one.
The same holds for the note a run writes for a customer nobody released that went ahead of a released project and
was refused: it remembers that refusal while a project still needs the customer, and goes once none does. Otherwise
such notes would count under "Still open" for good and make every scheduled run take the lock. All data is
invented."""

from unittest.mock import patch

import frappe

from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.test_sync_switch import CUSTOMERS, OFF, PROJECTS, RELEASED, RELEASED_ONLY, SWITCHES
from stempelwerk.tests.test_sync_update import DOCTYPES, LOG, SyncedCase

FIELD = RELEASED


class DeadNotesCase(SyncedCase):
	def setUp(self):
		super().setUp()
		self.switch(**dict.fromkeys(SWITCHES.values(), RELEASED_ONLY))

	def mark(self, kind: str, record: str, released: bool = True) -> None:
		self.set(kind, record, **{FIELD: int(released)})

	def states(self) -> list[tuple[str, str, str, str | None]]:
		return [(note["kind"], note["record"], note["state"], note["error_code"]) for note in self.notes()]


class ReleaseTakenAwayBeforeTheRunTest(DeadNotesCase):
	def test_a_record_of_each_kind_noted_and_no_longer_released_loses_its_note_and_is_noted_by_its_release(
		self,
	):
		customer = site_data.customer("Invented Never Sent Customer Ltd")
		records = {
			"Customer": customer,
			"Project": site_data.project("Invented Never Sent Project", customer),
			"Activity": site_data.activity_type("Invented Never Sent Consulting"),
		}
		for kind, record in records.items():
			self.mark(kind, record)
		self.assertEqual(len(self.notes()), 3)
		for kind, record in records.items():
			self.mark(kind, record, False)
		# The save that takes the release away notes nothing and leaves the note of the save before it.
		self.assertEqual(len(self.notes()), 3)

		result = run.run_locked(self.company)

		self.assertEqual([one[2:] for one in self.outcomes(result)], [("skipped", "not_released")] * 3)
		self.assertEqual(self.notes(), [])
		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(frappe.db.count(LOG), 0)
		with patch.object(run, "run_locked") as locked:
			self.scheduled()
		locked.assert_not_called()

		# Released again, each is noted by that very save and sent.
		for kind, record in records.items():
			self.mark(kind, record)
		self.assertEqual(
			sorted((note["kind"], note["record"]) for note in self.notes()), sorted(records.items())
		)
		sent = run.run_locked(self.company)

		self.assertEqual([one[2] for one in self.outcomes(sent)], ["created"] * 3)
		self.assertEqual(self.notes(), [])

	def test_a_record_saved_again_while_the_run_looks_at_its_note_keeps_it(self):
		customer = site_data.customer("Invented Released Meanwhile Customer Ltd")
		self.mark("Customer", customer)
		self.mark("Customer", customer, False)
		noted = run._notes(self.company)
		# Released again after the run read its notes: the save counts on the note, which then stays.
		self.mark("Customer", customer)

		with patch.object(run, "_notes", side_effect=[noted, []]):
			run.run(self.company)

		self.assertEqual(len(self.notes()), 1)

	def test_a_note_of_a_kind_that_is_switched_off_stays_and_waits(self):
		customer = site_data.customer("Invented Customer Of A Kind Off Ltd")
		self.mark("Customer", customer)
		self.switch(**{CUSTOMERS: OFF, PROJECTS: RELEASED_ONLY})

		result = run.run_locked(self.company)

		self.assertEqual(self.outcomes(result), [("Customer", customer, "skipped", "switched_off")])
		self.assertEqual(len(self.notes()), 1)


class WaitingProjectTest(DeadNotesCase):
	def waiting(self) -> tuple[str, str]:
		"""A customer nobody released and a released project of it, which a run left waiting."""
		customer = site_data.customer("Invented Customer Awaited Ltd")
		project = site_data.project("Invented Project That Waits", customer)
		self.mark("Project", project)
		first = run.run_locked(self.company)
		self.assertEqual(self.outcomes(first), [("Project", project, "failed", "customer_not_released")])
		return customer, project

	def test_the_note_of_the_project_stays_while_it_waits_and_says_nothing_again(self):
		_, project = self.waiting()

		again = run.run_locked(self.company)

		self.assertEqual({one[2] for one in self.outcomes(again)}, {"skipped"})
		self.assertEqual(self.states(), [("Project", project, "Refused", "customer_not_released")])
		self.assertEqual(frappe.db.count(LOG), 1)

	def test_the_note_goes_once_the_project_is_not_released_any_more(self):
		_, project = self.waiting()

		self.mark("Project", project, False)
		result = run.run_locked(self.company)

		self.assertEqual(self.outcomes(result), [("Project", project, "skipped", "not_released")])
		self.assertEqual(self.notes(), [])
		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(frappe.db.count(LOG), 1)

	def test_the_note_goes_as_well_when_the_project_is_deleted(self):
		_, project = self.waiting()

		frappe.delete_doc(DOCTYPES["Project"], project, force=True, ignore_permissions=True)
		run.run_locked(self.company)

		self.assertEqual(self.notes(), [])
