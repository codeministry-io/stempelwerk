"""The switches of the fields of a project, the period, the hours and the numbers: off for a new connection and for one
that is older than they are, and switched on by one function of the server alone. A form, the REST API and an import
save the document itself, which refuses to switch one on, because the fields of Kimai are overwritten and emptied from
then on and a person has to see beforehand which. Switching one off needs no such look. All data is invented."""

import json
from unittest.mock import patch

import frappe
from frappe import client
from frappe.desk.form.save import savedocs

from stempelwerk import settings_rules
from stempelwerk.kimai import site
from stempelwerk.kimai.client import Call, ErrorCode, KimaiClient, KimaiError
from stempelwerk.mapping import site as mapping_site
from stempelwerk.stempelwerk.doctype.kimai_connection import kimai_connection
from stempelwerk.sync.project_fields import Group
from stempelwerk.tests.two_connections import IDS, TwoConnectionsCase

CONNECTION = "Kimai Connection"
MAPPING = "Kimai Mapping"
NOTE = "Kimai Sync Item"
RELEASE = "Stempelwerk Release"
SWITCHES = ("sync_project_period", "sync_project_hours", "sync_project_numbers")
OFF = dict.fromkeys(SWITCHES, 0)
SENT = "a" * 64


class ProjectFieldSwitchesTest(TwoConnectionsCase):
	def setUp(self):
		super().setUp()
		frappe.db.delete(NOTE)
		frappe.db.delete(RELEASE)
		self.change(self.a, sync_projects=1)

	def stored(self, side=None) -> dict:
		return dict(frappe.db.get_value(CONNECTION, (side or self.a).company, SWITCHES, as_dict=True))

	def switched_on(self, group: Group, side=None) -> int:
		return kimai_connection.switch_project_fields_on((side or self.a).company, group)

	def assert_refused(self, save):
		with self.assertRaises(frappe.ValidationError) as refused:
			save()
		self.assertIn("shows first what changes in Kimai", str(refused.exception))
		frappe.clear_messages()

	def release(self, side, project: str):
		frappe.get_doc(
			{
				"doctype": RELEASE,
				"company": side.company,
				"reference_doctype": "Project",
				"reference_name": project,
			}
		).insert()

	def sent(self, side, kind: str = "Project") -> str | None:
		return frappe.db.get_value(
			MAPPING, {"company": side.company, "kind": kind}, "sent_fields_fingerprint"
		)

	def test_a_new_connection_has_all_three_off(self):
		self.assertEqual(self.stored(), OFF)
		self.assertEqual(site.project_field_groups(self.a.company), frozenset())

	def test_the_rules_name_the_switch_of_every_group(self):
		self.assertEqual(
			dict(settings_rules.PROJECT_FIELD_SWITCHES), {group.value: group.switch for group in Group}
		)
		self.assertEqual(tuple(settings_rules.PROJECT_FIELD_SWITCHES.values()), SWITCHES)

	def test_a_connection_that_is_older_than_the_switches_has_all_three_off(self):
		"""A migrate adds the columns, and the rows that are there take the default of the column."""
		columns = {
			row.COLUMN_NAME: (row.COLUMN_DEFAULT, row.IS_NULLABLE)
			for row in frappe.db.sql(
				"""select COLUMN_NAME, COLUMN_DEFAULT, IS_NULLABLE from information_schema.COLUMNS
				where TABLE_SCHEMA = database() and TABLE_NAME = 'tabKimai Connection' and COLUMN_NAME in %s""",
				(SWITCHES,),
				as_dict=True,
			)
		}
		self.assertEqual(columns, dict.fromkeys(SWITCHES, ("0", "NO")))
		frappe.db.sql(
			"insert into `tabKimai Connection` (name, company, connection_id) values (%s, %s, %s)",
			("Invented Older Company", "Invented Older Company", "inventedid"),
		)
		older = frappe.db.get_value(CONNECTION, "Invented Older Company", SWITCHES, as_dict=True)
		self.assertEqual(dict(older), OFF)
		self.assertEqual(site.project_field_groups("Invented Older Company"), frozenset())

	def test_a_save_of_the_form_cannot_switch_one_on(self):
		for fieldname in SWITCHES:
			with self.subTest(switch=fieldname):
				form = client.get(CONNECTION, self.a.company)
				form[fieldname] = 1
				self.assert_refused(lambda form=form: savedocs(json.dumps(form, default=str), "Save"))
		self.assertEqual(self.stored(), OFF)

	def test_the_api_cannot_switch_one_on(self):
		for fieldname in SWITCHES:
			for value in (1, "1", True, 2):
				with self.subTest(switch=fieldname, value=value):
					self.assert_refused(
						lambda fieldname=fieldname, value=value: client.set_value(
							CONNECTION, self.a.company, fieldname, value
						)
					)
		self.assertEqual(self.stored(), OFF)

	def test_a_new_connection_cannot_bring_one_along(self):
		frappe.delete_doc(CONNECTION, self.b.company, force=True, ignore_on_trash=True)
		for fieldname in SWITCHES:
			with self.subTest(switch=fieldname):
				self.assert_refused(
					lambda fieldname=fieldname: client.insert(
						{"doctype": CONNECTION, "company": self.b.company, fieldname: 1}
					)
				)
		self.assertFalse(frappe.db.exists(CONNECTION, self.b.company))

	def test_an_import_cannot_switch_one_on(self):
		"""The importer saves each row as a document with this flag set (importer.py of Data Import)."""
		frappe.flags.in_import = True
		self.addCleanup(frappe.flags.pop, "in_import", None)
		for fieldname in SWITCHES:
			with self.subTest(switch=fieldname):
				self.assert_refused(lambda fieldname=fieldname: self.change(self.a, **{fieldname: 1}))
		self.assertEqual(self.stored(), OFF)

	def test_the_flags_a_request_sends_along_open_nothing(self):
		form = client.get(CONNECTION, self.a.company)
		form.update({"sync_project_period": 1, "flags": {kimai_connection.SWITCHING: 1}})
		self.assert_refused(lambda: client.save(form))

	def test_the_function_of_the_server_switches_one_on_and_no_other(self):
		for group in Group:
			with self.subTest(group=group):
				self.switched_on(group)
				self.assertEqual(self.stored(), {**OFF, group.switch: 1})
				self.assertEqual(site.project_field_groups(self.a.company), {group})
				self.assertEqual(self.stored(self.b), OFF)
				# The way is closed again behind it.
				for other in SWITCHES:
					if other != group.switch:
						self.assert_refused(lambda other=other: self.change(self.a, **{other: 1}))
				kimai_connection.switch_project_fields_off(self.a.company, group)
				self.assertEqual(self.stored(), OFF)
				self.assert_refused(lambda group=group: self.change(self.a, **{group.switch: 1}))

	def test_one_that_is_on_stays_on_with_every_other_save(self):
		self.switched_on(Group.HOURS)
		self.change(self.a, fetch_interval="Daily", sync_project_hours=1)
		self.assertEqual(self.stored(), {**OFF, "sync_project_hours": 1})

	def test_a_plain_save_switches_one_off(self):
		self.switched_on(Group.PERIOD)
		client.set_value(CONNECTION, self.a.company, "sync_project_period", 0)
		self.assertEqual(self.stored(), OFF)

	def test_switching_off_says_whether_it_was_on_and_does_nothing_twice(self):
		self.switched_on(Group.PERIOD)
		self.assertTrue(kimai_connection.switch_project_fields_off(self.a.company, Group.PERIOD))
		self.assertFalse(kimai_connection.switch_project_fields_off(self.a.company, Group.PERIOD))

	def test_none_goes_on_while_the_connection_sends_no_projects(self):
		self.change(self.a, sync_projects=0)
		with self.assertRaises(frappe.ValidationError) as refused:
			self.switched_on(Group.PERIOD)
		self.assertIn("Sync released projects", str(refused.exception))
		self.assertEqual(self.stored(), OFF)

	def test_a_refused_save_leaves_the_way_closed(self):
		self.change(self.a, sync_projects=0)
		with self.assertRaises(frappe.ValidationError):
			self.switched_on(Group.PERIOD)
		frappe.clear_messages()
		self.change(self.a, sync_projects=1)
		self.assert_refused(lambda: self.change(self.a, sync_project_period=1))

	def test_switching_on_plans_every_mapped_project_of_the_connection_anew(self):
		"""Also when the group is on already: what a person confirmed is held against Kimai again."""
		for before in ("off", "on"):
			with self.subTest(before=before):
				for side in self.sides:
					self.release(side, side.project) if before == "off" else None
					mapping_site.note_fields_sent(side.company, IDS["project"], SENT)
				frappe.db.delete(NOTE)
				self.assertEqual(self.switched_on(Group.PERIOD), 1)
				self.assertEqual((self.sent(self.a), self.sent(self.b)), (None, SENT))
				self.assertEqual(
					frappe.get_all(NOTE, fields=["company", "kind", "record"]),
					[{"company": self.a.company, "kind": "Project", "record": self.a.project}],
				)

	def test_an_unused_connection_that_goes_to_another_kimai_has_all_three_off(self):
		"""What a person confirmed was said about the former Kimai; the same Kimai under another spelling keeps them."""
		for group in Group:
			self.switched_on(group)
		on = dict.fromkeys(SWITCHES, 1)
		self.change(self.a, kimai_url=f"{self.a.url}/")
		self.assertEqual(self.stored(), on)
		frappe.db.delete(MAPPING, {"company": self.a.company})
		frappe.clear_messages()

		self.change(self.a, kimai_url=self.b.url, api_token=self.b.token, kimai_customers=[])

		self.assertEqual(self.stored(), OFF)
		self.assertIn("switched off", str(frappe.get_message_log()))
		self.assert_refused(lambda: self.change(self.a, sync_project_period=1))

	def all_on(self) -> None:
		self.change(self.b, sync_projects=1)
		for side in self.sides:
			for group in Group:
				self.switched_on(group, side)

	def name_mapped_customer(self, name: str | None) -> None:
		"""The name the mapping of the customer holds, which a mapping made by hand on the page lacks."""
		frappe.db.set_value(MAPPING, {"company": self.a.company, "kind": "Customer"}, "kimai_name", name)

	def move(self) -> None:
		"""The Kimai of the first connection answers under a new address from now on, and the connection moves there."""
		self.a.kimai.base_url, self.a.kimai.token = "https://time.example.com", "invented-token-of-the-move"
		frappe.clear_messages()
		doc = frappe.get_doc(CONNECTION, self.a.company)
		doc.move_address(self.a.kimai.base_url, self.a.kimai.token)
		self.assertEqual(frappe.db.get_value(CONNECTION, self.a.company, "kimai_url"), self.a.kimai.base_url)

	def test_a_move_to_a_kimai_that_knows_a_mapped_customer_keeps_them_on(self):
		self.all_on()
		self.name_mapped_customer(self.a.kimai.customers[IDS["customer"]].name)
		self.move()
		self.assertEqual(self.stored(), dict.fromkeys(SWITCHES, 1))
		self.assertNotIn("switched off", str(frappe.get_message_log()))

	def test_a_move_to_a_kimai_nothing_proves_to_be_the_same_switches_them_off_and_says_so(self):
		name = self.a.kimai.customers[IDS["customer"]].name
		refused = KimaiError(ErrorCode.PERMISSION_MISSING, call=Call.CUSTOMERS)
		cases = {
			"a mapped customer without a name": lambda: self.name_mapped_customer(None),
			"a token that may not list customers": lambda: self.name_mapped_customer(name),
			"no mapped customer": lambda: frappe.db.delete(
				MAPPING, {"company": self.a.company, "kind": "Customer"}
			),
		}
		self.all_on()
		for case, prepare in cases.items():
			with self.subTest(case=case):
				frappe.db.savepoint("invented_case")
				address, token = self.a.kimai.base_url, self.a.kimai.token
				prepare()
				customers = (
					patch.object(KimaiClient, "customers", side_effect=refused)
					if "token" in case
					else patch.object(KimaiClient, "customers", KimaiClient.customers)
				)
				with customers:
					self.move()
				self.assertEqual(self.stored(), OFF)
				self.assertEqual(self.stored(self.b), dict.fromkeys(SWITCHES, 1))
				self.assertIn("switched off", str(frappe.get_message_log()))
				self.assert_refused(lambda: self.change(self.a, sync_project_period=1))
			frappe.db.rollback(save_point="invented_case")
			self.a.kimai.base_url, self.a.kimai.token = address, token

	def test_what_was_sent_counts_no_more_where_nothing_proves_the_kimai_to_be_the_same(self):
		"""Every value of a project is held against the Kimai there once a group goes on again, switched on now or not."""
		sent = "created;taken=1;waiting=number;owed=number;numbers=1;off.period=2"
		mine = {"company": self.a.company, "kind": "Project"}
		name = self.a.kimai.customers[IDS["customer"]].name
		for known, kept in ((name, sent), (None, None)):
			with self.subTest(known=known):
				frappe.db.set_value(MAPPING, {"kind": "Project"}, "sent_fields_fingerprint", sent)
				self.name_mapped_customer(known)
				# Each case moves from the first address.
				frappe.db.set_value(CONNECTION, self.a.company, "kimai_url", self.a.url)
				self.move()
				self.assertEqual(frappe.db.get_value(MAPPING, mine, "sent_fields_fingerprint"), kept)
				self.assertEqual(self.sent(self.b), sent)
		frappe.db.set_value(MAPPING, mine, "sent_fields_fingerprint", sent)
		frappe.db.set_value(CONNECTION, self.a.company, "kimai_url", None)
		self.change(self.a, kimai_url=self.a.kimai.base_url, api_token=self.a.kimai.token)
		self.assertIsNone(frappe.db.get_value(MAPPING, mine, "sent_fields_fingerprint"))

	def test_a_move_that_has_nothing_to_switch_off_says_nothing_of_it(self):
		self.move()
		self.assertNotIn("switched off", str(frappe.get_message_log()))

	def test_a_new_token_for_the_same_address_keeps_them_on(self):
		self.all_on()
		self.a.kimai.token = "invented-token-renewed"
		frappe.get_doc(CONNECTION, self.a.company).move_address(f"{self.a.url}/api", self.a.kimai.token)
		self.assertEqual(self.stored(), dict.fromkeys(SWITCHES, 1))

	def test_an_address_named_for_the_first_time_is_judged_like_a_move(self):
		"""A connection with mappings may lack its address, as after a migration of settings without one."""
		name = self.a.kimai.customers[IDS["customer"]].name
		self.all_on()
		for known, left in ((name, 1), (None, 0)):
			with self.subTest(known=known):
				self.name_mapped_customer(known)
				frappe.db.set_value(CONNECTION, self.a.company, "kimai_url", None)
				self.change(self.a, kimai_url=self.a.url, api_token=self.a.token)
				self.assertEqual(self.stored(), dict.fromkeys(SWITCHES, left))

	def test_switching_off_notes_nothing(self):
		self.release(self.a, self.a.project)
		self.switched_on(Group.PERIOD)
		frappe.db.delete(NOTE)
		kimai_connection.switch_project_fields_off(self.a.company, Group.PERIOD)
		self.assertEqual(frappe.db.count(NOTE), 0)
