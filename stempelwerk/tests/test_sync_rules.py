"""The rules of the master data sync, without a bench: what is sent to Kimai for a record of each kind, whether a
name fits Kimai, in which order the notes are worked off, the fingerprint of the sent values, which record of Kimai
a new record takes over instead of being created a second time, and which failure ends a run. All data is
invented."""

import dataclasses
import hashlib
import json

import pytest

from stempelwerk.sync import rules
from stempelwerk.sync.rules import Adoption, Kind, Payload, SyncRuleError

# --- the kinds ----------------------------------------------------------------------------------------------------


def test_the_kinds_are_those_of_a_note_and_are_stable():
	assert [kind.value for kind in Kind] == ["Customer", "Project", "Activity"]


def test_each_kind_names_its_doctype_of_erpnext():
	assert {kind: rules.doctype_of(kind) for kind in Kind} == {
		Kind.CUSTOMER: "Customer",
		Kind.PROJECT: "Project",
		Kind.ACTIVITY: "Activity Type",
	}
	assert rules.doctype_of("Activity") == "Activity Type"


@pytest.mark.parametrize("value", ["User", "customer", "", None, 3, ["Customer"]])
def test_a_value_that_is_no_kind_is_refused(value):
	with pytest.raises(SyncRuleError) as refused:
		rules.doctype_of(value)

	assert refused.value.code == rules.UNKNOWN_KIND


# --- whether a name fits Kimai ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
	("name", "expected"),
	[
		("Invented Customer Ltd", "Invented Customer Ltd"),
		("  Invented Padded Ltd \t\n", "Invented Padded Ltd"),
		("AB", "AB"),
		(" AB ", "AB"),
		("x" * 150, "x" * 150),
		("  " + "x" * 150 + "  ", "x" * 150),
		("Erfundene Bäckerei Müßig & Söhne", "Erfundene Bäckerei Müßig & Söhne"),
		("ÄÖ", "ÄÖ"),
		("Invented's Customer (North), No. 5", "Invented's Customer (North), No. 5"),
	],
)
def test_a_name_of_two_to_150_characters_fits_and_is_sent_trimmed(name, expected):
	assert rules.name_problem(name) is None
	assert rules.kimai_name(name) == expected


@pytest.mark.parametrize(
	("name", "problem"),
	[
		("", rules.NAME_BLANK),
		("   ", rules.NAME_BLANK),
		("\t\n", rules.NAME_BLANK),
		(None, rules.NAME_BLANK),
		(7, rules.NAME_BLANK),
		(["Invented List Ltd"], rules.NAME_BLANK),
		("A", rules.NAME_TOO_SHORT),
		("  A  ", rules.NAME_TOO_SHORT),
		("x" * 151, rules.NAME_TOO_LONG),
		("x" * 4000, rules.NAME_TOO_LONG),
		("Invented <b>Bold</b> Ltd", rules.NAME_FORBIDDEN_CHARACTER),
		("Invented > Ltd", rules.NAME_FORBIDDEN_CHARACTER),
		('Invented "Quoted" Ltd', rules.NAME_FORBIDDEN_CHARACTER),
		("Invented=Formula", rules.NAME_FORBIDDEN_CHARACTER),
	],
)
def test_a_name_kimai_would_refuse_is_named_with_its_problem(name, problem):
	assert rules.name_problem(name) == problem
	with pytest.raises(SyncRuleError) as refused:
		rules.kimai_name(name)
	assert refused.value.code == problem


def test_the_limits_are_those_of_kimai():
	assert (rules.NAME_MIN, rules.NAME_MAX) == (2, 150)
	assert rules.FORBIDDEN_IN_A_NAME == ("<", ">", '"', "=")


def test_the_length_counts_characters_not_bytes():
	assert rules.name_problem("ä" * 150) is None
	assert rules.name_problem("ä" * 151) == rules.NAME_TOO_LONG


def test_the_problems_are_stable_codes():
	assert (
		rules.NAME_BLANK,
		rules.NAME_TOO_SHORT,
		rules.NAME_TOO_LONG,
		rules.NAME_FORBIDDEN_CHARACTER,
	) == ("name_blank", "name_too_short", "name_too_long", "name_forbidden_character")


