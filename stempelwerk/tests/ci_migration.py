"""The migration of a site that 0.3.0 itself filled, from the code of that version to the code at hand, for the CI job.

`fill` runs with the code of 0.3.0 and lets it work against the Kimai of the tests: it fetches, submits, marks, syncs
and leaves behind what a live site has at any moment, an entry whose mark is pending, notes no run took yet, a note
Kimai refused. It keeps what that Kimai holds and what the site holds in a file. After `bench migrate` with the code
at hand, `check` compares the site with that file, then fetches and syncs against the same Kimai and proves that no
Timesheet is made twice or removed and nothing is hidden there. `snapshot` writes every row the migration may touch,
so that two of them around a second migrate show whether it changed one.

This file is run by its path, as `fill` needs the modules of the older version beside it, from the directory sites:
`../env/bin/python <path>/ci_migration.py <site> <step> <file>`. What the steps import from the app comes from the
version that is in the bench at that moment. All data is invented."""

import json
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

TOKEN = "invented-token-of-the-site-before-the-migration-91d2"
URL = "https://kimai.example.com"
SETTINGS = "Stempelwerk Settings"
CONNECTION = "Kimai Connection"
TICK = "stempelwerk_sync_to_kimai"
FOREIGN_COMPANY = "Stempelwerk Migration Second Company"
KEPT = ("users", "customers", "projects", "activities", "entries")
ROWS = ("Kimai Mapping", "Kimai Sync Item", "Kimai Fetch Log", "Kimai Sync Log")


# With the code of 0.3.0


def fill(path: Path) -> None:
	import frappe

	from stempelwerk.kimai import fetch, site
	from stempelwerk.sync import run
	from stempelwerk.tests import site_data
	from stempelwerk.tests.fake_kimai import DEFAULT_PERMISSIONS, SYNC_PERMISSIONS, FakeKimai

	kimai = FakeKimai(token=TOKEN, base_url=URL, permissions=DEFAULT_PERMISSIONS | SYNC_PERMISSIONS)
	site.transport = kimai.transport()
	company = site_data.company()
	foreign_company = _second_company()
	settings = frappe.get_doc(SETTINGS)
	settings.update(
		{
			"enabled": 1,
			"kimai_url": URL,
			"api_token": TOKEN,
			"fetch_interval": "Hourly",
			"start_date": "2026-11-01",
			"company": company,
			"sync_customers": "Released only",
			"sync_projects": "Released only",
			"sync_activity_types": "All",
		}
	)
	settings.save()

	def project(name: str, customer: str | None, company: str) -> str:
		values = {
			"doctype": "Project",
			"project_name": name,
			"company": company,
			"customer": customer,
			TICK: 1,
		}
		return frappe.get_doc(values).insert().name

	# Released, taken along by its project, and waiting without a release.
	released, along, untouched = (site_data.customer(name=f"Migrated Customer {letter}") for letter in "ABC")
	frappe.get_doc("Customer", released).update({TICK: 1}).save()
	projects = [
		project("Migrated Project A", released, company),
		project("Migrated Project B", along, company),
	]
	foreign = project("Migrated Project F", released, foreign_company)
	activity_type = site_data.activity_type(name="Migrated Consulting")
	gone = site_data.activity_type(name="Migrated And Deleted")
	frappe.db.commit()
	run.run_locked()
	assert len(kimai.customers) == 2 and len(kimai.projects) == 3, "0.3.0 did not send what was released"

	user = kimai.add_user("ada.example", alias="Ada Example")
	stranger = kimai.add_user("sam.example")
	_map("User", user, site_data.employee(name="Migrated Person"))
	mapped = {
		"user": user,
		"project": _kimai_id("Project", projects[0]),
		"activity": _kimai_id("Activity", activity_type),
	}
	exported = [kimai.add_entry(**mapped) for _ in range(3)]
	frappe.db.commit()
	fetch.fetch_and_log()
	frappe.get_doc("Timesheet", _timesheet(exported[0])).submit()
	frappe.db.commit()

	# A token that may not mark any more: what is stored from now on stays pending.
	kimai.revoke("edit_export_other_timesheet")
	pending = [
		kimai.add_entry(**mapped),
		kimai.add_entry(**mapped),
		kimai.add_entry(**{**mapped, "user": stranger}),
		kimai.add_entry(**{**mapped, "project": _kimai_id("Project", foreign)}),
	]
	fetch.fetch_and_log()
	frappe.get_doc("Timesheet", _timesheet(pending[0])).submit()

	# What waits for the next run: a new customer, the record of a deleted type to hide, and a refused project.
	waiting = site_data.customer(name="Migrated Customer D")
	refused = project("Migrated Project Without Customer", None, company)
	frappe.db.commit()
	run.run_locked()
	frappe.get_doc("Customer", waiting).update({TICK: 1}).save()
	hidden = _kimai_id("Activity", gone)
	frappe.delete_doc("Activity Type", gone)
	frappe.db.commit()
	states = frappe.get_all("Kimai Sync Item", pluck="state")
	assert sorted(states) == ["Pending", "Pending", "Refused"], states

	kept = {kind: [asdict(record) for record in getattr(kimai, kind).values()] for kind in KEPT}
	_write(
		path,
		{
			"kimai": kept,
			"company": company,
			"released": [
				["Customer", released],
				["Customer", along],
				["Customer", waiting],
				*(["Project", name] for name in (*projects, refused)),
				["Activity Type", activity_type],
			],
			"untouched": untouched,
			"foreign": foreign,
			"to_hide": hidden,
			"timesheets": _timesheets(),
			"rows": {doctype: frappe.db.count(doctype) for doctype in ROWS},
			"mappings": sorted(frappe.get_all("Kimai Mapping", pluck="name")),
			"last": str(
				frappe.get_all("Kimai Fetch Log", pluck="started", order_by="creation desc", limit=1)[0]
			),
		},
	)
	print(f"Filled: {len(_timesheets())} Timesheets, " + ", ".join(f"{d} {frappe.db.count(d)}" for d in ROWS))  # noqa: T201 -- the log of the CI job


