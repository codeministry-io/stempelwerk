"""A connection that has imported or mapped something is neither deleted nor led to another Kimai. The same Kimai
moves to a new address in a step of its own, with a token typed for it, and nothing is imported twice after it."""

from unittest.mock import patch

import frappe

from stempelwerk.kimai import site
from stempelwerk.tests.fake_kimai import FakeKimai
from stempelwerk.tests.two_connections import TwoConnectionsCase

CONNECTION = "Kimai Connection"
NEW_URL = "https://time.example.com"
NEW_TOKEN = "invented-token-of-the-new-address"


class ConnectionAddressTest(TwoConnectionsCase):
	def ids(self, side) -> tuple:
		return tuple(
			frappe.db.get_value(CONNECTION, side.company, ["connection_id", "instance_id", "kimai_url"])
		)

	def emptied(self, side) -> None:
		frappe.db.delete("Kimai Mapping", {"company": side.company})

	def answering(self, kimai: FakeKimai):
		hook = patch.object(site, "transport", kimai.transport())
		hook.start()
		self.addCleanup(hook.stop)

	def moved(self) -> FakeKimai:
		"""The Kimai of side a under its new address, with everything it holds."""
		kimai = self.a.kimai
		kimai.token = NEW_TOKEN
		kimai.base_url = NEW_URL
		self.answering(kimai)
		return kimai

	def move(self, url: str = NEW_URL, token: str = NEW_TOKEN) -> dict:
		return frappe.get_doc(CONNECTION, self.a.company).move_address(url, token)

	def test_a_connection_with_data_cannot_be_deleted_but_switched_off(self):
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc(CONNECTION, self.a.company)
		self.a.entry()
		self.fetch(self.a)
		self.emptied(self.a)
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc(CONNECTION, self.a.company)
		self.change(self.a, enabled=0)
		self.assertEqual(frappe.db.get_value(CONNECTION, self.a.company, "enabled"), 0)

	def test_a_connection_without_data_is_deleted_with_its_releases_and_no_others(self):
		self.emptied(self.a)
		for side in self.sides:
			frappe.get_doc(
				{
					"doctype": "Stempelwerk Release",
					"company": side.company,
					"reference_doctype": "Customer",
					"reference_name": side.customer,
				}
			).insert()
		frappe.delete_doc(CONNECTION, self.a.company)
		self.assertEqual(
			frappe.get_all(
				"Stempelwerk Release",
				pluck="company",
				filters={"company": ["in", [s.company for s in self.sides]]},
			),
			[self.b.company],
		)

	def test_another_kimai_or_none_is_refused_with_data_and_taken_without(self):
		before = self.ids(self.a)
		for url in (NEW_URL, None):
			with self.subTest(url=url), self.assertRaises(frappe.ValidationError):
				self.change(self.a, enabled=0, kimai_url=url, api_token=NEW_TOKEN)
			frappe.clear_messages()
			self.assertEqual(self.ids(self.a), before)
		self.emptied(self.a)
		self.change(self.a, kimai_url=NEW_URL, api_token=NEW_TOKEN)
		self.assertNotEqual(self.ids(self.a)[1], before[1])

	def test_after_the_move_nothing_is_imported_twice(self):
		self.change(self.a, mark_after_import=0)
		self.a.entry(id=100)
		self.fetch(self.a)
		before = self.ids(self.a)
		self.moved()

		self.assertEqual(self.move(), {"kimai_url": NEW_URL})

		self.assertEqual(self.ids(self.a), (*before[:2], NEW_URL))
		(result,) = self.fetch(self.a)
		self.assertEqual(
			(result.error_code, result.counters.created, result.counters.unchanged), (None, 0, 1)
		)
		self.assertEqual(len(self.timesheets(self.a)), 1)

	def test_the_move_is_refused_and_nothing_changes(self):
		frappe.db.set_value(
			"Kimai Mapping",
			{"company": self.a.company, "kind": "Customer"},
			"kimai_name",
			self.a.kimai.customers[7].name,
		)
		before = self.ids(self.a)
		other = FakeKimai(token=NEW_TOKEN, base_url=NEW_URL)
		other.add_customer("Invented Somebody Else", id=7)
		cases = {
			"a Kimai that knows none of the customers": lambda: (self.answering(other), self.move()),
			"a wrong token": lambda: (self.moved(), self.move(token="invented-wrong-token")),
			"no token": lambda: self.move(token=" "),
			"the token as the form shows it": lambda: self.move(token="********"),
			"the address of another connection": lambda: self.move(url=self.b.url + "/api"),
			"plain http": lambda: self.move(url="http://time.example.com"),
		}
		for name, call in cases.items():
			with self.subTest(name):
				with self.assertRaises(frappe.ValidationError) as refused:
					call()
				frappe.clear_messages()
				self.assertNotIn(NEW_TOKEN, str(refused.exception))
				self.assertEqual(self.ids(self.a), before)
				self.assertEqual(
					frappe.get_doc(CONNECTION, self.a.company).get_password("api_token"), self.a.token
				)

	def test_only_who_may_edit_the_connection_may_move_it(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc({"doctype": CONNECTION, "name": self.a.company}).move_address(NEW_URL, NEW_TOKEN)
