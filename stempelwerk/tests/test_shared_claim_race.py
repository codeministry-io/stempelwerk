"""The sync of one company names a customer of a shared Kimai in its list at the moment a person names the same one in
the list of the other company: it ends in one list at most, whoever comes first, and neither a lock nor a deadlock
ends the run.

The save of the person runs on a connection of its own. What the two sessions see of each other is the answer of the
database, so the records of this test are committed and taken away again. All data is invented."""

import threading
from unittest.mock import patch

import frappe
from frappe.database import get_db

from stempelwerk.kimai import site
from stempelwerk.kimai.client import KimaiClient
from stempelwerk.mapping import site as mapping_site
from stempelwerk.sync import hooks, run
from stempelwerk.tests import site_data
from stempelwerk.tests.shared_connections import SharedKimaiCase

NAME = "Invented Customer Two Lists Want Ltd"
CONNECTION = "Kimai Connection"
ITEM = "Kimai Sync Item"
OF_THE_COMPANIES = ("Kimai Mapping", "Stempelwerk Release", ITEM, "Kimai Sync Log")
RECORDS = ("Project", "Employee", "Customer", "Activity Type")
# Seconds a session may wait for a lock before the database gives up, in place of its 50.
PATIENCE = 2


class SharedClaimRaceTest(SharedKimaiCase):
	# Whether a locking read of a row that changed since the transaction began is an error (innodb_snapshot_isolation),
	# which is the default of newer versions of MariaDB, or answers the row as it is now.
	snapshot_isolation = 1

	def setUp(self):
		held = {doctype: set(frappe.get_all(doctype, pluck="name")) for doctype in RECORDS}
		self.addCleanup(self.clear, held)
		super().setUp()
		self.change(self.a, sync_customers=1)
		self.customer = site_data.customer(NAME)
		self.release(self.a, "Customer", self.customer)
		frappe.db.delete(ITEM, {"company": self.a.company})
		hooks.note(self.a.company, "Customer", self.customer)
		self.wanted = self.kimai.add_customer(NAME)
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
		self.addCleanup(frappe.db.sql, "set session innodb_lock_wait_timeout = %s", (before,))
		for session in (frappe.local.db, self.other):
			session.sql("set session innodb_lock_wait_timeout = %s", (PATIENCE,))
		if frappe.db.sql("show variables like 'innodb_snapshot_isolation'"):
			before = frappe.db.sql("select @@session.innodb_snapshot_isolation")[0][0]
			self.addCleanup(frappe.db.sql, "set session innodb_snapshot_isolation = %s", (before,))
			for session in (frappe.local.db, self.other):
				session.sql("set session innodb_snapshot_isolation = %s", (self.snapshot_isolation,))
		hook = patch.object(run, "_commit", lambda: frappe.db.commit())
		hook.start()
		self.addCleanup(hook.stop)
		frappe.db.commit()

	def clear(self, held: dict[str, set[str]]) -> None:
		frappe.db.rollback()
		companies = ["in", [side.company for side in self.sides]]
		for doctype in OF_THE_COMPANIES:
			frappe.db.delete(doctype, {"company": companies})
		for doctype in ("Kimai Connection Customer", "Kimai Sync Log Detail"):
			frappe.db.delete(doctype, {"parenttype": ["in", [CONNECTION, "Kimai Sync Log"]]})
		frappe.db.delete(CONNECTION, {"name": companies})
		frappe.db.delete("__Auth", {"doctype": CONNECTION})
		for doctype, names in held.items():
			for name in set(frappe.get_all(doctype, pluck="name")) - names:
				frappe.delete_doc(doctype, name, force=True, ignore_permissions=True, delete_permanently=True)
		frappe.db.delete(ITEM, {"company": companies})
		frappe.db.commit()

	def in_the_other_session(self, work, *arguments, **values):
		main = frappe.local.db
		frappe.local.db = self.other
		try:
			return work(*arguments, **values)
		finally:
			frappe.local.db = main

	def the_person_saves(self) -> None:
		"""The other company names the customer as well, in the form of its connection."""
		self.change(self.b, kimai_customers=self.rows(self.b.kimai_customer, self.wanted))

	def lists(self) -> list[bool]:
		frappe.db.rollback()
		return [self.wanted in self.listed(side) for side in self.sides]

	def before(self, function: str, work):
		"""Do something at the moment the run calls a function of the mapping."""
		real, done = getattr(mapping_site, function), []

		def called(*arguments, **values):
			if not done:
				done.append(True)
				work()
			return real(*arguments, **values)

		return patch.object(mapping_site, function, called)

	def assert_left_for_the_next_run(self, result) -> None:
		self.assertIsNone(result.stopped)
		self.assertEqual(
			[(one.result, one.code) for one in result.outcomes], [("failed", "customer_contested")]
		)
		self.assertEqual(self.mapped(self.a, "Customer", self.customer), [])
		self.assertEqual(
			frappe.get_all(ITEM, {"company": self.a.company}, ["record", "state"]),
			[{"record": self.customer, "state": "Pending"}],
		)

	def assert_the_next_run_makes_one_of_its_own(self) -> None:
		result = self.sync(self.a)
		self.assertEqual([one.result for one in result.outcomes], ["created"])
		((mine,), theirs) = (self.mapped(self.a, "Customer", self.customer), self.listed(self.b))
		self.assertIn(mine, self.listed(self.a))
		self.assertNotIn(mine, theirs)
		self.assertEqual(self.lists(), [False, True])

	def test_a_customer_the_other_company_named_since_the_run_looked_is_left_to_it(self):
		def saved():
			self.in_the_other_session(self.the_person_saves)
			self.other.commit()

		with self.before("write_synced", saved):
			result = self.sync(self.a)

		self.assertEqual(self.lists(), [False, True])
		self.assert_left_for_the_next_run(result)
		self.assert_the_next_run_makes_one_of_its_own()

	def test_a_save_under_way_is_not_waited_for_and_wins(self):
		with self.before("write_synced", lambda: self.in_the_other_session(self.the_person_saves)):
			result = self.sync(self.a)
		self.other.commit()

		self.assertEqual(self.lists(), [False, True])
		self.assert_left_for_the_next_run(result)
		self.assert_the_next_run_makes_one_of_its_own()

	def test_a_save_that_comes_after_the_claim_waits_for_it_and_is_refused(self):
		# What the other session saw at its start is older than the claim.
		self.in_the_other_session(lambda: self.assertNotIn(self.wanted, self.listed(self.a)))
		waited = []

		def saves():
			try:
				self.in_the_other_session(self.the_person_saves)
			except frappe.QueryTimeoutError:
				waited.append(True)

		with self.before("note_sent", saves):
			result = self.sync(self.a)

		self.assertEqual(waited, [True])
		self.assertEqual([one.result for one in result.outcomes], ["adopted"])
		# Refused with the sentence, or sent back by the database for what it saw before (innodb_snapshot_isolation).
		with self.assertRaises((frappe.ValidationError, frappe.QueryDeadlockError)):
			self.in_the_other_session(self.the_person_saves)
		self.other.rollback()
		with self.assertRaisesRegex(frappe.ValidationError, "already belong to another connection"):
			self.in_the_other_session(self.the_person_saves)
		self.other.rollback()
		self.assertEqual(self.lists(), [True, False])

	def with_a_save_during(self, method: str, call: str) -> list[str]:
		"""Save both connections in the other session while Kimai answers a call of the run, and answer the names of
		those that met a lock."""
		held_up, inner = [], site.transport

		def saves(request):
			asked = (request.method, request.url.split("/api/")[1].split("/")[0])
			if asked == (method, call) and not held_up:
				held_up.append("asked")
				for side in self.sides:
					try:
						self.in_the_other_session(self.change, side, fetch_interval="Daily")
					except frappe.QueryTimeoutError, frappe.QueryDeadlockError:
						held_up.append(side.company)
					self.other.commit()
			return inner(request)

		with patch.object(site, "transport", saves):
			self.results = self.sync(self.a)
		return held_up

	def test_a_customer_sent_ahead_of_its_project_holds_up_no_save_of_a_connection(self):
		for title, kimai_holds_it in (("taken over", True), ("created", False)):
			with self.subTest(title):
				customer = site_data.customer(f"Invented Customer {title} Ahead Ltd")
				if kimai_holds_it:
					self.kimai.add_customer(customer)
				project = site_data.project(
					f"Invented Project {title}", customer=customer, company=self.a.company
				)
				self.change(self.a, sync_projects=1)
				self.release(self.a, "Customer", customer)
				self.release(self.a, "Project", project)
				frappe.db.delete(ITEM, {"company": self.a.company})
				hooks.note(self.a.company, "Project", project)
				frappe.db.commit()

				self.assertEqual(self.with_a_save_during("POST", "projects"), ["asked"])

				self.assertEqual([one.code for one in self.results.outcomes if one.result == "failed"], [])
				self.assertEqual(len(self.mapped(self.a, "Project", project)), 1)
				frappe.db.rollback()

	def test_a_customer_shown_when_it_is_taken_over_holds_up_no_save_of_a_connection(self):
		self.kimai.customers[self.wanted].visible = False

		self.assertEqual(self.with_a_save_during("PATCH", "customers"), ["asked"])

		self.assertEqual([one.result for one in self.results.outcomes], ["adopted"])
		self.assertTrue(self.kimai.customers[self.wanted].visible)

	def test_a_customer_sent_ahead_is_told_when_its_project_fails(self):
		"""Kimai holds the customer and the site keeps its mapping, whatever becomes of the project."""
		customer = site_data.customer("Invented Customer Told Ahead Ltd")
		project = site_data.project("Invented Project That Fails", customer=customer, company=self.a.company)
		self.change(self.a, sync_projects=1)
		self.release(self.a, "Customer", customer)
		self.release(self.a, "Project", project)
		frappe.db.delete(ITEM, {"company": self.a.company})
		hooks.note(self.a.company, "Project", project)
		frappe.db.commit()

		with patch.object(KimaiClient, "create_project", side_effect=RuntimeError("invented")):
			result = self.sync(self.a)

		self.assertEqual(
			[(one.kind, one.result) for one in result.outcomes],
			[("Customer", "created"), ("Project", "failed")],
		)
		self.assertEqual(len(self.mapped(self.a, "Customer", customer)), 1)

	def test_a_hidden_customer_taken_over_ahead_is_told_when_its_project_or_its_show_fails(self):
		for number, call in enumerate(("create_project", "set_customer_visible")):
			with self.subTest(call):
				name = f"Invented Hidden Customer {number} Ltd"
				kimai_id = self.kimai.add_customer(name, visible=False)
				customer = site_data.customer(name)
				project = site_data.project(
					f"Invented Project Of Hidden {number}", customer=customer, company=self.a.company
				)
				self.change(self.a, sync_projects=1)
				self.release(self.a, "Customer", customer)
				self.release(self.a, "Project", project)
				frappe.db.delete(ITEM, {"company": self.a.company})
				hooks.note(self.a.company, "Project", project)
				frappe.db.commit()

				with patch.object(KimaiClient, call, side_effect=RuntimeError("invented")):
					result = self.sync(self.a)

				self.assertEqual(
					[(one.kind, one.result) for one in result.outcomes],
					[("Customer", "adopted"), ("Project", "failed")],
				)
				self.assertEqual(self.mapped(self.a, "Customer", customer), [kimai_id])
				hidden = frappe.db.get_value(
					"Kimai Mapping",
					{"company": self.a.company, "kind": "Customer", "target": customer},
					"hidden_in_kimai",
				)
				self.assertEqual(bool(hidden), not self.kimai.customers[kimai_id].visible)
				frappe.db.rollback()

	def test_a_deadlock_the_run_loses_ends_one_record_and_not_the_run(self):
		"""The database takes the whole transaction of the loser back, and its savepoints with it."""
		locked = "select name from tabCompany where name = %s for update"
		first, second = ((locked, (side.company,)) for side in self.sides)
		# The one that holds fewer locks loses.
		self.other.sql("select name from tabDocField for update")
		self.other.sql(*second)
		waits = threading.Thread(target=lambda: self.other._cursor.execute(*first))

		def meets(state, note):
			frappe.db.sql(*first)
			waits.start()
			waits.join(0.5)
			self.assertTrue(waits.is_alive())
			frappe.db.sql(*second)

		with patch.object(run, "_work", meets):
			result = self.sync(self.a)
		waits.join()
		self.other.rollback()

		self.assertIsNone(result.stopped)
		self.assertEqual(
			[(one.result, one.code) for one in result.outcomes], [("failed", "unexpected_error")]
		)
		self.assertEqual([one.result for one in self.sync(self.a).outcomes], ["adopted"])
		self.assertEqual(self.lists(), [True, False])


class SharedClaimRaceWithoutSnapshotIsolationTest(SharedClaimRaceTest):
	snapshot_isolation = 0
