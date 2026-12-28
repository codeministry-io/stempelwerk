"""The rules of the Stempelwerk Settings: which values are required once fetching is switched on, how the Kimai
address is cleaned up, the closed set of fetch intervals, whether a scheduled fetch is due, and which kinds of
master data go to Kimai.

The controller of the DocType calls `check` and turns each `Problem` into a translated message; keeping the
decision here, without a Frappe import, lets it be tested completely without a bench. A problem is a stable code,
not a text, so that every text the user reads is written down once, in the controller, where the translation
guard finds it.
"""

import urllib.parse
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from types import MappingProxyType

from stempelwerk.kimai.client import KimaiError, is_secure_address, normalise_base_url


class FetchInterval(StrEnum):
	"""How often the scheduler fetches from Kimai. The values are what the settings field stores and what the
	scheduler matches, so they never change; they are words because the form shows them translated."""

	EVERY_15_MINUTES = "Every 15 minutes"
	HOURLY = "Hourly"
	EVERY_6_HOURS = "Every 6 hours"
	DAILY = "Daily"


DEFAULT_INTERVAL = FetchInterval.HOURLY

# The one scheduler entry of the app (hooks.py) fires at this step, the shortest interval; each longer interval is
# a whole number of steps.
SCHEDULER_STEP = timedelta(minutes=15)
INTERVAL_LENGTHS: dict[FetchInterval, timedelta] = {
	FetchInterval.EVERY_15_MINUTES: SCHEDULER_STEP,
	FetchInterval.HOURLY: timedelta(hours=1),
	FetchInterval.EVERY_6_HOURS: timedelta(hours=6),
	FetchInterval.DAILY: timedelta(days=1),
}
# How much shorter than its interval the gap to the last start may be. Frappe starts a cron job at the first tick
# of its scheduler after the slot and then waits for a free worker, so a run starts a few minutes late; the next
# slot then looks early by those minutes and, without a tolerance, an hourly fetch would wait for the slot after it
# and drift by a step each time. Half a step absorbs that delay and a clock that runs a few seconds fast, and stays
# below a whole step, so one slot never runs twice and a "Fetch now" shortly before a slot makes that slot skip.
DUE_TOLERANCE = SCHEDULER_STEP / 2


class Problem(StrEnum):
	"""Why settings cannot be saved. Declared in the order of the form, which is the order they are reported in."""

	ADDRESS_MISSING = "address_missing"
	ADDRESS_INVALID = "address_invalid"
	ADDRESS_INSECURE = "address_insecure"
	TOKEN_MISSING = "token_missing"  # noqa: S105 -- a code, not a token
	NEW_ADDRESS_NEEDS_TOKEN = "new_address_needs_token"  # noqa: S105 -- a code, not a token
	STORED_TOKEN_NEEDS_ADDRESS = "stored_token_needs_address"  # noqa: S105 -- a code, not a token
	TOKEN_INVALID = "token_invalid"  # noqa: S105 -- a code, not a token
	INTERVAL_UNKNOWN = "interval_unknown"
	START_DATE_MISSING = "start_date_missing"
	SYNC_MODE_UNKNOWN = "sync_mode_unknown"
	SYNC_NEEDS_CONNECTION = "sync_needs_connection"


@dataclass(frozen=True)
class Checked:
	"""The address to store, and every problem found, in the order of the form; none means the settings are valid."""

	address: str
	problems: tuple[Problem, ...]


# What check gets as the stored address when nothing is being saved: the settings are read as they stand, for
# example before a fetch, and the rule about a kept token and a new server does not apply.
NOT_SAVING = object()


