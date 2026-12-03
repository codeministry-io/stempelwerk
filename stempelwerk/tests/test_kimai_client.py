"""The Kimai client without a bench: it reads the Kimai version with a Bearer token, turns every failure into one
error with a stable code and a message meant for a person, and never lets the token slip into anything printed.

No test opens a socket: the client gets a fake transport, and the default transport gets a fake opener. The
answers of the fake mirror Kimai 2.74.0 (src/API/StatusController.php, src/API/Model/Version.php, the API firewall
in config/packages/security.yaml and the error shapes asserted in tests/API/APIControllerBaseTestCase.php).
"""

import ast
import dataclasses
import http.client
import io
import json
import socket
import ssl
import sys
import urllib.error
import urllib.request
import urllib.response
from pathlib import Path

import pytest

from stempelwerk import __version__
from stempelwerk.kimai import client
from stempelwerk.kimai.client import (
	MESSAGES,
	PERMISSION_MESSAGES,
	Access,
	Answer,
	Call,
	ErrorCode,
	KimaiClient,
	KimaiError,
	KimaiVersion,
	NoRedirectHandler,
	Request,
	Response,
	TransportError,
	UrllibTransport,
)
from stempelwerk.tests.fake_kimai import BASE_URL, DEFAULT_PERMISSIONS, FakeKimai

BASE = "https://kimai.example.com"
# Invented; long and distinctive enough that a leak shows up in a plain substring check.
TOKEN = "invented-token-5c2f9e81d4a7b360"

VERSION_BODY = {"version": "2.74.0", "versionId": 27400, "copyright": "Kimai 2.74.0 by Example Author."}


def json_response(payload, status: int = 200, headers: dict | None = None) -> Response:
	return Response(
		status=status,
		headers={"content-type": "application/json", **(headers or {})},
		body=json.dumps(payload).encode(),
	)


class FakeTransport:
	"""Answers every request with one prepared response or error and remembers what was asked."""

	def __init__(self, answer: Response | Exception):
		self.answer = answer
		self.requests: list[Request] = []

	def __call__(self, request: Request) -> Response:
		self.requests.append(request)
		if isinstance(self.answer, Exception):
			raise self.answer
		return self.answer


def make_client(answer: Response | Exception, base: str = BASE, token: str = TOKEN):
	transport = FakeTransport(answer)
	return KimaiClient(base, token, transport=transport), transport


def failure(answer: Response | Exception) -> KimaiError:
	kimai, _ = make_client(answer)
	with pytest.raises(KimaiError) as caught:
		kimai.version()
	return caught.value


# --- the base address ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
	("entered", "normalised"),
	[
		("https://kimai.example.com", "https://kimai.example.com"),
		("https://kimai.example.com/", "https://kimai.example.com"),
		("https://kimai.example.com///", "https://kimai.example.com"),
		# The API address is what people often copy from the Kimai docs or the API token page.
		("https://kimai.example.com/api", "https://kimai.example.com"),
		("https://kimai.example.com/api/", "https://kimai.example.com"),
		("  https://kimai.example.com/api/  \n", "https://kimai.example.com"),
		("HTTPS://kimai.example.com", "https://kimai.example.com"),
		("https://kimai.example.com:8443/", "https://kimai.example.com:8443"),
		("https://www.example.com/kimai/", "https://www.example.com/kimai"),
		("https://www.example.com/kimai/api", "https://www.example.com/kimai"),
		# Only a trailing segment named exactly "api" is the API suffix, not a path that merely ends in those letters.
		("https://www.example.com/kimai-api", "https://www.example.com/kimai-api"),
		("http://localhost:8001/", "http://localhost:8001"),
	],
)
def test_base_address_is_normalised(entered, normalised):
	kimai, _ = make_client(json_response(VERSION_BODY), base=entered)
	assert kimai.base_url == normalised


def test_version_is_read_from_the_api_below_the_base_address():
	kimai, transport = make_client(json_response(VERSION_BODY), base="https://www.example.com/kimai/api/")
	kimai.version()
	assert transport.requests[0].url == "https://www.example.com/kimai/api/version"


