"""The rules of the Stempelwerk Settings, checked without a bench, and the DocType file they belong to: which values
are required once fetching is switched on, how the Kimai address is cleaned up, and the closed set of intervals."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from stempelwerk import settings_rules
from stempelwerk.settings_rules import (
	DEFAULT_INTERVAL,
	DUE_TOLERANCE,
	INTERVAL_LENGTHS,
	MARK_AFTER_IMPORT,
	RELEASE_ON_DELETE,
	SCHEDULER_STEP,
	SWITCHES,
	TOKEN_CHARACTERS,
	Checked,
	FetchInterval,
	Problem,
	check,
	is_due,
	is_kept_token,
	same_origin,
	switch_on,
)

DOCTYPE_FILE = (
	Path(__file__).resolve().parents[1]
	/ "stempelwerk"
	/ "doctype"
	/ "stempelwerk_settings"
	/ "stempelwerk_settings.json"
)

# Settings that are complete: every test changes one value of these.
COMPLETE = {
	"enabled": True,
	"address": "https://kimai.example.com",
	"token": "invented-token-1234",
	"start_date": "2026-01-01",
	"interval": "Hourly",
}


def checked(**changes) -> Checked:
	return check(**{**COMPLETE, **changes})


@pytest.fixture(scope="module")
def doctype() -> dict:
	return json.loads(DOCTYPE_FILE.read_text(encoding="utf-8"))


def fields_of(doctype: dict) -> dict[str, dict]:
	return {field["fieldname"]: field for field in doctype["fields"]}


# --- the closed set of intervals ------------------------------------------------------------------------------


def test_the_intervals_are_exactly_four_and_their_values_never_change():
	assert [interval.value for interval in FetchInterval] == [
		"Every 15 minutes",
		"Hourly",
		"Every 6 hours",
		"Daily",
	]
	assert DEFAULT_INTERVAL is FetchInterval.HOURLY


@pytest.mark.parametrize("interval", [interval.value for interval in FetchInterval])
def test_every_interval_of_the_set_is_accepted(interval):
	assert checked(interval=interval).problems == ()


@pytest.mark.parametrize("interval", ["", None, "hourly", "Weekly", " Hourly", 60])
def test_an_interval_outside_the_set_is_refused_even_when_fetching_is_off(interval):
	assert checked(interval=interval).problems == (Problem.INTERVAL_UNKNOWN,)
	assert checked(enabled=False, interval=interval).problems == (Problem.INTERVAL_UNKNOWN,)


# --- complete and switched-off settings -----------------------------------------------------------------------


def test_complete_settings_pass_with_the_address_kept():
	assert checked() == Checked(address="https://kimai.example.com", problems=())


def test_switched_off_settings_may_be_empty_so_they_can_be_filled_in_steps():
	result = check(enabled=False, address=None, token=None, start_date=None, interval="Daily")
	assert result == Checked(address="", problems=())


# --- required once fetching is switched on --------------------------------------------------------------------


@pytest.mark.parametrize(
	("field", "value", "problem"),
	[
		("address", None, Problem.ADDRESS_MISSING),
		("address", "", Problem.ADDRESS_MISSING),
		("address", "   ", Problem.ADDRESS_MISSING),
		("token", None, Problem.TOKEN_MISSING),
		("token", "", Problem.TOKEN_MISSING),
		("token", " \t", Problem.TOKEN_MISSING),
		("start_date", None, Problem.START_DATE_MISSING),
		("start_date", "", Problem.START_DATE_MISSING),
	],
)
def test_each_required_value_is_named_when_it_is_missing(field, value, problem):
	assert checked(**{field: value}).problems == (problem,)


def test_every_missing_value_is_named_in_the_order_of_the_form():
	result = checked(address="", token="", start_date=None, interval="x")
	assert result.problems == (
		Problem.ADDRESS_MISSING,
		Problem.TOKEN_MISSING,
		Problem.INTERVAL_UNKNOWN,
		Problem.START_DATE_MISSING,
	)


def test_a_masked_token_counts_as_given():
	"""Frappe hands a saved password back as asterisks; the token itself stays in its encrypted store."""
	assert checked(token="*******").problems == ()


# --- the address ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
	("pasted", "kept"),
	[
		("https://kimai.example.com/api", "https://kimai.example.com"),
		("https://kimai.example.com/api/", "https://kimai.example.com"),
		("  https://kimai.example.com/  ", "https://kimai.example.com"),
		("https://example.com/kimai/api", "https://example.com/kimai"),
		("https://example.com/kimai-api", "https://example.com/kimai-api"),
	],
)
def test_the_address_is_kept_without_a_pasted_api_suffix_or_trailing_slash(pasted, kept):
	assert checked(address=pasted) == Checked(address=kept, problems=())


def test_the_address_is_cleaned_up_even_when_fetching_is_off():
	assert checked(enabled=False, address="https://kimai.example.com/api/").address == (
		"https://kimai.example.com"
	)


@pytest.mark.parametrize(
	"address",
	[
		"kimai.example.com",
		"ftp://kimai.example.com",
		"https://user:secret@kimai.example.com",
		"https://kimai.example.com/?page=1",
		"https://kimai.example.com:99999",
	],
)
def test_an_address_that_is_no_plain_web_address_is_refused_and_not_kept(address):
	assert checked(address=address) == Checked(address=address.strip(), problems=(Problem.ADDRESS_INVALID,))
	assert checked(enabled=False, address=address).problems == (Problem.ADDRESS_INVALID,)


@pytest.mark.parametrize("address", ["http://kimai.example.com", " http://192.0.2.10:8001/api/ "])
def test_plain_http_to_another_machine_is_refused_on_save(address):
	# The same rule the client applies before its first request (client.is_secure_address), so the form refuses
	# what "Check Connection" and every fetch would refuse later.
	assert checked(address=address).problems == (Problem.ADDRESS_INSECURE,)
	assert checked(enabled=False, address=address).problems == (Problem.ADDRESS_INSECURE,)


@pytest.mark.parametrize(
	("address", "kept"),
	[
		("http://localhost:8001/", "http://localhost:8001"),
		("http://127.0.0.1/kimai", "http://127.0.0.1/kimai"),
	],
)
def test_plain_http_on_this_machine_is_accepted(address, kept):
	assert checked(address=address) == Checked(address=kept, problems=())


def test_the_problems_are_stable_strings_for_the_controller_and_the_log():
	assert {problem.value for problem in Problem} == {
		"address_missing",
		"address_invalid",
		"address_insecure",
		"token_missing",
		"new_address_needs_token",
		"stored_token_needs_address",
		"token_invalid",
		"interval_unknown",
		"start_date_missing",
		"sync_mode_unknown",
		"sync_needs_connection",
	}


# --- the DocType file -----------------------------------------------------------------------------------------


def test_the_doctype_is_the_single_settings_document_of_the_module(doctype):
	assert {key: doctype[key] for key in ("doctype", "name", "module", "issingle")} == {
		"doctype": "DocType",
		"name": "Stempelwerk Settings",
		"module": "Stempelwerk",
		"issingle": 1,
	}
	assert doctype["description"]


def test_the_fields_are_the_settings_of_the_feature_in_the_order_of_the_form(doctype):
	values = [
		(field["fieldname"], field["fieldtype"], field.get("options"))
		for field in doctype["fields"]
		if field["fieldtype"] not in {"Tab Break", "Section Break", "Column Break"}
	]
	assert values == [
		("enabled", "Check", None),
		("kimai_url", "Data", None),
		("api_token", "Password", None),
		("fetch_interval", "Select", "\n".join(interval.value for interval in FetchInterval)),
		("start_date", "Date", None),
		("company", "Link", "Company"),
		("require_employee_mapping", "Check", None),
		("mark_after_import", "Check", None),
		("release_on_delete", "Check", None),
		("sync_customers", "Select", "Off\nReleased only\nAll"),
		("sync_create", "Check", None),
		("sync_projects", "Select", "Off\nReleased only\nAll"),
		("sync_update", "Check", None),
		("sync_activity_types", "Select", "Off\nReleased only\nAll"),
		("sync_hide", "Check", None),
		# Shows what the app says about itself; it holds no value and is no setting.
		("about_html", "HTML", None),
	]
	assert doctype["field_order"] == [field["fieldname"] for field in doctype["fields"]]


def test_the_form_has_four_tabs_and_each_section_stands_in_its_own(doctype):
	# Frappe puts a tab "Details" before a form that does not begin with a Tab Break (render in
	# frappe/public/js/frappe/form/layout.js at v16.61.0).
	assert doctype["fields"][0]["fieldtype"] == "Tab Break"
	tabs = []
	for field in doctype["fields"]:
		if field["fieldtype"] == "Tab Break":
			tabs.append((field["fieldname"], field["label"], []))
		elif field["fieldtype"] in {"Section Break", "HTML"}:
			tabs[-1][2].append(field["fieldname"])
	assert tabs == [
		("tab_connection", "Connection", ["section_connection", "section_fetching"]),
		(
			"tab_timesheets",
			"Timesheets",
			["section_timesheets", "section_employees", "section_kimai_actions"],
		),
		("tab_master_data_sync", "Master data sync", ["section_master_data_sync"]),
		("tab_about", "About Stempelwerk", ["about_html"]),
	]


def test_the_defaults_are_off_hourly_today_and_mapping_required(doctype):
	fields = fields_of(doctype)
	assert fields["enabled"]["default"] == "0"
	assert fields["fetch_interval"]["default"] == DEFAULT_INTERVAL.value
	assert fields["start_date"]["default"] == "Today"
	assert fields["require_employee_mapping"]["default"] == "1"


def test_the_actions_in_kimai_are_their_own_section_at_the_end_of_their_tab_and_ticked_as_shipped(doctype):
	start = doctype["field_order"].index("section_kimai_actions")
	assert [
		(field["fieldname"], field["fieldtype"], field.get("label"))
		for field in doctype["fields"][start : start + 4]
	] == [
		("section_kimai_actions", "Section Break", "Actions in Kimai"),
		(MARK_AFTER_IMPORT, "Check", "Mark entries as exported after import"),
		("column_break_kimai_actions", "Column Break", None),
		(RELEASE_ON_DELETE, "Check", "Release the mark when a Timesheet is deleted"),
	]
	assert doctype["fields"][start + 4]["fieldtype"] == "Tab Break"
	fields = fields_of(doctype)
	assert SWITCHES == (MARK_AFTER_IMPORT, RELEASE_ON_DELETE)
	assert [fields[name]["default"] for name in SWITCHES] == ["1", "1"]


@pytest.mark.parametrize("stored", [None, "1", 1, True, " 1 "])
def test_a_switch_is_on_when_it_is_ticked_or_was_never_stored(stored):
	assert switch_on(stored)


@pytest.mark.parametrize("stored", ["0", 0, False, " 0 "])
def test_a_switch_is_off_only_when_it_was_stored_unticked(stored):
	assert not switch_on(stored)


# --- the master data sync -------------------------------------------------------------------------------------

SYNC_FIELDS = ("sync_customers", "sync_projects", "sync_activity_types")


def test_the_master_data_sync_is_a_section_with_one_mode_per_kind_shipped_off(doctype):
	names = [field["fieldname"] for field in doctype["fields"]]
	start = names.index("section_master_data_sync")
	assert [
		(field["fieldname"], field["fieldtype"], field.get("label"))
		for field in doctype["fields"][start : start + 9]
	] == [
		("section_master_data_sync", "Section Break", "Master data sync"),
		("sync_customers", "Select", "Customers"),
		("sync_create", "Check", "Create in Kimai"),
		("column_break_sync_projects", "Column Break", None),
		("sync_projects", "Select", "Projects"),
		("sync_update", "Check", "Change in Kimai"),
		("column_break_sync_activity_types", "Column Break", None),
		("sync_activity_types", "Select", "Activity types"),
		("sync_hide", "Check", "Hide and show in Kimai"),
	]
	fields = fields_of(doctype)
	assert [fields[name]["default"] for name in SYNC_FIELDS] == ["Off", "Off", "Off"]
	assert doctype["fields"][start + 9]["fieldtype"] == "Tab Break"


def test_the_modes_are_exactly_three_and_each_kind_has_its_field():
	assert [mode.value for mode in settings_rules.SyncMode] == ["Off", "Released only", "All"]
	assert dict(settings_rules.SYNC_SWITCHES) == {
		"Customer": "sync_customers",
		"Project": "sync_projects",
		"Activity Type": "sync_activity_types",
	}
	with pytest.raises(TypeError):
		settings_rules.SYNC_SWITCHES["Employee"] = "sync_employees"


@pytest.mark.parametrize("stored", ["Off", "Released only", "All"])
def test_a_stored_mode_is_read_as_it_is(stored):
	assert settings_rules.sync_mode(stored) is settings_rules.SyncMode(stored)


@pytest.mark.parametrize("stored", [None, "", "all", " All ", "On", "1", 1, True, ["All"], {"All": 1}])
def test_a_value_that_is_no_mode_or_was_never_stored_is_off(stored):
	assert settings_rules.sync_mode(stored) is settings_rules.SyncMode.OFF


def test_only_the_mode_all_notes_a_record_whose_release_is_not_named():
	assert settings_rules.sync_notes("All") is True
	for stored in ("Off", "Released only", None, "", "On", 1, ["All"]):
		assert settings_rules.sync_notes(stored) is False, stored


@pytest.mark.parametrize("released", [1, "1", True])
def test_released_only_notes_a_record_whose_release_is_ticked(released):
	assert settings_rules.sync_notes("Released only", released) is True


@pytest.mark.parametrize("released", [0, "0", False, None, "", "yes", 2, [1]])
def test_released_only_notes_no_record_whose_release_is_not_exactly_a_tick(released):
	assert settings_rules.sync_notes("Released only", released) is False


@pytest.mark.parametrize("released", [0, 1, None])
def test_all_notes_every_record_and_off_none_whatever_its_release(released):
	assert settings_rules.sync_notes("All", released) is True
	for stored in ("Off", None, "", "On", 1, ["All"]):
		assert settings_rules.sync_notes(stored, released) is False, stored


def test_settings_checked_without_the_modes_are_judged_as_before():
	assert checked().problems == ()


@pytest.mark.parametrize("modes", [("Off", "Off", "Off"), ("All", "Released only", "Off"), (None, "", "All")])
def test_modes_of_the_set_and_modes_not_stored_yet_are_accepted(modes):
	assert checked(sync_modes=modes).problems == ()
	assert checked(enabled=False, sync_modes=modes).problems == ()


@pytest.mark.parametrize("mode", ["On", "all", " All", 1, True, ["All"]])
def test_a_mode_outside_the_set_is_refused_once(mode):
	assert checked(sync_modes=("Off", mode, mode)).problems == (Problem.SYNC_MODE_UNKNOWN,)


@pytest.mark.parametrize("mode", ["All", "Released only"])
@pytest.mark.parametrize("missing", [{"address": None}, {"token": None}, {"address": " ", "token": ""}])
def test_a_kind_switched_on_needs_the_address_and_the_token_while_fetching_is_off(mode, missing):
	problems = checked(enabled=False, sync_modes=("Off", mode, "Off"), **missing).problems
	assert problems == (Problem.SYNC_NEEDS_CONNECTION,)


@pytest.mark.parametrize("missing", [{"address": None}, {"token": None}])
def test_every_kind_off_needs_no_connection_while_fetching_is_off(missing):
	assert checked(enabled=False, sync_modes=("Off", None, ""), **missing).problems == ()


def test_with_fetching_on_the_missing_connection_is_named_once_by_the_problems_of_the_fetch():
	problems = checked(address=None, token=None, sync_modes=("All", "All", "All")).problems
	assert problems == (Problem.ADDRESS_MISSING, Problem.TOKEN_MISSING)


def test_a_kind_switched_on_with_an_address_that_cannot_be_read_names_the_address_only():
	problems = checked(enabled=False, address="kimai.example.com", sync_modes=("All",)).problems
	assert problems == (Problem.ADDRESS_INVALID,)


def test_the_form_marks_what_the_rules_require_once_fetching_is_on(doctype):
	fields = fields_of(doctype)
	required = {name for name, field in fields.items() if field.get("mandatory_depends_on")}
	assert required == {"kimai_url", "api_token", "start_date"}
	assert {fields[name]["mandatory_depends_on"] for name in required} == {"eval:doc.enabled"}
	assert fields["fetch_interval"]["reqd"] == 1


def test_every_field_tells_the_bookkeeper_what_it_does_and_breaks_carry_no_text_but_a_title(doctype):
	for field in doctype["fields"]:
		if field["fieldtype"] == "Column Break":
			assert "label" not in field, field["fieldname"]
		elif field["fieldtype"] in {"Tab Break", "Section Break"}:
			assert field["label"], field["fieldname"]
			assert "description" not in field, field["fieldname"]
		elif field["fieldname"] == "about_html":
			# Nothing to fill in, so nothing to describe; the server sends what it shows with the document.
			assert set(field) == {"fieldname", "fieldtype", "label"}
		else:
			assert field["label"] and field["description"], field["fieldname"]


def test_only_the_system_manager_and_the_accounts_manager_may_read_and_change_a_connection_and_nobody_the_old_settings(
	doctype,
):
	path = DOCTYPE_FILE.parents[1] / "kimai_connection" / "kimai_connection.json"
	held = {row["role"]: row for row in json.loads(path.read_text(encoding="utf-8"))["permissions"]}
	assert set(held) == {"System Manager", "Accounts Manager"}
	assert all(row["read"] == row["write"] == 1 for row in held.values())
	# With an empty list Frappe would give the System Manager every right (frappe/core/doctype/doctype/doctype.py:196-207
	# at v16.68.0), so one row stands there for the role no person is given.
	assert doctype["permissions"] == [{"role": "Administrator", "read": 1}]


# --- whether a scheduled fetch is due ----------------------------------------------------------------------------

NOW = datetime(2026, 11, 2, 11, 0, 10, tzinfo=UTC)


def test_every_interval_has_a_length_and_the_scheduler_step_is_the_shortest():
	assert set(INTERVAL_LENGTHS) == set(FetchInterval)
	assert min(INTERVAL_LENGTHS.values()) == SCHEDULER_STEP == timedelta(minutes=15)
	assert INTERVAL_LENGTHS[FetchInterval.HOURLY] == timedelta(hours=1)
	assert INTERVAL_LENGTHS[FetchInterval.EVERY_6_HOURS] == timedelta(hours=6)
	assert INTERVAL_LENGTHS[FetchInterval.DAILY] == timedelta(days=1)


def test_the_tolerance_is_half_a_scheduler_step():
	# Less than a step, so a run is never taken twice within one step; enough for a run that started late.
	assert timedelta(minutes=7, seconds=30) == DUE_TOLERANCE


@pytest.mark.parametrize("interval", list(FetchInterval))
def test_the_first_run_is_always_due(interval):
	assert is_due(interval, None, NOW)


@pytest.mark.parametrize("interval", list(FetchInterval))
def test_a_run_is_due_once_its_interval_has_passed(interval):
	assert is_due(interval, NOW - INTERVAL_LENGTHS[interval], NOW)
	assert is_due(interval, NOW - INTERVAL_LENGTHS[interval] - timedelta(hours=3), NOW)


@pytest.mark.parametrize("interval", list(FetchInterval))
def test_a_run_is_not_due_well_before_its_interval_has_passed(interval):
	assert not is_due(interval, NOW, NOW)
	assert not is_due(interval, NOW - INTERVAL_LENGTHS[interval] + DUE_TOLERANCE + timedelta(seconds=1), NOW)


def test_an_hourly_run_whose_last_start_was_late_is_not_pushed_back_a_whole_hour():
	# The last run started four minutes after its slot; the next slot comes 56 minutes later and still runs.
	last = datetime(2026, 11, 2, 10, 4, 0, tzinfo=UTC)
	assert is_due(FetchInterval.HOURLY, last, NOW)
	# A few seconds early counts as on time too.
	assert is_due(FetchInterval.HOURLY, NOW - timedelta(minutes=59, seconds=55), NOW)


def test_the_edge_of_the_tolerance_is_due():
	assert is_due(FetchInterval.HOURLY, NOW - timedelta(hours=1) + DUE_TOLERANCE, NOW)


def test_every_scheduler_step_runs_at_the_shortest_interval():
	assert is_due(FetchInterval.EVERY_15_MINUTES, NOW - timedelta(minutes=14), NOW)
	assert not is_due(FetchInterval.EVERY_15_MINUTES, NOW - timedelta(minutes=7), NOW)


def test_a_last_start_slightly_in_the_future_counts_as_just_run():
	# Two servers whose clocks differ by a minute must not fetch twice.
	assert not is_due(FetchInterval.EVERY_15_MINUTES, NOW + timedelta(minutes=1), NOW)


def test_a_last_start_far_in_the_future_does_not_block_the_fetch():
	# A clock that was set wrong once would otherwise stop every fetch until the wrong time is reached.
	assert is_due(FetchInterval.DAILY, NOW + DUE_TOLERANCE + timedelta(seconds=1), NOW)
	assert is_due(FetchInterval.HOURLY, NOW + timedelta(days=400), NOW)


@pytest.mark.parametrize("interval", [None, "", "Weekly", ["Hourly"], 60])
def test_an_unknown_interval_is_due_so_the_run_records_the_refusal(interval):
	# The run refuses settings with an unknown interval and writes that to the fetch log, where a person sees it;
	# skipping the run here would stop fetching without a trace.
	assert is_due(interval, NOW, NOW)


def test_the_stored_value_of_an_interval_is_accepted_as_text():
	assert not is_due("Daily", NOW - timedelta(hours=23), NOW)
	assert is_due("Daily", NOW - timedelta(hours=23, minutes=53), NOW)


# --- a new server needs a new token ---------------------------------------------------------------------------


@pytest.mark.parametrize(
	("stored", "new"),
	[
		("https://kimai.example.com", "https://kimai.example.com"),
		("https://kimai.example.com", "https://kimai.example.com/"),
		("https://kimai.example.com", "HTTPS://Kimai.Example.COM"),
		("https://kimai.example.com", "https://kimai.example.com:443"),
		("http://localhost", "http://localhost:80"),
		("https://kimai.example.com:8443", "https://kimai.example.com:8443/kimai"),
		("https://kimai.example.com/old", "https://kimai.example.com/new/path"),
	],
)
def test_the_same_scheme_host_and_port_are_the_same_origin(stored, new):
	assert same_origin(stored, new) is True


@pytest.mark.parametrize(
	("stored", "new"),
	[
		("https://kimai.example.com", "https://other.example.com"),
		("https://kimai.example.com", "http://kimai.example.com"),
		("https://kimai.example.com", "https://kimai.example.com:8443"),
		("https://kimai.example.com:8443", "https://kimai.example.com"),
		("https://kimai.example.com", "https://kimai.example.com.attacker.example.com"),
		# An address that cannot be read is never the same origin: the token is kept only when it surely stays.
		("https://kimai.example.com", "https://kimai.example.com:99999"),
		("https://kimai.example.com", "ftp://kimai.example.com"),
		("https://kimai.example.com", "https://"),
		("https://kimai.example.com", None),
		(None, "https://kimai.example.com"),
		("", ""),
	],
)
def test_another_scheme_host_or_port_or_an_unreadable_address_is_another_origin(stored, new):
	assert same_origin(stored, new) is False


@pytest.mark.parametrize(
	("token", "kept"), [("*****", True), ("*", True), ("", False), (None, False), ("ab*", False)]
)
def test_only_frappes_mask_is_the_kept_token(token, kept):
	assert is_kept_token(token) is kept


def test_a_new_server_with_the_kept_token_is_refused_whether_fetching_is_on_or_off():
	for enabled in (True, False):
		result = checked(
			enabled=enabled,
			address="https://other.example.com",
			token="********",
			stored_address="https://kimai.example.com",
		)
		assert result.problems == (Problem.NEW_ADDRESS_NEEDS_TOKEN,)


def test_a_new_server_with_a_new_token_is_accepted():
	assert (
		checked(address="https://other.example.com", stored_address="https://kimai.example.com").problems
		== ()
	)


def test_a_new_server_with_the_token_removed_is_accepted_while_switched_off():
	"""Frappe deletes a password the form sends empty (Document._save_passwords), so no token is left to send."""
	result = checked(
		enabled=False,
		address="https://other.example.com",
		token="",
		stored_address="https://kimai.example.com",
	)
	assert result.problems == ()


def test_a_new_path_on_the_same_server_keeps_the_token():
	result = checked(
		address="https://kimai.example.com/kimai/", token="****", stored_address="https://kimai.example.com"
	)
	assert result == Checked(address="https://kimai.example.com/kimai", problems=())


def test_a_first_address_with_a_typed_token_is_accepted():
	assert checked(token="invented-token", stored_address=None).problems == ()
	assert checked(token="invented-token", stored_address="").problems == ()


def test_a_kept_token_never_follows_to_an_address_after_an_empty_one():
	# Emptying the address first and naming another server in a second save must not carry the stored token
	# along: the token was stored for a server, and an empty address is none. No server was stored, so the
	# problem is its own and does not speak of another server.
	for stored in (None, "", "   "):
		assert checked(token="****", stored_address=stored).problems == (Problem.STORED_TOKEN_NEEDS_ADDRESS,)


def test_a_first_setup_in_two_saves_needs_the_token_again_with_the_address():
	# The token saved first while switched off, the address entered in a later save: the stored token was saved
	# for no address, so it is not sent to the one named now, whether fetching is switched on with it or not.
	for enabled in (True, False):
		result = checked(enabled=enabled, token="********", stored_address=None)
		assert result.problems == (Problem.STORED_TOKEN_NEEDS_ADDRESS,)
		assert Problem.NEW_ADDRESS_NEEDS_TOKEN not in result.problems


def test_a_stored_server_with_the_kept_token_is_still_named_as_another_server():
	result = checked(
		token="****", address="https://other.example.com", stored_address="https://kimai.example.com"
	)
	assert result.problems == (Problem.NEW_ADDRESS_NEEDS_TOKEN,)


@pytest.mark.parametrize(
	"token",
	[
		"***<x>",
		"*<script>a</script>",
		"<b>*</b>",
		"****>",
		"invented*token",
		"invented token",
		"invented\u00a0token",
		'invented"token',
	],
)
def test_a_token_with_a_character_no_kimai_token_has_is_refused(token):
	# Frappe cleans markup out of a text before it stores it, so asterisks followed by a tag would arrive in its
	# store as asterisks alone, which keeps the stored token: such a value must never pass as a typed token.
	for stored in ("https://kimai.example.com", None, ""):
		result = checked(token=token, address="https://other.example.com", stored_address=stored)
		assert Problem.TOKEN_INVALID in result.problems
	saved = "https://kimai.example.com"
	assert Problem.TOKEN_INVALID in checked(token=token, stored_address=saved).problems
	assert Problem.TOKEN_INVALID in checked(enabled=False, token=token, stored_address=saved).problems


@pytest.mark.parametrize("token", ["***<x>", "invented<token>", "invented token", "inventedétoken"])
def test_a_read_never_refuses_a_stored_token_for_its_characters(token):
	# Read without a save (before a fetch), the token is the one Frappe stored: the character rule guards what a
	# save lets through and must not stop every fetch for a token saved earlier; the client checks what it sends.
	for enabled in (True, False):
		assert Problem.TOKEN_INVALID not in checked(enabled=enabled, token=token).problems
	assert checked(token=token).problems == ()


@pytest.mark.parametrize(
	"token",
	[
		"invented-token-1234",
		"abc.DEF_ghi~jkl+mno/pqr=",
		" padded-token ",
		# The form of a token Kimai 2.74.0 creates: 25 lowercase hexadecimal digits.
		"0123456789abcdef012345678",
	],
)
def test_a_token_of_plain_characters_is_accepted(token):
	assert checked(token=token).problems == ()
	assert checked(token=token, stored_address="https://kimai.example.com").problems == ()


def test_every_character_of_a_kimai_token_is_a_token_character():
	# Kimai 2.74.0 creates a token as substr(bin2hex(random_bytes(100)), 0, 25) (ProfileController.php:190).
	assert set("0123456789abcdef") <= TOKEN_CHARACTERS


def test_no_character_that_frappes_cleaning_or_the_mask_could_turn_into_asterisks_is_a_token_character():
	assert not set("<>* \t\r\n\u00a0\"'&") & TOKEN_CHARACTERS


def test_the_mask_and_an_empty_token_are_no_invalid_token():
	saved = "https://kimai.example.com"
	assert Problem.TOKEN_INVALID not in checked(token="****", stored_address=saved).problems
	assert Problem.TOKEN_INVALID not in checked(enabled=False, token="", stored_address=saved).problems
	assert Problem.TOKEN_INVALID not in checked(enabled=False, token=None, stored_address=saved).problems


def test_a_token_that_is_no_text_counts_as_the_kept_one():
	# Frappe keeps the stored token for any value that is made of asterisks only when iterated, a JSON object
	# with the key "*" included, so only a typed text may go to a new server.
	for token in ({"*": 1}, ["*"], 1):
		result = checked(
			token=token, stored_address="https://kimai.example.com", address="https://other.example.com"
		)
		assert Problem.NEW_ADDRESS_NEEDS_TOKEN in result.problems


def test_an_invalid_new_address_is_named_once_and_not_as_a_new_server():
	result = checked(address="not an address", token="****", stored_address="https://kimai.example.com")
	assert result.problems == (Problem.ADDRESS_INVALID,)


def test_an_emptied_address_with_the_kept_token_is_no_new_server():
	result = checked(enabled=False, address="", token="****", stored_address="https://kimai.example.com")
	assert result.problems == ()


def test_the_new_server_problem_follows_the_token_in_the_order_of_the_form():
	members = list(Problem)
	assert members.index(Problem.NEW_ADDRESS_NEEDS_TOKEN) == members.index(Problem.TOKEN_MISSING) + 1
	assert (
		members.index(Problem.STORED_TOKEN_NEEDS_ADDRESS)
		== members.index(Problem.NEW_ADDRESS_NEEDS_TOKEN) + 1
	)


def test_the_actions_of_the_master_data_sync_are_three_switches_that_ship_ticked(doctype):
	fields = fields_of(doctype)
	assert settings_rules.SYNC_ACTIONS == ("sync_create", "sync_update", "sync_hide")
	assert [(fields[name]["fieldtype"], fields[name]["default"]) for name in settings_rules.SYNC_ACTIONS] == [
		("Check", "1")
	] * 3
	# Read like the switches of the section "Actions in Kimai": on unless someone saved it unticked.
	assert [switch_on(stored) for stored in (None, "1", "0")] == [True, True, False]
