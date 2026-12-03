"""The definition of the check field "Sync to Kimai" on Customer, Project and Activity Type, without a bench: one
field per DocType, ticked by a person, offered as a filter of the list, and written the way install.py registers a
custom field. What the field is on a site is checked with a bench in test_sync_modes.py."""

import pytest

from stempelwerk.sync import fields
from stempelwerk.sync.fields import FIELD, FIELDS

DOCTYPES = ("Customer", "Project", "Activity Type")


def test_the_field_carries_the_prefix_of_the_app():
	assert FIELD == "stempelwerk_sync_to_kimai"


def test_each_of_the_three_doctypes_gets_exactly_this_one_field():
	assert tuple(FIELDS) == DOCTYPES
	for doctype in DOCTYPES:
		assert [field["fieldname"] for field in FIELDS[doctype]] == [FIELD]


@pytest.mark.parametrize("doctype", DOCTYPES)
def test_the_field_is_a_check_a_person_ticks_and_the_list_filters_by(doctype):
	(field,) = FIELDS[doctype]

	assert (field["fieldtype"], field["label"]) == ("Check", "Sync to Kimai")
	assert field["in_standard_filter"] == 1
	assert field["default"] == "0"
	assert not field.get("read_only")
	assert not field.get("hidden")
	assert field["no_copy"] == 1
	assert "module" not in field


@pytest.mark.parametrize("doctype", DOCTYPES)
def test_the_description_says_when_the_field_counts(doctype):
	(field,) = FIELDS[doctype]

	assert "Released only" in field["description"]
	assert "Stempelwerk Settings" in field["description"]


def test_each_field_stands_behind_a_field_of_its_doctype():
	assert {doctype: FIELDS[doctype][0]["insert_after"] for doctype in DOCTYPES} == {
		"Customer": "disabled",
		"Project": "is_active",
		"Activity Type": "disabled",
	}


def test_no_caller_can_change_a_definition():
	(field,) = FIELDS["Customer"]

	with pytest.raises(TypeError):
		field["label"] = "Changed"
	with pytest.raises(TypeError):
		FIELDS["Employee"] = ()


def test_the_module_needs_no_frappe():
	assert "frappe" not in fields.__dict__
