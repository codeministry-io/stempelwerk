"""The files of the activity report, checked without a bench: the Print Format lies where Frappe imports it from and
renders with nothing from the network, its template escapes every value, and the field that keeps the rounding rule
of a draft on its Sales Invoice is registered like every other field of the app. All data is invented."""

import json
import re
from pathlib import Path

import pytest

from stempelwerk import invoice_fields
from stempelwerk.billing.rounding import RoundingRule

APP = Path(__file__).resolve().parents[1]
# install.py imports Frappe, so its module name, prefix and registry are read from its source here; the bench tests
# of install.py check the registry on the site.
INSTALL = (APP / "install.py").read_text(encoding="utf-8")
MODULE = re.search(r'^MODULE = "([^"]+)"', INSTALL, re.MULTILINE).group(1)
PREFIX = re.search(r'^PREFIX = "([^"]+)"', INSTALL, re.MULTILINE).group(1)
FOLDER = APP / "stempelwerk" / "print_format" / "activity_report"
DOCUMENT = FOLDER / "activity_report.json"
TEMPLATE = FOLDER / "activity_report.html"


def read_document() -> dict:
	return json.loads(DOCUMENT.read_text(encoding="utf-8"))


def test_the_print_format_is_a_standard_jinja_format_of_the_module_for_sales_invoice():
	document = read_document()
	assert {
		key: document[key]
		for key in (
			"doctype",
			"name",
			"doc_type",
			"module",
			"standard",
			"custom_format",
			"print_format_type",
			"print_format_for",
			"disabled",
			"raw_printing",
			"print_format_builder",
			"print_format_builder_beta",
			"pdf_generator",
		)
	} == {
		"doctype": "Print Format",
		"name": "Activity Report",
		"doc_type": "Sales Invoice",
		"module": MODULE,
		"standard": "Yes",
		"custom_format": 1,
		"print_format_type": "Jinja",
		"print_format_for": "DocType",
		"disabled": 0,
		"raw_printing": 0,
		"print_format_builder": 0,
		"print_format_builder_beta": 0,
		"pdf_generator": "wkhtmltopdf",
	}
	# The template lives in the html file beside the document, which get_print_format reads for a standard format of
	# an app module (frappe/www/printview.py:679-695 at v16.61.0); a second copy in the document could drift.
	assert not document.get("html")


def test_the_print_format_lies_where_frappe_imports_it_from():
	# frappe/model/sync.py:27 at v16.61.0 imports <module>/print_format/<name>/<name>.json, the name scrubbed.
	document = read_document()
	assert FOLDER.name == DOCUMENT.stem == TEMPLATE.stem == document["name"].lower().replace(" ", "_")
	assert FOLDER.parents[1] == APP / "stempelwerk"


def test_the_template_needs_nothing_from_the_network():
	"""The PDF is made in a container that may have no network: no font, image, script or stylesheet is fetched."""
	text = TEMPLATE.read_text(encoding="utf-8")
	assert not re.search(r"https?:|//[a-z]|<script|<link|<img|@import|url\(", text, re.IGNORECASE)


def test_the_template_escapes_every_value_itself():
	"""Frappe's Jinja environment does not escape (frappe/utils/jinja.py:66 at v16.61.0 builds it without
	autoescape), so the template turns escaping on for all of itself."""
	text = TEMPLATE.read_text(encoding="utf-8").strip()
	assert text.startswith("{%- autoescape true -%}")
	assert text.endswith("{%- endautoescape -%}")
	assert "|safe" not in text.replace(" ", "")


