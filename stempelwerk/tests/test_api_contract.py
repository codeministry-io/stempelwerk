"""The strict reading of what the page sends, and the shape of every answer it gets back.

stempelwerk.api_contract has no Frappe import, so every rule is tested here without a bench. The last tests hold
the whitelisted functions of stempelwerk/api.py, read from their syntax tree, to the table of methods in the
contract, so the page tasks can trust the one file they read."""

import ast
import dataclasses
import datetime
import inspect
import json
from pathlib import Path

import pytest

from stempelwerk import api_contract as contract
from stempelwerk.api_contract import Code, ContractError, Field
from stempelwerk.kimai.fetch_result import Counters, Outcome
from stempelwerk.mapping.rules import MappingKind
from stempelwerk.sync import project_fields

API = Path(__file__).resolve().parents[1] / "api.py"

COMPANY = "Example Works Ltd"


def refused(call, *args) -> tuple[Code, Field]:
	with pytest.raises(ContractError) as caught:
		call(*args)
	return caught.value.code, caught.value.field


# The error


def test_a_contract_error_carries_a_stable_code_and_the_field_and_is_a_value_error():
	error = ContractError(Code.MISSING, Field.TARGET)
	assert isinstance(error, ValueError)
	assert (error.code, error.field) == (Code.MISSING, Field.TARGET)
	assert str(error) == "target: missing"


# The mapping


def test_a_mapping_is_read_into_a_frozen_request():
	request = contract.read_mapping(f" {COMPANY} ", "Project", "42", " PROJ-0007 ")
	assert request == contract.MappingRequest(COMPANY, MappingKind.PROJECT, 42, "PROJ-0007")
	assert contract.read_mapping(COMPANY, "User", 7, "HR-EMP-00001").kimai_id == 7
	with pytest.raises(AttributeError):
		request.target = "PROJ-0008"


def test_a_mapping_refuses_an_unknown_kind_a_bad_id_and_a_missing_target():
	assert refused(contract.read_mapping, COMPANY, "Team", "1", "X") == (Code.UNKNOWN_CHOICE, Field.KIND)
	assert refused(contract.read_mapping, COMPANY, None, "1", "X") == (Code.MISSING, Field.KIND)
	for kimai_id in ("012", "0", "-1", "1.5", True, 1.0):
		assert refused(contract.read_mapping, COMPANY, "Customer", kimai_id, "X") == (
			Code.NOT_AN_ID,
			Field.KIMAI_ID,
		)
	assert refused(contract.read_mapping, COMPANY, "Customer", None, "X") == (Code.MISSING, Field.KIMAI_ID)
	assert refused(contract.read_mapping, COMPANY, "Customer", "", "X") == (Code.MISSING, Field.KIMAI_ID)
	assert refused(contract.read_mapping, COMPANY, "Customer", "3", "") == (Code.MISSING, Field.TARGET)


@pytest.mark.parametrize(
	("value", "code"),
	[
		(None, Code.MISSING),
		("", Code.MISSING),
		("  ", Code.BLANK),
		(7, Code.NOT_TEXT),
		(["Example Works Ltd"], Code.NOT_TEXT),
		("x" * (contract.MAX_NAME + 1), Code.TOO_LONG),
	],
)
def test_a_company_is_a_name_and_is_never_guessed(value, code):
	assert refused(contract.read_company, value) == (code, Field.COMPANY)
	assert refused(contract.read_mapping, value, "Project", 42, "PROJ-0007") == (code, Field.COMPANY)
	assert refused(contract.read_release, "Customer", ["C-1"], value) == (code, Field.COMPANY)
	if code is Code.MISSING:
		# Where the company only narrows an answer, leaving it out means every one the user may see.
		assert contract.read_optional_company(value) is None
	else:
		assert refused(contract.read_optional_company, value) == (code, Field.COMPANY)
		assert refused(contract.read_overview, "2026-12", None, value) == (code, Field.COMPANY)
	assert contract.read_company(f" {COMPANY} ") == contract.read_optional_company(COMPANY) == COMPANY


# The records of a release


def test_the_records_of_a_release_are_a_list_or_its_json_text_and_count_once():
	request = contract.read_release("Customer", '["C-2", " C-1 ", "C-2"]', COMPANY)
	assert request == contract.ReleaseRequest("Customer", ("C-2", "C-1"), COMPANY)
	assert contract.read_records("Activity Type", ["Concept"]) == ("Activity Type", ("Concept",))
	most = [f"P-{number}" for number in range(contract.MAX_RECORDS)]
	assert len(contract.read_records("Project", most)[1]) == contract.MAX_RECORDS == 2500


@pytest.mark.parametrize(
	("record_type", "records", "code", "field"),
	[
		(None, ["C-1"], Code.MISSING, Field.RECORD_TYPE),
		("Supplier", ["C-1"], Code.UNKNOWN_CHOICE, Field.RECORD_TYPE),
		("Customer", None, Code.MISSING, Field.RECORDS),
		("Customer", "", Code.MISSING, Field.RECORDS),
		("Customer", [], Code.MISSING, Field.RECORDS),
		("Customer", "[]", Code.MISSING, Field.RECORDS),
		("Customer", "C-1", Code.NOT_A_LIST, Field.RECORDS),
		("Customer", '{"C-1": 1}', Code.NOT_A_LIST, Field.RECORDS),
		("Customer", ("C-1",), Code.NOT_A_LIST, Field.RECORDS),
		("Customer", ["C-1", 7], Code.NOT_TEXT, Field.RECORDS),
		("Customer", ["C-1", " "], Code.BLANK, Field.RECORDS),
		("Customer", ["C-1"] * 2501, Code.TOO_MANY, Field.RECORDS),
	],
)
def test_records_that_are_no_list_of_names_are_refused(record_type, records, code, field):
	assert refused(contract.read_records, record_type, records) == (code, field)


def test_the_answers_about_releases_say_what_became_of_each_record():
	state = contract.ReleaseState
	answer = contract.ReleaseResult(
		contract.ReleaseRequest("Project", ("P-1", "P-2", "P-3"), COMPANY),
		{"P-1": state.RELEASED, "P-2": state.OTHER_COMPANY, "P-3": "released"},
		("C-1",),
	).as_json()
	assert answer == {
		"record_type": "Project",
		"company": COMPANY,
		"counts": {"released": 2, "other_company": 1},
		"records": [
			{"record": "P-1", "state": "released"},
			{"record": "P-2", "state": "other_company"},
			{"record": "P-3", "state": "released"},
		],
		"waiting_for": ["C-1"],
	}
	assert tuple(answer) == answer_of("release") == answer_of("withdraw")
	held = contract.Releases(
		"Project",
		(contract.ReleaseConnection(COMPANY, 1, 2),),
		(contract.ReleaseRecord("P-1", COMPANY, (COMPANY,), "C-1", ("Other Ltd",)),),
	).as_json()
	assert held == {
		"record_type": "Project",
		"connections": [{"company": COMPANY, "sync": True, "hides": 2}],
		"records": [
			{
				"record": "P-1",
				"company": COMPANY,
				"released": [COMPANY],
				"waiting_for": "C-1",
				"unavailable": ["Other Ltd"],
			}
		],
	}
	assert tuple(held) == answer_of("releases")
	assert tuple(held["connections"][0]) == contract.RELEASE_CONNECTION_KEYS
	assert tuple(held["records"][0]) == contract.RELEASE_RECORD_KEYS


