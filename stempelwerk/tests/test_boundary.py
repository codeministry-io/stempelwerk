"""The import boundaries of the app, read from the syntax tree of every module; no module of the app is imported.

1. A pure module, one listed in the coverage source of pyproject.toml, imports neither frappe nor erpnext, at module
   level or inside a function, and from the app only other pure modules or package files without a Frappe import.
2. A module of the app imports only the standard library, frappe, erpnext and stempelwerk itself; a test module may
   import pytest besides.
3. Only a module under stempelwerk/tests imports from stempelwerk.tests.
4. A Frappe-layer module that sits in a package of pure modules (stempelwerk.kimai, .mapping) imports
   frappe and erpnext only inside its functions, as stempelwerk.mapping.site does, so importing the package for its
   pure modules never needs a bench. Modules at the top of the app (install.py, api.py) and DocType controllers
   belong to Frappe anyway and may import it at module level.
5. Every whitelisted function of stempelwerk/api.py names exactly one HTTP verb, starts with check_access, and calls
   the function of the same name in stempelwerk.operations, the plain counterpart for callers without the page.
6. stempelwerk.operations offers exactly the operations of OPERATIONS, each with the parameters named there, and
   importing it loads neither the page layer (stempelwerk.api) nor Frappe: followed through the app, no import at
   module level reaches either. So the fetch and the mapping are functions any code of the site calls, and the
   module is imported here, without a bench, to prove it.

Each rule is a function over sources, so the small invented modules below prove that each one can fail."""

import ast
import importlib
import inspect
import sys
import tomllib
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1]
ROOT = APP.parent
PACKAGE = "stempelwerk"
TESTS = f"{PACKAGE}.tests"
FRAPPE = frozenset({"frappe", "erpnext"})
ALLOWED = frozenset(sys.stdlib_module_names) | FRAPPE | {PACKAGE}
ALLOWED_IN_TESTS = ALLOWED | {"pytest"}
VERBS = (["GET"], ["POST"])
OPERATIONS_MODULE = f"{PACKAGE}.operations"
PAGE_LAYER = f"{PACKAGE}.api"
# The operations and the parameters of each. A request is the value the contract reads the arguments of the page
# into (stempelwerk.api_contract), so a caller without the page builds it with the same reader.
OPERATIONS = {
	"fetch_now": ("company",),
	"fetch_status": ("company",),
	"overview": ("request",),
	"entries": ("request",),
	"map": ("request",),
	"setup_status": ("company",),
	"sync_plan": ("company",),
	"sync_confirm": ("company", "plan"),
	"sync_now": ("company",),
	"release": ("request",),
	"withdraw": ("request",),
	"releases": ("record_type", "records"),
	"project_fields_plan": ("company", "group"),
	"project_fields_on": ("company", "group", "plan"),
	"project_fields_off": ("company", "group"),
}

# A module as the rules see it: its dotted name, whether it is a package file, and its source.
Modules = Mapping[str, tuple[bool, str]]


def module_name(path: Path) -> tuple[str, bool]:
	parts = path.relative_to(ROOT).with_suffix("").parts
	if parts[-1] == "__init__":
		return ".".join(parts[:-1]), True
	return ".".join(parts), False


def app_modules() -> dict[str, tuple[bool, str]]:
	found = {}
	for path in sorted(APP.rglob("*.py")):
		if "__pycache__" in path.parts:
			continue
		name, is_package = module_name(path)
		found[name] = (is_package, path.read_text(encoding="utf-8"))
	return found


def pure_modules() -> tuple[str, ...]:
	with (ROOT / "pyproject.toml").open("rb") as file:
		return tuple(tomllib.load(file)["tool"]["coverage"]["run"]["source"])


def package_of(name: str, is_package: bool) -> str:
	return name if is_package else name.rpartition(".")[0]


