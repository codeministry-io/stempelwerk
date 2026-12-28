"""The pure decisions of the fetch from Kimai: when a run refuses, what it asks Kimai for, how the pages are gathered,
what the one Timesheet of an entry holds, when a stored Timesheet counts as changed, which drafts are removed, and the
details a run reports. No bench: the Frappe layer in stempelwerk.kimai.fetch only reads and writes what is decided
here."""

import dataclasses
from datetime import UTC, date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from stempelwerk.kimai import fetch_rules
from stempelwerk.kimai.fetch_result import Detail, Reason
from stempelwerk.kimai.fetch_rules import (
	COMPARED,
	RESOLVED,
	Collected,
	Draft,
	Problem,
	Refusal,
	Resolution,
	changed,
	collect,
	concerns,
	draft_for,
	hours_of,
	local_naive,
	not_saved,
	query,
	refusal,
	resolution_changed,
	resolution_for,
	resolve_stored,
	running_query,
	unreadable,
	vanished,
)
from stempelwerk.kimai.records import (
	KimaiActivity,
	KimaiCustomer,
	KimaiEntry,
	KimaiPage,
	KimaiProject,
	KimaiRecordError,
	KimaiUser,
)
from stempelwerk.mapping.rules import (
	CUSTOMER_OF_OTHER_COMPANY,
	EMPLOYEE_OF_OTHER_COMPANY,
	PROJECT_OF_OTHER_COMPANY,
	PROJECT_OF_OTHER_CUSTOMER,
	MappingKind,
	MappingResult,
	MappingTable,
	MissingPart,
	resolve,
)
from stempelwerk.timesheet_fields import Stale, State, load_references, references_of

PLUS_ONE = timezone(timedelta(hours=1))
BERLIN = ZoneInfo("Europe/Berlin")


def entry(
	entry_id: int = 4711,
	*,
	begin: datetime = datetime(2026, 11, 3, 9, 0, tzinfo=PLUS_ONE),
	minutes: int | None = 90,
	break_seconds: int = 0,
	reported: int | None = None,
	description: str = "Invented workshop preparation",
) -> KimaiEntry:
	"""One invented Kimai entry; `minutes=None` makes it a running one."""
	end = None if minutes is None else begin + timedelta(minutes=minutes, seconds=break_seconds)
	duration = None if minutes is None else minutes * 60
	return KimaiEntry(
		id=entry_id,
		user=KimaiUser(id=7, username="ada.example", alias="Ada Example"),
		project=KimaiProject(
			id=31,
			name="Invented Website",
			number=None,
			customer=KimaiCustomer(id=12, name="Invented Customer Ltd", number=None),
		),
		activity=KimaiActivity(id=5, name="Invented Consulting", number=None, project_id=None),
		begin=begin,
		end=end,
		duration=duration,
		reported_duration=duration if reported is None else reported,
		break_seconds=break_seconds,
		description=description,
		exported=False,
		billable=True,
		tags=(),
	)


def mapped(entry_id: int = 4711, **changes) -> MappingResult:
	values = {
		"entry_id": entry_id,
		"customer": "Invented Customer Ltd",
		"project": "PROJ-0031",
		"activity_type": "Consulting",
		"employee": "HR-EMP-00007",
		"missing": (),
	}
	values.update(changes)
	return MappingResult(**values)


def draft(**changes) -> Draft:
	values = {
		"zone": PLUS_ONE,
		"company": "Invented Company",
		"project_company": None,
		"employee_company": None,
		"customer_elsewhere": False,
		"project_customer": "Invented Customer Ltd",
	}
	values.update(changes)
	the_entry = values.pop("entry", entry())
	result = values.pop("result", mapped(the_entry.id))
	return draft_for(the_entry, result, **values)


