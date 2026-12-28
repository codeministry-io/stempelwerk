"""The text a person reads when talking to Kimai went wrong: one for every `ErrorCode`, plus the detail of the error
where it helps them act.

No Frappe import, so the check that every code has a text runs without a bench and a new code cannot be forgotten.
The translation function is handed in instead: the Frappe layer passes `frappe._` (stempelwerk/kimai/site.py), the
tests an identity. Each text is still written out in its own `_()` call, so the translation guard of the tests and
Frappe's own extraction both see it. The wording is the one `client.MESSAGES` documents; a test keeps the two alike.
"""

import html
from collections.abc import Callable

from stempelwerk.kimai.client import Access, Answer, Call, ErrorCode, KimaiError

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
		case ErrorCode.RECORD_REFUSED:
			return _(
				"Kimai refused the record, because a value of it does not fit the rules of Kimai. Change the record "
				"in ERPNext; it is sent again once it has changed."
			)
	raise LookupError(f"no text for the Kimai error code {code!r}")


def permission_text(call: Call, _: Translate) -> str:
	"""The translated text of a 403 for `call`, naming the Kimai permission that call needs
	(client.PERMISSION_MESSAGES cites where Kimai checks each); LookupError for a value that is no call."""
	match call:
		case Call.VERSION | Call.USER:
			return _(
				"Kimai accepted the API token, but its user may not use the API. "
				"Give the role of this user the permission api_access in Kimai."
			)
		case Call.LIST:
			return _(
				"Kimai accepted the API token, but its user may not list time entries. "
				"Give the role of this user the permissions view_own_timesheet and view_other_timesheet in Kimai."
			)
		case Call.ENTRY:
			return _(
				"Kimai refused to show a time entry to the user of the API token. Give the role of this user the "
				"permissions view_own_timesheet and view_other_timesheet in Kimai, and access to the teams of the "
				"people whose entries are billed."
			)
		case Call.EXPORT:
			return _(
				"Kimai refused to set the export mark of a time entry. Give the role of the user of the API token "
				"the permissions edit_export_own_timesheet and edit_export_other_timesheet in Kimai."
			)
		case Call.UNEXPORT:
			return _(
				"Kimai refused to take back the export mark of a time entry, as an exported entry is locked. Give "
				"the role of the user of the API token the permission edit_exported_timesheet in Kimai."
			)
		case Call.CUSTOMERS:
			return _(
				"Kimai accepted the API token, but its user may not list the customers. "
				"Give the role of this user the permission api_access in Kimai."
			)
		case Call.CREATE_CUSTOMER:
			return _(
				"Kimai refused to create a customer. Give the role of the user of the API token the permission "
				"create_customer in Kimai."
			)
		case Call.UPDATE_CUSTOMER:
			return _(
				"Kimai refused to change a customer. Give the role of the user of the API token the permission "
				"edit_customer in Kimai."
			)
		case Call.ACTIVITIES:
			return _(
				"Kimai accepted the API token, but its user may not list the activities. "
				"Give the role of this user the permission api_access in Kimai."
			)
		case Call.CREATE_ACTIVITY:
			return _(
				"Kimai refused to create an activity. Give the role of the user of the API token the permission "
				"create_activity in Kimai."
			)
		case Call.UPDATE_ACTIVITY:
			return _(
				"Kimai refused to change an activity. Give the role of the user of the API token the permission "
				"edit_activity in Kimai."
			)
		case Call.PROJECTS:
			return _(
				"Kimai accepted the API token, but its user may not list the projects. "
				"Give the role of this user the permission api_access in Kimai."
			)
		case Call.CREATE_PROJECT:
			return _(
				"Kimai refused to create a project. Give the role of the user of the API token the permission "
				"create_project in Kimai."
			)
		case Call.UPDATE_PROJECT:
			return _(
				"Kimai refused to change a project. Give the role of the user of the API token the permission "
				"edit_project in Kimai."
			)
	raise LookupError(f"no text for the Kimai call {call!r}")


def all_entries_text(answer: Answer, _: Translate) -> str:
	"""What "Check Connection" says about reading every user's entries (client.KimaiClient.access)."""
	match answer:
		case Answer.YES:
			return _("The API token may read the time entries of all users (view_other_timesheet).")
		case Answer.NO:
			return _(
				"The API token sees only the time entries of its own user, so the work of everyone else would "
				"never be fetched and billed. Give the role of this user the permission view_other_timesheet in "
				"Kimai."
			)
		case Answer.UNKNOWN:
			return _(
				"Whether the API token may read the time entries of all users cannot be told: Kimai shows no "
				"entry of another user to this token. Make sure the role of its user has the permission "
				"view_other_timesheet in Kimai."
			)
	raise LookupError(f"no text for the answer {answer!r}")


