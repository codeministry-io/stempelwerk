"""The result of a run of the master data sync, without a bench: what it counts, the status that follows from it,
whether the log gets a record of it, the details of the records that failed, and that a secret never stays in one
of its texts. All data is invented."""

from datetime import UTC, datetime

import pytest

from stempelwerk.sync import project_fields
from stempelwerk.sync import result as sync_result
from stempelwerk.sync.project_fields import Field
from stempelwerk.sync.result import (
	ADOPTED,
	CREATED,
	FAILED,
	HIDDEN,
	LEFT,
	MAX_DETAIL_TEXT,
	MAX_DETAILS,
	MAX_ERROR_TEXT,
	SKIPPED,
	UPDATED,
	Outcome,
	Result,
	Status,
)

SECRET = "invented-secret-of-a-result-51c0"


def outcome(result: str, record: str = "Invented Record", **values) -> Outcome:
	return Outcome("Customer", record, result, **values)


def identity(text: str) -> str:
	return text


def marked(text: str) -> str:
	return f"[{text}]"


def test_an_empty_result_counts_nothing_and_is_a_success_without_a_record():
	result = Result()

	assert (result.created, result.adopted, result.mapped, result.updated, result.hidden, result.failed) == (
		0,
		0,
		0,
		0,
		0,
		0,
	)
	assert result.status is Status.SUCCESS
	assert not result.worth_a_record
	assert (result.details, result.details_omitted, result.error_message) == ((), 0, None)
	assert (result.started, result.finished, result.stopped) == (None, None, None)


def test_a_result_says_how_many_records_still_wait_when_it_is_told():
	assert Result().open == 0
	assert Result(open=4).open == 4
	# What waits is no reason for a record of its own: a run that only found refused records says nothing new.
	assert not Result(open=4).worth_a_record
	assert Result(open=4).status is Status.SUCCESS


def test_each_counter_counts_the_outcomes_of_its_kind():
	result = Result(
		outcomes=(
			outcome(CREATED),
			outcome(CREATED),
			outcome(ADOPTED),
			outcome(UPDATED),
			outcome(UPDATED),
			outcome(UPDATED),
			outcome(HIDDEN),
			outcome(FAILED, code="name_too_short"),
			outcome(SKIPPED, code="switched_off"),
			outcome(LEFT, code="not_built"),
		)
	)

	assert (result.created, result.adopted, result.mapped, result.updated, result.hidden, result.failed) == (
		2,
		1,
		1,
		3,
		1,
		1,
	)


@pytest.mark.parametrize(
	("outcomes", "stopped", "status"),
	[
		((), None, Status.SUCCESS),
		((outcome(CREATED), outcome(SKIPPED)), None, Status.SUCCESS),
		((outcome(CREATED), outcome(FAILED)), None, Status.PARTIAL),
		((outcome(CREATED),), "time_budget", Status.PARTIAL),
		((outcome(FAILED),), "time_budget", Status.PARTIAL),
		((outcome(FAILED),), "token_refused", Status.FAILED),
		((), "not_configured", Status.FAILED),
		((outcome(CREATED),), "job_timeout", Status.FAILED),
		((), "unexpected_error", Status.FAILED),
	],
)
def test_the_status_follows_from_the_outcomes_and_the_end_of_the_run(outcomes, stopped, status):
	assert Result(outcomes=outcomes, stopped=stopped).status is status


@pytest.mark.parametrize(
	("outcomes", "stopped", "worth"),
	[
		((), None, False),
		((outcome(SKIPPED), outcome(LEFT)), None, False),
		((outcome(CREATED),), None, True),
		((outcome(ADOPTED),), None, True),
		((outcome(UPDATED),), None, True),
		((outcome(HIDDEN),), None, True),
		((outcome(FAILED),), None, True),
		((), "time_budget", True),
		((outcome(SKIPPED),), "not_configured", True),
	],
)
def test_the_log_gets_a_record_of_a_run_that_did_something_failed_or_ended_early(outcomes, stopped, worth):
	assert Result(outcomes=outcomes, stopped=stopped).worth_a_record is worth


def test_the_details_are_the_failed_records_in_the_order_of_the_run():
	first = outcome(FAILED, "Invented First", code="name_too_short", text="too short")
	second = Outcome("Activity", "Invented Second", FAILED, "permission_missing", "no permission")
	result = Result(outcomes=(outcome(CREATED), first, outcome(SKIPPED), second))

	assert result.details == (first, second)
	assert result.details_omitted == 0


