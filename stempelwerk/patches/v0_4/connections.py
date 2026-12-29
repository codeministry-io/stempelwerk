"""The migration of a site of 0.3.0: its one set of settings becomes the Kimai Connection of its company, and every row
the app wrote belongs to that connection from then on.

One patch, one transaction. The releases (stempelwerk.patches.v0_4.releases) are written here as well and are no patch
of their own: Frappe commits after each patch (execute_patch, frappe/modules/patch_handler.py:174-218 at v16.68.0), so
between two patches a site could be left with a connection whose sync is on and no release, and its next run would hide
every record in Kimai.

It runs after the schema sync (SiteMigration.run_schema_updates, frappe/migrate.py:146-154 at v16.68.0): nothing of the
old state is lost there, and the new tables and columns exist. The fields of the app on Timesheet are not part of that
sync; the app makes them in `after_migrate`, which comes later (migrate.py:211), so `execute` makes them first
(install.ensure_fields). That changes tables, and MariaDB commits at such a statement, so it comes before the first
write; from there to the final count nothing commits. Frappe itself refuses a statement of that kind once something was
written (check_implicit_commit, frappe/database/database.py:513-515 at v16.68.0).

It writes past the controllers. No hook sees a change, so nothing is noted for Kimai, nothing is queued, and the time of
the last change of a Timesheet stays. Every step fills only what is empty, and the whole does nothing once nothing is
left, so a second run changes nothing and brings no release back that a person took away since.

At the end it counts. A Timesheet, a mapping, a note, a log or the token that is left behind raises, `bench migrate`
stops, and the transaction is rolled back: the site then holds what 0.3.0 left. The old token is deleted only once the
connection answers with it.

Without a company there is nothing to belong to: the patch then changes nothing and says so in the Error Log. Frappe
has noted it as done by then, so it is run by hand later:
`bench --site <site> execute stempelwerk.patches.v0_4.connections.execute`."""

import frappe
from frappe.query_builder.functions import Concat, Count
from frappe.utils import cint
from frappe.utils.password import (
	get_decrypted_password,
	remove_encrypted_password,
	set_encrypted_password,
)

from stempelwerk import install, keys, settings_rules
from stempelwerk.patches.v0_4 import releases
from stempelwerk.stempelwerk.doctype.kimai_sync_item.kimai_sync_item import HIDE, hide_name_of, name_of
from stempelwerk.timesheet_fields import COMPANY, ENTRY_KEY, KIMAI_ID, PROVIDER, parse_kimai_id

SETTINGS = install.SETTINGS
CONNECTION = install.CONNECTION
TOKEN_FIELD = "api_token"  # noqa: S105 -- the name of a field, not a token
LOGS = (install.FETCH_LOG, install.SYNC_LOG)
TITLE = "Stempelwerk migration to 0.4.0"
COMMAND = "bench --site <site> execute stempelwerk.patches.v0_4.connections.execute"
NAME_COMPANY = (
	"bench --site <site> execute frappe.db.set_single_value "
	f"--args \"['{SETTINGS}', 'company', '<company>']\""
)
# How many names of a record that stops the migration its error lists.
NAMED = 10


class Incomplete(Exception):
	"""Something could not be carried over with certainty. Raised, so that the migration stops and nothing stays."""


def execute():
	"""Turn the settings of 0.3.0 into the Kimai connection of their company"""
	install.ensure_fields()
	old = _old_settings()
	if not _pending(old):
		return
	company = _company(old)
	if not company and old.get("company"):
		# Only a command names another one: nobody has the form of the old settings any more.
		_report(
			f"The Kimai settings of 0.3.0 were not migrated: they name the company {old['company']}, which does not "
			"exist. Nothing was changed and nothing is fetched. Make no Kimai Connection by hand. Name the company "
			f"the Timesheets from Kimai belong to: {NAME_COMPANY}\nThen run: {COMMAND}"
		)
		return
	if not company:
		_report(
			"The Kimai settings of 0.3.0 were not migrated: they name no company, and the site has no default "
			"company that exists. Nothing was changed and nothing is fetched. Set the default company in the Global "
			f"Defaults, make no Kimai Connection by hand, and run: {COMMAND}"
		)
		return
	_check_kimai_ids()
	connection = _connection(old, company)
	_fill_timesheets(connection)
	_fill_mappings(connection)
	_fill_notes(connection)
	_fill_logs(connection)
	written = releases.write(
		company,
		{
			doctype: settings_rules.sync_mode(old.get(field))
			for doctype, field in settings_rules.SYNC_SWITCHES.items()
		},
	)
	_move_token(company)
	permissions = _move_permissions()
	_check_nothing_is_left(company)
	_report_counts(company, written, permissions)


