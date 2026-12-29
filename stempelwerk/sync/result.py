"""The result of one run of the master data sync, as the run fills it (stempelwerk.sync.run) and the DocType Kimai
Sync Log stores it.

No Frappe import and standard library only, so every rule about it is tested without a bench. What a run counted is
never given, only derived from what became of each note, and so is its status: a log record cannot call a run
successful that failed for a record or ended early. The details name the records that failed, each with the code
and the sentence of its reason, but only up to MAX_DETAILS of them: one record per run has to stay small enough to
open in the desk.

The sentences are written out here, each in its own `_()` call, so the translation guard of the tests and Frappe's
own extraction both see them. The translation function is handed in, as in stempelwerk.kimai.messages."""

import dataclasses
import html
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from stempelwerk.kimai import messages
from stempelwerk.sync.project_fields import Field

type Translate = Callable[[str], str]

# What became of a note in a run.
CREATED = "created"
ADOPTED = "adopted"
# A record with a mapping that a run changed in Kimai: hidden when the change took it out of sight there, updated
# for every other change, showing it again among them.
UPDATED = "updated"
HIDDEN = "hidden"
SKIPPED = "skipped"
LEFT = "left"
FAILED = "failed"

# Why a run ended early, beyond the codes of the client.
NOT_CONFIGURED = "not_configured"
# The code the fetch gives the same reason (stempelwerk.kimai.fetch).
MIGRATION_PENDING = "migration_pending"
TIME_BUDGET = "time_budget"
JOB_TIMEOUT = "job_timeout"
UNEXPECTED = "unexpected_error"

# The most details one result gives; the rest is only counted in details_omitted.
MAX_DETAILS = 50
# The text of a detail and of the error of a run, each cut to a length a person still reads in a form.
MAX_DETAIL_TEXT = 500
MAX_ERROR_TEXT = 1000
_ELLIPSIS = "…"


class Status(StrEnum):
	"""How a run ended, as a stable value the log and the translations key on."""

	SUCCESS = "success"
	# A record failed, or the run used up its time: the rest went through, and what is left waits for the next run.
	PARTIAL = "partial"
	# The run ended at something that would have met every further record as well, or at an error.
	FAILED = "failed"


def _clip(text: str | None, limit: int) -> str | None:
	if text is None or len(text) <= limit:
		return text
	return text[: limit - 1] + _ELLIPSIS


@dataclass(frozen=True, slots=True)
class Outcome:
	"""What a run did with one note: the kind and the record it names, what became of it, the code of the reason
	when it was not sent, and for a record that failed the sentence of that reason for a person."""

	kind: str
	record: str
	result: str
	code: str | None = None
	text: str | None = None


@dataclass(frozen=True, slots=True)
class Result:
	"""What one run did: every note it took, in the order it took them, the code that ended it early, if one did,
	with its sentence, and when the run started and finished. The notes a run did not get to are not listed; they
	wait, and `open` says how many do."""

	outcomes: tuple[Outcome, ...] = ()
	stopped: str | None = None
	stopped_text: str | None = None
	started: datetime | None = None
	finished: datetime | None = None
	# How many notes the site held when the run ended: the records that still wait, the refused ones among them.
	# The run counts them (stempelwerk.sync.run); they are no outcome of it.
	open: int = 0

	def _count(self, result: str) -> int:
		return sum(1 for outcome in self.outcomes if outcome.result == result)

	@property
	def created(self) -> int:
		return self._count(CREATED)

	@property
	def adopted(self) -> int:
		return self._count(ADOPTED)

	@property
	def mapped(self) -> int:
		"""The records of ERPNext a run tied to a record Kimai held already, instead of creating one there."""
		return self.adopted

	@property
	def updated(self) -> int:
		return self._count(UPDATED)

	@property
	def hidden(self) -> int:
		return self._count(HIDDEN)

	@property
	def failed(self) -> int:
		"""How many records failed. A project several of whose fields could not go has an outcome for each reason, and
		counts once."""
		return len({(one.kind, one.record) for one in self.outcomes if one.result == FAILED})

	@property
	def status(self) -> Status:
		"""The status the outcomes and the end of the run allow, and no other. A run that used up its time is no
		failed one: it did what it got to, and the rest waits for the next run."""
		if self.stopped is not None and self.stopped != TIME_BUDGET:
			return Status.FAILED
		if self.failed or self.stopped is not None:
			return Status.PARTIAL
		return Status.SUCCESS

	@property
	def worth_a_record(self) -> bool:
		"""Whether the log gets a record of this run: it changed something in Kimai or on the site, a record
		failed, or it ended early. A run that found no note, or only notes it passed over, leaves none; a run is
		queued by every save and will run on a schedule, and its empty records would bury the ones that say
		something."""
		return self.stopped is not None or any(
			outcome.result in (CREATED, ADOPTED, UPDATED, HIDDEN, FAILED) for outcome in self.outcomes
		)

	@property
	def details(self) -> tuple[Outcome, ...]:
		"""The records that failed, in the order of the run, MAX_DETAILS of them at most, each text cut to
		MAX_DETAIL_TEXT."""
		failed = [outcome for outcome in self.outcomes if outcome.result == FAILED]
		return tuple(
			dataclasses.replace(outcome, text=_clip(outcome.text, MAX_DETAIL_TEXT))
			for outcome in failed[:MAX_DETAILS]
		)

	@property
	def details_omitted(self) -> int:
		"""How many reasons of failed records the details leave out."""
		return max(0, self._count(FAILED) - MAX_DETAILS)

	@property
	def error_message(self) -> str | None:
		"""The sentence of what ended the run early, cut to MAX_ERROR_TEXT."""
		return _clip(self.stopped_text, MAX_ERROR_TEXT)

	def mentions(self, secret: str | None) -> bool:
		"""Whether a text of the result contains the secret: the sentence of the end of the run, or the name or
		the sentence of a record. The codes are the app's own words and the counters are numbers."""
		if not secret:
			return False
		return secret in (self.stopped_text or "") or any(
			secret in (outcome.text or "") or secret in outcome.record for outcome in self.outcomes
		)

	def withholding(self, secret: str | None, replacement: str) -> Result:
		"""The same result with every text that contains the secret replaced as a whole. The run keeps its record
		and its counts; only the text that would have leaked is lost."""
		if not self.mentions(secret):
			return self
		if secret in replacement:
			raise ValueError("the replacement must not contain the secret either")

		def clean(text: str | None) -> str | None:
			return replacement if secret in (text or "") else text

		return dataclasses.replace(
			self,
			stopped_text=clean(self.stopped_text),
			outcomes=tuple(
				dataclasses.replace(outcome, text=clean(outcome.text), record=clean(outcome.record))
				for outcome in self.outcomes
			),
		)


