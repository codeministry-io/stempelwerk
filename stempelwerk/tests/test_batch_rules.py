"""The decisions of the billing run's job without a bench: what the run does with each customer of the overview,
what a refused draft becomes, the progress payload, the hours of a row and when a run counts as dead. All data is
invented."""

from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from stempelwerk.billing import batch_rules
from stempelwerk.billing.batch_rules import (
	FAILURE_CODES,
	JOB_PREFIX,
	QUEUE_GRACE,
	STALE_AFTER,
	UNEXPECTED_ERROR,
	classify,
	hours,
	is_stale,
	job_id,
	progress,
	skip_for,
)
from stempelwerk.billing.draft_plan import DraftRefusal
from stempelwerk.billing.preview import CustomerStatus
from stempelwerk.billing.run_rules import SKIP_REASONS, CustomerOutcome, Outcome, RunError, RunState

NOW = datetime(2026, 12, 2, 10, 0)

# --- what the run does with a row of the overview ----------------------------------------------------------------


def test_a_ready_customer_is_attempted():
	assert skip_for(CustomerStatus.READY, 0) is None
	# A ready customer with an entry without a rate is attempted too: create_draft reads it afresh and refuses.
	assert skip_for("ready", 2) is None


def test_a_blocked_customer_is_skipped_as_blocked_whatever_its_rates():
	assert skip_for(CustomerStatus.BLOCKED, 0) is Outcome.BLOCKED
	assert skip_for("blocked", 3) is Outcome.BLOCKED


def test_a_customer_with_nothing_open_is_skipped_as_such():
	assert skip_for(CustomerStatus.NOTHING_OPEN, 0) is Outcome.NOTHING_OPEN


def test_nothing_open_because_of_missing_rates_is_skipped_for_the_missing_rate():
	# The order of draft_plan.refusal: a missing rate is named before an empty invoice.
	assert skip_for(CustomerStatus.NOTHING_OPEN, 1) is Outcome.NO_RATE


@pytest.mark.parametrize("status", ["Ready", "unknown", None, 1])
def test_a_status_outside_the_closed_set_is_refused(status):
	with pytest.raises(RunError, match="status"):
		skip_for(status, 0)


@pytest.mark.parametrize("count", [-1, True, 1.0, "1", None])
def test_the_count_of_entries_without_a_rate_is_a_whole_number(count):
	with pytest.raises(RunError, match="rate"):
		skip_for(CustomerStatus.READY, count)


# --- what a refused draft becomes --------------------------------------------------------------------------------


@pytest.mark.parametrize(
	("refusal", "outcome"),
	[
		(DraftRefusal.BLOCKED, Outcome.BLOCKED),
		(DraftRefusal.NOTHING_BILLABLE, Outcome.NOTHING_OPEN),
		(DraftRefusal.NO_RATE, Outcome.NO_RATE),
	],
)
def test_a_refusal_the_preview_decides_is_a_skip_with_its_fixed_code(refusal, outcome):
	assert classify(refusal.value) == (outcome, SKIP_REASONS[outcome])


@pytest.mark.parametrize("refusal", sorted(FAILURE_CODES))
def test_any_other_refusal_is_a_failure_under_its_own_code(refusal):
	assert classify(refusal) == (Outcome.FAILED, refusal)


def test_the_failure_codes_are_every_refusal_that_is_no_skip():
	skips = {
		DraftRefusal.BLOCKED,
		DraftRefusal.NOTHING_BILLABLE,
		DraftRefusal.NO_RATE,
		DraftRefusal.OTHER_COMPANY,
		DraftRefusal.HIDDEN_ENTRIES,
	}
	assert frozenset(code.value for code in DraftRefusal if code not in skips) == FAILURE_CODES


@pytest.mark.parametrize("refusal", [None, "", "something_new", 3, "No Rate"])
def test_an_error_without_a_known_refusal_is_an_unexpected_failure(refusal):
	assert classify(refusal) == (Outcome.FAILED, UNEXPECTED_ERROR)


