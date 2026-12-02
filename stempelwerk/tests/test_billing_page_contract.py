"""The billing page held to the server's contract and to the rules of design.md, read from its files as text, without
a bench, bun or node. The page's API module names each method with its verb and arguments in one table; that table
must be stempelwerk/api_contract.py's METHODS exactly, each method a function of the module calling it under its own
name, and each a whitelisted function of stempelwerk/api.py that takes only that verb. So a method renamed or an
argument added on either side fails here instead of in a person's browser."""

import ast
import json
import re

import pytest

from stempelwerk import api_contract
from stempelwerk.tests.translation_sources import APP, collect, read_rows, row_key

PAGE = APP / "public" / "js" / "billing"
API_JS = PAGE / "api.js"
BUNDLE = PAGE / "billing.bundle.js"
HARNESS = APP / "tests" / "billing_harness"
SOURCES = sorted(path for path in PAGE.rglob("*") if path.suffix in {".js", ".vue", ".css"})

# The versions Frappe v16.61.0 builds with, from its yarn.lock: vue@^3.5.13 resolves to 3.5.43 and esbuild@^0.14.29
# to 0.14.54. The harness compiles with the same, so what it accepts Frappe's build accepts.
FRAPPE_TOOLS = {"vue": "3.5.43", "esbuild": "0.14.54"}
# The harness's own tool, which Frappe does not build with: playwright-core drives a Chromium already on the machine
# for the screenshots and the keyboard walk-through (shoot.mjs) and downloads no browser. Pinned exactly as well.
HARNESS_TOOLS = {"playwright-core": "1.65.2"}

# The desk's custom properties design.md allows (colours, type and radii); light and dark come with them.
DESK_PROPERTIES = frozenset(
	{
		"--text-color",
		"--text-muted",
		"--card-bg",
		"--fg-color",
		"--subtle-fg",
		"--border-color",
		"--border-radius",
		"--border-radius-lg",
		"--primary",
		"--text-base",
		"--text-sm",
		"--text-lg",
		# The orange edge of an unmapped entry and the green of a created draft (design.md, "Status-Vokabular"):
		# the desk's palette colours, which its dark theme redefines, always beside a text that says the same.
		"--orange-500",
		"--green-500",
		# The colours of the desk's own indicator classes (common/indicator.scss at v16.61.0), which design.md names
		# beside the variables: the page gives the dot of a bare .indicator in dark the colour the desk gives it in
		# light, because the desk's dark choice (--bg-<colour>, desk/dark.scss) all but vanishes on a dark page.
		"--text-on-green",
		"--text-on-orange",
		"--text-on-red",
		"--text-on-blue",
		"--text-on-gray",
		"--text-on-yellow",
	}
)


def page_methods() -> dict[str, tuple[str, tuple[str, ...]]]:
	source = API_JS.read_text(encoding="utf-8")
	body = re.search(r"export const METHODS = \{\n(.*?)\n\};", source, re.DOTALL)
	assert body, "METHODS is not in api.js"
	rows = re.findall(r'^\t(\w+): \{ verb: "(\w+)", args: \[(.*?)\] \},$', body[1], re.MULTILINE)
	assert len(rows) == len(body[1].splitlines()), "every line of METHODS must be one method"
	return {name: (verb, tuple(re.findall(r'"(\w+)"', args))) for name, verb, args in rows}


# The methods the server offers before the page calls them: the contract grew where building the server showed it
# too thin, and the page takes each one up in a task of its own. Each name must be in the contract and must not be
# in the page yet, so the page adding one fails here until the name leaves this set, and the table is exact again.
NOT_YET_ON_THE_PAGE: frozenset[str] = frozenset()


def contract_of_the_page() -> set[str]:
	return {method.name for method in api_contract.METHODS} - NOT_YET_ON_THE_PAGE


def test_the_methods_not_yet_on_the_page_are_in_the_contract_and_not_on_the_page():
	assert {method.name for method in api_contract.METHODS} >= NOT_YET_ON_THE_PAGE
	assert NOT_YET_ON_THE_PAGE.isdisjoint(page_methods())
	assert NOT_YET_ON_THE_PAGE.isdisjoint(re.findall(r"\b(\w+)\b", API_JS.read_text(encoding="utf-8")))


def test_the_page_names_exactly_the_methods_of_the_contract():
	expected = {
		method.name: (method.verb, method.arguments)
		for method in api_contract.METHODS
		if method.name in contract_of_the_page()
	}
	assert page_methods() == expected


def test_every_method_is_a_function_that_sends_its_own_name():
	source = API_JS.read_text(encoding="utf-8")
	pairs = re.findall(r"^\t\t(\w+): \(values\) => send\(\"(\w+)\", values\),$", source, re.MULTILINE)
	assert [name for name, sent in pairs if name != sent] == []
	assert {name for name, _sent in pairs} == contract_of_the_page()
	assert set(re.findall(r'send\("(\w+)"', source)) == contract_of_the_page()


