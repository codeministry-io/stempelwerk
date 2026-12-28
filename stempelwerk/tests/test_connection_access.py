"""No code of the app reaches the data of the connections without naming one. Read from the syntax trees, without a
bench: a lookup that forgets the company would find the rows of every company and still pass a test with one."""

import ast
import inspect
from pathlib import Path

import pytest

from stempelwerk.kimai import site
from stempelwerk.mapping import site as mapping_site

APP = Path(__file__).resolve().parents[1]
PACKAGES = ("kimai", "mapping", "sync", "overview")
# What limits a lookup to one connection: the company, the id of the connection, a key that holds one, or the name of
# the one document.
LIMITS = {
	"company",
	"connection_id",
	"mapping_key",
	"release_key",
	"name",
	"COMPANY",
	"ENTRY_KEY",
	"instance_id",
}
READS = {"get_all", "get_list", "exists", "get_value", "get_values", "count", "delete"}
OWNED = {"Kimai Mapping", "Kimai Sync Item", "Kimai Fetch Log", "Kimai Sync Log", "Stempelwerk Release"}


def sources():
	for package in PACKAGES:
		for path in sorted((APP / package).rglob("*.py")):
			yield path, ast.parse(path.read_text(encoding="utf-8"))


def constants(tree: ast.Module) -> dict[str, str]:
	return {
		target.id: node.value.value
		for node in tree.body
		if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
		for target in node.targets
		if isinstance(target, ast.Name)
	}


def unlimited(tree: ast.Module) -> list[int]:
	"""The lines of the lookups in a DocType of the connections whose filters are written out and name none."""
	known, found = constants(tree), []
	for node in ast.walk(tree):
		if not (
			isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in READS
		):
			continue
		if not node.args:
			continue
		first = node.args[0]
		doctype = first.value if isinstance(first, ast.Constant) else known.get(getattr(first, "id", None))
		if doctype not in OWNED:
			continue
		filters = next((one.value for one in node.keywords if one.arg == "filters"), None)
		if filters is None and len(node.args) > 1:
			filters = node.args[1]
		if filters is None:
			found.append(node.lineno)
		elif isinstance(filters, ast.Dict):
			names = {
				key.value if isinstance(key, ast.Constant) else getattr(key, "id", None)
				for key in filters.keys
			}
			# A dict that takes another one in (**) is limited there.
			if not names & LIMITS and None not in names:
				found.append(node.lineno)
	return found


# The guard that asks whether any row of the site still waits for its connection is about all of them on purpose.
ABOUT_ALL = {("kimai/site.py", "migration_pending")}


def test_every_lookup_names_the_connection():
	found = []
	for path, tree in sources():
		name = path.relative_to(APP).as_posix()
		tree.body = [node for node in tree.body if (name, getattr(node, "name", None)) not in ABOUT_ALL]
		found += [f"{name}:{line}" for line in unlimited(tree)]
	assert found == []


def test_the_old_settings_have_no_reader():
	for path, tree in sources():
		texts = {
			node.value
			for node in ast.walk(tree)
			if isinstance(node, ast.Constant) and isinstance(node.value, str)
		}
		assert "Stempelwerk Settings" not in texts, path
		assert not [
			node for node in ast.walk(tree) if getattr(node, "attr", None) in {"get_single", "SETTINGS"}
		], path


@pytest.mark.parametrize(
	"function",
	[
		site.connection,
		site.client,
		site.siblings,
		site.shared_customers,
		site.sync_on,
		site.sync_action,
		site.released,
		mapping_site.mapping_table,
	],
)
def test_the_company_has_no_default(function):
	assert inspect.signature(function).parameters["company"].default is inspect.Parameter.empty


@pytest.mark.parametrize(
	("source", "lines"),
	[
		('frappe.get_all("Kimai Mapping", filters={"kind": "Customer"})', [1]),
		('frappe.get_all("Kimai Mapping")', [1]),
		('D = "Stempelwerk Release"\nfrappe.db.exists(D, {"reference_name": name})', [2]),
		('frappe.db.exists("Kimai Mapping", {"company": company, "kind": kind})', []),
		('frappe.db.exists("Kimai Mapping", {**own, "kind": kind})', []),
		('frappe.db.get_value("Kimai Mapping", name, "target")', []),
		('frappe.get_all("Customer")', []),
	],
)
def test_the_rule_can_fail(source, lines):
	assert unlimited(ast.parse(source)) == lines
