"""A Timesheet that left its invoice stays submitted, as ERPNext offers no way back to a draft: after a run is undone
or a draft deleted by hand, and after its invoice is cancelled. Such a "freed" Timesheet is billable again, so it must
never keep data Kimai no longer has. The fetch cannot edit or delete it; it marks it stale with the reason, which
leaves it out of billing, and clears the mark once Kimai matches it again. A Timesheet that a draft or submitted
invoice lists is left as it is and a difference only reported. All data is invented."""

from datetime import timedelta
from unittest.mock import patch

import frappe

from stempelwerk.kimai.client import KimaiClient
from stempelwerk.kimai.fetch_result import Outcome, Reason
from stempelwerk.mapping.site import apply_mapping
from stempelwerk.tests import site_data
from stempelwerk.tests.draft_case import DraftCase
from stempelwerk.tests.export_case import ExportCase
from stempelwerk.timesheet_fields import STALE, Stale


class FetchFreedTest(DraftCase):
	def undo(self) -> None:
		"""A draft with the entries of customer A, then deleted as undoing its run does (billing.batch.undo)."""
		invoice = self.create()
		self.assertEqual(self.docstatus(self.a1), 1)
		frappe.delete_doc("Sales Invoice", invoice, ignore_permissions=True)

	def stale(self, entry_id: int):
		return self.timesheet(entry_id).get(STALE) or None

	def details(self, result, entry_id: int) -> list[str]:
		return [d.text for d in result.details if d.entry_id == entry_id and d.reason is Reason.NOT_SAVED]

	def test_an_entry_deleted_in_kimai_after_an_undo_is_marked_gone(self):
		self.undo()
		hours = self.timesheet(self.a1).time_logs[0].hours
		del self.kimai.entries[self.a1]

		result = self.run_fetch()

		doc = self.timesheet(self.a1)
		self.assertEqual((doc.docstatus, doc.get(STALE)), (1, Stale.GONE))
		self.assertEqual(doc.time_logs[0].hours, hours)
		[text] = self.details(result, self.a1)
		self.assertTrue(text.startswith("stale_gone: "))
		self.assertEqual(result.outcome, Outcome.PARTIAL)
		# The other entry of the undone draft still matches Kimai and stays billable.
		self.assertIsNone(self.stale(self.a2))

	def test_an_entry_made_non_billable_in_kimai_after_an_undo_is_marked_gone(self):
		self.undo()
		self.kimai.update_entry(self.a1, billable=False)

		self.run_fetch()

		self.assertEqual(self.stale(self.a1), Stale.GONE)

	def test_an_entry_shortened_in_kimai_after_an_undo_is_marked_changed(self):
		self.undo()
		stored = self.kimai.entry(self.a1)
		self.kimai.update_entry(self.a1, end=stored.begin + timedelta(minutes=20), duration=20 * 60)

		result = self.run_fetch()

		doc = self.timesheet(self.a1)
		self.assertEqual((doc.docstatus, doc.get(STALE)), (1, Stale.CHANGED))
		[text] = self.details(result, self.a1)
		self.assertTrue(text.startswith("stale_changed: "))

	def test_the_mark_goes_once_kimai_matches_again(self):
		self.undo()
		entry = self.kimai.entries.pop(self.a1)
		self.run_fetch()
		self.assertEqual(self.stale(self.a1), Stale.GONE)
		self.kimai.entries[self.a1] = entry

		result = self.run_fetch()

		self.assertIsNone(self.stale(self.a1))
		self.assertEqual(self.details(result, self.a1), [])

	def test_a_read_that_is_not_clean_marks_nothing_gone(self):
		self.undo()
		del self.kimai.entries[self.a1]
		# A description that is no string makes the entry unreadable for the parser.
		self.kimai.update_entry(self.b1, description=12345)

		self.run_fetch()

		self.assertIsNone(self.stale(self.a1))

	def test_a_timesheet_on_a_draft_invoice_is_left_alone(self):
		self.create()
		del self.kimai.entries[self.a1]
		stored = self.kimai.entry(self.a2)
		self.kimai.update_entry(self.a2, end=stored.begin + timedelta(minutes=20), duration=20 * 60)

		result = self.run_fetch()

		self.assertIsNone(self.stale(self.a1))
		self.assertIsNone(self.stale(self.a2))
		[text] = self.details(result, self.a2)
		self.assertTrue(text.startswith("billed_changed: "))
		self.assertEqual(result.counters.removed, 0)

	def test_a_changed_mapping_marks_a_freed_timesheet_changed(self):
		self.undo()
		other = site_data.activity_type(name="Fetch Test Design")
		self.map("Activity", self.kimai_activity, other)
		apply_mapping("Activity", self.kimai_activity)

		self.assertEqual(self.stale(self.a1), Stale.CHANGED)
		self.assertEqual(self.timesheet(self.a1).time_logs[0].activity_type, self.activity_type)


