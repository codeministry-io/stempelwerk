"""The strict reading of what the billing page sends, and the shape of every answer it gets back.

stempelwerk.api_contract has no Frappe import, so every rule is tested here without a bench. The last tests hold
the whitelisted functions of stempelwerk/api.py, read from their syntax tree, to the table of methods in the
contract, so the page tasks can trust the one file they read."""

import ast
import datetime
import inspect
import json
from pathlib import Path

import pytest

from stempelwerk import api_contract as contract
from stempelwerk.api_contract import Code, ContractError, Field
from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import EntryState, Period
from stempelwerk.billing.rounding import RoundingRule
from stempelwerk.mapping.rules import MappingKind

API = Path(__file__).resolve().parents[1] / "api.py"


def refused(call, *args) -> tuple[Code, Field]:
	with pytest.raises(ContractError) as caught:
		call(*args)
	return caught.value.code, caught.value.field


# The error


def test_a_contract_error_carries_a_stable_code_and_the_field_and_is_a_value_error():
	error = ContractError(Code.MISSING, Field.CUSTOMER)
	assert isinstance(error, ValueError)
	assert (error.code, error.field) == (Code.MISSING, Field.CUSTOMER)
	assert str(error) == "customer: missing"


def test_the_fields_are_the_parameter_names_the_page_sends():
	assert {field.value for field in Field} == {
		"month",
		"first",
		"last",
		"customer",
		"rule",
		"grouping",
		"timesheets",
		"reason",
		"kind",
		"kimai_id",
		"target",
		"run",
	}


# The period


def test_a_month_is_read_as_the_whole_calendar_month():
	assert contract.read_period("2026-11") == Period(datetime.date(2026, 11, 1), datetime.date(2026, 11, 30))
	assert contract.read_period(" 2026-02 ", None, "") == Period(
		datetime.date(2026, 2, 1), datetime.date(2026, 2, 28)
	)


def test_a_first_and_last_day_are_read_as_a_custom_period():
	assert contract.read_period(None, "2026-11-03", "2026-11-17") == Period(
		datetime.date(2026, 11, 3), datetime.date(2026, 11, 17)
	)
	assert contract.read_period("", "2026-11-03", "2026-11-03").first == datetime.date(2026, 11, 3)


@pytest.mark.parametrize(
	"month", ["2026-13", "2026-00", "2026-1", "26-11", "0999-01", "2026/11", "2026-11-01"]
)
def test_anything_but_a_four_digit_year_and_a_two_digit_month_is_refused(month):
	assert refused(contract.read_period, month) == (Code.NOT_A_MONTH, Field.MONTH)


@pytest.mark.parametrize("day", ["2026-02-30", "20261103", "2026-11-3", "2026-W45-1", "2026-11-03T00:00"])
def test_a_day_must_be_an_existing_iso_date(day):
	assert refused(contract.read_period, None, day, "2026-11-30") == (Code.NOT_A_DATE, Field.FIRST)
	assert refused(contract.read_period, None, "2026-11-01", day) == (Code.NOT_A_DATE, Field.LAST)


def test_a_month_and_days_together_are_refused_rather_than_one_of_them_chosen():
	assert refused(contract.read_period, "2026-11", "2026-11-01", None) == (Code.BOTH_PERIODS, Field.MONTH)
	assert refused(contract.read_period, "2026-11", None, "2026-11-30") == (Code.BOTH_PERIODS, Field.MONTH)


def test_a_period_without_a_month_needs_both_days():
	assert refused(contract.read_period, None, None, None) == (Code.MISSING, Field.MONTH)
	assert refused(contract.read_period, "", "", "") == (Code.MISSING, Field.MONTH)
	assert refused(contract.read_period, None, None, "2026-11-30") == (Code.MISSING, Field.FIRST)
	assert refused(contract.read_period, None, "2026-11-01", None) == (Code.MISSING, Field.LAST)


def test_a_period_that_ends_before_it_starts_is_refused():
	assert refused(contract.read_period, None, "2026-11-30", "2026-11-01") == (Code.REVERSED, Field.LAST)


def test_a_custom_period_is_bounded_in_length():
	last = datetime.date(2026, 1, 1) + datetime.timedelta(days=contract.MAX_PERIOD_DAYS - 1)
	assert contract.read_period(None, "2026-01-01", last.isoformat()).last == last
	too_far = (last + datetime.timedelta(days=1)).isoformat()
	assert refused(contract.read_period, None, "2026-01-01", too_far) == (Code.TOO_LONG, Field.LAST)


def test_a_period_value_must_be_text():
	assert refused(contract.read_period, 202611) == (Code.NOT_TEXT, Field.MONTH)
	assert refused(contract.read_period, None, datetime.date(2026, 11, 1), "2026-11-30") == (
		Code.NOT_TEXT,
		Field.FIRST,
	)


# Names and texts