def test_the_target_of_a_mapping_is_a_bounded_non_blank_name_without_surrounding_space():
	def target(value) -> str:
		return contract.read_mapping(COMPANY, "Customer", 3, value).target

	assert target("  Example Customer Ltd ") == "Example Customer Ltd"
	assert refused(target, None) == (Code.MISSING, Field.TARGET)
	assert refused(target, "   ") == (Code.BLANK, Field.TARGET)
	assert refused(target, ["Example"]) == (Code.NOT_TEXT, Field.TARGET)
	assert target("x" * contract.MAX_NAME) == "x" * contract.MAX_NAME
	assert refused(target, "x" * (contract.MAX_NAME + 1)) == (Code.TOO_LONG, Field.TARGET)
	assert refused(contract.read_mapping, COMPANY, 7, 3, "X") == (Code.NOT_TEXT, Field.KIND)


# The answers


def test_the_small_answers_turn_into_plain_values_with_their_documented_keys():
	queued = contract.FetchQueued(COMPANY, queued=True, job="stempelwerk-fetch")
	assert queued.as_json() == {"company": COMPANY, "queued": True, "job": "stempelwerk-fetch"}
	assert contract.MapResult("Project-42", 3).as_json() == {
		"mapping": "Project-42",
		"mapped": 3,
		"unmapped": 0,
		"not_saved": 0,
		"affected": [],
		"affected_total": 0,
		"affected_more": False,
	}


def test_the_answer_of_map_names_each_affected_timesheet_with_its_new_state():
	mapped = contract.Affected("TS-2026-00001", "mapped", (), None)
	waiting = contract.Affected(
		"TS-2026-00002", contract.EntryState.UNMAPPED, ("User", MappingKind.ACTIVITY), None
	)
	submitted = contract.Affected("TS-2026-00003", "mapped", (), contract.StaleReason.CHANGED)
	assert tuple(mapped.as_json()) == contract.AFFECTED_KEYS
	assert mapped.as_json() == {"timesheet": "TS-2026-00001", "state": "mapped", "missing": [], "stale": None}
	# The missing kinds come in the order of MappingKind, as those of an entry do.
	assert waiting.as_json()["missing"] == ["Activity", "User"]
	assert submitted.as_json()["stale"] == "changed"
	with pytest.raises(ValueError):
		contract.Affected("TS-2026-00004", "open", (), None).as_json()
	with pytest.raises(ValueError):
		contract.Affected("TS-2026-00004", "mapped", ("Team",), None).as_json()
	with pytest.raises(ValueError):
		contract.Affected("TS-2026-00004", "mapped", (), "lost").as_json()

	answer = contract.MapResult(
		"Project-42", 1, unmapped=1, not_saved=1, affected=(mapped, waiting, submitted)
	).as_json()
	assert answer == {
		"mapping": "Project-42",
		"mapped": 1,
		"unmapped": 1,
		"not_saved": 1,
		"affected": [mapped.as_json(), waiting.as_json(), submitted.as_json()],
		"affected_total": 3,
		"affected_more": False,
	}


def test_the_affected_timesheets_of_map_are_cut_at_the_bound_and_the_answer_says_so():
	assert contract.MAX_AFFECTED == 500
	rows = tuple(contract.Affected(f"TS-{number:05}", "mapped", (), None) for number in range(501))
	whole = contract.MapResult("Project-42", 500, affected=rows[:500]).as_json()
	assert (len(whole["affected"]), whole["affected_total"], whole["affected_more"]) == (500, 500, False)
	cut = contract.MapResult("Project-42", 501, affected=rows).as_json()
	assert (len(cut["affected"]), cut["affected_total"], cut["affected_more"]) == (500, 501, True)
	# The first ones, in the order given.
	assert cut["affected"][0]["timesheet"] == "TS-00000"
	assert cut["affected"][-1]["timesheet"] == "TS-00499"


LAST_RUN = {
	"name": "invented-run",
	"started": "2026-12-01 08:00:00",
	"finished": "2026-12-01 08:00:04",
	"status": "partial",
	"counts": {"created": 2, "marked": 1, "export_pending": 1},
	"error": None,
}


def test_the_fetch_status_says_what_the_last_run_did_and_whether_a_fetch_is_under_way():
	status = contract.FetchStatus(
		COMPANY, True, last_run=LAST_RUN, running=False, queued=True, export_mark=True
	).as_json()
	assert status == {
		"company": COMPANY,
		"enabled": True,
		"last_run": LAST_RUN,
		"running": False,
		"queued": True,
		"export_mark": True,
	}
	assert tuple(status["last_run"]) == contract.LAST_RUN_KEYS
	# Before the first run there is no last one, and the rest is answered all the same.
	assert contract.FetchStatus(
		COMPANY, True, None, running=True, queued=False, export_mark=False
	).as_json() == {
		"company": COMPANY,
		"enabled": True,
		"last_run": None,
		"running": True,
		"queued": False,
		"export_mark": False,
	}
	# A last run is written with its keys in the order of the contract, and one that lacks a key is no answer.
	shuffled = dict(reversed(LAST_RUN.items()))
	assert (
		tuple(contract.FetchStatus(COMPANY, True, shuffled, False, False, True).as_json()["last_run"])
		== contract.LAST_RUN_KEYS
	)
	with pytest.raises(KeyError):
		contract.FetchStatus(COMPANY, True, {"name": "invented-run"}, False, False, True).as_json()


def test_the_fetch_status_for_a_user_who_may_not_read_the_fetch_log_keeps_what_the_line_draws():
	failed = {
		**LAST_RUN,
		"status": "failed",
		"counts": dict.fromkeys(contract.COUNT_KEYS, 3),
		"error": {"code": "unreachable", "message": "Invented: Kimai could not be reached."},
	}
	status = contract.FetchStatus(
		COMPANY, True, last_run=failed, running=False, queued=True, export_mark=True
	)

	reduced = status.without_log().as_json()

	# The code of the error stays, its sentence goes: it is a field of a DocType the user may not read.
	assert reduced["last_run"]["error"] == {"code": "unreachable", "message": None}
	assert tuple(reduced["last_run"]["error"]) == contract.ERROR_KEYS
	# Of the counters only those the line of the page draws.
	assert reduced["last_run"]["counts"] == dict.fromkeys(contract.LINE_COUNT_KEYS, 3)
	assert tuple(reduced["last_run"]["counts"]) == contract.LINE_COUNT_KEYS
	assert tuple(reduced["last_run"]) == contract.LAST_RUN_KEYS
	for key in ("name", "started", "finished", "status"):
		assert reduced["last_run"][key] == failed[key]
	assert (reduced["running"], reduced["queued"], reduced["export_mark"]) == (False, True, True)
	# The full answer is left as it was.
	assert status.as_json()["last_run"] == failed


def test_the_reduced_fetch_status_of_a_run_without_an_error_or_before_the_first_run_has_none_either():
	fine = contract.FetchStatus(
		COMPANY, True, last_run=LAST_RUN, running=True, queued=False, export_mark=False
	).without_log()
	assert fine.as_json()["last_run"]["error"] is None
	# A counter the run did not name is not made up.
	assert fine.as_json()["last_run"]["counts"] == {"export_pending": 1}
	never = contract.FetchStatus(
		COMPANY, True, None, running=True, queued=False, export_mark=False
	).without_log()
	assert never.as_json() == {
		"company": COMPANY,
		"enabled": True,
		"last_run": None,
		"running": True,
		"queued": False,
		"export_mark": False,
	}


def test_the_counters_of_the_line_are_counters_of_a_run():
	assert contract.LINE_COUNT_KEYS == (
		"read",
		"refused",
		"not_saved",
		"unmapped",
		"export_pending",
		"own_only",
	)
	assert set(contract.LINE_COUNT_KEYS) < set(contract.COUNT_KEYS)
	assert contract.describe()["keys"]["line_counts"] == list(contract.LINE_COUNT_KEYS)
	assert contract.describe()["keys"]["error"] == ["code", "message"]