@pytest.mark.parametrize(
	"entered",
	[
		"",
		"   ",
		"kimai.example.com",
		"ftp://kimai.example.com",
		"https://",
		"https:///api",
		"https://kimai.example.com/?tenant=1",
		"https://kimai.example.com/#top",
		# Credentials inside the address would end up in every message that names the address.
		"https://user:secret@kimai.example.com",
		"https://kimai.example.com:port/",
		None,
	],
)
def test_an_address_that_is_no_web_address_is_refused_before_any_request(entered):
	transport = FakeTransport(json_response(VERSION_BODY))
	with pytest.raises(KimaiError) as caught:
		KimaiClient(entered, TOKEN, transport=transport)
	assert caught.value.code is ErrorCode.INVALID_ADDRESS
	assert transport.requests == []


# --- the token ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
	"token",
	[
		"",
		"   ",
		None,
		"two words",
		# A line break would let the token add headers of its own to the request.
		"invented\r\nX-Injected: 1",
		"invented\ttoken",
	],
)
def test_a_missing_or_malformed_token_is_refused_before_any_request(token):
	transport = FakeTransport(json_response(VERSION_BODY))
	with pytest.raises(KimaiError) as caught:
		KimaiClient(BASE, token, transport=transport)
	assert caught.value.code is ErrorCode.INVALID_TOKEN
	assert transport.requests == []


def test_whitespace_around_a_pasted_token_is_dropped():
	kimai, transport = make_client(json_response(VERSION_BODY), token=f"  {TOKEN}\n")
	kimai.version()
	assert transport.requests[0].headers["Authorization"] == f"Bearer {TOKEN}"


# --- reading the version ------------------------------------------------------------------------------------------


def test_version_sends_one_get_with_the_bearer_token():
	kimai, transport = make_client(json_response(VERSION_BODY))
	kimai.version()
	[request] = transport.requests
	assert request.method == "GET"
	assert request.url == "https://kimai.example.com/api/version"
	assert request.body is None
	# Kimai 2.74.0 knows no other way to authenticate an API call (security.yaml, firewall "api").
	assert request.headers["Authorization"] == f"Bearer {TOKEN}"
	assert request.headers["Accept"] == "application/json"
	assert request.headers["User-Agent"] == f"Stempelwerk/{__version__}"


def test_version_returns_version_id_and_copyright():
	kimai, _ = make_client(json_response(VERSION_BODY))
	assert kimai.version() == KimaiVersion(
		version="2.74.0", version_id=27400, copyright="Kimai 2.74.0 by Example Author."
	)


def test_the_version_is_immutable():
	kimai, _ = make_client(json_response(VERSION_BODY))
	version = kimai.version()
	with pytest.raises(dataclasses.FrozenInstanceError):
		version.version = "9.9.9"


def test_any_success_status_is_accepted():
	kimai, _ = make_client(json_response(VERSION_BODY, status=203))
	assert kimai.version().version == "2.74.0"


# --- answers that are errors --------------------------------------------------------------------------------------


def test_a_refused_token_is_named_as_such():
	# A Bearer token Kimai does not know or that expired: Symfony's AccessTokenAuthenticator (security-http v6.4.51)
	# answers 401 with an empty body and the reason only in WWW-Authenticate.
	error = failure(
		Response(
			status=401,
			headers={
				"www-authenticate": 'Bearer realm="api",error="invalid_token",error_description="Invalid credentials."'
			},
			body=b"",
		)
	)
	assert error.code is ErrorCode.TOKEN_REFUSED
	assert error.status == 401


def test_a_token_without_api_permission_is_named_as_such():
	# The token is valid, but the role of its user lacks api_access (src/Voter/ApiVoter.php).
	error = failure(json_response({"code": 403, "message": "Forbidden"}, status=403))
	assert error.code is ErrorCode.PERMISSION_MISSING
	assert error.status == 403


@pytest.mark.parametrize(
	"answer",
	[
		json_response({"code": 404, "message": "Not Found"}, status=404),
		Response(status=404, headers={"content-type": "text/html"}, body=b"<html>Not here</html>"),
	],
)
def test_an_address_without_the_kimai_api_is_named_as_wrong(answer):
	error = failure(answer)
	assert error.code is ErrorCode.NOT_FOUND
	assert error.status == 404


