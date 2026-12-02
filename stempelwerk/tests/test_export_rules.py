"""The rules of the export mark in Kimai, without a bench: which Kimai ids an invoice stands for, which state each
entry must have in Kimai, how one marking attempt is classified, and what a run reports."""

import pytest

from stempelwerk.billing import export_rules
from stempelwerk.billing.export_rules import Attempt, Outcome, Target
from stempelwerk.kimai.fetch_result import Detail, Reason

MARK = Target("TS-0001", 11, True)
RELEASE = Target("TS-0002", 12, False)


class TestAppTimesheets:
	def test_only_listed_timesheets_with_a_kimai_id_count_each_once_in_name_order(self):
		rows = [
			("TS-0003", "31"),
			("TS-0001", "11"),
			("TS-0003", "31"),
			("TS-0002", None),
			("TS-0004", ""),
			(None, None),
			("", "5"),
		]
		assert export_rules.app_timesheets(rows) == ("TS-0001", "TS-0003")

	def test_a_kimai_id_the_app_would_not_have_written_is_left_alone(self):
		# A value a person keyed cannot be told apart from a real id, so no request is sent for it.
		assert export_rules.app_timesheets([("TS-0001", "011"), ("TS-0002", "x")]) == ()

	def test_an_invoice_of_no_app_timesheet_stands_for_nothing(self):
		assert export_rules.app_timesheets([]) == ()


class TestWantedState:
	def test_an_entry_on_a_submitted_invoice_must_be_exported(self):
		assert export_rules.wanted_exported([(2, False), (1, False)]) is True

	def test_a_cancelled_or_draft_invoice_does_not_export_the_entry(self):
		assert export_rules.wanted_exported([(2, False), (0, False)]) is False

	def test_a_credit_note_alone_does_not_export_the_entry(self):
		assert export_rules.wanted_exported([(1, True)]) is False

	def test_an_entry_on_no_invoice_is_not_exported(self):
		assert export_rules.wanted_exported([]) is False


class TestTargets:
	def test_each_timesheet_gets_its_kimai_id_and_the_state_its_invoices_ask_for(self):
		rows = [("TS-0002", "12"), ("TS-0001", "11")]
		listings = [("TS-0001", 1, False), ("TS-0002", 2, False), ("TS-0002", 1, True)]
		assert export_rules.targets(rows, listings) == (MARK, RELEASE)

	def test_a_timesheet_without_a_readable_kimai_id_is_no_target(self):
		assert export_rules.targets([("TS-0001", None), ("TS-0002", "0")], []) == ()

	def test_a_timesheet_is_a_target_once(self):
		assert export_rules.targets([("TS-0001", "11"), ("TS-0001", "11")], [("TS-0001", 1, False)]) == (
			MARK,
		)


class TestAttempt:
	@pytest.mark.parametrize(("changed", "outcome"), [(True, Outcome.DONE), (False, Outcome.ALREADY)])
	def test_an_answer_of_kimai_settles_the_entry(self, changed, outcome):
		attempt = export_rules.succeeded(MARK, changed=changed)
		assert attempt == Attempt(MARK, outcome, outcome.value)
		assert attempt.settled

	def test_an_entry_gone_in_kimai_leaves_nothing_to_mark_and_is_not_pending(self):
		attempt = export_rules.failed(MARK, "entry_gone")
		assert (attempt.outcome, attempt.code, attempt.settled) == (Outcome.GONE, "entry_gone", True)

	@pytest.mark.parametrize(
		"code",
		["unreachable", "timeout", "server_error", "permission_missing", "export_conflict", "token_refused"],
	)
	def test_every_other_failure_stays_pending_with_its_code(self, code):
		attempt = export_rules.failed(RELEASE, code)
		assert (attempt.outcome, attempt.code, attempt.settled) == (Outcome.PENDING, code, False)

	def test_settings_that_allow_no_request_leave_the_entry_pending(self):
		attempt = export_rules.unattempted(MARK, export_rules.SETTINGS_INCOMPLETE)
		assert (attempt.outcome, attempt.code, attempt.settled) == (
			Outcome.PENDING,
			"settings_incomplete",
			False,
		)
		assert export_rules.SETTINGS_DISABLED == "settings_disabled"

	@pytest.mark.parametrize("code", ["", "Unreachable", "has space", None, 3])
	def test_a_code_must_be_stable(self, code):
		with pytest.raises(ValueError, match="stable"):
			export_rules.failed(MARK, code)

	@pytest.mark.parametrize("code", ["unreachable", "timeout", "tls", "insecure_address"])
	def test_a_transport_failure_ends_the_round(self, code):
		# Every further request would wait for the same unreachable Kimai.
		assert export_rules.ends_round(export_rules.failed(MARK, code))

	@pytest.mark.parametrize("code", ["permission_missing", "export_conflict", "server_error", "entry_gone"])
	def test_a_failure_of_one_entry_does_not_end_the_round(self, code):
		assert not export_rules.ends_round(export_rules.failed(MARK, code))

	def test_a_settled_entry_does_not_end_the_round(self):
		assert not export_rules.ends_round(export_rules.succeeded(MARK, changed=True))