def test_the_counters_of_a_run_and_those_of_the_export_mark_are_named_by_the_contract():
	assert contract.COUNT_KEYS == (
		"read",
		"created",
		"updated",
		"unchanged",
		"removed",
		"skipped_running",
		"refused",
		"not_saved",
		"unmapped",
		"marked",
		"export_caught_up",
		"export_pending",
		"export_changed",
		"users",
		"own_only",
		"undistributed",
	)
	# The entries left unmarked because they changed in Kimai are bookkeeping of the log record: the page draws
	# nothing from that counter, so it is neither a counter of its line nor one it hides with the mark.
	assert "export_changed" not in contract.LINE_COUNT_KEYS + contract.MARK_COUNT_KEYS
	assert contract.MARK_COUNT_KEYS == ("marked", "export_caught_up", "export_pending")
	assert set(contract.MARK_COUNT_KEYS) < set(contract.COUNT_KEYS)
	assert contract.RUN_STATES == ("success", "partial", "failed")
	# The contract writes both out, as it imports nothing of the fetch; they are the counters and the outcomes of
	# a fetch result, in its order.
	assert tuple(counter.name for counter in dataclasses.fields(Counters)) == contract.COUNT_KEYS
	assert tuple(outcome.value for outcome in Outcome) == contract.RUN_STATES


def test_every_answer_key_list_matches_the_value_that_builds_it():
	answers = {method.name: method.answer for method in contract.METHODS}
	# One entry per connection, also when a call names one company or the site has a single connection.
	assert answers["fetch_status"] == answers["fetch_now"] == ("connections",)
	status = contract.FetchStatus(COMPANY, True, None, False, False, True)
	assert tuple(status.as_json()) == contract.FETCH_STATUS_KEYS
	assert tuple(contract.FetchQueued(COMPANY, True, None).as_json()) == contract.FETCH_QUEUED_KEYS
	assert answers["map"] == tuple(contract.MapResult("M", 0).as_json())
	assert answers["sync_plan"] == tuple(contract.SyncPlan("p", ()).as_json())
	assert answers["sync_confirm"] == tuple(contract.SyncConfirmed("done").as_json())
	assert answers["sync_now"] == tuple(contract.SyncQueued(True, None).as_json())
	assert tuple(contract.SyncKind("Customer", True).as_json()) == contract.SYNC_KIND_KEYS
	assert tuple(contract.SyncRow().as_json()) == contract.SYNC_ROW_KEYS
	assert tuple(contract.SyncFailure("Customer", "R", "c", "t").as_json()) == contract.SYNC_FAILURE_KEYS


# The table of methods against api.py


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


def answer_of(name: str) -> tuple[str, ...]:
	return next(method.answer for method in contract.METHODS if method.name == name)


# The code of a refusal in the error response


def test_the_refusal_of_an_error_is_what_the_page_reads_from_the_error_response():
	error = ValueError("invented")
	assert contract.refusal_of(error) == {}
	error.refusal = "no_rate"
	assert contract.refusal_of(error) == {"refusal": "no_rate"}
	error.refused = {}
	assert contract.refusal_of(error) == {"refusal": "no_rate"}
	error.refused = {"TS-0001": "submitted", "TS-0002": "cancelled"}
	assert contract.refusal_of(error) == {
		"refusal": "no_rate",
		"refused": {"TS-0001": "submitted", "TS-0002": "cancelled"},
	}
	assert tuple(contract.refusal_of(error)) == contract.REFUSAL_KEYS


@pytest.mark.parametrize("code", [None, "", 7, ("no_rate",)])
def test_an_error_without_a_code_of_text_delivers_no_refusal(code):
	error = ValueError("invented")
	error.refusal = code
	error.refused = {"TS-0001": "submitted"}
	assert contract.refusal_of(error) == {}


def test_refused_timesheets_that_are_no_mapping_are_not_delivered():
	error = ValueError("invented")
	error.refusal = "submitted"
	error.refused = ["TS-0001"]
	assert contract.refusal_of(error) == {"refusal": "submitted"}


def test_a_refused_field_delivers_the_refusal_named_after_it():
	error = ContractError(Code.NOT_A_PERIOD, Field.PERIOD)
	assert error.refusal == "bad_period"
	assert contract.refusal_of(error) == {"refusal": "bad_period"}
	# Every field has its refusal, and the one refusal beside them is the missing role or right.
	assert [refusal.value for refusal in contract.Refusal] == [
		"bad_kind",
		"bad_kimai_id",
		"bad_company",
		"bad_target",
		"bad_period",
		"bad_customer",
		"bad_state",
		"bad_page",
		"bad_plan",
		"bad_record_type",
		"bad_records",
		"bad_group",
		"not_permitted",
	]
	for field in Field:
		assert ContractError(Code.MISSING, field).refusal == f"bad_{field.value}"


REFUSING = ("map", "overview", "entries")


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


# The six methods of the page, the three of the master data sync, the three of the release, the three of the project
# fields, and nothing else

PAGE_METHODS = ("fetch_now", "fetch_status", "overview", "entries", "map", "setup_status")
SYNC_METHODS = ("sync_plan", "sync_confirm", "sync_now")
RELEASE_METHODS = ("release", "withdraw", "releases")
PROJECT_FIELDS_METHODS = ("project_fields_plan", "project_fields_on", "project_fields_off")


def test_the_contract_holds_the_fetch_the_overview_the_mapping_and_the_setup_and_nothing_else():
	assert (
		tuple(method.name for method in contract.METHODS)
		== PAGE_METHODS + SYNC_METHODS + RELEASE_METHODS + PROJECT_FIELDS_METHODS
	)
	assert contract.SYNC_METHODS == SYNC_METHODS
	assert {method.name: method.verb for method in contract.METHODS} == {
		"fetch_now": "POST",
		"fetch_status": "GET",
		"overview": "GET",
		"entries": "GET",
		"map": "POST",
		"setup_status": "GET",
		"sync_plan": "POST",
		"sync_confirm": "POST",
		"sync_now": "POST",
		"release": "POST",
		"withdraw": "POST",
		"releases": "POST",
		"project_fields_plan": "POST",
		"project_fields_on": "POST",
		"project_fields_off": "POST",
	}
	assert {method.name: method.arguments for method in contract.METHODS} == {
		"fetch_now": ("company",),
		"fetch_status": ("company",),
		"overview": ("period", "customer", "company"),
		"entries": ("period", "customer", "state", "page", "company"),
		"map": ("company", "kind", "kimai_id", "target"),
		"setup_status": ("company",),
		"sync_plan": ("company",),
		"sync_confirm": ("company", "plan"),
		"sync_now": ("company",),
		"release": ("record_type", "records", "company"),
		"withdraw": ("record_type", "records", "company"),
		"releases": ("record_type", "records"),
		"project_fields_plan": ("company", "group"),
		"project_fields_on": ("company", "group", "plan"),
		"project_fields_off": ("company", "group"),
	}
	assert {method.realtime for method in contract.METHODS} - {None} == {contract.FETCH_EVENT}
	assert all(set(method.arguments) <= {field.value for field in Field} for method in contract.METHODS)
	assert all(inspect.cleandoc(method.doc) for method in contract.METHODS)
	assert [field.value for field in Field] == [
		"kind",
		"kimai_id",
		"company",
		"target",
		"period",
		"customer",
		"state",
		"page",
		"plan",
		"record_type",
		"records",
		"group",
	]
	assert {code.value for code in Code} == {
		"missing",
		"not_text",
		"blank",
		"too_long",
		"unknown_choice",
		"not_an_id",
		"not_a_period",
		"period_reversed",
		"period_too_long",
		"not_a_page",
		"not_a_plan",
		"not_a_list",
		"too_many",
	}