class TestRefusal:
	def settings(self, **changes):
		values = {
			"enabled": True,
			"address": "https://kimai.example.com",
			"token": "invented-token",
			"start_date": date(2026, 11, 1),
			"company": "Invented Company",
			"interval": "Hourly",
		}
		values.update(changes)
		return refusal(**values)

	def test_complete_switched_on_settings_are_not_refused(self):
		assert self.settings() is None

	def test_switched_off_settings_refuse_before_anything_else(self):
		assert self.settings(enabled=False, address=None) is Refusal.DISABLED

	@pytest.mark.parametrize(
		"missing",
		[
			{"address": ""},
			{"address": "not an address"},
			{"token": None},
			{"start_date": None},
			{"company": None},
			{"company": "  "},
			{"interval": "Weekly"},
		],
	)
	def test_incomplete_settings_refuse(self, missing):
		assert self.settings(**missing) is Refusal.INCOMPLETE

	@pytest.mark.parametrize("token", ["invented<token>", "invented*token", "inventedétoken"])
	def test_a_stored_token_is_never_refused_for_its_characters(self, token):
		# The character rule guards what a save stores; a token stored earlier is read as it stands, and what the
		# client sends is guarded by its own check, as it is for "Check Connection" and the export job.
		assert self.settings(token=token) is None

	def test_the_codes_are_stable_and_fit_the_fetch_log(self):
		assert [code.value for code in Refusal] == ["fetch_disabled", "settings_incomplete"]


class TestQuery:
	def test_the_query_reads_every_stopped_billable_not_exported_entry_since_the_start_date(self):
		wanted = query(date(2026, 11, 1))
		assert wanted.begin == datetime(2026, 11, 1, 0, 0)
		assert wanted.begin.tzinfo is None
		assert (wanted.end, wanted.modified_after) == (None, None)
		assert (wanted.user, wanted.active, wanted.exported, wanted.billable, wanted.full) == (
			"all",
			False,
			False,
			True,
			True,
		)

	def test_the_running_query_only_counts_and_asks_for_one_entry_per_page(self):
		wanted = running_query(date(2026, 11, 1))
		assert wanted.begin == datetime(2026, 11, 1, 0, 0)
		assert (wanted.active, wanted.exported, wanted.billable, wanted.full, wanted.size) == (
			True,
			False,
			True,
			False,
			1,
		)


class TestTime:
	def test_the_begin_is_the_wall_clock_time_of_the_site_zone(self):
		moment = datetime(2026, 11, 3, 9, 0, tzinfo=PLUS_ONE)
		assert local_naive(moment, UTC) == datetime(2026, 11, 3, 8, 0)
		assert local_naive(moment, BERLIN) == datetime(2026, 11, 3, 9, 0)
		assert local_naive(moment, BERLIN).tzinfo is None

	def test_summer_time_is_taken_from_the_zone(self):
		moment = datetime(2026, 7, 1, 8, 0, tzinfo=UTC)
		assert local_naive(moment, BERLIN) == datetime(2026, 7, 1, 10, 0)

	@pytest.mark.parametrize(("seconds", "hours"), [(3600, 1.0), (5400, 1.5), (60, 1 / 60), (0, 0.0)])
	def test_hours_are_the_exact_seconds_as_a_float(self, seconds, hours):
		assert hours_of(seconds) == hours

	def test_hours_of_refuses_what_is_no_duration(self):
		for wrong in (-1, 1.5, True, None):
			with pytest.raises(ValueError, match="seconds"):
				hours_of(wrong)


class TestCollect:
	def test_entries_of_every_page_in_order(self):
		pages = [KimaiPage((entry(1), entry(2)), ()), KimaiPage((entry(3),), ())]
		assert [found.id for found in collect(pages).entries] == [1, 2, 3]

	def test_an_entry_on_two_pages_is_kept_once_as_last_read(self):
		pages = [
			KimaiPage((entry(1, description="old"),), ()),
			KimaiPage((entry(1, description="new"), entry(2)), ()),
		]
		collected = collect(pages)
		assert [(found.id, found.description) for found in collected.entries] == [
			(1, "new"),
			(2, entry(2).description),
		]

	def test_running_entries_are_counted_and_left_out(self):
		collected = collect([KimaiPage((entry(1), entry(2, minutes=None)), ())])
		assert ([found.id for found in collected.entries], collected.running) == ([1], 1)

	def test_refused_entries_are_kept_for_the_report(self):
		error = KimaiRecordError(9, "begin", "is missing")
		collected = collect([KimaiPage((), (error,)), KimaiPage((entry(1),), ())])
		assert collected == Collected(entries=(entry(1),), refused=(error,), running=0)

	def test_a_clean_read_has_no_refusal(self):
		assert collect([KimaiPage((entry(1),), ())]).clean
		assert not collect([KimaiPage((), (KimaiRecordError(None, "id", "is missing"),))]).clean


