"""A user whose User Permission names one company sees and starts nothing of the connection of another one: not over a
method of the app, not over a document or a list, and not in an event."""

from unittest.mock import patch

import frappe
import frappe.client
from frappe.api import v2
from frappe.desk.form.save import savedocs

from stempelwerk import api, api_contract
from stempelwerk.kimai import fetch
from stempelwerk.stempelwerk.doctype.kimai_connection import kimai_connection
from stempelwerk.sync import run
from stempelwerk.tests.release_case import ReleaseCase

PERIOD = "2026-11-01..2026-12-31"
USER = "one-company-only@example.com"
ROLES = ("System Manager", "Accounts Manager", "Accounts User", "Projects Manager", "Sales Manager")
OWN = (
	"Kimai Connection",
	"Kimai Mapping",
	"Kimai Fetch Log",
	"Kimai Sync Log",
	"Kimai Sync Item",
	"Stempelwerk Release",
)


class CompanyPermissionsTest(ReleaseCase):
	def setUp(self):
		super().setUp()
		for side in self.sides:
			side.entry()
			side.released = self.customer(f"Invented Released For {side.url}")
			self.release(side, "Customer", side.released)
			with patch.object(frappe, "publish_realtime"):
				fetch.fetch_and_log(side.company)
			frappe.cache.delete(fetch.lock_key(side.company))
		for side in self.sides:
			run.run_locked(side.company)
		for side in self.sides:
			self.release(side, "Activity Type", side.activity_type)
			frappe.get_doc("Activity Type", side.activity_type).save()
		if not frappe.db.exists("User", USER):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": USER,
					"first_name": "Invented One Company",
					"send_welcome_email": 0,
					"roles": [{"role": role} for role in ROLES],
				}
			).insert(ignore_permissions=True)
		frappe.get_doc(
			{"doctype": "User Permission", "user": USER, "allow": "Company", "for_value": self.a.company}
		).insert(ignore_permissions=True)
		self.foreign = {
			doctype: frappe.get_all(doctype, filters={"company": self.b.company}, pluck="name")
			for doctype in OWN
		}
		self.other = self.b.company
		frappe.set_user(USER)

	def test_every_method_refuses_the_other_company_the_same_way_as_one_that_does_not_exist(self):
		arguments = {
			"period": PERIOD,
			"customer": None,
			"state": None,
			"page": None,
			"kind": "Customer",
			"kimai_id": 7,
			"target": self.b.customer,
			"plan": "a" * 64,
			"group": "hours",
			"record_type": "Customer",
			"records": [self.b.customer],
		}
		tried = 0
		for method in api_contract.METHODS:
			if "company" not in method.arguments:
				continue
			sentences = set()
			for company in (self.other, "Invented Company Nobody Has"):
				values = {name: arguments[name] for name in method.arguments if name != "company"}
				with self.subTest(method=method.name, company=company):
					frappe.clear_messages()
					with (
						patch.object(frappe, "enqueue") as enqueue,
						self.assertRaises(frappe.PermissionError) as refused,
					):
						getattr(api, method.name)(**values, company=company)
					enqueue.assert_not_called()
					sentences.add(str(refused.exception))
			self.assertEqual(len(sentences), 1, method.name)
			tried += 1
		self.assertEqual(tried, len(api_contract.METHODS) - 1)

	def test_without_a_company_every_answer_is_about_the_own_one_alone(self):
		with patch.object(frappe, "enqueue") as enqueue:
			answers = {
				"fetch_now": api.fetch_now(),
				"fetch_status": api.fetch_status(),
				"overview": api.overview(period=PERIOD),
				"entries": api.entries(period=PERIOD),
				"setup_status": api.setup_status(),
				"releases": api.releases(record_type="Customer", records=[self.a.released, self.b.released]),
			}
		self.assertEqual([call.kwargs["company"] for call in enqueue.call_args_list], [self.a.company])
		for name, answer in answers.items():
			with self.subTest(method=name):
				text = frappe.as_json(answer)
				self.assertIn(self.a.company, text) if name != "overview" else None
				self.assertNotIn(self.other, text)
		self.assertEqual(answers["overview"]["totals"]["all"]["entries"], 1)
		self.assertEqual({row["customer"] for row in answers["overview"]["customers"]}, {self.a.customer})
		self.assertEqual(answers["overview"]["without_customer"]["entries"], 0)
		self.assertEqual(len(answers["entries"]["entries"]), 1)

	def test_no_document_and_no_list_of_the_app_shows_the_other_company(self):
		for doctype in OWN:
			with self.subTest(doctype=doctype):
				self.assertTrue(self.foreign[doctype], "nothing to hide, so the test would say nothing")
				self.assertNotIn(self.other, frappe.get_list(doctype, pluck="company", limit=0))
				for name in self.foreign[doctype]:
					self.assertFalse(frappe.has_permission(doctype, "read", doc=name))

	def test_the_methods_of_the_form_refuse_the_other_connection(self):
		calls = {
			"check_connection": {},
			"kimai_customer_choices": {},
			"move_address": {"kimai_url": "https://new.example.com", "api_token": "invented-new-token"},
		}
		requests = len(self.b.kimai.requests)
		for method, values in calls.items():
			with self.subTest(method=method), self.assertRaises(frappe.PermissionError):
				# As the form sends it: a document with a name, whatever else stands in it.
				doc = frappe.get_doc(
					{"doctype": "Kimai Connection", "name": self.other, "company": self.a.company}
				)
				getattr(doc, method)(**values)
		self.assertEqual(len(self.b.kimai.requests), requests)

	def test_whether_a_kimai_is_shared_is_not_said_of_the_other_connection(self):
		with self.assertRaises(frappe.PermissionError):
			kimai_connection.sharing(self.other)
		self.assertEqual(kimai_connection.sharing(self.a.company), {"shared": False})

	def test_no_company_a_request_names_opens_a_document_of_the_other_one(self):
		"""The right is asked about the document as it is stored: a request may put its own company, or none, into the
		field Frappe looks at."""
		for doctype in OWN:
			name = self.foreign[doctype][0]
			before = frappe.db.get_value(doctype, name, "*", as_dict=True)
			for company in (self.a.company, "", None):
				sent = frappe.get_doc(doctype, name).as_dict()
				sent["company"] = company
				ways = {
					"set_value": lambda sent=sent: frappe.client.set_value(
						sent.doctype, sent.name, {"company": sent.company, "provider": "Invented"}
					),
					"save": lambda sent=sent: frappe.client.save(frappe.as_json(sent)),
					"savedocs": lambda sent=sent: savedocs(frappe.as_json(sent), "Save"),
				}
				for way, call in ways.items():
					with (
						self.subTest(doctype=doctype, company=company, way=way),
						self.assertRaises(frappe.PermissionError),
					):
						call()
			self.assertEqual(frappe.db.get_value(doctype, name, "*", as_dict=True), before)

	def test_a_permission_limited_to_one_doctype_keeps_the_other_company_away_too(self):
		"""Frappe applies such a User Permission to that DocType alone; the app counts it for all of its own."""
		frappe.set_user("Administrator")
		for doc in frappe.get_all(
			"User Permission", filters={"user": USER, "allow": "Company"}, pluck="name"
		):
			permission = frappe.get_doc("User Permission", doc)
			permission.update({"apply_to_all_doctypes": 0, "applicable_for": "Timesheet"})
			permission.save()
		frappe.db.set_value(
			"Kimai Connection Customer",
			self.row_of_the_other_connection(),
			"kimai_customer_name",
			"Invented Foreign Customer",
		)
		frappe.set_user(USER)
		for doctype in OWN:
			with self.subTest(doctype=doctype):
				self.assertTrue(self.foreign[doctype])
				companies = {row.company for row in frappe.get_list(doctype, fields=["company"])}
				self.assertEqual(companies, {self.a.company})
				with self.assertRaises(frappe.PermissionError):
					frappe.get_doc(doctype, self.foreign[doctype][0]).check_permission("read")
		names = frappe.get_list(
			"Kimai Connection Customer",
			parent_doctype="Kimai Connection",
			fields=["kimai_customer_name"],
			pluck="kimai_customer_name",
		)
		self.assertNotIn("Invented Foreign Customer", names)

		new = {
			"Kimai Mapping": {"kind": "Activity", "kimai_id": 999, "target": self.b.activity_type},
			"Stempelwerk Release": {"reference_doctype": "Customer", "reference_name": self.b.customer},
			"Kimai Connection": {"enabled": 0},
		}
		for doctype, values in new.items():
			before = frappe.db.count(doctype)
			with self.subTest(new=doctype), self.assertRaises(frappe.PermissionError):
				frappe.client.insert({"doctype": doctype, "company": self.other, **values})
			self.assertEqual(frappe.db.count(doctype), before)
		mine = {"doctype": "Kimai Mapping", "company": self.a.company, **new["Kimai Mapping"]}
		frappe.client.insert({**mine, "target": self.a.activity_type})

	def test_no_name_of_a_new_connection_makes_it_one_of_the_other_company(self):
		"""A connection is named by its company, and Frappe sets the company to the name while it saves. The second
		version of the REST API takes a name from the request, so the company that was asked about must be the name."""
		frappe.set_user("Administrator")
		frappe.db.delete("Kimai Mapping", {"company": self.other})
		frappe.db.delete("Timesheet", {"stempelwerk_company": self.other})
		frappe.delete_doc("Kimai Connection", self.other)
		frappe.set_user(USER)
		for name, company in ((self.other, self.a.company), (self.other, self.other), (self.other, None)):
			frappe.local.form_dict = frappe._dict(
				name=name,
				company=company,
				enabled=0,
				kimai_url="https://elsewhere.example.com",
				api_token="invented",
			)
			with (
				self.subTest(company=company),
				self.assertRaises((frappe.PermissionError, frappe.ValidationError)),
			):
				v2.create_doc("Kimai Connection")
			self.assertFalse(frappe.db.exists("Kimai Connection", self.other))

	def row_of_the_other_connection(self) -> str:
		row = frappe.get_doc(
			{
				"doctype": "Kimai Connection Customer",
				"parenttype": "Kimai Connection",
				"parentfield": "kimai_customers",
				"parent": self.other,
				"kimai_customer_id": 4711,
			}
		)
		row.db_insert()
		return row.name

	def test_no_event_about_the_other_company_reaches_the_user(self):
		frappe.set_user("Administrator")
		for side, expected in ((self.a, True), (self.b, False)):
			with patch.object(frappe, "publish_realtime") as publish:
				fetch.fetch_and_log(side.company)
			calls = [call for call in publish.call_args_list if call.args[:1] == (api_contract.FETCH_EVENT,)]
			self.assertTrue(all(call.kwargs["user"] for call in calls))
			users = {call.kwargs["user"] for call in calls}
			self.assertEqual(USER in users, expected)
			frappe.cache.delete(fetch.lock_key(side.company))
