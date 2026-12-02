"""The German translation and the source agree in both directions: every text of the user interface and every
message has its row in stempelwerk/translations/de.csv, and every row there belongs to a text of the source.

Later work only adds texts to the source and rows to the file; this module stays as it is. What counts as a text is
decided in stempelwerk/tests/translation_sources.py, after Frappe 16.

A word that stays the same in German, such as the product names Stempelwerk and Kimai, still gets its row, with the
German column equal to the English one. The row records that the word was looked at and kept, which a missing row
cannot tell apart from a word that was forgotten. Only a single word or name may stay unchanged: a phrase or a
sentence left in English is taken for a forgotten translation."""

import json
import re
from collections import Counter
from pathlib import Path

import pytest

from stempelwerk.tests.translation_sources import (
	APP,
	SourceError,
	collect,
	field_texts,
	hooks_texts,
	is_translatable,
	json_texts,
	module_texts,
	python_texts,
	read_rows,
	row_key,
	script_texts,
	template_texts,
	vue_texts,
)

TRANSLATIONS = APP / "translations" / "de.csv"
PLACEHOLDER = re.compile(r"\{[^{}]*\}")


def described(key, places=()) -> str:
	text, context = key
	where = f" at {', '.join(sorted(places))}" if places else ""
	return f"{text!r}" + (f" (context {context!r})" if context else "") + where


@pytest.fixture(scope="module")
def found():
	return collect()


@pytest.fixture(scope="module")
def rows():
	return read_rows(TRANSLATIONS)


# The guard on the app


def test_the_collector_sees_the_texts_the_app_already_has(found):
	# The app title of hooks.py and the module of modules.txt; without them an empty collection would let an empty
	# file pass as complete.
	assert ("Stempelwerk", None) in found
	assert any(place.startswith("stempelwerk/hooks.py:") for place in found["Stempelwerk", None])
	assert any(place.startswith("stempelwerk/modules.txt:") for place in found["Stempelwerk", None])


def test_every_row_is_a_source_and_its_german_text_with_an_optional_context(rows):
	# Frappe reads rows of two or three columns and drops any other row with only a log entry.
	assert rows
	assert [row for row in rows if len(row) not in (2, 3) or (len(row) == 3 and not row[2].strip())] == []


def test_every_source_text_has_a_german_row(found, rows):
	german = {row_key(row) for row in rows}
	assert [described(key, places) for key, places in sorted(found.items()) if key not in german] == []


def test_every_row_has_a_source_text(found, rows):
	assert [described(row_key(row)) for row in rows if row_key(row) not in found] == []


def test_no_german_text_is_empty(rows):
	assert [described(row_key(row)) for row in rows if len(row) < 2 or not row[1].strip()] == []


def test_no_row_is_there_twice(rows):
	counts = Counter(row_key(row) for row in rows)
	assert [described(key) for key, count in counts.items() if count > 1] == []


def test_a_placeholder_survives_the_translation(rows):
	# The desk and the server fill {0} or {name} after the lookup; a lost placeholder drops a value silently.
	assert [
		described(row_key(row))
		for row in rows
		if len(row) >= 2 and Counter(PLACEHOLDER.findall(row[0])) != Counter(PLACEHOLDER.findall(row[1]))
	] == []


def test_only_a_single_word_or_name_stays_unchanged_in_german(rows):
	assert [
		described(row_key(row))
		for row in rows
		if len(row) >= 2 and row[0] == row[1] and len(row[0].split()) > 1
	] == []


# The collector, on invented sources: a broken collector must not let the guard pass.


def texts(found) -> list:
	return [key for key, _place in found]


def test_python_calls_of_every_translation_function_are_found():
	code = """
import frappe
from frappe import _, _lt

frappe.throw(_("No Kimai entries in this period"))
LABEL = _lt("Fetch now")
WORD = N_("Billed")
frappe.msgprint(frappe._("Saved"))
"""
	assert sorted(texts(python_texts(code, "app/example.py"))) == [
		("Billed", None),
		("Fetch now", None),
		("No Kimai entries in this period", None),
		("Saved", None),
	]


def test_python_texts_carry_their_line():
	assert list(python_texts('\n\n_("Hours")\n', "app/example.py")) == [(("Hours", None), "app/example.py:3")]


def test_python_context_is_read_by_keyword_and_by_position():
	code = """
_("Change", context="Coins")
_("Change", None, "Edit")
N_("Open", "Status")
_("Close", context=None)
"""
	assert sorted(texts(python_texts(code, "app/example.py"))) == [
		("Change", "Coins"),
		("Change", "Edit"),
		("Close", None),
		("Open", "Status"),
	]