class FetchFreedPendingTest(ExportCase):
	"""A Timesheet freed by a cancel whose release in Kimai is still pending is not gone from Kimai: its entry is still
	exported there, so it is missing from the open set only until the app's own release goes through."""

	def stale(self, entry_id: int):
		return self.timesheet(entry_id).get(STALE) or None

	def cancelled_with_the_release_refused(self):
		invoice = self.submitted()
		self.kimai.revoke("edit_export_other_timesheet")
		invoice.cancel()
		for entry_id in self.billed_entries:
			self.assertTrue(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 1)
		return invoice

	def test_a_freed_timesheet_waiting_for_its_release_is_not_marked_gone_and_is_billable_once_released(self):
		self.cancelled_with_the_release_refused()

		waiting = self.run_fetch()

		for entry_id in self.billed_entries:
			self.assertIsNone(self.stale(entry_id))
			self.assertEqual(self.pending(entry_id), 1)
		self.assertEqual((waiting.counters.export_caught_up, waiting.counters.export_pending), (0, 2))
		self.assertFalse([d for d in waiting.details if d.reason is Reason.NOT_SAVED])

		self.kimai.grant("edit_export_other_timesheet")
		released = self.run_fetch()

		self.assertEqual((released.counters.export_caught_up, released.counters.export_pending), (2, 0))
		for entry_id in self.billed_entries:
			self.assertFalse(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 0)
			self.assertIsNone(self.stale(entry_id))
		names = sorted(self.name_of(entry_id) for entry_id in self.billed_entries)
		self.assertEqual(self.billed(self.create()), names)

	def test_a_freed_timesheet_without_a_pending_release_whose_entry_left_kimai_is_still_marked_gone(self):
		self.submitted().cancel()
		self.assertEqual(self.pending(self.a1), 0)
		del self.kimai.entries[self.a1]

		self.run_fetch()

		self.assertEqual(self.stale(self.a1), Stale.GONE)
		self.assertIsNone(self.stale(self.a2))

	def test_a_timesheet_freed_after_the_read_is_left_to_the_next_run(self):
		# The cancel and its release land after the open set was read: the entries were exported when Kimai answered,
		# so this run cannot tell them from gone ones and leaves them; the next run reads them open again.
		invoice = self.submitted()
		count = KimaiClient.timesheet_count
		cancelled = []

		def timesheet_count(client, query=None):
			if not cancelled:
				cancelled.append(True)
				invoice.cancel()
			return count(client, query)

		with patch.object(KimaiClient, "timesheet_count", autospec=True, side_effect=timesheet_count):
			during = self.run_fetch()

		self.assertEqual(invoice.docstatus, 2)
		for entry_id in self.billed_entries:
			self.assertFalse(self.exported(entry_id))
			self.assertEqual(self.pending(entry_id), 0)
			self.assertIsNone(self.stale(entry_id))
		self.assertFalse([d for d in during.details if d.reason is Reason.NOT_SAVED])

		self.run_fetch()

		for entry_id in self.billed_entries:
			self.assertIsNone(self.stale(entry_id))
		names = sorted(self.name_of(entry_id) for entry_id in self.billed_entries)
		self.assertEqual(self.billed(self.create()), names)