@pytest.mark.parametrize("status", [500, 502, 503, 504, 599])
def test_a_server_error_is_named_as_such(status):
	error = failure(Response(status=status, headers={}, body=b"Bad Gateway"))
	assert error.code is ErrorCode.SERVER_ERROR
	assert error.status == status


@pytest.mark.parametrize("status", [400, 405, 418, 429, 100, 199])
def test_any_other_status_is_unexpected(status):
	error = failure(Response(status=status, headers={}, body=b""))
	assert error.code is ErrorCode.UNEXPECTED_STATUS
	assert error.status == status


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_is_not_followed_and_names_its_target(status):
	# Following it would send the token to wherever the redirect points.
	error = failure(
		Response(status=status, headers={"location": "https://login.example.net/sso?next=/api"}, body=b"")
	)
	assert error.code is ErrorCode.REDIRECTED
	assert error.status == status
	assert error.detail == "https://login.example.net/sso?next=/api"


def test_a_relative_redirect_names_the_full_target():
	error = failure(Response(status=302, headers={"location": "/login"}, body=b""))
	assert error.code is ErrorCode.REDIRECTED
	assert error.detail == "https://kimai.example.com/login"


def test_a_redirect_without_a_target_still_counts_as_redirect():
	error = failure(Response(status=302, headers={}, body=b""))
	assert error.code is ErrorCode.REDIRECTED
	assert error.detail == ""


# --- answers that are not Kimai -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
	"body",
	[
		b"<!doctype html><title>Welcome</title>",
		b"",
		b"\xff\xfe\xfa",
		b"[1, 2, 3]",
		b'"2.74.0"',
		b"null",
		json.dumps({"message": "pong"}).encode(),
		json.dumps({**VERSION_BODY, "version": 2.74}).encode(),
		json.dumps({**VERSION_BODY, "version": "  "}).encode(),
		json.dumps({**VERSION_BODY, "versionId": "27400"}).encode(),
		json.dumps({**VERSION_BODY, "versionId": True}).encode(),
		json.dumps({**VERSION_BODY, "copyright": None}).encode(),
		json.dumps({"version": "2.74.0", "versionId": 27400}).encode(),
	],
)
def test_a_success_that_is_not_the_kimai_version_is_named_as_not_kimai(body):
	error = failure(Response(status=200, headers={"content-type": "text/html"}, body=body))
	assert error.code is ErrorCode.NOT_KIMAI
	assert error.status == 200


# --- failures of the transport ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
	"code", [ErrorCode.UNREACHABLE, ErrorCode.TIMEOUT, ErrorCode.TLS, ErrorCode.INSECURE_ADDRESS]
)
def test_a_transport_failure_keeps_its_code_and_detail(code):
	error = failure(TransportError(code, "the reason"))
	assert error.code is code
	assert error.status is None
	assert error.detail == "the reason"


def test_a_transport_error_names_only_its_code_and_detail():
	error = TransportError(ErrorCode.TIMEOUT, "timed out")
	assert error.code is ErrorCode.TIMEOUT
	assert error.detail == "timed out"
	assert str(error) == "timeout: timed out"


# --- the error ----------------------------------------------------------------------------------------------------


def test_the_codes_are_stable():
	# Other modules and the translations key on these strings, so renaming one is a breaking change.
	assert {code.value for code in ErrorCode} == {
		"invalid_address",
		"invalid_token",
		"insecure_address",
		"unreachable",
		"timeout",
		"tls",
		"redirected",
		"token_refused",
		"permission_missing",
		"not_found",
		"server_error",
		"unexpected_status",
		"not_kimai",
		"paging_inconsistent",
		"too_many_pages",
		"entry_gone",
		"export_conflict",
		"record_refused",
	}


def test_every_code_has_its_own_message_for_a_person():
	messages = [KimaiError(code).message for code in ErrorCode]
	assert all(message.strip() for message in messages)
	assert len(set(messages)) == len(messages)
	# A later task maps each code to a translated text; a placeholder would not survive that.
	assert not any("{" in message for message in messages)


