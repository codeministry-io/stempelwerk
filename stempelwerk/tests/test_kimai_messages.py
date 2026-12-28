"""The texts a person reads when talking to Kimai failed: one for every error code, the same wording the client
documents, and the secret-free detail where it helps. Without a bench: the translation function is handed in, so an
identity stands in for Frappe's."""

import pytest

from stempelwerk.kimai import messages
from stempelwerk.kimai.client import (
	MESSAGES,
	PERMISSION_MESSAGES,
	Access,
	Answer,
	Call,
	ErrorCode,
	KimaiError,
)
from stempelwerk.kimai.fetch_result import MAX_DETAIL_TEXT
from stempelwerk.tests.fake_kimai import TOKEN, FakeKimai


def identity(text: str) -> str:
	return text


def marked(text: str) -> str:
	"""A translation that shows it was applied, so a test sees every part of a text go through it."""
	return f"[{text}]"


@pytest.mark.parametrize("code", list(ErrorCode))
def test_every_error_code_has_a_text(code):
	# A new code without a text fails here, before a person ever meets an untranslated or missing message.
	assert messages.text(code, identity).strip()


@pytest.mark.parametrize("code", list(ErrorCode))
def test_the_text_is_the_wording_the_client_documents(code):
	assert messages.text(code, identity) == MESSAGES[code]


@pytest.mark.parametrize("code", list(ErrorCode))
def test_the_text_goes_through_the_translation(code):
	assert messages.text(code, marked) == f"[{MESSAGES[code]}]"


def test_a_value_that_is_no_error_code_has_no_text():
	with pytest.raises(LookupError):
		messages.text("made_up", identity)


def test_an_error_without_a_helpful_detail_reads_as_its_text():
	error = KimaiError(ErrorCode.TOKEN_REFUSED, status=401, detail="")
	assert messages.describe(error, marked) == f"[{MESSAGES[ErrorCode.TOKEN_REFUSED]}]"


def test_a_redirect_names_where_it_points():
	error = KimaiError(ErrorCode.REDIRECTED, status=302, detail="https://kimai.example.com/en/login")
	assert messages.describe(error, identity) == (
		f"{MESSAGES[ErrorCode.REDIRECTED]} Kimai redirected to this address: https://kimai.example.com/en/login"
	)


def test_a_redirect_without_a_target_reads_as_its_text():
	error = KimaiError(ErrorCode.REDIRECTED, status=302, detail="")
	assert messages.describe(error, identity) == MESSAGES[ErrorCode.REDIRECTED]


def test_the_redirect_target_is_escaped_as_the_desk_shows_messages_as_html():
	error = KimaiError(ErrorCode.REDIRECTED, status=302, detail='https://kimai.example.com/"><img src=x>')
	described = messages.describe(error, identity)
	assert "<img" not in described
	assert "&lt;img src=x&gt;" in described


@pytest.mark.parametrize("code", [ErrorCode.SERVER_ERROR, ErrorCode.UNEXPECTED_STATUS])
def test_an_odd_status_is_named(code):
	error = KimaiError(code, status=418)
	assert messages.describe(error, marked) == f"[{MESSAGES[code]}] [Kimai answered with HTTP status 418.]"


def test_the_status_is_filled_in_after_the_translation():
	error = KimaiError(ErrorCode.SERVER_ERROR, status=503)
	assert messages.describe(error, identity).endswith("Kimai answered with HTTP status 503.")


def test_a_server_error_without_a_status_reads_as_its_text():
	error = KimaiError(ErrorCode.SERVER_ERROR)
	assert messages.describe(error, identity) == MESSAGES[ErrorCode.SERVER_ERROR]


def test_a_refused_record_reads_with_the_reason_kimai_gave():
	error = KimaiError(
		ErrorCode.RECORD_REFUSED,
		status=400,
		detail="name: This value is too short.",
		call=Call.CREATE_CUSTOMER,
	)
	assert messages.describe(error, marked) == (
		f"[{MESSAGES[ErrorCode.RECORD_REFUSED]}] [Kimai gave this reason: name: This value is too short.]"
	)


def test_a_refused_record_without_a_reason_reads_as_its_text():
	error = KimaiError(ErrorCode.RECORD_REFUSED, status=400)
	assert messages.describe(error, identity) == MESSAGES[ErrorCode.RECORD_REFUSED]


def test_the_reason_of_kimai_is_escaped_as_the_desk_shows_messages_as_html():
	error = KimaiError(ErrorCode.RECORD_REFUSED, status=400, detail='name: <script>alert("x")</script>')
	described = messages.describe(error, identity)
	assert "<script>" not in described
	assert "&lt;script&gt;" in described


def test_the_status_of_other_errors_is_left_out():
	error = KimaiError(ErrorCode.NOT_FOUND, status=404)
	assert messages.describe(error, identity) == MESSAGES[ErrorCode.NOT_FOUND]


@pytest.mark.parametrize(
	"provoke",
	[
		lambda fake: fake.fail_next(ErrorCode.UNREACHABLE),
		lambda fake: fake.answer_next(302, {}, {"Location": f"/{TOKEN}"}),
		lambda fake: fake.answer_next(500),
		lambda fake: fake.answer_next(200, {"hello": "world"}),
		lambda fake: fake.revoke("api_access"),
	],
)
def test_no_description_carries_the_token(provoke):
	fake = FakeKimai()
	provoke(fake)
	with pytest.raises(KimaiError) as raised:
		fake.client().version()
	assert TOKEN not in messages.describe(raised.value, identity)


