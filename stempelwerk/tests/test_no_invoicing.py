"""The app never creates, changes or submits a Sales Invoice, and never looks at one: billing an imported Timesheet
is ERPNext's own work. On a real site a fetch, a mapping and every call of the page run without a single statement
that names a table of the invoice, and the invoices of the site are afterwards what they were. Beyond the calls,
nothing the app is made of names the DocType: no module, no document of the desk, no script and no hook, and the
site holds no field of the app on it. All data is invented."""

import re
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import frappe

from stempelwerk import api, hooks, install
from stempelwerk.tests.fetch_case import FetchCase
from stempelwerk.timesheet_fields import STATE

APP = Path(__file__).resolve().parents[1]
TESTS = APP / "tests"
# The DocType in every spelling a source can name it by: the name, the name of its table, a field that links to it,
# its controller.
INVOICE = re.compile(r"sales[ _-]?invoice", re.IGNORECASE)
# A statement that reads or writes an invoice names one of its tables, which all begin alike. The column
# `sales_invoice` of ERPNext's own Timesheet tables is no such table: ERPNext lists it in every statement that
# stores a Timesheet, whoever stores it.
INVOICE_TABLE = re.compile(r"`tabSales Invoice", re.IGNORECASE)
# The DocTypes of ERPNext that make up an invoice: the document and its child tables.
INVOICE_DOCTYPES = ("Sales Invoice", "Sales Invoice Item", "Sales Invoice Timesheet")
# What the app is made of, as text. Compiled files and what a harness installs or builds are no source of the app.
SOURCES = {".py", ".json", ".js", ".vue", ".html", ".css", ".csv", ".txt", ".svg", ".md", ".toml", ".mjs"}
SKIPPED = {"__pycache__", "node_modules", "dist", "shots"}


def sources() -> list[Path]:
	"""Every source file of the app outside its tests, which name the DocType to prove that nothing else does."""
	return sorted(
		path
		for path in APP.rglob("*")
		if path.is_file()
		and path.suffix in SOURCES
		and TESTS not in path.parents
		and not SKIPPED & set(path.parts)
	)


class TestNoInvoicing(FetchCase):
	def setUp(self):
		super().setUp()
		self.kimai_new_project = self.kimai.add_project("Invented Intranet", customer=self.kimai_customer)
		self.mapped = self.entry(begin=datetime(2026, 11, 3, 12, 0), minutes=50)
		self.waiting = self.entry(
			project=self.kimai_new_project, begin=datetime(2026, 11, 4, 12, 0), minutes=45
		)

	def invoices(self) -> dict[str, list]:
		"""Every row of the invoice tables with the time of its last change, so a write that changes no value shows."""
		return {
			doctype: frappe.get_all(doctype, fields=["name", "modified", "docstatus"], order_by="name asc")
			for doctype in INVOICE_DOCTYPES
		}

	def statements(self, call) -> list[str]:
		"""The SQL statements the call sends, each as its text. Every read and write of Frappe's ORM and of its query
		builder ends in frappe.db.sql, so nothing reaches a table past this list."""
		sent = []
		execute = frappe.db.sql

		def recorded(query, *args, **kwargs):
			sent.append(str(query))
			return execute(query, *args, **kwargs)

		with patch.object(frappe.db, "sql", side_effect=recorded):
			call()
		self.assertTrue(sent, "the call sent no statement, so the recording proves nothing")
		return sent

	def assert_no_invoice_touched(self, call):
		before = self.invoices()
		named = [statement for statement in self.statements(call) if INVOICE_TABLE.search(statement)]
		self.assertEqual(named, [])
		self.assertEqual(self.invoices(), before)

	def test_a_fetch_reads_and_writes_no_invoice(self):
		def fetch_twice():
			# The first run stores and marks, the second meets what the first left.
			for _run in range(2):
				self.assertIsNone(self.run_fetch().error_code)

		self.assert_no_invoice_touched(fetch_twice)
		self.assertEqual(self.timesheet(self.mapped).get(STATE), "Mapped")
		self.assertEqual(self.timesheet(self.waiting).get(STATE), "Unmapped")

	def test_a_mapping_reads_and_writes_no_invoice(self):
		self.assertIsNone(self.run_fetch().error_code)
		# One Timesheet submitted, as a person does before ERPNext bills it: the mapping meets drafts and submitted ones.
		self.timesheet(self.mapped).submit()

		def save_and_delete_a_row():
			self.map("Project", self.kimai_new_project, self.project)
			self.unmap("Project", self.kimai_new_project)

		self.assert_no_invoice_touched(save_and_delete_a_row)

	def test_the_calls_of_the_page_read_and_write_no_invoice(self):
		self.assertIsNone(self.run_fetch().error_code)

		def every_call():
			api.fetch_status()
			api.setup_status()
			api.map(
				company=self.company,
				kind="Project",
				kimai_id=str(self.kimai_new_project),
				target=self.project,
			)
			with (
				patch("frappe.utils.background_jobs.is_job_enqueued", return_value=False),
				patch.object(frappe, "enqueue") as queued,
			):
				api.fetch_now()
			queued.assert_called_once()

		self.assert_no_invoice_touched(every_call)
		self.assertEqual(self.timesheet(self.waiting).get(STATE), "Mapped")

	def test_the_page_asks_for_no_right_on_an_invoice(self):
		needed = [right[0] for right in api.NEEDS.values() if right is not None]
		self.assertTrue(needed)
		self.assertEqual([doctype for doctype in needed if INVOICE.search(doctype)], [])

	def test_no_hook_listens_to_an_invoice(self):
		self.assertEqual(
			[doctype for doctype in getattr(hooks, "doc_events", {}) if INVOICE.search(doctype)], []
		)
		self.assertEqual(
			[
				doctype
				for doctype in frappe.get_hooks("doc_events", app_name="stempelwerk")
				# The Timesheet for the export mark; the three kinds of master data for the sync to Kimai; the company
				# because its connection is named like it; the employee whose open drafts follow a change of company;
				# the order whose number and date go to Kimai with its project.
				if doctype
				not in {
					"Company",
					"Timesheet",
					"Customer",
					"Project",
					"Activity Type",
					"Employee",
					"Sales Order",
				}
			],
			[],
		)

	def test_the_app_adds_no_field_to_an_invoice(self):
		self.assertEqual([doctype for doctype in install.CUSTOM_FIELDS if INVOICE.search(doctype)], [])
		# What a former version of the app added is gone from the site after a migrate.
		left = frappe.get_all(
			"Custom Field",
			filters={"dt": ["in", INVOICE_DOCTYPES]},
			or_filters={"module": install.MODULE, "fieldname": ["like", f"{install.PREFIX}%"]},
			pluck="name",
		)
		self.assertEqual(left, [])

	def test_nothing_the_app_is_made_of_names_the_doctype(self):
		files = sources()
		# The scan sees the app: its modules, the documents of its desk and its translations.
		self.assertLessEqual(
			{"hooks.py", "install.py", "fetch.py", "site.py", "de.csv", "stempelwerk_settings.json"},
			{path.name for path in files},
		)
		found = [
			f"{path.relative_to(APP)}:{number}"
			for path in files
			for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
			if INVOICE.search(line)
		]
		self.assertEqual(found, [])