class FetchFreedTwoSidedTest(ExportCase):
	"""A freed Timesheet is marked stale only when it was free before Kimai's open set was read and is still free
	after it: one put on an invoice while Kimai answers is on that invoice, not gone or changed.

	The person's action is injected into the read of the open set, after the fetch took its snapshot of the stored
	Timesheets. A test keeps one transaction on one connection, so the fetch sees the injected write in any case. In
	production the person writes on another connection, and the fetch sees the commit only because it ends its
	read-only transaction after the read of Kimai, so that its second look opens a fresh read view (MariaDB keeps the
	view of the first read for the whole transaction at REPEATABLE READ). No bench test can show that on one
	connection; the manual check takes two sessions: hold the fetch in its read of Kimai (a slow Kimai or a breakpoint
	in KimaiClient.timesheet_pages), submit a draft of a freed Timesheet in the desk meanwhile, let the fetch go on,
	and find the Timesheet on its invoice without a Stale Reason."""

	def stale(self, entry_id: int):
		return self.timesheet(entry_id).get(STALE) or None

	def not_saved(self, result, entry_id: int) -> list[str]:
		return [d.text for d in result.details if d.entry_id == entry_id and d.reason is Reason.NOT_SAVED]

	def fetch_with(self, action):
		"""Run the fetch with `action` done once, when the fetch asks Kimai for the first page of its open set."""
		pages = KimaiClient.timesheet_pages
		done = []

		def timesheet_pages(client, query=None, **options):
			if not done:
				done.append(action())
			return pages(client, query, **options)

		with patch.object(KimaiClient, "timesheet_pages", autospec=True, side_effect=timesheet_pages):
			result = self.run_fetch()
		self.assertEqual(len(done), 1)
		return result

	def test_a_freed_timesheet_submitted_and_exported_during_the_read_is_left_on_its_invoice(self):
		self.submitted().cancel()
		for entry_id in self.billed_entries:
			self.assertEqual(self.pending(entry_id), 0)
			self.assertFalse(self.exported(entry_id))
		hours = {entry_id: self.timesheet(entry_id).time_logs[0].hours for entry_id in self.billed_entries}

		def submit():
			invoice = self.draft()
			invoice.submit()
			return invoice

		result = self.fetch_with(submit)

		names = sorted(self.name_of(entry_id) for entry_id in self.billed_entries)
		submitted = frappe.get_all("Sales Invoice", filters={"docstatus": 1}, pluck="name")
		[invoice] = [name for name in self.new_invoices() if name in submitted]
		self.assertEqual(self.billed(invoice), names)
		for entry_id in self.billed_entries:
			# Exported by the submit, so missing from the open set Kimai answered.
			self.assertTrue(self.exported(entry_id))
			doc = self.timesheet(entry_id)
			self.assertEqual((doc.docstatus, doc.get(STALE) or None), (1, None))
			self.assertEqual(doc.time_logs[0].hours, hours[entry_id])
			self.assertEqual(self.not_saved(result, entry_id), [])

	def test_a_freed_timesheet_whose_entry_left_kimai_is_still_marked_gone_after_a_quiet_read(self):
		self.submitted().cancel()
		self.assertEqual(self.pending(self.a1), 0)
		del self.kimai.entries[self.a1]

		result = self.fetch_with(lambda: None)

		self.assertEqual(self.stale(self.a1), Stale.GONE)
		[text] = self.not_saved(result, self.a1)
		self.assertTrue(text.startswith("stale_gone: "))
		self.assertIsNone(self.stale(self.a2))

	def test_a_changed_freed_timesheet_put_on_a_draft_during_the_read_is_not_marked_changed(self):
		frappe.delete_doc("Sales Invoice", self.create(), ignore_permissions=True)
		self.assertEqual(self.docstatus(self.a1), 1)
		stored = self.kimai.entry(self.a1)
		self.kimai.update_entry(self.a1, end=stored.begin + timedelta(minutes=20), duration=20 * 60)
		hours = self.timesheet(self.a1).time_logs[0].hours

		result = self.fetch_with(self.create)

		[invoice] = self.new_invoices()
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice, "docstatus"), 0)
		self.assertIn(self.name_of(self.a1), self.billed(invoice))
		self.assertIsNone(self.stale(self.a1))
		self.assertEqual(self.timesheet(self.a1).time_logs[0].hours, hours)
		# Now on an invoice, the change is reported as for every Timesheet an invoice lists, not applied.
		[text] = self.not_saved(result, self.a1)
		self.assertTrue(text.startswith("billed_changed: "))