def record_text(code: object, _: Translate) -> str:
	"""Why a record was not sent, for a person, by the code of the reason (the codes of stempelwerk.sync.rules and
	of the run). A failed call to Kimai has its sentence in stempelwerk.kimai.messages instead. A code without a
	sentence of its own gets a general one; the log stores the code beside it."""
	match code:
		case "name_blank":
			return _("The name is empty, and Kimai needs one.")
		case "name_too_short":
			return _("The name is shorter than the 2 characters Kimai asks for.")
		case "name_too_long":
			return _("The name is longer than the 150 characters Kimai allows.")
		case "name_forbidden_character":
			return _('The name holds one of the characters <, >, " or =, which Kimai refuses.')
		case "ambiguous_name":
			return _(
				"Kimai holds several records of this name that no mapping names yet. Map the right one by hand "
				"or rename the others in Kimai."
			)
		case "unexpected_error":
			return _("An unexpected error stopped this record. The Error Log holds the details.")
		case "project_without_customer":
			return _(
				"The project has no customer, and Kimai has no project without one. It is sent once it has a "
				"customer."
			)
		case "customer_switched_off":
			return _(
				"The customer of the project is not in Kimai, and this Kimai connection sends no customers. "
				"Switch the customers on in the section Master data sync, or map the customer by hand."
			)
		case "customer_not_released":
			return _(
				"The customer of the project is not released for this Kimai connection. Release the customer, and "
				"the project is sent with it."
			)
		case "customer_disabled":
			return _("The customer of the project is disabled and not in Kimai, so the project is not sent.")
		case "customer_hidden":
			return _(
				"Kimai hides the customer of the project and takes no new project under a hidden customer. The "
				"project is sent once Kimai shows the customer again."
			)
		case "customer_not_synced":
			return _(
				"The customer of the project could not be sent to Kimai, so the project was not sent either."
			)
		case "customer_ambiguous":
			return _(
				"Several customers of Kimai are mapped to the customer of the project, so it is open under which "
				"of them the project belongs. Create the project in Kimai and map it by hand."
			)
		case "customer_contested":
			return _(
				"The customer lists of the connections to this Kimai were changed at the same moment, so the "
				"customer was not added to the list of this one. The next run tries again."
			)
		case "customer_elsewhere":
			return _(
				"The customer of the project belongs to another connection to this Kimai, so the project is not "
				"sent under it. Give the project another customer, or move the customer to the list of this "
				"connection."
			)
		case "create_switched_off":
			return _(
				"Kimai does not hold this record yet, and Create in Kimai is switched off in the Kimai "
				"connection. The record is created once the switch is on."
			)
		case "update_switched_off":
			return _(
				"The name, or the customer of the project, is not what Kimai holds, and Change in Kimai is "
				"switched off in the Kimai connection. The change is sent once the switch is on."
			)
		case "hide_switched_off":
			return _(
				"The record is to be hidden or shown in Kimai, and Hide and show in Kimai is switched off in the "
				"Kimai connection. That is done once the switch is on."
			)
		case "kimai_record_gone":
			return _(
				"The record of Kimai this record is mapped to no longer exists there. Nothing was created in its "
				"place: remove the mapping, or map the record that stands for it now."
			)
		case "mapped_ambiguous":
			return _(
				"Several records of Kimai are mapped to this record, so it is open which of them a change belongs "
				"to. None of them was changed."
			)
		case "project_fields_switched_off":
			return _(
				"The period, the hours budget or the numbers of the project are not what Kimai holds, and Change in "
				"Kimai is switched off in the Kimai connection. They are sent once the switch is on."
			)
		case "project_value_unreadable":
			return _(
				"The period, the hours budget and the numbers of the project were not sent, because a value of the "
				"project or of its sales order cannot be read. Enter the value again and save."
			)
		case "end_before_start":
			return _(
				"The start and the end of the project were not sent, because the end is before the start, which Kimai "
				"refuses. Correct the expected dates of the project."
			)
		case "hours_out_of_range":
			return _(
				"The hours budget of the project was not sent, because Kimai takes 0 to 596000 hours. Enter fewer "
				"hours in the project."
			)
		case "time_right_missing":
			return _(
				"The hours budget of the project was not sent, because the user of the API token may not see or "
				"change it. Give the role of the user the permission time_project in Kimai; the next run sends it."
			)
		case "number_too_long":
			return _(
				"The number of the project was not sent, because it is longer than the 10 characters Kimai allows. "
				"Rename the project to a shorter number, or switch the numbers off in the Kimai connection."
			)
		case "number_characters":
			return _(
				'The number of the project was not sent, because it holds one of the characters <, >, " or =, which '
				"Kimai refuses. Rename the project."
			)
		case "number_taken":
			return _(
				"The number of the project was not sent, because another project in Kimai has it already. Give that "
				"one another number in Kimai; the next run sends it."
			)
		case "order_number_too_long":
			return _(
				"The order number of the customer was not sent, because it is longer than the 50 characters Kimai "
				"allows. Shorten it in the sales order."
			)
		case "order_of_other_company":
			return _(
				"The number and the date of the customer's order were not sent, because the sales order of the project "
				"belongs to another company. Choose a sales order of the project's company, or none."
			)
	return _("This record could not be sent to Kimai.")