# --- visible ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", [Kind.CUSTOMER, Kind.ACTIVITY])
@pytest.mark.parametrize(
	("disabled", "visible"), [(0, True), (None, True), (False, True), (1, False), (True, False), ("1", False)]
)
def test_a_customer_and_an_activity_type_are_shown_unless_disabled(kind, disabled, visible):
	assert rules.visible(kind, disabled=disabled) is visible


@pytest.mark.parametrize(
	("status", "visible"),
	[
		("Open", True),
		("On hold", True),
		(None, True),
		("", True),
		(["Completed"], True),
		("Cancelled", False),
		("Completed", False),
	],
)
def test_a_project_is_shown_unless_completed_or_cancelled(status, visible):
	assert rules.visible(Kind.PROJECT, status=status) is visible
	assert rules.visible(Kind.PROJECT, status=status, is_active="Yes") is visible


@pytest.mark.parametrize(
	("is_active", "visible"),
	[("Yes", True), (None, True), ("", True), ("no", True), (0, True), ("No", False)],
)
def test_a_project_is_shown_unless_it_is_not_active(is_active, visible):
	assert rules.visible(Kind.PROJECT, status="Open", is_active=is_active) is visible
	assert rules.visible(Kind.PROJECT, status="Completed", is_active=is_active) is False


def test_the_status_says_nothing_about_a_customer_and_the_flag_nothing_about_a_project():
	assert rules.visible(Kind.CUSTOMER, status="Completed", is_active="No") is True
	assert rules.visible(Kind.ACTIVITY, status="Cancelled", is_active="No") is True
	assert rules.visible(Kind.PROJECT, disabled=1) is True


def test_what_hides_a_project_is_named_once():
	assert rules.HIDDEN_PROJECT_STATUSES == ("Completed", "Cancelled")
	assert rules.INACTIVE_PROJECT == "No"


# --- the payload --------------------------------------------------------------------------------------------------


def test_a_customer_is_sent_with_its_name_and_visible_alone():
	payload = rules.payload(Kind.CUSTOMER, "  Invented Customer Ltd ", visible=True)

	assert payload == Payload(kind=Kind.CUSTOMER, name="Invented Customer Ltd", visible=True, customer=None)
	assert payload.values() == {"name": "Invented Customer Ltd", "visible": True}


def test_an_activity_is_sent_with_its_name_and_visible_alone():
	payload = rules.payload("Activity", "Invented Consulting", visible=False)

	assert payload.values() == {"name": "Invented Consulting", "visible": False}


def test_a_project_is_sent_with_its_customer_as_well():
	payload = rules.payload(Kind.PROJECT, "Invented Website", visible=True, customer=107)

	assert payload == Payload(kind=Kind.PROJECT, name="Invented Website", visible=True, customer=107)
	assert payload.values() == {"name": "Invented Website", "visible": True, "customer": 107}


def test_no_payload_holds_what_kimai_fills_in_itself():
	"""The number, the country, the currency and the time zone of a customer are Kimai's: never sent on a create,
	and so never overwritten by a change."""
	fields = {field.name for field in dataclasses.fields(Payload)}

	assert fields == {"kind", "name", "visible", "customer"}
	for kind, customer in ((Kind.CUSTOMER, None), (Kind.PROJECT, 107), (Kind.ACTIVITY, None)):
		sent = set(rules.payload(kind, "Invented Name", visible=True, customer=customer).values())
		assert sent <= {"name", "visible", "customer"}
		assert not sent & {"number", "country", "currency", "timezone", "language", "comment", "color"}


@pytest.mark.parametrize("customer", [None, 0, -3, True, "107", 107.0])
def test_a_project_without_the_kimai_id_of_its_customer_has_no_payload(customer):
	with pytest.raises(SyncRuleError) as refused:
		rules.payload(Kind.PROJECT, "Invented Website", visible=True, customer=customer)

	assert refused.value.code == rules.CUSTOMER_MISSING


@pytest.mark.parametrize("kind", [Kind.CUSTOMER, Kind.ACTIVITY])
def test_a_customer_and_an_activity_take_no_customer(kind):
	with pytest.raises(SyncRuleError) as refused:
		rules.payload(kind, "Invented Name", visible=True, customer=107)

	assert refused.value.code == rules.CUSTOMER_UNEXPECTED