def test_every_classified_pair_makes_a_valid_outcome():
	for refusal in [*DraftRefusal, None]:
		outcome, code = classify(refusal)
		row = CustomerOutcome("Invented Customer", outcome, reason_code=code, reason_text="Invented reason.")
		assert row.reason_code == code


# --- the hours of a row ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
	("seconds", "expected"),
	[(0, Decimal("0")), (900, Decimal("0.25")), (5400, Decimal("1.5")), (3000, Decimal("0.8333"))],
)
def test_the_hours_of_billed_seconds_to_four_places(seconds, expected):
	assert hours(seconds) == expected


@pytest.mark.parametrize("seconds", [-1, True, 1.5, "900", None])
def test_the_seconds_are_a_whole_number_of_at_least_zero(seconds):
	with pytest.raises(RunError, match="seconds"):
		hours(seconds)


# --- the progress payload ----------------------------------------------------------------------------------------


def test_the_progress_payload_has_the_keys_of_the_contract():
	assert progress("SW-RUN-2026-00001", 1, 3, False) == {
		"run": "SW-RUN-2026-00001",
		"done": 1,
		"total": 3,
		"finished": False,
	}
	assert progress("SW-RUN-2026-00001", 3, 3, True) == {
		"run": "SW-RUN-2026-00001",
		"done": 3,
		"total": 3,
		"finished": True,
	}
	assert progress("SW-RUN-2026-00001", 0, 0, True)["finished"] is True


def test_the_progress_after_a_customer_also_names_the_customer_and_its_outcome():
	assert progress("SW-RUN-2026-00001", 1, 3, False, "Example Customer", Outcome.DRAFT_CREATED) == {
		"run": "SW-RUN-2026-00001",
		"done": 1,
		"total": 3,
		"finished": False,
		"customer": "Example Customer",
		"outcome": "Draft created",
	}
	assert (
		progress("SW-RUN-2026-00001", 2, 3, False, "Other Customer", "Skipped: blocked")["outcome"]
		== "Skipped: blocked"
	)


@pytest.mark.parametrize(
	("customer", "outcome", "named"),
	[
		("Example Customer", None, "outcome"),
		(None, Outcome.FAILED, "customer"),
		(" ", Outcome.FAILED, "customer"),
		("Example Customer", "Done", "outcome"),
		("Example Customer", 1, "outcome"),
	],
)
def test_the_progress_of_a_customer_names_both_the_customer_and_a_known_outcome(customer, outcome, named):
	with pytest.raises(RunError, match=named):
		progress("SW-RUN-2026-00001", 1, 3, False, customer, outcome)


@pytest.mark.parametrize("run", ["", "  ", None, 7])
def test_the_progress_names_its_run(run):
	with pytest.raises(RunError, match="run"):
		progress(run, 0, 1, False)


@pytest.mark.parametrize(
	("done", "total"), [(-1, 3), (4, 3), (1, -1), (True, 3), (1, 3.0), ("1", 3), (1, None)]
)
def test_the_progress_counts_are_whole_numbers_with_done_up_to_total(done, total):
	with pytest.raises(RunError, match="progress"):
		progress("SW-RUN-2026-00001", done, total, False)


@pytest.mark.parametrize("finished", [0, 1, None, "yes"])
def test_finished_is_a_boolean(finished):
	with pytest.raises(RunError, match="finished"):
		progress("SW-RUN-2026-00001", 1, 1, finished)


# --- the id of the job -------------------------------------------------------------------------------------------


def test_each_run_has_a_job_id_of_its_own():
	assert job_id("SW-RUN-2026-00001") == f"{JOB_PREFIX}SW-RUN-2026-00001"
	assert job_id("SW-RUN-2026-00001") != job_id("SW-RUN-2026-00002")


@pytest.mark.parametrize("run", ["", " ", None])
def test_a_job_id_needs_a_run(run):
	with pytest.raises(RunError, match="run"):
		job_id(run)


# --- when a run counts as dead -----------------------------------------------------------------------------------


def stale(state, *, alive, age):
	return is_stale(
		state, job_alive=alive, last_write=NOW - age, now=NOW, limit=STALE_AFTER, grace=QUEUE_GRACE
	)


