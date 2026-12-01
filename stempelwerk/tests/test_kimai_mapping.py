"""The DocType Kimai Mapping on a site: one row per Kimai thing against a real ERPNext document, the DocType of the
target taken from the kind and never from the request, kind and Kimai id fixed once saved, the table the later
fetches read, and who may do what."""

import itertools

import frappe
from frappe.tests import IntegrationTestCase

from stempelwerk.mapping import site
from stempelwerk.mapping.rules import MappingKind, MappingRow, document_name

DOCTYPE = "Kimai Mapping"
RIGHTS = ("read", "write", "create", "delete", "submit", "cancel", "amend")
PERMISSIONS = {
	"Accounts Manager": {"read", "write", "create", "delete"},
	"System Manager": {"read", "write", "create", "delete"},
	"Accounts User": {"read", "create"},
}
CLERK = "kimai-mapping-clerk@example.com"

# Invented Kimai ids, far above what the other tests of the site use, one fresh id per row.
_IDS = itertools.count(970001)


def fresh_id() -> int:
	return next(_IDS)


def any_name(doctype: str) -> str | None:
	names = frappe.get_all(doctype, pluck="name", limit=1, order_by="creation asc")
	return names[0] if names else None


def make_customer(name: str = "Kimai Mapping Test Customer", disabled: int = 0) -> str:
	if not frappe.db.exists("Customer", name):
		frappe.get_doc(
			{"doctype": "Customer", "customer_name": name, "customer_type": "Company", "disabled": disabled}
		).insert(ignore_permissions=True, ignore_mandatory=True)
	return name


def make_project() -> str:
	existing = frappe.db.get_value("Project", {"project_name": "Kimai Mapping Test Project"})
	if existing:
		return existing
	project = frappe.get_doc(
		{
			"doctype": "Project",
			"project_name": "Kimai Mapping Test Project",
			"company": any_name("Company"),
		}
	).insert(ignore_permissions=True, ignore_mandatory=True)
	return project.name


def make_activity_type() -> str:
	name = "Kimai Mapping Test Consulting"
	if not frappe.db.exists("Activity Type", name):
		frappe.get_doc({"doctype": "Activity Type", "activity_type": name}).insert(
			ignore_permissions=True, ignore_mandatory=True
		)
	return name


def make_employee() -> str:
	existing = frappe.db.get_value("Employee", {"first_name": "Kimai Mapping Test"})
	if existing:
		return existing
	employee = frappe.get_doc(
		{
			"doctype": "Employee",
			"first_name": "Kimai Mapping Test",
			"company": any_name("Company"),
			"gender": any_name("Gender"),
			"date_of_birth": "1990-04-12",
			"date_of_joining": "2026-01-05",
			"status": "Active",
		}
	).insert(ignore_permissions=True, ignore_mandatory=True)
	return employee.name


def mapping(kind: str, target: str, kimai_id: int | None = None, **values) -> frappe.model.document.Document:
	return frappe.get_doc(
		{
			"doctype": DOCTYPE,
			"kind": kind,
			"kimai_id": fresh_id() if kimai_id is None else kimai_id,
			"kimai_name": f"Invented {kind}",
			"target": target,
			**values,
		}
	)


