"""Two saves of different records at the same moment do not wait for each other over their notes, and neither
can end the other.

The database of a site runs at REPEATABLE READ, the default of MariaDB, which Frappe does not change for it. There
a read that asks for a lock on a row that does not exist locks the gap the row would stand in, and holds every
insert of another transaction into that gap up until it ends; two transactions that each read so and then insert
end in a deadlock. So the note of a save is written without such a read.

The second save runs here on a connection of its own, in a transaction that is never committed: what the two
sessions do to each other is the database's own answer, and nothing of it stays on the site. All data is invented."""

from unittest.mock import patch

import frappe
from frappe.database import get_db
from frappe.tests import IntegrationTestCase

from stempelwerk.kimai import site
from stempelwerk.sync import hooks
from stempelwerk.tests import site_data

NOTE = "Kimai Sync Item"
FIRST = "Invented Customer Saved In One Session Ltd"
SECOND = "Invented Customer Saved In Another Session Ltd"
# Seconds the insert of this test may wait for a lock before the database gives up, in place of its 50.
PATIENCE = 2


class NoteLockTest(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		# No lock of this transaction is left on the table of the notes.
		frappe.db.rollback()
		# Known to both sessions: the other one would not see a connection this test has not committed.
		self.company = site_data.COMPANY
		known = frappe._dict(
			name=self.company, company=self.company, connection_id="invented-lock", instance_id="i"
		)
		hook = patch.object(site, "connection", lambda company: known)
		hook.start()
		self.addCleanup(hook.stop)
		conf = frappe.conf
		self.other = get_db(
			socket=conf.db_socket,
			host=conf.db_host,
			user=conf.db_user or conf.db_name,
			password=conf.db_password,
			port=conf.db_port,
			cur_db_name=conf.db_name,
		)
		self.addCleanup(self.other.close)
		self.addCleanup(self.other.rollback)
		before = frappe.db.sql("select @@session.innodb_lock_wait_timeout")[0][0]
		frappe.db.sql("set session innodb_lock_wait_timeout = %s", (PATIENCE,))
		self.addCleanup(frappe.db.sql, "set session innodb_lock_wait_timeout = %s", (before,))
		self.addCleanup(frappe.db.rollback)

	def in_the_other_session(self, work, *arguments) -> None:
		"""Run a function of the app on the second connection, in its open transaction."""
		main = frappe.local.db
		frappe.local.db = self.other
		try:
			work(*arguments)
		finally:
			frappe.local.db = main

	def changes(self, record: str):
		return frappe.db.get_value(NOTE, {"kind": "Customer", "record": record}, "changes")

	def test_the_note_of_one_save_does_not_hold_up_the_note_of_another_record(self):
		self.in_the_other_session(hooks.note, self.company, "Customer", FIRST)

		# Raises when the database makes it wait for the other session longer than PATIENCE.
		hooks.note(self.company, "Customer", SECOND)

		self.assertEqual(self.changes(SECOND), 0)
		# The other session has not committed, so this one does not see its note.
		self.assertIsNone(self.changes(FIRST))

	def test_both_sessions_write_their_notes_whichever_comes_first(self):
		hooks.note(self.company, "Customer", SECOND)
		self.in_the_other_session(hooks.note, self.company, "Customer", FIRST)
		hooks.note(self.company, "Customer", SECOND)

		self.assertEqual(self.changes(SECOND), 1)
		self.in_the_other_session(
			lambda: self.assertEqual(frappe.db.get_value(NOTE, {"record": FIRST}, "changes"), 0)
		)

	def test_a_save_counts_on_the_note_it_finds_and_leaves_its_state(self):
		hooks.note(self.company, "Customer", FIRST)
		name = frappe.db.get_value(NOTE, {"kind": "Customer", "record": FIRST}, "name")
		frappe.db.set_value(NOTE, name, {"state": "Refused", "error_code": "name_blank"})

		hooks.note(self.company, "Customer", FIRST)
		hooks.note(self.company, "Customer", FIRST)

		note = frappe.db.get_value(
			NOTE, name, ["state", "error_code", "changes", "action", "owner"], as_dict=True
		)
		self.assertEqual(
			(note.state, note.error_code, note.changes, note.action, note.owner),
			("Refused", "name_blank", 2, "Upsert", "Administrator"),
		)
		self.assertEqual(frappe.db.count(NOTE, {"record": FIRST}), 1)
		self.assertEqual(frappe.get_doc(NOTE, name).record, FIRST)
