"""The strict reading of what the page sends, and the shape of every answer it gets back.

stempelwerk.api_contract has no Frappe import, so every rule is tested here without a bench. The last tests hold
the whitelisted functions of stempelwerk/api.py, read from their syntax tree, to the table of methods in the
contract, so the page tasks can trust the one file they read."""

import ast
import inspect
from pathlib import Path

import pytest

from stempelwerk import api_contract as contract
from stempelwerk.api_contract import Code, ContractError, Field
from stempelwerk.mapping.rules import MappingKind

API = Path(__file__).resolve().parents[1] / "api.py"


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


def test_the_target_of_a_mapping_is_a_bounded_non_blank_name_without_surrounding_space():
	def target(value) -> str:
		return contract.read_mapping("Customer", 3, value).target

	assert target("  Example Customer Ltd ") == "Example Customer Ltd"
	assert refused(target, None) == (Code.MISSING, Field.TARGET)
	assert refused(target, "   ") == (Code.BLANK, Field.TARGET)
	assert refused(target, ["Example"]) == (Code.NOT_TEXT, Field.TARGET)
	assert target("x" * contract.MAX_NAME) == "x" * contract.MAX_NAME
	assert refused(target, "x" * (contract.MAX_NAME + 1)) == (Code.TOO_LONG, Field.TARGET)
	assert refused(contract.read_mapping, 7, 3, "X") == (Code.NOT_TEXT, Field.KIND)


# The answers


def test_the_small_answers_turn_into_plain_values_with_their_documented_keys():
	queued = contract.FetchQueued(queued=True, job="stempelwerk-fetch")
	assert queued.as_json() == {"queued": True, "job": "stempelwerk-fetch"}
	assert contract.MapResult("Project-42", 3).as_json() == {"mapping": "Project-42", "mapped": 3}


def test_every_answer_key_list_matches_the_value_that_builds_it():
	answers = {method.name: method.answer for method in contract.METHODS}
	assert answers["fetch_now"] == tuple(contract.FetchQueued(True, None).as_json())
	assert answers["map"] == tuple(contract.MapResult("M", 0).as_json())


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


REFUSING = ("map",)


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
	assert all(set(method.arguments) <= {field.value for field in Field} for method in contract.METHODS)
	assert all(inspect.cleandoc(method.doc) for method in contract.METHODS)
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
	ready = contract.SetupStatus(frozenset(), can_open_settings=False)
	assert ready.as_json() == {
		"enabled": True,
		"complete": True,
		"ready": True,
		"problems": [],
		"can_open_settings": False,
	}
	assert tuple(ready.as_json()) == answer_of("setup_status")
	# The problems are named in the order of the codes, whatever order they were found in.
	found = frozenset(
		{contract.SetupProblem.COMPANY_MISSING, "token_missing", contract.SetupProblem.DISABLED}
	)
	assert contract.SetupStatus(found, can_open_settings=True).as_json() == {
		"enabled": False,
		"complete": False,
		"ready": False,
		"problems": ["disabled", "token_missing", "company_missing"],
		"can_open_settings": True,
	}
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
