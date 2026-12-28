"""The ERPNext records the Frappe tests of the app stand on, made once and the same way for every test.

A site made with `bench new-site` and `install-app erpnext stempelwerk` has no Company, no root Item Group, Customer
Group or Territory and no Warehouse Type "Transit": all of these come from the setup wizard
(erpnext/setup/setup_wizard/operations/install_fixtures.py at v16.61.0), which a test site never runs. ERPNext's own
tests get them from BootStrapTestData in erpnext/tests/utils.py, which runs when that module is imported and builds
several hundred records (an Indian `_Test Company` and others, users, custom DocTypes with their DDL). That is far
more than this app needs and would leave ERPNext's test world on every site the app is tested on, so this module
does the small part of the same thing itself: the preset records of the setup wizard for one country, then one
Company, whose own controller then creates its chart of accounts with the default receivable and income accounts,
its cost center and its warehouses (erpnext/setup/doctype/company/company.py at v16.61.0, on_update).

`before_tests` is this app's hook of the same name (stempelwerk/hooks.py): `bench run-tests --app stempelwerk` runs
the before_tests hooks of that one app only (frappe/testing/environment.py at v16.61.0, `get_hooks("before_tests",
app_name=app)`), so ERPNext's own preparation is not run there. The hook makes the records once and commits them, so
a test that rolls back in its tearDown does not throw away the company with it. Every builder is idempotent and
also creates what it needs itself, so a test run that skips the hooks still works, only slower.

Every builder returns the name of the document. All names and values are invented."""

import frappe
from frappe.utils.nestedset import get_root_of

COMPANY = "Stempelwerk Test Company"
# The abbreviation is unique across companies and ends every account name, so it is unlikely to meet a real one.
ABBREVIATION = "SWTC"
SECOND_COMPANY = "Stempelwerk Second Test Company"
SECOND_ABBREVIATION = "SW2C"
COUNTRY = "Germany"
CURRENCY = "EUR"
CUSTOMER = "Stempelwerk Test Customer"
PROJECT = "Stempelwerk Test Project"
ACTIVITY_TYPE = "Stempelwerk Test Consulting"
EMPLOYEE = "Stempelwerk Test Employee"


def before_tests() -> None:
	"""Make the two companies once for the whole run and keep them."""
	company()
	second_company()
	frappe.db.commit()


def company(name: str = COMPANY, abbreviation: str = ABBREVIATION) -> str:
	"""The test company in EUR on the standard chart of accounts, created with the setup wizard's preset records
	when it is missing."""
	if not frappe.db.exists("Company", name):
		_presets()
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": name,
				"abbr": abbreviation,
				"country": COUNTRY,
				"default_currency": CURRENCY,
				"chart_of_accounts": "Standard",
			}
		).insert(ignore_permissions=True)
	return name


def second_company() -> str:
	"""A second company beside the test company, for what must stay apart between two companies."""
	return company(SECOND_COMPANY, SECOND_ABBREVIATION)


def connection(company: str, **values):
	"""The Kimai connection of a company, made when it is missing, off unless named and never asked by a test."""
	doc = (
		frappe.get_doc("Kimai Connection", company)
		if frappe.db.exists("Kimai Connection", company)
		else frappe.new_doc("Kimai Connection", company=company)
	)
	doc.update({"enabled": 0, "kimai_url": "https://kimai.example.com", "fetch_interval": "Hourly", **values})
	doc.save(ignore_permissions=True)
	return doc


def _company(name: str) -> None:
	"""The company a record is made for, one of the two test companies."""
	if name == SECOND_COMPANY:
		second_company()
	else:
		company()


def _leaf(doctype: str, name_field: str, parent_field: str) -> str:
	"""A record of a tree DocType that is no group. ERPNext refuses a group where a customer names its Customer
	Group, so the root will not do; the presets bring leaves, and a site without any gets one made under the root."""
	existing = frappe.db.get_value(doctype, {"is_group": 0}, "name", order_by="lft asc")
	if existing:
		return existing
	return (
		frappe.get_doc(
			{
				"doctype": doctype,
				name_field: f"Stempelwerk Test {doctype}",
				parent_field: get_root_of(doctype),
				"is_group": 0,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def customer(name: str = CUSTOMER, *, disabled: bool = False) -> str:
	"""A customer of the type Company in a leaf Customer Group and a leaf Territory. `disabled` applies only when the
	customer is created; an existing one is returned as it is."""
	existing = frappe.db.get_value("Customer", {"customer_name": name}, "name")
	if existing:
		return existing
	company()
	return (
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": name,
				"customer_type": "Company",
				"customer_group": _leaf("Customer Group", "customer_group_name", "parent_customer_group"),
				"territory": _leaf("Territory", "territory_name", "parent_territory"),
				"disabled": int(disabled),
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def project(name: str = PROJECT, customer: str | None = None, company: str = COMPANY) -> str:
	"""A project of the test company, or of `company`, for `customer` when given. Found again by its project name and company."""
	_company(company)
	existing = frappe.db.get_value("Project", {"project_name": name, "company": company}, "name")
	if existing:
		return existing
	return (
		frappe.get_doc({"doctype": "Project", "project_name": name, "company": company, "customer": customer})
		# As before this module: a naming series or other project settings of a site are not what the tests are
		# about.
		.insert(ignore_permissions=True, ignore_mandatory=True)
		.name
	)


def activity_type(name: str = ACTIVITY_TYPE) -> str:
	"""An Activity Type, named by its text."""
	if not frappe.db.exists("Activity Type", name):
		frappe.get_doc({"doctype": "Activity Type", "activity_type": name}).insert(ignore_permissions=True)
	return name


def employee(name: str = EMPLOYEE, company: str = COMPANY) -> str:
	"""An active employee of the test company, or of `company`, with `name` as the first name, found again by it. The naming series
	gives the name, so the returned name is not `name`."""
	_company(company)
	existing = frappe.db.get_value("Employee", {"first_name": name, "company": company}, "name")
	if existing:
		return existing
	return (
		frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": name,
				"company": company,
				"gender": frappe.db.get_value("Gender", {}, "name", order_by="creation asc"),
				"date_of_birth": "1990-04-12",
				"date_of_joining": "2026-01-05",
				"status": "Active",
			}
		)
		# As before this module: what else HR asks of an employee is not what the tests are about.
		.insert(ignore_permissions=True, ignore_mandatory=True)
		.name
	)


def _presets() -> None:
	"""The records the setup wizard installs before it makes the first company: the roots of the trees, the
	Warehouse Type "Transit" the Company's default warehouses link to, and the genders. These are the same two calls
	ERPNext's BootStrapTestData.make_presets makes; make_records skips what exists already."""
	from erpnext.setup.setup_wizard.operations.install_fixtures import get_preset_records
	from frappe.desk.page.setup_wizard.install_fixtures import update_genders
	from frappe.desk.page.setup_wizard.setup_wizard import make_records

	update_genders()
	make_records(get_preset_records(COUNTRY))
