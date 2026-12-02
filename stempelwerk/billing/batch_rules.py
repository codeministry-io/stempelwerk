"""The decisions of the billing run's job that need no site, so each one is tested without a bench.

stempelwerk.billing.batch reads the overview, creates the drafts and writes the run; what it does with each customer
of the overview, what a refused draft becomes in the run, what the progress event carries and when a run that is
still queued or running has to count as dead is decided here.

A dead run is one whose job will never write to it again: the worker was killed, or the job was lost from the queue.
Two signs tell, both read by the caller: whether the queue still knows the job as queued or started, and the time of
the run's last write, since the job writes the run once per customer. A job the queue still holds is alive while it
waits, however long; once it runs, it is killed by the queue at JOB_TIMEOUT at the latest, and its last write is
never earlier than its start, so a running run that has not been written for longer than that is dead even when
the queue has not noticed yet. A run the queue does not know is dead after a short grace, which covers the moment
between the commit of the start and the job reaching the queue.
"""

from datetime import datetime, timedelta
from decimal import Decimal
from types import MappingProxyType

from stempelwerk.billing.draft_plan import DraftRefusal
from stempelwerk.billing.preview import CustomerStatus
from stempelwerk.billing.run_rules import SKIP_REASONS, Outcome, RunError, RunState, read_state

# The code of a failure no refusal of create_draft names: an error nobody foresaw. Its details go to the Error Log.
UNEXPECTED_ERROR = "unexpected_error"
# The id of a run's job is this prefix and the name of the run; Frappe adds the site (create_job_id in
# frappe/utils/background_jobs.py at v16.61.0), so the id names one run of one site.
JOB_PREFIX = "stempelwerk_batch_"
# The timeout the job is queued with, in seconds: an hour holds a run over hundreds of customers.
JOB_TIMEOUT = 60 * 60
# A running run not written for longer than this is dead: the timeout of its job and a margin for the clocks.
STALE_AFTER = timedelta(seconds=JOB_TIMEOUT + 5 * 60)
# How long a run the queue does not know is given before it counts as dead.
QUEUE_GRACE = timedelta(minutes=2)

# The refusals the preview decides and the skip they become; every other refusal is a failure under its own code.
_SKIPS = MappingProxyType(
	{
		DraftRefusal.BLOCKED.value: Outcome.BLOCKED,
		DraftRefusal.NOTHING_BILLABLE.value: Outcome.NOTHING_OPEN,
		DraftRefusal.NO_RATE.value: Outcome.NO_RATE,
		DraftRefusal.OTHER_COMPANY.value: Outcome.BLOCKED,
		DraftRefusal.HIDDEN_ENTRIES.value: Outcome.BLOCKED,
	}
)
# The skips that keep the refusal as their code instead of the outcome's fixed one (run_rules.OTHER_SKIP_CODES).
_OWN_CODE = frozenset({DraftRefusal.OTHER_COMPANY.value, DraftRefusal.HIDDEN_ENTRIES.value})
FAILURE_CODES = frozenset(code.value for code in DraftRefusal if code.value not in _SKIPS)

_SECONDS_PER_HOUR = Decimal(3600)
_HOURS_PLACES = Decimal("0.0001")


def _count(name: str, value: object) -> int:
	# bool is a subclass of int, but True reaching here is a bug upstream, never one entry.
	if isinstance(value, bool) or not isinstance(value, int) or value < 0:
		raise RunError(f"the {name} must be a whole number of at least zero, got {value!r}")
	return value


def skip_for(status: object, no_rate: object) -> Outcome | None:
	"""What the run does with a customer of the overview: None to attempt its draft, otherwise the skip it records.

	A ready customer is always attempted, even with an entry without a rate: create_draft reads the customer afresh
	and refuses then, which the run records as the skip it is. A customer with nothing billable whose entries lack a
	rate is skipped for the missing rate, which is the reason draft_plan.refusal names first and the one a person
	can act on."""
	try:
		current = CustomerStatus(status)
	except ValueError:
		raise RunError(f"{status!r} is not a status of a customer") from None
	missing_rates = _count("count of entries without a rate", no_rate)
	if current is CustomerStatus.READY:
		return None
	if current is CustomerStatus.BLOCKED:
		return Outcome.BLOCKED
	return Outcome.NO_RATE if missing_rates else Outcome.NOTHING_OPEN