class KimaiMappingTest(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.targets = {
			"Customer": ("Customer", make_customer()),
			"Project": ("Project", make_project()),
			"Activity": ("Activity Type", make_activity_type()),
			"User": ("Employee", make_employee()),
		}

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_a_row_can_be_made_for_each_kind_against_a_real_target(self):
		for kind in MappingKind:
			with self.subTest(kind=kind):
				doctype, target = self.targets[kind]
				row = mapping(kind, target).insert()
				self.assertEqual(row.name, document_name(kind, row.kimai_id))
				self.assertEqual((row.target_doctype, row.target), (doctype, target))
				saved = frappe.get_doc(DOCTYPE, row.name)
				self.assertEqual((saved.kind, saved.kimai_id, saved.target), (kind, row.kimai_id, target))

	def test_several_kimai_things_may_point_at_the_same_target(self):
		_doctype, customer = self.targets["Customer"]
		first = mapping("Customer", customer).insert()
		second = mapping("Customer", customer).insert()
		self.assertNotEqual(first.name, second.name)

	def test_a_second_row_for_the_same_kind_and_kimai_id_is_refused(self):
		_doctype, customer = self.targets["Customer"]
		kimai_id = fresh_id()
		mapping("Customer", customer, kimai_id).insert()
		other = make_customer("Kimai Mapping Other Customer")
		with self.assertRaises(frappe.DuplicateEntryError):
			mapping("Customer", other, kimai_id).insert()
		# The same id of another kind is another Kimai thing.
		mapping("Project", self.targets["Project"][1], kimai_id).insert()

	def test_the_database_itself_refuses_a_second_row_for_the_same_kind_and_kimai_id(self):
		_doctype, customer = self.targets["Customer"]
		kimai_id = fresh_id()
		mapping("Customer", customer, kimai_id).insert()
		# Past every check of the controller, straight to the table: the name is the primary key.
		twin = mapping("Customer", customer, kimai_id, target_doctype="Customer")
		twin.name = document_name("Customer", kimai_id)
		with self.assertRaises(frappe.DuplicateEntryError):
			twin.db_insert()

	def test_a_name_that_does_not_carry_the_kind_and_kimai_id_is_refused(self):
		_doctype, customer = self.targets["Customer"]
		with self.assertRaises(frappe.ValidationError):
			mapping("Customer", customer, fresh_id()).insert(set_name=f"Customer-{fresh_id()}")
		with self.assertRaises(frappe.ValidationError):
			mapping("Customer", customer, f"0{fresh_id()}").insert()

	def test_the_target_doctype_follows_the_kind_and_cannot_be_overridden(self):
		_doctype, customer = self.targets["Customer"]
		row = mapping("Customer", customer, target_doctype="Supplier").insert()
		self.assertEqual(row.target_doctype, "Customer")
		row.target_doctype = "Employee"
		row.save()
		self.assertEqual(frappe.db.get_value(DOCTYPE, row.name, "target_doctype"), "Customer")

	def test_a_target_of_another_doctype_is_refused(self):
		_doctype, employee = self.targets["User"]
		with self.assertRaises(frappe.LinkValidationError):
			mapping("Customer", employee, target_doctype="Employee").insert()

	def test_an_unknown_target_is_refused(self):
		with self.assertRaises(frappe.LinkValidationError):
			mapping("Customer", "No Such Customer Anywhere").insert()

	def test_a_disabled_target_is_refused(self):
		disabled = make_customer("Kimai Mapping Disabled Customer", disabled=1)
		frappe.db.set_value("Customer", disabled, "disabled", 1)
		with self.assertRaises(frappe.ValidationError):
			mapping("Customer", disabled).insert()

	def test_an_unknown_kind_or_a_kimai_id_that_is_not_positive_is_refused(self):
		_doctype, customer = self.targets["Customer"]
		with self.assertRaises(frappe.ValidationError):
			mapping("Employee", customer).insert()
		for kimai_id in (0, -4):
			with self.subTest(kimai_id=kimai_id), self.assertRaises(frappe.ValidationError):
				mapping("Customer", customer, kimai_id).insert()

	def test_kind_and_kimai_id_cannot_be_changed_after_insert(self):
		_doctype, customer = self.targets["Customer"]
		for field, value in (("kind", "Project"), ("kimai_id", fresh_id())):
			with self.subTest(field=field):
				row = mapping("Customer", customer).insert()
				row.set(field, value)
				if field == "kind":
					row.target = self.targets["Project"][1]
				with self.assertRaises(frappe.CannotChangeConstantError):
					row.save()

	def test_the_kimai_name_and_the_target_can_be_changed(self):
		_doctype, customer = self.targets["Customer"]
		row = mapping("Customer", customer).insert()
		row.kimai_name = "Invented Customer, renamed in Kimai"
		row.target = make_customer("Kimai Mapping Other Customer")
		row.save()
		saved = frappe.get_doc(DOCTYPE, row.name)
		self.assertEqual(
			(saved.kimai_name, saved.target),
			("Invented Customer, renamed in Kimai", "Kimai Mapping Other Customer"),
		)

	def test_the_table_holds_every_saved_row_for_the_next_fetch(self):
		saved = [mapping(kind, self.targets[kind][1]).insert() for kind in MappingKind]
		table = site.mapping_table()
		for row in saved:
			self.assertEqual(table.target_of(MappingKind(row.kind), row.kimai_id), row.target)
			self.assertIn(MappingRow(row.kind, row.kimai_id, row.target), table.rows)
		self.assertEqual(len(table.rows), frappe.db.count(DOCTYPE))

	def test_the_table_follows_a_changed_target(self):
		row = mapping("Customer", self.targets["Customer"][1]).insert()
		row.target = make_customer("Kimai Mapping Other Customer")
		row.save()
		self.assertEqual(
			site.mapping_table().target_of(MappingKind.CUSTOMER, row.kimai_id), "Kimai Mapping Other Customer"
		)

	def test_the_roles_are_as_stated(self):
		permissions = {}
		for rule in frappe.get_meta(DOCTYPE).permissions:
			if rule.permlevel == 0:
				permissions.setdefault(rule.role, set()).update(right for right in RIGHTS if rule.get(right))
		self.assertEqual(permissions, PERMISSIONS)

	def test_an_accounts_user_reads_and_creates_but_does_not_change_or_delete(self):
		if not frappe.db.exists("User", CLERK):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": CLERK,
					"first_name": "Invented Clerk",
					"send_welcome_email": 0,
					"roles": [{"role": "Accounts User"}],
				}
			).insert(ignore_permissions=True)
		customer = self.targets["Customer"][1]
		frappe.set_user(CLERK)
		row = mapping("Customer", customer).insert()
		self.assertTrue(frappe.has_permission(DOCTYPE, "read", row.name))
		row.kimai_name = "Invented Customer, changed by the clerk"
		with self.assertRaises(frappe.PermissionError):
			row.save()
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc(DOCTYPE, row.name)
