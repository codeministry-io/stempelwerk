"""The rules of a billing run without a bench: its states and the moves between them, the outcome of one customer,
the totals derived from the customer rows, and whether a run may be undone."""

from decimal import Decimal

import pytest

from stempelwerk.billing import run_rules
from stempelwerk.billing.preview import CustomerStatus, LeftOutReason
from stempelwerk.billing.run_rules import (
	REASON_TEXT_LIMIT,
	CustomerOutcome,
	IllegalMove,
	Outcome,
	RetryRefusal,
	RunError,
	RunState,
	Totals,
	UndoDecision,
	UndoRefusal,
	allowed_moves,
	finished_state,
	may_undo,
	move,
	read_state,
	record,
	shorten,
	totals,
)


def drafted(
	customer="Acme Example Ltd", invoice="ACC-SINV-2026-00001", amount="450.00", hours="4.5", entries=3
):
	return CustomerOutcome(
		customer, Outcome.DRAFT_CREATED, invoice=invoice, amount=amount, hours=hours, entries=entries
	)


def blocked(customer="Blocked Example GmbH"):
	return CustomerOutcome(customer, Outcome.BLOCKED, reason_text="2 entries are not mapped yet.", entries=2)


def failed(customer="Failing Example AG", code="invoice_error"):
	return CustomerOutcome(
		customer, Outcome.FAILED, reason_code=code, reason_text="The item has no income account."
	)


# States and moves


def test_the_states_keep_their_stored_values():
	assert [state.value for state in RunState] == [
		"Queued",
		"Running",
		"Finished",
		"Finished with errors",
		"Undone",
	]


def test_the_outcomes_keep_their_stored_values():
	assert [outcome.value for outcome in Outcome] == [
		"Draft created",
		"Skipped: blocked",
		"Skipped: nothing open",
		"Skipped: missing rate",
		"Failed",
	]


@pytest.mark.parametrize(
	("current", "target"),
	[
		(RunState.QUEUED, RunState.RUNNING),
		(RunState.QUEUED, RunState.FINISHED_WITH_ERRORS),
		(RunState.RUNNING, RunState.FINISHED),
		(RunState.RUNNING, RunState.FINISHED_WITH_ERRORS),
		(RunState.FINISHED_WITH_ERRORS, RunState.RUNNING),
		(RunState.FINISHED, RunState.UNDONE),
		(RunState.FINISHED_WITH_ERRORS, RunState.UNDONE),
	],
)
def test_an_allowed_move_returns_the_new_state(current, target):
	assert move(current, target) is target
	# The stored text of a state moves the same way, as the controller reads it from the record.
	assert move(current.value, target.value) is target


def test_every_other_move_is_refused_with_both_states():
	allowed = {(current, target) for current in RunState for target in allowed_moves(current)}
	refused = [
		(current, target) for current in RunState for target in RunState if (current, target) not in allowed
	]
	assert len(allowed) == 7
	assert (RunState.UNDONE, RunState.FINISHED) in refused
	assert (RunState.RUNNING, RunState.RUNNING) in refused
	for current, target in refused:
		with pytest.raises(IllegalMove) as caught:
			move(current, target)
		assert (caught.value.current, caught.value.target) == (current, target)
		assert isinstance(caught.value, RunError)


def test_an_undone_run_is_final():
	assert allowed_moves(RunState.UNDONE) == frozenset()


@pytest.mark.parametrize("value", ["queued", "Done", "", None, 1])
def test_an_unknown_state_is_refused(value):
	with pytest.raises(RunError, match="state"):
		read_state(value)
	with pytest.raises(RunError):
		move(value, RunState.RUNNING)


def test_a_run_finishes_with_errors_only_when_a_customer_failed():
	assert finished_state([drafted(), blocked()]) is RunState.FINISHED
	assert finished_state([]) is RunState.FINISHED
	assert finished_state([drafted(), failed()]) is RunState.FINISHED_WITH_ERRORS


# The outcome of one customer


