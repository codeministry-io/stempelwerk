"""The text a person reads when talking to Kimai went wrong: one for every `ErrorCode`, plus the detail of the error
where it helps them act.

No Frappe import, so the check that every code has a text runs without a bench and a new code cannot be forgotten.
The translation function is handed in instead: the Frappe layer passes `frappe._` (stempelwerk/kimai/site.py), the
tests an identity. Each text is still written out in its own `_()` call, so the translation guard of the tests and
Frappe's own extraction both see it. The wording is the one `client.MESSAGES` documents; a test keeps the two alike.
"""

import html
from collections.abc import Callable

from stempelwerk.kimai.client import ErrorCode, KimaiError

type Translate = Callable[[str], str]

# The errors whose HTTP status tells an administrator of Kimai where to look; for the others the status is implied by
# the text already.
_STATUS_HELPS = frozenset({ErrorCode.SERVER_ERROR, ErrorCode.UNEXPECTED_STATUS})


def text(code: ErrorCode, _: Translate) -> str:
	"""The translated text for `code`; LookupError for a value that is no error code."""
	match code:
		case ErrorCode.INVALID_ADDRESS:
			return _(
				"The Kimai address is not a complete web address. Enter it the way you open Kimai in the browser, "
				"for example https://kimai.example.com."
			)
		case ErrorCode.INVALID_TOKEN:
			return _(
				"The API token is empty or contains spaces or line breaks. Copy it again from your Kimai user profile."
			)
		case ErrorCode.INSECURE_ADDRESS:
			return _(
				"The Kimai address must start with https://. Plain http:// is accepted only for a Kimai on this machine."
			)
		case ErrorCode.UNREACHABLE:
			return _(
				"Kimai could not be reached at this address. Check the address and that the server is running."
			)
		case ErrorCode.TIMEOUT:
			return _("Kimai did not answer in time. Try again later.")
		case ErrorCode.TLS:
			return _(
				"The secure connection to Kimai failed. Check that the certificate of the server is valid for this "
				"address."
			)
		case ErrorCode.REDIRECTED:
			return _(
				"The Kimai address redirects to another address. Enter the address Kimai itself answers at."
			)
		case ErrorCode.TOKEN_REFUSED:
			return _(
				"Kimai refused the API token. Check that it was copied completely and has not expired or been deleted."
			)
		case ErrorCode.PERMISSION_MISSING:
			return _(
				"Kimai accepted the API token, but its user may not use the API. "
				"Give the role of this user the permission api_access in Kimai."
			)
		case ErrorCode.NOT_FOUND:
			return _(
				"No Kimai API was found at this address. Enter the address you open Kimai with in the browser."
			)
		case ErrorCode.SERVER_ERROR:
			return _("Kimai answered with a server error. Try again later or check the logs of Kimai.")
		case ErrorCode.UNEXPECTED_STATUS:
			return _("Kimai answered in an unexpected way. Check the address and try again.")
		case ErrorCode.NOT_KIMAI:
			return _("The address answered, but not like Kimai. Check that the address points to Kimai.")
		case ErrorCode.PAGING_INCONSISTENT:
			return _(
				"Kimai listed the time entries in pages that do not add up, possibly because entries changed during "
				"the fetch. Nothing is lost: fetch again."
			)
		case ErrorCode.TOO_MANY_PAGES:
			return _(
				"Kimai has more matching time entries than one fetch reads. Fetch a shorter period at a time."
			)
		case ErrorCode.ENTRY_GONE:
			return _("The time entry no longer exists in Kimai; it was deleted there after it was fetched.")
		case ErrorCode.EXPORT_CONFLICT:
			return _(
				"The export mark of the time entry was changed in Kimai at the same moment, so it did not end up as "
				"wanted. Check the entry in Kimai before trying again."
			)
	raise LookupError(f"no text for the Kimai error code {code!r}")


def describe(error: KimaiError, _: Translate) -> str:
	"""The text for `error` as the desk shows it, which is HTML, with the detail that helps a person act on it.

	The client masks the token in every detail, so what is added here is secret-free; the redirect target comes from
	the answering server all the same, so it is escaped before it reaches the page."""
	message = text(error.code, _)
	if error.code is ErrorCode.REDIRECTED and error.detail:
		target = _("Kimai redirected to this address: {0}").format(html.escape(error.detail))
		return f"{message} {target}"
	if error.code in _STATUS_HELPS and error.status is not None:
		status = _("Kimai answered with HTTP status {0}.").format(error.status)
		return f"{message} {status}"
	return message