def check(
	*,
	enabled: bool,
	address: str | None,
	token: str | None,
	start_date: object,
	interval: object,
	stored_address: object = NOT_SAVING,
	sync_modes: Iterable[object] = (),
) -> Checked:
	"""Check the settings as the form or the REST API sends them.

	Switched-off settings may stay incomplete, so a bookkeeper can fill them in over several visits, with one limit:
	the token and the address belong together. A token kept from an earlier save is only accepted for the server of
	the address it was saved with, so a token saved before any address needs to be typed again in the save that
	enters the address. The address is cleaned up whenever there is one, so what is stored is always the address the
	client will use; the interval is always checked, because the scheduler reads it whether fetching is on or not.

	`stored_address` is the address saved before this save. Frappe keeps a stored password when the form sends its
	mask back (Document._save_passwords in frappe/model/document.py at v16.61.0, with is_dummy_password at :3425),
	so a new address on another server with the mask would send the stored token to that server at the next request.
	A role that may edit the settings but cannot read the token could carry it off that way, so another origin needs
	a token typed in the same save; an emptied token is fine too, as Frappe then deletes the stored one. When no
	address was stored, the kept token was saved for no server at all (a first setup in two saves, or an address
	emptied in an earlier save): that is its own problem, as there is no "other" server to name.

	`sync_modes` are the values of the three fields of the master data sync (SYNC_SWITCHES). A field without a value
	is a kind switched off and is accepted, as settings saved before the fields existed hold none; any other value
	outside SyncMode is refused. A kind that is not off needs the address and the token, whether fetching is on or
	not: the sync writes to the same Kimai with the same token. With fetching on, the missing address or token is
	named by the problems of the fetch already, and an address that cannot be read by its own.
	"""
	problems: list[Problem] = []

	address = (address or "").strip()
	if address:
		try:
			address = normalise_base_url(address)
		except KimaiError:
			problems.append(Problem.ADDRESS_INVALID)
		else:
			# The rule the client applies before its first request; refusing it here tells the person on save
			# instead of at "Check Connection". A stored address of that kind still opens: a Single is not
			# validated when it is read, only when it is saved, so the form can be opened to correct it.
			if not is_secure_address(address):
				problems.append(Problem.ADDRESS_INSECURE)
	elif enabled:
		problems.append(Problem.ADDRESS_MISSING)

	# A saved token comes back as asterisks, which counts as given: the token itself stays in Frappe's store.
	if enabled and not (token.strip() if isinstance(token, str) else token):
		problems.append(Problem.TOKEN_MISSING)
	# The stored token belongs to the server it was saved for. An empty stored address is no server, so a kept
	# token never follows to an address named after the address was emptied in an earlier save, nor to the first
	# address entered after the token was saved alone.
	if (
		stored_address is not NOT_SAVING
		and address
		and Problem.ADDRESS_INVALID not in problems
		and is_kept_token(token)
		and not same_origin(stored_address, address)
	):
		problems.append(
			Problem.STORED_TOKEN_NEEDS_ADDRESS
			if _is_empty(stored_address)
			else Problem.NEW_ADDRESS_NEEDS_TOKEN
		)
	# A typed token is made of plain characters only. Anything else is refused here, before Frappe cleans the
	# value: it strips markup from a text before it stores it (Document._sanitize_content, then _save_passwords,
	# frappe/model/document.py:1066-1077 at v16.61.0), so asterisks followed by a tag would reach its store as
	# asterisks alone, keep the stored token, and carry it to whatever address came with them. The rule guards a
	# save only, like the rule about a kept token: read before a fetch, the token is the decrypted one Frappe
	# stored, which no cleaning touches any more, and refusing it for a character would stop every fetch while
	# "Check Connection" still uses it. What is sent is guarded by the client (_check_token).
	if (
		stored_address is not NOT_SAVING
		and isinstance(token, str)
		and token.strip()
		and not is_kept_token(token)
		and not is_plain_token(token)
	):
		problems.append(Problem.TOKEN_INVALID)
	# A tuple, not a set: a REST request may send a list, which cannot be hashed but must still be refused.
	if interval not in tuple(FetchInterval):
		problems.append(Problem.INTERVAL_UNKNOWN)
	if enabled and not start_date:
		problems.append(Problem.START_DATE_MISSING)

	sync_modes = tuple(sync_modes)
	if any(not _is_empty(mode) and not _is_sync_mode(mode) for mode in sync_modes):
		problems.append(Problem.SYNC_MODE_UNKNOWN)
	if (
		not enabled
		and any(sync_mode(mode) is not SyncMode.OFF for mode in sync_modes)
		and (not address or _is_empty(token))
	):
		problems.append(Problem.SYNC_NEEDS_CONNECTION)

	return Checked(address=address, problems=tuple(problems))


