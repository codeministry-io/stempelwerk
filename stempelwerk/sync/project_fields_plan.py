"""What switching a group of project fields on would change in Kimai, and the switch itself for the plan a person
confirmed: the period, the hours or the numbers of every released project that Kimai holds already.

From the moment a group is on, the run overwrites these fields in Kimai and empties the ones that are empty in ERPNext,
and no way back restores what stood there. So a person sees every value first (`shown`), and the switch goes on only
for the plan on the screen (`confirm`). The plan asks the rules the run asks (stempelwerk.sync.project_fields), with
the values the run reads (stempelwerk.sync.project_sources), so what is shown is what is sent.

A plan reads the list of the projects of Kimai once and writes nothing, on the site or in Kimai. Its checksum covers
everything that is shown. The confirmation makes the plan anew and switches nothing on when the checksum is another
one. It needs no lock of the sync: it sends nothing itself, and until the group is on no run touches these fields.

A released project Kimai does not hold yet has no value there that could be compared. It is counted apart, and gets
the values once the sync has created it or taken over the project of its name.

Frappe is imported inside the functions, so the package stays importable without a bench."""

import dataclasses
import functools
import hashlib
import json
from collections.abc import Callable

from stempelwerk.api_contract import (
	ProjectFieldBlocked,
	ProjectFieldChange,
	ProjectFieldsOff,
	ProjectFieldsOn,
	ProjectFieldsPlan,
)
from stempelwerk.kimai import site
from stempelwerk.kimai.client import MASK
from stempelwerk.settings_rules import SYNC_UPDATE
from stempelwerk.sync import project_fields, project_sources, rules, run
from stempelwerk.sync import result as sync_result
from stempelwerk.sync.project_fields import Group

PROJECT = "Project"


def shown(company: str, group: str) -> ProjectFieldsPlan:
	"""The plan of a group as the form shows it. A name or a value that holds the API token is not answered, on either
	side: the mask of the client stands in its place. Settings without an address or a token are refused with the
	sentence of the connection; a Kimai that cannot be read raises the error of the client."""
	found = _read(company, Group(group))
	token = run.configured_token(company)

	def clean(value: object) -> object:
		return MASK if token and isinstance(value, str) and token in value else value

	def row(one):
		return dataclasses.replace(
			one, **{field.name: clean(getattr(one, field.name)) for field in dataclasses.fields(one)}
		)

	return dataclasses.replace(
		found,
		changes=tuple(row(one) for one in found.changes),
		blocked=tuple(row(one) for one in found.blocked),
	)


def confirm(company: str, group: str, named: str) -> ProjectFieldsOn:
	"""Switch a group on for the plan a person looked at, named by its checksum. When anything it shows changed in
	between, in ERPNext, in Kimai or in the connection, nothing is written and the person is asked to look again."""
	from frappe import _

	from stempelwerk.stempelwerk.doctype.kimai_connection import kimai_connection

	if _read(company, Group(group)).plan != named:
		return ProjectFieldsOn(
			"stale",
			group,
			message=_(
				"The projects of ERPNext or of Kimai, or the connection, changed since this plan was shown, so "
				"nothing was switched on. Look at the plan as it is now and confirm again."
			),
		)
	return ProjectFieldsOn(
		"done", group, noted=kimai_connection.switch_project_fields_on(company, Group(group))
	)


def switch_off(company: str, group: str) -> ProjectFieldsOff:
	"""Switch a group off. Kimai is not asked and keeps the values it has."""
	from stempelwerk.stempelwerk.doctype.kimai_connection import kimai_connection

	return ProjectFieldsOff(group, kimai_connection.switch_project_fields_off(company, Group(group)))