def test_a_customer_is_a_bounded_non_blank_name_without_surrounding_space():
	assert contract.read_customer("  Example Customer Ltd ") == "Example Customer Ltd"
	assert refused(contract.read_customer, None) == (Code.MISSING, Field.CUSTOMER)
	assert refused(contract.read_customer, "") == (Code.MISSING, Field.CUSTOMER)
	assert refused(contract.read_customer, "   ") == (Code.BLANK, Field.CUSTOMER)
	assert refused(contract.read_customer, ["Example"]) == (Code.NOT_TEXT, Field.CUSTOMER)
	assert contract.read_customer("x" * contract.MAX_NAME) == "x" * contract.MAX_NAME
	assert refused(contract.read_customer, "x" * (contract.MAX_NAME + 1)) == (Code.TOO_LONG, Field.CUSTOMER)


def test_an_exclusion_reason_is_bounded_and_not_blank():
	assert contract.read_reason(" Goodwill, agreed by phone ") == "Goodwill, agreed by phone"
	assert refused(contract.read_reason, "\t ") == (Code.BLANK, Field.REASON)
	assert refused(contract.read_reason, "x" * (contract.MAX_REASON + 1)) == (Code.TOO_LONG, Field.REASON)


def test_a_billing_run_is_a_name():
	assert contract.read_run("SW-RUN-0001") == "SW-RUN-0001"
	assert refused(contract.read_run, None) == (Code.MISSING, Field.RUN)


# The choices


def test_the_rounding_rule_and_the_grouping_go_through_their_own_parsers():
	assert contract.read_rule("15") is RoundingRule.FIFTEEN
	assert contract.read_grouping("project_activity") is Grouping.PROJECT_ACTIVITY
	assert refused(contract.read_rule, "30") == (Code.UNKNOWN_CHOICE, Field.RULE)
	assert refused(contract.read_grouping, "Project") == (Code.UNKNOWN_CHOICE, Field.GROUPING)
	assert refused(contract.read_rule, None) == (Code.MISSING, Field.RULE)
	assert refused(contract.read_grouping, 15) == (Code.NOT_TEXT, Field.GROUPING)


# The Timesheets


def test_timesheets_come_as_a_json_list_or_a_list_of_names():
	assert contract.read_timesheets('["TS-0001", "TS-0002"]') == ("TS-0001", "TS-0002")
	assert contract.read_timesheets(["TS-0003"]) == ("TS-0003",)
	assert contract.read_timesheets(("TS-0004",)) == ("TS-0004",)


@pytest.mark.parametrize("value", ["TS-0001", '{"name": "TS-0001"}', "[", 7, '"TS-0001"'])
def test_anything_but_a_list_of_timesheets_is_refused(value):
	assert refused(contract.read_timesheets, value) == (Code.NOT_A_LIST, Field.TIMESHEETS)


def test_a_list_of_timesheets_is_bounded_unique_and_holds_only_names():
	assert refused(contract.read_timesheets, None) == (Code.MISSING, Field.TIMESHEETS)
	assert refused(contract.read_timesheets, "[]") == (Code.EMPTY_LIST, Field.TIMESHEETS)
	names = [f"TS-{number:05}" for number in range(contract.MAX_TIMESHEETS)]
	assert len(contract.read_timesheets(json.dumps(names))) == contract.MAX_TIMESHEETS
	assert refused(contract.read_timesheets, [*names, "TS-99999"]) == (Code.TOO_MANY, Field.TIMESHEETS)
	assert refused(contract.read_timesheets, ["TS-0001", " TS-0001"]) == (Code.DUPLICATE, Field.TIMESHEETS)
	assert refused(contract.read_timesheets, ["TS-0001", 2]) == (Code.NOT_TEXT, Field.TIMESHEETS)
	assert refused(contract.read_timesheets, ["TS-0001", " "]) == (Code.BLANK, Field.TIMESHEETS)


# The mapping


def test_a_mapping_is_read_into_a_frozen_request():
	request = contract.read_mapping("Project", "42", " PROJ-0007 ")
	assert request == contract.MappingRequest(MappingKind.PROJECT, 42, "PROJ-0007")
	assert contract.read_mapping("User", 7, "HR-EMP-00001").kimai_id == 7
	with pytest.raises(AttributeError):
		request.target = "PROJ-0008"


def test_a_mapping_refuses_an_unknown_kind_a_bad_id_and_a_missing_target():
	assert refused(contract.read_mapping, "Team", "1", "X") == (Code.UNKNOWN_CHOICE, Field.KIND)
	assert refused(contract.read_mapping, None, "1", "X") == (Code.MISSING, Field.KIND)
	for kimai_id in ("012", "0", "-1", "1.5", True, 1.0):
		assert refused(contract.read_mapping, "Customer", kimai_id, "X") == (Code.NOT_AN_ID, Field.KIMAI_ID)
	assert refused(contract.read_mapping, "Customer", None, "X") == (Code.MISSING, Field.KIMAI_ID)
	assert refused(contract.read_mapping, "Customer", "", "X") == (Code.MISSING, Field.KIMAI_ID)
	assert refused(contract.read_mapping, "Customer", "3", "") == (Code.MISSING, Field.TARGET)


