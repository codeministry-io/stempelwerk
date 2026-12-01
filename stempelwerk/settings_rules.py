"""The rules of the Stempelwerk Settings: which values are required once fetching is switched on, how the Kimai
address is cleaned up, and the closed set of fetch intervals.

The controller of the DocType calls `check` and turns each `Problem` into a translated message; keeping the
decision here, without a Frappe import, lets it be tested completely without a bench. A problem is a stable code,
not a text, so that every text the user reads is written down once, in the controller, where the translation
guard finds it.
"""

from dataclasses import dataclass
from enum import StrEnum

from stempelwerk.kimai.client import KimaiError, normalise_base_url


class FetchInterval(StrEnum):
	"""How often the scheduler fetches from Kimai. The values are what the settings field stores and what the
	scheduler matches, so they never change; they are words because the form shows them translated."""

	EVERY_15_MINUTES = "Every 15 minutes"
	HOURLY = "Hourly"
	EVERY_6_HOURS = "Every 6 hours"
	DAILY = "Daily"


DEFAULT_INTERVAL = FetchInterval.HOURLY


class Problem(StrEnum):
	"""Why settings cannot be saved. Declared in the order of the form, which is the order they are reported in."""

	ADDRESS_MISSING = "address_missing"
	ADDRESS_INVALID = "address_invalid"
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
