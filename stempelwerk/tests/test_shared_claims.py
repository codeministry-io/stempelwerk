"""A connection that leads to the Kimai of another one has to show that it may: with a token that Kimai accepts and
that sees the customers it claims. Otherwise an address alone would take the entries of another company away. All data
is invented."""

from unittest.mock import patch

import frappe

from stempelwerk.kimai import site
from stempelwerk.stempelwerk.doctype.kimai_connection.kimai_connection import KimaiConnection
from stempelwerk.tests.shared_connections import SharedKimaiCase
from stempelwerk.timesheet_fields import COMPANY

DOCTYPE = "Kimai Connection"


class SharedClaimsTest(SharedKimaiCase):
	def setUp(self):
		super().setUp()
		frappe.db.delete("Kimai Mapping", {"company": self.a.company})
		frappe.delete_doc(DOCTYPE, self.a.company)
		self.change(self.b, kimai_customers=[])

	def join(self, **values):
		return frappe.get_doc(
			{"doctype": DOCTYPE, "company": self.a.company, "enabled": 0, "kimai_url": self.b.url, **values}
		).insert()

	def test_an_address_alone_takes_nothing_from_the_other_connection(self):
		self.b.entry()
		self.fetch(self.b)
		for values in (
			{},
			{"kimai_customers": self.rows(self.b.kimai_customer)},
			{"api_token": "invented-wrong-token", "kimai_customers": self.rows(self.b.kimai_customer)},
		):
			with self.subTest(values=sorted(values)), self.assertRaises(frappe.ValidationError):
				self.join(**values)
			self.assertEqual(site.siblings(self.b.company), [])
		self.b.entry()
		self.fetch(self.b)
		self.assertEqual(frappe.db.count("Timesheet", {COMPANY: self.b.company}), 2)

	def test_a_customer_the_token_does_not_see_cannot_be_claimed(self):
		with self.assertRaisesRegex(frappe.ValidationError, "does not show these customers"):
			self.join(api_token=self.b.token, kimai_customers=self.rows(4711))
		doc = self.join(api_token=self.b.token, kimai_customers=self.rows(self.a.kimai_customer))
		self.assertEqual(site.siblings(self.b.company), [doc.name])
		with self.assertRaisesRegex(frappe.ValidationError, "does not show these customers"):
			self.change(self.a, kimai_customers=self.rows(self.a.kimai_customer, 4711))

	def test_a_save_that_claims_nothing_new_does_not_ask_kimai(self):
		self.join(api_token=self.b.token, kimai_customers=self.rows(self.a.kimai_customer))
		self.kimai.requests.clear()
		self.change(self.a, start_date="2026-12-01")
		self.change(self.a, kimai_customers=[])
		self.assertEqual(self.kimai.requests, [])

	def test_the_customers_of_the_others_are_read_as_they_are_committed(self):
		self.join(api_token=self.b.token)
		with patch.object(site, "customers_of", wraps=site.customers_of) as read:
			self.change(self.a, kimai_customers=self.rows(self.a.kimai_customer))
		self.assertTrue(read.call_args.kwargs.get("for_update"))

	def test_a_connection_saved_in_between_is_seen_and_asked_about(self):
		"""The plain read of a transaction does not show what another one committed since; the locking one does."""
		shared = KimaiConnection._shared_instance

		def late(doc, *, for_update=False):
			return shared(doc, for_update=True) if for_update else None

		with patch.object(KimaiConnection, "_shared_instance", late):
			self.assertRaises(frappe.ValidationError, self.join)
			doc = self.join(api_token=self.b.token)
		self.assertEqual(site.siblings(self.b.company), [doc.name])
