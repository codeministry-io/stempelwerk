"""A company has at most one Kimai connection, whatever way a second one is tried: the form, the API, a rename."""

import frappe
from frappe.client import insert, rename_doc

from stempelwerk.tests.test_connection import DOCTYPE, ConnectionCase


class ConnectionUniqueTest(ConnectionCase):
	def assert_one_each(self):
		rows = frappe.get_all(DOCTYPE, fields=["name", "company"])
		self.assertEqual(
			{(row.name, row.company) for row in rows}, {(self.first, self.first), (self.second, self.second)}
		)
		self.assertEqual(len(rows), 2)

	def test_a_second_one_is_refused_on_every_way(self):
		self.connection(self.first)
		self.connection(self.second)
		ways = {
			"the form": lambda: frappe.get_doc({"doctype": DOCTYPE, "company": self.first}).insert(),
			"the form with a name": lambda: frappe.get_doc(
				{"doctype": DOCTYPE, "company": self.first, "name": "Invented Second"}
			).insert(),
			"the API": lambda: insert({"doctype": DOCTYPE, "company": self.first}),
			"a rename of the document": lambda: frappe.rename_doc(DOCTYPE, self.second, "Invented Second"),
			"a rename over the API": lambda: rename_doc(DOCTYPE, self.second, self.first),
			"a merge of the documents": lambda: frappe.rename_doc(
				DOCTYPE, self.second, self.first, merge=True
			),
		}
		for way, call in ways.items():
			with self.subTest(way), self.assertRaises((frappe.ValidationError, frappe.DuplicateEntryError)):
				call()
			frappe.clear_messages()
			self.assert_one_each()

	def test_two_companies_with_a_connection_each_are_not_merged(self):
		self.connection(self.first)
		self.connection(self.second)
		with self.assertRaises(frappe.ValidationError):
			frappe.rename_doc("Company", self.second, self.first, merge=True)
		self.assert_one_each()