class TestRecheck:
	"""The decision taken just before the pending flag is cleared: Kimai was asked without a lock, so the invoices
	may have changed since the state it was set to was derived."""

	@pytest.mark.parametrize("wanted", [True, False])
	def test_the_flag_is_cleared_when_the_wanted_state_is_still_the_one_kimai_was_set_to(self, wanted):
		assert export_rules.clears_flag(wanted, wanted, wanted) is True

	@pytest.mark.parametrize(("before", "now"), [(True, False), (False, True)])
	def test_the_flag_stays_when_an_invoice_was_submitted_or_cancelled_in_between(self, before, now):
		assert export_rules.clears_flag(before, now, before) is False

	@pytest.mark.parametrize(("before", "now"), [(True, True), (False, False), (True, False), (False, True)])
	def test_the_flag_stays_when_kimai_was_set_to_another_state_than_the_one_derived(self, before, now):
		# Cannot happen while the target carries the derived state; should it ever, it is not settled.
		assert export_rules.clears_flag(before, now, not before) is False

	@pytest.mark.parametrize(("before", "now"), [(True, True), (True, False), (False, True)])
	def test_an_entry_gone_in_kimai_is_settled_whatever_the_invoices_ask_for_now(self, before, now):
		assert export_rules.clears_flag(before, now, None) is True

	@pytest.mark.parametrize("changed", [True, False])
	def test_an_unchanged_wanted_state_keeps_the_attempt(self, changed):
		attempt = export_rules.succeeded(MARK, changed=changed)
		assert export_rules.rechecked(attempt, wanted_now=True) is attempt

	def test_a_changed_wanted_state_turns_the_attempt_pending_with_the_state_now_wanted(self):
		attempt = export_rules.rechecked(export_rules.succeeded(MARK, changed=True), wanted_now=False)
		assert attempt == Attempt(Target("TS-0001", 11, False), Outcome.PENDING, export_rules.STATE_CHANGED)
		assert not attempt.settled
		assert export_rules.summarise([attempt]).to_release == 1
		(detail,) = export_rules.details([attempt])
		assert detail.text.startswith("state_changed: not yet released")

	def test_an_entry_gone_in_kimai_stays_settled(self):
		attempt = export_rules.failed(RELEASE, "entry_gone")
		assert export_rules.rechecked(attempt, wanted_now=True) is attempt

	def test_a_pending_attempt_is_left_as_it_is(self):
		attempt = export_rules.failed(MARK, "export_conflict")
		assert export_rules.rechecked(attempt, wanted_now=False) is attempt

	def test_an_entry_another_round_is_settling_stays_pending_without_a_request(self):
		attempt = export_rules.unattempted(MARK, export_rules.BUSY)
		assert (attempt.outcome, attempt.code, export_rules.ends_round(attempt)) == (
			Outcome.PENDING,
			"busy",
			False,
		)