def _second_company() -> str:
	"""Made here: the test data of 0.3.0 knows one company."""
	import frappe

	from stempelwerk.tests import site_data

	return (
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": FOREIGN_COMPANY,
				"abbr": "SWM2",
				"country": site_data.COUNTRY,
				"default_currency": site_data.CURRENCY,
				"chart_of_accounts": "Standard",
			}
		)
		.insert()
		.name
	)


def _map(kind: str, kimai_id: int, target: str) -> None:
	import frappe

	frappe.get_doc(
		{"doctype": "Kimai Mapping", "kind": kind, "kimai_id": kimai_id, "target": target}
	).insert()


def _kimai_id(kind: str, target: str) -> int:
	import frappe

	return frappe.db.get_value("Kimai Mapping", {"kind": kind, "target": target}, "kimai_id")


# With either code


def _timesheet(entry_id: int) -> str:
	import frappe

	return frappe.db.get_value("Timesheet", {"stempelwerk_kimai_id": str(entry_id)})


def _timesheets() -> dict[str, list]:
	"""Every imported Timesheet: the entry it came from, whether it is submitted, its hours and its export mark."""
	import frappe

	fields = [
		"name",
		"stempelwerk_kimai_id",
		"docstatus",
		"total_hours",
		"company",
		"stempelwerk_state",
		"stempelwerk_export_pending",
	]
	rows = frappe.get_all(
		"Timesheet", filters={"stempelwerk_kimai_id": ["is", "set"]}, fields=fields, order_by="name"
	)
	return {row.name: [row[field] for field in fields[1:]] for row in rows}


def _write(path: Path, data: object) -> None:
	path.write_text(json.dumps(data, indent=1, sort_keys=True, default=str), encoding="utf-8")


def snapshot(path: Path) -> None:
	"""Every row the migration may touch. The passwords are encrypted there, and those of a test site."""
	import frappe

	tables = [*ROWS, CONNECTION, "Stempelwerk Release", "Timesheet", "Error Log"]
	rows = {doctype: frappe.get_all(doctype, fields=["*"], order_by="name") for doctype in tables}
	rows["Singles"] = frappe.db.sql(
		"select `field`, `value` from `tabSingles` where doctype = %s order by `field`", SETTINGS
	)
	rows["__Auth"] = frappe.db.sql(
		"select * from `__Auth` where doctype in %s order by doctype", ((SETTINGS, CONNECTION),)
	)
	_write(path, rows)


# With the code at hand, after the migration


