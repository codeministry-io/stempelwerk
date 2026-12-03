"""The export mark of one time entry, without a bench.

The fake answers like Kimai 2.74.0: `GET /api/timesheets/{id}` returns the entry with its boolean `exported`
(src/API/TimesheetController.php, getAction; src/Entity/Timesheet.php, the serialised fields `id` and `exported`),
and `PATCH /api/timesheets/{id}/export` without a body TOGGLES the flag and returns the entry (exportAction). The
toggle needs edit_export_own_timesheet or edit_export_other_timesheet (src/Voter/TimesheetVoter.php, EDIT_EXPORT);
taking the mark back needs edit_exported_timesheet on top, otherwise Kimai answers 403. An unknown id is a 404 with
Kimai's error body (tests/API/APIControllerBaseTestCase.php, assertEntityNotFound). Every entry is invented.

Because the PATCH toggles, the client reads first and toggles only when the state differs from the wanted one.
"""

import dataclasses
import json
import re

import pytest

from stempelwerk.kimai.client import (
	ErrorCode,
	ExportResult,
	KimaiClient,
	KimaiError,
	Request,
	Response,
	TransportError,
)
from stempelwerk.tests.test_kimai_client import BASE, TOKEN, FakeTransport, json_response

ENTRY_ID = 4711

ENTRY_URL = re.compile(r"https://kimai\.example\.com/api/timesheets/(\d+)(/export)?")

KIMAI_NOT_FOUND = {"code": 404, "message": "Not Found"}
KIMAI_FORBIDDEN = {"code": 403, "message": "Forbidden"}


def entry(entry_id: int = ENTRY_ID, exported: bool = False, **changes) -> dict:
	# The shape of the entity Kimai serialises, reduced to invented values.
	return {
		"id": entry_id,
		"begin": "2026-11-02T09:00:00+0100",
		"end": "2026-11-02T10:30:00+0100",
		"duration": 5400,
		"description": "Invented workshop preparation",
		"user": 3,
		"activity": 7,
		"project": 2,
		"tags": [],
		"billable": True,
		"exported": exported,
		"metaFields": [],
		**changes,
	}


class EntryKimai:
	"""Holds the export flag of each entry and serves GET and the toggling PATCH like Kimai 2.74.0."""

	def __init__(
		self,
		flags: dict[int, bool] | None = None,
		*,
		may_read: bool = True,
		may_export: bool = True,
		may_edit_exported: bool = True,
	):
		self.flags = {ENTRY_ID: False} if flags is None else dict(flags)
		self.may_read = may_read
		self.may_export = may_export
		self.may_edit_exported = may_edit_exported
		self.requests: list[Request] = []

	def __call__(self, request: Request) -> Response:
		self.requests.append(request)
		match = ENTRY_URL.fullmatch(request.url)
		assert match, request.url
		entry_id, toggle = int(match[1]), match[2] is not None
		if entry_id not in self.flags:
			return json_response(KIMAI_NOT_FOUND, status=404)
		if not toggle:
			assert request.method == "GET"
			if not self.may_read:
				return json_response(KIMAI_FORBIDDEN, status=403)
			return json_response(entry(entry_id, self.flags[entry_id]))
		assert request.method == "PATCH"
		assert request.body is None
		if not self.may_export or (self.flags[entry_id] and not self.may_edit_exported):
			return json_response(KIMAI_FORBIDDEN, status=403)
		self.flags[entry_id] = not self.flags[entry_id]
		return json_response(entry(entry_id, self.flags[entry_id]))

	@property
	def toggles(self) -> list[Request]:
		return [request for request in self.requests if request.method == "PATCH"]


class ScriptedKimai:
	"""Answers request n with the n-th prepared response or error, for answers a real Kimai would not give."""

	def __init__(self, *answers: Response | Exception):
		self.answers = list(answers)
		self.requests: list[Request] = []

	def __call__(self, request: Request) -> Response:
		self.requests.append(request)
		answer = self.answers[len(self.requests) - 1]
		if isinstance(answer, Exception):
			raise answer
		return answer


def kimai_with(transport) -> KimaiClient:
	return KimaiClient(BASE, TOKEN, transport=transport)


# --- reading the export state -------------------------------------------------------------------------------------