def test_python_strings_that_are_not_translated_are_left_alone():
	code = """
# _("In a comment")
TEXT = "_('In a string')"
other._("A method of another object")
for _ in range(3):
	pass
_()
_(label)
_(LABELS["hours"])
"""
	assert list(python_texts(code, "app/example.py")) == []


@pytest.mark.parametrize(
	"call",
	['_(f"Billed {count} entries")', '_("Billed " + str(count))', '_("Billed {0}".format(count))'],
)
def test_python_text_built_before_the_lookup_stops_the_guard(call):
	with pytest.raises(SourceError, match=r"app/example.py:1: a translated text must be one string"):
		list(python_texts(call, "app/example.py"))


def test_python_context_that_is_not_a_string_stops_the_guard():
	with pytest.raises(SourceError, match="context"):
		list(python_texts('_("Change", context=meaning)', "app/example.py"))


def test_script_calls_in_every_kind_of_string_are_found():
	code = """
frappe.msgprint(__("Fetch finished"));
const title = __('Billing');
const hint = __(`Select a customer`);
"""
	assert sorted(texts(script_texts(code, "app/example.js"))) == [
		("Billing", None),
		("Fetch finished", None),
		("Select a customer", None),
	]


def test_script_texts_carry_their_line():
	assert list(script_texts('\n__("Hours");', "app/example.js")) == [(("Hours", None), "app/example.js:2")]


def test_script_calls_inside_comments_and_strings_are_not_texts():
	code = """
// __("In a line comment")
/* __("In a block comment") */
const a = "__('In a string')";
const b = '__("In another string")';
const c = `__("In a template")`;
"""
	assert list(script_texts(code, "app/example.js")) == []


def test_script_calls_inside_placeholders_and_arguments_are_found():
	code = """
const line = `${__("Hours")}: ${format(hours, { unit: __("h") })}`;
frappe.msgprint(__("{0} of {1}", [__("Entries"), total]));
const label = __(billed ? __("Billed") : __("Open"));
"""
	assert sorted(texts(script_texts(code, "app/example.js"))) == [
		("Billed", None),
		("Entries", None),
		("Hours", None),
		("Open", None),
		("h", None),
		("{0} of {1}", None),
	]


def test_script_context_is_the_third_argument():
	code = """
__("Change", null, "Coins");
__("Close", ["a", ")"], 'Window');
__("Plain", [count]);
__("Dynamic", null, meaning);
"""
	assert sorted(texts(script_texts(code, "app/example.js"))) == [
		("Change", "Coins"),
		("Close", "Window"),
		("Dynamic", None),
		("Plain", None),
	]


def test_script_regular_expressions_and_division_do_not_throw_the_reading_off():
	code = r"""
const quote = /["'`]/g;
const ratio = total / count / 2;
const tag = text.replace(/\/"/, "");
function f() { return /'/.test(x); }
__("After the expressions");
"""
	assert texts(script_texts(code, "app/example.js")) == [("After the expressions", None)]


def test_script_escapes_are_read_as_javascript_reads_them():
	code = r"""
__("Line\nbreak");
__('It\'s done');
__("Grü\u{df}e \x41");
__("Joined \
line");
"""
	assert sorted(texts(script_texts(code, "app/example.js"))) == [
		("Grüße A", None),
		("It's done", None),
		("Joined line", None),
		("Line\nbreak", None),
	]


def test_script_calls_without_a_string_are_translated_at_run_time():
	code = "__(label); __(entry.state); const __x = 1; __ = translate;"
	assert list(script_texts(code, "app/example.js")) == []


@pytest.mark.parametrize(
	"call", ['__("Billed " + count);', "__(`Billed ${count} entries`);", '__("Billed" count);']
)
def test_script_text_built_before_the_lookup_stops_the_guard(call):
	with pytest.raises(SourceError, match=r"app/example.js:1: a translated text must"):
		list(script_texts(call, "app/example.js"))


@pytest.mark.parametrize(
	"code",
	[
		'const a = "never closed',
		"const a = 'never\nclosed';",
		"/* never closed",
		"const a = `never closed",
		"f(/never",
	],
)
def test_script_that_cannot_be_read_stops_the_guard(code):
	with pytest.raises(SourceError, match="never closed"):
		list(script_texts(code, "app/example.js"))


def test_script_that_ends_inside_a_bracket_stops_the_guard():
	with pytest.raises(SourceError, match="ends inside"):
		list(script_texts("const a = `${format(hours", "app/example.js"))