# --- the permission a refused call needs --------------------------------------------------------------------------


@pytest.mark.parametrize("call", list(Call))
def test_every_call_has_the_permission_sentence_the_client_documents(call):
	assert messages.permission_text(call, identity) == PERMISSION_MESSAGES[call]
	assert messages.permission_text(call, marked) == f"[{PERMISSION_MESSAGES[call]}]"


def test_a_value_that_is_no_call_has_no_permission_sentence():
	with pytest.raises(LookupError):
		messages.permission_text("made_up", identity)


@pytest.mark.parametrize("call", list(Call))
def test_a_refusal_is_described_with_the_permission_of_its_call(call):
	error = KimaiError(ErrorCode.PERMISSION_MISSING, status=403, call=call)
	assert messages.describe(error, marked) == f"[{PERMISSION_MESSAGES[call]}]"


def test_a_refusal_without_a_call_is_described_with_api_access():
	error = KimaiError(ErrorCode.PERMISSION_MISSING, status=403)
	assert messages.describe(error, identity) == MESSAGES[ErrorCode.PERMISSION_MISSING]


# --- what "Check Connection" says about the permissions -----------------------------------------------------------


@pytest.mark.parametrize("answer", list(Answer))
def test_each_answer_about_all_entries_has_its_sentence_naming_the_permission(answer):
	sentence = messages.all_entries_text(answer, identity)
	assert "view_other_timesheet" in sentence
	assert messages.all_entries_text(answer, marked) == f"[{sentence}]"


def test_the_three_answers_about_all_entries_read_differently():
	assert len({messages.all_entries_text(answer, identity) for answer in Answer}) == len(Answer)


def test_a_value_that_is_no_answer_has_no_sentence():
	with pytest.raises(LookupError):
		messages.all_entries_text("maybe", identity)


def test_the_export_mark_sentence_names_every_permission_to_grant():
	sentence = messages.export_mark_text(identity)
	for permission in ("edit_export_own_timesheet", "edit_export_other_timesheet", "edit_exported_timesheet"):
		assert permission in sentence
	assert messages.export_mark_text(marked) == f"[{sentence}]"


def test_the_access_is_described_as_one_line_each():
	described = messages.access_lines(Access(all_entries=Answer.NO), identity)
	assert described == [messages.all_entries_text(Answer.NO, identity), messages.export_mark_text(identity)]


def test_no_access_line_carries_the_token():
	fake = FakeKimai()
	fake.add_entry(user=fake.api_user)
	described = " ".join(messages.access_lines(fake.client().access(), identity))
	assert TOKEN not in described


def test_the_own_entries_warning_goes_through_the_translation_and_fits_a_detail():
	text = messages.own_entries_text(identity)
	assert messages.own_entries_text(marked) == f"[{text}]"
	assert "view_other_timesheet" in text
	assert len(text) <= MAX_DETAIL_TEXT


def test_a_refused_delete_says_what_did_not_happen_and_carries_the_reason():
	text = messages.release_refused_text("Kimai did not answer in time. Try again later.", identity)
	assert text.startswith("The Timesheet was not deleted")
	assert text.endswith("Kimai did not answer in time. Try again later.")
	assert messages.release_refused_text("why", marked).startswith("[The Timesheet was not deleted")
	assert messages.release_refused_text("why", marked).endswith("why")


def test_a_refused_delete_has_a_title():
	assert messages.release_title(identity) == "Timesheet not deleted"
	assert messages.release_title(marked) == "[Timesheet not deleted]"


def test_the_reasons_of_a_delete_refused_before_kimai_was_asked_say_when_to_try_again():
	busy = messages.release_busy_text(identity)
	unavailable = messages.release_lock_text(identity)
	assert "Try again in a moment" in busy
	assert "Try again later" in unavailable
	assert busy != unavailable
	assert messages.release_busy_text(marked) == f"[{busy}]"
	assert messages.release_lock_text(marked) == f"[{unavailable}]"


def test_the_reason_of_a_delete_refused_while_the_mark_is_switched_off_names_both_switches():
	text = messages.release_mark_off_text(identity)
	assert "switched off in the Kimai connection" in text
	assert '"Mark entries as exported after import"' in text
	assert '"Release the mark when a Timesheet is deleted"' in text
	assert messages.release_mark_off_text(marked) == f"[{text}]"


def test_the_customer_of_no_connection_is_named_with_its_id_and_the_entries_that_wait():
	text = messages.undistributed_text(42, "Invented Customer", 3, identity)
	assert "42" in text and "3 entries" in text
	# The log cuts a long text at the end, so the name stands there and the id stays.
	assert text.endswith("Invented Customer")
	assert messages.undistributed_text(42, "Invented Customer", 3, marked).startswith("[")


def test_a_migration_that_waits_says_where_to_read_how_it_goes_on():
	text = messages.migration_pending_text(identity)
	assert "Error Log" in text and "0.3.0" in text
	assert messages.migration_pending_text(marked) == f"[{text}]"
