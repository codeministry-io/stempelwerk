"""The HTTP client for the Kimai REST API, built against Kimai 2.74.0.

No Frappe import and nothing beyond the standard library, so it is tested completely without a bench. The network
sits behind a transport, a callable from `Request` to `Response`; tests hand in a fake one and never open a socket.

Everything that can go wrong ends as one `KimaiError` with a stable `code` and an English `message` meant for a
person. The messages are source texts only: the Frappe layer maps each code to its translated text.

The API token never leaves this module except in the Authorization header: it is masked in every `repr`, never
part of a message, and cut out of every detail meant for a log.
"""

import http.client
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from stempelwerk import __version__

# Long enough for a slow Kimai behind a proxy, short enough that a form waiting on the connection check does not
# appear to hang.
DEFAULT_TIMEOUT = 15.0

# Plain http is fine only where the token never crosses a network: a Kimai on the same machine for development and
# for the tests with a bench.
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1"})

MASK = "***"


class ErrorCode(StrEnum):
	"""What went wrong, as a stable string other modules and the translations key on."""

	# The two names with "token" in them are codes, not secrets; bandit only sees the word.
	INVALID_ADDRESS = "invalid_address"
	INVALID_TOKEN = "invalid_token"  # noqa: S105
	INSECURE_ADDRESS = "insecure_address"
	UNREACHABLE = "unreachable"
	TIMEOUT = "timeout"
	TLS = "tls"
	REDIRECTED = "redirected"
	TOKEN_REFUSED = "token_refused"  # noqa: S105
	PERMISSION_MISSING = "permission_missing"
	NOT_FOUND = "not_found"
	SERVER_ERROR = "server_error"
	UNEXPECTED_STATUS = "unexpected_status"
	NOT_KIMAI = "not_kimai"


MESSAGES: Mapping[ErrorCode, str] = {
	ErrorCode.INVALID_ADDRESS: (
		"The Kimai address is not a complete web address. Enter it the way you open Kimai in the browser, "
		"for example https://kimai.example.com."
	),
	ErrorCode.INVALID_TOKEN: (
		"The API token is empty or contains spaces or line breaks. Copy it again from your Kimai user profile."
	),
	ErrorCode.INSECURE_ADDRESS: (
		"The Kimai address must start with https://. Plain http:// is accepted only for a Kimai on this machine."
	),
	ErrorCode.UNREACHABLE: (
		"Kimai could not be reached at this address. Check the address and that the server is running."
	),
	ErrorCode.TIMEOUT: "Kimai did not answer in time. Try again later.",
	ErrorCode.TLS: (
		"The secure connection to Kimai failed. Check that the certificate of the server is valid for this address."
	),
	ErrorCode.REDIRECTED: (
		"The Kimai address redirects to another address. Enter the address Kimai itself answers at."
	),
	ErrorCode.TOKEN_REFUSED: (
		"Kimai refused the API token. Check that it was copied completely and has not expired or been deleted."
	),
	ErrorCode.PERMISSION_MISSING: (
		"Kimai accepted the API token, but its user may not use the API. "
		"Give the role of this user the permission api_access in Kimai."
	),
	ErrorCode.NOT_FOUND: (
		"No Kimai API was found at this address. Enter the address you open Kimai with in the browser."
	),
	ErrorCode.SERVER_ERROR: "Kimai answered with a server error. Try again later or check the logs of Kimai.",
	ErrorCode.UNEXPECTED_STATUS: "Kimai answered in an unexpected way. Check the address and try again.",
	ErrorCode.NOT_KIMAI: "The address answered, but not like Kimai. Check that the address points to Kimai.",
}


class KimaiError(Exception):
	"""Everything that can go wrong talking to Kimai.

	`code` is for programs, `message` for people, `status` is the HTTP status when Kimai answered at all, and
	`detail` is a secret-free reason for the log.
	"""

	def __init__(self, code: ErrorCode, *, status: int | None = None, detail: str = ""):
		self.code = code
		self.message = MESSAGES[code]
		self.status = status
		self.detail = detail
		super().__init__(self.message)

	def __repr__(self) -> str:
		return f"KimaiError(code={self.code.value!r}, status={self.status!r})"