def test_a_created_draft_carries_its_invoice_and_no_reason():
	row = drafted()
	assert row.invoice == "ACC-SINV-2026-00001"
	assert (row.reason_code, row.reason_text) == ("", "")
	assert (row.amount, row.hours, row.entries) == (Decimal("450.00"), Decimal("4.5"), 3)
	assert not row.skipped and not row.failed


def test_a_created_draft_without_an_invoice_is_refused():
	with pytest.raises(RunError, match="invoice"):
		CustomerOutcome("Acme Example Ltd", Outcome.DRAFT_CREATED)


def test_a_created_draft_with_a_reason_is_refused():
	with pytest.raises(RunError, match="reason"):
		CustomerOutcome("Acme Example Ltd", Outcome.DRAFT_CREATED, invoice="ACC-SINV-1", reason_text="why")


@pytest.mark.parametrize(
	("outcome", "code"),
	[
		(Outcome.BLOCKED, CustomerStatus.BLOCKED.value),
		(Outcome.NOTHING_OPEN, CustomerStatus.NOTHING_OPEN.value),
		(Outcome.NO_RATE, LeftOutReason.NO_RATE.value),
	],
)
def test_a_skipped_customer_carries_the_stable_code_of_its_reason(outcome, code):
	row = CustomerOutcome("Skipped Example", outcome, reason_text="Nothing to bill.")
	assert row.reason_code == code
	assert row.skipped and not row.failed
	# Giving the same code is fine; another code would contradict the outcome.
	assert CustomerOutcome("Skipped Example", outcome, reason_code=code, reason_text="x").reason_code == code
	with pytest.raises(RunError, match="reason code"):
		CustomerOutcome("Skipped Example", outcome, reason_code="something_else", reason_text="x")


def test_a_failure_carries_the_code_its_caller_gives():
	row = failed(code="invoice_error")
	assert row.reason_code == "invoice_error"
	assert row.failed and not row.skipped


@pytest.mark.parametrize("code", ["", "Invoice Error", "1st", "invoice-error", None])
def test_a_failure_needs_a_code_in_lower_snake_case(code):
	with pytest.raises(RunError, match="reason code"):
		CustomerOutcome("Failing Example AG", Outcome.FAILED, reason_code=code, reason_text="Broken.")


@pytest.mark.parametrize("text", ["", "   ", None])
def test_an_outcome_other_than_a_draft_needs_a_short_text(text):
	with pytest.raises(RunError, match="reason text"):
		CustomerOutcome("Blocked Example GmbH", Outcome.BLOCKED, reason_text=text)


def test_a_reason_text_longer_than_the_field_is_refused_and_shorten_makes_it_fit():
	long = "word " * 60
	with pytest.raises(RunError, match="reason text"):
		CustomerOutcome("Blocked Example GmbH", Outcome.BLOCKED, reason_text=long)
	short = shorten(long)
	assert len(short) == REASON_TEXT_LIMIT
	assert short.endswith("…")
	assert CustomerOutcome("Blocked Example GmbH", Outcome.BLOCKED, reason_text=short).reason_text == short


def test_shorten_collapses_whitespace_and_leaves_a_short_text_alone():
	assert shorten("  The item\n has  no\taccount. ") == "The item has no account."
	assert shorten(None) == ""
	exact = "x" * REASON_TEXT_LIMIT
	assert shorten(exact) == exact


def test_a_skipped_customer_with_an_invoice_is_refused():
	with pytest.raises(RunError, match="invoice"):
		CustomerOutcome("Blocked Example GmbH", Outcome.BLOCKED, invoice="ACC-SINV-1", reason_text="x")


@pytest.mark.parametrize("customer", ["", "  ", None, 7])
def test_an_outcome_names_its_customer(customer):
	with pytest.raises(RunError, match="customer"):
		CustomerOutcome(customer, Outcome.BLOCKED, reason_text="x")


@pytest.mark.parametrize("outcome", ["Blocked", "", None])
def test_an_unknown_outcome_is_refused(outcome):
	with pytest.raises(RunError, match="outcome"):
		CustomerOutcome("Blocked Example GmbH", outcome, reason_text="x")


def test_the_stored_text_of_an_outcome_is_read_back():
	assert (
		CustomerOutcome("Blocked Example GmbH", "Skipped: blocked", reason_text="x").outcome
		is Outcome.BLOCKED
	)