@pytest.mark.parametrize("flag", [False, True])
def test_is_exported_reads_the_flag_of_one_entry(flag):
	fake = EntryKimai({ENTRY_ID: flag})
	assert kimai_with(fake).is_exported(ENTRY_ID) is flag
	[request] = fake.requests
	assert request.method == "GET"
	assert request.url == "https://kimai.example.com/api/timesheets/4711"
	assert request.body is None
	assert request.headers["Authorization"] == f"Bearer {TOKEN}"
	assert request.headers["Accept"] == "application/json"


def test_is_exported_reads_below_a_base_path():
	fake = FakeTransport(json_response(entry()))
	KimaiClient("https://www.example.com/kimai/api/", TOKEN, transport=fake).is_exported(ENTRY_ID)
	assert fake.requests[0].url == "https://www.example.com/kimai/api/timesheets/4711"


@pytest.mark.parametrize(
	"body",
	[
		b"<!doctype html><title>Welcome</title>",
		b"",
		b"\xff\xfe",
		b"null",
		json.dumps([entry()]).encode(),
		json.dumps({"exported": False}).encode(),
		json.dumps(entry(id="4711")).encode(),
		json.dumps(entry(id=4711.0)).encode(),
		json.dumps(entry(id=True)).encode(),
		# Another entry than the one asked for: its flag says nothing about this one.
		json.dumps(entry(id=4712)).encode(),
		json.dumps({key: value for key, value in entry().items() if key != "exported"}).encode(),
		json.dumps(entry(exported=None)).encode(),
		json.dumps(entry(exported="false")).encode(),
		json.dumps(entry(exported=0)).encode(),
		json.dumps(entry(exported=1)).encode(),
	],
)
def test_an_answer_that_is_not_the_entry_asked_for_is_not_kimai(body):
	fake = FakeTransport(Response(status=200, headers={"content-type": "application/json"}, body=body))
	with pytest.raises(KimaiError) as caught:
		kimai_with(fake).is_exported(ENTRY_ID)
	assert caught.value.code is ErrorCode.NOT_KIMAI
	assert caught.value.status == 200


@pytest.mark.parametrize("entry_id", [0, -1, True, False, "4711", 4711.0, None, "4711/export"])
def test_an_entry_id_that_is_no_kimai_id_is_refused_before_any_request(entry_id):
	fake = EntryKimai()
	kimai = kimai_with(fake)
	with pytest.raises(ValueError, match="entry_id"):
		kimai.is_exported(entry_id)
	with pytest.raises(ValueError, match="entry_id"):
		kimai.set_exported(entry_id, True)
	assert fake.requests == []


# --- setting the export state -------------------------------------------------------------------------------------


def test_set_exported_reads_first_and_toggles_an_entry_that_is_not_exported():
	fake = EntryKimai({ENTRY_ID: False})
	result = kimai_with(fake).set_exported(ENTRY_ID, True)
	assert result == ExportResult(entry_id=ENTRY_ID, exported=True, changed=True)
	assert [(request.method, request.url) for request in fake.requests] == [
		("GET", "https://kimai.example.com/api/timesheets/4711"),
		("PATCH", "https://kimai.example.com/api/timesheets/4711/export"),
	]
	# Kimai's exportAction reads no body; the PATCH carries the token like every other call.
	assert fake.requests[1].body is None
	assert fake.requests[1].headers["Authorization"] == f"Bearer {TOKEN}"
	assert fake.flags[ENTRY_ID] is True


def test_set_exported_leaves_an_entry_alone_that_is_already_exported():
	# Toggling here would take the mark back: the reason the client reads before it writes.
	fake = EntryKimai({ENTRY_ID: True})
	result = kimai_with(fake).set_exported(ENTRY_ID, True)
	assert result == ExportResult(entry_id=ENTRY_ID, exported=True, changed=False)
	assert fake.toggles == []
	assert fake.flags[ENTRY_ID] is True


def test_set_exported_takes_the_mark_back():
	fake = EntryKimai({ENTRY_ID: True})
	result = kimai_with(fake).set_exported(ENTRY_ID, False)
	assert result == ExportResult(entry_id=ENTRY_ID, exported=False, changed=True)
	assert len(fake.toggles) == 1
	assert fake.flags[ENTRY_ID] is False