class TransportError(Exception):
	"""A request that got no HTTP answer at all; raised by a transport, turned into a `KimaiError` by the client."""

	def __init__(self, code: ErrorCode, detail: str = ""):
		self.code = code
		self.detail = detail
		super().__init__(f"{code.value}: {detail}")


@dataclass(frozen=True)
class Request:
	"""One HTTP request as the transport sees it. The headers carry the token, so they stay out of `repr`."""

	method: str
	url: str
	headers: Mapping[str, str] = field(repr=False)
	body: bytes | None = None


@dataclass(frozen=True)
class Response:
	"""One HTTP answer, whatever its status. Header names are lower case."""

	status: int
	headers: Mapping[str, str]
	body: bytes


type Transport = Callable[[Request], Response]


@dataclass(frozen=True)
class KimaiVersion:
	"""What `GET /api/version` reports (src/API/Model/Version.php)."""

	version: str
	version_id: int
	copyright: str


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
	"""Declines every redirect, so urllib hands the 3xx back instead of resending the token somewhere else."""

	def redirect_request(self, req, fp, code, msg, headers, newurl):
		return None


class UrllibTransport:
	"""The transport for real use: urllib, a timeout, https only, no redirects followed."""

	def __init__(self, timeout: float = DEFAULT_TIMEOUT, opener: urllib.request.OpenerDirector | None = None):
		self.timeout = timeout
		self.opener = opener or urllib.request.build_opener(NoRedirectHandler())

	def __call__(self, request: Request) -> Response:
		parts = urllib.parse.urlsplit(request.url)
		if not (parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in LOCAL_HOSTS)):
			raise TransportError(ErrorCode.INSECURE_ADDRESS, f"refused {parts.scheme}:// to {parts.hostname}")
		# S310 warns about file: and custom schemes; the check right above lets only https and local http through.
		outgoing = urllib.request.Request(  # noqa: S310
			request.url, data=request.body, headers=dict(request.headers), method=request.method
		)
		try:
			try:
				with self.opener.open(outgoing, timeout=self.timeout) as answer:
					return Response(answer.status, _lower_headers(answer.headers), answer.read())
			except urllib.error.HTTPError as error:
				# urllib raises every status from 300 on; for the client it is an answer like any other.
				body = error.read()
				error.close()
				return Response(error.code, _lower_headers(error.headers), body)
		except urllib.error.URLError as error:
			raise _transport_error(error.reason) from None
		except (OSError, http.client.HTTPException) as error:
			raise _transport_error(error) from None


def _lower_headers(message) -> dict[str, str]:
	return {name.lower(): value for name, value in message.items()}


def _transport_error(reason: object) -> TransportError:
	# ssl.SSLError and TimeoutError are both OSErrors, so they are told apart before the general case.
	if isinstance(reason, TimeoutError):
		return TransportError(ErrorCode.TIMEOUT, str(reason) or "timed out")
	if isinstance(reason, ssl.SSLError):
		return TransportError(ErrorCode.TLS, str(reason))
	return TransportError(ErrorCode.UNREACHABLE, str(reason) or type(reason).__name__)


def normalise_base_url(address: object) -> str:
	"""The address of Kimai without a trailing slash and without a pasted `/api` suffix.

	Raises `KimaiError(INVALID_ADDRESS)` for anything that is not a plain http(s) address: a query or a fragment
	would end up inside every API path, and credentials inside it would end up in every message naming the address.
	"""
	if not isinstance(address, str):
		raise KimaiError(ErrorCode.INVALID_ADDRESS)
	try:
		parts = urllib.parse.urlsplit(address.strip())
		# Read only to validate: urllib raises ValueError for a port that is no number or out of range.
		parts.port  # noqa: B018
	except ValueError:
		raise KimaiError(ErrorCode.INVALID_ADDRESS) from None
	if (
		parts.scheme not in {"http", "https"}
		or not parts.hostname
		or parts.username is not None
		or parts.query
		or parts.fragment
	):
		raise KimaiError(ErrorCode.INVALID_ADDRESS)
	# Only a whole trailing segment named "api" is the pasted API suffix; "/kimai-api" stays as it is.
	path = parts.path.rstrip("/").removesuffix("/api").rstrip("/")
	return f"{parts.scheme}://{parts.netloc}{path}"


