"""The fields Stempelwerk adds to Timesheet, on a site: install and migrate create them with the properties of their
definitions, the Kimai id is unique across Timesheets yet empty, as NULL, on every Timesheet that does not come
from Kimai, so a repeated fetch of the same entry cannot make a second Timesheet, the form shows every field
read-only, and duplicating or amending a Timesheet never carries its Kimai id over.

The definitions themselves are checked without a bench in test_timesheet_fields.py."""

import frappe
from frappe.tests import IntegrationTestCase

from stempelwerk import install, timesheet_fields
from stempelwerk.tests import site_data
from stempelwerk.timesheet_events import APP_WRITES
from stempelwerk.timesheet_fields import (
	DOCTYPE,
	ENTRY_KEY,
	FIELDS,
	KIMAI_ID,
	NAMES,
	STATE,
	State,
	kimai_id_value,
)

PROPERTIES = (
	"fieldtype",
	"options",
	"label",
	"description",
	"insert_after",
	"read_only",
	"no_copy",
	"print_hide",
	"hidden",
	"unique",
	"collapsible",
	"depends_on",
	"allow_on_submit",
	"translatable",
)
# A Custom Field stores an unset property as 0 or as an empty value, never as missing.
UNSET = {"options": None, "description": None, "depends_on": None, "label": None}


def custom_fields() -> dict[str, dict]:
	return {
		row.fieldname: row
		for row in frappe.get_all(
			"Custom Field",
			filters={"dt": DOCTYPE, "fieldname": ["in", list(NAMES)]},
			fields=["fieldname", "module", *PROPERTIES],
		)
	}


def timesheet(kimai_id: str | None = None, entry_key: str | None = None):
	"""A Timesheet without time logs, the way a person or another app makes one, or with a Kimai id as the fetch
	sets it."""
	doc = frappe.new_doc(DOCTYPE)
	doc.company = site_data.company()
	if kimai_id is not None:
		doc.set(KIMAI_ID, kimai_id)
		doc.set(ENTRY_KEY, entry_key)
		doc.set(STATE, State.UNMAPPED)
		doc.flags[APP_WRITES] = True
	return doc.insert(ignore_permissions=True, ignore_mandatory=True)


class TimesheetFieldsTest(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		install.ensure_fields()
		frappe.clear_cache(doctype=DOCTYPE)

	def tearDown(self):
		frappe.db.rollback()
		super().tearDown()

	def test_the_install_module_registers_the_timesheet_fields(self):
		self.assertIs(install.CUSTOM_FIELDS[DOCTYPE], timesheet_fields.FIELDS)

	def test_the_installed_app_holds_every_field_with_the_properties_of_its_definition(self):
		held = custom_fields()
		self.assertEqual(sorted(held), sorted(NAMES))
		for field in FIELDS:
			with self.subTest(field=field["fieldname"]):
				row = held[field["fieldname"]]
				self.assertEqual(row.module, install.MODULE)
				for key in PROPERTIES:
					expected = field.get(key, UNSET.get(key, 0))
					self.assertEqual(row[key] or UNSET.get(key, 0), expected, key)

	def test_the_entry_key_has_a_unique_index_on_a_nullable_column_and_the_kimai_id_none(self):
		self.assertTrue(frappe.db.get_column_index(f"tab{DOCTYPE}", ENTRY_KEY, unique=True))
		self.assertFalse(frappe.db.get_column_index(f"tab{DOCTYPE}", KIMAI_ID, unique=True))
		column = frappe.db.sql(f"show columns from `tab{DOCTYPE}` where Field = %s", ENTRY_KEY, as_dict=True)[
			0
		]
		self.assertEqual(column.Null, "YES")
		self.assertIsNone(column.Default)

	def test_timesheets_without_a_kimai_id_are_saved_side_by_side_with_the_key_left_null(self):
		"""Frappe stores an empty value of a unique field as NULL (get_valid_dict in frappe/model/document.py at
		v16.61.0), and a unique index of MariaDB holds any number of NULLs."""
		first = timesheet()
		second = timesheet()
		third = timesheet(kimai_id="")
		names = [first.name, second.name, third.name]
		# NULL itself, not the empty text that Frappe's filter "is not set" would match as well.
		table = frappe.qb.DocType(DOCTYPE)
		null = (
			frappe.qb.from_(table)
			.select(table.name)
			.where(table.name.isin(names) & table[ENTRY_KEY].isnull())
		)
		self.assertEqual(sorted(row[0] for row in null.run()), sorted(names))

	def test_a_second_timesheet_with_the_same_entry_key_is_refused_and_the_same_id_of_another_kimai_is_not(
		self,
	):
		first, second = "kimai:invented-one:4711", "kimai:invented-two:4711"
		timesheet(kimai_id=kimai_id_value(4711), entry_key=first)
		with self.assertRaises(frappe.UniqueValidationError):
			timesheet(kimai_id=kimai_id_value(4711), entry_key=first)
		frappe.db.rollback()
		timesheet(kimai_id=kimai_id_value(4711), entry_key=first)
		timesheet(kimai_id=kimai_id_value(4711), entry_key=second)
		self.assertEqual(
			frappe.get_all(DOCTYPE, filters={KIMAI_ID: "4711"}, pluck=ENTRY_KEY, order_by=ENTRY_KEY),
			[first, second],
		)

	def test_every_field_is_read_only_on_the_form(self):
		meta = frappe.get_meta(DOCTYPE)
		for name in NAMES:
			with self.subTest(field=name):
				field = meta.get_field(name)
				self.assertEqual((field.read_only, field.no_copy), (1, 1))

	def test_a_duplicated_or_amended_timesheet_carries_no_kimai_id(self):
		original = timesheet(kimai_id=kimai_id_value(4711))
		# The desk duplicates and amends with copy_doc, which leaves out every no_copy field.
		copy = frappe.copy_doc(original, ignore_no_copy=False)
		self.assertIsNone(copy.get(KIMAI_ID))
		self.assertIsNone(copy.get(STATE))
		copy.insert(ignore_permissions=True, ignore_mandatory=True)
		self.assertIsNone(frappe.db.get_value(DOCTYPE, copy.name, KIMAI_ID))
