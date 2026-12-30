"""One Kimai, two companies: a person maps no project of a customer that belongs to the other connection, by the form,
the REST API or the import overview. The mapping does not know the customer of its Kimai project, so Kimai is asked,
and only where a second connection leads to the same Kimai. All data is invented."""

from unittest.mock import patch

import frappe
import frappe.client
from frappe.desk.form.save import savedocs
from frappe.handler import run_doc_method

from stempelwerk import api
from stempelwerk.kimai import site
from stempelwerk.kimai.client import ErrorCode
from stempelwerk.mapping import site as mapping_site
from stempelwerk.stempelwerk.doctype.kimai_mapping.kimai_mapping import KimaiMapping
from stempelwerk.tests import site_data
from stempelwerk.tests.shared_connections import SharedKimaiCase

DOCTYPE = "Kimai Mapping"
USER = "stempelwerk-map-one-company@example.com"
ELSEWHERE = "belongs to a customer of another connection"


class SharedProjectMappingTest(SharedKimaiCase):
	def setUp(self):
		super().setUp()
		self.target = self.new_target("Shared Test Project To Map")
		self.kimai.requests.clear()
		frappe.clear_messages()

	def new_target(self, name: str) -> str:
		return site_data.project(name=name, customer=self.a.customer, company=self.a.company)

	def customer_of(self, holder: str) -> int:
		"""A customer of the shared Kimai that the other connection lists, only maps, or does not know."""
		customer = self.kimai.add_customer(f"Invented Customer, {holder}")
		self.claim(holder, customer)
		return customer

	def claim(self, holder: str, customer: int) -> None:
		if holder == "listed":
			self.change(self.b, kimai_customers=self.rows(self.b.kimai_customer, customer))
		elif holder == "mapped":
			self.map(self.b, "Customer", customer, self.b.customer)

	def values(self, kimai_id: int, **values) -> dict:
		return {
			"doctype": DOCTYPE,
			"company": self.a.company,
			"kind": "Project",
			"kimai_id": kimai_id,
			"target": self.target,
			**values,
		}

	def row(self, kimai_id: int):
		return frappe.db.get_value(
			DOCTYPE,
			{"company": self.a.company, "kind": "Project", "kimai_id": kimai_id},
			["name", "target"],
			as_dict=True,
		)

	def test_no_request_has_the_kimai_of_a_company_asked_the_user_may_not_see(self):
		"""Frappe judges the stored row of the name in a request and hands on the document of the request."""
		frappe.get_doc(
			{
				"doctype": "User",
				"email": USER,
				"first_name": "Invented One Company",
				"send_welcome_email": 0,
				"roles": [{"role": "Accounts Manager"}],
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{"doctype": "User Permission", "user": USER, "allow": "Company", "for_value": self.a.company}
		).insert(ignore_permissions=True)
		mine = self.row(self.a.kimai_project).name
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(USER)

		forged = {**self.values(999), "name": mine, "__islocal": 1, "company": self.b.company}
		with self.assertRaises(frappe.PermissionError):
			run_doc_method("invented", docs=frappe.as_json(forged))

		self.assertEqual(self.kimai.requests, [])

	def by_map(self, kimai_id: int, target: str):
		return api.map(company=self.a.company, kind="Project", kimai_id=str(kimai_id), target=target)

	def ways_to_make(self, kimai_id: int) -> dict:
		new = {**self.values(kimai_id), "__islocal": 1, "name": "new-kimai-mapping-1"}
		return {
			"form": lambda: savedocs(frappe.as_json(new), "Save"),
			"REST": lambda: frappe.client.insert(self.values(kimai_id)),
			"REST with the flag of the sync": lambda: frappe.client.insert(
				self.values(kimai_id, flags={"stempelwerk_sync_writes": True})
			),
			"overview": lambda: self.by_map(kimai_id, self.target),
		}

	def ways_to_change(self, kimai_id: int, target: str) -> dict:
		name = self.row(kimai_id).name
		return {
			"form": lambda: savedocs(
				frappe.as_json({**frappe.get_doc(DOCTYPE, name).as_dict(), "target": target}), "Save"
			),
			"REST": lambda: frappe.client.set_value(DOCTYPE, name, "target", target),
			"overview": lambda: self.by_map(kimai_id, target),
		}

	def assert_refused(self, call, reason: str) -> None:
		frappe.clear_messages()
		with self.assertRaises(frappe.ValidationError) as refused:
			call()
		said = f"{refused.exception} {frappe.get_message_log()}"
		self.assertIn(reason, said)
		self.assertNotIn(self.b.company, said)

	def assert_not_made(self, call, kimai_id: int, reason: str) -> None:
		try:
			self.assert_refused(call, reason)
			self.assertIsNone(self.row(kimai_id))
		finally:
			# Each way starts without the row, also where the one before it made it.
			frappe.db.delete(DOCTYPE, {"company": self.a.company, "kind": "Project", "kimai_id": kimai_id})

	def test_a_new_mapping_to_a_project_of_the_other_connection_is_refused(self):
		for holder in ("listed", "mapped"):
			project = self.kimai.add_project(f"Invented {holder}", customer=self.customer_of(holder))
			for way, call in self.ways_to_make(project).items():
				with self.subTest(holder=holder, way=way):
					self.assert_not_made(call, project, ELSEWHERE)

	def test_an_older_mapping_stays_and_is_refused_only_with_another_target(self):
		other = self.new_target("Shared Test Project To Map Next")
		for holder in ("listed", "mapped"):
			customer = self.customer_of("nobody's")
			project = self.kimai.add_project(f"Invented older {holder}", customer=customer)
			self.by_map(project, self.target)
			self.claim(holder, customer)
			self.kimai.requests.clear()

			frappe.client.set_value(DOCTYPE, self.row(project).name, "kimai_name", "Invented Name")
			for call in self.ways_to_change(project, self.target).values():
				call()
			self.assertEqual(self.kimai.requests, [])

			for way, call in self.ways_to_change(project, other).items():
				with self.subTest(holder=holder, way=way):
					self.assert_refused(call, ELSEWHERE)
					self.assertEqual(self.row(project).target, self.target)

	def test_a_project_of_an_own_customer_and_of_one_nobody_holds_is_mapped(self):
		both = self.customer_of("mapped")
		self.change(self.a, kimai_customers=self.rows(self.a.kimai_customer, both))
		customers = {
			"own": self.a.kimai_customer,
			"own, and mapped by the other": both,
			"nobody's": self.customer_of("nobody's"),
		}
		for holder, customer in customers.items():
			with self.subTest(holder=holder):
				project = self.kimai.add_project(f"Invented {holder}", customer=customer)
				self.by_map(project, self.target)
				self.assertEqual(self.row(project).target, self.target)

	def test_without_an_answer_about_the_project_the_mapping_is_refused_with_the_reason(self):
		project = self.kimai.add_project("Invented Own Project", customer=self.a.kimai_customer)
		cases = {
			"unreachable": (
				lambda: self.kimai.fail_next(ErrorCode.UNREACHABLE),
				project,
				"could not be reached",
			),
			"not allowed": (lambda: self.kimai.answer_next(403), project, "may not list the projects"),
			"not seen": (lambda: None, 4711, "does not show project 4711"),
		}
		for case, (prepare, kimai_id, reason) in cases.items():
			for way in ("form", "REST", "overview"):
				with self.subTest(case=case, way=way):
					prepare()
					self.assert_not_made(self.ways_to_make(kimai_id)[way], kimai_id, reason)

	def test_kimai_is_asked_before_the_row_is_locked(self):
		events = []
		load, inner = KimaiMapping.load_doc_before_save, site.transport

		def locking(doc, **options):
			events.append("locked")
			return load(doc, **options)

		def asking(request):
			events.append("asked")
			return inner(request)

		with (
			patch.object(KimaiMapping, "load_doc_before_save", locking),
			patch.object(site, "transport", asking),
		):
			self.by_map(self.a.kimai_project, self.target)
		self.assertEqual(events, ["asked", "locked"])

	def test_only_a_project_in_a_shared_kimai_is_asked_about_and_none_the_sync_maps(self):
		activity = self.kimai.add_activity("Invented Activity To Map")
		self.map(self.a, "Activity", activity, self.a.activity_type)
		project = self.kimai.add_project("Invented Synced Project", customer=self.a.kimai_customer)
		mapping_site.write_synced(self.a.company, "Project", project, "Invented Synced Project", self.target)
		frappe.db.delete(DOCTYPE, {"company": self.b.company})
		frappe.delete_doc("Kimai Connection", self.b.company)
		self.by_map(self.a.kimai_project, self.target)
		self.assertEqual(self.kimai.requests, [])
