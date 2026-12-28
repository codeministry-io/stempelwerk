"""The result of one fetch run, without a bench: the counters, the outcome that follows from them and the error,
the bounded list of details, the invariants the constructor holds, and the withholding of a secret that slipped into
a text."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from stempelwerk.kimai import fetch_result
from stempelwerk.kimai.fetch_result import (
	MAX_DETAIL_TEXT,
	MAX_DETAILS,
	MAX_ERROR_TEXT,
	Counters,
	Detail,
	FetchResult,
	FetchResultError,
	Outcome,
	Reason,
	outcome_of,
)

STARTED = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)
FINISHED = STARTED + timedelta(seconds=42)
# Invented, never the token of a real Kimai.
SECRET = "invented-kimai-token-4711"
WITHHELD = "withheld"


def result(**values) -> FetchResult:
	return FetchResult(**{"started": STARTED, "finished": FINISHED, **values})


class TestCounters:
	def test_every_counter_starts_at_zero(self):
		counters = Counters()
		assert (
			counters.read,
			counters.created,
			counters.updated,
			counters.unchanged,
			counters.removed,
			counters.skipped_running,
			counters.refused,
			counters.not_saved,
			counters.unmapped,
			counters.export_caught_up,
			counters.export_pending,
			counters.marked,
		) == (0,) * 12

	@pytest.mark.parametrize("value", [-1, 1.0, "3", True, None])
	def test_a_counter_that_is_no_non_negative_whole_number_is_refused(self, value):
		with pytest.raises(FetchResultError, match="created"):
			Counters(created=value)

	def test_counters_are_immutable(self):
		counters = Counters(read=3)
		with pytest.raises(AttributeError):
			counters.read = 4  # type: ignore[misc]


class TestDetail:
	def test_a_detail_keeps_entry_reason_and_stripped_text(self):
		detail = Detail(17, Reason.UNREADABLE, "  begin is missing  ")
		assert (detail.entry_id, detail.reason, detail.text) == (17, Reason.UNREADABLE, "begin is missing")

	def test_a_detail_may_have_no_entry_id_when_the_entry_had_none(self):
		assert Detail(None, Reason.UNREADABLE, "entry must be an object").entry_id is None

	def test_the_reason_may_be_given_by_its_stable_value(self):
		assert Detail(5, "not_saved", "refused by ERPNext").reason is Reason.NOT_SAVED

	def test_the_reason_values_are_stable(self):
		assert [reason.value for reason in Reason] == [
			"unreadable",
			"not_saved",
			"export",
			"own_only",
			"undistributed",
		]

	@pytest.mark.parametrize("reason", ["broken", 3, None])
	def test_an_unknown_reason_is_refused(self, reason):
		with pytest.raises(FetchResultError, match="reason"):
			Detail(5, reason, "text")

	@pytest.mark.parametrize("entry_id", [0, -4, "5", True, 1.5])
	def test_an_entry_id_that_is_no_positive_whole_number_is_refused(self, entry_id):
		with pytest.raises(FetchResultError, match="entry id"):
			Detail(entry_id, Reason.UNREADABLE, "text")

	@pytest.mark.parametrize("text", ["", "   ", None, 7])
	def test_a_detail_without_text_is_refused(self, text):
		with pytest.raises(FetchResultError, match="text"):
			Detail(5, Reason.UNREADABLE, text)

	def test_a_long_text_is_clipped_so_a_log_record_stays_small(self):
		text = Detail(5, Reason.UNREADABLE, "x" * (MAX_DETAIL_TEXT + 30)).text
		assert len(text) == MAX_DETAIL_TEXT
		assert text.endswith("…")

	def test_a_text_of_exactly_the_limit_is_kept_whole(self):
		assert Detail(5, Reason.UNREADABLE, "y" * MAX_DETAIL_TEXT).text == "y" * MAX_DETAIL_TEXT


class TestOutcome:
	def test_the_outcome_values_are_stable(self):
		assert [outcome.value for outcome in Outcome] == ["success", "partial", "failed"]

	def test_a_run_without_refusals_and_error_succeeded(self):
		assert outcome_of(Counters(read=4, created=4), None) is Outcome.SUCCESS

	@pytest.mark.parametrize("counters", [Counters(refused=1), Counters(not_saved=2)])
	def test_a_run_with_refused_or_unsaved_entries_is_partial(self, counters):
		assert outcome_of(counters, None) is Outcome.PARTIAL

	def test_a_run_with_an_error_failed_whatever_the_counters_say(self):
		assert outcome_of(Counters(read=4, refused=1), "timeout") is Outcome.FAILED

	def test_the_result_derives_its_outcome_so_it_cannot_contradict_counters_and_error(self):
		assert result().outcome is Outcome.SUCCESS
		assert result(counters=Counters(read=1, refused=1)).outcome is Outcome.PARTIAL
		failed = result(error_code="timeout", error_message="Kimai did not answer in time.")
		assert failed.outcome is Outcome.FAILED


class TestFetchResult:
	def test_a_result_keeps_what_it_was_given(self):
		details = (Detail(9, Reason.NOT_SAVED, "Timesheet refused"),)
		done = result(counters=Counters(read=3, created=2, not_saved=1), details=details)
		assert (done.started, done.finished, done.counters.created, done.details, done.details_omitted) == (
			STARTED,
			FINISHED,
			2,
			details,
			0,
		)
		assert (done.error_code, done.error_message) == (None, None)

	def test_a_result_is_immutable(self):
		with pytest.raises(AttributeError):
			result().error_code = "timeout"  # type: ignore[misc]

	def test_details_given_as_a_list_are_kept_as_a_tuple(self):
		done = result(counters=Counters(refused=1), details=[Detail(1, Reason.UNREADABLE, "no begin")])
		assert isinstance(done.details, tuple)

	@pytest.mark.parametrize("moment", ["started", "finished"])
	def test_a_naive_moment_is_refused(self, moment):
		with pytest.raises(FetchResultError, match=moment):
			result(**{moment: datetime(2026, 11, 30, 9, 0)})

	def test_a_moment_that_is_no_datetime_is_refused(self):
		with pytest.raises(FetchResultError, match="started"):
			result(started="2026-11-30T09:00:00+00:00")

	def test_moments_in_different_zones_compare_as_instants(self):
		later_in_berlin = (STARTED + timedelta(minutes=1)).astimezone(timezone(timedelta(hours=1)))
		assert result(finished=later_in_berlin).finished == later_in_berlin

	def test_a_run_that_finished_before_it_started_is_refused(self):
		with pytest.raises(FetchResultError, match="finished"):
			result(finished=STARTED - timedelta(seconds=1))

	def test_a_run_may_finish_at_the_instant_it_started(self):
		assert result(finished=STARTED).finished == STARTED

	def test_counters_of_another_kind_are_refused(self):
		with pytest.raises(FetchResultError, match="counters"):
			result(counters={"read": 1})

	def test_an_error_code_needs_its_person_readable_message(self):
		with pytest.raises(FetchResultError, match="message"):
			result(error_code="timeout")

	def test_a_message_without_an_error_code_is_refused(self):
		with pytest.raises(FetchResultError, match="code"):
			result(error_message="Something went wrong.")

	@pytest.mark.parametrize("code", ["", "Timeout", "time out", "9lives", "x" * 65, 404])
	def test_an_error_code_must_be_a_stable_lower_case_code(self, code):
		with pytest.raises(FetchResultError, match="code"):
			result(error_code=code, error_message="Kimai did not answer in time.")

	def test_an_error_code_of_the_kimai_client_is_accepted(self):
		from stempelwerk.kimai.client import ErrorCode

		failed = result(error_code=ErrorCode.TIMEOUT, error_message="Kimai did not answer in time.")
		assert failed.error_code == "timeout"

	@pytest.mark.parametrize("message", ["", "  ", 12])
	def test_an_empty_or_non_text_message_is_refused(self, message):
		with pytest.raises(FetchResultError, match="message"):
			result(error_code="timeout", error_message=message)

	def test_a_long_message_is_clipped(self):
		failed = result(error_code="server_error", error_message="z" * (MAX_ERROR_TEXT + 1))
		assert len(failed.error_message) == MAX_ERROR_TEXT

	def test_a_detail_of_another_kind_is_refused(self):
		with pytest.raises(FetchResultError, match="detail"):
			result(counters=Counters(refused=1), details=[(1, "unreadable", "no begin")])

	@pytest.mark.parametrize("omitted", [-1, "2", True])
	def test_an_omitted_count_that_is_no_non_negative_whole_number_is_refused(self, omitted):
		with pytest.raises(FetchResultError, match="omitted"):
			result(details_omitted=omitted)

	def test_more_details_than_the_cap_are_cut_and_counted(self):
		many = [Detail(number, Reason.UNREADABLE, "no begin") for number in range(1, MAX_DETAILS + 8)]
		done = result(counters=Counters(read=100, refused=100), details=many)
		assert done.details == tuple(many[:MAX_DETAILS])
		assert done.details_omitted == 7

	def test_the_cap_adds_to_what_the_caller_already_left_out(self):
		many = [Detail(number, Reason.NOT_SAVED, "refused") for number in range(1, MAX_DETAILS + 2)]
		done = result(counters=Counters(read=100, not_saved=100), details=many, details_omitted=3)
		assert done.details_omitted == 4

	@pytest.mark.parametrize(
		("reason", "counters"),
		[(Reason.UNREADABLE, Counters(refused=1)), (Reason.NOT_SAVED, Counters(not_saved=1))],
	)
	def test_more_details_of_a_reason_than_its_counter_are_refused(self, reason, counters):
		details = [Detail(1, reason, "first"), Detail(2, reason, "second")]
		with pytest.raises(FetchResultError, match="details"):
			result(counters=counters, details=details)


class TestWithholding:
	def failed_with_secret(self) -> FetchResult:
		return result(
			counters=Counters(read=2, refused=1, not_saved=1),
			error_code="server_error",
			error_message=f"Kimai answered with an error for Bearer {SECRET}",
			details=[
				Detail(1, Reason.UNREADABLE, f"header was {SECRET}"),
				Detail(2, Reason.NOT_SAVED, "Timesheet refused"),
			],
		)

	def test_a_result_mentions_a_secret_in_its_message_or_a_detail(self):
		assert self.failed_with_secret().mentions(SECRET)
		in_detail_only = result(counters=Counters(refused=1), details=[Detail(1, Reason.UNREADABLE, SECRET)])
		assert in_detail_only.mentions(SECRET)

	def test_a_clean_result_or_an_empty_secret_mentions_nothing(self):
		assert not result().mentions(SECRET)
		assert not self.failed_with_secret().mentions("")
		assert not self.failed_with_secret().mentions(None)

	def test_withholding_replaces_every_text_that_contains_the_secret(self):
		clean = self.failed_with_secret().withholding(SECRET, WITHHELD)
		assert not clean.mentions(SECRET)
		assert clean.error_message == WITHHELD
		assert [detail.text for detail in clean.details] == [WITHHELD, "Timesheet refused"]
		assert (clean.error_code, clean.counters, clean.outcome) == (
			"server_error",
			self.failed_with_secret().counters,
			Outcome.FAILED,
		)

	def test_withholding_keeps_a_result_that_does_not_mention_the_secret(self):
		clean = result()
		assert clean.withholding(SECRET, WITHHELD) is clean
		assert self.failed_with_secret().withholding(None, WITHHELD).mentions(SECRET)

	def test_a_replacement_that_contains_the_secret_is_refused(self):
		with pytest.raises(FetchResultError, match="replacement"):
			self.failed_with_secret().withholding(SECRET, f"was {SECRET}")


def test_the_module_imports_no_frappe():
	assert "frappe" not in fetch_result.__dict__


class TestExportMark:
	def test_a_run_that_leaves_an_export_mark_pending_is_partial(self):
		assert outcome_of(Counters(read=2, export_pending=1), None) is Outcome.PARTIAL

	def test_a_run_that_caught_every_export_mark_up_succeeded(self):
		assert outcome_of(Counters(read=2, export_caught_up=3), None) is Outcome.SUCCESS

	def test_marks_set_after_the_import_leave_a_success(self):
		assert outcome_of(Counters(read=3, created=3, marked=3), None) is Outcome.SUCCESS

	def test_a_mark_is_a_count_like_every_other(self):
		with pytest.raises(FetchResultError, match="marked"):
			Counters(marked=-1)

	def test_export_details_name_pending_or_settled_entries_the_counters_counted(self):
		details = [
			Detail(1, Reason.EXPORT, "unreachable: pending"),
			Detail(2, Reason.EXPORT, "entry_gone: gone"),
		]
		done = result(counters=Counters(export_pending=1, export_caught_up=1), details=details)
		assert done.details == tuple(details)

	def test_an_entry_left_unmarked_because_it_changed_in_kimai_has_a_counter_of_its_own(self):
		assert Counters().export_changed == 0
		with pytest.raises(FetchResultError, match="export_changed"):
			Counters(export_changed=-1)

	def test_a_run_that_left_changed_entries_unmarked_is_no_partial_run(self):
		# Nothing is pending and nothing was refused: the entry is in Kimai's open set, where the next fetch reads it.
		assert outcome_of(Counters(read=2, created=2, marked=1, export_changed=1), None) is Outcome.SUCCESS

	def test_the_detail_of_a_changed_entry_is_counted_by_its_own_counter(self):
		details = [Detail(1, Reason.EXPORT, "entry_changed: changed in Kimai")]
		done = result(counters=Counters(marked=1, export_changed=1), details=details)
		assert done.details == tuple(details)
		with pytest.raises(FetchResultError, match="details"):
			result(counters=Counters(marked=1), details=details)

	def test_more_export_details_than_pending_caught_up_and_changed_entries_are_refused(self):
		details = [Detail(number, Reason.EXPORT, "invented") for number in (1, 2, 3, 4)]
		counters = Counters(export_pending=1, export_caught_up=1, export_changed=1)
		assert len(result(counters=counters, details=details[:3]).details) == 3
		with pytest.raises(FetchResultError, match="details"):
			result(counters=counters, details=details)

	def test_more_export_details_than_pending_and_caught_up_entries_are_refused(self):
		details = [Detail(1, Reason.EXPORT, "first"), Detail(2, Reason.EXPORT, "second")]
		with pytest.raises(FetchResultError, match="details"):
			result(counters=Counters(export_pending=1), details=details)


class TestOwnEntriesOnly:
	"""The warning that every entry read belongs to the API token's own Kimai user (fetch_rules.sole_user)."""

	def test_the_two_counters_start_at_zero(self):
		assert (Counters().users, Counters().own_only) == (0, 0)

	def test_the_warning_alone_leaves_the_run_a_success(self):
		counters = Counters(read=6, created=6, users=1, own_only=6)
		assert outcome_of(counters, None) is Outcome.SUCCESS
		assert result(counters=counters, details=[Detail(None, Reason.OWN_ONLY, "own entries")]).outcome is (
			Outcome.SUCCESS
		)

	def test_the_warning_needs_its_counter(self):
		with pytest.raises(FetchResultError, match="own_only details"):
			result(counters=Counters(read=6, users=1), details=[Detail(None, Reason.OWN_ONLY, "own entries")])

	def test_the_warning_is_named_once_whatever_the_counter_says(self):
		twice = [Detail(None, Reason.OWN_ONLY, "first"), Detail(None, Reason.OWN_ONLY, "second")]
		with pytest.raises(FetchResultError, match="own_only details"):
			result(counters=Counters(read=6, users=1, own_only=6), details=twice)