def test_the_page_is_open_to_the_accounting_and_the_project_roles_and_api_takes_them_from_the_contract():
	assert contract.PAGE_ROLES == ("Accounts Manager", "Accounts User", "Projects Manager", "Projects User")
	assigned = [
		ast.unparse(node.value)
		for node in ast.parse(API.read_text(encoding="utf-8")).body
		if isinstance(node, ast.Assign) and [ast.unparse(target) for target in node.targets] == ["PAGE_ROLES"]
	]
	assert assigned == ["api_contract.PAGE_ROLES"]


def test_the_setup_knows_only_what_the_import_needs():
	assert [problem.value for problem in contract.SetupProblem] == [
		"disabled",
		"address_missing",
		"token_missing",
		"start_date_missing",
	]
	ready = contract.SetupStatus(COMPANY, frozenset(), can_open_settings=False)
	assert ready.as_json() == {
		"company": COMPANY,
		"enabled": True,
		"complete": True,
		"ready": True,
		"problems": [],
		"can_open_settings": False,
	}
	assert tuple(ready.as_json()) == contract.SETUP_KEYS
	assert answer_of("setup_status") == ("connections", "can_create")
	# The problems are named in the order of the codes, whatever order they were found in.
	found = frozenset(
		{contract.SetupProblem.START_DATE_MISSING, "token_missing", contract.SetupProblem.DISABLED}
	)
	assert contract.SetupStatus(COMPANY, found, can_open_settings=True).as_json() == {
		"company": COMPANY,
		"enabled": False,
		"complete": False,
		"ready": False,
		"problems": ["disabled", "token_missing", "start_date_missing"],
		"can_open_settings": True,
	}
	answer = contract.SetupStatus(
		COMPANY, frozenset({contract.SetupProblem.START_DATE_MISSING}), True
	).as_json()
	assert (answer["enabled"], answer["complete"], answer["ready"]) == (True, False, False)
	disabled = contract.SetupStatus(COMPANY, frozenset({contract.SetupProblem.DISABLED}), False).as_json()
	assert (disabled["enabled"], disabled["complete"], disabled["ready"]) == (False, True, False)


def test_the_contract_imports_only_the_mapping_from_the_app():
	tree = ast.parse(Path(contract.__file__).read_text(encoding="utf-8"))
	imported = sorted(
		node.module
		for node in ast.walk(tree)
		if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("stempelwerk")
	)
	assert imported == ["stempelwerk.mapping.rules"]


def test_the_contract_defines_no_value_and_no_reader_beyond_its_methods():
	defined = {
		node.name
		for node in ast.parse(Path(contract.__file__).read_text(encoding="utf-8")).body
		if isinstance(node, ast.ClassDef | ast.FunctionDef) and not node.name.startswith("_")
	}
	assert defined == {
		"Field",
		"Code",
		"ContractError",
		"Refusal",
		"MappingRequest",
		"read_mapping",
		"StateFilter",
		"Period",
		"OverviewRequest",
		"EntriesRequest",
		"read_period",
		"read_overview",
		"read_entries",
		"Method",
		"refusal_of",
		"FetchQueued",
		"FetchStatus",
		"Affected",
		"MapResult",
		"SetupProblem",
		"SetupStatus",
		"EntryState",
		"StaleReason",
		"Mark",
		"Total",
		"Totals",
		"CustomerTotal",
		"Overview",
		"KimaiValue",
		"Part",
		"Entry",
		"Day",
		"EntriesPage",
		"read_plan",
		"SyncRow",
		"SyncKind",
		"SyncPlan",
		"SyncFailure",
		"SyncConfirmed",
		"SyncQueued",
		"read_company",
		"read_optional_company",
		"ReleaseRequest",
		"read_records",
		"read_release",
		"ReleaseState",
		"ReleaseResult",
		"ReleaseConnection",
		"ReleaseRecord",
		"Releases",
		"read_group",
		"ProjectFieldChange",
		"ProjectFieldBlocked",
		"ProjectFieldsPlan",
		"ProjectFieldsOn",
		"ProjectFieldsOff",
		"describe",
	}


# The period

DECEMBER = contract.Period("2026-12", datetime.date(2026, 12, 1), datetime.date(2026, 12, 31))


def test_a_period_is_a_calendar_month_or_two_days_with_both_included():
	assert contract.read_period("2026-12") == DECEMBER
	assert contract.read_period(" 2028-02 ") == contract.Period(
		"2028-02", datetime.date(2028, 2, 1), datetime.date(2028, 2, 29)
	)
	assert contract.read_period("2026-11-16..2026-12-15") == contract.Period(
		"2026-11-16..2026-12-15", datetime.date(2026, 11, 16), datetime.date(2026, 12, 15)
	)
	one_day = contract.read_period("2026-12-02..2026-12-02")
	assert (one_day.first, one_day.last) == (datetime.date(2026, 12, 2), datetime.date(2026, 12, 2))
	assert DECEMBER.as_json() == {"value": "2026-12", "first": "2026-12-01", "last": "2026-12-31"}
	assert tuple(DECEMBER.as_json()) == contract.PERIOD_KEYS
	with pytest.raises(AttributeError):
		DECEMBER.value = "2027-01"


@pytest.mark.parametrize(
	"value",
	[
		"2026-13",
		"2026-00",
		"2026-1",
		"0999-12",
		"26-12",
		"2026-12-01",
		"2026-12-01..",
		"2026-12-01/2026-12-31",
		"2026-12-01..2026-12-32",
		"2026-02-30..2026-03-01",
		"20261201..20261231",
		"2026-12-01 .. 2026-12-31",
		"2026-W49",
		"December 2026",
		"\u0662\u0660\u0662\u0666-\u0661\u0662",
	],
)
def test_a_period_in_any_other_form_is_refused(value):
	assert refused(contract.read_period, value) == (Code.NOT_A_PERIOD, Field.PERIOD)


def test_a_period_is_required_is_text_runs_forward_and_covers_at_most_a_year():
	assert refused(contract.read_period, None) == (Code.MISSING, Field.PERIOD)
	assert refused(contract.read_period, "") == (Code.MISSING, Field.PERIOD)
	assert refused(contract.read_period, "  ") == (Code.BLANK, Field.PERIOD)
	assert refused(contract.read_period, 202612) == (Code.NOT_TEXT, Field.PERIOD)
	assert refused(contract.read_period, "2026-12-02..2026-12-01") == (Code.PERIOD_REVERSED, Field.PERIOD)
	assert contract.MAX_PERIOD_DAYS == 366
	# 2028 is a leap year: all of it is 366 days and is taken, one day more is refused.
	assert contract.read_period("2028-01-01..2028-12-31").last == datetime.date(2028, 12, 31)
	assert refused(contract.read_period, "2028-01-01..2029-01-01") == (Code.PERIOD_TOO_LONG, Field.PERIOD)


# The requests of the overview


def test_the_overview_is_asked_for_a_period_and_at_most_one_customer():
	assert contract.read_overview("2026-12") == contract.OverviewRequest(DECEMBER, None)
	assert contract.read_overview("2026-12", "") == contract.OverviewRequest(DECEMBER, None)
	assert contract.read_overview("2026-12", " Example Customer Ltd ").customer == "Example Customer Ltd"
	assert contract.read_overview("2026-12", None, COMPANY).company == COMPANY
	assert contract.read_entries("2026-12", company=COMPANY).company == COMPANY
	assert refused(contract.read_overview, None) == (Code.MISSING, Field.PERIOD)
	assert refused(contract.read_overview, "2026-12", 7) == (Code.NOT_TEXT, Field.CUSTOMER)
	assert refused(contract.read_overview, "2026-12", "  ") == (Code.BLANK, Field.CUSTOMER)
	assert refused(contract.read_overview, "2026-12", "x" * (contract.MAX_NAME + 1)) == (
		Code.TOO_LONG,
		Field.CUSTOMER,
	)