class TestDraft:
	def test_a_mapped_entry_is_mapped_with_every_value(self):
		made = draft(entry=entry(break_seconds=900))
		assert made.kimai_id == "4711"
		assert (made.employee, made.customer, made.company) == (
			"HR-EMP-00007",
			"Invented Customer Ltd",
			"Invented Company",
		)
		assert (made.state, made.missing_part) == (State.MAPPED, "")
		assert made.from_time == datetime(2026, 11, 3, 9, 0)
		# The row holds the working time from the begin on: the break is not part of it.
		assert made.to_time == datetime(2026, 11, 3, 10, 30)
		assert made.hours == 1.5
		assert (made.activity_type, made.project, made.description, made.is_billable) == (
			"Consulting",
			"PROJ-0031",
			"Invented workshop preparation",
			1,
		)
		references = load_references(made.references)
		assert (references.seconds, references.reported_seconds, references.user.name) == (
			5400,
			5400,
			"Ada Example",
		)

	def test_a_project_of_another_company_is_left_off_and_names_its_reason(self):
		made = draft(project_company="Another Company")
		assert (made.company, made.project) == ("Invented Company", None)
		assert (made.state, made.missing_part) == (State.UNMAPPED, PROJECT_OF_OTHER_COMPANY)
		assert made.customer == "Invented Customer Ltd"

	def test_an_employee_of_another_company_is_left_off_and_names_its_reason(self):
		made = draft(employee_company="Another Company")
		assert (made.company, made.employee, made.project) == ("Invented Company", None, "PROJ-0031")
		assert (made.state, made.missing_part) == (State.UNMAPPED, EMPLOYEE_OF_OTHER_COMPANY)

	def test_a_customer_restricted_to_other_companies_is_left_off_and_names_its_reason(self):
		made = draft(customer_elsewhere=True)
		assert (made.company, made.customer, made.project) == ("Invented Company", None, "PROJ-0031")
		assert (made.state, made.missing_part) == (State.UNMAPPED, CUSTOMER_OF_OTHER_COMPANY)

	def test_a_project_and_an_employee_of_the_same_company_are_mapped(self):
		made = draft(project_company="Invented Company", employee_company="Invented Company")
		assert (made.state, made.missing_part) == (State.MAPPED, "")

	def test_the_app_computes_the_hours_and_keeps_kimais_duration_beside_them(self):
		made = draft(entry=entry(minutes=61, reported=3600))
		references = load_references(made.references)
		assert (made.hours, references.seconds, references.reported_seconds) == (61 / 60, 3660, 3600)

	def test_the_end_counts_the_seconds_on_the_wall_clock_also_across_a_change_of_the_clock(self):
		# 2026-10-25 03:00 summer time is 02:00 winter time in Berlin; the row still spans the hours that are billed.
		begin = datetime(2026, 10, 25, 1, 30, tzinfo=UTC)
		made = draft(entry=entry(begin=begin, minutes=60), zone=BERLIN)
		assert made.to_time - made.from_time == timedelta(hours=1)

	def test_a_missing_part_makes_the_entry_unmapped_and_names_it(self):
		missing = (MissingPart(MappingKind.ACTIVITY, 5, "Invented Consulting"),)
		made = draft(result=mapped(activity_type=None, missing=missing))
		assert (made.state, made.missing_part, made.activity_type) == (State.UNMAPPED, "Activity", None)
		assert made.project == "PROJ-0031"

	def test_a_project_of_another_customer_is_not_mapped(self):
		made = draft(project_customer="Another Customer")
		assert (made.state, made.missing_part) == (State.UNMAPPED, PROJECT_OF_OTHER_CUSTOMER)

	def test_a_project_without_a_customer_does_not_contradict_the_customer(self):
		assert draft(project_customer=None).state is State.MAPPED

	def test_missing_parts_win_over_the_conflict(self):
		missing = (MissingPart(MappingKind.CUSTOMER, 12, "Invented Customer Ltd"),)
		made = draft(result=mapped(customer=None, missing=missing), project_customer="Another Customer")
		assert made.missing_part == "Customer"

	def test_a_running_entry_has_no_draft(self):
		with pytest.raises(ValueError, match="running"):
			draft(entry=entry(minutes=None))


