"""The strict reading of what the billing page sends, and the shape of every answer it gets back.

stempelwerk.api_contract has no Frappe import, so every rule is tested here without a bench. The last tests hold
the whitelisted functions of stempelwerk/api.py, read from their syntax tree, to the table of methods in the
contract, so the page tasks can trust the one file they read."""

import ast
import datetime
import inspect
import json
from decimal import Decimal
from pathlib import Path

import pytest

from stempelwerk import api_contract as contract
from stempelwerk.api_contract import Code, ContractError, Field, SetupProblem
from stempelwerk.billing.grouping import Grouping
from stempelwerk.billing.preview import EntryState, Period, calendar_month
from stempelwerk.billing.rounding import RoundingRule, clock
from stempelwerk.billing.run_rules import (
	CustomerOutcome,
	Outcome,
	RunState,
	UndoDecision,
	UndoRefusal,
)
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
		"batch_status",
		"batch_runs",
		"retry_batch",
		"setup_status",
		"selection_total",
	]
	reads = {method.name for method in contract.METHODS if method.verb == "GET"}
	assert reads == {
		"fetch_status",
		"overview",
		"entries",
		"preview",
		"batch_status",
		"batch_runs",
		"setup_status",
		"selection_total",
	}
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


# The extensions of the contract: the default period, the unassigned entries, the runs read again, the currency and
# the state of the setup


def test_the_overview_alone_may_leave_out_the_whole_period():
	assert contract.read_period_or_default(None, None, None) is None
	assert contract.read_period_or_default("", "", "") is None
	assert contract.read_period_or_default("2026-11") == calendar_month(2026, 11)
	assert contract.read_period_or_default(None, "2026-11-03", "2026-11-17").last == datetime.date(
		2026, 11, 17
	)
	# Half a period is still refused, as read_period refuses it.
	assert refused(contract.read_period_or_default, None, "2026-11-01", None) == (Code.MISSING, Field.LAST)
	assert refused(contract.read_period_or_default, None, None, "2026-11-30") == (Code.MISSING, Field.FIRST)
	assert refused(contract.read_period_or_default, "2026-11", "2026-11-01") == (
		Code.BOTH_PERIODS,
		Field.MONTH,
	)


def test_the_entries_alone_may_leave_out_the_customer_for_the_entries_without_one():
	assert contract.read_customer_or_unassigned(None) is None
	assert contract.read_customer_or_unassigned("") is None
	assert contract.read_customer_or_unassigned(" Example Customer Ltd ") == "Example Customer Ltd"
	assert refused(contract.read_customer_or_unassigned, "  ") == (Code.BLANK, Field.CUSTOMER)
	assert refused(contract.read_customer_or_unassigned, 7) == (Code.NOT_TEXT, Field.CUSTOMER)


def test_an_undo_still_running_or_undone_already_is_an_answer_with_its_own_reason():
	assert contract.UNDO_REASONS == ("submitted", "not_finished", "already_undone", "not_all_visible")
	running = contract.UndoResult.refused("SW-RUN-0001", UndoRefusal.NOT_FINISHED)
	assert running.as_json() == {
		"run": "SW-RUN-0001",
		"undone": False,
		"deleted": [],
		"blocked": {"reason": "not_finished", "invoice": None},
	}
	undone = contract.UndoResult.refused("SW-RUN-0001", UndoRefusal.ALREADY_UNDONE)
	assert undone.as_json()["blocked"] == {"reason": "already_undone", "invoice": None}
	submitted = contract.UndoResult.refused(
		"SW-RUN-0001", UndoRefusal.INVOICE_SUBMITTED, "ACC-SINV-2026-00002"
	)
	assert submitted.as_json() == contract.UndoResult("SW-RUN-0001", (), "ACC-SINV-2026-00002").as_json()
	assert {contract.undo_reason(refusal) for refusal in UndoRefusal} == set(contract.UNDO_REASONS)


def test_an_undo_result_refuses_an_unknown_reason_and_a_refusal_that_deleted_something():
	with pytest.raises(ValueError, match="reason"):
		contract.UndoResult("SW-RUN-0001", (), None, "lost")
	with pytest.raises(ValueError, match="deletes nothing"):
		contract.UndoResult("SW-RUN-0001", ("ACC-SINV-2026-00001",), None, "not_finished")
	with pytest.raises(ValueError):
		contract.undo_reason("lost")


EURO = contract.Currency("EUR", "€", True, 2, "#.###,##")
MOMENT = datetime.datetime(2026, 12, 1, 9, 30)


def summary(state=RunState.FINISHED, finished_on=MOMENT) -> contract.RunSummary:
	return contract.RunSummary(
		name="SW-RUN-2026-00001",
		state=state,
		period=calendar_month(2026, 11),
		rule=RoundingRule.FIFTEEN,
		grouping=Grouping.PROJECT,
		started_by="bookkeeper@example.com",
		started_on=datetime.datetime(2026, 12, 1, 9, 0),
		finished_on=finished_on,
	)