def _check_token(token: object) -> str:
	# A space or line break inside the token would split the Authorization header or add headers of its own.
	if not isinstance(token, str) or not token.strip() or any(char.isspace() for char in token.strip()):
		raise KimaiError(ErrorCode.INVALID_TOKEN)
	return token.strip()


class KimaiClient:
	"""The Kimai REST API for one address and one API token.

	Later steps add the paged list of timesheets and the export flag on top of `_send` and `_json`.
	"""

	def __init__(
		self,
		base_url: str,
		token: str,
		*,
		transport: Transport | None = None,
		timeout: float = DEFAULT_TIMEOUT,
	):
		self.base_url = normalise_base_url(base_url)
		self._token = _check_token(token)
		self.transport = transport if transport is not None else UrllibTransport(timeout=timeout)

	def __repr__(self) -> str:
		return f"KimaiClient(base_url={self.base_url!r}, token={MASK!r})"

	def version(self) -> KimaiVersion:
		"""The version of Kimai; the connection check of the settings, as it needs a valid token with API access."""
		response = self._send("GET", "version")
		data = self._json(response)
		if not (
			isinstance(data, dict)
			and isinstance(data.get("version"), str)
			and data["version"].strip()
			and type(data.get("versionId")) is int
			and isinstance(data.get("copyright"), str)
		):
			raise KimaiError(
				ErrorCode.NOT_KIMAI, status=response.status, detail="unexpected shape of /api/version"
			)
		return KimaiVersion(
			version=data["version"], version_id=data["versionId"], copyright=data["copyright"]
		)

	def _send(self, method: str, path: str, body: bytes | None = None) -> Response:
		"""One request to `<base>/api/<path>`; returns a 2xx answer, raises `KimaiError` for everything else."""
		url = f"{self.base_url}/api/{path}"
		request = Request(
			method=method,
			url=url,
			headers={
				"Authorization": f"Bearer {self._token}",
				"Accept": "application/json",
				"User-Agent": f"Stempelwerk/{__version__}",
			},
			body=body,
		)
		try:
			response = self.transport(request)
		except TransportError as error:
			# from None: the original exception stays out of a logged traceback, whatever text it carries.
			raise KimaiError(error.code, detail=self._mask(error.detail)) from None
		status = response.status
		if 200 <= status < 300:
			return response
		raise KimaiError(_status_code(status), status=status, detail=self._mask(_location(url, response)))

	def _json(self, response: Response) -> object:
		try:
			return json.loads(response.body)
		except ValueError:
			# UnicodeDecodeError is a ValueError too.
			raise KimaiError(
				ErrorCode.NOT_KIMAI, status=response.status, detail="answer is not JSON"
			) from None

	def _mask(self, text: str) -> str:
		return text.replace(self._token, MASK)


def _status_code(status: int) -> ErrorCode:
	if 300 <= status < 400:
		return ErrorCode.REDIRECTED
	if status in _STATUS_CODES:
		return _STATUS_CODES[status]
	if 500 <= status < 600:
		return ErrorCode.SERVER_ERROR
	return ErrorCode.UNEXPECTED_STATUS


# Kimai 2.74.0: 401 for a token it does not know (Symfony's AccessTokenAuthenticator), 403 when the role lacks
# api_access (src/Voter/ApiVoter.php), 404 for a path it has no route for (FOS REST exception map).
_STATUS_CODES = {
	401: ErrorCode.TOKEN_REFUSED,
	403: ErrorCode.PERMISSION_MISSING,
	404: ErrorCode.NOT_FOUND,
}


def _location(url: str, response: Response) -> str:
	"""Where a redirect points, so the log names the address that should have been entered instead."""
	location = response.headers.get("location", "")
	return urllib.parse.urljoin(url, location) if location else ""