def test_the_entries_without_a_customer_are_asked_for_by_a_value_no_customer_can_be_named():
	# Frappe refuses a document name with < or > (frappe/model/naming.py, validate_name, at v16.62.0).
	assert contract.NO_CUSTOMER == "<none>"
	request = contract.read_overview("2026-12", "<none>")
	assert request.customer == contract.NO_CUSTOMER
	assert contract.read_entries("2026-12", "<none>").customer == contract.NO_CUSTOMER


def test_the_entries_are_asked_for_a_period_a_customer_a_state_and_a_page():
	assert contract.read_entries("2026-12") == contract.EntriesRequest(
		DECEMBER, None, contract.StateFilter.ALL, 1
	)
	request = contract.read_entries("2026-12", "Example Customer Ltd", "unmapped", "3")
	assert request == contract.EntriesRequest(
		DECEMBER, "Example Customer Ltd", contract.StateFilter.UNMAPPED, 3
	)
	assert contract.read_entries("2026-12", None, "", "").state is contract.StateFilter.ALL
	assert contract.read_entries("2026-12", None, None, 2).page == 2
	assert contract.read_entries("2026-12", page=contract.MAX_PAGE).page == contract.MAX_PAGE == 10_000
	assert [state.value for state in contract.StateFilter] == [
		"all",
		"mapped",
		"unmapped",
		"mark_set",
		"mark_pending",
		"stale",
	]
	# Each state of the filter is counted by the totals under the same key.
	assert {state.value for state in contract.StateFilter} == set(contract.TOTALS_KEYS)
	for state in contract.StateFilter:
		assert contract.read_entries("2026-12", None, state.value).state is state
	with pytest.raises(AttributeError):
		request.page = 4


def test_the_entries_refuse_an_unknown_state_and_anything_that_is_no_page():
	def state(value):
		return contract.read_entries("2026-12", None, value)

	def page(value):
		return contract.read_entries("2026-12", None, None, value)

	assert refused(contract.read_entries, None) == (Code.MISSING, Field.PERIOD)
	assert refused(contract.read_entries, "2026-12", ["A"]) == (Code.NOT_TEXT, Field.CUSTOMER)
	for value in ("outdated", "Stale", "Mapped", "ready", "open", "mapped,unmapped"):
		assert refused(state, value) == (Code.UNKNOWN_CHOICE, Field.STATE)
	assert refused(state, 1) == (Code.NOT_TEXT, Field.STATE)
	for value in ("0", "01", "-1", "1.5", "one", " 2", "\u0661", 0, -1, 1.0, True, [1], "10001", 10_001):
		assert refused(page, value) == (Code.NOT_A_PAGE, Field.PAGE)


# The answer of the overview


def totals(**changed) -> contract.Totals:
	values = {
		"all": contract.Total(48, 41.5),
		"mapped": contract.Total(45, 39.25),
		"unmapped": contract.Total(3, 2.25),
		"stale": contract.Total(1, 0.5),
		"mark_set": contract.Total(46, 40.0),
		"mark_pending": contract.Total(2, 1.5),
	}
	return contract.Totals(**{**values, **changed})


def test_the_overview_answers_the_totals_per_state_the_missing_kinds_and_the_customers_of_the_period():
	answer = contract.Overview(
		request=contract.OverviewRequest(DECEMBER, "Example Customer Ltd", COMPANY),
		export_mark=True,
		totals=totals(),
		missing={MappingKind.PROJECT: 2, MappingKind.USER: 1},
		customers=(
			contract.CustomerTotal("CUST-0001", "Example Customer Ltd", contract.Total(42, 37.5), unmapped=3),
			contract.CustomerTotal("CUST-0002", "Invented Works", contract.Total(4, 2.5), unmapped=0),
		),
		without_customer=contract.Total(2, 1.5),
	).as_json()
	assert answer == {
		"period": {"value": "2026-12", "first": "2026-12-01", "last": "2026-12-31"},
		"customer": "Example Customer Ltd",
		"company": COMPANY,
		"export_mark": True,
		"totals": {
			"all": {"entries": 48, "hours": 41.5},
			"mapped": {"entries": 45, "hours": 39.25},
			"unmapped": {"entries": 3, "hours": 2.25},
			"stale": {"entries": 1, "hours": 0.5},
			"mark_set": {"entries": 46, "hours": 40.0},
			"mark_pending": {"entries": 2, "hours": 1.5},
		},
		"missing": {"Customer": 0, "Project": 2, "Activity": 0, "User": 1},
		"customers": [
			{
				"customer": "CUST-0001",
				"label": "Example Customer Ltd",
				"entries": 42,
				"hours": 37.5,
				"unmapped": 3,
			},
			{"customer": "CUST-0002", "label": "Invented Works", "entries": 4, "hours": 2.5, "unmapped": 0},
		],
		"without_customer": {"entries": 2, "hours": 1.5},
	}
	assert tuple(answer) == answer_of("overview")
	assert tuple(answer["totals"]) == contract.TOTALS_KEYS
	# Every state filter has its total, so each tile of the page is also the filter of the same name.
	assert {state.value for state in contract.StateFilter} <= set(contract.TOTALS_KEYS)
	assert tuple(answer["totals"]["all"]) == contract.TOTAL_KEYS
	assert tuple(answer["missing"]) == tuple(kind.value for kind in MappingKind)
	assert tuple(answer["customers"][0]) == contract.CUSTOMER_KEYS
	json.dumps(answer)


def test_the_overview_says_whether_the_export_mark_is_on_and_keeps_its_shape_when_it_is_off():
	empty = contract.Total(0, 0.0)
	answer = contract.Overview(
		request=contract.OverviewRequest(DECEMBER, None),
		export_mark=0,
		totals=totals(mark_set=empty, mark_pending=empty),
		missing={},
		customers=(),
		without_customer=empty,
	).as_json()
	assert answer["export_mark"] is False
	assert answer["customer"] is None
	assert tuple(answer["totals"]) == contract.TOTALS_KEYS
	assert answer["missing"] == {"Customer": 0, "Project": 0, "Activity": 0, "User": 0}
	assert answer["customers"] == []


def test_a_total_is_a_whole_number_of_entries_and_their_hours_as_a_number():
	assert contract.Total(3, 2).as_json() == {"entries": 3, "hours": 2.0}
	assert isinstance(contract.Total(3, 2).as_json()["hours"], float)


# The answer of the entries


def part(value, label, kimai_id, kimai_name) -> contract.Part:
	return contract.Part(value, label, contract.KimaiValue(kimai_id, kimai_name))


MAPPED_ENTRY = contract.Entry(
	timesheet="TS-2026-00042",
	kimai_id=4711,
	date=datetime.date(2026, 12, 1),
	company=COMPANY,
	hours=1.25,
	description="Invented work",
	customer=part("CUST-0001", "Example Customer Ltd", 5, "Example Customer"),
	project=part("PROJ-0007", "Relaunch", 12, "Website Relaunch"),
	activity=part("Concept", "Concept", 3, "Concept"),
	user=part("HR-EMP-00001", "Invented Person", 9, "invented.person"),
	state=contract.EntryState.MAPPED,
	missing=(),
	stale=None,
	mark=contract.Mark.SET,
	marked_at=datetime.datetime(2026, 12, 1, 18, 30, 5, 123456),
)

UNMAPPED_ENTRY = contract.Entry(
	timesheet="TS-2026-00043",
	kimai_id=4712,
	date=datetime.date(2026, 12, 1),
	company=COMPANY,
	hours=0.5,
	description="",
	customer=part("CUST-0001", "Example Customer Ltd", 5, "Example Customer"),
	project=part(None, None, 13, "Invented Project"),
	activity=part("Concept", "Concept", 3, "Concept"),
	user=contract.Part(None, None, None),
	state="unmapped",
	missing=("Project", MappingKind.USER),
	stale="changed",
	mark="pending",
	marked_at=None,
)