def _read(company: str, group: Group) -> ProjectFieldsPlan:
	"""The plan for `group` and the groups that are on already: the run after the switch holds every one of them against
	Kimai anew, so a value of theirs that was changed in Kimai is replaced as well and is shown here."""
	import frappe
	from frappe import _

	if not site.sync_on(company, PROJECT):
		frappe.throw(_('Switch "Sync released projects" on first: without it no project goes to Kimai.'))
	groups = {group} | site.project_field_groups(company)
	projects = _released(company)
	may_change = site.sync_action(company, SYNC_UPDATE)
	mapped, stored = _mapped(company)
	sources = project_sources.sources(name for name in projects if name in mapped)
	client = site.client(company)
	records = {record.id: record for record in client.projects()}
	customers = functools.cache(client.customers)
	changes: list[ProjectFieldChange] = []
	blocked: list[ProjectFieldBlocked] = []
	targets, now, sent = {}, {}, {}
	compared = uncreated = 0
	for record, project in projects.items():
		ids = mapped.get(record)
		if not ids:
			# One out of use is not created in Kimai (run._work), so nothing is said about it.
			uncreated += rules.visible(rules.Kind.PROJECT, status=project.status, is_active=project.is_active)
			continue
		if not run.wants_shown(company, rules.Kind.PROJECT.value, record, ids[0], project):
			# Kimai hides it, and the run sends no field of a project that is hidden.
			continue
		compared += 1
		about = (record, project.project_name or record, ids[0])
		held = records.get(ids[0])
		reason = None
		if len(ids) > 1:
			reason = run.MAPPED_AMBIGUOUS
		elif held is None:
			reason = run.KIMAI_RECORD_GONE
		else:
			reason = run.refused_before_fields(company, record, project.project_name, held, customers)
		if not reason:
			try:
				targets[about] = project_fields.wanted(sources[record], groups), held
				now[about] = project_fields.digests(sources[record], groups)
				sent[about] = _sent(stored.get(ids[0]), groups, may_change)
				if sent[about].created and run.waits_before_fields(company, *about, customers):
					# The run does not come to what it owes the project, so all of it waits for the switch.
					sent[about] = project_fields.Sent(taken=sent[about].taken)
			except rules.SyncRuleError as error:
				reason = error.code
		if reason:
			blocked.append(ProjectFieldBlocked(*about, None, None, reason, reason_text(reason, _)))
	due = {about: sent[about].due(target) for about, (target, _held) in targets.items()}
	plans = project_fields.plans(targets, records.values())
	if not may_change:
		# A number a waiting project gives away later is not free for one whose number goes now.
		at_once = project_fields.plans(
			targets, records.values(), goes=lambda about, change: change.field in due[about]
		)
		plans = {about: at_once[about] if due[about] else plan for about, plan in plans.items()}
	steps = {
		about: project_fields.next_step(plan, targets[about][0], now[about], sent[about], may_change)
		for about, plan in plans.items()
	}
	for about, step in steps.items():
		plan = step.plan
		changes += [
			ProjectFieldChange(*about, one.field.value, one.old, one.new, one.clears, waits)
			for ones, waits in ((plan.changes, False), (step.waits, True))
			for one in ones
		]
		for one in plan.blocked:
			reason = one.reason
			if reason == project_fields.NUMBER_TAKEN:
				reason = _taken(targets[about][0], sent[about], may_change)
			blocked.append(
				ProjectFieldBlocked(
					*about, one.field.value, one.value, reason, reason_text(reason, _), one.held
				)
			)
	found = ProjectFieldsPlan(
		"",
		group.value,
		compared,
		tuple(changes),
		tuple(blocked),
		waits=not may_change,
		uncreated=uncreated,
		dates_beside=sum(plans[about].beside for about in steps),
	)
	return dataclasses.replace(found, plan=_digest(found))