ROWS = (
	CustomerOutcome(
		"Example Customer A",
		Outcome.DRAFT_CREATED,
		invoice="ACC-SINV-2026-00001",
		amount=270,
		hours="2.25",
		entries=2,
	),
	CustomerOutcome(
		"Example Customer B", Outcome.BLOCKED, reason_text="Some entries are not mapped.", entries=1
	),
	CustomerOutcome(
		"Example Customer C",
		Outcome.FAILED,
		reason_code="invoice_refused",
		reason_text="Not accepted.",
		amount=60,
	),
)


def test_the_currency_names_what_the_page_needs_to_write_an_amount():
	assert EURO.as_json() == {
		"code": "EUR",
		"symbol": "€",
		"symbol_on_right": True,
		"precision": 2,
		"number_format": "#.###,##",
	}
	assert tuple(EURO.as_json()) == contract.CURRENCY_KEYS
	# A currency without a symbol is written with its code.
	assert contract.Currency("XTS", None, False, 0, "#,###").as_json()["symbol"] == "XTS"
	assert contract.Currency("XTS", " ", 0, 0, "#,###").as_json()["symbol_on_right"] is False


@pytest.mark.parametrize(
	("code", "precision"), [("", 2), (None, 2), ("EUR", -1), ("EUR", 10), ("EUR", True), ("EUR", 2.0)]
)
def test_a_currency_needs_a_code_and_a_precision_a_currency_field_can_hold(code, precision):
	with pytest.raises(ValueError):
		contract.Currency(code, "€", False, precision, "#.###,##")


def answer_of(name: str) -> tuple[str, ...]:
	return next(method.answer for method in contract.METHODS if method.name == name)


def test_a_run_read_again_has_its_options_totals_rows_and_whether_undo_and_retry_are_offered():
	decision = UndoDecision(True, None, None, ("ACC-SINV-2026-00001",), ())
	answer = contract.RunStatus(summary(RunState.FINISHED_WITH_ERRORS), ROWS, decision, EURO).as_json()
	assert tuple(answer) == answer_of("batch_status")
	assert answer["run"] == {
		"name": "SW-RUN-2026-00001",
		"state": "Finished with errors",
		"period": {"first": "2026-11-01", "last": "2026-11-30", "month": {"year": 2026, "number": 11}},
		"rule": "15",
		"grouping": "project",
		"started_by": "bookkeeper@example.com",
		"started_on": "2026-12-01T09:00:00",
		"finished_on": "2026-12-01T09:30:00",
	}
	assert tuple(answer["run"]) == contract.RUN_KEYS
	assert answer["totals"] == {
		"customers": 3,
		"drafts": 1,
		"skipped": 1,
		"failed": 1,
		"amount": "270",
		"hours": "2.25",
		"entries": 2,
	}
	assert answer["customers"][0] == {
		"customer": "Example Customer A",
		"outcome": "Draft created",
		"invoice": "ACC-SINV-2026-00001",
		"reason_code": None,
		"reason_text": None,
		"amount": "270",
		"hours": "2.25",
		"entries": 2,
	}
	assert all(tuple(row) == contract.OUTCOME_KEYS for row in answer["customers"])
	assert answer["customers"][2]["reason_code"] == "invoice_refused"
	assert answer["undo"] == {"allowed": True, "reason": None, "invoice": None}
	assert answer["retry"] == {"allowed": True, "reason": None}
	assert answer["currency"] == EURO.as_json()
	assert json.loads(json.dumps(answer)) == answer


def test_a_run_that_cannot_be_undone_or_retried_says_why_before_anyone_clicks():
	locked = UndoDecision(False, UndoRefusal.INVOICE_SUBMITTED, "ACC-SINV-2026-00001", (), ())
	answer = contract.RunStatus(summary(), ROWS[:2], locked, EURO).as_json()
	assert answer["undo"] == {"allowed": False, "reason": "submitted", "invoice": "ACC-SINV-2026-00001"}
	assert answer["retry"] == {"allowed": False, "reason": "not_finished_with_errors"}
	running = UndoDecision(False, UndoRefusal.NOT_FINISHED, None, (), ())
	answer = contract.RunStatus(summary(RunState.RUNNING, None), (), running, EURO).as_json()
	assert answer["undo"] == {"allowed": False, "reason": "not_finished", "invoice": None}
	assert answer["run"]["finished_on"] is None
	assert Decimal(answer["totals"]["amount"]) == 0