def report_leftovers():
	"""Say how to take over the Timesheets of an app that was removed from this site before, called when the app is
	installed. Their entries are known by an id alone, and until a connection has them nothing is exchanged with Kimai
	(stempelwerk.kimai.site.migration_pending)."""
	left = _left()["Timesheet"]
	if left:
		_report(
			f"This site holds {left} Timesheets of a former installation of Stempelwerk. They belong to no Kimai "
			"Connection yet, and nothing is fetched until they do. Set the default company in the Global Defaults, "
			f"make its Kimai Connection to the Kimai they came from, and run: {COMMAND}"
		)


# What the site holds


def _old_settings() -> dict[str, str | None]:
	"""The stored values of the old settings, read as rows, so that it does not matter what became of their DocType. A
	value that was never stored is missing, which counts for the switches (settings_rules.switch_on)."""
	singles = frappe.qb.DocType("Singles")
	return dict(
		frappe.qb.from_(singles).select(singles.field, singles.value).where(singles.doctype == SETTINGS).run()
	)


def _token_stored() -> bool:
	return bool(frappe.db.exists("__Auth", {"doctype": SETTINGS, "name": SETTINGS, "fieldname": TOKEN_FIELD}))


def _pending(old: dict) -> bool:
	"""Whether anything of 0.3.0 waits for its connection: its token, a row, or settings someone filled in on a site
	without any connection. Frappe stores the defaults of a single document when the app is installed (init_singles,
	frappe/installer.py at v16.68.0), the default company among them, so neither a company nor a start date says
	that anybody used the settings."""
	if _token_stored() or any(_left().values()):
		return True
	used = bool((old.get("kimai_url") or "").strip()) or bool(cint(old.get("enabled")))
	return used and not frappe.db.count(CONNECTION)


def _company(old: dict) -> str | None:
	"""The company of the settings, or the default company of the site where they name none. One they name that does not
	exist is not replaced: whose books the rows belong to would be a guess."""
	company = old.get("company") or frappe.db.get_single_value("Global Defaults", "default_company")
	return frappe.db.get_value("Company", company, "name") if company else None


def _empty(field):
	return field.isnull() | (field == "")


def _imported(table):
	"""The Timesheets that came from Kimai, a cancelled one among them, as its id is taken too."""
	return table[KIMAI_ID].isnotnull() & (table[KIMAI_ID] != "")


def _left() -> dict[str, int]:
	"""How many rows of each kind do not belong to a connection yet."""

	def count(doctype: str, fields: tuple[str, ...], only=None) -> int:
		table = frappe.qb.DocType(doctype)
		condition = _empty(table[fields[0]])
		for field in fields[1:]:
			condition |= _empty(table[field])
		if only:
			condition = only(table) & condition
		return frappe.qb.from_(table).select(Count("*")).where(condition).run()[0][0]

	return {
		"Timesheet": count("Timesheet", (PROVIDER, COMPANY, ENTRY_KEY), _imported),
		install.MAPPING: count(install.MAPPING, ("company", "provider", "mapping_key")),
		install.SYNC_ITEM: count(install.SYNC_ITEM, ("company", "provider", "connection_id")),
		**{doctype: count(doctype, ("company", "provider")) for doctype in LOGS},
	}


def _check_kimai_ids():
	"""Every id a key is built from is one the app wrote (timesheet_fields.parse_kimai_id). Any other would give a key no
	fetch ever asks for, and its entry a second Timesheet."""
	timesheet, mapping = frappe.qb.DocType("Timesheet"), frappe.qb.DocType(install.MAPPING)
	imported = (
		frappe.qb.from_(timesheet)
		.select(timesheet.name, timesheet[KIMAI_ID])
		.where(_imported(timesheet))
		.run()
	)
	wrong = [name for name, kimai_id in imported if not _readable(kimai_id)]
	wrong += frappe.qb.from_(mapping).select(mapping.name).where(mapping.kimai_id < 1).run(pluck=True)
	if wrong:
		raise Incomplete(
			f"The Kimai ID of {len(wrong)} records cannot be read, first: {', '.join(wrong[:NAMED])}"
		)


def _readable(kimai_id: str) -> bool:
	try:
		parse_kimai_id(kimai_id)
	except ValueError:
		return False
	return True


# The steps