def test_the_rounding_rule_of_a_draft_is_kept_in_a_registered_field_of_the_sales_invoice():
	assert "invoice_fields.DOCTYPE: invoice_fields.FIELDS," in INSTALL
	assert invoice_fields.DOCTYPE == "Sales Invoice"
	field, _report_file = invoice_fields.FIELDS
	assert field["fieldname"] == invoice_fields.ROUNDING_RULE
	assert field["fieldname"].startswith(PREFIX)
	# A Data field: the value is a rule's stored value, read back only through parse_rule.
	assert {key: field[key] for key in ("fieldtype", "read_only", "hidden", "no_copy", "print_hide")} == {
		"fieldtype": "Data",
		"read_only": 1,
		"hidden": 1,
		"no_copy": 1,
		"print_hide": 1,
	}
	assert "module" not in field
	with pytest.raises(TypeError):
		field["label"] = "Changed"


HIDDEN = {"read_only": 1, "hidden": 1, "no_copy": 1, "print_hide": 1, "translatable": 0}


def test_the_report_file_of_the_app_is_remembered_in_a_registered_field_of_the_sales_invoice():
	"""The File's name and not a pattern of its file name: a person may rename the attachment, or attach a file that
	happens to be called alike, and neither may decide which File the submit replaces."""
	rule, field = invoice_fields.FIELDS
	assert field["fieldname"] == invoice_fields.REPORT_FILE
	assert field["fieldname"].startswith(PREFIX)
	assert field["insert_after"] == rule["fieldname"]
	# A Data field and no Link: a Link to the File would keep Frappe from deleting the File it names.
	assert field["fieldtype"] == "Data"
	assert {key: field[key] for key in HIDDEN} == HIDDEN
	assert field["label"] == "Activity Report File"
	assert "module" not in field


def test_the_timesheets_of_each_line_are_kept_in_a_registered_field_of_the_item_row():
	assert "invoice_fields.ITEM_DOCTYPE: invoice_fields.ITEM_FIELDS," in INSTALL
	assert invoice_fields.ITEM_DOCTYPE == "Sales Invoice Item"
	(field,) = invoice_fields.ITEM_FIELDS
	assert field["fieldname"] == invoice_fields.ITEM_TIMESHEETS
	assert field["fieldname"].startswith(PREFIX)
	assert field["fieldtype"] == "Small Text"
	assert field["insert_after"] == "description"
	assert {key: field[key] for key in HIDDEN} == HIDDEN
	assert field["label"] == "Billed Timesheets"
	assert "module" not in field
	with pytest.raises(TypeError):
		field["label"] = "Changed"


def test_the_timesheets_of_a_line_are_written_one_per_line_and_read_back():
	text = invoice_fields.timesheets_text(("TS-2026-00002", "TS-2026-00001"))
	assert text == "TS-2026-00002\nTS-2026-00001"
	assert invoice_fields.read_timesheets(text) == ("TS-2026-00002", "TS-2026-00001")
	assert invoice_fields.timesheets_text(()) == ""


@pytest.mark.parametrize("value", [None, "", "  \n\r\n "])
def test_a_line_without_timesheets_reads_as_none(value):
	"""A line a person added (travel, a flat fee) has no value in the field."""
	assert invoice_fields.read_timesheets(value) == ()


def test_the_timesheets_of_a_line_are_read_without_blanks_and_line_endings():
	assert invoice_fields.read_timesheets(" TS-1\r\n\nTS-2 \r") == ("TS-1", "TS-2")


@pytest.mark.parametrize("name", ["", "  ", "TS-1\nTS-2", "TS-1\r"])
def test_a_timesheet_name_that_would_not_read_back_is_refused(name):
	with pytest.raises(ValueError):
		invoice_fields.timesheets_text(("TS-0", name))


@pytest.mark.parametrize("rule", list(RoundingRule))
def test_the_stored_rule_reads_back_as_the_rule(rule):
	assert invoice_fields.read_rule(rule.value) is rule


@pytest.mark.parametrize("value", [None, "", "30"])
def test_an_invoice_without_a_known_rule_has_none(value):
	"""No rule: an invoice that Stempelwerk did not create, which has no activity report. An unknown value is no
	rule either: the report is never computed with a rule nobody chose."""
	assert invoice_fields.read_rule(value) is None
