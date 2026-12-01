"""The rules of the Stempelwerk Settings, checked without a bench, and the DocType file they belong to: which values
are required once fetching is switched on, how the Kimai address is cleaned up, and the closed set of intervals."""

import json
from pathlib import Path

import pytest

from stempelwerk.settings_rules import (
	DEFAULT_INTERVAL,
	Checked,
	FetchInterval,
	Problem,
	check,
)

DOCTYPE_FILE = (
	Path(__file__).resolve().parents[1]
	/ "stempelwerk"
	/ "doctype"
	/ "stempelwerk_settings"
	/ "stempelwerk_settings.json"
)

# Settings that are complete: every test changes one value of these.
COMPLETE = {
	"enabled": True,
	"address": "https://kimai.example.com",
	"token": "invented-token-1234",
	"start_date": "2026-01-01",
	"default_item": "Consulting",
	"interval": "Hourly",
}


def checked(**changes) -> Checked:
	return check(**{**COMPLETE, **changes})


@pytest.fixture(scope="module")
def doctype() -> dict:
	return json.loads(DOCTYPE_FILE.read_text(encoding="utf-8"))


def fields_of(doctype: dict) -> dict[str, dict]:
	return {field["fieldname"]: field for field in doctype["fields"]}


# --- the closed set of intervals ------------------------------------------------------------------------------


def test_the_intervals_are_exactly_four_and_their_values_never_change():
	assert [interval.value for interval in FetchInterval] == [
		"Every 15 minutes",
		"Hourly",
		"Every 6 hours",
		"Daily",
	]
	assert DEFAULT_INTERVAL is FetchInterval.HOURLY


@pytest.mark.parametrize("interval", [interval.value for interval in FetchInterval])
def test_every_interval_of_the_set_is_accepted(interval):
	assert checked(interval=interval).problems == ()


@pytest.mark.parametrize("interval", ["", None, "hourly", "Weekly", " Hourly", 60])
def test_an_interval_outside_the_set_is_refused_even_when_fetching_is_off(interval):
	assert checked(interval=interval).problems == (Problem.INTERVAL_UNKNOWN,)
	assert checked(enabled=False, interval=interval).problems == (Problem.INTERVAL_UNKNOWN,)


# --- complete and switched-off settings -----------------------------------------------------------------------


def test_complete_settings_pass_with_the_address_kept():
	assert checked() == Checked(address="https://kimai.example.com", problems=())


def test_switched_off_settings_may_be_empty_so_they_can_be_filled_in_steps():
	result = check(
		enabled=False, address=None, token=None, start_date=None, default_item=None, interval="Daily"
	)
	assert result == Checked(address="", problems=())


# --- required once fetching is switched on --------------------------------------------------------------------


@pytest.mark.parametrize(
	("field", "value", "problem"),
	[
		("address", None, Problem.ADDRESS_MISSING),
		("address", "", Problem.ADDRESS_MISSING),
		("address", "   ", Problem.ADDRESS_MISSING),
		("token", None, Problem.TOKEN_MISSING),
		("token", "", Problem.TOKEN_MISSING),
		("token", " \t", Problem.TOKEN_MISSING),
		("start_date", None, Problem.START_DATE_MISSING),
		("start_date", "", Problem.START_DATE_MISSING),
		("default_item", None, Problem.DEFAULT_ITEM_MISSING),
		("default_item", "", Problem.DEFAULT_ITEM_MISSING),
	],
)
def test_each_required_value_is_named_when_it_is_missing(field, value, problem):
	assert checked(**{field: value}).problems == (problem,)


def test_every_missing_value_is_named_in_the_order_of_the_form():
	result = checked(address="", token="", start_date=None, default_item=None, interval="x")
	assert result.problems == (
		Problem.ADDRESS_MISSING,
		Problem.TOKEN_MISSING,
		Problem.INTERVAL_UNKNOWN,
		Problem.START_DATE_MISSING,
		Problem.DEFAULT_ITEM_MISSING,
	)


def test_a_masked_token_counts_as_given():
	"""Frappe hands a saved password back as asterisks; the token itself stays in its encrypted store."""
	assert checked(token="*******").problems == ()