def skip_code(skip: Outcome, other_company: object, hidden: object = 0) -> str:
	"""The reason code a skip of the overview is recorded with, in the order draft_plan.refusal names its reasons: a
	blocked customer with open entries the person running the run may not read is skipped for them; one blocked while
	entries of another company are among its entries is skipped for those; any other skip keeps the outcome's fixed
	code."""
	if _count("count of hidden entries", hidden) and skip is Outcome.BLOCKED:
		return DraftRefusal.HIDDEN_ENTRIES.value
	if _count("count of entries of another company", other_company) and skip is Outcome.BLOCKED:
		return DraftRefusal.OTHER_COMPANY.value
	return SKIP_REASONS[skip]


def classify(refusal: object) -> tuple[Outcome, str]:
	"""The outcome and the reason code of a draft that was not created, from the code create_draft refused with
	(None for an error that carried none). A refusal the preview decides is a skip with its fixed code; another
	refusal is a failure under its own code; anything else is an unexpected failure, so a code the run does not know
	is never stored as if it were one."""
	if isinstance(refusal, str) and refusal in _SKIPS:
		outcome = _SKIPS[refusal]
		return outcome, refusal if refusal in _OWN_CODE else SKIP_REASONS[outcome]
	if isinstance(refusal, str) and refusal in FAILURE_CODES:
		return Outcome.FAILED, refusal
	return Outcome.FAILED, UNEXPECTED_ERROR


def hours(seconds: object) -> Decimal:
	"""Billed seconds as hours to four places, the precision the result list shows."""
	return (Decimal(_count("seconds", seconds)) / _SECONDS_PER_HOUR).quantize(_HOURS_PLACES).normalize()


def progress(
	run: object,
	done: object,
	total: object,
	finished: object,
	customer: object = None,
	outcome: object = None,
) -> dict:
	"""The payload of stempelwerk.api_contract.BATCH_EVENT: the run, how many of its customers are done, how many it
	has, and whether it has ended. The message sent after a customer was handled also names that customer and the
	outcome recorded for it, so the dialog can show progress per customer without reading the run again; the
	messages at the start and the end name none, and their keys stay the four above."""
	payload = _progress(run, done, total, finished)
	if customer is None and outcome is None:
		return payload
	if not isinstance(customer, str) or not customer.strip():
		raise RunError(f"the progress of a customer names the customer, got {customer!r}")
	if not (isinstance(outcome, str) and outcome in tuple(Outcome)):
		raise RunError(f"the progress of a customer names its outcome, got {outcome!r}")
	return {**payload, "customer": customer, "outcome": Outcome(outcome).value}


def _progress(run: object, done: object, total: object, finished: object) -> dict:
	if not isinstance(run, str) or not run.strip():
		raise RunError(f"the progress names its run, got {run!r}")
	for value in (done, total):
		if isinstance(value, bool) or not isinstance(value, int) or value < 0:
			raise RunError(f"the progress counts whole customers, got {value!r}")
	if done > total:
		raise RunError(f"the progress cannot count {done} of {total} customers")
	if not isinstance(finished, bool):
		raise RunError(f"finished is True or False, got {finished!r}")
	return {"run": run, "done": done, "total": total, "finished": finished}


def job_id(run: object) -> str:
	"""The id of the queued job of a run."""
	if not isinstance(run, str) or not run.strip():
		raise RunError(f"a job id needs the name of its run, got {run!r}")
	return f"{JOB_PREFIX}{run}"


def is_stale(
	state: object,
	*,
	job_alive: object,
	last_write: datetime,
	now: datetime,
	limit: timedelta,
	grace: timedelta,
) -> bool:
	"""Whether a run is dead and has to be closed, by the rule of the module docstring: from its state, whether the
	queue still holds its job as queued or started, and the time of its last write. A settled run is never stale."""
	current = read_state(state)
	if not isinstance(job_alive, bool):
		raise RunError(f"whether the job is alive is True or False, got {job_alive!r}")
	if current not in (RunState.QUEUED, RunState.RUNNING):
		return False
	age = now - last_write
	if not job_alive:
		return age > grace
	return current is RunState.RUNNING and age > limit
