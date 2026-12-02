"""The rules of the export mark in Kimai, without a bench: which pending Timesheets stand for an entry to be marked,
how one marking attempt is classified, and what a round reports."""

import dataclasses
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from stempelwerk.kimai import export_rules
from stempelwerk.kimai.export_rules import Attempt, Outcome, Target
from stempelwerk.kimai.fetch_result import Detail, Reason
from stempelwerk.kimai.records import parse_entry
from stempelwerk.tests.test_kimai_records import kimai_entity, kimai_entry
from stempelwerk.timesheet_fields import dump_references, references_of

FIRST = Target("TS-0001", 11)
SECOND = Target("TS-0002", 12)


class TestTargets:
	def test_each_timesheet_gets_its_kimai_id_in_name_order(self):
		assert export_rules.targets([("TS-0002", "12"), ("TS-0001", "11")]) == (FIRST, SECOND)

	@pytest.mark.parametrize("stored", [None, "", "0", "011", "x", " 11"])
	def test_a_timesheet_without_a_kimai_id_the_app_wrote_is_no_target(self, stored):
		# A value a person keyed cannot be told apart from a real id, so no request is sent for it.
		assert export_rules.targets([("TS-0001", stored)]) == ()

	def test_a_timesheet_is_a_target_once(self):
		assert export_rules.targets([("TS-0001", "11"), ("TS-0001", "11")]) == (FIRST,)

	def test_no_pending_timesheet_gives_no_target(self):
		assert export_rules.targets([]) == ()

	def test_a_target_names_no_direction_and_no_invoice(self):
		assert list(Target.__slots__) == ["timesheet", "entry_id"]


class TestRelease:
	"""Deleting a Timesheet: whether Kimai is asked to take the export mark of its entry back."""

	def test_a_marked_timesheet_names_the_entry_to_release(self):
		target = export_rules.release_target("TS-0001", "11", exported_at="2026-11-03 10:00:00", pending=0)
		assert target == FIRST

	def test_a_pending_timesheet_names_its_entry_as_well_since_kimai_may_hold_the_mark(self):
		assert export_rules.release_target("TS-0001", "11", exported_at=None, pending=1) == FIRST

	@pytest.mark.parametrize("pending", [0, None, False])
	def test_a_timesheet_that_was_never_marked_needs_no_release(self, pending):
		assert export_rules.release_target("TS-0001", "11", exported_at=None, pending=pending) is None

	@pytest.mark.parametrize("stored", [None, "", "0", "011", "x", " 11"])
	def test_a_timesheet_without_a_kimai_id_the_app_wrote_is_never_released(self, stored):
		target = export_rules.release_target("TS-0001", stored, exported_at="2026-11-03 10:00:00", pending=1)
		assert target is None

	def test_an_entry_gone_in_kimai_has_no_mark_left_and_counts_as_released(self):
		assert export_rules.released("entry_gone") is True

	@pytest.mark.parametrize(
		"code",
		["unreachable", "timeout", "permission_missing", "export_conflict", "server_error", "not_kimai"],
	)
	def test_every_other_failure_leaves_the_mark_and_refuses_the_delete(self, code):
		assert export_rules.released(code) is False


class TestAttempt:
	@pytest.mark.parametrize(("changed", "outcome"), [(True, Outcome.DONE), (False, Outcome.ALREADY)])
	def test_an_answer_of_kimai_settles_the_entry_as_marked(self, changed, outcome):
		attempt = export_rules.succeeded(FIRST, changed=changed)
		assert attempt == Attempt(FIRST, outcome, outcome.value)
		assert (attempt.settled, attempt.marked) == (True, True)

	def test_an_entry_gone_in_kimai_leaves_nothing_to_mark_and_is_not_pending(self):
		attempt = export_rules.failed(FIRST, "entry_gone")
		assert (attempt.outcome, attempt.code) == (Outcome.GONE, "entry_gone")
		assert (attempt.settled, attempt.marked) == (True, False)

	@pytest.mark.parametrize(
		"code",
		["unreachable", "timeout", "server_error", "permission_missing", "export_conflict", "token_refused"],
	)
	def test_every_other_failure_stays_pending_with_its_code(self, code):
		attempt = export_rules.failed(SECOND, code)
		assert (attempt.outcome, attempt.code) == (Outcome.PENDING, code)
		assert (attempt.settled, attempt.marked) == (False, False)

	@pytest.mark.parametrize("code", ["", "Unreachable", "has space", None, 3])
	def test_a_code_must_be_stable(self, code):
		with pytest.raises(ValueError, match="stable"):
			export_rules.failed(FIRST, code)
		with pytest.raises(ValueError, match="stable"):
			export_rules.unattempted(FIRST, code)

	@pytest.mark.parametrize("code", ["unreachable", "timeout", "tls", "insecure_address"])
	def test_a_transport_failure_ends_the_round(self, code):
		# Every further request would wait for the same unreachable Kimai.
		assert export_rules.ends_round(export_rules.failed(FIRST, code))

	@pytest.mark.parametrize("code", ["export_conflict", "server_error", "entry_gone"])
	def test_a_failure_of_one_entry_does_not_end_the_round(self, code):
		assert not export_rules.ends_round(export_rules.failed(FIRST, code))

	def test_a_settled_entry_does_not_end_the_round(self):
		assert not export_rules.ends_round(export_rules.succeeded(FIRST, changed=True))

	def test_an_entry_another_round_is_settling_stays_pending_without_a_request(self):
		attempt = export_rules.unattempted(FIRST, export_rules.BUSY)
		assert (attempt.outcome, attempt.code, export_rules.ends_round(attempt)) == (
			Outcome.PENDING,
			"busy",
			False,
		)

	def test_an_entry_whose_lock_could_not_be_asked_for_stays_pending_under_its_own_code(self):
		# The cache that holds the entry locks could not be reached: no other round is known to be asking Kimai.
		attempt = export_rules.unattempted(FIRST, export_rules.LOCK_UNAVAILABLE)
		assert export_rules.LOCK_UNAVAILABLE == "lock_unavailable"
		assert export_rules.LOCK_UNAVAILABLE != export_rules.BUSY
		assert (attempt.settled, export_rules.ends_round(attempt)) == (False, False)
		(detail,) = export_rules.details([attempt])
		assert detail.text.startswith("lock_unavailable: not yet marked as exported")