def test_the_error_reads_as_its_message_and_shows_its_code_in_repr():
	error = KimaiError(ErrorCode.TOKEN_REFUSED, status=401, detail="")
	assert str(error) == error.message
	assert error.args == (error.message,)
	assert repr(error) == "KimaiError(code='token_refused', status=401)"


def test_the_message_of_a_missing_permission_names_the_kimai_permission():
	assert "api_access" in KimaiError(ErrorCode.PERMISSION_MISSING).message


def test_the_message_of_an_insecure_address_names_https():
	assert "https://" in KimaiError(ErrorCode.INSECURE_ADDRESS).message


# --- the token never leaks ----------------------------------------------------------------------------------------


def test_the_client_masks_the_token_in_repr_and_str():
	kimai, _ = make_client(json_response(VERSION_BODY))
	assert TOKEN not in repr(kimai)
	assert TOKEN not in str(kimai)
	assert repr(kimai) == "KimaiClient(base_url='https://kimai.example.com', token='***')"


def test_the_request_hides_its_headers_in_repr():
	kimai, transport = make_client(json_response(VERSION_BODY))
	kimai.version()
	assert TOKEN not in repr(transport.requests[0])
	assert TOKEN not in str(transport.requests[0])


def leaky_answers():
	# The token echoed back in every place an answer can carry text.
	echoed = f"invalid token {TOKEN}".encode()
	return [
		Response(
			status=401, headers={"www-authenticate": f'Bearer error_description="{TOKEN}"'}, body=echoed
		),
		Response(status=403, headers={}, body=echoed),
		Response(status=404, headers={}, body=echoed),
		Response(status=500, headers={}, body=echoed),
		Response(status=418, headers={}, body=echoed),
		Response(status=200, headers={}, body=echoed),
		Response(
			status=302, headers={"location": f"https://kimai.example.com/login?token={TOKEN}"}, body=b""
		),
		TransportError(ErrorCode.UNREACHABLE, f"could not send {TOKEN}"),
		TransportError(ErrorCode.TLS, f"handshake with Bearer {TOKEN} failed"),
	]


@pytest.mark.parametrize("answer", leaky_answers())
def test_the_token_never_appears_in_an_error(answer):
	error = failure(answer)
	for text in (str(error), repr(error), error.message, error.detail, *map(str, error.args)):
		assert TOKEN not in text
	# No original exception is chained or shown, so a logged traceback cannot show the original text either.
	assert error.__cause__ is None
	assert error.__context__ is None or error.__suppress_context__ is True


def test_the_masked_detail_keeps_the_rest_of_the_reason():
	error = failure(TransportError(ErrorCode.UNREACHABLE, f"could not send {TOKEN} to the host"))
	assert error.detail == "could not send *** to the host"


def test_a_refused_address_does_not_repeat_its_credentials():
	with pytest.raises(KimaiError) as caught:
		KimaiClient(
			"https://user:invented-password@kimai.example.com",
			TOKEN,
			transport=FakeTransport(json_response(VERSION_BODY)),
		)
	assert caught.value.code is ErrorCode.INVALID_ADDRESS
	for text in (str(caught.value), repr(caught.value), caught.value.detail):
		assert "invented-password" not in text
		assert TOKEN not in text


# --- the default transport ----------------------------------------------------------------------------------------


def http_message(**fields: str) -> http.client.HTTPMessage:
	message = http.client.HTTPMessage()
	for name, value in fields.items():
		message[name.replace("_", "-")] = value
	return message


class FakeOpener:
	"""Stands in for urllib's opener: returns a prepared response, raises a prepared error, remembers the call."""

	def __init__(self, answer):
		self.answer = answer
		self.calls: list[tuple[urllib.request.Request, float]] = []

	def open(self, request, timeout):
		self.calls.append((request, timeout))
		if isinstance(self.answer, BaseException):
			raise self.answer
		return self.answer


def urllib_response(body: bytes, status: int = 200, **headers: str):
	return urllib.response.addinfourl(io.BytesIO(body), http_message(**headers), BASE, status)


def a_request(url: str = "https://kimai.example.com/api/version", method: str = "GET", body=None) -> Request:
	return Request(method=method, url=url, headers={"Authorization": f"Bearer {TOKEN}"}, body=body)