def own_entries_text(_: Translate) -> str:
	"""The warning of a fetch whose entries all belong to the API token's own Kimai user (fetch_rules.sole_user). It
	is a detail of the fetch log, a Data field of 140 characters (fetch_result.MAX_DETAIL_TEXT)."""
	return _(
		"All entries read belong to the API token's own Kimai user. If others record time, its role lacks "
		"view_other_timesheet."
	)


def undistributed_text(kimai_id: int, name: str, entries: int, _: Translate) -> str:
	"""What the fetch log says about a customer of a shared Kimai that no connection names. The name stands last: the
	log keeps 140 characters (fetch_result.MAX_DETAIL_TEXT), and the id is what finds the customer."""
	return _("Kimai customer {0} is in no connection, {1} entries wait: {2}").format(kimai_id, entries, name)


def migration_pending_text(_: Translate) -> str:
	return _(
		"The Timesheets and mappings of version 0.3.0 belong to no Kimai connection yet, so nothing is exchanged with Kimai. The Error Log of the update says how to finish the migration."
	)


def export_mark_text(_: Translate) -> str:
	"""What "Check Connection" says about the export mark: Kimai 2.74.0 cannot be asked without toggling it."""
	return _(
		"Whether the API token may set the export mark cannot be told without changing a time entry, so it is not "
		"tried. Make sure the role of its user has the permissions edit_export_own_timesheet, "
		"edit_export_other_timesheet and edit_exported_timesheet in Kimai."
	)


def release_title(_: Translate) -> str:
	"""The title of the message that refuses to delete a Timesheet."""
	return _("Timesheet not deleted")


def release_refused_text(reason: str, _: Translate) -> str:
	"""Why a Timesheet was not deleted: the export mark of its entry could not be taken back in Kimai. `reason` is
	a translated, secret-free sentence already, the text of the Kimai error or one of the two below."""
	refused = _(
		"The Timesheet was not deleted, because the export mark of its time entry could not be taken back in Kimai. "
		"Without the Timesheet, the marked entry would never be fetched again."
	)
	return f"{refused} {reason}"


def release_busy_text(_: Translate) -> str:
	"""The reason when a fetch is setting the mark of the very entry at that moment."""
	return _("A fetch is working on the export mark of this time entry right now. Try again in a moment.")


def release_lock_text(_: Translate) -> str:
	"""The reason when the cache that keeps a fetch and a delete apart did not answer."""
	return _(
		"The cache of the site did not answer, so a fetch that sets the export mark of this time entry at the same "
		"moment cannot be ruled out. Try again later."
	)


def release_mark_off_text(_: Translate) -> str:
	"""The reason when the mark is switched off in the settings while the release on delete is switched on: the app
	then changes no time entry in Kimai, so the mark stays, and the Timesheet with it. Both ways out are named by
	the labels of the settings."""
	return _(
		"Marking entries as exported is switched off in the Kimai connection, so Stempelwerk changes no time "
		'entry in Kimai. Switch "Mark entries as exported after import" on to take the mark back, or switch '
		'"Release the mark when a Timesheet is deleted" off to delete the Timesheet and leave its entry marked.'
	)


def access_lines(access: Access, _: Translate) -> list[str]:
	"""The sentences of "Check Connection" about the permissions of the API token, one per permission."""
	return [all_entries_text(access.all_entries, _), export_mark_text(_)]


def describe(error: KimaiError, _: Translate) -> str:
	"""The text for `error` as the desk shows it, which is HTML, with the detail that helps a person act on it.

	The client masks the token in every detail, so what is added here is secret-free; the redirect target comes from
	the answering server all the same, so it is escaped before it reaches the page. A refused call is described
	with the permission that call needs, and a refused record with the reasons Kimai gave."""
	if error.code is ErrorCode.PERMISSION_MISSING and error.call is not None:
		return permission_text(error.call, _)
	message = text(error.code, _)
	if error.code is ErrorCode.REDIRECTED and error.detail:
		target = _("Kimai redirected to this address: {0}").format(html.escape(error.detail))
		return f"{message} {target}"
	if error.code is ErrorCode.RECORD_REFUSED and error.detail:
		# The reasons are texts of Kimai, so they are escaped like the target of a redirect.
		reason = _("Kimai gave this reason: {0}").format(html.escape(error.detail))
		return f"{message} {reason}"
	if error.code in _STATUS_HELPS and error.status is not None:
		status = _("Kimai answered with HTTP status {0}.").format(error.status)
		return f"{message} {status}"
	return message