class TestLocked:
	def test_a_settled_attempt_whose_timesheet_could_not_be_locked_in_time_stays_pending(self):
		for settled in (
			export_rules.succeeded(FIRST, changed=True),
			export_rules.succeeded(FIRST, changed=False),
			export_rules.failed(SECOND, export_rules.ENTRY_GONE),
		):
			left = export_rules.locked(settled)
			assert (left.target, left.outcome, left.code) == (
				settled.target,
				Outcome.PENDING,
				export_rules.LOCKED,
			)
			assert (left.settled, left.marked) == (False, False)
			assert export_rules.summarise([left]).pending == 1
			assert not export_rules.ends_round(left)


def attempts() -> list[Attempt]:
	return [
		export_rules.succeeded(FIRST, changed=True),
		export_rules.succeeded(SECOND, changed=False),
		export_rules.failed(Target("TS-0003", 13), "entry_gone"),
		export_rules.failed(Target("TS-0004", 14), "unreachable"),
		export_rules.unattempted(Target("TS-0005", 15), "unreachable"),
		export_rules.failed(Target("TS-0006", 16), "permission_missing"),
	]


class TestSummary:
	def test_the_summary_counts_each_outcome(self):
		summary = export_rules.summarise(attempts())
		assert (summary.done, summary.already, summary.gone, summary.pending) == (1, 1, 1, 3)
		assert (summary.marked, summary.settled) == (2, 3)

	def test_no_attempt_sums_to_nothing(self):
		summary = export_rules.summarise([])
		assert (summary.marked, summary.settled, summary.pending) == (0, 0, 0)

	def test_the_summary_reads_its_attempts_once(self):
		summary = export_rules.summarise(iter(attempts()))
		assert (summary.settled, summary.pending) == (3, 3)


class TestDetails:
	def test_pending_and_gone_entries_are_named_by_id_and_code_never_by_kimai_text(self):
		details = export_rules.details(attempts())
		assert [detail.entry_id for detail in details] == [13, 14, 15, 16]
		assert {detail.reason for detail in details} == {Reason.EXPORT}
		assert all(isinstance(detail, Detail) for detail in details)
		texts = [detail.text for detail in details]
		assert texts[0].startswith("entry_gone: ")
		assert texts[1].startswith("unreachable: ")
		assert "marked as exported" in texts[1]
		assert texts[3].startswith("permission_missing: ")
		assert "next fetch" in texts[3]

	def test_settled_entries_need_no_detail(self):
		assert export_rules.details([export_rules.succeeded(FIRST, changed=False)]) == ()

	def test_no_detail_names_an_invoice(self):
		assert not [detail for detail in export_rules.details(attempts()) if "invoice" in detail.text.lower()]


BERLIN = ZoneInfo("Europe/Berlin")
# What the fetch stored of the entry of kimai_entry(): the begin as the wall-clock time of the site and the references.
REFERENCES = dump_references(references_of(parse_entry(kimai_entry())))
FROM_TIME = datetime(2026, 11, 3, 9, 0)


def stored(from_time=FROM_TIME, references=REFERENCES):
	return export_rules.stored_of([from_time], references)


def same(data, held=None, zone=BERLIN) -> bool:
	return export_rules.same_entry(data, stored() if held is None else held, zone)