def test_an_entry_answers_what_a_row_of_the_page_shows():
	assert MAPPED_ENTRY.as_json() == {
		"timesheet": "TS-2026-00042",
		"kimai_id": 4711,
		"date": "2026-12-01",
		"company": COMPANY,
		"hours": 1.25,
		"description": "Invented work",
		"customer": {
			"value": "CUST-0001",
			"label": "Example Customer Ltd",
			"kimai": {"id": 5, "name": "Example Customer"},
		},
		"project": {
			"value": "PROJ-0007",
			"label": "Relaunch",
			"kimai": {"id": 12, "name": "Website Relaunch"},
		},
		"activity": {"value": "Concept", "label": "Concept", "kimai": {"id": 3, "name": "Concept"}},
		"user": {
			"value": "HR-EMP-00001",
			"label": "Invented Person",
			"kimai": {"id": 9, "name": "invented.person"},
		},
		"state": "mapped",
		"missing": [],
		"stale": None,
		"mark": "set",
		"marked_at": "2026-12-01 18:30:05",
	}
	answer = MAPPED_ENTRY.as_json()
	assert tuple(answer) == contract.ENTRY_KEYS
	assert tuple(answer["project"]) == contract.PART_KEYS
	assert tuple(answer["project"]["kimai"]) == contract.KIMAI_KEYS
	# The part of an entry is found under the kind of its mapping in lower case.
	assert [kind.value.lower() for kind in MappingKind] == ["customer", "project", "activity", "user"]
	assert set(contract.PARTS) < set(contract.ENTRY_KEYS)
	assert contract.PARTS == ("customer", "project", "activity", "user")
	json.dumps(answer)


def test_an_unmapped_entry_names_the_missing_kinds_and_the_kimai_values_to_map():
	answer = UNMAPPED_ENTRY.as_json()
	assert (answer["state"], answer["missing"]) == ("unmapped", ["Project", "User"])
	assert answer["project"] == {
		"value": None,
		"label": None,
		"kimai": {"id": 13, "name": "Invented Project"},
	}
	# Stored references that cannot be read leave the Kimai value out rather than guessing one.
	assert answer["user"] == {"value": None, "label": None, "kimai": None}
	assert (answer["stale"], answer["mark"], answer["marked_at"]) == ("changed", "pending", None)
	assert tuple(answer) == contract.ENTRY_KEYS


def test_the_states_of_an_entry_are_closed_lists_of_stable_codes():
	assert [state.value for state in contract.EntryState] == ["mapped", "unmapped"]
	assert [reason.value for reason in contract.StaleReason] == ["gone", "changed"]
	assert [mark.value for mark in contract.Mark] == ["set", "pending", "none"]
	for field, value in (("state", "ready"), ("stale", "old"), ("mark", "open"), ("missing", ("Team",))):
		entry = dataclasses.replace(MAPPED_ENTRY, **{field: value})
		with pytest.raises(ValueError):
			entry.as_json()


def page_of(request: contract.EntriesRequest, total: int, entries=()) -> dict:
	return contract.EntriesPage(request=request, total=total, entries=tuple(entries), days=()).as_json()


def test_a_page_of_entries_says_how_many_match_and_how_many_follow():
	request = contract.read_entries("2026-12", "CUST-0001", "unmapped", 1)
	answer = contract.EntriesPage(
		request=request,
		total=2,
		entries=(MAPPED_ENTRY, UNMAPPED_ENTRY),
		days=(contract.Day(datetime.date(2026, 12, 1), contract.Total(2, 1.75)),),
	).as_json()
	assert answer == {
		"period": {"value": "2026-12", "first": "2026-12-01", "last": "2026-12-31"},
		"customer": "CUST-0001",
		"company": None,
		"state": "unmapped",
		"page": 1,
		"page_size": 100,
		"total": 2,
		"remaining": 0,
		"more": False,
		"entries": [MAPPED_ENTRY.as_json(), UNMAPPED_ENTRY.as_json()],
		"days": [{"date": "2026-12-01", "entries": 2, "hours": 1.75}],
	}
	assert tuple(answer) == answer_of("entries")
	assert tuple(answer["days"][0]) == contract.DAY_KEYS
	json.dumps(answer)


def test_the_pages_hold_a_hundred_entries_and_count_what_is_left_after_each():
	assert contract.PAGE_SIZE == 100
	first = page_of(contract.read_entries("2026-12"), 250)
	assert (first["page"], first["remaining"], first["more"]) == (1, 150, True)
	second = page_of(contract.read_entries("2026-12", page=2), 250)
	assert (second["remaining"], second["more"]) == (50, True)
	third = page_of(contract.read_entries("2026-12", page=3), 250)
	assert (third["remaining"], third["more"]) == (0, False)
	# A page after the last is answered empty, not refused: the entries may have gone since the page before.
	beyond = page_of(contract.read_entries("2026-12", page=9), 250)
	assert (beyond["remaining"], beyond["more"], beyond["entries"]) == (0, False, [])
	assert page_of(contract.read_entries("2026-12"), 0)["total"] == 0
	with pytest.raises(ValueError):
		page_of(contract.read_entries("2026-12"), 250, [MAPPED_ENTRY] * 101)


# The description a page harness reads


def test_the_contract_describes_itself_in_plain_values():
	described = contract.describe()
	assert json.loads(json.dumps(described)) == described
	assert described["roles"] == list(contract.PAGE_ROLES)
	assert described["page_size"] == 100
	assert described["max_page"] == 10_000
	assert described["max_period_days"] == 366
	assert described["no_customer"] == "<none>"
	assert described["period_forms"] == ["YYYY-MM", "YYYY-MM-DD..YYYY-MM-DD"]
	assert described["fetch_event"] == contract.FETCH_EVENT
	assert described["refusal_keys"] == ["refusal", "refused"]
	assert described["state_filters"] == ["all", "mapped", "unmapped", "mark_set", "mark_pending", "stale"]
	assert described["entry_states"] == ["mapped", "unmapped"]
	assert described["stale_reasons"] == ["gone", "changed"]
	assert described["marks"] == ["set", "pending", "none"]
	assert described["kinds"] == ["Customer", "Project", "Activity", "User"]
	assert described["setup_problems"] == [problem.value for problem in contract.SetupProblem]
	assert described["codes"] == [code.value for code in Code]
	assert described["refusals"] == [refusal.value for refusal in contract.Refusal]
	assert described["keys"] == {
		"period": list(contract.PERIOD_KEYS),
		"total": list(contract.TOTAL_KEYS),
		"totals": list(contract.TOTALS_KEYS),
		"customer": list(contract.CUSTOMER_KEYS),
		"entry": list(contract.ENTRY_KEYS),
		"part": list(contract.PART_KEYS),
		"kimai": list(contract.KIMAI_KEYS),
		"day": list(contract.DAY_KEYS),
		"last_run": list(contract.LAST_RUN_KEYS),
		"affected": ["timesheet", "state", "missing", "stale"],
		"counts": list(contract.COUNT_KEYS),
		"mark_counts": ["marked", "export_caught_up", "export_pending"],
		"line_counts": list(contract.LINE_COUNT_KEYS),
		"error": list(contract.ERROR_KEYS),
		"fetch_queued": ["company", "queued", "job"],
		"fetch_status": ["company", "enabled", "last_run", "running", "queued", "export_mark"],
		"setup": ["company", "enabled", "complete", "ready", "problems", "can_open_settings"],
		"release_connection": ["company", "sync", "hides"],
		"release_record": ["record", "company", "released", "waiting_for", "unavailable"],
		"sync_kind": list(contract.SYNC_KIND_KEYS),
		"sync_row": list(contract.SYNC_ROW_KEYS),
		"sync_failure": list(contract.SYNC_FAILURE_KEYS),
		"project_fields_change": list(contract.PROJECT_FIELD_CHANGE_KEYS),
		"project_fields_blocked": list(contract.PROJECT_FIELD_BLOCKED_KEYS),
	}
	assert described["project_field_groups"] == ["period", "hours", "numbers"]
	assert described["project_field_names"] == list(contract.PROJECT_FIELD_NAMES)
	assert described["project_fields_states"] == ["done", "stale"]
	assert (described["sync_role"], described["sync_methods"]) == ("System Manager", list(SYNC_METHODS))
	assert (described["max_sync_rows"], described["sync_states"]) == (100, ["done", "stale", "busy"])
	assert described["run_states"] == ["success", "partial", "failed"]
	assert described["methods"][1]["answer"] == ["connections"]
	assert described["max_affected"] == 500
	assert described["release_types"] == ["Customer", "Project", "Activity Type"]
	assert described["max_records"] == 2500
	assert described["release_states"] == [
		"released",
		"already",
		"other_company",
		"restricted",
		"not_permitted",
		"withdrawn",
		"not_released",
	]
	assert described["methods"][4]["answer"] == [
		"mapping",
		"mapped",
		"unmapped",
		"not_saved",
		"affected",
		"affected_total",
		"affected_more",
	]
	assert [method["name"] for method in described["methods"]] == list(
		PAGE_METHODS + SYNC_METHODS + RELEASE_METHODS + PROJECT_FIELDS_METHODS
	)
	assert described["methods"][3] == {
		"name": "entries",
		"verb": "GET",
		"arguments": ["period", "customer", "state", "page", "company"],
		"answer": [
			"period",
			"customer",
			"company",
			"state",
			"page",
			"page_size",
			"total",
			"remaining",
			"more",
			"entries",
			"days",
		],
		"realtime": None,
		"doc": next(method.doc for method in contract.METHODS if method.name == "entries"),
	}
	assert described["methods"][0]["realtime"] == contract.FETCH_EVENT