class TestChanged:
	def stored(self, made: Draft, **changes) -> dict:
		values = {name: getattr(made, name) for name in COMPARED}
		values["state"] = str(made.state)
		values.update(changes)
		return values

	def test_the_same_values_are_unchanged(self):
		made = draft()
		assert not changed(made, self.stored(made))

	def test_empty_and_none_are_the_same(self):
		made = draft(entry=entry(description=""), result=mapped(employee=None))
		assert not changed(made, self.stored(made, description=None, employee="", missing_part=None))

	def test_a_check_given_as_a_boolean_is_the_same_as_its_number(self):
		made = draft()
		assert not changed(made, self.stored(made, is_billable=True))
		assert changed(made, self.stored(made, is_billable=False))

	@pytest.mark.parametrize(
		"change",
		[
			{"project": "PROJ-0099"},
			{"activity_type": "Design"},
			{"employee": None},
			{"customer": "Another Customer"},
			{"company": "Another Company"},
			{"state": "Unmapped"},
			{"missing_part": "Project"},
			{"from_time": datetime(2026, 11, 3, 10, 0)},
			{"references": "{}"},
			{"is_billable": 0},
		],
	)
	def test_any_compared_value_counts(self, change):
		made = draft()
		assert changed(made, self.stored(made, **change))

	def test_the_derived_values_are_not_compared(self):
		assert {"hours", "to_time", "kimai_id"}.isdisjoint(COMPARED)

	def test_a_description_frappe_sanitised_is_unchanged_while_kimai_sends_the_same_text(self):
		# Frappe stores markup sanitised; the digest in the references holds what Kimai sent.
		made = draft(entry=entry(description="<b>Tom & Jerry</b><script>x</script>"))
		assert not changed(made, self.stored(made, description="<b>Tom &amp; Jerry</b>"))

	def test_a_description_changed_in_kimai_counts_by_its_digest(self):
		before = draft(entry=entry(description="Old text"))
		after = draft(entry=entry(description="New text"))
		assert changed(after, self.stored(before))

	def test_without_a_digest_the_description_is_compared_as_stored_once(self):
		made = draft()
		legacy = _legacy(made.references)
		assert not changed(made, self.stored(made, references=legacy))
		assert changed(made, self.stored(made, references=legacy, description="Another text"))

	def test_without_a_digest_other_references_still_count(self):
		made = draft()
		other = draft(entry=entry(minutes=30))
		assert changed(made, self.stored(made, references=_legacy(other.references)))

	@pytest.mark.parametrize("references", [None, "", "{}", "not json"])
	def test_references_that_cannot_be_read_count_as_changed(self, references):
		made = draft()
		assert changed(made, self.stored(made, references=references))


class TestVanished:
	def test_drafts_whose_entry_is_no_longer_read_go(self):
		assert vanished(["1", "2", "3"], {2}, clean=True) == ("1", "3")

	def test_nothing_goes_after_a_read_that_was_not_clean(self):
		assert vanished(["1", "2"], set(), clean=False) == ()

	def test_a_value_the_app_did_not_write_is_left_alone(self):
		assert vanished(["07", "x", "", "5"], set(), clean=True) == ("5",)