def imports(name: str, is_package: bool, source: str) -> Iterator[tuple[tuple[str, ...], bool]]:
	"""Each import of a module as the dotted names it may load, most specific first, and whether it sits inside a
	function. A relative import is resolved against the module's package."""

	def walk(node: ast.AST, nested: bool) -> Iterator[tuple[tuple[str, ...], bool]]:
		for child in ast.iter_child_nodes(node):
			inner = nested or isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda)
			if isinstance(child, ast.Import):
				for alias in child.names:
					yield (alias.name,), nested
			elif isinstance(child, ast.ImportFrom):
				base = child.module or ""
				if child.level:
					anchor = package_of(name, is_package).split(".")
					anchor = anchor[: len(anchor) - child.level + 1]
					base = ".".join([*anchor, base] if base else anchor)
				for alias in child.names:
					yield (f"{base}.{alias.name}", base), nested
			yield from walk(child, inner)

	yield from walk(ast.parse(source), False)


def top(dotted: str) -> str:
	return dotted.partition(".")[0]


def resolve(candidates: tuple[str, ...], modules: Modules) -> str:
	return next((candidate for candidate in candidates if candidate in modules), candidates[-1])


def imports_frappe(name: str, modules: Modules) -> bool:
	is_package, source = modules[name]
	return any(top(found[-1]) in FRAPPE for found, _nested in imports(name, is_package, source))


def frappe_in_pure(modules: Modules, pure: tuple[str, ...]) -> list[str]:
	"""Rule 1."""
	problems = [f"{name} is listed as pure but does not exist" for name in pure if name not in modules]
	for name in pure:
		if name not in modules:
			continue
		is_package, source = modules[name]
		for candidates, _nested in imports(name, is_package, source):
			target = resolve(candidates, modules)
			if top(target) in FRAPPE:
				problems.append(f"{name} imports {target}")
			elif (
				top(target) == PACKAGE
				and target not in pure
				# Only a package file without a Frappe import may stand between pure modules.
				and (target not in modules or not modules[target][0] or imports_frappe(target, modules))
			):
				problems.append(f"{name} imports {target}, which is not pure")
	return problems


def foreign_imports(modules: Modules) -> list[str]:
	"""Rule 2."""
	problems = []
	for name, (is_package, source) in modules.items():
		allowed = ALLOWED_IN_TESTS if name.startswith(TESTS) else ALLOWED
		for candidates, _nested in imports(name, is_package, source):
			if top(candidates[-1]) not in allowed:
				problems.append(f"{name} imports {candidates[-1]}")
	return problems


def imports_of_the_tests(modules: Modules) -> list[str]:
	"""Rule 3."""
	return [
		f"{name} imports {candidates[0]}"
		for name, (is_package, source) in modules.items()
		if not (name == TESTS or name.startswith(f"{TESTS}."))
		for candidates, _nested in imports(name, is_package, source)
		if any(candidate == TESTS or candidate.startswith(f"{TESTS}.") for candidate in candidates)
	]


def module_level_frappe(modules: Modules, pure: tuple[str, ...]) -> list[str]:
	"""Rule 4."""
	layered = {name.rpartition(".")[0] for name in pure} - {PACKAGE}
	problems = []
	for name, (is_package, source) in modules.items():
		if name in pure or package_of(name, is_package) not in layered:
			continue
		for candidates, nested in imports(name, is_package, source):
			if top(candidates[-1]) in FRAPPE and not nested:
				problems.append(f"{name} imports {candidates[-1]} at module level")
	return problems


def _is_whitelisted(node: ast.FunctionDef) -> bool:
	return any("whitelist" in ast.unparse(decorator) for decorator in node.decorator_list)


def _verbs(node: ast.FunctionDef) -> object:
	for decorator in node.decorator_list:
		if isinstance(decorator, ast.Call):
			for keyword in decorator.keywords:
				if keyword.arg == "methods":
					return ast.literal_eval(keyword.value)
	return None


def _first_statement(node: ast.FunctionDef) -> ast.stmt | None:
	body = node.body
	if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
		body = body[1:]
	return body[0] if body else None


