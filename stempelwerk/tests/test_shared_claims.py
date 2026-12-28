"""A connection that leads to the Kimai of another one has to show that it may: with a token that Kimai accepts and
that sees the customers it claims. Otherwise an address alone would take the entries of another company away. All data
is invented."""

from unittest.mock import patch

import frappe
import frappe.client
from frappe.desk.form.save import savedocs

from stempelwerk.kimai import site
from stempelwerk.stempelwerk.doctype.kimai_connection.kimai_connection import KimaiConnection
from stempelwerk.tests.fake_kimai import FakeKimai, FakeKimaiNetwork
from stempelwerk.tests.shared_connections import SharedKimaiCase
from stempelwerk.timesheet_fields import COMPANY

DOCTYPE = "Kimai Connection"
ROW = "Kimai Connection Customer"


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

	def test_no_row_of_the_list_is_written_past_its_connection(self):
		"""Frappe saves a row of a child table on its own as well and asks for the right to the parent alone. What a
		connection may name is checked by the connection, so nothing but its own save changes the list."""
		self.join(api_token=self.b.token, kimai_customers=self.rows(self.a.kimai_customer))
		self.change(self.b, kimai_customers=self.rows(self.b.kimai_customer))
		(own,) = frappe.get_all(ROW, filters={"parent": self.a.company}, pluck="name")
		new = {
			"doctype": ROW,
			"__islocal": 1,
			"parenttype": DOCTYPE,
			"parentfield": "kimai_customers",
			"parent": self.a.company,
			"kimai_customer_id": self.b.kimai_customer,
			"kimai_customer_name": "Invented",
		}
		changed = {**frappe.get_doc(ROW, own).as_dict(), "kimai_customer_id": self.b.kimai_customer}
		ways = {
			"client.save": lambda: frappe.client.save(frappe.as_json(new)),
			"savedocs": lambda: savedocs(frappe.as_json({**new, "name": "new-row-1"}), "Save"),
			"client.insert": lambda: frappe.client.insert(dict(new)),
			"client.save of a row": lambda: frappe.client.save(frappe.as_json(changed)),
			"client.set_value of a row": lambda: frappe.client.set_value(
				ROW, own, "kimai_customer_id", self.b.kimai_customer
			),
			"a request to change the row": lambda: frappe.get_doc(changed).save(),
			"a request to delete the row": lambda: frappe.delete_doc(ROW, own),
		}
		for way, call in ways.items():
			with self.subTest(way=way), self.assertRaises(frappe.ValidationError):
				call()
			self.assertEqual(site.customers_of([self.a.company]), {self.a.kimai_customer})
		self.b.entry()
		(result,) = self.fetch(self.b)
		self.assertEqual((result.counters.created, result.counters.undistributed), (1, 0))
		# By way of the connection a row goes, as a person takes it off the list.
		frappe.client.delete(ROW, own)
		self.assertEqual(site.customers_of([self.a.company]), frozenset())

	def test_who_joins_a_kimai_learns_that_the_other_connection_lists_no_customers(self):
		"""From here on the first connection imports only what its list names, and it has none yet."""
		frappe.clear_messages()
		self.join(api_token=self.b.token)
		(said,) = [one.message for one in frappe.message_log if "imports nothing" in one.message]
		self.assertNotIn(self.b.company, said)
		frappe.clear_messages()
		self.change(self.b, kimai_customers=self.rows(self.b.kimai_customer))
		frappe.delete_doc(DOCTYPE, self.a.company)
		self.join(api_token=self.b.token)
		self.assertEqual([one for one in frappe.message_log if "imports nothing" in one.message], [])

	def test_only_who_may_see_every_connection_to_a_kimai_moves_one_of_them(self):
		"""Both count as one Kimai by their instance, so a connection moved to a server of someone's own would speak
		for the Kimai of the other company: for its entries, its customers and what the sync knows of it."""
		self.join(api_token=self.b.token)
		user = "invented-mover@example.com"
		frappe.get_doc(
			{
				"doctype": "User",
				"email": user,
				"first_name": "Invented Mover",
				"send_welcome_email": 0,
				"roles": [{"role": "Accounts Manager"}],
			}
		).insert(ignore_permissions=True)
		permission = frappe.get_doc(
			{"doctype": "User Permission", "user": user, "allow": "Company", "for_value": self.a.company}
		).insert(ignore_permissions=True)
		elsewhere = FakeKimai(token="invented-elsewhere", base_url="https://elsewhere.example.com")
		network = FakeKimaiNetwork(self.kimai, elsewhere)
		with patch.object(site, "transport", network.transport()):
			frappe.set_user(user)
			with self.assertRaises(frappe.PermissionError) as refused:
				frappe.get_doc(DOCTYPE, self.a.company).move_address(elsewhere.base_url, elsewhere.token)
			self.assertNotIn(self.b.company, str(refused.exception))
			self.assertEqual(network.requests, [])
			self.assertEqual(frappe.db.get_value(DOCTYPE, self.a.company, "kimai_url"), self.b.url)

			frappe.set_user("Administrator")
			permission.delete()
			frappe.set_user(user)
			frappe.get_doc(DOCTYPE, self.a.company).move_address(elsewhere.base_url, elsewhere.token)
		self.assertEqual(frappe.db.get_value(DOCTYPE, self.a.company, "kimai_url"), elsewhere.base_url)
