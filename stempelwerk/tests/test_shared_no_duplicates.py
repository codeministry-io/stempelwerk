"""One Kimai, two companies: no entry becomes a Timesheet of both, and no Kimai customer stands in two lists."""

import frappe

from stempelwerk.tests.shared_connections import SharedKimaiCase
from stempelwerk.timesheet_fields import EXPORT_PENDING, KIMAI_ID, STALE


class SharedNoDuplicatesTest(SharedKimaiCase):
	def holders(self, entry: int) -> list[str]:
		return frappe.get_all("Timesheet", filters={KIMAI_ID: str(entry)}, pluck="company")

	def without_marks(self) -> None:
		for side in self.sides:
			self.change(side, mark_after_import=0)

	def test_both_fetched_twice_keep_each_entry_once(self):
		self.without_marks()
		entries = {side.entry(): side.company for side in self.sides}
		self.fetch()
		self.assertEqual([r.counters.created for r in self.fetch()], [0, 0])
		self.assertEqual(
			{entry: self.holders(entry) for entry in entries}, {e: [c] for e, c in entries.items()}
		)

	def test_a_customer_in_two_lists_is_refused(self):
		for address in (self.b.url, "https://KIMAI.example.com:443/api/"):
			with self.subTest(address=address), self.assertRaises(frappe.ValidationError) as refused:
				frappe.db.set_value("Kimai Connection", self.b.company, "kimai_url", address)
				self.change(self.b, kimai_customers=self.rows(self.b.kimai_customer, self.a.kimai_customer))
			self.assertIn("already belong to another connection", str(refused.exception))
			self.assertNotIn(self.a.company, str(refused.exception))
			frappe.clear_messages()

	def test_a_customer_twice_in_one_list_or_without_an_id_is_refused(self):
		for rows in (self.rows(self.a.kimai_customer) * 2, self.rows(0)):
			with self.subTest(rows=rows), self.assertRaises(frappe.ValidationError):
				self.change(self.a, kimai_customers=rows)
			frappe.clear_messages()

	def test_a_customer_that_goes_to_the_other_company_takes_its_open_entries_along(self):
		self.without_marks()
		entry = self.a.entry()
		self.fetch()
		self.assertEqual(self.holders(entry), [self.a.company])

		self.change(self.a, kimai_customers=[])
		self.change(self.b, kimai_customers=self.rows(self.b.kimai_customer, self.a.kimai_customer))
		# The other company fetches first: the entry is still held, so it is reported and made nowhere twice.
		(early,) = self.fetch(self.b)
		self.assertEqual((early.counters.created, early.counters.not_saved), (0, 1))
		self.assertEqual(self.holders(entry), [self.a.company])

		(left,) = self.fetch(self.a)
		self.assertEqual(left.counters.removed, 1)
		self.fetch(self.b)
		self.assertEqual(self.holders(entry), [self.b.company])

	def test_a_submitted_timesheet_stays_with_its_company_and_says_that_it_is_stale(self):
		self.without_marks()
		entry = self.a.entry()
		self.fetch()
		self.timesheet(self.a, entry).submit()
		self.change(self.a, kimai_customers=[])
		self.change(self.b, kimai_customers=self.rows(self.b.kimai_customer, self.a.kimai_customer))

		self.fetch()

		self.assertEqual(self.holders(entry), [self.a.company])
		self.assertTrue(self.timesheet(self.a, entry).get(STALE))

	def test_the_log_of_both_says_why_an_entry_of_a_submitted_timesheet_stays_where_it_is(self):
		self.without_marks()
		entry = self.a.entry()
		self.fetch()
		self.timesheet(self.a, entry).submit()
		self.change(self.a, kimai_customers=[])
		self.change(self.b, kimai_customers=self.rows(self.b.kimai_customer, self.a.kimai_customer))

		former, new = self.fetch()

		for result, code in ((former, "stale_moved"), (new, "held_elsewhere")):
			(detail,) = [one for one in result.details if one.entry_id == entry]
			self.assertIn(code, detail.text)
			for side in self.sides:
				self.assertNotIn(side.company, detail.text)

	def moved(self) -> int:
		"""An entry that is a draft of the first company while its customer goes to the second one."""
		self.without_marks()
		entry = self.a.entry()
		self.fetch()
		self.change(self.a, kimai_customers=[])
		self.change(self.b, kimai_customers=self.rows(self.b.kimai_customer, self.a.kimai_customer))
		return entry

	def test_an_entry_whose_mark_is_pending_goes_to_the_other_company_unmarked(self):
		entry = self.moved()
		name = self.timesheet(self.a, entry).name
		frappe.db.set_value("Timesheet", name, EXPORT_PENDING, 1)
		self.change(self.a, mark_after_import=1)
		(left,) = self.fetch(self.a)
		self.assertFalse(self.kimai.entry(entry).exported)
		self.assertEqual((left.counters.removed, left.counters.marked), (1, 0))
		self.fetch(self.b)
		self.assertEqual(self.holders(entry), [self.b.company])

	def test_the_draft_of_a_connection_that_no_longer_fetches_makes_room(self):
		entry = self.moved()
		self.change(self.a, enabled=0)
		(result,) = self.fetch(self.b)
		self.assertEqual((result.counters.created, result.counters.not_saved), (1, 0))
		self.assertEqual(self.holders(entry), [self.b.company])

	def test_a_submitted_timesheet_of_a_connection_that_no_longer_fetches_stays(self):
		entry = self.moved()
		self.timesheet(self.a, entry).submit()
		self.change(self.a, enabled=0)
		(result,) = self.fetch(self.b)
		self.assertEqual((result.counters.created, result.counters.not_saved), (0, 1))
		self.assertEqual(self.holders(entry), [self.a.company])