def _calls(node: ast.AST, owner: str, attribute: str) -> bool:
	return any(
		isinstance(call, ast.Call)
		and isinstance(call.func, ast.Attribute)
		and call.func.attr == attribute
		and isinstance(call.func.value, ast.Name)
		and call.func.value.id == owner
		for call in ast.walk(node)
	)


def api_shape(api: str, operations: str) -> list[str]:
	"""Rule 5."""
	plain = {
		node.name: node
		for node in ast.parse(operations).body
		if isinstance(node, ast.FunctionDef) and not node.name.startswith("_")
	}
	problems = [f"operations.{name} is whitelisted" for name, node in plain.items() if _is_whitelisted(node)]
	functions = [
		node for node in ast.parse(api).body if isinstance(node, ast.FunctionDef) and _is_whitelisted(node)
	]
	if not functions:
		problems.append("api.py whitelists nothing")
	for node in functions:
		if _verbs(node) not in VERBS:
			problems.append(f"{node.name} does not name exactly one verb")
		first = _first_statement(node)
		if not (
			isinstance(first, ast.Expr)
			and isinstance(first.value, ast.Call)
			and isinstance(first.value.func, ast.Name)
			and first.value.func.id == "check_access"
		):
			problems.append(f"{node.name} does not start with check_access")
		if node.name not in plain:
			problems.append(f"{node.name} has no plain counterpart in operations")
		elif not _calls(node, "operations", node.name):
			problems.append(f"{node.name} does not call operations.{node.name}")
	return problems


def operations_offered(source: str, expected: Mapping[str, tuple[str, ...]]) -> list[str]:
	"""Rule 6, the functions: exactly the expected ones are public, each with the expected parameters."""
	found = {
		node.name: tuple(argument.arg for argument in node.args.args)
		for node in ast.parse(source).body
		if isinstance(node, ast.FunctionDef) and not node.name.startswith("_")
	}
	problems = [f"operations.{name} is missing" for name in expected if name not in found]
	for name, parameters in found.items():
		if name not in expected:
			problems.append(f"operations.{name} is not an operation of the app")
		elif parameters != expected[name]:
			problems.append(f"operations.{name} takes {parameters}, not {expected[name]}")
	return problems


def loaded_with(start: str, modules: Modules) -> dict[str, str]:
	"""What importing `start` loads: every import at module level, followed through the modules of the app, each
	with the module that imports it. An import inside a function is not followed, since it runs only on a call."""
	loaded: dict[str, str] = {}
	waiting = [start]
	while waiting:
		name = waiting.pop()
		if name not in modules:
			continue
		is_package, source = modules[name]
		for candidates, nested in imports(name, is_package, source):
			if nested:
				continue
			target = resolve(candidates, modules)
			# Importing a module imports the packages above it first.
			parts = target.split(".")
			for depth in range(1, len(parts) + 1):
				found = ".".join(parts[:depth])
				if found not in loaded and found != start:
					loaded[found] = name
					waiting.append(found)
	return loaded


def page_or_frappe_loaded(start: str, modules: Modules, page: str) -> list[str]:
	"""Rule 6, the imports: importing `start` loads neither the page layer nor Frappe."""
	return [
		f"{start} loads {found} through {importer}"
		for found, importer in sorted(loaded_with(start, modules).items())
		if found == page or top(found) in FRAPPE
	]


# The rules on the app


@pytest.fixture(scope="module")
def modules():
	return app_modules()


def test_the_rules_see_the_modules_of_the_app(modules):
	assert {"stempelwerk.api", "stempelwerk.operations", "stempelwerk.kimai.fetch_rules"} <= set(modules)
	assert "stempelwerk.kimai" in modules and modules["stempelwerk.kimai"][0]
	assert "stempelwerk.kimai.fetch_rules" in pure_modules()


def test_pure_modules_never_import_frappe_or_erpnext(modules):
	assert frappe_in_pure(modules, pure_modules()) == []