# The reconciliation of the master data sync


def test_a_confirmation_names_its_plan_by_a_checksum_of_64_hex_characters():
	digest = "0123456789abcdef" * 4
	assert contract.read_plan(digest) == digest
	assert contract.read_plan(f" {digest} ") == digest
	assert refused(contract.read_plan, None) == (Code.MISSING, Field.PLAN)
	assert refused(contract.read_plan, "") == (Code.MISSING, Field.PLAN)
	assert refused(contract.read_plan, 12) == (Code.NOT_TEXT, Field.PLAN)
	assert refused(contract.read_plan, [digest]) == (Code.NOT_TEXT, Field.PLAN)
	assert refused(contract.read_plan, "   ") == (Code.BLANK, Field.PLAN)
	assert refused(contract.read_plan, "x" * 141) == (Code.TOO_LONG, Field.PLAN)
	for value in (digest[:-1], digest + "0", digest.upper(), "g" * 64, "\u0660" * 64):
		assert refused(contract.read_plan, value) == (Code.NOT_A_PLAN, Field.PLAN)


def test_a_plan_lists_per_kind_what_is_mapped_created_and_left_open_each_list_cut_at_the_bound():
	assert contract.MAX_SYNC_ROWS == 100
	rows = tuple(contract.SyncRow(record=f"R-{number}", name=f"Invented {number}") for number in range(101))
	mapped = contract.SyncRow("R-0", "Invented", 7, " Invented ", True)
	left = contract.SyncRow(kimai_id=8, kimai_name="Invented Foreign", reason="foreign", text="Why.")
	kinds = (
		contract.SyncKind("Customer", True, (mapped,), rows, (left,)),
		contract.SyncKind("Project", False),
		contract.SyncKind("Activity", True, rows[:100]),
	)

	answer = contract.SyncPlan("abc", kinds).as_json()

	# `writes` counts the rows the answer lists, which a confirmation carries out, and `remaining` the ones to map
	# or to create that it leaves out.
	assert tuple(answer) == ("plan", "writes", "remaining", "kinds")
	assert (answer["plan"], answer["writes"], answer["remaining"]) == ("abc", 1 + 100 + 100, 1)
	customers, projects, activities = answer["kinds"]
	assert customers["map"] == [
		{
			"record": "R-0",
			"name": "Invented",
			"kimai_id": 7,
			"kimai_name": " Invented ",
			"kimai_customer": None,
			"hidden": True,
			"reason": None,
			"text": None,
		}
	]
	assert (len(customers["create"]), customers["create_total"], customers["create_more"]) == (100, 101, True)
	assert customers["create"][-1]["record"] == "R-99"
	assert customers["open"][0] == {
		"record": None,
		"name": None,
		"kimai_id": 8,
		"kimai_name": "Invented Foreign",
		"kimai_customer": None,
		"hidden": False,
		"reason": "foreign",
		"text": "Why.",
	}
	assert (customers["open_total"], customers["open_more"], customers["map_more"]) == (1, False, False)
	assert projects == {
		"kind": "Project",
		"takes_part": False,
		**{
			f"{part}{suffix}": value
			for part in ("map", "create", "open")
			for suffix, value in (("", []), ("_total", 0), ("_more", False))
		},
	}
	assert (len(activities["map"]), activities["map_total"], activities["map_more"]) == (100, 100, False)
	assert json.loads(json.dumps(answer)) == answer
	with pytest.raises(ValueError):
		contract.SyncKind("Team", True).as_json()
	# A name that is no text, as a record of ERPNext without one, is answered as the text of it or as nothing.
	assert contract.SyncRow(record="R", name=12).as_json()["name"] == "12"
	# A kind whose lists were cut before says how many rows each of them leaves out.
	cut = contract.SyncKind("Customer", True, (mapped,), rows[:2], (left,), left=(4, 0, 7)).as_json()
	assert (len(cut["map"]), cut["map_total"], cut["map_more"]) == (1, 5, True)
	assert (len(cut["create"]), cut["create_total"], cut["create_more"]) == (2, 2, False)
	assert (len(cut["open"]), cut["open_total"], cut["open_more"]) == (1, 8, True)
	part = contract.SyncPlan(
		"abc", (contract.SyncKind("Activity", True, (mapped,), rows[:2], left=(4, 1, 7)),)
	)
	# What is left open is never written, so it does not count as remaining.
	assert (part.as_json()["writes"], part.as_json()["remaining"]) == (3, 5)
	# A project names the customer of Kimai it is mapped or created under.
	assert contract.SyncRow(record="P", name="Invented", kimai_customer=7).as_json()["kimai_customer"] == 7
	assert contract.SYNC_ROW_KEYS == (
		"record",
		"name",
		"kimai_id",
		"kimai_name",
		"kimai_customer",
		"hidden",
		"reason",
		"text",
	)


