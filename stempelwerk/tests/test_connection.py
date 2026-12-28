"""Kimai Connection: one document per company, named like it. The company stays, and a renamed company takes its
connection along. All data is invented."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from stempelwerk.kimai import site
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import FakeKimai

DOCTYPE = "Kimai Connection"
TOKEN = "invented-token-of-a-connection"


class ConnectionCase(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.first = site_data.company()
		self.second = site_data.second_company()
		# The second connection to one Kimai is made only with a token that Kimai accepts.
		self.kimai = FakeKimai(token=TOKEN, base_url="https://kimai.example.com")
		hook = patch.object(site, "transport", self.kimai.transport())
		hook.start()
		self.addCleanup(hook.stop)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		super().tearDown()

	def connection(self, company, **values):
		return frappe.get_doc(
			{
				"doctype": DOCTYPE,
				"company": company,
				"kimai_url": "https://kimai.example.com",
				"api_token": TOKEN,
				"start_date": "2026-11-01",
				**values,
			}
		).insert()


class ConnectionTest(ConnectionCase):
	def test_each_company_has_a_document_named_like_it(self):
		for company in (self.first, self.second):
			self.assertEqual(self.connection(company).name, company)
		self.assertEqual(set(frappe.get_all(DOCTYPE, pluck="name")), {self.first, self.second})

	def test_the_company_is_required_and_stays(self):
		with self.assertRaises(frappe.ValidationError):
			self.connection(None)
		doc = self.connection(self.first)
		doc.company = self.second
		doc.save()
		self.assertEqual(frappe.db.get_value(DOCTYPE, self.first, "company"), self.first)

	def test_the_ids_are_made_once_and_no_request_changes_them(self):
		doc = self.connection(self.first, connection_id="chosen", instance_id="chosen")
		made = (doc.connection_id, doc.instance_id)
		self.assertNotIn("chosen", made)
		self.assertTrue(all(made))
		doc.update({"connection_id": "chosen", "instance_id": "chosen", "last_outcome": "Success"})
		doc.save()
		stored = frappe.db.get_value(
			DOCTYPE, self.first, ["connection_id", "instance_id", "last_outcome"], as_dict=True
		)
		self.assertEqual((stored.connection_id, stored.instance_id), made)
		self.assertFalse(stored.last_outcome)

	def test_two_connections_share_the_instance_only_at_the_same_address(self):
		first = self.connection(self.first)
		second = self.connection(self.second, kimai_url="https://KIMAI.example.com:443/api")
		self.assertEqual(first.instance_id, second.instance_id)
		self.assertNotEqual(first.connection_id, second.connection_id)
		second.delete()
		other = self.connection(self.second, kimai_url="https://other.example.com")
		self.assertNotEqual(first.instance_id, other.instance_id)

	def test_a_renamed_company_takes_its_connection_and_token_along(self):
		doc = self.connection(self.first)
		renamed = "Stempelwerk Renamed Test Company"
		frappe.rename_doc("Company", self.first, renamed)
		self.assertFalse(frappe.db.exists(DOCTYPE, self.first))
		moved = frappe.get_doc(DOCTYPE, renamed)
		self.assertEqual((moved.company, moved.connection_id), (renamed, doc.connection_id))
		self.assertEqual(moved.get_password("api_token"), TOKEN)

	def test_a_kept_token_never_follows_to_another_server(self):
		doc = self.connection(self.first)
		doc.reload()
		doc.kimai_url = "https://other.example.com"
		with self.assertRaises(frappe.ValidationError):
			doc.save()