def test_set_exported_leaves_an_entry_alone_that_is_not_exported():
	fake = EntryKimai({ENTRY_ID: False})
	result = kimai_with(fake).set_exported(ENTRY_ID, False)
	assert result == ExportResult(entry_id=ENTRY_ID, exported=False, changed=False)
	assert fake.toggles == []


def test_set_exported_asks_before_it_toggles_whether_the_entry_is_still_the_one_meant():
	# The mark locks the entry in Kimai, so the caller may look at what the read answered before the toggle is sent.
	fake = EntryKimai({ENTRY_ID: False})
	seen = []

	def confirm(data) -> bool:
		seen.append(data)
		return False

	result = kimai_with(fake).set_exported(ENTRY_ID, True, confirm=confirm)

	assert seen == [entry(ENTRY_ID, False)]
	# Nothing was toggled: the entry has the state it had, which is not the one asked for.
	assert result == ExportResult(entry_id=ENTRY_ID, exported=False, changed=False)
	assert fake.toggles == []
	assert fake.flags[ENTRY_ID] is False


def test_set_exported_toggles_an_entry_the_caller_confirms():
	fake = EntryKimai({ENTRY_ID: False})
	result = kimai_with(fake).set_exported(ENTRY_ID, True, confirm=lambda data: data["duration"] == 5400)
	assert result == ExportResult(entry_id=ENTRY_ID, exported=True, changed=True)
	assert len(fake.toggles) == 1


def test_set_exported_does_not_ask_about_an_entry_that_needs_no_toggle():
	fake = EntryKimai({ENTRY_ID: True})
	asked = []
	result = kimai_with(fake).set_exported(ENTRY_ID, True, confirm=asked.append)
	assert result == ExportResult(entry_id=ENTRY_ID, exported=True, changed=False)
	assert asked == []
	assert fake.toggles == []


def test_setting_the_same_state_twice_toggles_once():
	# A retried submit or a catch-up after a failed run must not flip the mark back.
	fake = EntryKimai({ENTRY_ID: False})
	kimai = kimai_with(fake)
	first = kimai.set_exported(ENTRY_ID, True)
	second = kimai.set_exported(ENTRY_ID, True)
	assert (first.changed, second.changed) == (True, False)
	assert len(fake.toggles) == 1
	assert fake.flags[ENTRY_ID] is True


def test_only_the_entry_asked_for_is_touched():
	fake = EntryKimai({ENTRY_ID: False, 4712: False})
	kimai_with(fake).set_exported(4712, True)
	assert fake.flags == {ENTRY_ID: False, 4712: True}


@pytest.mark.parametrize("wanted", [1, 0, "yes", None, "true"])
def test_a_wanted_state_that_is_no_boolean_is_refused_before_any_request(wanted):
	fake = EntryKimai()
	with pytest.raises(ValueError, match="exported"):
		kimai_with(fake).set_exported(ENTRY_ID, wanted)
	assert fake.requests == []


def test_the_result_is_immutable():
	result = kimai_with(EntryKimai()).set_exported(ENTRY_ID, True)
	with pytest.raises(dataclasses.FrozenInstanceError):
		result.changed = False


@pytest.mark.parametrize("wanted", [True, False])
def test_a_toggle_that_does_not_end_in_the_wanted_state_is_a_conflict_and_not_retried(wanted):
	# Someone else toggled between the read and the write, so Kimai's toggle undid theirs. Toggling again blindly
	# could flip it once more; the caller has to look.
	fake = ScriptedKimai(json_response(entry(exported=not wanted)), json_response(entry(exported=not wanted)))
	with pytest.raises(KimaiError) as caught:
		kimai_with(fake).set_exported(ENTRY_ID, wanted)
	assert caught.value.code is ErrorCode.EXPORT_CONFLICT
	assert caught.value.status == 200
	assert "4711" in caught.value.detail
	assert len(fake.requests) == 2


@pytest.mark.parametrize(
	"answer",
	[
		Response(status=200, headers={}, body=b"<html>Saved</html>"),
		json_response(entry(id=4712, exported=True)),
		json_response(entry(exported="true")),
		json_response({"code": 200, "message": "OK"}),
	],
)
def test_a_toggle_answer_that_is_not_the_entry_is_not_kimai(answer):
	fake = ScriptedKimai(json_response(entry(exported=False)), answer)
	with pytest.raises(KimaiError) as caught:
		kimai_with(fake).set_exported(ENTRY_ID, True)
	assert caught.value.code is ErrorCode.NOT_KIMAI
	assert len(fake.requests) == 2