def whitelisted() -> dict[str, tuple[str, ...]]:
	"""The functions of api.py under @frappe.whitelist(methods=[...]) and the verbs each takes."""
	tree = ast.parse((APP / "api.py").read_text(encoding="utf-8"))
	found = {}
	for node in tree.body:
		if not isinstance(node, ast.FunctionDef):
			continue
		for decorator in node.decorator_list:
			if isinstance(decorator, ast.Call) and ast.unparse(decorator.func) == "frappe.whitelist":
				methods = next((k.value for k in decorator.keywords if k.arg == "methods"), None)
				found[node.name] = tuple(ast.literal_eval(methods)) if methods else ()
	return found


def test_every_method_is_whitelisted_under_its_path_with_its_verb_only():
	assert 'export const PATH = "stempelwerk.api.";' in API_JS.read_text(encoding="utf-8")
	server = whitelisted()
	assert {method.name: (method.verb,) for method in api_contract.METHODS} == {
		name: verbs for name, verbs in server.items() if name in {m.name for m in api_contract.METHODS}
	}


def test_the_page_listens_to_the_events_the_server_publishes():
	source = API_JS.read_text(encoding="utf-8")
	assert (
		f'export const EVENTS = {{ fetch: "{api_contract.FETCH_EVENT}", batch: "{api_contract.BATCH_EVENT}" }};'
		in source
	)


def test_the_bundle_defines_the_page_the_page_script_creates():
	source = BUNDLE.read_text(encoding="utf-8")
	assert "window.stempelwerk.billing.Page = BillingPage;" in source
	assert re.search(r"^\tconstructor\(\{ wrapper, page \}\) \{$", source, re.MULTILINE)
	assert re.search(r"^\tshow\(\) \{$", source, re.MULTILINE)


def test_the_translation_guard_reads_every_script_and_component_of_the_page():
	places = {place.split(":")[0] for places in collect().values() for place in places}
	page = {path.relative_to(APP.parent).as_posix() for path in SOURCES if path.suffix in {".js", ".vue"}}
	texts_of = {"Billing.vue", "billing.bundle.js", "store.js", "api.js"}
	assert {path for path in page if path.rsplit("/", 1)[-1] in texts_of} <= places


def test_every_text_of_the_page_has_a_german_row():
	german = {row_key(row) for row in read_rows(APP / "translations" / "de.csv")}
	page = {
		key
		for key, places in collect().items()
		if any(place.startswith("stempelwerk/public/js/billing/") for place in places)
	}
	assert page, "the collector found no text of the page"
	assert sorted(page - german) == []


@pytest.mark.parametrize("path", SOURCES, ids=lambda path: path.name)
def test_no_colour_and_no_browser_storage_of_its_own(path):
	source = path.read_text(encoding="utf-8")
	assert re.findall(r"#[0-9a-fA-F]{3,8}\b", source) == []
	assert re.findall(r"\b(?:rgb|rgba|hsl|hsla)\(", source) == []
	assert re.findall(r"\b(?:localStorage|sessionStorage|indexedDB)\b", source) == []


# The custom properties of the page's own: the easing and the three durations of design.md, which motion.js sets
# on the page's root element for every component to read. Each holds a timing, never a colour.
TIMINGS = frozenset(
	{
		"--stempelwerk-billing-ease",
		"--stempelwerk-billing-duration-short",
		"--stempelwerk-billing-duration-medium",
		"--stempelwerk-billing-duration-long",
	}
)


def test_motion_sets_exactly_the_timings_of_the_page():
	source = (PAGE / "motion.js").read_text(encoding="utf-8")
	named = set(re.findall(r"(--stempelwerk-billing-[\w-]+)", source))
	assert named == {"--stempelwerk-billing-ease", "--stempelwerk-billing-duration-"}
	assert re.search(r"DURATIONS = Object\.freeze\(\{ short: 120, medium: 180, long: 240 \}\);", source)


@pytest.mark.parametrize("path", SOURCES, ids=lambda path: path.name)
def test_only_the_desks_custom_properties(path):
	source = path.read_text(encoding="utf-8")
	used = set(re.findall(r"var\((--[\w-]+)", source))
	own = set(re.findall(r"^\s*(--[\w-]+):", source, re.MULTILINE))
	assert sorted(used - DESK_PROPERTIES - own - TIMINGS) == []
	assert sorted(own - TIMINGS) == []


def test_the_tools_of_the_harness_are_pinned_to_frappes():
	package = json.loads((HARNESS / "package.json").read_text(encoding="utf-8"))
	assert package["devDependencies"] == FRAPPE_TOOLS | HARNESS_TOOLS
	assert "dependencies" not in package
	assert (HARNESS / "bun.lock").is_file()
	ignored = (APP.parent / ".gitignore").read_text(encoding="utf-8").splitlines()
	assert {"node_modules/", "dist/"} <= set(ignored)