def test_a_run_whose_customers_are_not_all_visible_offers_neither_undo_nor_retry():
	hidden = UndoDecision(False, UndoRefusal.NOT_ALL_VISIBLE, None, (), ())
	answer = contract.RunStatus(
		summary(RunState.FINISHED_WITH_ERRORS), ROWS[:1], hidden, EURO, hidden_failed=1
	).as_json()
	assert answer["undo"] == {"allowed": False, "reason": "not_all_visible", "invoice": None}
	assert answer["retry"] == {"allowed": False, "reason": "not_all_visible"}
	assert tuple(answer) == answer_of("batch_status")
	assert "not_all_visible" in contract.UNDO_REASONS
	assert contract.undo_reason(UndoRefusal.NOT_ALL_VISIBLE) == "not_all_visible"


def test_an_undo_refused_for_hidden_customers_names_no_invoice_and_deletes_nothing():
	answer = contract.UndoResult.refused("SW-RUN-2026-00001", UndoRefusal.NOT_ALL_VISIBLE).as_json()
	assert answer == {
		"run": "SW-RUN-2026-00001",
		"undone": False,
		"deleted": [],
		"blocked": {"reason": "not_all_visible", "invoice": None},
	}


def test_the_last_runs_are_listed_with_their_counts_and_bounded():
	row = contract.RunListRow(summary(), drafts=3, skipped=1, failed=0)
	assert row.as_json() == {
		"name": "SW-RUN-2026-00001",
		"state": "Finished",
		"period": {"first": "2026-11-01", "last": "2026-11-30", "month": {"year": 2026, "number": 11}},
		"started_on": "2026-12-01T09:00:00",
		"finished_on": "2026-12-01T09:30:00",
		"drafts": 3,
		"skipped": 1,
		"failed": 0,
	}
	assert tuple(row.as_json()) == contract.RUN_LIST_KEYS
	assert contract.runs_as_json([row] * contract.MAX_RUNS) == {"runs": [row.as_json()] * contract.MAX_RUNS}
	assert tuple(contract.runs_as_json([])) == answer_of("batch_runs")
	with pytest.raises(ValueError, match="at most"):
		contract.runs_as_json([row] * (contract.MAX_RUNS + 1))


def test_the_setup_status_names_each_problem_by_its_code_in_a_fixed_order():
	ready = contract.SetupStatus(frozenset(), can_open_settings=False)
	assert ready.as_json() == {
		"enabled": True,
		"complete": True,
		"ready": True,
		"problems": [],
		"can_open_settings": False,
	}
	assert tuple(ready.as_json()) == answer_of("setup_status")
	found = frozenset({SetupProblem.FISCAL_YEAR_MISSING, SetupProblem.TOKEN_MISSING, SetupProblem.DISABLED})
	assert contract.SetupStatus(found, can_open_settings=True).as_json() == {
		"enabled": False,
		"complete": False,
		"ready": False,
		"problems": ["disabled", "token_missing", "fiscal_year_missing"],
		"can_open_settings": True,
	}
	# The settings may be complete while ERPNext still lacks what an invoice needs.
	answer = contract.SetupStatus(frozenset({SetupProblem.PRICE_LIST_MISSING}), True).as_json()
	assert (answer["complete"], answer["ready"]) == (True, False)
	assert [problem.value for problem in SetupProblem] == [
		"disabled",
		"address_missing",
		"token_missing",
		"start_date_missing",
		"company_missing",
		"default_item_missing",
		"price_list_missing",
		"price_list_currency",
		"fiscal_year_missing",
	]


# The code of a refusal in the error response, and the total of a selection


def test_the_refusal_of_an_error_is_what_the_page_reads_from_the_error_response():
	error = ValueError("invented")
	assert contract.refusal_of(error) == {}
	error.refusal = "no_rate"
	assert contract.refusal_of(error) == {"refusal": "no_rate"}
	error.refused = {}
	assert contract.refusal_of(error) == {"refusal": "no_rate"}
	error.refused = {"TS-0001": "on_invoice", "TS-0002": "cancelled"}
	assert contract.refusal_of(error) == {
		"refusal": "no_rate",
		"refused": {"TS-0001": "on_invoice", "TS-0002": "cancelled"},
	}
	assert tuple(contract.refusal_of(error)) == contract.REFUSAL_KEYS


@pytest.mark.parametrize("code", [None, "", 7, ("no_rate",)])
def test_an_error_without_a_code_of_text_delivers_no_refusal(code):
	error = ValueError("invented")
	error.refusal = code
	error.refused = {"TS-0001": "on_invoice"}
	assert contract.refusal_of(error) == {}


def test_refused_timesheets_that_are_no_mapping_are_not_delivered():
	error = ValueError("invented")
	error.refusal = "on_invoice"
	error.refused = ["TS-0001"]
	assert contract.refusal_of(error) == {"refusal": "on_invoice"}


REFUSING = ("exclude", "include", "map", "create_draft", "create_batch", "retry_batch")