@pytest.mark.parametrize(
	("field", "value"),
	[
		("amount", "-1"),
		("amount", True),
		("amount", "NaN"),
		("amount", float("inf")),
		("amount", "ten"),
		("amount", None),
		("hours", -0.5),
		("entries", -1),
		("entries", 1.5),
		("entries", True),
	],
)
def test_amounts_hours_and_entries_are_finite_and_not_negative(field, value):
	with pytest.raises(RunError, match=field):
		CustomerOutcome("Blocked Example GmbH", Outcome.BLOCKED, reason_text="x", **{field: value})


def test_amounts_and_hours_read_as_frappe_stores_them():
	# Frappe hands Currency and Float fields back as floats; their text is the decimal that was stored.
	row = drafted(amount=450.1, hours=4.25)
	assert (row.amount, row.hours) == (Decimal("450.1"), Decimal("4.25"))
	assert drafted(amount=Decimal("1.10"), hours=2).amount == Decimal("1.10")


# Recording outcomes


def test_recording_appends_a_customer_in_the_order_of_the_run():
	rows = record((), drafted("A Example"))
	rows = record(rows, blocked("B Example"))
	assert [row.customer for row in rows] == ["A Example", "B Example"]


def test_a_retry_replaces_the_failed_row_of_its_customer_in_place():
	rows = (drafted("A Example"), failed("B Example"), blocked("C Example"))
	retried = record(rows, drafted("B Example", invoice="ACC-SINV-2026-00002"))
	assert [row.customer for row in retried] == ["A Example", "B Example", "C Example"]
	assert retried[1].invoice == "ACC-SINV-2026-00002"


def test_a_settled_row_is_never_overwritten():
	# A created draft would lose its invoice reference, a skip its reason.
	rows = (drafted("A Example"), blocked("B Example"))
	for customer in ("A Example", "B Example"):
		with pytest.raises(RunError, match="already"):
			record(rows, failed(customer))


# Totals


def test_totals_count_every_customer_and_sum_the_drafts_only():
	rows = [
		drafted("A Example", amount="450.00", hours="4.5", entries=3),
		drafted("B Example", invoice="ACC-SINV-2", amount="99.99", hours="1.25", entries=1),
		blocked("C Example"),
		CustomerOutcome("D Example", Outcome.NOTHING_OPEN, reason_text="Nothing open."),
		failed("E Example"),
	]
	assert totals(rows) == Totals(
		customers=5,
		drafts=2,
		skipped=2,
		failed=1,
		amount=Decimal("549.99"),
		hours=Decimal("5.75"),
		entries=4,
	)


def test_totals_of_an_empty_run_are_zero():
	assert totals([]) == Totals(0, 0, 0, 0, Decimal(0), Decimal(0), 0)


# Undo


def test_a_finished_run_whose_drafts_are_all_drafts_may_be_undone():
	rows = [
		drafted("A Example", invoice="SINV-1"),
		blocked("B Example"),
		drafted("C Example", invoice="SINV-2"),
	]
	decision = may_undo(RunState.FINISHED, rows, {"SINV-1": 0, "SINV-2": 0})
	assert decision == UndoDecision(True, None, None, ("SINV-1", "SINV-2"), ())
	assert decision.allowed


def test_a_run_finished_with_errors_may_be_undone_as_well():
	decision = may_undo("Finished with errors", [drafted(invoice="SINV-1"), failed()], {"SINV-1": 0})
	assert decision.allowed
	assert decision.to_delete == ("SINV-1",)


def test_a_deleted_draft_does_not_block_the_undo_and_is_reported_as_gone():
	rows = [drafted("A Example", invoice="SINV-1"), drafted("B Example", invoice="SINV-2")]
	decision = may_undo(RunState.FINISHED, rows, {"SINV-1": None, "SINV-2": 0})
	assert decision.allowed
	assert (decision.to_delete, decision.already_deleted) == (("SINV-2",), ("SINV-1",))