# --- an entry that no longer exists -------------------------------------------------------------------------------


def test_reading_a_deleted_entry_names_it_as_gone():
	fake = EntryKimai({})
	with pytest.raises(KimaiError) as caught:
		kimai_with(fake).is_exported(ENTRY_ID)
	assert caught.value.code is ErrorCode.ENTRY_GONE
	assert caught.value.status == 404
	assert "4711" in caught.value.detail


def test_setting_a_deleted_entry_names_it_as_gone_without_a_toggle():
	fake = EntryKimai({})
	with pytest.raises(KimaiError) as caught:
		kimai_with(fake).set_exported(ENTRY_ID, True)
	assert caught.value.code is ErrorCode.ENTRY_GONE
	assert fake.toggles == []


def test_an_entry_deleted_between_read_and_toggle_is_gone():
	fake = ScriptedKimai(json_response(entry(exported=False)), json_response(KIMAI_NOT_FOUND, status=404))
	with pytest.raises(KimaiError) as caught:
		kimai_with(fake).set_exported(ENTRY_ID, True)
	assert caught.value.code is ErrorCode.ENTRY_GONE
	assert caught.value.status == 404


@pytest.mark.parametrize(
	"answer",
	[
		Response(status=404, headers={"content-type": "text/html"}, body=b"<html>Not here</html>"),
		Response(status=404, headers={}, body=b""),
		json_response({"message": "Not Found"}, status=404),
		json_response({"code": "404", "message": "Not Found"}, status=404),
		json_response({"code": 404.0, "message": "Not Found"}, status=404),
		json_response([KIMAI_NOT_FOUND], status=404),
	],
)
def test_a_404_without_kimais_error_body_is_a_wrong_address_not_a_deleted_entry(answer):
	# Only Kimai answers a missing entity with its JSON error; anything else at that path is no Kimai API at all.
	with pytest.raises(KimaiError) as caught:
		kimai_with(FakeTransport(answer)).is_exported(ENTRY_ID)
	assert caught.value.code is ErrorCode.NOT_FOUND
	assert caught.value.status == 404


def test_the_gone_entry_has_its_own_message():
	assert KimaiError(ErrorCode.ENTRY_GONE).message != KimaiError(ErrorCode.NOT_FOUND).message
	assert "no longer exists" in KimaiError(ErrorCode.ENTRY_GONE).message


# --- refused permissions ------------------------------------------------------------------------------------------


def test_a_refused_read_keeps_the_permission_code_and_names_the_read():
	fake = EntryKimai(may_read=False)
	with pytest.raises(KimaiError) as caught:
		kimai_with(fake).set_exported(ENTRY_ID, True)
	assert caught.value.code is ErrorCode.PERMISSION_MISSING
	assert caught.value.status == 403
	assert "reading" in caught.value.detail
	assert "4711" in caught.value.detail
	assert fake.toggles == []


def test_a_refused_mark_names_the_export_permission():
	fake = EntryKimai({ENTRY_ID: False}, may_export=False)
	with pytest.raises(KimaiError) as caught:
		kimai_with(fake).set_exported(ENTRY_ID, True)
	assert caught.value.code is ErrorCode.PERMISSION_MISSING
	assert caught.value.status == 403
	assert "marking" in caught.value.detail
	assert "edit_export_own_timesheet" in caught.value.detail
	assert "edit_export_other_timesheet" in caught.value.detail
	assert "edit_exported_timesheet" not in caught.value.detail
	assert fake.flags[ENTRY_ID] is False


def test_a_refused_take_back_names_the_permission_for_exported_entries():
	# Exporting worked, but an exported entry is locked: undoing the mark needs edit_exported_timesheet as well.
	fake = EntryKimai({ENTRY_ID: True}, may_edit_exported=False)
	with pytest.raises(KimaiError) as caught:
		kimai_with(fake).set_exported(ENTRY_ID, False)
	assert caught.value.code is ErrorCode.PERMISSION_MISSING
	assert caught.value.status == 403
	assert "taking back" in caught.value.detail
	assert "edit_exported_timesheet" in caught.value.detail
	assert fake.flags[ENTRY_ID] is True