def test_a_name_that_does_not_fit_has_no_payload():
	with pytest.raises(SyncRuleError) as refused:
		rules.payload(Kind.CUSTOMER, "A", visible=True)

	assert refused.value.code == rules.NAME_TOO_SHORT


@pytest.mark.parametrize("visible", [None, 1, 0, "true"])
def test_a_visible_that_is_no_boolean_has_no_payload(visible):
	with pytest.raises(SyncRuleError) as refused:
		rules.payload(Kind.CUSTOMER, "Invented Customer Ltd", visible=visible)

	assert refused.value.code == rules.VISIBLE_UNREADABLE


def test_a_payload_of_no_kind_is_refused():
	with pytest.raises(SyncRuleError) as refused:
		rules.payload("User", "Invented Person", visible=True)

	assert refused.value.code == rules.UNKNOWN_KIND


def test_an_error_of_the_rules_carries_its_code_and_no_value_of_the_record():
	with pytest.raises(SyncRuleError) as refused:
		rules.payload(Kind.CUSTOMER, "Invented <Secret> Ltd", visible=True)

	assert refused.value.code == rules.NAME_FORBIDDEN_CHARACTER
	assert "Secret" not in str(refused.value)


# --- the fingerprint ----------------------------------------------------------------------------------------------


def test_the_fingerprint_is_a_checksum_of_the_kind_and_the_sent_values():
	payload = rules.payload(Kind.PROJECT, "Invented Website", visible=True, customer=107)
	canonical = json.dumps(
		{"kind": "Project", "name": "Invented Website", "visible": True, "customer": 107},
		sort_keys=True,
		separators=(",", ":"),
		ensure_ascii=False,
	)

	assert rules.fingerprint(payload) == hashlib.sha256(canonical.encode()).hexdigest()


def test_the_same_values_give_the_same_fingerprint_and_any_other_value_another_one():
	base = rules.payload(Kind.CUSTOMER, "Invented Customer Ltd", visible=True)
	same = rules.payload("Customer", "  Invented Customer Ltd  ", visible=True)
	others = [
		rules.payload(Kind.CUSTOMER, "Invented Customer Ltd.", visible=True),
		rules.payload(Kind.CUSTOMER, "Invented Customer Ltd", visible=False),
		rules.payload(Kind.CUSTOMER, "invented customer ltd", visible=True),
		rules.payload(Kind.ACTIVITY, "Invented Customer Ltd", visible=True),
		rules.payload(Kind.PROJECT, "Invented Customer Ltd", visible=True, customer=107),
		rules.payload(Kind.PROJECT, "Invented Customer Ltd", visible=True, customer=108),
	]

	assert rules.fingerprint(same) == rules.fingerprint(base)
	prints = {rules.fingerprint(payload) for payload in [base, *others]}
	assert len(prints) == len(others) + 1


def test_a_fingerprint_fits_the_field_of_a_note():
	fingerprint = rules.fingerprint(rules.payload(Kind.CUSTOMER, "x" * 150, visible=True))

	assert len(fingerprint) == 64
	assert set(fingerprint) <= set("0123456789abcdef")


def test_the_fingerprint_of_a_refusal_is_a_checksum_of_the_kind_the_reason_and_what_it_was_about():
	canonical = json.dumps(
		{"kind": "Project", "code": "customer_disabled", "facts": {"customer": "Invented Customer Ltd"}},
		sort_keys=True,
		separators=(",", ":"),
		ensure_ascii=False,
	)

	found = rules.refusal_fingerprint(
		Kind.PROJECT, "customer_disabled", {"customer": "Invented Customer Ltd"}
	)

	assert found == hashlib.sha256(canonical.encode()).hexdigest()


def test_the_same_refusal_gives_the_same_fingerprint_and_any_other_one_another():
	base = rules.refusal_fingerprint("Customer", "name_too_short", {"name": "X"})
	others = [
		rules.refusal_fingerprint("Customer", "name_too_short", {"name": "Y"}),
		rules.refusal_fingerprint("Customer", "name_blank", {"name": "X"}),
		rules.refusal_fingerprint("Activity", "name_too_short", {"name": "X"}),
		rules.refusal_fingerprint("Customer", "name_too_short", {"name": None}),
		rules.refusal_fingerprint("Customer", "name_too_short", {}),
		rules.refusal_fingerprint("Customer", "name_too_short", {"name": "X", "mapped": [100, 101]}),
	]

	assert rules.refusal_fingerprint(Kind.CUSTOMER, "name_too_short", {"name": "X"}) == base
	assert len({base, *others}) == len(others) + 1
	for fingerprint in (base, *others):
		assert len(fingerprint) == 64
		assert set(fingerprint) <= set("0123456789abcdef")