def _connection(old: dict, company: str):
	"""The connection of the company with the values of the settings, or the one a person made before the migration was
	run by hand, which keeps its values and has to lead to the same Kimai: the ids of the old rows mean nothing in
	another one. Where the settings name no Kimai, as after the app was removed, the one of the connection is it: whoever
	runs this was told so (`report_leftovers`)."""
	if frappe.db.exists(CONNECTION, company):
		doc = frappe.get_doc(CONNECTION, company)
		former = (old.get("kimai_url") or "").strip()
		if former and not keys.same_instance(doc.kimai_url, former):
			raise Incomplete(
				f"The Kimai Connection of {company} does not lead to the Kimai of the old settings. Delete it and "
				f"run: {COMMAND}"
			)
		return doc
	last = frappe.get_all(install.FETCH_LOG, fields=["started", "outcome"], order_by="creation desc", limit=1)
	doc = frappe.get_doc(
		{
			"doctype": CONNECTION,
			"name": company,
			"company": company,
			"provider": keys.KIMAI,
			"enabled": cint(old.get("enabled")),
			"kimai_url": old.get("kimai_url") or None,
			"fetch_interval": old.get("fetch_interval") or settings_rules.DEFAULT_INTERVAL.value,
			"start_date": old.get("start_date") or None,
			"require_employee_mapping": cint(old.get("require_employee_mapping")),
			**{
				field: int(settings_rules.switch_on(old.get(field)))
				for field in (*settings_rules.SWITCHES, *settings_rules.SYNC_ACTIONS)
			},
			**{
				field: int(settings_rules.sync_mode(old.get(field)) is not settings_rules.SyncMode.OFF)
				for field in settings_rules.SYNC_SWITCHES.values()
			},
			"connection_id": frappe.generate_hash(length=10),
			# The scheduler asks here whether the next fetch is due, and 0.3.0 asked the newest record of the log
			# by the time it was written.
			"last_fetch": last[0].started if last else None,
			"last_outcome": last[0].outcome if last else None,
		}
	)
	doc.instance_id = doc._shared_instance() or frappe.generate_hash(length=10)
	doc.db_insert()
	return doc


def _fill_timesheets(connection):
	table = frappe.qb.DocType("Timesheet")
	(
		frappe.qb.update(table)
		.set(table[PROVIDER], keys.KIMAI)
		.set(table[COMPANY], connection.company)
		.set(
			table[ENTRY_KEY],
			Concat(_before_id(keys.entry_key(keys.KIMAI, connection.instance_id, 1)), table[KIMAI_ID]),
		)
		.where(_imported(table) & _empty(table[ENTRY_KEY]))
		.run()
	)


def _fill_mappings(connection):
	"""The rows keep their names; a mapping is found by its connection, kind and id."""
	table = frappe.qb.DocType(install.MAPPING)
	for kind in frappe.get_all(install.MAPPING, pluck="kind", distinct=True, order_by="kind"):
		(
			frappe.qb.update(table)
			.set(table.company, connection.company)
			.set(table.provider, keys.KIMAI)
			.set(
				table.mapping_key,
				Concat(_before_id(keys.mapping_key(connection.connection_id, kind, 1)), table.kimai_id),
			)
			.where((table.kind == kind) & _empty(table.mapping_key))
			.run()
		)


def _before_id(key: str) -> str:
	"""What stands before the id in a key, taken from a key of the id 1, so that stempelwerk.keys alone says how a key
	looks."""
	return key.removesuffix("1")


def _fill_notes(connection):
	"""A note is found by its name, a checksum that holds the connection now, so each gets a new one; under the old one
	the next save of its record would write a second note."""
	table = frappe.qb.DocType(install.SYNC_ITEM)
	notes = (
		frappe.qb.from_(table)
		.select(table.name, table.kind, table.record, table.kimai_id, table.action)
		.where(_empty(table.connection_id))
		.run(as_dict=True)
	)
	for note in notes:
		if note.action == HIDE:
			name = hide_name_of(connection.connection_id, note.kind, note.kimai_id)
		else:
			name = name_of(connection.connection_id, note.kind, note.record)
		(
			frappe.qb.update(table)
			.set(table.name, name)
			.set(table.company, connection.company)
			.set(table.provider, keys.KIMAI)
			.set(table.connection_id, connection.connection_id)
			.where(table.name == note.name)
			.run()
		)


def _fill_logs(connection):
	for doctype in LOGS:
		table = frappe.qb.DocType(doctype)
		(
			frappe.qb.update(table)
			.set(table.company, connection.company)
			.set(table.provider, keys.KIMAI)
			.where(_empty(table.company))
			.run()
		)