class TestMarked:
	"""Whether the absence of an entry from Kimai's open set may be the app's own doing."""

	def test_an_entry_the_app_never_marked_is_expected_in_the_open_set(self):
		assert not fetch_rules.marked(exported_at=None, pending=0)
		assert not fetch_rules.marked(exported_at="", pending=None)

	def test_an_entry_whose_mark_kimai_took_is_marked(self):
		assert fetch_rules.marked(exported_at=datetime(2026, 11, 30, 8, 0), pending=0)

	def test_an_entry_whose_mark_is_still_pending_counts_as_marked(self):
		# Kimai may have taken the mark while the flag could not be written.
		assert fetch_rules.marked(exported_at=None, pending=1)

	def test_only_the_timesheet_decides(self):
		# No word of an invoice or of billing is left in what the fetch reports or decides.
		assert not hasattr(fetch_rules, "marks_stale")
		assert not hasattr(fetch_rules, "Look")
		for problem, text in fetch_rules.PROBLEM_TEXTS.items():
			assert "bill" not in problem.value
			assert "invoice" not in text
			assert "bill" not in text


class TestDetails:
	def test_a_refused_entry_names_only_its_id_and_the_field(self):
		error = KimaiRecordError(12, "user.alias", "must be a string, got 'Ada Example'")
		detail = unreadable(error)
		assert detail == Detail(12, Reason.UNREADABLE, "unreadable: field user.alias could not be read")
		assert "Ada" not in detail.text

	def test_an_entry_without_a_readable_id_is_reported_without_one(self):
		assert unreadable(KimaiRecordError(None, "id", "is missing")).entry_id is None

	@pytest.mark.parametrize("problem", list(Problem))
	def test_every_problem_has_a_short_text_that_starts_with_its_code(self, problem):
		detail = not_saved(31, problem)
		assert (detail.entry_id, detail.reason) == (31, Reason.NOT_SAVED)
		assert detail.text.startswith(f"{problem.value}: ")

	def test_the_problem_codes_are_stable(self):
		assert [problem.value for problem in Problem] == [
			"overlap",
			"missing_link",
			"mandatory",
			"validation",
			"error",
			"timesheet_cancelled",
			"not_removed",
			"held_elsewhere",
			"stale_gone",
			"stale_moved",
			"stale_changed",
		]

	def test_every_text_is_written_down_once(self):
		assert set(fetch_rules.PROBLEM_TEXTS) == set(Problem)


# Re-resolving a stored Timesheet when a mapping row changes

# The rows of the invented entry above: Kimai customer 12, project 31, activity 5 and user 7.
FULL_ROWS = (
	("Customer", 12, "Invented Customer Ltd"),
	("Project", 31, "PROJ-0031"),
	("Activity", 5, "Consulting"),
	("User", 7, "HR-EMP-00007"),
)


def table_without(*kinds: str) -> MappingTable:
	return MappingTable.from_rows(row for row in FULL_ROWS if row[0] not in kinds)


def resolution(**changes) -> Resolution:
	values = {
		"company": "Invented Company",
		"project_company": None,
		"employee_company": None,
		"customer_elsewhere": False,
		"project_customer": "Invented Customer Ltd",
	}
	values.update(changes)
	result = values.pop("result", mapped())
	return resolution_for(result, **values)


class TestResolution:
	def test_the_draft_of_an_entry_carries_exactly_its_resolution(self):
		cases = [
			{},
			{"project_company": "Another Company"},
			{"employee_company": "Another Company"},
			{"customer_elsewhere": True},
			{"project_customer": "Another Customer"},
			{
				"result": mapped(
					activity_type=None, missing=(MissingPart(MappingKind.ACTIVITY, 5, "Invented"),)
				)
			},
		]
		for case in cases:
			made = draft(**case)
			resolved = resolution(**case)
			assert {name: getattr(made, name) for name in RESOLVED} == {
				name: getattr(resolved, name) for name in RESOLVED
			}

	def test_a_mapped_result_is_mapped_with_every_target(self):
		assert resolution() == Resolution(
			employee="HR-EMP-00007",
			customer="Invented Customer Ltd",
			company="Invented Company",
			state=State.MAPPED,
			missing_part="",
			activity_type="Consulting",
			project="PROJ-0031",
		)

	def test_a_missing_part_keeps_it_unmapped_with_the_shorter_reason(self):
		missing = (MissingPart(MappingKind.USER, 7, "Ada Example"),)
		made = resolution(result=mapped(employee=None, missing=missing))
		assert (made.state, made.missing_part, made.employee) == (State.UNMAPPED, "User", None)

	def test_a_project_of_another_customer_is_not_mapped(self):
		made = resolution(project_customer="Another Customer")
		assert (made.state, made.missing_part) == (State.UNMAPPED, PROJECT_OF_OTHER_CUSTOMER)