def test_a_refusal_of_no_kind_has_no_fingerprint():
	with pytest.raises(SyncRuleError) as refused:
		rules.refusal_fingerprint("Employee", "name_too_short", {})

	assert refused.value.code == rules.UNKNOWN_KIND


def test_a_value_of_a_record_that_is_no_text_still_gives_a_fingerprint():
	"""A name read from a record may be anything; it is written as its text, never refused here."""
	assert rules.refusal_fingerprint("Customer", "name_blank", {"name": object}) != rules.refusal_fingerprint(
		"Customer", "name_blank", {"name": None}
	)


# --- the order ----------------------------------------------------------------------------------------------------


def test_customers_come_before_projects_and_projects_before_activities():
	notes = [
		("Activity", "Invented Consulting"),
		("Project", "Invented Website"),
		("Customer", "Invented Zeta Ltd"),
		("Project", "Invented App"),
		("Customer", "Invented Alpha Ltd"),
		("Activity", "Invented Analysis"),
	]

	assert rules.in_order(notes, kind=lambda note: note[0], record=lambda note: note[1]) == [
		("Customer", "Invented Alpha Ltd"),
		("Customer", "Invented Zeta Ltd"),
		("Project", "Invented App"),
		("Project", "Invented Website"),
		("Activity", "Invented Analysis"),
		("Activity", "Invented Consulting"),
	]


def test_the_order_of_no_notes_is_empty():
	assert rules.in_order([], kind=lambda note: note[0], record=lambda note: note[1]) == []


def test_a_note_of_no_kind_stops_the_ordering():
	with pytest.raises(SyncRuleError) as refused:
		rules.in_order([("User", "Invented Person")], kind=lambda note: note[0], record=lambda note: note[1])

	assert refused.value.code == rules.UNKNOWN_KIND


# --- taking over a record of Kimai --------------------------------------------------------------------------------


def records(*rows: tuple[int, str]) -> list[tuple[int, str]]:
	return list(rows)


def test_without_a_record_of_the_name_there_is_nothing_to_take_over():
	found = rules.adoption("Invented New Ltd", records((100, "Invented Other Ltd")), mapped=set())

	assert found == Adoption(kimai_id=None, ambiguous=False)
	assert rules.adoption("Invented New Ltd", [], mapped=set()) == Adoption(kimai_id=None, ambiguous=False)


def test_the_one_free_record_of_the_same_name_is_taken_over():
	found = rules.adoption(
		" Invented Same Ltd ",
		records((100, "Invented Other Ltd"), (101, "Invented Same Ltd  "), (102, "Invented Same Ltd 2")),
		mapped={100},
	)

	assert found == Adoption(kimai_id=101, ambiguous=False)


def test_the_name_is_compared_exactly_after_trimming():
	rows = records((100, "invented same ltd"), (101, "Invented  Same Ltd"), (102, "Invented Same Ltd."))

	assert rules.adoption("Invented Same Ltd", rows, mapped=set()) == Adoption(kimai_id=None, ambiguous=False)


def test_a_record_a_mapping_names_already_is_not_taken_over():
	rows = records((100, "Invented Same Ltd"))

	assert rules.adoption("Invented Same Ltd", rows, mapped={100}) == Adoption(kimai_id=None, ambiguous=False)


def test_of_a_mapped_and_a_free_record_of_the_same_name_the_free_one_is_taken_over():
	rows = records((100, "Invented Same Ltd"), (101, "Invented Same Ltd"))

	assert rules.adoption("Invented Same Ltd", rows, mapped={100}) == Adoption(kimai_id=101, ambiguous=False)


def test_several_free_records_of_the_same_name_are_ambiguous_and_none_is_taken_over():
	rows = records((100, "Invented Same Ltd"), (101, "Invented Same Ltd"), (102, "Invented Other Ltd"))

	assert rules.adoption("Invented Same Ltd", rows, mapped=set()) == Adoption(kimai_id=None, ambiguous=True)