def _move_token(company: str):
	"""Hand the token from the store of the settings to that of the connection, and delete the old one once the
	connection answers with it. A connection made by hand keeps the token it was given. The token is in this function
	alone, and no error it raises holds it. The field itself holds asterisks, as Frappe writes them when a document is
	saved (Document._save_passwords, frappe/model/document.py:3518-3538 at v16.68.0)."""
	if not _token_stored():
		return
	# Raises when the site cannot decrypt it, after a restore without its encryption key for example.
	token = get_decrypted_password(SETTINGS, SETTINGS, TOKEN_FIELD)
	if not _held_token(company):
		set_encrypted_password(CONNECTION, company, token, TOKEN_FIELD)
		if _held_token(company) != token:
			raise Incomplete("The API token did not arrive in the Kimai Connection.")
		frappe.db.set_value(CONNECTION, company, TOKEN_FIELD, "*" * len(token), update_modified=False)
	remove_encrypted_password(SETTINGS, SETTINGS, TOKEN_FIELD)
	frappe.db.delete("Singles", {"doctype": SETTINGS, "field": TOKEN_FIELD})


def _move_permissions() -> int:
	"""Hand the permissions a site gave the old settings itself to the connections, and answer how many rows. They take
	the place of the ones in the file, so without them a role the site shut out would be let in again. A site that set
	permissions of the connections already keeps those."""
	rows = frappe.get_all("Custom DocPerm", filters={"parent": SETTINGS}, pluck="name")
	if not rows:
		return 0
	moved = 0 if frappe.db.exists("Custom DocPerm", {"parent": CONNECTION}) else len(rows)
	if moved:
		frappe.db.set_value(
			"Custom DocPerm", {"parent": SETTINGS}, "parent", CONNECTION, update_modified=False
		)
	else:
		frappe.db.delete("Custom DocPerm", {"parent": SETTINGS})
	frappe.clear_cache(doctype=CONNECTION)
	return moved


def _held_token(company: str) -> str | None:
	return get_decrypted_password(CONNECTION, company, TOKEN_FIELD, raise_exception=False)


# The end


def _check_nothing_is_left(company: str):
	left = {what: number for what, number in _left().items() if number}
	if _token_stored():
		left["API token"] = 1
	if hidden := releases.would_be_hidden(company):
		left["records the sync would hide"] = hidden
	if left:
		raise Incomplete(
			"The migration to 0.4.0 left something behind and was taken back: "
			+ ", ".join(f"{what} {number}" for what, number in left.items())
		)


def _report_counts(company: str, written: releases.Written, permissions: int):
	"""Say on the console what the connection holds now, and in the Error Log what a person has to look at, both in
	numbers and without the name of a record."""
	timesheets = frappe.db.count("Timesheet", {COMPANY: company, KIMAI_ID: ["is", "set"]})
	counts = {
		"Timesheets": timesheets,
		"mappings": frappe.db.count(install.MAPPING, {"company": company}),
		"open notes": frappe.db.count(install.SYNC_ITEM, {"company": company}),
		"logs": sum(frappe.db.count(doctype, {"company": company}) for doctype in LOGS),
		**{f"releases of {doctype}": number for doctype, number in written.releases.items()},
	}
	print("Kimai connection migrated: " + ", ".join(f"{what} {number}" for what, number in counts.items()))  # noqa: T201 -- the console of bench migrate
	lines = []
	if permissions:
		lines.append(
			f"Permissions the site had set for the Stempelwerk Settings: {permissions}. They hold for the Kimai "
			"Connections now, which a role can also create and delete. Check them in the Role Permissions Manager."
		)
	if written.foreign_projects:
		lines.append(
			f"Mapped or released projects of other companies: {written.foreign_projects}. A connection imports for one "
			"company: new time on them, and a draft whose entry is still open in Kimai, becomes unmapped, and the sync "
			"leaves these projects as they are in Kimai. Make a second Kimai Connection with the same address for the "
			"company they belong to."
		)
	if written.foreign_employees:
		lines.append(
			f"Mapped employees of other companies: {written.foreign_employees}. Their time becomes unmapped in the "
			"same way."
		)
	if written.restricted_customers:
		lines.append(
			f"Mapped or released customers that are restricted to other companies: {written.restricted_customers}. "
			"Their time becomes unmapped in the same way, and the sync leaves them as they are in Kimai."
		)
	if written.still_shown:
		lines.append(
			f"Sent records Kimai still shows without a release: {written.still_shown}. Their release was taken back in "
			"0.3.0 before Kimai hid them. The sync leaves them as they are; hide them in Kimai, or release them."
		)
	if lines:
		_report("\n\n".join(lines))


def _report(text: str):
	print(text)  # noqa: T201 -- the console of bench migrate
	frappe.log_error(title=TITLE, message=text)