class TestStoredReferences:
	@pytest.mark.parametrize(
		"unmapped", [(), ("Project",), ("Project", "Activity"), ("Customer", "Project", "Activity", "User")]
	)
	@pytest.mark.parametrize("required", [True, False])
	def test_stored_references_resolve_as_the_entry_itself(self, unmapped, required):
		the_entry = entry()
		table = table_without(*unmapped)
		assert resolve_stored(
			the_entry.id, references_of(the_entry), table, employee_required=required
		) == resolve(the_entry, table, employee_required=required)

	def test_a_stored_unmapped_part_is_named_with_its_kimai_id_and_name(self):
		result = resolve_stored(4711, references_of(entry()), table_without("User"), employee_required=True)
		assert result.missing == (MissingPart(MappingKind.USER, 7, "Ada Example"),)
		assert (result.entry_id, result.employee) == (4711, None)

	@pytest.mark.parametrize(
		("kind", "kimai_id", "expected"),
		[
			("Customer", 12, True),
			("Project", 31, True),
			("Activity", 5, True),
			(MappingKind.USER, 7, True),
			("Project", 12, False),
			("Customer", 31, False),
			("Activity", 6, False),
		],
	)
	def test_a_mapping_row_concerns_the_references_that_name_its_kind_and_id(self, kind, kimai_id, expected):
		assert concerns(references_of(entry()), kind, kimai_id) is expected

	def test_a_row_of_an_unknown_kind_is_refused(self):
		with pytest.raises(ValueError):
			concerns(references_of(entry()), "Employee", 7)


class TestResolutionChanged:
	@staticmethod
	def stored(made: Resolution, **changes) -> dict:
		values = {name: getattr(made, name) for name in RESOLVED}
		values["state"] = made.state.value
		values.update(changes)
		return values

	def test_the_same_values_are_unchanged_also_when_the_database_gives_null(self):
		made = resolution(result=mapped(employee=None))
		assert not resolution_changed(made, self.stored(made, employee=None))
		assert not resolution_changed(made, self.stored(made, employee=""))

	@pytest.mark.parametrize("name", RESOLVED)
	def test_each_resolved_value_counts(self, name):
		made = resolution()
		assert resolution_changed(made, self.stored(made, **{name: "Something else"}))

	def test_values_outside_the_resolution_do_not_count(self):
		made = resolution()
		assert not resolution_changed(made, self.stored(made, description="Another text", from_time=None))

	def test_the_resolved_values_are_compared_by_the_fetch_as_well(self):
		assert set(RESOLVED) <= set(COMPARED)


class TestOwnEntriesOnly:
	"""Which read may stem from a token that sees only its own entries (Kimai 2.74.0, TimesheetController.php:141-166:
	without view_other_timesheet `user=all` lists the API user's own entries and says nothing)."""

	@staticmethod
	def other(entry_id: int) -> KimaiEntry:
		return dataclasses.replace(
			entry(entry_id), user=KimaiUser(id=8, username="grace.example", alias=None)
		)

	@staticmethod
	def read(*entries: KimaiEntry, refused: tuple[KimaiRecordError, ...] = ()) -> fetch_rules.Collected:
		return collect([KimaiPage(tuple(entries), refused)])

	def test_the_minimum_is_a_handful_of_entries(self):
		assert fetch_rules.OWN_ONLY_MINIMUM == 5

	def test_each_kimai_user_is_counted_once(self):
		assert fetch_rules.users_of([entry(1), entry(2), self.other(3)]) == frozenset({7, 8})
		assert fetch_rules.users_of([]) == frozenset()

	def test_a_clean_read_of_the_minimum_from_one_user_names_that_user(self):
		assert fetch_rules.sole_user(self.read(*(entry(number) for number in range(1, 6)))) == 7

	def test_fewer_entries_than_the_minimum_name_nobody(self):
		assert fetch_rules.sole_user(self.read(*(entry(number) for number in range(1, 5)))) is None

	def test_entries_of_two_users_name_nobody(self):
		assert (
			fetch_rules.sole_user(self.read(*(entry(number) for number in range(1, 6)), self.other(6)))
			is None
		)

	def test_a_read_that_was_not_clean_names_nobody(self):
		refused = (KimaiRecordError(9, "begin", "is missing"),)
		assert (
			fetch_rules.sole_user(self.read(*(entry(number) for number in range(1, 7)), refused=refused))
			is None
		)

	def test_the_warning_is_a_detail_without_an_entry(self):
		assert fetch_rules.own_only("all entries are the token's own") == Detail(
			None, Reason.OWN_ONLY, "all entries are the token's own"
		)