# --- what ends a run ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
	"code",
	[
		"token_refused",
		"unreachable",
		"timeout",
		"tls",
		"insecure_address",
		"invalid_address",
		"invalid_token",
	],
)
def test_a_failure_that_would_repeat_for_every_record_ends_the_run(code):
	assert rules.ends_run(code) is True


@pytest.mark.parametrize(
	"code",
	["permission_missing", "unexpected_status", "not_kimai", "server_error", "name_too_short", "", None],
)
def test_a_failure_of_one_record_does_not_end_the_run(code):
	assert rules.ends_run(code) is False


def test_a_missing_permission_is_counted_per_call_and_any_other_answer_of_kimai_starts_the_count_again():
	assert rules.PERMISSION_REFUSALS == 3
	create, edit = ("Customer", "create_customer"), ("Customer", "update_customer")
	assert rules.refusals_in_a_row({}, [create], ["permission_missing"]) == {create: 1}
	assert rules.refusals_in_a_row({create: 2}, [create], ["permission_missing"]) == {create: 3}
	# A note may carry two outcomes, the customer sent ahead of its project and the project itself.
	assert rules.refusals_in_a_row({create: 1}, [create], ["permission_missing", "customer_not_synced"]) == {
		create: 2
	}
	assert rules.refusals_in_a_row({create: 1}, iter([create, create]), ["permission_missing"] * 2) == {
		create: 2
	}
	# The refusal of another call counts on its own and leaves the first count as it is.
	assert rules.refusals_in_a_row({create: 2}, [edit], ["permission_missing"]) == {create: 2, edit: 1}
	# Anything else Kimai answered, or a failure that is not about a permission, starts every count again.
	for codes in ([None], ["name_too_short"], ["server_error"], ["customer_not_synced"], [], [None, None]):
		assert rules.refusals_in_a_row({create: 2, edit: 1}, [], codes) == {}
	assert rules.refusals_in_a_row({create: 2}, [], ["unchanged", None]) == {}


def test_a_note_that_asked_kimai_nothing_leaves_the_count_as_it_is():
	assert sorted(rules.QUIET_CODES) == ["refused_unchanged", "switched_off", "unchanged"]
	before = {("Customer", "create_customer"): 2}
	for codes in (["switched_off"], ["refused_unchanged"], ["unchanged"], ["refused_unchanged", "unchanged"]):
		after = rules.refusals_in_a_row(before, [], iter(codes))
		assert after == before
		assert after is not before


def test_a_call_kimai_refused_three_times_in_a_row_is_refused_too_often():
	assert rules.refused_too_often({}) == []
	assert rules.refused_too_often({"a": 2, "b": 3, "c": 4}) == ["b", "c"]


def test_one_missing_permission_never_ends_a_run_by_its_code():
	assert rules.ends_run("permission_missing") is False
	assert rules.ends_run("token_refused") is True
	assert rules.ends_run("server_error") is False
	assert rules.ends_run(None) is False


def test_the_time_of_a_run_is_a_share_of_the_timeout_of_its_job():
	assert rules.deadline(1000.0, 300) == 1000.0 + rules.RUN_SHARE * 300
	assert 0 < rules.RUN_SHARE < 1
	assert rules.out_of_time(1209.9, rules.deadline(1000.0, 300)) is False
	assert rules.out_of_time(1210.0, rules.deadline(1000.0, 300)) is True
	assert rules.out_of_time(5000.0, None) is False


# --- the parts of a change ----------------------------------------------------------------------------------------


def held(name: str = "Invented Held Ltd", *, visible: bool = True) -> str:
	"""The fingerprint the mapping keeps of a customer Kimai holds under this name."""
	return rules.fingerprint(rules.payload(Kind.CUSTOMER, name, visible=visible))


def wanted(name: str = "Invented Held Ltd", *, visible: bool = True) -> Payload:
	return rules.payload(Kind.CUSTOMER, name, visible=visible)


@pytest.mark.parametrize(
	("sent", "hidden", "name", "visible"),
	[
		(wanted("Invented Renamed Ltd"), False, True, False),
		(wanted(visible=False), False, False, True),
		(wanted("Invented Renamed Ltd", visible=False), False, True, True),
		(wanted(visible=True), True, False, True),
		(wanted("Invented Renamed Ltd", visible=False), True, True, False),
	],
)
def test_the_parts_of_a_change_are_what_differs_from_what_kimai_holds(sent, hidden, name, visible):
	known = held(visible=not hidden)

	assert rules.parts(sent, known=known, hidden=hidden, update=True, hide=True) == rules.Parts(
		name=name, visible=visible, off=None
	)


