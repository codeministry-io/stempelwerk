"""The rules of the Stempelwerk Settings: which values are required once fetching is switched on, how the Kimai
address is cleaned up, the closed set of fetch intervals, and whether a scheduled fetch is due.

The controller of the DocType calls `check` and turns each `Problem` into a translated message; keeping the
decision here, without a Frappe import, lets it be tested completely without a bench. A problem is a stable code,
not a text, so that every text the user reads is written down once, in the controller, where the translation
guard finds it.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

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
	INTERVAL_UNKNOWN = "interval_unknown"
	START_DATE_MISSING = "start_date_missing"
	DEFAULT_ITEM_MISSING = "default_item_missing"


@dataclass(frozen=True)
class Checked:
	"""The address to store, and every problem found, in the order of the form; none means the settings are valid."""

	address: str
	problems: tuple[Problem, ...]


def check(
	*,
	enabled: bool,
	address: str | None,
	token: str | None,
	start_date: object,
	default_item: str | None,
	interval: object,
) -> Checked:
	"""Check the settings as the form or the REST API sends them.

	Switched-off settings may stay incomplete, so a bookkeeper can fill them in over several visits. The address is
	cleaned up whenever there is one, so what is stored is always the address the client will use; the interval is
	always checked, because the scheduler reads it whether fetching is on or not.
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
	if enabled and not (token or "").strip():
		problems.append(Problem.TOKEN_MISSING)
	# A tuple, not a set: a REST request may send a list, which cannot be hashed but must still be refused.
	if interval not in tuple(FetchInterval):
		problems.append(Problem.INTERVAL_UNKNOWN)
	if enabled and not start_date:
		problems.append(Problem.START_DATE_MISSING)
	if enabled and not default_item:
		problems.append(Problem.DEFAULT_ITEM_MISSING)

	return Checked(address=address, problems=tuple(problems))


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