@pytest.mark.parametrize("status", [1, 2])
def test_a_submitted_or_cancelled_invoice_blocks_the_undo_and_is_named(status):
	rows = [drafted("A Example", invoice="SINV-1"), drafted("B Example", invoice="SINV-2")]
	decision = may_undo(RunState.FINISHED, rows, {"SINV-1": 0, "SINV-2": status})
	assert decision == UndoDecision(False, UndoRefusal.INVOICE_SUBMITTED, "SINV-2", (), ())


@pytest.mark.parametrize(
	("state", "refusal"),
	[
		(RunState.QUEUED, UndoRefusal.NOT_FINISHED),
		(RunState.RUNNING, UndoRefusal.NOT_FINISHED),
		(RunState.UNDONE, UndoRefusal.ALREADY_UNDONE),
	],
)
def test_only_a_finished_run_may_be_undone(state, refusal):
	decision = may_undo(state, [drafted(invoice="SINV-1")], {"SINV-1": 0})
	assert decision == UndoDecision(False, refusal, None, (), ())


def test_the_refusal_codes_keep_their_values():
	assert [refusal.value for refusal in UndoRefusal] == [
		"not_finished",
		"already_undone",
		"invoice_submitted",
		"not_all_visible",
	]


def test_an_invoice_without_a_given_status_stops_the_decision():
	# A missing status is a bug of the caller, never a deleted draft: fail closed instead of deleting blind.
	with pytest.raises(RunError, match="SINV-1"):
		may_undo(RunState.FINISHED, [drafted(invoice="SINV-1")], {})


@pytest.mark.parametrize("status", [3, -1, True, "0"])
def test_an_unknown_document_status_stops_the_decision(status):
	with pytest.raises(RunError, match="status"):
		may_undo(RunState.FINISHED, [drafted(invoice="SINV-1")], {"SINV-1": status})


def test_a_run_may_be_undone_only_by_a_reader_of_every_customer_it_made_a_draft_for():
	rows = [
		drafted("A Example", invoice="SINV-1"),
		blocked("C Example"),
		drafted("B Example", invoice="SINV-2"),
	]
	allowed = may_undo(RunState.FINISHED, rows, {"SINV-1": 0, "SINV-2": 0})
	assert run_rules.undo_for_reader(allowed, rows, {"A Example", "B Example"}) == allowed
	# A customer without a draft does not count: the undo deletes nothing of it.
	assert run_rules.undo_for_reader(allowed, rows, {"A Example", "B Example", "D Example"}) == allowed
	# The undo would delete a draft the reader may not see, and the dialog would count only theirs.
	hidden = UndoDecision(False, UndoRefusal.NOT_ALL_VISIBLE, None, (), ())
	assert run_rules.undo_for_reader(allowed, rows, {"A Example"}) == hidden
	assert run_rules.undo_for_reader(allowed, rows, set()) == hidden


def test_a_submitted_invoice_is_named_to_a_reader_of_every_customer_and_to_no_one_else():
	rows = [drafted("A Example", invoice="SINV-1"), drafted("B Example", invoice="SINV-2")]
	decision = may_undo(RunState.FINISHED, rows, {"SINV-1": 0, "SINV-2": 1})
	assert run_rules.undo_for_reader(decision, rows, {"A Example", "B Example"}) == decision
	# Neither the invoice nor that one was submitted is told to a reader of only some customers.
	assert run_rules.undo_for_reader(decision, rows, {"B Example"}) == UndoDecision(
		False, UndoRefusal.NOT_ALL_VISIBLE, None, (), ()
	)


def test_a_run_not_finished_or_undone_says_so_to_every_reader():
	rows = [drafted("A Example", invoice="SINV-1")]
	running = may_undo(RunState.RUNNING, rows, {"SINV-1": 0})
	undone = may_undo(RunState.UNDONE, rows, {"SINV-1": 0})
	assert run_rules.undo_for_reader(running, rows, set()) == running
	assert run_rules.undo_for_reader(undone, rows, set()) == undone


def test_a_retry_attempts_the_failed_customers_in_the_order_of_the_run():
	rows = [failed("Failing B"), drafted(), blocked(), failed("Failing A")]
	assert run_rules.failed_customers(rows) == ("Failing B", "Failing A")
	assert run_rules.failed_customers([drafted(), blocked()]) == ()