def test_the_app_imports_only_the_standard_library_frappe_erpnext_and_itself(modules):
	assert foreign_imports(modules) == []


def test_nothing_outside_the_tests_imports_the_tests(modules):
	assert imports_of_the_tests(modules) == []


def test_frappe_layer_modules_beside_pure_ones_import_frappe_inside_functions(modules):
	assert module_level_frappe(modules, pure_modules()) == []


def test_every_whitelisted_method_names_its_verb_checks_access_and_has_a_plain_counterpart(modules):
	assert api_shape(modules["stempelwerk.api"][1], modules["stempelwerk.operations"][1]) == []


def test_operations_offers_the_fetch_the_mapping_the_overview_and_the_setup(modules):
	assert operations_offered(modules[OPERATIONS_MODULE][1], OPERATIONS) == []


def test_importing_the_operations_loads_neither_the_page_layer_nor_frappe(modules):
	assert PAGE_LAYER in modules
	assert page_or_frappe_loaded(OPERATIONS_MODULE, modules, PAGE_LAYER) == []


def test_the_fetch_and_the_mapping_are_callable_as_functions_without_the_page():
	# Imported here, where the tests run without a bench: no page, no request and no site are needed to get the
	# functions. Calling them needs a site, which the Frappe tests of each operation provide.
	operations = importlib.import_module(OPERATIONS_MODULE)
	offered = {
		name: tuple(inspect.signature(getattr(operations, name)).parameters)
		for name in OPERATIONS
		if inspect.isfunction(getattr(operations, name, None))
	}
	assert offered == OPERATIONS
	assert all(getattr(operations, name).__module__ == OPERATIONS_MODULE for name in OPERATIONS)


# Each rule can fail

PURE = ("app.calc", "app.calc_helper")


def invented(**sources: str) -> dict[str, tuple[bool, str]]:
	return {name.replace("__", "."): (name.endswith("pkg"), source) for name, source in sources.items()}


def test_rule_one_finds_frappe_at_any_level_and_an_impure_import():
	found = frappe_in_pure(
		invented(
			app__calc="import json\n\ndef f():\n\timport frappe\n",
			app__calc_helper="from erpnext.accounts import utils\n",
		),
		PURE,
	)
	assert found == ["app.calc imports frappe", "app.calc_helper imports erpnext.accounts"]
	found = frappe_in_pure(
		invented(
			app__calc="from stempelwerk import site\nfrom stempelwerk.pkg import x\nfrom . import calc_helper\n",
			app__calc_helper="",
			stempelwerk__site="import frappe\n",
			stempelwerk__pkg="import frappe\n",
		),
		PURE,
	)
	assert found == [
		"app.calc imports stempelwerk.site, which is not pure",
		"app.calc imports stempelwerk.pkg, which is not pure",
	]
	assert frappe_in_pure(invented(app__calc="from stempelwerk.pkg import x\n"), PURE) == [
		"app.calc_helper is listed as pure but does not exist",
		"app.calc imports stempelwerk.pkg, which is not pure",
	]


def test_rule_one_lets_a_pure_module_import_a_package_file_without_frappe():
	sources = invented(app__calc="import stempelwerk.pkg\n", app__calc_helper="", stempelwerk__pkg="X = 1\n")
	assert frappe_in_pure(sources, PURE) == []


def test_rule_two_finds_a_foreign_package_and_lets_tests_use_pytest():
	found = foreign_imports(
		invented(
			stempelwerk__a="import requests\nimport json\nimport frappe\nfrom erpnext import x\nfrom . import b\n",
			stempelwerk__tests__t="import pytest\nimport yaml\n",
		)
	)
	assert found == ["stempelwerk.a imports requests", "stempelwerk.tests.t imports yaml"]