def test_the_default_transport_sends_method_url_headers_body_and_timeout():
	opener = FakeOpener(urllib_response(b'{"ok": true}', X_Total_Pages="3"))
	transport = UrllibTransport(timeout=4.5, opener=opener)
	response = transport(a_request(method="PATCH", body=b"{}"))
	[(sent, timeout)] = opener.calls
	assert sent.get_method() == "PATCH"
	assert sent.full_url == "https://kimai.example.com/api/version"
	assert sent.get_header("Authorization") == f"Bearer {TOKEN}"
	assert sent.data == b"{}"
	assert timeout == 4.5
	assert response == Response(status=200, headers={"x-total-pages": "3"}, body=b'{"ok": true}')


def test_the_default_transport_returns_an_error_status_as_a_response():
	error = urllib.error.HTTPError(
		BASE, 401, "Unauthorized", http_message(WWW_Authenticate='Bearer realm="api"'), io.BytesIO(b"")
	)
	transport = UrllibTransport(opener=FakeOpener(error))
	assert transport(a_request()) == Response(
		status=401, headers={"www-authenticate": 'Bearer realm="api"'}, body=b""
	)


@pytest.mark.parametrize(
	"url",
	[
		"http://kimai.example.com/api/version",
		"http://192.0.2.10/api/version",
		"ftp://kimai.example.com/api/version",
	],
)
def test_the_default_transport_refuses_anything_but_https_before_sending(url):
	opener = FakeOpener(urllib_response(b"{}"))
	with pytest.raises(TransportError) as caught:
		UrllibTransport(opener=opener)(a_request(url=url))
	assert caught.value.code is ErrorCode.INSECURE_ADDRESS
	assert opener.calls == []


@pytest.mark.parametrize(
	"url",
	[
		"https://kimai.example.com/api/version",
		"http://localhost/api/version",
		"http://localhost:8001/api/version",
		"http://127.0.0.1:8001/api/version",
	],
)
def test_the_default_transport_allows_https_and_plain_http_on_this_machine(url):
	opener = FakeOpener(urllib_response(b"{}"))
	assert UrllibTransport(opener=opener)(a_request(url=url)).status == 200


@pytest.mark.parametrize(
	("raised", "code"),
	[
		(urllib.error.URLError(ConnectionRefusedError(61, "Connection refused")), ErrorCode.UNREACHABLE),
		(urllib.error.URLError(socket.gaierror(8, "nodename nor servname provided")), ErrorCode.UNREACHABLE),
		(urllib.error.URLError("unknown url type"), ErrorCode.UNREACHABLE),
		(urllib.error.URLError(TimeoutError("timed out")), ErrorCode.TIMEOUT),
		(urllib.error.URLError(ssl.SSLCertVerificationError(1, "certificate verify failed")), ErrorCode.TLS),
		(TimeoutError("The read operation timed out"), ErrorCode.TIMEOUT),
		(ssl.SSLError(1, "bad record mac"), ErrorCode.TLS),
		(ConnectionResetError(54, "Connection reset by peer"), ErrorCode.UNREACHABLE),
		(http.client.RemoteDisconnected("Remote end closed connection"), ErrorCode.UNREACHABLE),
		(http.client.IncompleteRead(b"par"), ErrorCode.UNREACHABLE),
	],
)
def test_the_default_transport_names_each_network_failure(raised, code):
	with pytest.raises(TransportError) as caught:
		UrllibTransport(opener=FakeOpener(raised))(a_request())
	assert caught.value.code is code
	assert caught.value.detail


def test_the_default_transport_names_a_failure_while_reading_the_body():
	class SlowBody(io.BytesIO):
		def read(self, *args):
			raise TimeoutError("The read operation timed out")

	answer = urllib.response.addinfourl(SlowBody(), http_message(), BASE, 200)
	with pytest.raises(TransportError) as caught:
		UrllibTransport(opener=FakeOpener(answer))(a_request())
	assert caught.value.code is ErrorCode.TIMEOUT