def field_name(field: Field, _: Translate) -> str:
	"""A field of a project of Kimai as a sentence names it."""
	match field:
		case Field.START:
			return _("the start")
		case Field.END:
			return _("the end")
		case Field.TIME_BUDGET:
			return _("the hours budget")
		case Field.BUDGET_TYPE:
			return _("the kind of the hours budget")
		case Field.NUMBER:
			return _("the number of the project")
		case Field.ORDER_NUMBER:
			return _("the number of the customer's order")
	return _("the date of the customer's order")


def fields_refused_text(fields: Iterable[Field], reason: str, _: Translate) -> str:
	"""Why Kimai answered these fields of a project with 400, for a person: `reason` is what Kimai gave, a text of
	Kimai and escaped like every other one (stempelwerk.kimai.messages.describe)."""
	text = _(
		"Kimai refused these fields of the project: {0}. Change them in ERPNext; they are sent again once they have "
		"changed."
	).format(", ".join(field_name(field, _) for field in fields))
	return f"{text} {_('Kimai gave this reason: {0}').format(html.escape(reason))}" if reason else text


def fields_not_stored_text(fields: Iterable[Field], _: Translate) -> str:
	"""What to do about fields of a project that Kimai took and answered with another value."""
	return _(
		"Kimai took the change, but holds another value for these fields of the project: {0}. Compare the project in "
		"Kimai with ERPNext; they are sent again once they have changed in ERPNext."
	).format(", ".join(field_name(field, _) for field in fields))


def run_text(code: object, _: Translate) -> str:
	"""Why a run ended early, for a person, by the code of the reason; for the codes of the client the caller has
	the sentence of the call that failed. A code without a sentence of its own gets a general one."""
	match code:
		case "not_configured":
			return _("The Kimai address or the API token is missing in the Kimai connection.")
		case "migration_pending":
			return messages.migration_pending_text(_)
		case "time_budget":
			return _(
				"The run used up the time of its job and stopped. The records it did not get to stay noted for "
				"the next run."
			)
		case "job_timeout":
			return _(
				"The run took longer than its queue allows and was stopped. The records it did not get to stay "
				"noted for the next run."
			)
		case "unexpected_error":
			return _("An unexpected error ended the run. The Error Log holds the details.")
	return _("The run of the master data sync ended early.")