def test_only_a_run_finished_with_errors_and_with_a_failed_row_may_be_retried():
	assert run_rules.retry_refusal(RunState.FINISHED_WITH_ERRORS, [drafted(), failed()]) is None
	assert run_rules.retry_refusal("Finished with errors", [blocked()]) is RetryRefusal.NOTHING_FAILED
	for state in (RunState.QUEUED, RunState.RUNNING, RunState.FINISHED, RunState.UNDONE):
		assert run_rules.retry_refusal(state, [failed()]) is RetryRefusal.NOT_FINISHED_WITH_ERRORS
	assert [refusal.value for refusal in RetryRefusal] == [
		"not_finished_with_errors",
		"nothing_failed",
		"not_all_visible",
	]
	with pytest.raises(RunError):
		run_rules.retry_refusal("Lost", [])


def test_a_retry_is_refused_while_a_failed_customer_is_hidden_from_the_person_retrying():
	rows = [failed("Failing A"), drafted()]
	assert run_rules.retry_refusal(RunState.FINISHED_WITH_ERRORS, rows, hidden=0) is None
	assert (
		run_rules.retry_refusal(RunState.FINISHED_WITH_ERRORS, rows, hidden=1) is RetryRefusal.NOT_ALL_VISIBLE
	)
	# Every failed row hidden: the reader sees none, yet the run has failed customers, so it is not "nothing failed".
	assert (
		run_rules.retry_refusal(RunState.FINISHED_WITH_ERRORS, [drafted()], hidden=2)
		is RetryRefusal.NOT_ALL_VISIBLE
	)
	# The state comes first: a run that did not finish with errors is refused for that whatever is hidden.
	assert run_rules.retry_refusal(RunState.FINISHED, rows, hidden=1) is RetryRefusal.NOT_FINISHED_WITH_ERRORS
	for hidden in (-1, True, 1.0):
		with pytest.raises(RunError):
			run_rules.retry_refusal(RunState.FINISHED_WITH_ERRORS, rows, hidden=hidden)


def test_the_module_imports_nothing_of_frappe():
	assert "frappe" not in vars(run_rules)


# --- the second code of a blocked skip ------------------------------------------------------------------------


def test_a_blocked_skip_may_name_another_company_but_no_other_code():
	kept = CustomerOutcome(
		"Example Customer", Outcome.BLOCKED, reason_code="other_company", reason_text="Other company"
	)
	assert kept.reason_code == "other_company"
	with pytest.raises(RunError):
		CustomerOutcome(
			"Example Customer", Outcome.NO_RATE, reason_code="other_company", reason_text="Other company"
		)
	with pytest.raises(RunError):
		CustomerOutcome("Example Customer", Outcome.BLOCKED, reason_code="no_rate", reason_text="No rate")


# --- customers hidden from a reader ---------------------------------------------------------------------------------


def test_a_customer_that_still_exists_and_may_not_be_read_is_hidden():
	everyone = {"A Example", "B Example", "C Example"}
	assert run_rules.hidden_customers(
		sorted(everyone), existing=everyone, readable={"A Example"}
	) == frozenset({"B Example", "C Example"})


def test_a_customer_that_no_longer_exists_is_hidden_from_no_one():
	# A Billing Run row keeps the name of a customer deleted since (hooks.py, ignore_links_on_delete): no permission
	# can be read for it any more, and a retry records it as having nothing open, so it blocks no one.
	assert (
		run_rules.hidden_customers(
			["A Example", "Gone Example"], existing={"A Example"}, readable={"A Example"}
		)
		== frozenset()
	)
	assert run_rules.hidden_customers(
		["A Example", "B Example", "Gone Example"], existing=["A Example", "B Example"], readable=[]
	) == frozenset({"A Example", "B Example"})


def test_no_customer_is_hidden_from_a_reader_of_all_or_when_there_is_none():
	assert (
		run_rules.hidden_customers(["A Example"], existing=["A Example"], readable=["A Example"])
		== frozenset()
	)
	assert run_rules.hidden_customers([], existing=[], readable=[]) == frozenset()
