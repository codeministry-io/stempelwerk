"""The one place of the Frappe layer that turns the saved Stempelwerk Settings into a `KimaiClient`.

The connection check of the settings form, the fetch and the export all build their client here, so the address and
the token are read the same way everywhere. The token is taken through `get_password` and handed straight to the
client, which keeps it in the Authorization header only: it is never logged, returned or put into a message here.

Frappe is imported inside the functions, so the module can be imported, and its transport hook replaced, without
loading a site first.
"""

from stempelwerk.kimai import messages
from stempelwerk.kimai.client import KimaiClient, KimaiError, Transport

SETTINGS = "Stempelwerk Settings"

# The transport of every client built here; None means the real one, urllib with its timeout. Tests replace it with
# `FakeKimai.transport()`, for instance through `unittest.mock.patch.object(site, "transport", ...)`, so that no test
# opens a socket. It is read on every call, so a replacement applies to the next client built.
transport: Transport | None = None


def client() -> KimaiClient:
	"""A client for the Kimai address and the API token as last saved, whether fetching is switched on or not:
	people check the connection before they switch it on.

	Settings without an address or without a token are refused with a translated `frappe.ValidationError` before
	Kimai is asked. An address or a token the client itself refuses raises its `KimaiError`, which `describe` turns
	into the text for a person."""
	import frappe
	from frappe import _

	settings = frappe.get_single(SETTINGS)
	if not (settings.kimai_url or "").strip():
		frappe.throw(_("Enter and save the Kimai address in the Stempelwerk Settings first."))
	# Without raise_exception, a token that was never saved is None instead of an error that names the field.
	token = settings.get_password("api_token", raise_exception=False)
	if not (token or "").strip():
		frappe.throw(_("Enter and save the API token in the Stempelwerk Settings first."))
	return KimaiClient(settings.kimai_url, token, transport=transport)


def describe(error: KimaiError) -> str:
	"""The translated text of `error` for a person, as HTML for the desk, with the helpful part of its detail."""
	from frappe import _

	return messages.describe(error, _)