class TestChangedInKimai:
	"""An entry is marked only while Kimai still shows what its Timesheet was stored from: the mark locks the entry
	in Kimai, and no later fetch reads a marked entry again."""

	def test_the_entry_the_timesheet_was_stored_from_is_the_same(self):
		assert same(kimai_entity()) is True

	def test_the_begin_is_compared_as_the_wall_clock_time_of_the_site(self):
		# The same instant written in another zone is the same begin; the site's zone decides the stored time.
		utc = kimai_entity(begin="2026-11-03T08:00:00+0000", end="2026-11-03T10:30:00+0000")
		assert same(utc) is True
		assert same(kimai_entity(), zone=timezone(timedelta(hours=3))) is False

	@pytest.mark.parametrize(
		"changes",
		[
			{"begin": "2026-11-03T09:15:00+0100", "end": "2026-11-03T11:45:00+0100"},
			{"end": "2026-11-03T12:00:00+0100"},
			{"break": 0},
			{"duration": 7200},
			{"duration": None},
			{"user": 8},
			{"project": 32},
			{"activity": 6},
			{"description": "Workshop on the new order form, second part"},
			{"description": None},
			{"billable": False},
			{"end": None},
		],
	)
	def test_an_entry_edited_in_kimai_is_not_the_same(self, changes):
		assert same(kimai_entity(**changes)) is False

	def test_fields_the_app_does_not_store_change_nothing(self):
		assert same(kimai_entity(tags=["other"], rate=1.0, metaFields=[], exported=True)) is True

	@pytest.mark.parametrize("data", [None, [], "entry", {"id": 4711}, kimai_entry()])
	def test_an_answer_that_cannot_be_read_is_not_the_same(self, data):
		# The list form with objects is not what the single read answers; nothing is guessed from it.
		assert same(data) is False

	def test_without_readable_stored_values_nothing_is_the_same(self):
		assert export_rules.same_entry(kimai_entity(), None, BERLIN) is False

	@pytest.mark.parametrize(
		("from_times", "references"),
		[
			([], REFERENCES),
			([FROM_TIME, FROM_TIME], REFERENCES),
			([None], REFERENCES),
			(["2026-11-03 09:00:00"], REFERENCES),
			([FROM_TIME], None),
			([FROM_TIME], "{}"),
			([FROM_TIME], "not json"),
		],
	)
	def test_a_timesheet_that_is_not_the_one_row_the_app_wrote_with_readable_references_holds_nothing(
		self, from_times, references
	):
		assert export_rules.stored_of(from_times, references) is None

	def test_references_without_the_digest_of_the_description_cannot_confirm_the_entry(self):
		# References of version 1 do not say what Kimai sent as the description; the next fetch writes the digest.
		old = dataclasses.replace(references_of(parse_entry(kimai_entry())), description_digest=None)
		held = export_rules.stored_of([FROM_TIME], dump_references(old))
		assert held is not None
		assert export_rules.same_entry(kimai_entity(), held, BERLIN) is False

	def test_an_entry_that_changed_is_settled_without_a_mark_and_reported(self):
		attempt = export_rules.changed_in_kimai(FIRST)
		assert attempt == Attempt(FIRST, Outcome.CHANGED, "entry_changed")
		# The flag goes, so the next fetch reads the entry in Kimai's open set like any other; Kimai holds no mark.
		assert (attempt.settled, attempt.marked) == (True, False)
		assert not export_rules.ends_round(attempt)
		summary = export_rules.summarise([attempt, export_rules.succeeded(SECOND, changed=True)])
		assert (summary.changed, summary.marked, summary.settled, summary.pending) == (1, 1, 2, 0)
		(detail,) = export_rules.details([attempt])
		assert (detail.entry_id, detail.reason) == (11, Reason.EXPORT)
		assert detail.text.startswith("entry_changed: ")
		assert "next fetch" in detail.text
		assert export_rules.locked(attempt).outcome is Outcome.PENDING


