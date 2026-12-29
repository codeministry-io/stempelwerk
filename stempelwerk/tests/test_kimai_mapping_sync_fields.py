"""What the master data sync keeps on a Kimai Mapping row, "Sent Fingerprint", "Sent Fields Fingerprint" and "Hidden in
Kimai", is written by the sync alone: a person who may create or change rows cannot set any of them, through the form
or through the API.

Frappe does not hold a value back because its field is read only. `read_only` is a property of the form: on the
server `Document._validate` (frappe/model/document.py:1066 at v16.61.0) and `validate_set_only_once` (line 1141)
do not look at it, and neither do frappe/model/base_document.py nor frappe/client.py, so an insert or a save over
the API stores whatever value the request names. The sync reads the fingerprint as "the sync sent this record"
(stempelwerk.sync.hooks.synced), which decides whether a record nobody released is hidden in Kimai and whether a
delete in ERPNext hides a record there, so the controller takes both fields back to what the row held. The first
test would store the posted values without that. All data is invented."""

import frappe
from frappe import client
from frappe.tests import IntegrationTestCase

from stempelwerk.mapping import site
from stempelwerk.sync import hooks
from stempelwerk.tests import site_data
from stempelwerk.tests.test_kimai_mapping import fresh_id

DOCTYPE = "Kimai Mapping"
CLERK = "kimai-mapping-sync-clerk@example.com"
MANAGER = "kimai-mapping-sync-manager@example.com"
FORGED = "f" * 64
SENT = "a" * 64


def user(email: str, role: str) -> str:
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "Invented",
				"send_welcome_email": 0,
				"roles": [{"role": role}],
			}
		).insert(ignore_permissions=True)
	return email


class SyncFieldsOfAMappingTest(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.company = site_data.company()
		self.connection_id = site_data.connection(self.company).connection_id
		self.customer = site_data.customer("Kimai Mapping Sync Fields Customer")
		# The tests of the class share a transaction: no row of the test before is left on the customer.
		frappe.db.delete(DOCTYPE, {"target": self.customer})
		self.clerk = user(CLERK, "Accounts User")
		self.manager = user(MANAGER, "Accounts Manager")

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def stored(self, name: str) -> tuple[str | None, int]:
		return frappe.db.get_value(DOCTYPE, name, ["sent_fingerprint", "hidden_in_kimai"])

	def test_an_insert_over_the_api_by_an_accounts_user_stores_neither_field(self):
		kimai_id = fresh_id()
		frappe.set_user(self.clerk)

		row = client.insert(
			{
				"doctype": DOCTYPE,
				"company": self.company,
				"kind": "Customer",
				"kimai_id": kimai_id,
				"target": self.customer,
				"sent_fingerprint": FORGED,
				"hidden_in_kimai": 1,
			}
		)

		frappe.set_user("Administrator")
		self.assertEqual(self.stored(row["name"]), (None, 0))
		self.assertFalse(hooks.synced(self.company, "Customer", self.customer))

	def test_a_save_over_the_api_by_an_accounts_manager_leaves_both_fields_as_the_sync_wrote_them(self):
		kimai_id = fresh_id()
		site.write_synced(self.company, "Customer", kimai_id, "Invented Customer In Kimai", self.customer)
		site.note_sent(self.company, "Customer", kimai_id, "Invented Customer In Kimai", SENT, hidden=True)
		name = f"{self.connection_id}-Customer-{kimai_id}"
		self.assertEqual(self.stored(name), (SENT, 1))
		frappe.set_user(self.manager)

		row = client.get(DOCTYPE, name)
		row.update({"sent_fingerprint": FORGED, "hidden_in_kimai": 0, "kimai_name": "Invented Other Name"})
		client.save(row)
		client.set_value(DOCTYPE, name, "sent_fingerprint", "")

		frappe.set_user("Administrator")
		self.assertEqual(self.stored(name), (SENT, 1))
		# What a person may change is still changed.
		self.assertEqual(frappe.db.get_value(DOCTYPE, name, "kimai_name"), "Invented Other Name")

	def test_a_row_made_by_hand_cannot_be_given_a_fingerprint_afterwards(self):
		kimai_id = fresh_id()
		frappe.set_user(self.manager)
		row = client.insert(
			{
				"doctype": DOCTYPE,
				"company": self.company,
				"kind": "Customer",
				"kimai_id": kimai_id,
				"target": self.customer,
			}
		)

		client.set_value(DOCTYPE, row["name"], "sent_fingerprint", FORGED)
		client.set_value(DOCTYPE, row["name"], "hidden_in_kimai", 1)

		frappe.set_user("Administrator")
		self.assertEqual(self.stored(row["name"]), (None, 0))

	def test_the_sync_still_writes_both_fields(self):
		kimai_id = fresh_id()
		site.write_synced(self.company, "Customer", kimai_id, "Invented Customer In Kimai", self.customer)

		site.note_sent(self.company, "Customer", kimai_id, "Invented Customer In Kimai", SENT, hidden=True)

		self.assertEqual(self.stored(f"{self.connection_id}-Customer-{kimai_id}"), (SENT, 1))
		self.assertTrue(hooks.synced(self.company, "Customer", self.customer))

	def fields_sent(self, name: str) -> str | None:
		return frappe.db.get_value(DOCTYPE, name, "sent_fields_fingerprint")

	def test_nobody_gives_a_row_the_fingerprint_of_the_fields_or_takes_it_away(self):
		kimai_id = fresh_id()
		frappe.set_user(self.manager)
		values = {"doctype": DOCTYPE, "company": self.company, "kind": "Project", "kimai_id": kimai_id}
		name = client.insert({**values, "target": self.project(), "sent_fields_fingerprint": FORGED})["name"]
		self.assertIsNone(self.fields_sent(name))
		client.set_value(DOCTYPE, name, "sent_fields_fingerprint", FORGED)
		self.assertIsNone(self.fields_sent(name))

		site.note_fields_sent(self.company, kimai_id, SENT)
		for value in (FORGED, ""):
			client.set_value(DOCTYPE, name, "sent_fields_fingerprint", value)
			self.assertEqual(self.fields_sent(name), SENT)

	def test_a_row_that_is_pointed_at_another_project_has_sent_no_fields(self):
		kimai_id = fresh_id()
		site.write_synced(self.company, "Project", kimai_id, "Invented Project In Kimai", self.project())
		site.note_fields_sent(self.company, kimai_id, SENT)
		name = f"{self.connection_id}-Project-{kimai_id}"

		client.set_value(DOCTYPE, name, "target", self.project("Kimai Mapping Sync Fields Other Project"))

		self.assertIsNone(self.fields_sent(name))

	def project(self, name: str = "Kimai Mapping Sync Fields Project") -> str:
		return site_data.project(name=name, customer=self.customer, company=self.company)
