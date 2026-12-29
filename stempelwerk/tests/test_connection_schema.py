"""The names a setup script of a site writes and reads: fields, defaults and roles of the DocTypes of a connection.
They are a contract with the outside; a changed name has to fail here first."""

import json
from pathlib import Path

import pytest

DOCTYPES = Path(__file__).parent.parent / "stempelwerk" / "doctype"


def definition(name: str) -> dict:
	return json.loads((DOCTYPES / name / f"{name}.json").read_text(encoding="utf-8"))


def fields(name: str) -> dict:
	return {field["fieldname"]: field for field in definition(name)["fields"]}


CONNECTION = {
	"company": ("Link", None),
	"enabled": ("Check", "0"),
	"provider": ("Data", "Kimai"),
	"kimai_url": ("Data", None),
	"api_token": ("Password", None),
	"kimai_customers": ("Table", None),
	"fetch_interval": ("Select", "Hourly"),
	"start_date": ("Date", "Today"),
	"require_employee_mapping": ("Check", "1"),
	"mark_after_import": ("Check", "1"),
	"release_on_delete": ("Check", "1"),
	"sync_customers": ("Check", "0"),
	"sync_projects": ("Check", "0"),
	"sync_activity_types": ("Check", "0"),
	"sync_create": ("Check", "1"),
	"sync_update": ("Check", "1"),
	"sync_hide": ("Check", "1"),
	"project_fields": ("HTML", None),
	"sync_project_period": ("Check", "0"),
	"sync_project_hours": ("Check", "0"),
	"sync_project_numbers": ("Check", "0"),
	"connection_id": ("Data", None),
	"instance_id": ("Data", None),
	"last_fetch": ("Datetime", None),
	"last_outcome": ("Select", None),
}


def test_the_fields_of_a_connection():
	found = {
		name: (field["fieldtype"], field.get("default"))
		for name, field in fields("kimai_connection").items()
		if field["fieldtype"] not in ("Section Break", "Column Break", "Tab Break")
	}
	assert found == CONNECTION


def test_the_switches_of_the_project_fields_are_no_boxes_to_tick():
	"""The form shows them in the section with a button that shows first what changes, and a copy does not take them along."""
	found = fields("kimai_connection")
	for name in ("sync_project_period", "sync_project_hours", "sync_project_numbers"):
		assert (found[name]["read_only"], found[name]["hidden"], found[name]["no_copy"]) == (1, 1, 1), name


def test_a_connection_is_the_one_document_of_its_company():
	company = fields("kimai_connection")["company"]
	assert definition("kimai_connection")["autoname"] == "field:company"
	assert not definition("kimai_connection").get("issingle")
	assert (company["options"], company["reqd"], company["unique"], company["set_only_once"]) == (
		"Company",
		1,
		1,
		1,
	)


def test_the_customers_of_a_shared_kimai():
	assert definition("kimai_connection_customer")["istable"] == 1
	assert {name: field["fieldtype"] for name, field in fields("kimai_connection_customer").items()} == {
		"kimai_customer_id": "Int",
		"kimai_customer_name": "Data",
	}


def test_the_fields_of_a_release():
	assert {name: field["fieldtype"] for name, field in fields("stempelwerk_release").items()} == {
		"provider": "Data",
		"company": "Link",
		"reference_doctype": "Link",
		"reference_name": "Dynamic Link",
		"release_key": "Data",
	}
	assert fields("stempelwerk_release")["release_key"]["unique"] == 1


@pytest.mark.parametrize(
	("name", "added"),
	[
		("kimai_mapping", ("provider", "company", "mapping_key")),
		("kimai_fetch_log", ("provider", "company")),
		("kimai_sync_log", ("provider", "company")),
		("kimai_sync_item", ("provider", "company", "connection_id")),
	],
)
def test_what_belongs_to_a_connection_names_it(name, added):
	assert set(added) <= set(fields(name))


@pytest.mark.parametrize("name", ["kimai_connection", "stempelwerk_release"])
def test_the_roles(name):
	assert {row["role"] for row in definition(name)["permissions"]} == {"System Manager", "Accounts Manager"}