# --- the address ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
	("pasted", "kept"),
	[
		("https://kimai.example.com/api", "https://kimai.example.com"),
		("https://kimai.example.com/api/", "https://kimai.example.com"),
		("  https://kimai.example.com/  ", "https://kimai.example.com"),
		("https://example.com/kimai/api", "https://example.com/kimai"),
		("https://example.com/kimai-api", "https://example.com/kimai-api"),
	],
)
def test_the_address_is_kept_without_a_pasted_api_suffix_or_trailing_slash(pasted, kept):
	assert checked(address=pasted) == Checked(address=kept, problems=())


def test_the_address_is_cleaned_up_even_when_fetching_is_off():
	assert checked(enabled=False, address="https://kimai.example.com/api/").address == (
		"https://kimai.example.com"
	)


@pytest.mark.parametrize(
	"address",
	[
		"kimai.example.com",
		"ftp://kimai.example.com",
		"https://user:secret@kimai.example.com",
		"https://kimai.example.com/?page=1",
		"https://kimai.example.com:99999",
	],
)
def test_an_address_that_is_no_plain_web_address_is_refused_and_not_kept(address):
	assert checked(address=address) == Checked(address=address.strip(), problems=(Problem.ADDRESS_INVALID,))
	assert checked(enabled=False, address=address).problems == (Problem.ADDRESS_INVALID,)


def test_the_problems_are_stable_strings_for_the_controller_and_the_log():
	assert {problem.value for problem in Problem} == {
		"address_missing",
		"address_invalid",
		"token_missing",
		"interval_unknown",
		"start_date_missing",
		"default_item_missing",
	}


# --- the DocType file -----------------------------------------------------------------------------------------


def test_the_doctype_is_the_single_settings_document_of_the_module(doctype):
	assert {key: doctype[key] for key in ("doctype", "name", "module", "issingle")} == {
		"doctype": "DocType",
		"name": "Stempelwerk Settings",
		"module": "Stempelwerk",
		"issingle": 1,
	}
	assert doctype["description"]


def test_the_fields_are_the_settings_of_the_feature_in_the_order_of_the_form(doctype):
	values = [
		(field["fieldname"], field["fieldtype"], field.get("options"))
		for field in doctype["fields"]
		if field["fieldtype"] not in {"Section Break", "Column Break"}
	]
	assert values == [
		("enabled", "Check", None),
		("kimai_url", "Data", None),
		("api_token", "Password", None),
		("fetch_interval", "Select", "\n".join(interval.value for interval in FetchInterval)),
		("start_date", "Date", None),
		("company", "Link", "Company"),
		("default_item", "Link", "Item"),
		("require_employee_mapping", "Check", None),
	]
	assert doctype["field_order"] == [field["fieldname"] for field in doctype["fields"]]


def test_the_defaults_are_off_hourly_today_and_mapping_required(doctype):
	fields = fields_of(doctype)
	assert fields["enabled"]["default"] == "0"
	assert fields["fetch_interval"]["default"] == DEFAULT_INTERVAL.value
	assert fields["start_date"]["default"] == "Today"
	assert fields["require_employee_mapping"]["default"] == "1"


def test_the_form_marks_what_the_rules_require_once_fetching_is_on(doctype):
	fields = fields_of(doctype)
	required = {name for name, field in fields.items() if field.get("mandatory_depends_on")}
	assert required == {"kimai_url", "api_token", "start_date", "default_item"}
	assert {fields[name]["mandatory_depends_on"] for name in required} == {"eval:doc.enabled"}
	assert fields["fetch_interval"]["reqd"] == 1


def test_every_field_tells_the_bookkeeper_what_it_does_and_breaks_carry_no_text_but_a_section_title(doctype):
	for field in doctype["fields"]:
		if field["fieldtype"] == "Column Break":
			assert "label" not in field, field["fieldname"]
		elif field["fieldtype"] == "Section Break":
			assert field["label"], field["fieldname"]
		else:
			assert field["label"] and field["description"], field["fieldname"]


def test_only_the_system_manager_and_the_accounts_manager_may_read_and_change_the_settings(doctype):
	assert doctype["permissions"] == [
		{"role": "System Manager", "read": 1, "write": 1},
		{"role": "Accounts Manager", "read": 1, "write": 1},
	]
