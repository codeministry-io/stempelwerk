"""A second fetch creates nothing new: it finds the Timesheet of each entry by its Kimai id, takes over what changed in
Kimai while the entry is unbilled, leaves an excluded entry excluded, never touches a submitted Timesheet but reports
the change, and removes the draft of an entry that left Kimai's open set, but only after a clean read. A submitted
Timesheet on no invoice is never edited either; it is marked stale instead (test_fetch_freed covers it in full)."""

import json
from datetime import timedelta

import frappe

from stempelwerk.kimai.client import ErrorCode
from stempelwerk.kimai.fetch_result import Outcome, Reason
from stempelwerk.tests import site_data
from stempelwerk.tests.fetch_case import FetchCase
from stempelwerk.timesheet_fields import (
	EXCLUSION_REASON,
	REFERENCES,
	STALE,
	STATE,
	Stale,
	State,
	description_digest,
	load_references,
)

# Markup and an ampersand: Frappe stores the text sanitised, Kimai keeps sending it raw.
MARKUP = "<b>Invented & checked</b> <script>alert(1)</script> fish & chips"


class FetchTwiceTest(FetchCase):
	# The entries stay in Kimai's open set after their import, so that a later fetch reads them again.
	marks_after_import = False

	def test_a_second_run_creates_nothing_and_changes_nothing(self):
		ids = [self.entry(), self.entry()]
		self.run_fetch()
		modified = {entry_id: self.timesheet(entry_id).modified for entry_id in ids}

		result = self.run_fetch()

		self.assertEqual(self.kimai_timesheets(), 2)
		self.assertEqual(
			(
				result.counters.read,
				result.counters.created,
				result.counters.updated,
				result.counters.unchanged,
			),
			(2, 0, 0, 2),
		)
		self.assertEqual({entry_id: self.timesheet(entry_id).modified for entry_id in ids}, modified)
		self.assertEqual(result.outcome, Outcome.SUCCESS)

	def test_a_changed_description_updates_the_draft(self):
		entry_id = self.entry(description="Invented first text")
		self.run_fetch()
		name = self.timesheet(entry_id).name
		self.kimai.update_entry(entry_id, description="Invented second text")

		result = self.run_fetch()

		doc = self.timesheet(entry_id)
		self.assertEqual(doc.name, name)
		self.assertEqual(doc.time_logs[0].description, "Invented second text")
		self.assertEqual((result.counters.updated, result.counters.created), (1, 0))

	def test_a_changed_duration_updates_hours_and_references(self):
		entry_id = self.entry(minutes=60)
		self.run_fetch()
		stored = self.kimai.entry(entry_id)
		self.kimai.update_entry(entry_id, end=stored.end + timedelta(minutes=45), duration=105 * 60)

		self.run_fetch()

		doc = self.timesheet(entry_id)
		self.assertEqual(len(doc.time_logs), 1)
		self.assertAlmostEqual(doc.time_logs[0].hours, 1.75, places=6)
		self.assertAlmostEqual(doc.time_logs[0].billing_hours, 1.75, places=6)
		self.assertEqual(load_references(doc.get(REFERENCES)).seconds, 105 * 60)

	def test_a_changed_project_updates_the_draft(self):
		entry_id = self.entry()
		self.run_fetch()
		other_project = site_data.project(name="Fetch Test Second Project", customer=self.customer)
		kimai_project = self.kimai.add_project("Invented Shop", customer=self.kimai_customer)
		self.map("Project", kimai_project, other_project)
		self.kimai.update_entry(entry_id, project=kimai_project)

		self.run_fetch()

		self.assertEqual(self.timesheet(entry_id).time_logs[0].project, other_project)

	def test_an_excluded_entry_keeps_its_state_and_reason_but_takes_over_changes(self):
		entry_id = self.entry(description="Invented first text")
		self.run_fetch()
		name = self.timesheet(entry_id).name
		frappe.db.set_value(
			"Timesheet", name, {STATE: State.EXCLUDED.value, EXCLUSION_REASON: "Invented goodwill"}
		)
		self.kimai.update_entry(entry_id, description="Invented second text")

		self.run_fetch()

		doc = self.timesheet(entry_id)
		self.assertEqual(doc.get(STATE), State.EXCLUDED)
		self.assertEqual(doc.get(EXCLUSION_REASON), "Invented goodwill")
		self.assertEqual(doc.time_logs[0].description, "Invented second text")

	def test_a_description_with_markup_is_unchanged_on_the_second_fetch(self):
		entry_id = self.entry(description=MARKUP)
		self.run_fetch()
		doc = self.timesheet(entry_id)
		modified = frappe.utils.get_datetime(doc.modified)
		self.assertEqual(load_references(doc.get(REFERENCES)).description_digest, description_digest(MARKUP))

		result = self.run_fetch()

		self.assertEqual((result.counters.unchanged, result.counters.updated), (1, 0))
		self.assertEqual(frappe.utils.get_datetime(self.timesheet(entry_id).modified), modified)

	def test_a_submitted_timesheet_with_markup_is_unchanged_on_the_second_fetch(self):
		entry_id = self.entry(description=MARKUP)
		self.run_fetch()
		self.timesheet(entry_id).submit()

		result = self.run_fetch()

		self.assertEqual((result.counters.unchanged, result.counters.not_saved), (1, 0))
		self.assertEqual(result.outcome, Outcome.SUCCESS)
		self.assertFalse(self.timesheet(entry_id).get(STALE))

	def test_references_without_a_digest_are_compared_once_and_then_carry_it(self):
		entry_id = self.entry()
		self.run_fetch()
		name = self.timesheet(entry_id).name
		data = json.loads(self.timesheet(entry_id).get(REFERENCES))
		del data["version"], data["description_sha256"]
		frappe.db.set_value("Timesheet", name, REFERENCES, json.dumps(data), update_modified=False)

		result = self.run_fetch()

		self.assertEqual(result.counters.unchanged, 1)
		self.assertIsNotNone(load_references(self.timesheet(entry_id).get(REFERENCES)).description_digest)

	def test_a_submitted_timesheet_is_untouched_and_its_change_reported(self):
		entry_id = self.entry(description="Invented billed text")
		self.run_fetch()
		doc = self.timesheet(entry_id)
		doc.submit()
		# Read back from the database: the document in memory holds the time as text, a fresh one as a datetime.
		modified = frappe.utils.get_datetime(self.timesheet(entry_id).modified)
		self.kimai.update_entry(entry_id, description="Invented later text")

		result = self.run_fetch()

		doc = self.timesheet(entry_id)
		self.assertEqual(doc.docstatus, 1)
		self.assertEqual(frappe.utils.get_datetime(doc.modified), modified)
		self.assertEqual(doc.time_logs[0].description, "Invented billed text")
		# On no invoice: it must not stay billable with the old text, so it is marked.
		self.assertEqual(doc.get(STALE), Stale.CHANGED)
		self.assertEqual(result.counters.not_saved, 1)
		[detail] = result.details
		self.assertEqual((detail.entry_id, detail.reason), (entry_id, Reason.NOT_SAVED))
		self.assertTrue(detail.text.startswith("stale_changed: "))

	def test_an_unchanged_submitted_timesheet_is_counted_unchanged(self):
		entry_id = self.entry()
		self.run_fetch()
		self.timesheet(entry_id).submit()

		result = self.run_fetch()

		self.assertEqual((result.counters.unchanged, result.counters.not_saved), (1, 0))

	def test_an_entry_that_left_the_open_set_loses_its_draft(self):
		exported = self.entry()
		deleted = self.entry()
		kept = self.entry()
		self.run_fetch()
		self.kimai.update_entry(exported, exported=True)
		del self.kimai.entries[deleted]

		result = self.run_fetch()

		self.assertFalse(self.has_timesheet(exported))
		self.assertFalse(self.has_timesheet(deleted))
		self.assertTrue(self.has_timesheet(kept))
		self.assertEqual(result.counters.removed, 2)

	def test_a_submitted_timesheet_is_never_removed(self):
		entry_id = self.entry()
		self.run_fetch()
		self.timesheet(entry_id).submit()
		self.kimai.update_entry(entry_id, exported=True)

		result = self.run_fetch()

		self.assertTrue(self.has_timesheet(entry_id))
		self.assertEqual(result.counters.removed, 0)
		self.assertEqual(self.timesheet(entry_id).get(STALE), Stale.GONE)

	def test_nothing_is_removed_when_a_promised_page_answers_404(self):
		# The set shrinks between page 1 and page 2: Kimai answers the promised page 2 with 404. The drafts of the
		# entries on page 2 were never read and must stay, with a person's exclusion.
		fillers = [self.entry(billable=False) for _ in range(499)]
		unread = self.entry()
		excluded = self.entry()
		self.run_fetch()
		frappe.db.set_value(
			"Timesheet",
			self.timesheet(excluded).name,
			{STATE: State.EXCLUDED, EXCLUSION_REASON: "Invented reason"},
		)
		for filler in fillers:
			self.kimai.update_entry(filler, billable=True)
		self.kimai.before_page(2, lambda fake: fake.entries.pop(fillers[0]))

		result = self.run_fetch()

		self.assertEqual(result.outcome, Outcome.FAILED)
		self.assertEqual(result.error_code, ErrorCode.PAGING_INCONSISTENT.value)
		self.assertEqual(result.counters.removed, 0)
		self.assertTrue(self.has_timesheet(unread))
		self.assertEqual(self.timesheet(excluded).get(EXCLUSION_REASON), "Invented reason")
		self.assertEqual(self.kimai_timesheets(), 2)

	def test_nothing_is_removed_when_kimai_fails(self):
		gone = self.entry()
		self.run_fetch()
		del self.kimai.entries[gone]
		self.kimai.fail_next(ErrorCode.SERVER_ERROR)

		result = self.run_fetch()

		self.assertEqual(result.outcome, Outcome.FAILED)
		self.assertTrue(self.has_timesheet(gone))
		self.assertEqual(result.counters.removed, 0)

	def test_nothing_is_removed_when_an_entry_was_refused(self):
		gone = self.entry()
		unreadable = self.entry()
		self.run_fetch()
		del self.kimai.entries[gone]
		# A description that is no string makes the entry unreadable for the parser.
		self.kimai.update_entry(unreadable, description=12345)

		result = self.run_fetch()

		self.assertTrue(self.has_timesheet(gone))
		self.assertTrue(self.has_timesheet(unreadable))
		self.assertEqual((result.counters.removed, result.counters.refused), (0, 1))
		self.assertEqual(result.outcome, Outcome.PARTIAL)
		[detail] = result.details
		self.assertEqual((detail.entry_id, detail.reason), (unreadable, Reason.UNREADABLE))
		self.assertEqual(detail.text, "unreadable: field description could not be read")