def test_the_details_are_capped_and_the_rest_is_counted():
	failed = tuple(
		outcome(FAILED, f"Invented {number}", code="name_blank") for number in range(MAX_DETAILS + 7)
	)
	result = Result(outcomes=(outcome(CREATED), *failed))

	assert result.details == failed[:MAX_DETAILS]
	assert (result.failed, result.details_omitted) == (MAX_DETAILS + 7, 7)


def test_a_long_text_of_a_detail_and_of_the_end_of_the_run_is_cut():
	result = Result(
		outcomes=(
			outcome(FAILED, text="d" * (MAX_DETAIL_TEXT + 1)),
			outcome(FAILED, text="e" * MAX_DETAIL_TEXT),
			outcome(FAILED),
		),
		stopped="server_error",
		stopped_text="s" * (MAX_ERROR_TEXT + 30),
	)

	long, exact, none = result.details
	assert (len(long.text), long.text[-1]) == (MAX_DETAIL_TEXT, "…")
	assert exact.text == "e" * MAX_DETAIL_TEXT
	assert none.text is None
	assert (len(result.error_message), result.error_message[-1]) == (MAX_ERROR_TEXT, "…")
	assert (
		Result(stopped="timeout", stopped_text="Kimai did not answer.").error_message
		== "Kimai did not answer."
	)


def test_the_times_of_a_run_are_kept_as_given():
	started = datetime(2026, 12, 3, 8, 0, tzinfo=UTC)
	finished = datetime(2026, 12, 3, 8, 0, 4, tzinfo=UTC)

	result = Result(started=started, finished=finished)

	assert (result.started, result.finished) == (started, finished)


def test_a_result_without_the_secret_is_handed_back_as_it_is():
	result = Result(
		outcomes=(outcome(FAILED, text="no secret here"),), stopped="timeout", stopped_text="slow"
	)

	assert result.withholding(SECRET, "withheld") is result
	assert result.withholding(None, "withheld") is result
	assert result.withholding("", "withheld") is result
	assert not result.mentions(SECRET)


def test_every_text_with_the_secret_is_replaced_as_a_whole_and_the_counts_stay():
	result = Result(
		outcomes=(
			outcome(FAILED, "Invented Clean", code="server_error", text=f"header {SECRET} was echoed"),
			outcome(FAILED, f"Invented {SECRET}", code="name_blank", text="clean text"),
			outcome(FAILED, "Invented Other", code="name_blank", text="another clean text"),
			outcome(CREATED, "Invented Created"),
		),
		stopped="server_error",
		stopped_text=f"Kimai refused Bearer {SECRET}",
	)
	assert result.mentions(SECRET)

	clean = result.withholding(SECRET, "withheld")

	assert not clean.mentions(SECRET)
	assert SECRET not in repr(clean)
	assert [(detail.record, detail.text) for detail in clean.details] == [
		("Invented Clean", "withheld"),
		("withheld", "clean text"),
		("Invented Other", "another clean text"),
	]
	assert (clean.error_message, clean.stopped) == ("withheld", "server_error")
	assert (clean.created, clean.failed, clean.status) == (1, 3, Status.FAILED)


@pytest.mark.parametrize(
	"result",
	[
		Result(outcomes=(outcome(FAILED, text=f"only the detail holds {SECRET}"),)),
		Result(outcomes=(outcome(FAILED, f"record {SECRET}"),)),
		Result(stopped="timeout", stopped_text=f"only the end holds {SECRET}"),
	],
)
def test_the_secret_is_found_wherever_it_stands(result):
	assert result.mentions(SECRET)
	assert not result.withholding(SECRET, "withheld").mentions(SECRET)


def test_a_replacement_that_holds_the_secret_is_refused():
	result = Result(stopped="timeout", stopped_text=f"holds {SECRET}")

	with pytest.raises(ValueError):
		result.withholding(SECRET, f"withheld {SECRET}")


RECORD_CODES = (
	"name_blank",
	"name_too_short",
	"name_too_long",
	"name_forbidden_character",
	"ambiguous_name",
	"unexpected_error",
	"project_without_customer",
	"customer_switched_off",
	"customer_disabled",
	"customer_hidden",
	"customer_not_synced",
	"customer_ambiguous",
	"customer_contested",
	"customer_elsewhere",
	"kimai_record_gone",
	"create_switched_off",
	"update_switched_off",
	"hide_switched_off",
	"mapped_ambiguous",
)
RUN_CODES = ("not_configured", "migration_pending", "time_budget", "job_timeout", "unexpected_error")