def test_the_default_opener_does_not_follow_redirects():
	transport = UrllibTransport()
	assert any(isinstance(handler, NoRedirectHandler) for handler in transport.opener.handlers)
	assert not any(
		type(handler) is urllib.request.HTTPRedirectHandler for handler in transport.opener.handlers
	)
	# Declining the new request makes urllib raise the 3xx as HTTPError, which the transport returns as a response.
	assert (
		NoRedirectHandler().redirect_request(
			urllib.request.Request(BASE), None, 302, "Found", http_message(), "https://login.example.net/"
		)
		is None
	)


def test_the_default_transport_waits_a_bounded_time():
	assert 0 < UrllibTransport().timeout <= 60


def test_the_client_uses_the_default_transport_with_its_timeout():
	kimai = KimaiClient(BASE, TOKEN, timeout=7)
	assert isinstance(kimai.transport, UrllibTransport)
	assert kimai.transport.timeout == 7


def test_the_client_refuses_plain_http_to_another_machine_through_the_default_transport():
	# The default transport refuses before it opens anything, so this test sends nothing either.
	kimai = KimaiClient("http://kimai.example.com", TOKEN)
	with pytest.raises(KimaiError) as caught:
		kimai.version()
	assert caught.value.code is ErrorCode.INSECURE_ADDRESS


def test_the_module_imports_neither_frappe_nor_a_third_party_package():
	# The module is tested without a bench and the app declares no dependencies of its own.
	tree = ast.parse(Path(client.__file__).read_text(encoding="utf-8"))
	imported = set()
	for node in ast.walk(tree):
		if isinstance(node, ast.Import):
			imported.update(alias.name.split(".")[0] for alias in node.names)
		elif isinstance(node, ast.ImportFrom):
			imported.add((node.module or "").split(".")[0])
	assert imported
	assert imported <= {*sys.stdlib_module_names, "stempelwerk"}


# --- the rule for a secure address --------------------------------------------------------------------------------


@pytest.mark.parametrize(
	("address", "secure"),
	[
		("https://kimai.example.com", True),
		("HTTPS://kimai.example.com/kimai", True),
		("http://localhost", True),
		("http://localhost:8001", True),
		("http://LOCALHOST:8001/kimai", True),
		("http://127.0.0.1:8001", True),
		("http://kimai.example.com", False),
		("http://192.0.2.10:8001", False),
		# A name that merely starts with "localhost" is another machine.
		("http://localhost.example.com", False),
		("ftp://kimai.example.com", False),
		("kimai.example.com", False),
		("", False),
	],
)
def test_only_https_or_plain_http_on_this_machine_counts_as_secure(address, secure):
	# The one rule the transport and the settings both apply, so the form refuses what a request would refuse.
	assert client.is_secure_address(address) is secure


# --- which call a 403 refused -------------------------------------------------------------------------------------


def test_the_calls_are_stable():
	assert {call.value for call in Call} == {
		"version",
		"user",
		"list",
		"entry",
		"export",
		"unexport",
		"customers",
		"create_customer",
		"update_customer",
		"activities",
		"create_activity",
		"update_activity",
		"projects",
		"create_project",
		"update_project",
	}


def test_every_call_has_a_sentence_that_names_the_kimai_permission_it_needs():
	assert set(PERMISSION_MESSAGES) == set(Call)
	assert "api_access" in PERMISSION_MESSAGES[Call.VERSION]
	assert PERMISSION_MESSAGES[Call.USER] == PERMISSION_MESSAGES[Call.VERSION]
	assert "view_other_timesheet" in PERMISSION_MESSAGES[Call.LIST]
	assert "view_own_timesheet" in PERMISSION_MESSAGES[Call.ENTRY]
	assert "view_other_timesheet" in PERMISSION_MESSAGES[Call.ENTRY]
	assert "edit_export_own_timesheet" in PERMISSION_MESSAGES[Call.EXPORT]
	assert "edit_export_other_timesheet" in PERMISSION_MESSAGES[Call.EXPORT]
	assert "edit_exported_timesheet" in PERMISSION_MESSAGES[Call.UNEXPORT]
	# Version and user share the one permission api_access; every other call has a sentence of its own.
	distinct = {PERMISSION_MESSAGES[call] for call in Call if call is not Call.USER}
	assert len(distinct) == len(Call) - 1
	others = {text for code, text in MESSAGES.items() if code is not ErrorCode.PERMISSION_MISSING}
	assert not distinct & others
	assert not any("{" in sentence for sentence in distinct)