def test_template_calls_of_jinja_and_of_the_desk_are_found():
	code = """
<h1>{{ _("Activity report") }}</h1>
<p>{{ _('Total', context="Sum") }}</p>
<td title="{{ __('Hours') }}">{%= __("Rate") %}</td>
<p>Plain text with a (bracket) and some_function("Not a text")</p>
"""
	assert sorted(texts(template_texts(code, "app/example.html", ("_", "__")))) == [
		("Activity report", None),
		("Hours", None),
		("Rate", None),
		("Total", None),
	]


def test_vue_script_and_template_are_both_read_with_their_lines():
	code = """<template>
  <button :title="__('Fetch now')">{{ __("Fetch") }}</button>
</template>
<script setup>
const empty = __("No entries");
const markup = "<p>{{ __('Not in the template') }}</p>";
</script>
"""
	assert sorted(vue_texts(code, "app/Example.vue")) == [
		(("Fetch", None), "app/Example.vue:2"),
		(("Fetch now", None), "app/Example.vue:2"),
		(("No entries", None), "app/Example.vue:5"),
	]


DOCTYPE = {
	"doctype": "DocType",
	"name": "Kimai Mapping",
	"module": "Stempelwerk",
	"description": "Links a Kimai record to its ERPNext counterpart.",
	"fields": [
		{"fieldname": "kind", "fieldtype": "Select", "label": "Kind", "options": "\nCustomer\nProject\n15"},
		{"fieldname": "kimai_id", "fieldtype": "Int", "label": "Kimai ID", "description": "The ID in Kimai."},
		{"fieldname": "naming_series", "fieldtype": "Select", "options": "KM-.YYYY.-"},
		{"fieldname": "help", "fieldtype": "HTML", "options": "<p>Map each record once.</p>"},
		{"fieldname": "target", "fieldtype": "Link", "options": "Customer"},
		{"fieldname": "column_break", "fieldtype": "Column Break"},
	],
	"links": [{"group": "Billing", "link_doctype": "Sales Invoice"}],
	"permissions": [{"role": "Accounts Manager", "read": 1}],
}


def test_doctype_names_labels_descriptions_options_html_and_groups_are_found():
	# HTML is kept whole, markup included, as Frappe's extractor takes it.
	assert sorted(texts(json_texts(json.dumps(DOCTYPE), "app/kimai_mapping.json"))) == [
		("<p>Map each record once.</p>", None),
		("Billing", None),
		("Customer", None),
		("Kimai ID", None),
		("Kimai Mapping", None),
		("Kind", None),
		("Links a Kimai record to its ERPNext counterpart.", None),
		("Project", None),
		("The ID in Kimai.", None),
	]


def test_workspace_labels_descriptions_formats_and_content_are_found():
	workspace = {
		"doctype": "Workspace",
		"label": "Stempelwerk",
		"charts": [{"label": "Hours per month"}],
		"number_cards": [{"label": "Open entries"}],
		"links": [{"label": "Mappings", "description": "Kimai to ERPNext"}, {"type": "Card Break"}],
		"shortcuts": [{"label": "Billing", "format": "{} open"}],
		"quick_lists": [{"label": "Recent invoices"}],
		"content": json.dumps(
			[
				{"type": "header", "data": {"text": "Bill your time"}},
				{"type": "paragraph", "data": {"text": "From Kimai"}},
				{"type": "shortcut", "data": {"shortcut_name": "Billing"}},
			]
		),
	}
	assert sorted(texts(json_texts(json.dumps(workspace), "app/stempelwerk.json"))) == [
		("Bill your time", None),
		("Billing", None),
		("From Kimai", None),
		("Hours per month", None),
		("Kimai to ERPNext", None),
		("Mappings", None),
		("Open entries", None),
		("Recent invoices", None),
		("Stempelwerk", None),
		("{} open", None),
	]


@pytest.mark.parametrize(
	("document", "expected"),
	[
		({"doctype": "Sidebar", "title": "Time", "items": [{"label": "Billing"}, {}]}, ["Billing", "Time"]),
		({"doctype": "Workspace Sidebar", "title": "Time", "items": [{"label": "Runs"}]}, ["Runs", "Time"]),
		({"doctype": "Desktop Icon", "label": "Stempelwerk"}, ["Stempelwerk"]),
		({"doctype": "Report", "report_name": "Unbilled Hours"}, ["Unbilled Hours"]),
		({"doctype": "Page", "name": "stempelwerk-billing", "title": "Billing"}, ["Billing"]),
		({"doctype": "Page", "name": "stempelwerk-billing"}, ["stempelwerk-billing"]),
		(
			{"doctype": "Print Format", "name": "Activity Report", "html": '<th>{{ _("Hours") }}</th>'},
			["Hours"],
		),
		({"doctype": "Print Format", "name": "Activity Report"}, []),
		({"doctype": "Dock", "items": [{"title": "Stempelwerk"}]}, []),
	],
)
def test_each_kind_of_document_gives_the_texts_frappe_translates(document, expected):
	assert (
		sorted(text for text, _context in texts(json_texts(json.dumps(document), "app/x.json"))) == expected
	)