# The port a browser and the client use when an address names none; an explicit default port is the same origin.
DEFAULT_PORTS = {"http": 80, "https": 443}


def _is_empty(stored_address: object) -> bool:
	"""Whether no address was stored: none, or only blanks, which name no server either."""
	return not (stored_address.strip() if isinstance(stored_address, str) else stored_address)


# The characters a typed API token may hold. Kimai 2.74.0 creates every API token itself, as the first 25
# characters of bin2hex(random_bytes(100)), so 25 lowercase hexadecimal digits (src/Controller/ProfileController.php:
# 190); its form lets the user choose only the token's name and expiry, never the token (src/Form/AccessTokenForm.php:
# 25 and :28), and the column holds 2 to 100 characters (src/Entity/AccessToken.php:33-36). The legacy API password,
# which a user may choose and which is deprecated since 2.55 (src/Entity/User.php:140-151), is not a Bearer token and
# the client never sends one. The list is wider
# than hexadecimal on purpose, letters of both cases and the signs of the usual encodings, so a token of another
# form still passes, and it holds nothing that Frappe's cleaning could remove or the mask could be made of: no
# space, no asterisk, no markup, no quote, no ampersand.
TOKEN_CHARACTERS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~+/=")


def is_plain_token(token: str) -> bool:
	"""Whether a typed token holds only the characters a token is made of, apart from spaces around it."""
	return set(token.strip()) <= TOKEN_CHARACTERS


def is_kept_token(token: object) -> bool:
	"""Whether the form sent the stored token's mask back: Frappe then keeps the stored token
	(Document.is_dummy_password, frappe/model/document.py:3425 at v16.61.0, a value made of asterisks only)."""
	# Anything that is not a text is not a typed token: Frappe's check also holds for other values that yield
	# only asterisks, so they count as kept here (fail closed).
	if not isinstance(token, str):
		return token is not None
	return bool(token) and set(token) == {"*"}


def same_origin(stored: str | None, new: str | None) -> bool:
	"""Whether two addresses reach the same server: the same scheme, host and port, ignoring case, a default port
	written out, a trailing slash and the path. An address that cannot be read is never the same origin, so the
	stored token is kept only when it surely goes where it went before."""
	first = _origin(stored)
	return first is not None and first == _origin(new)


def _origin(address: str | None) -> tuple[str, str, int] | None:
	parts = urllib.parse.urlsplit((address or "").strip())
	scheme = parts.scheme.lower()
	if scheme not in DEFAULT_PORTS or not parts.hostname:
		return None
	try:
		port = parts.port
	except ValueError:
		return None
	# urlsplit gives the host in lower case already.
	return scheme, parts.hostname, port or DEFAULT_PORTS[scheme]


def is_due(interval: object, last_started: datetime | None, now: datetime) -> bool:
	"""Whether the scheduler should fetch now, given the stored interval, the start of the last run of any kind
	(scheduled or "Fetch now") and the current time, both read on the same clock.

	The first run is always due. A last start more than DUE_TOLERANCE in the future can only come from a clock that
	was wrong; it is not trusted, or a clock set a year ahead once would stop every fetch for a year. A stored
	interval outside FetchInterval is due as well: the run then refuses the settings and writes that refusal to the
	fetch log, where a person sees it, instead of fetching stopping without a trace."""
	if last_started is None:
		return True
	elapsed = now - last_started
	if elapsed < -DUE_TOLERANCE:
		return True
	# A tuple, not the dict: a value written past the form may be a list, which cannot be hashed.
	if interval not in tuple(FetchInterval):
		return True
	return elapsed >= INTERVAL_LENGTHS[FetchInterval(interval)] - DUE_TOLERANCE


# The switches of the section "Actions in Kimai": what the app does in Kimai itself, each for the administrator to
# switch on and off. The names are those of the fields of the settings.
MARK_AFTER_IMPORT = "mark_after_import"
RELEASE_ON_DELETE = "release_on_delete"
SWITCHES = (MARK_AFTER_IMPORT, RELEASE_ON_DELETE)