def test_a_missing_permission_without_a_call_keeps_the_api_access_sentence():
	error = KimaiError(ErrorCode.PERMISSION_MISSING)
	assert error.call is None
	assert error.message == MESSAGES[ErrorCode.PERMISSION_MISSING] == PERMISSION_MESSAGES[Call.VERSION]


def test_a_403_of_the_version_names_api_access():
	error = failure(json_response({"code": 403, "message": "Forbidden"}, status=403))
	assert error.call is Call.VERSION
	assert error.message == PERMISSION_MESSAGES[Call.VERSION]


def refused_call(change, do) -> KimaiError:
	fake = FakeKimai(token=TOKEN)
	entry = fake.add_entry(user=fake.add_user("robin.other"), exported=True)
	change(fake, entry)
	with pytest.raises(KimaiError) as caught:
		do(fake.client(), entry)
	assert caught.value.code is ErrorCode.PERMISSION_MISSING
	assert caught.value.status == 403
	return caught.value


def unmarked_without(permission: str):
	def change(fake: FakeKimai, entry: int) -> None:
		fake.update_entry(entry, exported=False)
		fake.revoke(permission)

	return change


@pytest.mark.parametrize(
	("change", "do", "call"),
	[
		(lambda fake, entry: fake.revoke("api_access"), lambda kimai, entry: kimai.version(), Call.VERSION),
		(lambda fake, entry: fake.revoke("api_access"), lambda kimai, entry: kimai.me(), Call.USER),
		(
			lambda fake, entry: (fake.revoke("view_own_timesheet"), fake.revoke("view_other_timesheet")),
			lambda kimai, entry: next(kimai.timesheet_pages()),
			Call.LIST,
		),
		(
			lambda fake, entry: fake.revoke("view_other_timesheet"),
			lambda kimai, entry: kimai.is_exported(entry),
			Call.ENTRY,
		),
		(
			unmarked_without("edit_export_other_timesheet"),
			lambda kimai, entry: kimai.set_exported(entry, True),
			Call.EXPORT,
		),
		(
			lambda fake, entry: fake.revoke("edit_exported_timesheet"),
			lambda kimai, entry: kimai.set_exported(entry, False),
			Call.UNEXPORT,
		),
	],
)
def test_a_403_names_the_permission_of_the_call_kimai_refused(change, do, call):
	error = refused_call(change, do)
	assert error.call is call
	assert error.message == PERMISSION_MESSAGES[call]
	assert str(error) == error.message
	for text in (str(error), repr(error), error.message, error.detail):
		assert TOKEN not in text


# --- whether the token may read every user's entries --------------------------------------------------------------


def access_of(fake: FakeKimai) -> Access:
	answer = fake.client().access()
	# The check only reads: nothing in Kimai is toggled or changed to find out.
	assert {request.method for request in fake.requests} == {"GET"}
	assert TOKEN not in repr(answer)
	return answer


def kimai_with(*, own: int = 0, other: int = 0, revoke: tuple[str, ...] = (), grant: tuple[str, ...] = ()):
	fake = FakeKimai(token=TOKEN)
	colleague = fake.add_user("robin.other", alias="Robin Other")
	for _ in range(own):
		fake.add_entry(user=fake.api_user)
	for _ in range(other):
		fake.add_entry(user=colleague)
	for permission in revoke:
		fake.revoke(permission)
	for permission in grant:
		fake.grant(permission)
	return fake, colleague


def test_an_entry_of_another_user_in_the_list_of_all_proves_the_permission():
	fake, _ = kimai_with(own=2, other=1)
	assert access_of(fake) == Access(all_entries=Answer.YES)
	assert [request.path for request in fake.requests] == ["/api/users/me", "/api/timesheets"]
	assert fake.requests[1].params["user"] == "all"