class TestRoundEnds:
	"""A round ends early on what would repeat for every entry that follows, and on its time budget: the fetch is a
	queue job with a timeout, and each entry costs two requests to Kimai."""

	@pytest.mark.parametrize("code", ["permission_missing", "token_refused"])
	def test_an_answer_that_refuses_the_token_or_its_permission_ends_the_round(self, code):
		assert export_rules.ends_round(export_rules.failed(FIRST, code))

	@pytest.mark.parametrize(
		"code", ["export_conflict", "server_error", "not_kimai", "unexpected_error", "locked"]
	)
	def test_a_failure_that_concerns_one_entry_does_not_end_the_round(self, code):
		assert not export_rules.ends_round(export_rules.failed(FIRST, code))
		assert not export_rules.ends_round(export_rules.failed(FIRST, "entry_gone"))

	def test_a_missing_permission_ends_the_round_only_after_a_fixed_number_in_a_row(self):
		# Kimai decides the permission per entry, by its owner, so one refusal says nothing about the next entry.
		refused = export_rules.failed(FIRST, "permission_missing")
		assert export_rules.PERMISSION_REFUSALS == 3
		count = 0
		for _ in range(export_rules.PERMISSION_REFUSALS - 1):
			count = export_rules.refusals_in_a_row(count, refused)
			assert not export_rules.ends_round(refused, count)
		count = export_rules.refusals_in_a_row(count, refused)
		assert count == export_rules.PERMISSION_REFUSALS
		assert export_rules.ends_round(refused, count)

	@pytest.mark.parametrize(
		"attempt",
		[
			export_rules.succeeded(FIRST, changed=True),
			export_rules.succeeded(FIRST, changed=False),
			export_rules.failed(FIRST, "entry_gone"),
			export_rules.changed_in_kimai(FIRST),
			export_rules.failed(FIRST, "server_error"),
			export_rules.unattempted(FIRST, export_rules.BUSY),
		],
	)
	def test_any_other_attempt_ends_the_row_of_refusals(self, attempt):
		assert export_rules.refusals_in_a_row(export_rules.PERMISSION_REFUSALS - 1, attempt) == 0
		assert not export_rules.ends_round(attempt, 0)

	def test_a_refused_token_ends_the_round_at_once_and_counts_as_no_refused_permission(self):
		# A 401 is the same answer for every entry: Kimai does not know the token.
		refused = export_rules.failed(FIRST, "token_refused")
		assert export_rules.refusals_in_a_row(0, refused) == 0
		assert export_rules.ends_round(refused, 0)

	def test_an_entry_the_round_did_not_get_to_stays_pending_with_the_code_that_stopped_it(self):
		left = export_rules.left_pending(SECOND, export_rules.TIME_BUDGET)
		assert export_rules.TIME_BUDGET == "time_budget"
		assert (left.target, left.outcome, left.code, left.skipped) == (
			SECOND,
			Outcome.PENDING,
			"time_budget",
			True,
		)
		assert (left.settled, left.marked) == (False, False)
		assert export_rules.failed(FIRST, "permission_missing").skipped is False
		assert export_rules.unattempted(FIRST, export_rules.BUSY).skipped is False
		with pytest.raises(ValueError, match="stable"):
			export_rules.left_pending(FIRST, "Time Budget")

	def test_the_entries_a_stopped_round_left_are_counted_each_and_reported_once(self):
		third, fourth = Target("TS-0003", 13), Target("TS-0004", 14)
		round_ = [
			export_rules.succeeded(FIRST, changed=True),
			export_rules.failed(SECOND, "permission_missing"),
			export_rules.left_pending(third, "permission_missing"),
			export_rules.left_pending(fourth, "permission_missing"),
		]
		assert export_rules.summarise(round_).pending == 3
		asked, rest = export_rules.details(round_)
		assert (asked.entry_id, asked.reason) == (12, Reason.EXPORT)
		assert asked.text.startswith("permission_missing: not yet marked")
		# One row for all the others: it names no entry, the code that stopped the round, and how many wait.
		assert (rest.entry_id, rest.reason) == (None, Reason.EXPORT)
		assert rest.text.startswith("permission_missing: ")
		assert "2 more" in rest.text
		assert "next fetch" in rest.text

	def test_a_round_that_ran_out_of_time_before_an_entry_reports_the_rest_in_one_row(self):
		(only,) = export_rules.details([export_rules.left_pending(FIRST, "time_budget")])
		assert only.entry_id is None
		assert only.text.startswith("time_budget: ")
		assert "1 more" in only.text

	def test_the_round_after_a_stopped_one_starts_behind_the_entry_it_stopped_at(self):
		third = Target("TS-0003", 13)
		targets = (FIRST, SECOND, third)
		# In name order from the entry after the one named, around to it: an entry Kimai refuses every time is then
		# the last of the next round instead of the first, and the entries behind it get their turn.
		assert export_rules.resume_after(targets, "TS-0001") == (SECOND, third, FIRST)
		assert export_rules.resume_after(targets, "TS-0002") == (third, FIRST, SECOND)
		assert export_rules.resume_after(targets, "TS-0003") == targets
		# A name that is no target any more still has its place in the order.
		assert export_rules.resume_after(targets, "TS-00015") == (SECOND, third, FIRST)

	@pytest.mark.parametrize("after", [None, "", 7, "TS-9999"])
	def test_without_a_place_to_resume_the_round_keeps_the_order_of_the_names(self, after):
		assert export_rules.resume_after((FIRST, SECOND), after) == (FIRST, SECOND)
		assert export_rules.resume_after((), after) == ()
