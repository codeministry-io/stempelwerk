"""The rules of the export mark in Kimai, without a bench: which pending Timesheets stand for an entry to be marked,
how one marking attempt is classified, and what a round reports."""

import pytest

from stempelwerk.kimai import export_rules
from stempelwerk.kimai.export_rules import Attempt, Outcome, Target
from stempelwerk.kimai.fetch_result import Detail, Reason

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

	@pytest.mark.parametrize("code", ["permission_missing", "export_conflict", "server_error", "entry_gone"])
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