def check(path: Path) -> None:
	import frappe

	from stempelwerk import keys
	from stempelwerk.kimai import fetch, site
	from stempelwerk.sync import run

	before = json.loads(path.read_text(encoding="utf-8"))
	company = before["company"]
	(doc,) = (frappe.get_doc(CONNECTION, name) for name in frappe.get_all(CONNECTION, pluck="name"))
	assert doc.name == company and doc.enabled and doc.kimai_url == URL
	assert doc.get_password("api_token") == TOKEN, "the connection does not hold the token"
	assert not frappe.db.exists("__Auth", {"doctype": SETTINGS}), "the old token is still stored"
	assert str(doc.last_fetch) == before["last"], "the last fetch was not carried over"

	assert _timesheets() == before["timesheets"], "a Timesheet changed"
	for doctype in ROWS:
		assert frappe.db.count(doctype, {"company": company}) == before["rows"][doctype], doctype
		assert frappe.db.count(doctype) == before["rows"][doctype], doctype
	assert sorted(frappe.get_all("Kimai Mapping", pluck="name")) == before["mappings"]
	stored = frappe.get_all(
		"Timesheet",
		filters={"stempelwerk_company": company},
		fields=["stempelwerk_kimai_id as id", "stempelwerk_entry_key as entry_key"],
	)
	assert len(stored) == len(before["timesheets"])
	for row in stored:
		assert row.entry_key == keys.entry_key("Kimai", doc.instance_id, int(row.id))
	indexes = {
		row.Key_name: row.Non_unique for row in frappe.db.sql("show index from tabTimesheet", as_dict=True)
	}
	assert "stempelwerk_kimai_id" not in indexes, "the Kimai ID is still unique"
	assert indexes["stempelwerk_entry_key"] == 0, "the entry key is not unique"

	releases = frappe.get_all(
		"Stempelwerk Release", filters={"company": company}, fields=["reference_doctype", "reference_name"]
	)
	assert sorted([row.reference_doctype, row.reference_name] for row in releases) == sorted(
		before["released"]
	)
	reports = frappe.get_all(
		"Error Log", filters={"method": ["like", "Stempelwerk migration%"]}, pluck="error"
	)
	assert len(reports) == 1 and "projects of other companies: 1" in reports[0], reports

	kimai = _kimai(before["kimai"])
	site.transport = kimai.transport()
	shown = _shown(kimai)
	run.note_drift(company)
	run.run_locked(company)
	# The one record hidden is the one 0.3.0 was asked to hide, whose type was deleted.
	assert shown - _shown(kimai) == {("activities", before["to_hide"])}, "the sync hid something"
	assert len(kimai.customers) == len(before["kimai"]["customers"]) + 1, (
		"the waiting customer was not sent once"
	)
	for kind in ("projects", "activities"):
		assert len(getattr(kimai, kind)) == len(before["kimai"][kind]), f"{kind} were created twice"
	sent = len(_writes(kimai))
	run.note_drift(company)
	run.run_locked(company)
	assert len(_writes(kimai)) == sent, "a second run of the sync sent something"

	(user,) = frappe.get_all("Kimai Mapping", filters={"kind": "User"}, pluck="kimai_id")
	(activity,) = frappe.get_all("Kimai Mapping", filters={"kind": "Activity"}, pluck="kimai_id")
	new = kimai.add_entry(user=user, project=before["kimai"]["projects"][0]["id"], activity=activity)
	for _ in range(2):
		fetch.fetch_and_log(company)
	after = _timesheets()
	assert set(before["timesheets"]) <= set(after), "a Timesheet was removed"
	assert len(after) == len(before["timesheets"]) + 1 and _timesheet(new), (
		"an entry was imported twice or not at all"
	)
	assert after[_timesheet(new)][4] == "Mapped", "the mappings are not read any more"
	assert len({row[0] for row in after.values()}) == len(after), "two Timesheets share an entry"
	for name, row in before["timesheets"].items():
		assert after[name][:3] == row[:3], f"{name} changed"
	assert not [name for name, row in after.items() if row[-1]], "an export mark is still pending"
	assert all(entry.exported for entry in kimai.entries.values()), "an entry was not marked"
	print(  # noqa: T201 -- the log of the CI job
		f"Checked: {len(before['timesheets'])} Timesheets kept, 1 made, 0 removed; {len(releases)} releases; "
		f"{sent} records sent to Kimai, none hidden besides the deleted one"
	)


def _kimai(kept: dict):
	"""The Kimai 0.3.0 worked with, as it was, with a token that may mark again."""
	from stempelwerk.tests import fake_kimai

	kimai = fake_kimai.FakeKimai(
		token=TOKEN,
		base_url=URL,
		permissions=fake_kimai.DEFAULT_PERMISSIONS | fake_kimai.SYNC_PERMISSIONS,
	)
	kinds = zip(KEPT, ("User", "Customer", "Project", "Activity", "Entry"), strict=True)
	for kind, name in kinds:
		records = {}
		for values in kept[kind]:
			for field in ("begin", "end", "modified_at"):
				if values.get(field):
					values[field] = datetime.fromisoformat(values[field])
			if "tags" in values:
				values["tags"] = tuple(values["tags"])
			records[values["id"]] = getattr(fake_kimai, name)(**values)
		setattr(kimai, kind, records)
		counted = {"activities": "activity", "entries": "entry"}.get(kind, kind.removesuffix("s"))
		kimai._next_id[counted] = max(records) + 1
	# The fake places an entry after those it built before; two at one time would overlap.
	kimai._entries_built = len(kimai.entries)
	return kimai


def _shown(kimai) -> set[tuple[str, int]]:
	return {
		(kind, record.id)
		for kind in ("customers", "projects", "activities")
		for record in getattr(kimai, kind).values()
		if record.visible
	}


def _writes(kimai) -> list:
	return [request for request in kimai.requests if request.method != "GET"]


STEPS = {"fill": fill, "snapshot": snapshot, "check": check}


def main(site: str, step: str, path: str) -> None:
	import frappe

	frappe.init(site)
	frappe.connect()
	try:
		# The hooks in the cache may be those of the other version.
		frappe.clear_cache()
		frappe.set_user("Administrator")
		STEPS[step](Path(path))
		frappe.db.commit()
	finally:
		frappe.destroy()


if __name__ == "__main__":
	main(*sys.argv[1:])