def _digest(found: ProjectFieldsPlan) -> str:
	"""A checksum of everything the plan shows, as 64 characters of lower-case hex. The sentences are left out: they
	follow from the reasons and are written in the language of whoever asks."""
	answer = found.as_json()
	for row in answer["blocked"]:
		del row["text"]
	canonical = json.dumps(answer, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
	return hashlib.sha256(canonical.encode()).hexdigest()


def _released(company: str) -> dict:
	"""The projects of a company that are released for its connection, by name, with the name a person reads and what
	says whether they are in use. A release for another company counts for nothing (site.released)."""
	import frappe

	releases = frappe.get_all(
		site.RELEASE, filters={"company": company, "reference_doctype": PROJECT}, pluck="reference_name"
	)
	if not releases:
		return {}
	rows = frappe.get_all(
		PROJECT,
		filters={"name": ["in", releases], "company": company},
		fields=["name", "project_name", "status", "is_active"],
		order_by="name asc",
	)
	return {row.name: row for row in rows}


def _sent(stored: str | None, groups: set[Group], may_change: bool) -> project_fields.Sent:
	"""What counts as sent once the group is on: with "Change in Kimai" on nothing does, and with it off only what the
	sync still owes a project it created is known (mapping.site.forget_fields_sent)."""
	sent = project_fields.Sent.read(stored).for_groups(groups)
	return sent if sent.created and not may_change else project_fields.Sent()


def _taken(target: project_fields.Wanted, sent: project_fields.Sent, may_change: bool) -> str:
	"""Why the number of a project that another one in Kimai has does not simply go: the next run asks Kimai for it once,
	unless Kimai refused this very number before or it waits for "Change in Kimai"."""
	if sent.taken == target.number_mark:
		return project_fields.NUMBER_REFUSED
	if may_change or project_fields.Field.NUMBER in sent.due(target):
		return project_fields.NUMBER_TAKEN
	return project_fields.NUMBER_WAITS


def _mapped(company: str) -> tuple[dict[str, list[int]], dict[int, str]]:
	"""The ids of Kimai the mappings of the company give for each project, and what each keeps of the fields sent."""
	import frappe

	from stempelwerk.mapping import site as mapping_site

	found: dict[str, list[int]] = {}
	stored: dict[int, str] = {}
	for row in frappe.get_all(
		mapping_site.DOCTYPE,
		filters={"company": company, "kind": rules.Kind.PROJECT.value},
		fields=["target", "kimai_id", "sent_fields_fingerprint"],
		order_by="kimai_id asc",
	):
		found.setdefault(row.target, []).append(row.kimai_id)
		stored[row.kimai_id] = row.sent_fields_fingerprint
	return found, stored


def reason_text(code: object, _: Callable[[str], str]) -> str:
	"""Why a field or a project cannot go, and the step that helps, for a person, by the code of the reason (the codes
	of stempelwerk.sync.project_fields; those of the run have their sentence in stempelwerk.sync.result)."""
	match code:
		case project_fields.END_BEFORE_START:
			return _(
				"The expected end date lies before the expected start date, so neither of them goes to Kimai. "
				"Correct the dates in the project."
			)
		case project_fields.HOURS_OUT_OF_RANGE:
			return _("Kimai does not take this number of hours. Correct the hours budget in the project.")
		case project_fields.TIME_RIGHT_MISSING:
			return _(
				"The user of the API token may not see or change the hours of this project in Kimai. Give the role "
				"of this user the permission time_project in Kimai; the next run then replaces the hours Kimai holds."
			)
		case project_fields.NUMBER_TOO_LONG:
			return _(
				"The project number is longer than the 10 characters Kimai allows. Rename the project in ERPNext "
				"if Kimai is to have its number."
			)
		case project_fields.NUMBER_CHARACTERS:
			return _(
				'The project number holds one of the characters <, >, " or =, which Kimai refuses. Rename the '
				"project in ERPNext if Kimai is to have its number."
			)
		case project_fields.NUMBER_TAKEN:
			return _(
				"Another project in Kimai has this project number already. The sync sends it once all the same, and Kimai "
				"takes it only where it allows duplicate numbers. Otherwise change or empty the number of the other "
				"project in Kimai; the next run then replaces the number Kimai holds for this one."
			)
		case project_fields.NUMBER_REFUSED:
			return _(
				"Another project in Kimai has this project number, and Kimai refused it for this one before. Change or "
				"empty the number of the other project in Kimai; the next run then replaces the number Kimai holds for "
				"this one."
			)
		case project_fields.NUMBER_WAITS:
			return _(
				'Another project in Kimai has this project number already, and "Change in Kimai" is off, so the sync does '
				"not send it. Once the switch is on it sends the number once, and Kimai takes it only where it allows "
				"duplicate numbers."
			)
		case project_fields.ORDER_NUMBER_TOO_LONG:
			return _(
				"The order number is longer than the 50 characters Kimai allows. Shorten the number of the "
				"customer's order in the Sales Order."
			)
		case project_fields.ORDER_OF_OTHER_COMPANY:
			return _(
				"The Sales Order of this project belongs to another company, so neither its number nor its date goes "
				"to Kimai. Choose a Sales Order of the project's company, or none."
			)
		case project_fields.VALUE_UNREADABLE:
			return _(
				"A value of this project cannot be read with certainty, so none of these fields go to Kimai. Check "
				"the dates, the hours and the Sales Order of the project."
			)
	return sync_result.record_text(code, _)
