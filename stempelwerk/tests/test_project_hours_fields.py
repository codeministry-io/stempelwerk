"""The fields Stempelwerk adds to the stock DocType Project, read without a bench: the budget of hours, which ERPNext has
no field for, and whether it counts per month. What a site makes of them is checked with a bench in test_install.py."""

import pytest

from stempelwerk import project_fields


def test_the_budget_and_its_kind_follow_the_expected_end_date():
	assert project_fields.DOCTYPE == "Project"
	assert [
		(field["fieldname"], field["fieldtype"], field["insert_after"]) for field in project_fields.FIELDS
	] == [
		("stempelwerk_hours_budget", "Float", "expected_end_date"),
		("stempelwerk_hours_monthly", "Check", "stempelwerk_hours_budget"),
	]
	assert tuple(field["fieldname"] for field in project_fields.FIELDS) == (
		project_fields.HOURS_BUDGET,
		project_fields.HOURS_MONTHLY,
	)


def test_the_budget_takes_no_negative_hours_and_both_are_open_to_a_person_but_on_no_printout():
	budget, monthly = project_fields.FIELDS
	assert budget["non_negative"] == 1
	assert monthly["default"] == "0"
	for field in project_fields.FIELDS:
		assert "read_only" not in field and "hidden" not in field and "depends_on" not in field
		assert field["print_hide"] == 1
		assert field["label"] and field["description"]


def test_nobody_changes_a_definition_of_the_registry():
	with pytest.raises(TypeError):
		project_fields.FIELDS[0]["label"] = "Invented"
