"""Removing the app takes the field "Sync to Kimai" off Customer, Project and Activity Type, and an install or a
migrate brings it back, and the test that shows it leaves nothing committed on the site.

What is run are the two functions the hooks of the app call, `install.remove_fields` (after_uninstall) and
`install.ensure_fields` (after_install and after_migrate), with the real definitions of the three fields and on the
real DocTypes of the site. The registry is narrowed to these three for the length of the test, so the fields of
Timesheet, which hold the Kimai ids of the site, are left alone; both functions work the registry whatever it holds
(stempelwerk/tests/test_install.py).

Why nothing is committed. Frappe commits after it brought the table of a DocType in line with its fields
(`updatedb`, frappe/database/mariadb/database.py at v16.61.0, called for each DocType by create_custom_fields), and
a statement that alters a table commits by itself on MariaDB. The first is held back here, as test_install.py holds
back the commit of after_uninstall. The second does not happen: Frappe keeps the column of a deleted custom field,
so making the field anew finds its column and alters nothing. The test does not take that on trust: a second
connection to the database, which sees only what is committed, looks for a row the test wrote before the round
trip, and for the three fields while they are gone in the transaction of the test.

Not shown here: `bench uninstall-app` and `bench migrate` themselves, which call these functions through the hooks
(test_install.py for the hooks, stempelwerk/tests/ci.py for the site after the real removal), and the first
creation of the column on a site that never had it, which the installed test site itself stands for."""

from unittest import mock

import frappe
from frappe.database import get_db
from frappe.tests import IntegrationTestCase

from stempelwerk import install
from stempelwerk.sync import fields

FIELD = fields.FIELD
DOCTYPES = tuple(fields.FIELDS)
# A row of the test's own in the table of the single DocTypes, under a DocType that does not exist.
CANARY = "Stempelwerk Test Canary"


class SyncFieldsRoundTripTest(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		conf = frappe.conf
		self.committed = get_db(
			socket=conf.db_socket,
			host=conf.db_host,
			user=conf.db_user or conf.db_name,
			password=conf.db_password,
			port=conf.db_port,
			cur_db_name=conf.db_name,
		)
		self.addCleanup(self.committed.close)
		# Should the round trip commit after all, the row of the test does not stay on the site.
		self.addCleanup(self.remove_a_committed_canary)
		self.addCleanup(self.restore)

	def restore(self) -> None:
		frappe.db.rollback()
		for doctype in DOCTYPES:
			frappe.clear_cache(doctype=doctype)

	def remove_a_committed_canary(self) -> None:
		self.committed.rollback()
		if self.committed.sql("select count(*) from `tabSingles` where `doctype` = %s", CANARY)[0][0]:
			self.committed.sql("delete from `tabSingles` where `doctype` = %s", CANARY)
			self.committed.commit()

	def seen_committed(self, query: str, *values) -> int:
		"""A count as a connection of its own reads it at this moment: what is committed, and nothing else."""
		self.committed.rollback()
		return self.committed.sql(query, values)[0][0]

	def committed_fields(self) -> int:
		return self.seen_committed(
			"select count(*) from `tabCustom Field` where `fieldname` = %s and `dt` in %s", FIELD, DOCTYPES
		)

	def on_the_site(self) -> list[tuple[bool, bool]]:
		"""Per DocType: whether its form has the field, and whether the Custom Field exists."""
		return [
			(
				frappe.get_meta(doctype).get_field(FIELD) is not None,
				bool(frappe.db.exists("Custom Field", {"dt": doctype, "fieldname": FIELD})),
			)
			for doctype in DOCTYPES
		]

	def test_removal_takes_the_three_fields_away_and_an_install_brings_them_back_and_nothing_is_committed(
		self,
	):
		self.assertEqual(DOCTYPES, ("Customer", "Project", "Activity Type"))
		self.assertEqual(self.on_the_site(), [(True, True)] * 3)
		self.assertEqual(self.committed_fields(), 3)
		frappe.db.sql(
			"insert into `tabSingles` (`doctype`, `field`, `value`) values (%s, 'written', '1')", CANARY
		)

		with (
			mock.patch.object(frappe.local.db, "commit") as held_back,
			mock.patch.object(install, "CUSTOM_FIELDS", dict(fields.FIELDS)),
		):
			install.remove_fields()

			self.assertEqual(self.on_the_site(), [(False, False)] * 3)
			self.assertEqual(install.remaining(), [])
			# Frappe keeps the column of a deleted custom field, and with it what was ticked.
			self.assertEqual([frappe.db.has_column(doctype, FIELD) for doctype in DOCTYPES], [True] * 3)
			# Gone in the transaction of the test only: the site still holds the three.
			self.assertEqual(self.committed_fields(), 3)

			install.ensure_fields()

			self.assertEqual(self.on_the_site(), [(True, True)] * 3)
			self.assertEqual(install.remaining(), [f"{doctype}-{FIELD}" for doctype in DOCTYPES])
			for doctype in DOCTYPES:
				with self.subTest(doctype=doctype):
					made = frappe.get_doc("Custom Field", {"dt": doctype, "fieldname": FIELD})
					(definition,) = fields.FIELDS[doctype]
					self.assertEqual(made.module, install.MODULE)
					self.assertEqual(
						{name: str(made.get(name)) for name in definition},
						{name: str(value) for name, value in definition.items()},
					)
			# The commits Frappe makes after it looked at each table, and no other, were held back.
			self.assertEqual(held_back.call_count, len(DOCTYPES))

		# Nothing the test wrote is committed: not its own row, and no second set of fields.
		self.assertEqual(
			self.seen_committed("select count(*) from `tabSingles` where `doctype` = %s", CANARY), 0
		)
		self.assertEqual(self.committed_fields(), 3)
		frappe.db.rollback()
		for doctype in DOCTYPES:
			frappe.clear_cache(doctype=doctype)
		self.assertEqual(self.on_the_site(), [(True, True)] * 3)
		self.assertEqual(frappe.db.count("Singles", {"doctype": CANARY}), 0)