@pytest.mark.parametrize("known", [None, ""])
def test_a_mapping_without_a_fingerprint_says_nothing_so_both_parts_count_as_changed(known):
	assert rules.parts(wanted(), known=known, hidden=False, update=True, hide=True) == rules.Parts(
		name=True, visible=True
	)
	assert rules.parts(wanted(), known=known, hidden=False, update=False, hide=True) == rules.Parts(
		name=False, visible=True, off="update_switched_off"
	)


def test_a_project_moved_to_another_customer_is_a_change_of_the_name_part():
	known = rules.fingerprint(rules.payload(Kind.PROJECT, "Invented Website", visible=True, customer=107))
	moved = rules.payload(Kind.PROJECT, "Invented Website", visible=True, customer=108)

	assert rules.parts(moved, known=known, hidden=False, update=True, hide=True) == rules.Parts(
		name=True, visible=False
	)


@pytest.mark.parametrize(
	("update", "hide", "expected"),
	[
		(True, True, rules.Parts(name=True, visible=True, off=None)),
		(False, True, rules.Parts(name=False, visible=True, off="update_switched_off")),
		(True, False, rules.Parts(name=True, visible=False, off="hide_switched_off")),
		(False, False, rules.Parts(name=False, visible=False, off="update_switched_off")),
	],
)
def test_a_change_of_both_parts_sends_only_the_part_whose_action_is_on(update, hide, expected):
	sent = wanted("Invented Renamed Ltd", visible=False)

	assert rules.parts(sent, known=held(), hidden=False, update=update, hide=hide) == expected


def test_a_part_that_did_not_change_is_not_held_back_by_its_switch():
	renamed = wanted("Invented Renamed Ltd")
	hidden = wanted(visible=False)

	assert rules.parts(renamed, known=held(), hidden=False, update=True, hide=False) == rules.Parts(
		name=True, visible=False
	)
	assert rules.parts(hidden, known=held(), hidden=False, update=False, hide=True) == rules.Parts(
		name=False, visible=True
	)
	assert rules.parts(hidden, known=held(), hidden=False, update=True, hide=False) == rules.Parts(
		name=False, visible=False, off="hide_switched_off"
	)


def test_the_codes_of_the_switched_off_actions_are_stable():
	assert (rules.CREATE_SWITCHED_OFF, rules.UPDATE_SWITCHED_OFF, rules.HIDE_SWITCHED_OFF) == (
		"create_switched_off",
		"update_switched_off",
		"hide_switched_off",
	)


# --- shown while released -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
	("in_use", "released_only", "released", "needed", "expected"),
	[
		(True, False, False, False, True),
		(True, False, True, False, True),
		(True, True, True, False, True),
		(True, True, False, False, False),
		(True, True, False, True, True),
		(False, True, True, True, False),
		(False, False, True, True, False),
	],
)
def test_a_mapped_record_is_shown_while_in_use_and_where_only_released_ones_go_while_released_or_needed(
	in_use, released_only, released, needed, expected
):
	assert rules.shown(in_use, released_only=released_only, released=released, needed=needed) is expected


def test_nothing_needs_a_record_unless_it_is_said():
	assert rules.shown(True, released_only=True, released=False) is False


# --- the lifetime of the lock ---------------------------------------------------------------------------------------


def test_the_lock_of_a_run_outlives_the_longest_job_by_a_margin_and_is_never_shorter_than_its_floor():
	assert rules.LOCK_FLOOR == 15 * 60
	assert rules.LOCK_MARGIN >= 60
	assert rules.lock_seconds([300, 300]) == rules.LOCK_FLOOR
	assert rules.lock_seconds([300, 3600]) == 3600 + rules.LOCK_MARGIN
	assert rules.lock_seconds([rules.LOCK_FLOOR]) == rules.LOCK_FLOOR + rules.LOCK_MARGIN
	assert rules.lock_seconds(iter([7200.5])) == 7201 + rules.LOCK_MARGIN
	assert rules.lock_seconds([]) == rules.LOCK_FLOOR