def _legacy(references: str) -> str:
	"""Stored references as written before the digest existed (version 1)."""
	import json

	data = json.loads(references)
	del data["version"], data["description_sha256"]
	return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class TestStale:
	def test_the_stale_problems_name_the_reason_and_the_submitted_timesheet(self):
		gone = not_saved(4711, Problem.STALE_GONE)
		assert (gone.entry_id, gone.reason) == (4711, Reason.NOT_SAVED)
		assert gone.text.startswith("stale_gone: ")
		assert "submitted" in gone.text
		changed_detail = not_saved(4711, Problem.STALE_CHANGED)
		assert changed_detail.text.startswith("stale_changed: ")
		assert "submitted" in changed_detail.text

	def test_the_stale_reason_of_a_problem(self):
		assert fetch_rules.stale_reason(Problem.STALE_GONE) is Stale.GONE
		assert fetch_rules.stale_reason(Problem.STALE_MOVED) is Stale.GONE
		assert fetch_rules.stale_reason(Problem.STALE_CHANGED) is Stale.CHANGED
		assert fetch_rules.stale_reason(Problem.OVERLAP) is None


class TestSeenOpen:
	"""What the fetch does about the mark of a Timesheet whose entry it has just read in Kimai's open set."""

	MARKED_AT = datetime(2026, 11, 30, 8, 0)

	def test_with_the_mark_on_an_entry_that_is_not_flagged_yet_is_flagged(self):
		assert fetch_rules.seen_open(marks=True, pending=0, exported_at=None) is fetch_rules.Seen.FLAG
		assert fetch_rules.seen_open(marks=True, pending=None, exported_at="") is fetch_rules.Seen.FLAG
		# Kimai took the mark once and shows none now: the entry is marked again.
		assert (
			fetch_rules.seen_open(marks=True, pending=0, exported_at=self.MARKED_AT) is fetch_rules.Seen.FLAG
		)

	def test_with_the_mark_on_a_flagged_entry_is_left_to_the_catch_up(self):
		assert fetch_rules.seen_open(marks=True, pending=1, exported_at=None) is fetch_rules.Seen.KEEP

	def test_with_the_mark_off_an_entry_that_carries_nothing_of_a_mark_is_left_as_it_is(self):
		assert fetch_rules.seen_open(marks=False, pending=0, exported_at=None) is fetch_rules.Seen.KEEP
		assert fetch_rules.seen_open(marks=False, pending=None, exported_at="") is fetch_rules.Seen.KEEP

	def test_with_the_mark_off_a_flag_or_a_time_of_the_mark_is_forgotten_as_kimai_shows_the_entry_open(self):
		assert fetch_rules.seen_open(marks=False, pending=1, exported_at=None) is fetch_rules.Seen.FORGET
		assert (
			fetch_rules.seen_open(marks=False, pending=0, exported_at=self.MARKED_AT)
			is fetch_rules.Seen.FORGET
		)
		assert (
			fetch_rules.seen_open(marks=False, pending=1, exported_at=self.MARKED_AT)
			is fetch_rules.Seen.FORGET
		)

	def test_the_values_are_stable(self):
		assert [seen.value for seen in fetch_rules.Seen] == ["flag", "forget", "keep"]
