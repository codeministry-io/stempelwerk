"""Each request carries the token that was saved with its address, and no answer or log names one. All data is
invented."""

import json

import frappe

from stempelwerk.kimai import fetch
from stempelwerk.tests.two_connections import TwoConnectionsCase


class ConnectionTokenTest(TwoConnectionsCase):
	def test_a_token_goes_only_to_the_address_it_was_saved_with(self):
		for side in self.sides:
			side.entry(id=100)
			fetch.fetch_and_log(side.company)
		frappe.delete_doc("Timesheet", self.timesheet(self.b, 100).name)
		allowed = {(side.kimai.address, side.token) for side in self.sides}
		self.assertEqual({(r.base_url, r.token) for r in self.network.requests}, allowed)

	def test_a_save_that_asks_a_new_address_never_sends_the_stored_token_there(self):
		"""A save asks Kimai about the customers it names. An emptied token lets a new address pass the rules, and one
		of asterisks with a blank is no kept one to them, so neither may bring the stored token back."""
		frappe.db.delete("Kimai Mapping", {"company": self.a.company})
		row = {"kimai_customer_id": 4711, "kimai_customer_name": "Invented Customer"}
		self.network.requests.clear()
		for token in ("", None, "*****", " *****"):
			with self.subTest(token=token), self.assertRaises(frappe.ValidationError):
				self.change(
					self.a,
					enabled=0,
					kimai_url="https://elsewhere.example.com",
					api_token=token,
					kimai_customers=[row],
				)
			self.assertNotIn(self.a.token, [request.token for request in self.network.requests])

	def test_no_log_and_no_status_names_a_token(self):
		self.network.down(self.b.kimai)
		for side in self.sides:
			side.entry(id=100, description=f"{self.a.token} {self.b.token}")
			fetch.fetch_and_log(side.company)
		texts = [json.dumps([s.as_json() for s in fetch.statuses()], default=str)]
		for doctype in ("Kimai Fetch Log", "Error Log"):
			names = frappe.get_all(doctype, pluck="name")
			texts += [json.dumps(frappe.get_doc(doctype, name).as_dict(), default=str) for name in names]
		for side in self.sides:
			self.assertFalse([text for text in texts if side.token in text])