def test_every_method_that_may_refuse_with_a_code_calls_its_operation_inside_the_one_helper():
	functions = whitelisted_functions()
	for name in REFUSING:
		wrapped = [
			node
			for node in ast.walk(functions[name])
			if isinstance(node, ast.With)
			and any(ast.unparse(item.context_expr) == "refusal_codes()" for item in node.items)
		]
		assert len(wrapped) == 1, name
		assert f"operations.{name}(" in ast.unparse(wrapped[0]), name
	for name in set(functions) - set(REFUSING):
		assert "refusal_codes()" not in ast.unparse(functions[name]), name


def test_a_selection_is_a_list_of_timesheets_bounded_below_a_change_so_it_fits_into_a_get_request():
	assert contract.MAX_SELECTION < contract.MAX_TIMESHEETS
	names = [f"TS-{number:05d}" for number in range(contract.MAX_SELECTION)]
	assert contract.read_selection(json.dumps(names)) == tuple(names)
	with pytest.raises(ContractError) as caught:
		contract.read_selection([*names, "TS-99999"])
	assert (caught.value.code, caught.value.field, caught.value.limit) == (
		Code.TOO_MANY,
		Field.TIMESHEETS,
		contract.MAX_SELECTION,
	)
	with pytest.raises(ContractError) as caught:
		contract.read_timesheets([f"TS-{number:05d}" for number in range(contract.MAX_TIMESHEETS + 1)])
	assert caught.value.limit == contract.MAX_TIMESHEETS
	assert refused(contract.read_selection, None) == (Code.MISSING, Field.TIMESHEETS)
	assert ContractError(Code.MISSING, Field.RULE).limit is None


def test_the_total_of_a_selection_rounds_each_entry_as_the_preview_does_and_adds_them_up():
	answer = contract.SelectionTotal.of([50 * 60, 7 * 60, 0], RoundingRule.FIFTEEN).as_json()
	assert answer == {
		"entries": 3,
		"recorded_seconds": 57 * 60,
		"billed_seconds": 75 * 60,
		"recorded_text": clock(57 * 60),
		"billed_text": clock(75 * 60),
	}
	assert tuple(answer) == answer_of("selection_total")
	empty = contract.SelectionTotal.of([], RoundingRule.NONE).as_json()
	assert (empty["entries"], empty["billed_seconds"], empty["billed_text"]) == (0, 0, clock(0))


# The contract after the cut: fetch, mapping and setup, and nothing else

KEPT_METHODS = ("fetch_now", "fetch_status", "map", "setup_status")


def test_the_contract_holds_the_fetch_the_mapping_and_the_setup_and_nothing_else():
	assert tuple(method.name for method in contract.METHODS) == KEPT_METHODS
	assert {method.name: method.verb for method in contract.METHODS} == {
		"fetch_now": "POST",
		"fetch_status": "GET",
		"map": "POST",
		"setup_status": "GET",
	}
	assert {method.realtime for method in contract.METHODS} - {None} == {contract.FETCH_EVENT}
	assert {field.value for field in Field} == {"kind", "kimai_id", "target"}
	assert {code.value for code in Code} == {
		"missing",
		"not_text",
		"blank",
		"too_long",
		"unknown_choice",
		"not_an_id",
	}


def test_the_setup_knows_only_what_the_import_needs():
	assert [problem.value for problem in contract.SetupProblem] == [
		"disabled",
		"address_missing",
		"token_missing",
		"start_date_missing",
		"company_missing",
	]
	answer = contract.SetupStatus(frozenset({contract.SetupProblem.COMPANY_MISSING}), True).as_json()
	assert (answer["enabled"], answer["complete"], answer["ready"]) == (True, False, False)
	disabled = contract.SetupStatus(frozenset({contract.SetupProblem.DISABLED}), False).as_json()
	assert (disabled["enabled"], disabled["complete"], disabled["ready"]) == (False, True, False)


def test_the_contract_imports_only_the_mapping_from_the_app():
	tree = ast.parse(Path(contract.__file__).read_text(encoding="utf-8"))
	imported = sorted(
		node.module
		for node in ast.walk(tree)
		if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("stempelwerk")
	)
	assert imported == ["stempelwerk.mapping.rules"]


def test_the_contract_defines_no_value_and_no_reader_beyond_its_four_methods():
	defined = {
		node.name
		for node in ast.parse(Path(contract.__file__).read_text(encoding="utf-8")).body
		if isinstance(node, ast.ClassDef | ast.FunctionDef) and not node.name.startswith("_")
	}
	assert defined == {
		"Field",
		"Code",
		"ContractError",
		"MappingRequest",
		"read_mapping",
		"Method",
		"refusal_of",
		"FetchQueued",
		"MapResult",
		"SetupProblem",
		"SetupStatus",
	}