def attempts() -> list[Attempt]:
	return [
		export_rules.succeeded(MARK, changed=True),
		export_rules.succeeded(RELEASE, changed=False),
		export_rules.failed(Target("TS-0003", 13, True), "entry_gone"),
		export_rules.failed(Target("TS-0004", 14, True), "unreachable"),
		export_rules.unattempted(Target("TS-0005", 15, True), "unreachable"),
		export_rules.failed(Target("TS-0006", 16, False), "permission_missing"),
	]


class TestSummary:
	def test_the_summary_counts_each_outcome_and_the_pending_direction(self):
		summary = export_rules.summarise(attempts())
		assert (summary.done, summary.already, summary.gone) == (1, 1, 1)
		assert (summary.to_mark, summary.to_release, summary.pending) == (2, 1, 3)
		assert summary.settled == 3
		assert summary.needs_notice

	def test_a_round_where_everything_went_through_needs_no_notice(self):
		summary = export_rules.summarise([export_rules.succeeded(MARK, changed=True)])
		assert (summary.pending, summary.needs_notice) == (0, False)

	def test_an_entry_gone_in_kimai_is_reported(self):
		assert export_rules.summarise([export_rules.failed(MARK, "entry_gone")]).needs_notice

	def test_no_attempt_sums_to_nothing(self):
		summary = export_rules.summarise([])
		assert (summary.settled, summary.pending, summary.needs_notice) == (0, 0, False)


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
		assert "released" in texts[3]

	def test_settled_entries_need_no_detail(self):
		assert export_rules.details([export_rules.succeeded(MARK, changed=False)]) == ()


class TestReported:
	def test_an_entry_left_only_because_another_round_holds_it_is_not_reported(self):
		# The round holding the entry's lock is asking Kimai about it at that moment; the entry stays pending and is
		# counted by the fetch, but nobody is told that Kimai could not be updated.
		busy = export_rules.unattempted(MARK, export_rules.BUSY)
		assert export_rules.reported([busy]) == ()
		assert not export_rules.summarise(export_rules.reported([busy])).needs_notice
		assert export_rules.summarise([busy]).pending == 1

	def test_every_other_outcome_is_reported_in_its_order(self):
		kept = [
			export_rules.failed(MARK, "forbidden"),
			export_rules.unattempted(RELEASE, export_rules.SETTINGS_DISABLED),
			export_rules.failed(RELEASE, export_rules.ENTRY_GONE),
			export_rules.succeeded(MARK, changed=True),
			Attempt(RELEASE, Outcome.PENDING, export_rules.STATE_CHANGED),
		]
		busy = export_rules.unattempted(RELEASE, export_rules.BUSY)
		assert export_rules.reported([kept[0], busy, *kept[1:]]) == tuple(kept)

	def test_an_entry_whose_lock_could_not_be_asked_for_is_reported(self):
		# The cache that holds the entry locks could not be reached: no other round is known to be asking Kimai, so
		# nobody would report the entry if this round did not.
		unavailable = export_rules.unattempted(MARK, export_rules.LOCK_UNAVAILABLE)
		assert export_rules.LOCK_UNAVAILABLE == "lock_unavailable"
		assert export_rules.LOCK_UNAVAILABLE != export_rules.BUSY
		assert export_rules.reported([unavailable]) == (unavailable,)
		summary = export_rules.summarise(export_rules.reported([unavailable]))
		assert (summary.needs_notice, summary.pending) == (True, 1)
		(detail,) = export_rules.details([unavailable])
		assert detail.text.startswith("lock_unavailable: not yet marked as exported")


class TestLocked:
	def test_a_settled_attempt_whose_invoices_could_not_be_locked_at_once_stays_pending_and_is_not_reported(
		self,
	):
		for settled in (
			export_rules.succeeded(MARK, changed=True),
			export_rules.failed(RELEASE, export_rules.ENTRY_GONE),
		):
			left = export_rules.locked(settled)
			assert (left.target, left.outcome, left.code) == (
				settled.target,
				Outcome.PENDING,
				export_rules.LOCKED,
			)
			assert export_rules.reported([left]) == ()
			assert export_rules.summarise([left]).pending == 1