@pytest.mark.parametrize("state", [RunState.FINISHED, RunState.FINISHED_WITH_ERRORS, RunState.UNDONE])
def test_a_settled_run_is_never_stale(state):
	assert not stale(state, alive=False, age=timedelta(days=30))


def test_a_queued_run_whose_job_is_in_the_queue_is_alive_however_long_it_waits():
	# Time in the queue does not count towards the job's timeout, so a long wait says nothing.
	assert not stale(RunState.QUEUED, alive=True, age=timedelta(days=2))


def test_a_running_run_whose_job_is_alive_is_stale_only_after_the_limit():
	assert not stale(RunState.RUNNING, alive=True, age=STALE_AFTER)
	assert stale(RunState.RUNNING, alive=True, age=STALE_AFTER + timedelta(seconds=1))


@pytest.mark.parametrize("state", [RunState.QUEUED, RunState.RUNNING])
def test_a_run_without_its_job_is_stale_once_the_grace_has_passed(state):
	# The grace covers the moment between the commit of the start and the job reaching the queue.
	assert not stale(state, alive=False, age=QUEUE_GRACE)
	assert stale(state, alive=False, age=QUEUE_GRACE + timedelta(seconds=1))


def test_the_limit_outlasts_the_timeout_of_the_job():
	assert timedelta(seconds=batch_rules.JOB_TIMEOUT) < STALE_AFTER
	assert QUEUE_GRACE < STALE_AFTER


def test_a_state_outside_the_closed_set_is_refused():
	with pytest.raises(RunError):
		stale("Lost", alive=True, age=timedelta(0))


@pytest.mark.parametrize("alive", [None, 1, "yes"])
def test_whether_the_job_is_alive_is_a_boolean(alive):
	with pytest.raises(RunError, match="alive"):
		stale(RunState.RUNNING, alive=alive, age=timedelta(0))


# --- entries of another company -------------------------------------------------------------------------------


def test_a_customer_blocked_by_another_company_is_skipped_with_that_code():
	assert batch_rules.skip_code(Outcome.BLOCKED, 2) == "other_company"
	assert batch_rules.skip_code(Outcome.BLOCKED, 0) == SKIP_REASONS[Outcome.BLOCKED]
	assert batch_rules.skip_code(Outcome.NO_RATE, 3) == SKIP_REASONS[Outcome.NO_RATE]
	with pytest.raises(RunError):
		batch_rules.skip_code(Outcome.BLOCKED, -1)


def test_the_refusal_for_another_company_is_a_skip_under_its_own_code():
	assert classify(DraftRefusal.OTHER_COMPANY.value) == (Outcome.BLOCKED, "other_company")
	assert DraftRefusal.OTHER_COMPANY.value not in batch_rules.FAILURE_CODES
	outcome = CustomerOutcome(
		"Example Customer", Outcome.BLOCKED, reason_code="other_company", reason_text="x"
	)
	assert outcome.reason_code == "other_company"


def test_a_customer_with_entries_hidden_from_the_runner_is_skipped_with_that_code_first():
	assert batch_rules.skip_code(Outcome.BLOCKED, 0, hidden=1) == "hidden_entries"
	assert batch_rules.skip_code(Outcome.BLOCKED, 2, hidden=1) == "hidden_entries"
	assert batch_rules.skip_code(Outcome.BLOCKED, 2, hidden=0) == "other_company"
	assert batch_rules.skip_code(Outcome.NOTHING_OPEN, 0, hidden=1) == SKIP_REASONS[Outcome.NOTHING_OPEN]
	with pytest.raises(RunError):
		batch_rules.skip_code(Outcome.BLOCKED, 0, hidden=-1)


def test_the_refusal_for_hidden_entries_is_a_skip_under_its_own_code():
	assert classify(DraftRefusal.HIDDEN_ENTRIES.value) == (Outcome.BLOCKED, "hidden_entries")
	assert DraftRefusal.HIDDEN_ENTRIES.value not in batch_rules.FAILURE_CODES
	outcome = CustomerOutcome(
		"Example Customer", Outcome.BLOCKED, reason_code="hidden_entries", reason_text="x"
	)
	assert outcome.reason_code == "hidden_entries"
