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

import datetime

import frappe
from frappe.utils import getdate, nowdate
from frappe.utils.nestedset import get_root_of

COMPANY = "Stempelwerk Test Company"
# The abbreviation is unique across companies and ends every account name, so it is unlikely to meet a real one.
ABBREVIATION = "SWTC"
COUNTRY = "Germany"
CURRENCY = "EUR"
CUSTOMER = "Stempelwerk Test Customer"
PROJECT = "Stempelwerk Test Project"
ACTIVITY_TYPE = "Stempelwerk Test Consulting"
EMPLOYEE = "Stempelwerk Test Employee"
ITEM = "Stempelwerk Test Service"
UOM = "Hour"
PRICE_LIST = "Stempelwerk Test Selling"


def before_tests() -> None:
	"""Make the company, the fiscal year of today and the selling price list once for the whole run and keep them."""
	company()
	fiscal_year()
	price_list()
	frappe.db.commit()


def company() -> str:
	"""The test company in EUR on the standard chart of accounts, created with the setup wizard's preset records
	when it is missing. A Sales Invoice draft takes its receivable account, income account and cost center from it."""
	if not frappe.db.exists("Company", COMPANY):
		_presets()
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": COMPANY,
				"abbr": ABBREVIATION,
				"country": COUNTRY,
				"default_currency": CURRENCY,
				"chart_of_accounts": "Standard",
			}
		).insert(ignore_permissions=True)
	return COMPANY


def price_list() -> str:
	"""The selling price list of the test site in the currency of the test company, set as the default of the
	Selling Settings. The setup wizard gives a real site one; without it ERPNext refuses a Sales Invoice, a draft
	included, for want of a price list and its currency."""
	if not frappe.db.exists("Price List", PRICE_LIST):
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": PRICE_LIST,
				"currency": CURRENCY,
				"selling": 1,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
	if frappe.db.get_single_value("Selling Settings", "selling_price_list") != PRICE_LIST:
		frappe.db.set_single_value("Selling Settings", "selling_price_list", PRICE_LIST)
	return PRICE_LIST


def fiscal_year(day: datetime.date | str | None = None) -> str:
	"""A fiscal year that covers `day` (today when not given), the calendar year when there is none: ERPNext
	refuses a Sales Invoice, even a draft, whose posting date lies in no fiscal year (AccountsController
	validate_date_with_fiscal_year in erpnext/controllers/accounts_controller.py at v16.61.0)."""
	day = getdate(day or nowdate())
	existing = frappe.db.get_value(
		"Fiscal Year",
		{"year_start_date": ("<=", day), "year_end_date": (">=", day), "disabled": 0},
		"name",
	)
	if existing:
		return existing
	return (
		frappe.get_doc(
			{
				"doctype": "Fiscal Year",
				"year": str(day.year),
				"year_start_date": datetime.date(day.year, 1, 1),
				"year_end_date": datetime.date(day.year, 12, 31),
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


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


def project(name: str = PROJECT, customer: str | None = None) -> str:
	"""A project of the test company, for `customer` when given. Found again by its project name and company."""
	existing = frappe.db.get_value("Project", {"project_name": name, "company": company()}, "name")
	if existing:
		return existing
	return (
		frappe.get_doc(
			{"doctype": "Project", "project_name": name, "company": company(), "customer": customer}
		)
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


def employee(name: str = EMPLOYEE) -> str:
	"""An active employee of the test company with `name` as the first name, found again by it. The naming series
	gives the name, so the returned name is not `name`."""
	existing = frappe.db.get_value("Employee", {"first_name": name, "company": company()}, "name")
	if existing:
		return existing
	return (
		frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": name,
				"company": company(),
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


def item(code: str = ITEM) -> str:
	"""A service item that is no stock item, sold by the hour, in a leaf Item Group of the presets."""
	if not frappe.db.exists("Item", code):
		company()
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": code,
				"item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name", order_by="lft asc")
				or get_root_of("Item Group"),
				"stock_uom": _uom(),
				"is_stock_item": 0,
			}
		).insert(ignore_permissions=True)
	return code


def _uom() -> str:
	if not frappe.db.exists("UOM", UOM):
		frappe.get_doc({"doctype": "UOM", "uom_name": UOM, "must_be_whole_number": 0}).insert(
			ignore_permissions=True
		)
	return UOM


def _presets() -> None:
	"""The records the setup wizard installs before it makes the first company: the roots of the trees, the
	Warehouse Type "Transit" the Company's default warehouses link to, and the genders. These are the same two calls
	ERPNext's BootStrapTestData.make_presets makes; make_records skips what exists already."""
	from erpnext.setup.setup_wizard.operations.install_fixtures import get_preset_records
	from frappe.desk.page.setup_wizard.install_fixtures import update_genders
	from frappe.desk.page.setup_wizard.setup_wizard import make_records

	update_genders()
	make_records(get_preset_records(COUNTRY))