def test_own_entries_for_another_named_user_prove_the_permission_is_missing():
	# Without view_other_timesheet Kimai ignores the user parameter and lists the API user's own entries
	# (TimesheetController.php:141-166), so asking for a colleague and getting one's own entries says "no".
	fake, colleague = kimai_with(own=2, revoke=("view_other_timesheet",), grant=("view_user",))
	assert access_of(fake) == Access(all_entries=Answer.NO)
	assert [request.path for request in fake.requests] == [
		"/api/users/me",
		"/api/timesheets",
		"/api/users",
		"/api/timesheets",
	]
	assert fake.requests[3].params["user"] == str(colleague)


def test_no_entries_for_another_named_user_prove_the_permission_when_own_entries_exist():
	# With view_other_timesheet a named user filters to that user alone; a colleague without entries answers empty,
	# where the missing permission would have answered with the own entries the list of all just showed.
	fake, _ = kimai_with(own=2, grant=("view_user",))
	assert access_of(fake) == Access(all_entries=Answer.YES)


def test_a_colleague_kimai_refuses_to_show_still_proves_the_permission():
	# The access_user check runs only inside the view_other_timesheet branch (TimesheetController.php:153-156).
	fake, colleague = kimai_with(own=1, grant=("view_user",))
	fake.deny_access_to(colleague)
	assert access_of(fake) == Access(all_entries=Answer.YES)


def test_a_role_that_may_not_list_any_entry_cannot_read_all():
	fake, _ = kimai_with(other=1, revoke=("view_own_timesheet", "view_other_timesheet"))
	assert access_of(fake) == Access(all_entries=Answer.NO)


@pytest.mark.parametrize(
	"setup",
	[
		# Nothing recorded at all: there is nothing to compare.
		lambda: kimai_with(grant=("view_user",))[0],
		# Only own entries, and the users are not listed to this token (view_user, UserController.php:83).
		lambda: kimai_with(own=2, revoke=("view_other_timesheet",))[0],
	],
)
def test_without_anything_to_compare_it_cannot_be_told(setup):
	assert access_of(setup()) == Access(all_entries=Answer.UNKNOWN)


def test_a_kimai_whose_only_listed_user_is_the_token_user_cannot_be_told():
	fake = FakeKimai(token=TOKEN, permissions=DEFAULT_PERMISSIONS | {"view_user"})
	fake.add_entry(user=fake.api_user)
	assert access_of(fake) == Access(all_entries=Answer.UNKNOWN)


def test_the_export_mark_cannot_be_told_without_changing_an_entry():
	fake, _ = kimai_with(own=1, other=1)
	assert access_of(fake).export_mark is Answer.UNKNOWN


def test_the_answers_are_stable_strings():
	assert {answer.value for answer in Answer} == {"yes", "no", "unknown"}


def test_me_is_the_id_of_the_token_user():
	fake = FakeKimai(token=TOKEN)
	assert fake.client().me() == fake.api_user


@pytest.mark.parametrize(
	("path", "body"),
	[
		("users/me", {"username": "no-id"}),
		("users/me", {"id": "1"}),
		("users/me", [1]),
		("timesheets", {"id": 1}),
		("timesheets", [{"id": 1000, "user": {"id": 1}}]),
		("users", {"id": 2}),
		("users", [{"id": "2"}]),
	],
)
def test_an_answer_of_the_check_that_is_not_kimai_is_named_as_such(path, body):
	fake, _ = kimai_with(own=1, revoke=("view_other_timesheet",), grant=("view_user",))
	original = fake.transport()

	def transport(request: Request) -> Response:
		answer = original(request)
		if request.url.split("?")[0].endswith(f"/api/{path}"):
			return json_response(body)
		return answer

	with pytest.raises(KimaiError) as caught:
		KimaiClient(BASE_URL, TOKEN, transport=transport).access()
	assert caught.value.code is ErrorCode.NOT_KIMAI


@pytest.mark.parametrize("answer", leaky_answers())
def test_the_token_never_appears_in_an_error_of_the_check(answer):
	kimai, _ = make_client(answer)
	with pytest.raises(KimaiError) as caught:
		kimai.access()
	error = caught.value
	for text in (str(error), repr(error), error.message, error.detail):
		assert TOKEN not in text
	assert error.__cause__ is None