# The answers


def test_the_small_answers_turn_into_plain_values_with_their_documented_keys():
	queued = contract.FetchQueued(queued=True, job="stempelwerk-fetch")
	assert queued.as_json() == {"queued": True, "job": "stempelwerk-fetch"}
	states = (
		contract.TimesheetState("TS-0001", EntryState.EXCLUDED, "Goodwill"),
		contract.TimesheetState("TS-0002", EntryState.READY, None),
	)
	assert contract.timesheets_as_json(states) == {
		"timesheets": [
			{"name": "TS-0001", "state": "Excluded", "exclusion_reason": "Goodwill"},
			{"name": "TS-0002", "state": "Ready", "exclusion_reason": None},
		]
	}
	assert contract.MapResult("Project-42", 3).as_json() == {"mapping": "Project-42", "mapped": 3}
	assert contract.Draft("ACC-SINV-2026-00001", "/private/files/report.pdf").as_json() == {
		"invoice": "ACC-SINV-2026-00001",
		"report": "/private/files/report.pdf",
	}
	assert contract.BatchStarted("SW-RUN-0001").as_json() == {"run": "SW-RUN-0001"}


def test_an_undo_names_the_deleted_drafts_or_the_reason_it_is_locked():
	done = contract.UndoResult("SW-RUN-0001", ("ACC-SINV-2026-00001",), None)
	assert done.as_json() == {
		"run": "SW-RUN-0001",
		"undone": True,
		"deleted": ["ACC-SINV-2026-00001"],
		"blocked": None,
	}
	locked = contract.UndoResult("SW-RUN-0001", (), "ACC-SINV-2026-00002")
	assert locked.as_json()["blocked"] == {"reason": "submitted", "invoice": "ACC-SINV-2026-00002"}
	assert locked.as_json()["undone"] is False


def test_every_answer_key_list_matches_the_value_that_builds_it():
	answers = {method.name: method.answer for method in contract.METHODS}
	assert answers["fetch_now"] == tuple(contract.FetchQueued(True, None).as_json())
	assert answers["exclude"] == answers["include"] == ("timesheets",)
	assert tuple(contract.TimesheetState("T", EntryState.READY, None).as_json()) == contract.TIMESHEET_KEYS
	assert answers["map"] == tuple(contract.MapResult("M", 0).as_json())
	assert answers["create_draft"] == tuple(contract.Draft("I", None).as_json())
	assert answers["create_batch"] == tuple(contract.BatchStarted("R").as_json())
	assert answers["undo_batch"] == tuple(contract.UndoResult("R", (), None).as_json())


# The table of methods against api.py


def test_the_table_names_each_method_of_the_plan_once_with_one_verb():
	names = [method.name for method in contract.METHODS]
	assert names == [
		"fetch_now",
		"fetch_status",
		"overview",
		"entries",
		"preview",
		"exclude",
		"include",
		"map",
		"create_draft",
		"create_batch",
		"undo_batch",
	]
	reads = {method.name for method in contract.METHODS if method.verb == "GET"}
	assert reads == {"fetch_status", "overview", "entries", "preview"}
	assert {method.verb for method in contract.METHODS} == {"GET", "POST"}
	assert all(set(method.arguments) <= {field.value for field in Field} for method in contract.METHODS)
	assert {method.realtime for method in contract.METHODS} - {None} == {
		contract.FETCH_EVENT,
		contract.BATCH_EVENT,
	}
	assert all(inspect.cleandoc(method.doc) for method in contract.METHODS)


def whitelisted_functions() -> dict[str, ast.FunctionDef]:
	tree = ast.parse(API.read_text(encoding="utf-8"))
	return {
		node.name: node
		for node in tree.body
		if isinstance(node, ast.FunctionDef)
		and any("whitelist" in ast.unparse(decorator) for decorator in node.decorator_list)
	}


def verbs(node: ast.FunctionDef) -> list[str]:
	for decorator in node.decorator_list:
		if isinstance(decorator, ast.Call):
			for keyword in decorator.keywords:
				if keyword.arg == "methods":
					return ast.literal_eval(keyword.value)
	return []


def test_api_whitelists_exactly_the_methods_of_the_table_with_their_verb_and_arguments():
	functions = whitelisted_functions()
	assert sorted(functions) == sorted(method.name for method in contract.METHODS)
	for method in contract.METHODS:
		node = functions[method.name]
		assert verbs(node) == [method.verb], method.name
		assert tuple(argument.arg for argument in node.args.args) == method.arguments, method.name
		# Every argument may be left out by the caller: a missing one is refused by the contract with its field,
		# not by Python with a TypeError the page cannot show.
		assert len(node.args.defaults) == len(node.args.args), method.name
