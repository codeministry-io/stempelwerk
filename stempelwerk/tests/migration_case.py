"""A site as version 0.3.0 left it, for the tests of the migration: the settings in their single document, and rows of
the app without a company, a provider or a key. They are written past the controllers of today, since those would fill
what 0.3.0 did not know. `downgrade` takes what a fetch or a sync of today wrote back to that state, so that the
runs after the migration can be told apart from one that never knew the rows. All data is invented.

Each test runs in one transaction and is rolled back; everything of the app that a site holds is out of sight in it."""

import hashlib
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.password import get_decrypted_password, set_encrypted_password

from stempelwerk import install
from stempelwerk.kimai import site
from stempelwerk.patches.v0_4 import connections
from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import DEFAULT_PERMISSIONS, SYNC_PERMISSIONS, FakeKimai
from stempelwerk.timesheet_fields import (
	COMPANY,
	ENTRY_KEY,
	EXPORT_PENDING,
	EXPORTED_AT,
	KIMAI_ID,
	LAST_SEEN,
	PROVIDER,
	STATE,
)

SETTINGS = install.SETTINGS
CONNECTION = install.CONNECTION
MAPPING = install.MAPPING
NOTE = install.SYNC_ITEM
RELEASE = install.RELEASE
FETCH_LOG = install.FETCH_LOG
SYNC_LOG = install.SYNC_LOG
URL = "https://kimai.example.com"
TOKEN = "invented-token-of-the-old-settings-4f1c"
TICK = "stempelwerk_sync_to_kimai"
TABLES = (CONNECTION, MAPPING, NOTE, RELEASE, FETCH_LOG, SYNC_LOG, "Error Log")


def old_note_name(*parts) -> str:
	"""The name 0.3.0 gave a note: a checksum of the kind and the record, without a connection."""
	return hashlib.sha256("\n".join(str(part) for part in parts).encode()).hexdigest()[:40]


def emptied(doctype: str, *fields: str):
	table = frappe.qb.DocType(doctype)
	query = frappe.qb.update(table)
	for field in fields:
		query = query.set(table[field], None)
	query.run()


class MigrationCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# The column of the tick stays on a site that had 0.3.0; a site that never did gets it here. The statement
		# commits, so it comes before anything a test writes.
		for doctype in ("Customer", "Project", "Activity Type"):
			if not frappe.db.has_column(doctype, TICK):
				frappe.db.commit()
				frappe.db.sql_ddl(
					f"alter table `tab{doctype}` add column `{TICK}` tinyint not null default 0"
				)
				frappe.client_cache.delete_value(f"table_columns::tab{doctype}")

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.company = site_data.company()
		self.other_company = site_data.second_company()
		for doctype in TABLES:
			frappe.db.delete(doctype)
		frappe.db.delete("Singles", {"doctype": SETTINGS})
		for doctype in (SETTINGS, CONNECTION):
			frappe.db.delete("__Auth", {"doctype": doctype})
		emptied("Timesheet", KIMAI_ID, PROVIDER, COMPANY, ENTRY_KEY)
		frappe.db.set_single_value("Global Defaults", "default_company", None)
		self.kimai = FakeKimai(token=TOKEN, base_url=URL, permissions=DEFAULT_PERMISSIONS | SYNC_PERMISSIONS)
		for hook in (
			patch.object(site, "transport", self.kimai.transport()),
			# Nothing the migration writes may start a run.
			patch.object(run, "queue"),
		):
			hook.start()
			self.addCleanup(hook.stop)
		self.queue = run.queue

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		super().tearDown()

	# --- the state of 0.3.0 ---------------------------------------------------------------------------------------

	def settings(self, *, token: str | None = TOKEN, without: tuple[str, ...] = (), **values):
		stored = {
			"enabled": 1,
			"kimai_url": URL,
			"api_token": "*" * len(token) if token else None,
			"fetch_interval": "Every 6 hours",
			"start_date": "2026-11-01",
			"company": self.company,
			"require_employee_mapping": 0,
			"mark_after_import": 1,
			"release_on_delete": 0,
			"sync_customers": "Off",
			"sync_projects": "Off",
			"sync_activity_types": "Off",
			"sync_create": 1,
			"sync_update": 0,
			"sync_hide": 1,
			**values,
		}
		frappe.db.delete("Singles", {"doctype": SETTINGS})
		for field, value in stored.items():
			if field not in without:
				frappe.db.sql(
					"insert into `tabSingles` (`doctype`, `field`, `value`) values (%s, %s, %s)",
					(SETTINGS, field, value),
				)
		frappe.db.delete("__Auth", {"doctype": SETTINGS})
		if token:
			set_encrypted_password(SETTINGS, SETTINGS, token, "api_token")

	def row(self, doctype: str, name: str, **values) -> str:
		"""One row of a table, past every hook."""
		frappe.get_doc({"doctype": doctype, "name": name, **values}).db_insert()
		return name

	def mapping(self, kind: str, kimai_id: int, target: str, *, sent: bool = False, hidden: bool = False):
		doctype = {"Activity": "Activity Type", "User": "Employee"}.get(kind, kind)
		return self.row(
			MAPPING,
			f"{kind}-{kimai_id}",
			kind=kind,
			kimai_id=kimai_id,
			kimai_name=f"Invented {kind}",
			target_doctype=doctype,
			target=target,
			sent_fingerprint="f" * 64 if sent else None,
			hidden_in_kimai=int(hidden),
		)

	def note(self, kind: str, record: str, **values) -> str:
		values = {"kind": kind, "record": record, "action": "Upsert", "state": "Pending", **values}
		return self.row(NOTE, old_note_name(kind, record), **values)

	def hide_note(self, kind: str, record: str, kimai_id: int) -> str:
		name = old_note_name(kind, "Hide", kimai_id)
		return self.row(
			NOTE, name, kind=kind, record=record, kimai_id=kimai_id, action="Hide", state="Pending"
		)

	def timesheet(self, name: str, kimai_id: str, **values) -> str:
		return self.row(
			"Timesheet",
			name,
			**{"company": self.company, "docstatus": 0, KIMAI_ID: kimai_id, STATE: "Mapped", **values},
		)

	def fetch_log(self, name: str, started: str, outcome: str, creation: str | None = None) -> str:
		self.row(FETCH_LOG, name, started=started, finished=started, outcome=outcome)
		frappe.db.set_value(FETCH_LOG, name, "creation", creation or started, update_modified=False)
		return name

	def sync_log(self, name: str) -> str:
		return self.row(SYNC_LOG, name, started="2026-12-20 10:00:00", status="Success")

	def used_site(self):
		"""A site that worked with 0.3.0: every kind of row the app keeps."""
		self.settings()
		self.customer = site_data.customer(name="Migration Test Customer")
		self.project = site_data.project(name="Migration Test Project", customer=self.customer)
		self.activity_type = site_data.activity_type(name="Migration Test Consulting")
		self.employee = site_data.employee(name="Migration Test Person")
		self.mapping("Customer", 100, self.customer)
		self.mapping("Project", 200, self.project)
		self.mapping("Activity", 300, self.activity_type)
		self.mapping("User", 2, self.employee)
		self.timesheet("MIG-TS-1", "1000", **{LAST_SEEN: "2026-12-20 09:00:00"})
		self.timesheet("MIG-TS-2", "1001", docstatus=1, **{EXPORTED_AT: "2026-12-20 09:00:00"})
		self.timesheet("MIG-TS-3", "1002", docstatus=1, **{EXPORT_PENDING: 1})
		self.timesheet("MIG-TS-4", "1003", docstatus=2)
		self.row("Timesheet", "MIG-TS-5", company=self.company)
		self.note("Customer", self.customer, changes=3)
		self.note("Project", self.project, state="Refused", error_code="name_blank")
		self.hide_note("Activity", "Migration Test Deleted", 301)
		self.fetch_log("MIG-LOG-1", "2026-12-20 09:00:00", "Success")
		self.fetch_log("MIG-LOG-2", "2026-12-20 15:00:00", "Partial")
		self.sync_log("MIG-SYNC-1")

	def downgrade(self):
		"""Take the rows of the connection back to the state of 0.3.0, and the connection away."""
		for row in frappe.get_all(MAPPING, fields=["name", "kind", "kimai_id"]):
			frappe.db.sql(
				"update `tabKimai Mapping` set name = %s, company = null, provider = null, mapping_key = null where name = %s",
				(f"{row.kind}-{row.kimai_id}", row.name),
			)
		for row in frappe.get_all(NOTE, fields=["name", "kind", "record", "kimai_id", "action"]):
			parts = (row.kind, "Hide", row.kimai_id) if row.action == "Hide" else (row.kind, row.record)
			frappe.db.sql(
				"update `tabKimai Sync Item` set name = %s, company = null, provider = null, connection_id = null where name = %s",
				(old_note_name(*parts), row.name),
			)
		for doctype in (FETCH_LOG, SYNC_LOG):
			emptied(doctype, "company", "provider")
		emptied("Timesheet", PROVIDER, COMPANY, ENTRY_KEY)
		for doctype in (CONNECTION, RELEASE):
			frappe.db.delete(doctype)
		frappe.db.delete("__Auth", {"doctype": CONNECTION})

	# --- the migration and what it left -----------------------------------------------------------------------------

	def migrate(self):
		connections.execute()

	def connection(self):
		names = frappe.get_all(CONNECTION, pluck="name")
		self.assertEqual(len(names), 1)
		return frappe.get_doc(CONNECTION, names[0])

	def token(self, doctype: str, name: str) -> str | None:
		return get_decrypted_password(doctype, name, "api_token", raise_exception=False)

	def tick(self, doctype: str, name: str, value: int = 1):
		frappe.db.set_value(doctype, name, TICK, value, update_modified=False)

	def released(self) -> set[tuple[str, str]]:
		rows = frappe.get_all(RELEASE, fields=["reference_doctype", "reference_name", "company"])
		self.assertTrue(all(row.company == self.company for row in rows))
		return {(row.reference_doctype, row.reference_name) for row in rows}

	def reports(self) -> list[str]:
		return frappe.get_all("Error Log", pluck="error")

	def everything(self) -> dict[str, list]:
		"""Every row the migration may touch, with the time of its last change."""
		state = {
			doctype: frappe.get_all(doctype, fields=["*"], order_by="name")
			for doctype in (*TABLES, "Timesheet")
		}
		state["Singles"] = frappe.db.sql(
			"select * from `tabSingles` where doctype = %s order by field", SETTINGS, as_dict=True
		)
		state["__Auth"] = frappe.db.sql(
			"select * from `__Auth` where doctype in %s order by doctype",
			((SETTINGS, CONNECTION),),
			as_dict=True,
		)
		return state