# --- every other failure stays what it is -------------------------------------------------------------------------


@pytest.mark.parametrize(
	("answer", "code", "status"),
	[
		(Response(status=401, headers={}, body=b""), ErrorCode.TOKEN_REFUSED, 401),
		(Response(status=500, headers={}, body=b"oops"), ErrorCode.SERVER_ERROR, 500),
		(Response(status=409, headers={}, body=b""), ErrorCode.UNEXPECTED_STATUS, 409),
		(Response(status=302, headers={"location": "/login"}, body=b""), ErrorCode.REDIRECTED, 302),
		(TransportError(ErrorCode.TIMEOUT, "timed out"), ErrorCode.TIMEOUT, None),
	],
)
@pytest.mark.parametrize("on_toggle", [False, True])
def test_other_failures_keep_their_code_on_read_and_toggle(answer, code, status, on_toggle):
	answers = (json_response(entry(exported=False)), answer) if on_toggle else (answer,)
	fake = ScriptedKimai(*answers)
	with pytest.raises(KimaiError) as caught:
		kimai_with(fake).set_exported(ENTRY_ID, True)
	assert caught.value.code is code
	assert caught.value.status == status
	assert len(fake.requests) == len(answers)


def test_a_redirected_toggle_names_its_target():
	fake = ScriptedKimai(
		json_response(entry(exported=False)), Response(status=302, headers={"location": "/login"}, body=b"")
	)
	with pytest.raises(KimaiError) as caught:
		kimai_with(fake).set_exported(ENTRY_ID, True)
	assert caught.value.detail == "https://kimai.example.com/login"


# --- the token never leaks ----------------------------------------------------------------------------------------


def leaky_answers():
	# The token echoed back in every place an answer can carry text.
	echoed = f"invalid token {TOKEN}".encode()
	return [
		Response(
			status=401, headers={"www-authenticate": f'Bearer error_description="{TOKEN}"'}, body=echoed
		),
		Response(status=403, headers={}, body=echoed),
		json_response({"code": 403, "message": TOKEN}, status=403),
		Response(status=404, headers={}, body=echoed),
		json_response({"code": 404, "message": TOKEN}, status=404),
		Response(status=500, headers={}, body=echoed),
		Response(status=418, headers={}, body=echoed),
		Response(status=200, headers={}, body=echoed),
		json_response(entry(id=TOKEN)),
		json_response(entry(exported=TOKEN)),
		json_response({"id": ENTRY_ID, "exported": False, "description": TOKEN}),
		Response(
			status=302, headers={"location": f"https://kimai.example.com/login?token={TOKEN}"}, body=b""
		),
		TransportError(ErrorCode.UNREACHABLE, f"could not send {TOKEN}"),
		TransportError(ErrorCode.TLS, f"handshake with Bearer {TOKEN} failed"),
	]


def assert_no_token(error: KimaiError) -> None:
	for text in (str(error), repr(error), error.message, error.detail, *map(str, error.args)):
		assert TOKEN not in text
	assert error.__cause__ is None
	assert error.__context__ is None or error.__suppress_context__ is True


@pytest.mark.parametrize("answer", leaky_answers())
def test_the_token_never_appears_in_an_error_of_the_read(answer):
	fake = ScriptedKimai(answer)
	try:
		kimai_with(fake).is_exported(ENTRY_ID)
	except KimaiError as error:
		assert_no_token(error)
	else:
		# Only the answer that is a valid entry with the token in another field succeeds; nothing to leak then.
		assert TOKEN in answer.body.decode()


@pytest.mark.parametrize("answer", leaky_answers())
def test_the_token_never_appears_in_an_error_of_the_toggle(answer):
	fake = ScriptedKimai(json_response(entry(exported=False)), answer)
	with pytest.raises(KimaiError) as caught:
		kimai_with(fake).set_exported(ENTRY_ID, True)
	assert_no_token(caught.value)


def test_a_conflict_does_not_repeat_the_answer():
	fake = ScriptedKimai(
		json_response(entry(exported=False)), json_response(entry(exported=False, description=TOKEN))
	)
	with pytest.raises(KimaiError) as caught:
		kimai_with(fake).set_exported(ENTRY_ID, True)
	assert caught.value.code is ErrorCode.EXPORT_CONFLICT
	assert_no_token(caught.value)
