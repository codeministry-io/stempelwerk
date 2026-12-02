"""The example data of the billing harness cannot drift from the server's answers.

tests/billing_harness/fixtures.json is what the stand-in server answers the billing page with in the browser. It is
built by billing_fixtures.py with the app's own serialisers; these tests hold the committed file to that build and
its keys to the contract, so a serialiser that changes shape fails here before the harness shows a page the real
server could never produce."""

import json
import re
from pathlib import Path

from stempelwerk import api_contract
from stempelwerk.tests import billing_fixtures

DATA = json.loads(billing_fixtures.FILE.read_text(encoding="utf-8"))
FETCH_LOG = Path(__file__).parents[1] / "stempelwerk" / "doctype" / "kimai_fetch_log" / "kimai_fetch_log.py"


def test_the_committed_data_is_what_the_serialisers_build_now():
	assert billing_fixtures.FILE.read_text(encoding="utf-8") == billing_fixtures.text()


def test_every_world_and_rule_has_an_overview_and_every_customer_a_preview_per_rule_and_grouping():
	rules = {"none", "6", "15"}
	groupings = {"project", "activity", "project_activity", "entry"}
	assert set(DATA["overview"]) == set(billing_fixtures.WORLDS)
	for by_rule in DATA["overview"].values():
		assert set(by_rule) == rules
	for variants in [
		*DATA["previews"].values(),
		{"empty": DATA["nothing_open"]},
		{"unassigned": DATA["unassigned"]},
	]:
		for by_rule in variants.values():
			assert set(by_rule) == rules
			assert all(set(by_grouping) == groupings for by_grouping in by_rule.values())


def test_the_example_covers_every_state_the_page_shows():
	base = DATA["overview"]["base"]["15"]
	statuses = {row["status"] for row in base["customers"]}
	assert statuses == {"ready", "blocked", "nothing_open"}
	assert base["unassigned"]["entries"] and base["unassigned_counts"]["conflict"] and base["unreadable"]
	left_out = [
		value
		for variants in DATA["previews"].values()
		for value in variants["base"]["15"]["project"]["left_out"]
	]
	assert {value["reason"] for value in left_out} >= {"unmapped", "excluded"}
	assert any(value["missing_parts"] for value in left_out)
	entries = [
		value
		for variants in DATA["previews"].values()
		for value in variants["base"]["15"]["project"]["entries"]
	]
	assert any(value["duration"]["difference"] for value in entries)
	assert set(DATA["batch_status"]) == {"running", "finished", "finished_with_errors"}
	assert DATA["fetch_status"]["partial"]["last_run"]["status"] == "partial"


def test_the_hand_built_answers_have_the_keys_of_the_contract():
	counters = re.search(
		r"COUNTER_FIELDS = \{(.*?)\}", FETCH_LOG.read_text(encoding="utf-8"), re.DOTALL
	).group(1)
	for answer in DATA["fetch_status"].values():
		assert tuple(answer["last_run"]) == api_contract.LAST_RUN_KEYS
		assert list(answer["last_run"]["counts"]) == re.findall(r'"(\w+)":', counters)
	for status in DATA["batch_status"].values():
		assert tuple(status["run"]) == api_contract.RUN_KEYS
		assert all(tuple(row) == api_contract.OUTCOME_KEYS for row in status["customers"])
		assert tuple(status["currency"]) == api_contract.CURRENCY_KEYS
	assert all(tuple(row) == api_contract.RUN_LIST_KEYS for row in DATA["batch_runs"]["runs"])
	assert tuple(DATA["currency"]) == api_contract.CURRENCY_KEYS
