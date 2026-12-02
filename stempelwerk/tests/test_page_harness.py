"""The harness of the import overview held to the server's contract, read from its files without a bench and without
bun. The page and its tests are built against `stempelwerk/tests/page_harness/contract.json`, a copy of
api_contract.describe(): the table of methods of the page's API module, the states and the limits of its route and
the keys of its example answers are compared with that file by the tests of the harness. This module holds the copy
to the contract itself, so a method renamed or a key added on the server fails here until the copy is written again
and the page follows. It also holds the tools of the harness to exact versions."""

import json
import re

from stempelwerk import api_contract
from stempelwerk.tests.translation_sources import APP

HARNESS = APP / "tests" / "page_harness"
EXACT = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")


def test_the_copy_of_the_contract_is_the_contract():
	# Written again with:
	# python -c "import json; from stempelwerk import api_contract;
	#   print(json.dumps(api_contract.describe(), indent='\t', ensure_ascii=False))" > contract.json
	copy = json.loads((HARNESS / "contract.json").read_text(encoding="utf-8"))
	assert copy == json.loads(json.dumps(api_contract.describe()))


def test_every_tool_of_the_harness_is_pinned_to_one_version_and_locked():
	package = json.loads((HARNESS / "package.json").read_text(encoding="utf-8"))
	tools = package["devDependencies"]
	assert set(package) & {"dependencies", "peerDependencies", "optionalDependencies"} == set()
	assert tools and [name for name, version in tools.items() if not EXACT.fullmatch(version)] == []
	lock = (HARNESS / "bun.lock").read_text(encoding="utf-8")
	assert [name for name, version in tools.items() if f'"{name}@{version}"' not in lock] == []