def switch_on(stored: object) -> bool:
	"""Whether a switch is on, given its stored value, or None when the settings hold none.

	The switches ship ticked, and a switch is off only once someone saved it unticked. Settings saved before a
	switch existed hold no value of it, and settings never saved hold none at all: Frappe answers 0 for a Check
	without a stored value (Database.get_single_value, frappe/database/database.py:931-942 at v16.61.0), which would
	switch off what nobody switched off, so the app reads the stored value itself and asks here."""
	return stored is None or str(stored).strip() not in {"0", "False"}


class SyncMode(StrEnum):
	"""Which records of one kind of master data go to Kimai. The values are what the settings field stores, so they
	never change; they are words because the form shows them translated."""

	OFF = "Off"
	RELEASED_ONLY = "Released only"
	ALL = "All"


# The fields of the section "Master data sync", by the DocType of ERPNext whose records each one decides about.
SYNC_CUSTOMERS = "sync_customers"
SYNC_PROJECTS = "sync_projects"
SYNC_ACTIVITY_TYPES = "sync_activity_types"
SYNC_SWITCHES: Mapping[str, str] = MappingProxyType(
	{"Customer": SYNC_CUSTOMERS, "Project": SYNC_PROJECTS, "Activity Type": SYNC_ACTIVITY_TYPES}
)


# The switches of the actions of the master data sync, in the same section: whether it creates records in Kimai,
# changes the name of a record and the customer of a project there, and hides and shows records there. The names
# are those of the fields of the settings. Each ships ticked and is read like a switch of the section "Actions in
# Kimai" (switch_on): the kinds ship switched off, so switching a kind on is all it takes to sync it in full, and
# an action is off only once someone saved it unticked.
SYNC_CREATE = "sync_create"
SYNC_UPDATE = "sync_update"
SYNC_HIDE = "sync_hide"
SYNC_ACTIONS = (SYNC_CREATE, SYNC_UPDATE, SYNC_HIDE)


def _is_sync_mode(stored: object) -> bool:
	# A tuple, not the enum's own lookup: a value written past the form may be a list, which cannot be hashed, and
	# True and 1 are no words of the set.
	return isinstance(stored, str) and stored in tuple(SyncMode)


def kind_on(stored: object) -> bool:
	"""Whether the released records of a kind go to Kimai, given the stored value of its field in a connection. The
	sync ships switched off, so anything but a tick, as a Check stores it, reads as off."""
	return type(stored) in (int, bool) and stored == 1


def is_released(*, release: object, company: str, record_company: str | None) -> bool:
	"""Whether a record may go to the Kimai of a company: a release names exactly this record and this company.
	Nothing is derived, neither from a release for another company nor from one of another record, the customer of a
	released project among them. A record that belongs to a company, as a project does, goes to no other one."""
	return bool(release) and record_company in (None, "", company)


def sync_mode(stored: object) -> SyncMode:
	"""The mode of a kind, given the stored value of its field, or None when the settings hold none.

	The sync ships switched off, and it stays off unless the stored value is exactly a word of the set: settings
	never saved, settings saved before the field existed and a value written past the form all read as off, so
	nothing reaches Kimai that nobody switched on."""
	return SyncMode(stored) if _is_sync_mode(stored) else SyncMode.OFF


def sync_notes(stored: object, released: object = None) -> bool:
	"""Whether a record of a kind goes to Kimai, given the stored value of the field of its kind and the value of
	the record's own field "Sync to Kimai" (stempelwerk.sync.fields).

	"All" sends every record and "Off" none, whatever the record's field says. "Released only" sends the records a
	person released one by one: the field of the record must hold exactly a tick, as a Check stores it. A record
	whose field was never set, or holds anything else, is not released, so nothing goes to Kimai that nobody
	released. The save that notes a record and the run that sends it both ask here, since the mode and the release
	can change between the two."""
	mode = sync_mode(stored)
	if mode is SyncMode.RELEASED_ONLY:
		return is_ticked(released)
	return mode is SyncMode.ALL


def is_ticked(value: object) -> bool:
	"""Whether the field "Sync to Kimai" of a record holds a tick: 1 as the database gives it, "1" as a form
	sends it, or True. Everything else, a missing value among it, is no release."""
	return type(value) in (int, str, bool) and str(value).strip() in {"1", "True"}