def test_a_confirmation_answers_how_it_ended_what_it_counted_and_what_failed_cut_at_the_bound():
	failures = tuple(
		contract.SyncFailure("Activity", f"R-{number}", "permission_missing", "Why.") for number in range(101)
	)

	answer = contract.SyncConfirmed("done", 2, 3, 101, "permission_missing", "Stopped.", failures).as_json()

	assert {key: answer[key] for key in ("status", "mapped", "created", "failed", "stopped", "message")} == {
		"status": "done",
		"mapped": 2,
		"created": 3,
		"failed": 101,
		"stopped": "permission_missing",
		"message": "Stopped.",
	}
	assert (len(answer["failures"]), answer["failures_total"], answer["failures_more"]) == (100, 101, True)
	assert answer["failures"][0] == {
		"kind": "Activity",
		"record": "R-0",
		"code": "permission_missing",
		"text": "Why.",
	}
	assert contract.SYNC_STATES == ("done", "stale", "busy")
	for status in ("stale", "busy"):
		refused_answer = contract.SyncConfirmed(status, message="Why.").as_json()
		assert (refused_answer["status"], refused_answer["failures"], refused_answer["failures_more"]) == (
			status,
			[],
			False,
		)
	with pytest.raises(ValueError):
		contract.SyncConfirmed("finished").as_json()
	assert contract.SyncQueued(False, "job").as_json() == {"queued": False, "job": "job", "noted": 0}
	# How many records are noted for Kimai: a run with none of them has nothing to do and leaves no record.
	assert contract.SyncQueued(True, "job", 3).as_json() == {"queued": True, "job": "job", "noted": 3}


# The project fields: what switching a group on changes in Kimai, switching it on and switching it off


def test_a_group_of_project_fields_is_one_of_three():
	assert tuple(group.value for group in project_fields.Group) == contract.PROJECT_FIELD_GROUPS
	assert tuple(field.value for field in project_fields.Field) == contract.PROJECT_FIELD_NAMES
	for group in contract.PROJECT_FIELD_GROUPS:
		assert contract.read_group(f" {group} ") == group
	for value in ("Period", "all", "sync_project_period"):
		assert refused(contract.read_group, value) == (Code.UNKNOWN_CHOICE, Field.GROUP)
	assert refused(contract.read_group, None) == (Code.MISSING, Field.GROUP)
	assert refused(contract.read_group, "  ") == (Code.BLANK, Field.GROUP)
	assert refused(contract.read_group, 1) == (Code.NOT_TEXT, Field.GROUP)


def test_the_three_methods_of_the_project_fields():
	methods = {method.name: method for method in contract.PROJECT_FIELDS_METHODS}
	# The plan reads only, yet it sends the stored token to Kimai, so no link may start it.
	assert {name: (method.verb, method.arguments) for name, method in methods.items()} == {
		"project_fields_plan": ("POST", ("company", "group")),
		"project_fields_on": ("POST", ("company", "group", "plan")),
		"project_fields_off": ("POST", ("company", "group")),
	}
	assert methods["project_fields_plan"].answer == tuple(
		contract.ProjectFieldsPlan("p", "hours", 0).as_json()
	)
	assert methods["project_fields_on"].answer == tuple(contract.ProjectFieldsOn("done", "hours").as_json())
	assert methods["project_fields_off"].answer == tuple(contract.ProjectFieldsOff("hours", True).as_json())
	assert all(inspect.cleandoc(method.doc) for method in methods.values())


def test_a_plan_of_the_project_fields_names_every_value_that_changes_the_cleared_ones_first():
	first = contract.ProjectFieldChange(
		"PROJ-0001", "Invented Bridge", 7, "start", datetime.date(2026, 11, 1), datetime.date(2026, 12, 1)
	)
	cleared = contract.ProjectFieldChange(
		"PROJ-0002", "Invented Tower", 8, "end", datetime.date(2027, 1, 31), None, clears=True, waits=True
	)
	second = contract.ProjectFieldChange(
		"PROJ-0001", "Invented Bridge", 7, "end", None, datetime.date(2027, 3, 1)
	)
	blocked = contract.ProjectFieldBlocked(
		"PROJ-0003",
		"Invented Tunnel",
		9,
		"start",
		datetime.date(2027, 5, 1),
		"end_before_start",
		"Why.",
		datetime.date(2027, 4, 1),
	)

	answer = contract.ProjectFieldsPlan("abc", "period", 5, (first, second, cleared), (blocked,)).as_json()

	assert answer == {
		"plan": "abc",
		"group": "period",
		"projects": 5,
		"changed": 2,
		"unchanged": 2,
		"values": 3,
		"cleared": 1,
		"waits": False,
		"uncreated": 0,
		"dates_beside": 0,
		"changes": [
			{
				"record": "PROJ-0002",
				"name": "Invented Tower",
				"kimai_id": 8,
				"field": "end",
				"old": "2027-01-31",
				"new": None,
				"clears": True,
				"waits": True,
			},
			{
				"record": "PROJ-0001",
				"name": "Invented Bridge",
				"kimai_id": 7,
				"field": "start",
				"old": "2026-11-01",
				"new": "2026-12-01",
				"clears": False,
				"waits": False,
			},
			{
				"record": "PROJ-0001",
				"name": "Invented Bridge",
				"kimai_id": 7,
				"field": "end",
				"old": None,
				"new": "2027-03-01",
				"clears": False,
				"waits": False,
			},
		],
		"blocked": [
			{
				"record": "PROJ-0003",
				"name": "Invented Tunnel",
				"kimai_id": 9,
				"field": "start",
				"value": "2027-05-01",
				"reason": "end_before_start",
				"text": "Why.",
				"held": "2027-04-01",
			}
		],
	}
	assert tuple(answer["changes"][0]) == contract.PROJECT_FIELD_CHANGE_KEYS
	assert tuple(answer["blocked"][0]) == contract.PROJECT_FIELD_BLOCKED_KEYS
	assert json.loads(json.dumps(answer)) == answer


def test_a_plan_of_the_project_fields_leaves_no_row_out():
	"""Unlike the reconciliation, the confirmation reaches every project, so a person has to be able to see all."""
	rows = tuple(
		contract.ProjectFieldChange(f"P-{number}", "Invented", number, "timeBudget", 0, 3600)
		for number in range(1, 251)
	)
	answer = contract.ProjectFieldsPlan("abc", "hours", 250, rows, waits=True).as_json()
	assert (len(answer["changes"]), answer["values"], answer["unchanged"], answer["waits"]) == (
		250,
		250,
		0,
		True,
	)


def test_a_plan_of_the_project_fields_counts_the_projects_kimai_does_not_hold_yet_apart():
	"""They have no value there that could be compared, so they are neither changed nor unchanged."""
	answer = contract.ProjectFieldsPlan("abc", "hours", 2, uncreated=3).as_json()
	assert (answer["projects"], answer["unchanged"], answer["uncreated"]) == (2, 2, 3)


def test_a_project_that_cannot_be_judged_as_a_whole_is_blocked_without_a_field():
	row = contract.ProjectFieldBlocked(
		"P-1", "Invented", 7, None, None, "kimai_record_gone", "Why."
	).as_json()
	assert (row["field"], row["value"], row["reason"]) == (None, None, "kimai_record_gone")


def test_the_answers_to_switching_a_group_on_and_off():
	assert contract.PROJECT_FIELDS_STATES == ("done", "stale")
	assert contract.ProjectFieldsOn("done", "numbers", noted=3).as_json() == {
		"status": "done",
		"group": "numbers",
		"noted": 3,
		"message": None,
	}
	assert contract.ProjectFieldsOn("stale", "numbers", message="Why.").as_json() == {
		"status": "stale",
		"group": "numbers",
		"noted": 0,
		"message": "Why.",
	}
	assert contract.ProjectFieldsOff("numbers", True).as_json() == {"group": "numbers", "was_on": True}


def test_an_answer_about_the_project_fields_names_no_group_field_or_state_the_form_does_not_know():
	for value in (
		contract.ProjectFieldsPlan("abc", "money", 0),
		contract.ProjectFieldsOn("busy", "hours"),
		contract.ProjectFieldsOn("done", "money"),
		contract.ProjectFieldsOff("money", True),
		contract.ProjectFieldChange("P", "Invented", 7, "budget", 1, 2),
		contract.ProjectFieldBlocked("P", "Invented", 7, "budget", 1, "invented", "Why."),
	):
		with pytest.raises(ValueError):
			value.as_json()
