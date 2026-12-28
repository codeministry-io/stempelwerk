"""The releases of a site of 0.3.0, a step of the migration (stempelwerk.patches.v0_4.connections, which says why it is
no patch of its own).

0.3.0 decided by the mode of a kind and a tick on the record what goes to Kimai; 0.4.0 asks for a release of the record
for the connection and hides a record it sent before that has none. So each kind gets the releases that keep Kimai as it
is, and none that would send something new:

- "All": the records that have a mapping or an open note. Whatever else ERPNext holds was never sent and is not
  released.
- "Released only": the ticked records, and the customers that went along with a released project, which Kimai shows
  only for that project's sake. A customer that was to go along and is not in Kimai yet is not released: its project
  waits and says so.
- "Off": the records the sync sent earlier and Kimai still shows, so that nothing is hidden once the kind is switched on.

A project is released only for its own company, and a customer ERPNext restricts to other companies not at all. What Kimai shows and gets no release, a project of another company, such a
customer or a record whose release was taken back before a run hid it, loses the fingerprint of the sync on its mapping: the app then
takes it for a record mapped by hand, which it neither sends nor hides without a release (stempelwerk.sync.run). The
mapping itself stays, and so does what was imported through it."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass

import frappe

from stempelwerk import company_restriction, install, keys
from stempelwerk.settings_rules import SyncMode, is_ticked
from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import UPSERT
from stempelwerk.sync import rules
from stempelwerk.sync.hooks import KINDS

CUSTOMER, PROJECT = "Customer", "Project"
# The check field "Sync to Kimai" of 0.3.0, with which a person released a record.
FIELD = "stempelwerk_sync_to_kimai"


@dataclass(frozen=True, slots=True)
class Written:
	"""How many releases each DocType got, and how many records a person has to look at."""

	releases: dict[str, int]
	foreign_projects: int
	foreign_employees: int
	restricted_customers: int
	still_shown: int


def write(company: str, modes: dict[str, SyncMode]) -> Written:
	"""Release what the sync brought to Kimai or still had to bring, given the mode of each DocType in 0.3.0."""
	written, foreign, still_shown = {}, set(), 0
	restricted: set[str] = set()
	for doctype, kind in KINDS.items():
		mappings = _mappings(company, kind)
		mapped = {row.target for row in mappings}
		wanted = _wanted(company, doctype, modes, mappings)
		if doctype == PROJECT:
			foreign = _of_other_companies(company, wanted | mapped)
			wanted -= foreign
		if doctype == CUSTOMER:
			restricted = company_restriction.elsewhere(company, wanted | mapped)
			wanted -= restricted
		_release(company, doctype, wanted)
		written[doctype] = len(wanted)
		left = _existing(doctype, _shown(mappings)) - wanted
		_leave_alone(company, kind, left)
		still_shown += len(left - foreign - restricted)
	return Written(written, len(foreign), _foreign_employees(company), len(restricted), still_shown)


def would_be_hidden(company: str) -> int:
	"""How many records the sync sent, Kimai shows and ERPNext still holds are without a release: what the first run
	would hide."""
	found = 0
	for doctype, kind in KINDS.items():
		released = set(
			frappe.get_all(
				install.RELEASE,
				filters={"company": company, "reference_doctype": doctype},
				pluck="reference_name",
			)
		)
		found += len(_existing(doctype, _shown(_mappings(company, kind))) - released)
	return found


def _mappings(company: str, kind: str) -> list:
	return frappe.get_all(
		install.MAPPING,
		filters={"company": company, "kind": kind},
		fields=["target", "sent_fingerprint", "hidden_in_kimai"],
		order_by="kimai_id asc",
	)


def _shown(mappings: Iterable) -> set[str]:
	"""The records the sync sent or took over and Kimai shows, as their mappings say."""
	return {row.target for row in mappings if row.sent_fingerprint and not row.hidden_in_kimai}


def _wanted(company: str, doctype: str, modes: dict[str, SyncMode], mappings: list) -> set[str]:
	mode = modes[doctype]
	if mode is SyncMode.ALL:
		noted = frappe.get_all(
			install.SYNC_ITEM,
			filters={"company": company, "kind": KINDS[doctype], "action": UPSERT},
			pluck="record",
		)
		found = {row.target for row in mappings} | set(noted)
	elif mode is SyncMode.RELEASED_ONLY:
		found = _ticked(doctype)
		if doctype == CUSTOMER:
			sent = {row.target for row in mappings if row.sent_fingerprint}
			found |= sent & _customers_of_shown_projects(company, modes[PROJECT])
	else:
		found = _shown(mappings)
	return _existing(doctype, found)


def _customers_of_shown_projects(company: str, mode: SyncMode) -> set[str]:
	"""The customers 0.3.0 kept in Kimai for their projects (`_needed` in stempelwerk/sync/run.py at v0.3.0): a project
	in use that went to Kimai, because every project did or because it was ticked, or, with projects switched off,
	one that has a mapping. The company of the project was not asked."""
	projects = frappe.get_all(
		PROJECT, filters={"customer": ["is", "set"]}, fields=["name", "customer", "status", "is_active"]
	)
	if mode is SyncMode.ALL:
		sent = {project.name for project in projects}
	elif mode is SyncMode.RELEASED_ONLY:
		sent = _ticked(PROJECT)
	else:
		sent = {row.target for row in _mappings(company, KINDS[PROJECT])}
	return {
		project.customer
		for project in projects
		if project.name in sent
		and rules.visible(rules.Kind.PROJECT, status=project.status, is_active=project.is_active)
	}


def _ticked(doctype: str) -> set[str]:
	"""The records with the tick "Sync to Kimai". Read as a column: the field may be gone from the DocType when the
	migration is run by hand later, while its column stays in the table."""
	if not frappe.db.has_column(doctype, FIELD):
		return set()
	table = frappe.qb.DocType(doctype)
	rows = frappe.qb.from_(table).select(table.name, table[FIELD]).where(table[FIELD] == 1).run()
	return {name for name, tick in rows if is_ticked(tick)}


def _existing(doctype: str, names: Collection[str]) -> set[str]:
	"""The names of the records among these that ERPNext holds, as it spells them."""
	return (
		set(frappe.get_all(doctype, filters={"name": ["in", list(names)]}, pluck="name")) if names else set()
	)


def _of_other_companies(company: str, projects: Collection[str]) -> set[str]:
	return set(_with_other_company(company, PROJECT, projects))


def _foreign_employees(company: str) -> int:
	users = frappe.get_all(install.MAPPING, filters={"company": company, "kind": "User"}, pluck="target")
	return len(set(_with_other_company(company, "Employee", users)))


def _with_other_company(company: str, doctype: str, names: Collection[str]) -> list[str]:
	if not names:
		return []
	rows = frappe.get_all(doctype, filters={"name": ["in", list(names)]}, fields=["name", "company"])
	return [row.name for row in rows if row.company and row.company != company]


def _release(company: str, doctype: str, names: Collection[str]):
	"""One release for each record that has none, as the controller would write it, without its hooks."""
	held = set(
		frappe.get_all(
			install.RELEASE,
			filters={"company": company, "reference_doctype": doctype},
			pluck="reference_name",
		)
	)
	for name in sorted(set(names) - held):
		frappe.get_doc(
			{
				"doctype": install.RELEASE,
				"name": frappe.generate_hash(length=10),
				"company": company,
				"provider": keys.KIMAI,
				"reference_doctype": doctype,
				"reference_name": name,
				"release_key": keys.release_key(keys.KIMAI, company, doctype, name),
			}
		).db_insert()


def _leave_alone(company: str, kind: str, names: Collection[str]):
	if names:
		frappe.db.set_value(
			install.MAPPING,
			{"company": company, "kind": kind, "target": ["in", list(names)], "hidden_in_kimai": 0},
			"sent_fingerprint",
			None,
			update_modified=False,
		)
