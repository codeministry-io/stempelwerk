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
