"""A field of a project that cannot go to Kimai is named once in the sync log, with its project, the reason and what
helps, and keeps nothing else away: neither the project nor its other fields. All data is invented."""

import dataclasses
import re
from datetime import date
from unittest.mock import patch
from zoneinfo import ZoneInfo

import frappe

from stempelwerk.kimai.client import ErrorCode, KimaiClient, KimaiError
from stempelwerk.sync import reconcile, run
from stempelwerk.sync.project_fields import Group
from stempelwerk.tests.project_fields_case import ProjectFieldsCase
from stempelwerk.tests.release_case import NOTE

END = date(2027, 1, 31)
HOURS = "stempelwerk_hours_budget"


class SyncProjectFieldsRefusedTest(ProjectFieldsCase):
	def setUp(self):
		super().setUp()
		self.save(self.a.project, expected_end_date=END, **{HOURS: 10})

	def order(self, po_no: str) -> str:
		doc = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"name": f"Invented Order {frappe.generate_hash(length=6)}",
				"company": self.a.company,
				"customer": self.a.customer,
				"docstatus": 1,
				"po_no": po_no,
				"po_date": date(2026, 11, 30),
			}
		)
		doc.db_insert()
		return doc.name

	def numbered(self, number: str) -> str:
		"""A released project of this very number, with an end."""
		project = frappe.get_doc(
			{
				"doctype": "Project",
				"project_name": f"Invented Project {frappe.generate_hash(length=6)}",
				"company": self.a.company,
				"customer": self.a.customer,
				"expected_end_date": END,
			}
		).insert(set_name=number)
		self.assertEqual(project.name, number)
		self.release(self.a, "Project", number)
		return number

	def told(self, result, *words: str, code: str, project: str | None = None) -> None:
		"""One failure of this project with this code, whose sentence names the field and what helps."""
		found = self.failures([result])
		self.assertEqual([(one.record, one.code) for one in found], [(project or self.a.project, code)])
		for word in words:
			self.assertIn(word, found[0].text)

	def quiet(self, *, notes: int = 1) -> None:
		"""Neither a save without a change nor the runs after it send or report anything."""
		for _ in range(2):
			self.forget_requests()
			self.save(self.a.project)
			result = self.run_a()
			self.assertEqual(self.failures([result]), [])
			self.assertFalse(result.worth_a_record)
			self.assertEqual(self.bodies, [])
			# At most the list, and that once.
			self.assertLessEqual(len(self.a.kimai.requests), 1)
			self.assertEqual(frappe.db.count(NOTE), notes)

	def test_hours_without_the_right_wait_and_go_once_the_token_has_it(self):
		self.a.kimai.permissions.discard("time_project")
		self.on(Group.PERIOD, Group.HOURS)
		self.save(self.a.project, project_name="Invented Renamed Project")

		result = self.run_a()

		self.assertEqual((self.held().name, self.held().end), ("Invented Renamed Project", END))
		self.assertEqual((result.updated, result.failed), (1, 1))
		self.told(result, "hours budget", "time_project", code="time_right_missing")
		self.quiet()

		self.a.kimai.permissions.add("time_project")
		result = self.run_a()

		self.assertEqual(self.held().time_budget, 36000)
		self.assertEqual((result.updated, result.failed), (1, 0))
		self.assertEqual(frappe.db.count(NOTE), 0)

	def test_a_new_project_goes_without_the_hours_its_token_may_not_set(self):
		self.a.kimai.permissions.discard("time_project")
		self.on(Group.PERIOD, Group.HOURS)
		self.run_a()
		project = self.new_project("Invented New Project", expected_end_date=END, **{HOURS: 5})

		result = self.run_a()

		self.assertEqual(self.held(project).end, END)
		self.assertEqual((result.created, result.updated, result.failed), (1, 0, 1))
		self.told(result, code="time_right_missing", project=project)

	def test_a_number_that_is_taken_waits_and_goes_once_it_is_free(self):
		other = self.a.kimai.add_project("Invented Other Project", number=self.a.project.lower())
		self.on(Group.PERIOD, Group.NUMBERS)

		result = self.run_a()

		self.assertEqual((self.held().number, self.held().end), (None, END))
		self.assertEqual((result.updated, result.failed), (1, 1))
		self.told(result, "number of the project", code="number_taken")
		self.quiet()

		self.a.kimai.project(other).number = "K-1"
		result = self.run_a()

		self.assertEqual(self.held().number, self.a.project)
		self.assertEqual((result.updated, result.failed), (1, 0))
		self.assertEqual(frappe.db.count(NOTE), 0)

	def test_a_number_that_is_taken_arrives_where_kimai_allows_duplicates(self):
		self.a.kimai.duplicate_numbers = True
		self.a.kimai.add_project("Invented Other Project", number=self.a.project)
		self.on(Group.PERIOD, Group.NUMBERS)
		new = self.new_project("Invented New Project", expected_end_date=END)
		self.a.kimai.add_project("Invented Third Project", number=new)

		result = self.run_a()

		self.assertEqual(result.failed, 0)
		for project in (self.a.project, new):
			self.assertEqual((self.held(project).number, self.held(project).end), (project, END))
		self.quiet(notes=0)

	def test_kimai_is_asked_once_for_a_number_that_is_taken(self):
		self.a.kimai.add_project("Invented Other Project", number=self.a.project)
		self.on(Group.PERIOD, Group.NUMBERS)

		self.told(self.run_a(), "number of the project", code="number_taken")

		self.assertEqual([body.get("number") for body in self.named()], [None, self.a.project])
		self.assertEqual(self.held().end, END)
		self.quiet()
		# A change of another field sends that one alone and tells the number no second time.
		self.save(self.a.project, expected_end_date=date(2027, 2, 28))
		self.forget_requests()
		result = self.run_a()
		self.assertEqual((result.updated, result.failed), (1, 0))
		self.assertEqual([body.get("number") for body in self.named()], [None])

	def test_a_number_an_earlier_version_never_sent_goes_once(self):
		self.a.kimai.add_project("Invented Other Project", number=self.a.project)
		self.on(Group.NUMBERS)
		self.run_a()
		mapping = {"company": self.a.company, "kind": "Project", "target": self.a.project}
		stored = frappe.db.get_value("Kimai Mapping", mapping, "sent_fields_fingerprint")
		self.assertRegex(stored, "taken=[0-9a-f]+;")
		frappe.db.set_value(
			"Kimai Mapping", mapping, "sent_fields_fingerprint", re.sub("taken=[0-9a-f]+;", "", stored)
		)
		self.a.kimai.duplicate_numbers = True

		self.assertEqual(self.run_a().failed, 0)

		self.assertEqual(self.held().number, self.a.project)
		self.assertEqual(frappe.db.count(NOTE), 0)

	def test_a_number_the_run_itself_set_free_is_free(self):
		self.on(Group.NUMBERS)
		self.a.kimai.project(self.mapped_id()).number = "ZNV-1"
		# Worked after the project that gives the number up, as the runs go by the name.
		project = self.numbered("ZNV-1")

		result = self.run_a()

		self.assertEqual((self.held().number, self.held(project).number), (self.a.project, "ZNV-1"))
		self.assertEqual(result.failed, 0)

	def test_a_number_that_does_not_fit_keeps_the_rest_moving(self):
		self.on(Group.PERIOD, Group.NUMBERS)
		self.run_a()
		for number, code, words in (
			("INV-2026-0001", "number_too_long", ("number of the project", "10 characters")),
			("INV=1", "number_characters", ("number of the project", "<, >")),
		):
			with self.subTest(number):
				project = self.numbered(number)

				result = self.run_a()

				self.assertEqual((self.held(project).number, self.held(project).end), (None, END))
				self.assertEqual((result.created, result.failed), (1, 1))
				self.told(result, *words, code=code, project=project)
				self.assertEqual(self.failures([self.run_a()]), [])

	def test_an_order_number_that_is_too_long_goes_once_it_is_shorter(self):
		order = self.order("INV-" + "7" * 47)
		self.save(self.a.project, sales_order=order)
		self.on(Group.PERIOD, Group.NUMBERS)

		result = self.run_a()

		held = self.held()
		self.assertEqual(
			(held.order_number, held.order_date, held.number, held.end),
			(None, date(2026, 11, 30), self.a.project, END),
		)
		self.told(result, "order number", "50 characters", code="order_number_too_long")
		self.quiet()

		frappe.db.set_value("Sales Order", order, "po_no", "INV-" + "7" * 46)
		self.save(self.a.project)
		self.assertEqual(self.run_a().failed, 0)
		self.assertEqual(self.held().order_number, "INV-" + "7" * 46)
		self.assertEqual(frappe.db.count(NOTE), 0)

	def test_a_period_that_ends_before_it_starts_and_hours_beyond_kimai_are_told(self):
		self.on(Group.PERIOD, Group.HOURS)
		self.run_a()
		frappe.db.set_value("Project", self.a.project, {"expected_start_date": date(2027, 5, 1), HOURS: 20})
		self.sync_note()

		result = self.run_a()

		self.assertEqual((self.held().start, self.held().end), (None, END))
		self.assertEqual(self.held().time_budget, 72000)
		self.told(result, "start", "end", code="end_before_start")

		frappe.db.set_value("Project", self.a.project, {"expected_start_date": None, HOURS: 596001})
		self.sync_note()
		result = self.run_a()

		self.assertEqual(self.held().time_budget, 72000)
		self.told(result, "hours budget", "596000", code="hours_out_of_range")

	def sync_note(self) -> None:
		"""A value written past the save of the project, noted as a comparison would."""
		run.sync_hooks.note_for(self.a.company, "Project", self.a.project)

	def test_a_refusal_no_rule_foresaw_is_told_with_the_words_of_kimai(self):
		# A project the user of the token does not see has the number.
		hidden = self.a.kimai.add_project("Invented Unseen Project", number=self.a.project)
		self.on(Group.PERIOD, Group.HOURS, Group.NUMBERS)
		projects = KimaiClient.projects

		def seen(client):
			return tuple(one for one in projects(client) if one.id != hidden)

		with patch.object(KimaiClient, "projects", seen):
			result = self.run_a()

			self.assertEqual(
				(self.held().end, self.held().time_budget, self.held().number), (END, 36000, None)
			)
			self.assertEqual((result.updated, result.failed), (1, 1))
			self.told(result, "number of the project", "already used", code="project_field_refused")
			self.quiet()

			# Another change goes, and the number is tried with it.
			self.save(self.a.project, expected_end_date=date(2027, 2, 28))
			self.run_a()
			self.assertEqual(self.held().end, date(2027, 2, 28))

	def test_the_dates_kimai_refuses_together_are_told_together_and_once(self):
		self.save(self.a.project, expected_start_date=date(2026, 12, 1))
		self.on(Group.PERIOD, Group.HOURS)
		change = KimaiClient.change_project_fields

		def refused(client, project_id, fields):
			if "end" in fields:
				raise KimaiError(
					ErrorCode.RECORD_REFUSED, status=400, detail="end: an invented reason", fields=("end",)
				)
			return change(client, project_id, fields)

		with patch.object(KimaiClient, "change_project_fields", refused):
			result = self.run_a()

		self.assertEqual((self.held().end, self.held().time_budget), (None, 36000))
		self.told(result, "the start, the end", "an invented reason", code="project_field_refused")
		self.quiet()

	def test_a_value_kimai_answers_otherwise_is_told_and_not_sent_again(self):
		self.on(Group.PERIOD)
		change = KimaiClient.change_project_fields

		def shifted(client, project_id, fields):
			return dataclasses.replace(change(client, project_id, fields), end=date(2027, 1, 30))

		with patch.object(KimaiClient, "change_project_fields", shifted):
			result = self.run_a()

		self.assertEqual((result.updated, result.failed), (1, 1))
		self.told(result, "the end", code="project_field_not_stored")
		self.quiet()

	def test_a_value_kimai_did_not_store_of_a_project_the_sync_created_goes_once_it_is_corrected(self):
		self.on(Group.PERIOD)
		self.run_a()
		self.change(self.a, sync_update=0)
		project = self.new_project("Invented New Project", expected_end_date=END)
		change = KimaiClient.change_project_fields

		def without_the_end(client, project_id, fields):
			fields = {name: value for name, value in fields.items() if name != "end"}
			return change(client, project_id, fields) if fields else client.projects()[-1]

		with patch.object(KimaiClient, "change_project_fields", without_the_end):
			self.told(self.run_a(), "the end", code="project_field_not_stored", project=project)
			self.assertIsNone(self.held(project).end)
		for _ in range(2):
			self.forget_requests()
			self.assertEqual((self.run_a().failed, self.bodies), (0, []))

		self.save(project, expected_end_date=date(2027, 2, 28))
		self.assertEqual(self.run_a().failed, 0)
		self.assertEqual(self.held(project).end, date(2027, 2, 28))

		# It is there now, so the next change waits like any other.
		self.save(project, expected_end_date=date(2027, 3, 31))
		self.told(self.run_a(), code="project_fields_switched_off", project=project)
		self.assertEqual(self.held(project).end, date(2027, 2, 28))

	def test_a_project_with_several_such_fields_fails_once_and_names_each(self):
		self.a.kimai.permissions.discard("time_project")
		project = self.numbered("INV-2026-0002")
		self.save(project, sales_order=self.order("7" * 51), **{HOURS: 3})
		self.on(*Group)

		result = run.run_locked(self.a.company)

		log = frappe.get_last_doc("Kimai Sync Log")
		rows = [(row.record, row.error_code) for row in log.details if row.record == project]
		self.assertEqual(
			sorted(rows),
			[
				(project, "number_too_long"),
				(project, "order_number_too_long"),
				(project, "time_right_missing"),
			],
		)
		self.assertTrue(all(row.text for row in log.details))
		# The other project lacks its hours alone.
		self.assertEqual((result.created, result.updated, result.failed), (1, 1, 2))
		self.assertEqual((log.records_failed, log.details_omitted), (2, 0))

	def test_a_change_of_another_field_does_not_tell_the_same_again(self):
		self.a.kimai.permissions.discard("time_project")
		self.on(Group.PERIOD, Group.HOURS)
		self.run_a()

		self.save(self.a.project, expected_end_date=date(2027, 2, 28))
		result = self.run_a()

		self.assertEqual(self.held().end, date(2027, 2, 28))
		self.assertEqual((result.updated, result.failed), (1, 0))

		self.save(self.a.project, **{HOURS: 11})
		self.told(self.run_a(), code="time_right_missing")

	def test_a_waiting_field_outlives_a_refusal_of_the_project_itself(self):
		self.a.kimai.permissions.discard("time_project")
		self.on(Group.HOURS)
		self.run_a()
		self.save(self.a.project, project_name="Invented = Project")
		self.told(self.run_a(), code="name_forbidden_character")

		self.save(self.a.project, project_name="Invented Project Again")
		self.run_a()
		self.a.kimai.permissions.add("time_project")
		self.run_a()

		self.assertEqual((self.held().name, self.held().time_budget), ("Invented Project Again", 36000))

	def test_a_field_of_a_group_that_was_switched_off_is_not_waited_for(self):
		self.a.kimai.permissions.discard("time_project")
		self.on(Group.PERIOD, Group.HOURS)
		self.run_a()
		self.off(Group.HOURS)

		result = self.run_a()

		self.assertEqual((result.updated, result.failed, frappe.db.count(NOTE)), (0, 0, 0))

	def test_the_order_of_another_company_goes_nowhere_and_is_told_without_its_values(self):
		order = self.order("INV-FOREIGN")
		frappe.db.set_value("Sales Order", order, "company", self.b.company)
		theirs = self.a.kimai.project(self.mapped_id())
		theirs.order_number = "BY-HAND"
		self.save(self.a.project, sales_order=order)
		self.on(Group.PERIOD, Group.NUMBERS)

		result = self.run_a()

		held = self.held()
		self.assertEqual((held.order_number, held.order_date), ("BY-HAND", None))
		self.assertEqual((held.number, held.end), (self.a.project, END))
		self.told(result, "another company", code="order_of_other_company")
		self.assertNotIn("INV-FOREIGN", repr((self.bodies, result)))
		self.quiet()

		self.save(self.a.project, sales_order=None)
		self.assertEqual(self.run_a().failed, 0)
		self.assertIsNone(self.held().order_number)

	def test_a_number_that_became_free_goes_alone_and_leaves_what_was_changed_in_kimai(self):
		other = self.a.kimai.add_project("Invented Other Project", number=self.a.project)
		self.on(*Group)
		self.run_a()
		theirs = self.a.kimai.project(self.mapped_id())
		theirs.time_budget, theirs.end = 60, None
		self.a.kimai.project(other).number = None
		self.forget_requests()

		result = self.run_a()

		held = self.held()
		self.assertEqual((held.number, held.time_budget, held.end), (self.a.project, 60, None))
		self.assertEqual(self.named(), [{"number": self.a.project}])
		self.assertEqual((result.updated, result.failed, frappe.db.count(NOTE)), (1, 0, 0))

	def test_switching_the_group_of_a_waiting_field_off_leaves_what_was_changed_in_kimai(self):
		self.a.kimai.add_project("Invented Other Project", number=self.a.project)
		self.on(*Group)
		self.run_a()
		theirs = self.a.kimai.project(self.mapped_id())
		theirs.time_budget, theirs.end = 60, None
		kept = self.held()
		self.off(Group.NUMBERS)
		self.forget_requests()

		self.run_a()
		self.save(self.a.project)
		run.note_drift(self.a.company)
		self.run_a()

		self.assertEqual(self.held(), kept)
		self.assertEqual((self.bodies, frappe.db.count(NOTE)), ([], 0))

	def test_a_field_that_still_waits_does_so_after_another_group_was_switched_off(self):
		self.a.kimai.permissions.discard("time_project")
		self.on(Group.PERIOD, Group.HOURS)
		self.run_a()
		self.a.kimai.project(self.mapped_id()).end = None
		self.off(Group.PERIOD)
		self.assertEqual(self.failures([self.run_a()]), [])

		self.a.kimai.permissions.add("time_project")
		self.run_a()

		self.assertEqual((self.held().time_budget, self.held().end), (36000, None))
		self.assertEqual(frappe.db.count(NOTE), 0)

	def test_a_project_the_sync_created_gets_its_fields_later_with_change_in_kimai_off(self):
		self.on(Group.PERIOD, Group.NUMBERS)
		self.run_a()
		self.change(self.a, sync_update=0)
		project = self.new_project("Invented New Project", expected_end_date=END)
		self.a.kimai.add_project("Invented Other Project", number=project)
		outage = KimaiError(ErrorCode.UNREACHABLE)
		with patch.object(KimaiClient, "change_project_fields", side_effect=outage):
			self.assertEqual(self.run_a().created, 1)
		self.assertIsNone(self.held(project).end)

		result = self.run_a()

		self.assertEqual(self.held(project).end, END)
		self.told(result, code="number_taken", project=project)

		# What waited since the create still belongs to it, and what changed after it does not.
		other = next(one for one in self.a.kimai.projects.values() if one.number == project)
		other.number = None
		self.assertEqual(self.run_a().failed, 0)
		self.assertEqual(self.held(project).number, project)
		self.save(project, expected_end_date=date(2027, 2, 28))
		self.told(self.run_a(), code="project_fields_switched_off", project=project)
		self.assertEqual(self.held(project).end, END)

	def test_a_corrected_value_of_a_project_the_sync_created_goes_with_change_in_kimai_off(self):
		self.on(Group.PERIOD, Group.HOURS)
		self.run_a()
		self.change(self.a, sync_update=0)
		project = self.new_project(
			"Invented New Project",
			expected_start_date=date(2027, 3, 1),
			expected_end_date=date(2027, 3, 31),
			**{HOURS: 3},
		)
		# Past the save, which ERPNext refuses for such a period.
		frappe.db.set_value("Project", project, "expected_end_date", date(2027, 2, 1))
		self.told(self.run_a(), code="end_before_start", project=project)
		self.assertEqual((self.held(project).start, self.held(project).time_budget), (None, 10800))
		self.a.kimai.client().change_project_fields(self.held(project).id, {"timeBudget": 7200})

		self.save(project, expected_end_date=date(2027, 4, 30))
		result = self.run_a()

		held = self.held(project)
		self.assertEqual((held.start, held.end), (date(2027, 3, 1), date(2027, 4, 30)))
		self.assertEqual((result.updated, result.failed), (1, 0))
		# The hours were sent with the create, so what a person made of them in Kimai since stays.
		self.assertEqual(held.time_budget, 7200)
		self.save(project, expected_end_date=date(2027, 5, 31))
		self.told(self.run_a(), code="project_fields_switched_off", project=project)
		self.assertEqual(self.held(project).end, date(2027, 4, 30))

	def test_a_value_sent_before_waits_beside_a_corrected_one_with_change_in_kimai_off(self):
		"""Both stand in one group: the order number never went, the order date did."""
		self.on(Group.NUMBERS)
		self.run_a()
		self.change(self.a, sync_update=0)
		order = self.order("INV-" + "7" * 47)
		project = self.new_project("Invented New Project", sales_order=order)
		self.told(self.run_a(), code="order_number_too_long", project=project)
		self.assertEqual(self.held(project).order_date, date(2026, 11, 30))

		frappe.db.set_value("Sales Order", order, {"po_no": "INV-7", "po_date": date(2026, 12, 15)})
		self.save(project)
		self.told(self.run_a(), code="project_fields_switched_off", project=project)

		self.assertEqual(
			(self.held(project).order_number, self.held(project).order_date), ("INV-7", date(2026, 11, 30))
		)
		self.forget_requests()
		self.assertEqual((self.run_a().failed, self.bodies), (0, []))
		self.change(self.a, sync_update=1)
		self.assertEqual(self.run_a().failed, 0)
		self.assertEqual(self.held(project).order_date, date(2026, 12, 15))
		self.assertEqual(frappe.db.count(NOTE, {"record": project}), 0)

	def test_a_value_that_waits_is_told_once_while_another_one_is_still_held_back(self):
		self.on(Group.PERIOD, Group.NUMBERS)
		self.run_a()
		self.change(self.a, sync_update=0)
		order = self.order("INV-" + "7" * 47)
		project = self.new_project("Invented New Project", sales_order=order, expected_end_date=END)
		self.told(self.run_a(), code="order_number_too_long", project=project)

		self.save(project, expected_end_date=date(2027, 5, 31))
		result = self.run_a()
		self.assertEqual(
			sorted(one.code for one in self.failures([result])),
			["order_number_too_long", "project_fields_switched_off"],
		)
		self.forget_requests()
		self.assertEqual((self.run_a().failed, self.bodies), (0, []))

		frappe.db.set_value("Sales Order", order, "po_no", "INV-7")
		self.save(project)
		self.run_a()
		self.assertEqual((self.held(project).order_number, self.held(project).end), ("INV-7", END))

	def test_the_hours_a_created_project_is_owed_go_with_their_type(self):
		"""The project had no hours when they could not go, so nothing was said of a budget per month then."""
		self.on(Group.HOURS)
		self.run_a()
		self.change(self.a, sync_update=0)
		self.a.kimai.permissions.discard("time_project")
		project = self.new_project("Invented New Project")
		self.told(self.run_a(), code="time_right_missing", project=project)

		self.a.kimai.permissions.add("time_project")
		self.save(project, **{HOURS: 3, "stempelwerk_hours_monthly": 1})
		self.assertEqual(self.run_a().failed, 0)

		self.assertEqual((self.held(project).time_budget, self.held(project).budget_type), (10800, "month"))

	def test_a_field_kimai_refused_is_not_sent_again_beside_one_that_waits_for_the_switch(self):
		self.on(Group.PERIOD, Group.NUMBERS)
		self.run_a()
		self.change(self.a, sync_update=0)
		order = self.order("INV-7")
		project = self.new_project("Invented New Project", sales_order=order)
		hidden = self.a.kimai.add_project("Invented Hidden Project", number=project)
		projects = KimaiClient.projects

		def without_the_hidden_one(client):
			return tuple(one for one in projects(client) if one.id != hidden)

		with patch.object(KimaiClient, "projects", without_the_hidden_one):
			self.told(self.run_a(), code="project_field_refused", project=project)
			frappe.db.set_value("Sales Order", order, "po_date", date(2026, 12, 15))
			self.save(project)
			self.assertEqual(
				sorted(one.code for one in self.failures([self.run_a()])),
				["project_field_refused", "project_fields_switched_off"],
			)
			for _ in range(2):
				self.forget_requests()
				self.assertEqual((self.run_a().failed, self.bodies), (0, []))

			# The next change in ERPNext tries it once more.
			self.a.kimai.project(hidden).number = None
			frappe.db.set_value("Sales Order", order, "po_date", date(2026, 12, 16))
			self.save(project)
			self.run_a()

			self.assertEqual(self.held(project).number, project)
			self.assertEqual(self.held(project).order_date, date(2026, 11, 30))

	def test_what_is_owed_outlives_switching_its_group_off_and_on(self):
		self.on(Group.PERIOD, Group.NUMBERS)
		self.run_a()
		self.change(self.a, sync_update=0)
		project = self.new_project("Invented New Project", expected_start_date=date(2027, 3, 1))
		frappe.db.set_value("Project", project, "expected_end_date", date(2027, 2, 1))
		self.told(self.run_a(), code="end_before_start", project=project)

		self.off(Group.PERIOD)
		self.save(project, expected_end_date=date(2027, 4, 30))
		self.run_a()
		self.assertIsNone(self.held(project).end)
		self.on(Group.PERIOD)
		self.assertEqual(self.run_a().failed, 0)

		self.assertEqual(
			(self.held(project).start, self.held(project).end), (date(2027, 3, 1), date(2027, 4, 30))
		)

	def test_what_was_sent_stays_as_it_is_in_kimai_after_switching_its_group_off_and_on(self):
		self.on(Group.PERIOD, Group.NUMBERS)
		self.run_a()
		self.change(self.a, sync_update=0)
		order = self.order("INV-" + "7" * 47)
		project = self.new_project("Invented New Project", sales_order=order, expected_end_date=END)
		self.told(self.run_a(), code="order_number_too_long", project=project)
		theirs = date(2027, 6, 30)
		self.a.kimai.client().change_project_fields(self.held(project).id, {"end": theirs})

		self.off(Group.PERIOD)
		self.save(project)
		self.run_a()
		self.on(Group.PERIOD)
		self.run_a()

		self.assertEqual(self.held(project).end, theirs)

	def test_switching_one_group_on_forgets_nothing_of_another_that_is_off(self):
		self.on(Group.PERIOD, Group.NUMBERS)
		self.run_a()
		sent = self.new_project("Invented Sent Project", expected_end_date=END)
		self.a.kimai.add_project("Invented Other Project", number=sent)
		owing = self.new_project("Invented Owing Project", expected_start_date=date(2027, 3, 1))
		frappe.db.set_value("Project", owing, "expected_end_date", date(2027, 2, 1))
		self.assertEqual(self.run_a().failed, 2)
		theirs = date(2027, 6, 30)
		self.a.kimai.client().change_project_fields(self.held(sent).id, {"end": theirs})
		self.a.kimai.permissions.discard("time_project")

		self.off(Group.PERIOD)
		self.on(Group.HOURS)
		self.run_a()
		self.change(self.a, sync_update=0)
		self.save(owing, expected_end_date=date(2027, 4, 30))
		self.on(Group.PERIOD)
		self.run_a()

		self.assertEqual(self.held(sent).end, theirs)
		self.assertEqual(
			(self.held(owing).start, self.held(owing).end), (date(2027, 3, 1), date(2027, 4, 30))
		)

	def test_what_was_sent_and_waits_for_a_right_does_not_become_owed_while_its_group_is_off(self):
		self.on(Group.HOURS, Group.NUMBERS)
		self.run_a()
		order = self.order("INV-" + "7" * 47)
		project = self.new_project("Invented New Project", sales_order=order, **{HOURS: 3})
		self.told(self.run_a(), code="order_number_too_long", project=project)
		self.a.kimai.permissions.discard("time_project")
		self.save(project, **{HOURS: 5})
		self.assertIn("time_right_missing", [one.code for one in self.failures([self.run_a()])])

		self.off(Group.HOURS)
		self.on(Group.PERIOD)
		self.run_a()
		self.change(self.a, sync_update=0)
		self.a.kimai.permissions.add("time_project")
		self.on(Group.HOURS)
		self.run_a()

		self.assertEqual(self.held(project).time_budget, 10800)
		self.change(self.a, sync_update=1)
		self.on(Group.HOURS)
		self.run_a()
		self.assertEqual(self.held(project).time_budget, 18000)

	def test_what_is_owed_and_waited_for_a_right_goes_once_its_group_is_on_again(self):
		"""The note says all the while what is held back in the other group."""
		self.on(Group.HOURS, Group.NUMBERS)
		self.run_a()
		self.change(self.a, sync_update=0)
		self.a.kimai.permissions.discard("time_project")
		order = self.order("INV-" + "7" * 47)
		project = self.new_project("Invented New Project", sales_order=order, **{HOURS: 3})
		self.assertEqual(
			sorted(one.code for one in self.failures([self.run_a()])),
			["order_number_too_long", "time_right_missing"],
		)

		self.off(Group.HOURS)
		self.save(project)
		self.run_a()
		self.a.kimai.permissions.add("time_project")
		self.on(Group.HOURS)
		self.run_a()

		self.assertEqual(self.held(project).time_budget, 10800)

	def test_a_number_that_is_new_is_sent_once_although_the_one_before_was_refused(self):
		self.a.kimai.add_project("Invented Other Project", number=self.a.project)
		self.on(Group.NUMBERS)
		self.told(self.run_a(), code="number_taken")
		self.a.kimai.add_project("Invented Third Project", number="ZNV-2")
		self.a.kimai.duplicate_numbers = True

		frappe.rename_doc("Project", self.a.project, "ZNV-2", force=True)
		self.a.project = "ZNV-2"
		self.save("ZNV-2")
		self.assertEqual(self.run_a().failed, 0)

		self.assertEqual(self.held().number, "ZNV-2")

	def test_a_number_kimai_refused_for_another_reason_is_not_told_as_taken(self):
		self.a.kimai.duplicate_numbers = True
		self.a.kimai.add_project("Invented Other Project", number=self.a.project)
		self.on(Group.PERIOD, Group.NUMBERS)
		change = KimaiClient.change_project_fields

		def refuses_the_number(client, project, fields):
			if "number" in fields:
				raise KimaiError(ErrorCode.RECORD_REFUSED, detail="Invented reason", fields=("name",))
			return change(client, project, fields)

		with patch.object(KimaiClient, "change_project_fields", refuses_the_number):
			self.told(self.run_a(), "Invented reason", code="project_field_refused")

		self.save(self.a.project, expected_end_date=date(2027, 2, 28))
		self.assertEqual(self.run_a().failed, 0)
		self.assertEqual(self.held().number, self.a.project)

	def test_a_project_of_the_reconciliation_gets_its_fields_with_change_in_kimai_off(self):
		self.on(Group.PERIOD)
		self.run_a()
		self.change(self.a, sync_update=0)
		project = self.new_project("Invented New Project", expected_end_date=END)
		self.assertEqual(reconcile.carry_out(self.a.company).created, 1)

		run.note_drift(self.a.company)
		result = self.run_a()

		self.assertEqual((self.held(project).end, result.failed), (END, 0))

	def test_a_project_that_was_missing_in_the_list_of_kimai_gets_its_fields_once_it_is_back(self):
		self.on(Group.PERIOD)
		projects = KimaiClient.projects

		def unseen(client):
			return tuple(one for one in projects(client) if one.id != self.mapped_id())

		with patch.object(KimaiClient, "projects", unseen):
			self.told(self.run_a(), code="kimai_record_gone")
			self.quiet()

		result = self.run_a()

		self.assertEqual((self.held().end, result.updated, result.failed), (END, 1, 0))
		self.assertEqual(frappe.db.count(NOTE), 0)

	def test_a_project_the_sync_created_keeps_its_claim_when_another_group_goes_on(self):
		self.on(Group.PERIOD)
		self.run_a()
		self.change(self.a, sync_update=0)
		project = self.new_project("Invented New Project", expected_end_date=END, **{HOURS: 3})
		reconcile.carry_out(self.a.company)

		self.on(Group.HOURS)
		self.run_a()

		self.assertEqual((self.held(project).end, self.held(project).time_budget), (END, 10800))

	def test_an_order_date_that_is_held_back_keeps_its_day_in_kimai(self):
		self.on(Group.PERIOD, Group.NUMBERS)
		order = self.order("INV-FOREIGN")
		frappe.db.set_value("Sales Order", order, "company", self.b.company)
		self.a.kimai.add_project(
			"Invented Kept Project",
			customer=self.a.kimai.project(self.mapped_id()).customer,
			order_date=date(2026, 3, 1),
			zone=ZoneInfo("Pacific/Auckland"),
		)
		project = self.new_project("Invented Kept Project", expected_end_date=END, sales_order=order)

		self.run_a()

		self.assertEqual((self.held(project).end, self.held(project).order_date), (END, date(2026, 3, 1)))

	def test_projects_that_are_missing_in_the_list_cost_one_more_reading_of_it_a_run(self):
		for number in range(4):
			self.new_project(f"Invented Project {number}", expected_end_date=END)
		self.run_a()
		self.on(Group.PERIOD)
		self.forget_requests()

		projects = KimaiClient.projects

		def none(client):
			projects(client)
			return ()

		with patch.object(KimaiClient, "projects", none):
			result = self.run_a()

		self.assertEqual(result.failed, 5)
		self.assertEqual(len(self.a.kimai.requests), 2)

	def test_a_created_project_that_waits_for_kimai_keeps_its_claim_when_another_group_goes_on(self):
		"""What the create still owes goes, and what was sent before stays as a person changed it in Kimai since."""
		for update in (0, 1):
			with self.subTest(sync_update=update):
				self.change(self.a, sync_update=update)
				self.on(Group.PERIOD, Group.NUMBERS)
				project = self.new_project(
					f"Invented New Project {update}", expected_end_date=END, **{HOURS: 3}
				)
				self.a.kimai.add_project(f"Invented Other Project {update}", number=project)
				self.run_a()
				before = self.held(project)
				self.assertEqual((before.end, before.number), (END, None))
				self.a.kimai.client().change_project_fields(before.id, {"end": date(2027, 6, 30)})

				self.on(Group.HOURS)
				self.run_a()
				self.assertEqual(self.held(project).time_budget, 10800)
				self.change(self.a, sync_update=0)
				other = next(one for one in self.a.kimai.projects.values() if one.number == project)
				other.number = None
				self.run_a()

				held = self.held(project)
				self.assertEqual((held.number, held.end), (project, END if update else date(2027, 6, 30)))
				self.off(*Group)

	def test_a_change_of_the_numbers_alone_moves_no_date_of_a_group_that_is_off(self):
		self.a.kimai.add_project(
			"Invented Kept Project",
			customer=self.a.kimai.project(self.mapped_id()).customer,
			start=date(2026, 12, 1),
			end=END,
			order_date=date(2026, 3, 1),
			zone=ZoneInfo("Pacific/Auckland"),
		)
		order = self.order("INV-KEPT")
		frappe.db.set_value("Sales Order", order, "po_date", date(2026, 3, 1))
		self.on(Group.NUMBERS)
		project = self.new_project("Invented Kept Project", sales_order=order)

		self.run_a()

		held = self.held(project)
		self.assertEqual((held.number, held.order_number), (project, "INV-KEPT"))
		self.assertEqual((held.start, held.end, held.order_date), (date(2026, 12, 1), END, date(2026, 3, 1)))