def test_every_reason_of_a_record_has_a_sentence_of_its_own_that_is_translated():
	sentences = {code: sync_result.record_text(code, identity) for code in RECORD_CODES}

	assert len(set(sentences.values())) == len(RECORD_CODES)
	general = sync_result.record_text("a_code_without_a_sentence", identity)
	assert general not in sentences.values()
	assert sync_result.record_text(None, identity) == general
	for code, sentence in sentences.items():
		assert sync_result.record_text(code, marked) == f"[{sentence}]"
	assert sync_result.record_text("made_up", marked) == f"[{general}]"


def test_every_end_of_a_run_has_a_sentence_of_its_own_that_is_translated():
	sentences = {code: sync_result.run_text(code, identity) for code in RUN_CODES}

	assert len(set(sentences.values())) == len(RUN_CODES)
	general = sync_result.run_text("a_code_without_a_sentence", identity)
	assert general not in sentences.values()
	for code, sentence in sentences.items():
		assert sync_result.run_text(code, marked) == f"[{sentence}]"
	assert sync_result.run_text(["no", "code"], marked) == f"[{general}]"


def test_the_codes_of_the_ends_of_a_run_are_stable():
	assert (
		sync_result.NOT_CONFIGURED,
		sync_result.MIGRATION_PENDING,
		sync_result.TIME_BUDGET,
		sync_result.JOB_TIMEOUT,
		sync_result.UNEXPECTED,
	) == RUN_CODES


FIELD_CODES = (
	project_fields.VALUE_UNREADABLE,
	project_fields.END_BEFORE_START,
	project_fields.HOURS_OUT_OF_RANGE,
	project_fields.TIME_RIGHT_MISSING,
	project_fields.NUMBER_TOO_LONG,
	project_fields.NUMBER_CHARACTERS,
	project_fields.NUMBER_TAKEN,
	project_fields.ORDER_NUMBER_TOO_LONG,
	project_fields.ORDER_OF_OTHER_COMPANY,
	"project_fields_switched_off",
)


def test_every_reason_of_a_field_of_a_project_has_a_sentence_of_its_own_that_is_translated():
	general = sync_result.record_text("a_code_without_a_sentence", identity)
	sentences = {code: sync_result.record_text(code, identity) for code in FIELD_CODES}

	assert general not in sentences.values()
	assert len(set(sentences.values())) == len(FIELD_CODES)
	for code, sentence in sentences.items():
		assert sync_result.record_text(code, marked) == f"[{sentence}]"
		assert len(sentence) < sync_result.MAX_DETAIL_TEXT


def test_the_bounds_in_the_sentences_are_those_of_the_rules():
	texts = {code: sync_result.record_text(code, identity) for code in FIELD_CODES}

	assert f" {project_fields.NUMBER_MAX} " in texts[project_fields.NUMBER_TOO_LONG]
	assert f" {project_fields.ORDER_NUMBER_MAX} " in texts[project_fields.ORDER_NUMBER_TOO_LONG]
	assert f" {project_fields.TIME_BUDGET_MAX // 3600} " in texts[project_fields.HOURS_OUT_OF_RANGE]


def test_a_refusal_of_kimai_names_the_fields_and_its_reason_as_text():
	fields = (Field.NUMBER, Field.ORDER_NUMBER)

	text = sync_result.fields_refused_text(fields, "number: <b>taken</b>", identity)

	assert "the number of the project, the number of the customer's order" in text
	assert text.endswith("number: &lt;b&gt;taken&lt;/b&gt;")
	assert sync_result.fields_refused_text(fields, "", identity) in text
	assert "[the number of the project], [" in sync_result.fields_refused_text(fields, "", marked)


def test_what_kimai_did_not_store_is_named():
	text = sync_result.fields_not_stored_text((Field.START, Field.END), identity)

	assert "the start, the end" in text


def test_every_field_has_a_name_of_its_own():
	names = [sync_result.field_name(field, identity) for field in Field]

	assert len(set(names)) == len(Field)


def test_a_project_that_failed_for_several_fields_counts_once_and_keeps_each_detail():
	several = tuple(outcome(FAILED, "Invented Project", code=f"reason_{number}") for number in range(3))
	result = Result(outcomes=(outcome(UPDATED, "Invented Project"), *several, outcome(FAILED, "Other")))

	assert (result.updated, result.failed) == (1, 2)
	assert len(result.details) == 4

	many = Result(
		outcomes=tuple(
			outcome(FAILED, "Invented Project", code=str(number)) for number in range(MAX_DETAILS + 3)
		)
	)
	assert (many.failed, many.details_omitted) == (1, 3)