def test_rule_three_finds_the_app_importing_its_tests():
	found = imports_of_the_tests(
		invented(
			stempelwerk__a="from stempelwerk.tests.fake_kimai import FakeKimai\n",
			stempelwerk__b="from stempelwerk import tests\n",
			stempelwerk__c="import stempelwerk.testsuite\n",
			stempelwerk__tests__t="from stempelwerk.tests import fake_kimai\n",
		)
	)
	assert found == [
		"stempelwerk.a imports stempelwerk.tests.fake_kimai.FakeKimai",
		"stempelwerk.b imports stempelwerk.tests",
	]


def test_rule_four_finds_frappe_at_module_level_beside_pure_modules_only():
	found = module_level_frappe(
		invented(
			app__calc="",
			app__site="import frappe\n\ndef f():\n\tfrom frappe import _\n",
			app__other="def f():\n\timport frappe\n",
			stempelwerk__install="import frappe\n",
		),
		("app.calc", "stempelwerk.about"),
	)
	assert found == ["app.site imports frappe at module level"]


API_GOOD = '''
@frappe.whitelist(methods=["GET"])
def overview(month=None):
	"""Docstring."""
	check_access("read")
	return operations.overview(month)
'''


def test_rule_five_accepts_a_method_that_follows_it():
	assert api_shape(API_GOOD, "def overview(period):\n\tpass\n") == []


def test_rule_five_finds_each_way_a_method_breaks_it():
	api = (
		"@frappe.whitelist()\ndef a():\n\tcheck_access('read')\n\treturn operations.a()\n"
		"@frappe.whitelist(methods=['GET', 'POST'])\ndef b():\n\treturn operations.b()\n"
		"@frappe.whitelist(methods=['POST'])\ndef c():\n\tcheck_access('read')\n\treturn operations.other()\n"
		"@frappe.whitelist(methods=['POST'])\ndef d():\n\t'Doc.'\n"
		"def helper():\n\tpass\n"
	)
	operations = (
		"def a():\n\tpass\ndef b():\n\tpass\ndef c():\n\tpass\n@frappe.whitelist()\ndef e():\n\tpass\n"
	)
	assert api_shape(api, operations) == [
		"operations.e is whitelisted",
		"a does not name exactly one verb",
		"b does not name exactly one verb",
		"b does not start with check_access",
		"c does not call operations.c",
		"d does not start with check_access",
		"d has no plain counterpart in operations",
	]
	assert api_shape("def helper():\n\tpass\n", "") == ["api.py whitelists nothing"]


def test_rule_six_finds_a_missing_a_foreign_and_a_differently_called_operation():
	source = "def fetch_now():\n\tpass\ndef map(kind, target):\n\tpass\ndef bill():\n\tpass\ndef _helper():\n\tpass\n"
	assert operations_offered(source, {"fetch_now": (), "map": ("request",), "overview": ("request",)}) == [
		"operations.overview is missing",
		"operations.map takes ('kind', 'target'), not ('request',)",
		"operations.bill is not an operation of the app",
	]
	assert operations_offered("def fetch_now():\n\tpass\n", {"fetch_now": ()}) == []


def test_rule_six_follows_module_level_imports_to_the_page_layer_and_to_frappe():
	sources = invented(
		app__operations="from app.pkg import fetch\nfrom app import site\nimport json\n",
		app__pkg="",
		app__pkg__fetch="from app import api\n\ndef f():\n\timport frappe\n",
		app__site="def f():\n\tfrom app import api\n",
		app__api="import frappe\n",
		app="",
	)
	assert page_or_frappe_loaded("app.operations", sources, "app.api") == [
		"app.operations loads app.api through app.pkg.fetch",
		"app.operations loads frappe through app.api",
	]
	del sources["app.pkg.fetch"]
	sources["app.pkg"] = (True, "import erpnext.accounts\n")
	assert page_or_frappe_loaded("app.operations", sources, "app.api") == [
		"app.operations loads erpnext through app.pkg",
		"app.operations loads erpnext.accounts through app.pkg",
	]
	sources["app.pkg"] = (True, "")
	assert page_or_frappe_loaded("app.operations", sources, "app.api") == []