@pytest.mark.parametrize(
	"code", ['[{"doctype": "Custom Field"}]', '{"name": "stempelwerk"}', '{"doctype": 1}']
)
def test_json_that_is_not_a_document_holds_no_texts(code):
	assert list(json_texts(code, "app/x.json")) == []


def test_a_kind_of_document_without_a_rule_stops_the_guard():
	with pytest.raises(SourceError, match="no rule for the texts of a Number Card document"):
		list(json_texts('{"doctype": "Number Card", "label": "Open"}', "app/x.json"))


def test_hooks_give_the_app_title_and_labels_but_not_the_description():
	code = """
app_name = "stempelwerk"
app_title = "Stempelwerk"
app_description = "Bills time tracked in Kimai"
add_to_apps_screen = [{"name": "stempelwerk", "title": "Stempelwerk Billing", "route": "/app/billing"}]
standard_navbar_items = [{"item_label": "Kimai Status", "item_type": "Route"}, {"item_type": "Separator"}]
standard_help_items = [{"item_label": "Billing Guide"}]
x, y = 1, 2
"""
	assert sorted(texts(hooks_texts(code, "app/hooks.py"))) == [
		("Billing Guide", None),
		("Kimai Status", None),
		("Stempelwerk", None),
		("Stempelwerk Billing", None),
	]


def test_hooks_read_without_running_them_must_be_literals():
	with pytest.raises(SourceError, match="literal str"):
		list(hooks_texts("app_title = TITLE", "app/hooks.py"))


def test_modules_are_one_per_line():
	assert list(module_texts("Stempelwerk\n\n Billing \n", "app/modules.txt")) == [
		(("Stempelwerk", None), "app/modules.txt:1"),
		(("Billing", None), "app/modules.txt:3"),
	]


@pytest.mark.parametrize(
	("text", "translatable"),
	[
		("Hours", True),
		("{0}", False),
		("15", False),
		("fa fa-clock", False),
		("12px", False),
		("eval:doc.x", False),
	],
)
def test_only_texts_frappe_translates_count(text, translatable):
	assert is_translatable(text) is translatable


def write(root: Path, relative: str, content: str):
	path = root / relative
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(content, encoding="utf-8")


def test_collect_reads_every_kind_of_file_of_an_app_and_skips_tests_built_and_hidden_files(tmp_path):
	app = tmp_path / "demo"
	write(app, "modules.txt", "Demo\n")
	write(app, "hooks.py", 'app_title = "Demo App"\n')
	write(app, "api.py", 'from frappe import _\n_("Saved")\n_("{0}")\n')
	write(app, "public/js/demo.bundle.js", '__("Loaded");\n')
	write(app, "public/js/types.ts", '__("Typed");\n')
	write(app, "public/js/Demo.vue", '<template>{{ __("Shown") }}</template>\n')
	write(app, "templates/demo.html", '{{ _("Rendered") }}\n')
	write(
		app,
		"demo/doctype/demo_entry/demo_entry.json",
		json.dumps({"doctype": "DocType", "name": "Demo Entry"}),
	)
	write(app, "package.json", '{"name": "demo"}')
	write(app, "README.md", '_("Not source")')
	write(app, "tests/test_demo.py", '_("In a test")\n')
	write(app, "tests/fixture.json", '{"doctype": "Customer"}')
	write(app, "public/dist/demo.bundle.js", '__("Built")\n')
	write(app, "node_modules/lib/index.js", '__("Installed")\n')
	write(app, ".cache/x.py", '_("Hidden")\n')
	assert collect(app) == {
		("Demo", None): {"demo/modules.txt:1"},
		("Demo App", None): {"demo/hooks.py:1"},
		("Demo Entry", None): {"demo/demo/doctype/demo_entry/demo_entry.json"},
		("Loaded", None): {"demo/public/js/demo.bundle.js:1"},
		("Rendered", None): {"demo/templates/demo.html:1"},
		("Saved", None): {"demo/api.py:2"},
		("Shown", None): {"demo/public/js/Demo.vue:1"},
		("Typed", None): {"demo/public/js/types.ts:1"},
	}


def test_collect_joins_the_places_of_one_text(tmp_path):
	app = tmp_path / "demo"
	write(app, "a.py", '_("Hours")\n')
	write(app, "b.js", '\n__("Hours");\n')
	assert collect(app) == {("Hours", None): {"demo/a.py:1", "demo/b.js:2"}}


def test_rows_are_read_as_frappe_reads_them(tmp_path):
	path = tmp_path / "de.csv"
	path.write_text(
		'Hours,Stunden\n"Fetch, then bill","Abrufen, dann abrechnen"\nChange,Wechselgeld,Coins\n'
		"Line\\nbreak,Zeilen\\numbruch\nOpen,Offen,\n",
		encoding="utf-8",
	)
	rows = read_rows(path)
	assert rows == [
		["Hours", "Stunden"],
		["Fetch, then bill", "Abrufen, dann abrechnen"],
		["Change", "Wechselgeld", "Coins"],
		["Line\nbreak", "Zeilen\numbruch"],
		["Open", "Offen", ""],
	]
	assert [row_key(row) for row in rows] == [
		("Hours", None),
		("Fetch, then bill", None),
		("Change", "Coins"),
		("Line\nbreak", None),
		("Open", None),
	]


# Field definitions written in Python: the custom fields the app adds to stock DocTypes are dictionaries in a
# module, not JSON documents, and the form shows their labels, descriptions and select options through `__`.


def test_python_field_definitions_give_labels_descriptions_and_select_options():
	code = """
FIELDS = (
	{"fieldname": "demo_section", "fieldtype": "Section Break", "label": "Demo", "depends_on": "eval:doc.x"},
	{
		"fieldname": "demo_state",
		"fieldtype": "Select",
		"label": "Demo State",
		"description": "Where the entry stands.",
		"options": "\\nOpen\\nDone\\n15",
		**COMMON,
	},
	{"fieldname": "naming_series", "fieldtype": "Select", "options": "DEMO-.YYYY.-"},
	{"fieldname": "demo_help", "fieldtype": "HTML", "options": "<p>Read me.</p>"},
	{"fieldname": "demo_customer", "fieldtype": "Link", "label": "Customer", "options": "Customer"},
)
OTHER = {"label": "Not a field", "fieldtype": "Data"}
"""
	assert sorted(texts(field_texts(code, "app/fields.py"))) == [
		("<p>Read me.</p>", None),
		("Customer", None),
		("Demo", None),
		("Demo State", None),
		("Done", None),
		("Open", None),
		("Where the entry stands.", None),
	]


def test_python_field_texts_carry_the_line_of_their_value():
	code = '\nFIELD = {\n\t"fieldname": "demo_hours",\n\t"fieldtype": "Float",\n\t"label": "Hours",\n}\n'
	assert list(field_texts(code, "app/fields.py")) == [(("Hours", None), "app/fields.py:5")]


@pytest.mark.parametrize(
	"value",
	['"label": LABEL', '"label": f"Hours {unit}"', '"description": "Hours " + unit', '"options": OPTIONS'],
)
def test_python_field_text_that_is_not_written_out_stops_the_guard(value):
	code = f'FIELD = {{"fieldname": "demo_state", "fieldtype": "Select", {value}}}'
	with pytest.raises(SourceError, match=r"app/fields.py:1: .*must be written out as one string"):
		list(field_texts(code, "app/fields.py"))


def test_python_field_type_that_is_not_written_out_stops_the_guard():
	with pytest.raises(SourceError, match="fieldtype"):
		list(
			field_texts('FIELD = {"fieldname": "demo_state", "fieldtype": KIND, "options": "A"}', "app/f.py")
		)


def test_collect_reads_the_field_definitions_of_python_modules(tmp_path):
	app = tmp_path / "demo"
	write(app, "fields.py", 'FIELD = {"fieldname": "demo_hours", "fieldtype": "Float", "label": "Hours"}\n')
	write(app, "hooks.py", 'FIELD = {"fieldname": "demo_rate", "fieldtype": "Float", "label": "Rate"}\n')
	assert collect(app) == {
		("Hours", None): {"demo/fields.py:1"},
		("Rate", None): {"demo/hooks.py:1"},
	}


def test_the_collector_sees_the_labels_of_the_timesheet_fields(found):
	assert any(place.startswith("stempelwerk/timesheet_fields.py:") for place in found["Kimai ID", None])
	assert ("Excluded", None) in found
