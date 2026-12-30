"""What a person sees before a group of project fields goes on, and what switches it on: the plan names every value of
Kimai that would change and writes nothing, neither there nor on the site; the confirmation names the plan and
switches the group on only while it still says the same; switching off leaves Kimai as it is.

The fake Kimai keeps every request, so "writes nothing" is counted there and in the tables of the site. All data is
invented."""

import json
from datetime import date, datetime
from unittest.mock import patch

import frappe
from frappe import client
from frappe.desk.form.save import savedocs

from stempelwerk import api, api_contract, operations
from stempelwerk.kimai.client import ErrorCode, KimaiClient, KimaiError
from stempelwerk.stempelwerk.doctype.kimai_connection import kimai_connection
from stempelwerk.sync import hooks, project_fields, project_fields_plan, run
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import TOKEN
from stempelwerk.tests.test_reconcile_plan import (
	A_PLAN,
	ACCOUNTS_MANAGER,
	CONNECTION,
	MAPPING,
	NOTE,
	SYSTEM_MANAGER,
	PlanCase,
)

SWITCHES = {group.value: group.switch for group in project_fields.Group}
GROUPS = tuple(SWITCHES)
METHODS = ("project_fields_plan", "project_fields_on", "project_fields_off")
RELEASE = "Stempelwerk Release"
COMPANY_READER = "stempelwerk-one-company@example.com"


class ProjectFieldsCase(PlanCase):
	"""One customer that Kimai holds, and the projects a test asks for, each mapped and released."""

	def setUp(self):
		super().setUp()
		self.kimai.permissions.add("time_project")
		self.held_customer = self.kimai.add_customer("Invented Fields Customer Ltd")
		self.customer = site_data.customer("Invented Fields Customer Ltd")
		self.map("Customer", self.held_customer, self.customer)

	def map(self, kind: str, kimai_id: int, target: str) -> str:
		return (
			frappe.get_doc(
				{
					"doctype": MAPPING,
					"company": self.company,
					"kind": kind,
					"kimai_id": kimai_id,
					"target": target,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def project(self, name: str, *, mapped: bool = True, held: dict | None = None, **values) -> tuple:
		"""A released project with these values in ERPNext, and the one of Kimai with those of `held`."""
		record = site_data.project(name, self.customer)
		frappe.db.set_value("Project", record, values) if values else None
		if not mapped:
			return record, None
		kimai_id = self.kimai.add_project(name, customer=self.held_customer, **(held or {}))
		self.map("Project", kimai_id, record)
		return record, kimai_id

	def order(self, po_no: str | None, po_date: str | None = None) -> str:
		doc = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"name": f"Invented Order {frappe.generate_hash(length=8)}",
				"company": self.company,
				"docstatus": 1,
				"po_no": po_no,
				"po_date": po_date,
			}
		)
		doc.db_insert()
		return doc.name

	def plan(self, group: str = "period") -> dict:
		return api.project_fields_plan(self.company, group)

	def on(self, group: str, plan: str) -> dict:
		with patch("frappe.enqueue"):
			return api.project_fields_on(self.company, group, plan)

	def changes(self, answer: dict) -> list[tuple]:
		return [
			(row["record"], row["kimai_id"], row["field"], row["old"], row["new"], row["clears"])
			for row in answer["changes"]
		]

	def switched(self) -> list[str]:
		stored = frappe.db.get_value(CONNECTION, self.company, list(SWITCHES.values()), as_dict=True)
		return [group for group, fieldname in SWITCHES.items() if stored[fieldname]]

	def whole_state(self) -> str:
		"""Everything a call could change, on the site and in Kimai."""
		return repr(
			(
				self.state_of_the_site(),
				self.state_of_kimai(),
				frappe.db.sql("select * from `tabKimai Connection` order by name"),
				frappe.get_all(RELEASE, fields=["*"], order_by="name asc"),
			)
		)


class PlanTest(ProjectFieldsCase):
	def test_the_period_of_each_project_is_shown_with_the_old_and_the_new_value_cleared_ones_first(self):
		moved, moved_id = self.project(
			"Invented Moved Website",
			expected_start_date="2026-12-01",
			expected_end_date="2027-03-31",
			held={"start": date(2026, 11, 1)},
		)
		emptied, emptied_id = self.project("Invented Open Website", held={"end": date(2027, 1, 31)})
		self.project(
			"Invented Same Website",
			expected_start_date="2026-12-01",
			held={"start": date(2026, 12, 1)},
		)

		answer = self.plan()

		self.assertEqual(
			tuple(answer),
			next(method.answer for method in api_contract.METHODS if method.name == "project_fields_plan"),
		)
		self.assertRegex(answer["plan"], r"\A[0-9a-f]{64}\Z")
		self.assertEqual(
			self.changes(answer),
			[
				(emptied, emptied_id, "end", "2027-01-31", None, True),
				(moved, moved_id, "start", "2026-11-01", "2026-12-01", False),
				(moved, moved_id, "end", None, "2027-03-31", False),
			],
		)
		self.assertEqual(answer["changes"][0]["name"], "Invented Open Website")
		self.assertEqual(
			{key: answer[key] for key in ("group", "projects", "changed", "unchanged", "values", "cleared")},
			{"group": "period", "projects": 3, "changed": 2, "unchanged": 1, "values": 3, "cleared": 1},
		)
		self.assertEqual((answer["blocked"], answer["waits"], answer["uncreated"]), ([], False, 0))

	def test_each_group_shows_its_own_fields_alone(self):
		order = self.order("INV-4711", "2026-11-30")
		record, kimai_id = self.project(
			"Invented Whole Website",
			expected_start_date="2026-12-01",
			stempelwerk_hours_budget=12.5,
			stempelwerk_hours_monthly=1,
			sales_order=order,
			held={"number": "OLD-1", "time_budget": 3600},
		)
		found = {group: self.changes(self.plan(group)) for group in GROUPS}

		self.assertEqual(
			found,
			{
				"period": [(record, kimai_id, "start", None, "2026-12-01", False)],
				"hours": [
					(record, kimai_id, "timeBudget", 3600, 45000, False),
					(record, kimai_id, "budgetType", None, "month", False),
				],
				"numbers": [
					(record, kimai_id, "number", "OLD-1", record, False),
					(record, kimai_id, "orderNumber", None, "INV-4711", False),
					(record, kimai_id, "orderDate", None, "2026-11-30", False),
				],
			},
		)

	def test_what_the_groups_that_are_on_would_change_is_shown_with_the_new_group(self):
		record, kimai_id = self.project(
			"Invented Whole Website", expected_end_date="2027-03-31", stempelwerk_hours_budget=2
		)
		self.assertEqual(self.on("period", self.plan()["plan"])["status"], "done")
		self.kimai.projects[kimai_id].end = datetime(2027, 1, 31)

		answer = self.plan("hours")

		self.assertCountEqual(
			self.changes(answer),
			[
				(record, kimai_id, "end", "2027-01-31", "2027-03-31", False),
				(record, kimai_id, "timeBudget", 0, 7200, False),
			],
		)
		self.kimai.projects[kimai_id].end = datetime(2027, 2, 1)
		self.assertEqual(self.on("hours", answer["plan"])["status"], "stale")

	def test_a_project_the_run_refuses_before_its_fields_is_named_with_the_reason_and_no_change(self):
		"""What the plan says of a project is what the run then does: each of them keeps its end in Kimai."""
		end = {"expected_end_date": "2027-03-31"}
		customers = {
			name: site_data.customer(f"Invented {name} Customer Ltd")
			for name in ("Unreleased", "Disabled", "Unnamed", "Doubled")
		}
		self.take_release("Customer", customers["Unreleased"])
		frappe.db.set_value("Customer", customers["Disabled"], "disabled", 1)
		frappe.db.set_value("Customer", customers["Unnamed"], "customer_name", "Invented = Customer")
		for number in range(2):
			self.map("Customer", self.kimai.add_customer(f"Invented Doubled {number}"), customers["Doubled"])
		expected = {}
		for reason, values in {
			"name_forbidden_character": {"project_name": "Invented = Website"},
			"project_without_customer": {"customer": None},
			"customer_not_released": {"customer": customers["Unreleased"]},
			"customer_disabled": {"customer": customers["Disabled"]},
			"customer_not_synced": {"customer": customers["Unnamed"]},
			"customer_ambiguous": {"customer": customers["Doubled"]},
		}.items():
			record, kimai_id = self.project(f"Invented Website {len(expected)}", **end)
			frappe.db.set_value("Project", record, values)
			expected[record] = (reason, kimai_id)
		record, kimai_id = self.project("Invented Hidden Website", **end)
		self.kimai.projects[kimai_id].visible = False
		expected[record] = ("hide_switched_off", kimai_id)
		frappe.db.set_value(CONNECTION, self.company, "sync_hide", 0)
		kept, kept_id = self.project("Invented Kept Website", **end)

		answer = self.plan()

		self.assertEqual([row["record"] for row in answer["changes"]], [kept])
		self.assertEqual(
			{row["record"]: (row["reason"], row["kimai_id"]) for row in answer["blocked"]}, expected
		)
		self.assertTrue(all(row["text"] and row["field"] is None for row in answer["blocked"]))
		self.on("period", answer["plan"])
		run.run_locked(self.company)
		held = {one.id: one.end for one in self.kimai.client().projects()}
		self.assertEqual([id for id, day in held.items() if day], [kept_id])

	def test_a_customer_the_run_could_not_bring_to_kimai_holds_its_project_back_in_the_plan(self):
		"""One Kimai lacks while "Create in Kimai" is off, and one it holds twice; one it holds once is taken over."""
		frappe.db.set_value(CONNECTION, self.company, "sync_create", 0)
		records = {}
		for name, copies in (("Missing", 0), ("Doubled", 2), ("Held", 1)):
			customer = f"Invented {name} Customer Ltd"
			for _ in range(copies):
				self.kimai.add_customer(customer)
			record, _id = self.project(f"Invented {name} Website", expected_end_date="2027-03-31")
			frappe.db.set_value("Project", record, "customer", site_data.customer(customer))
			records[name] = record

		answer = self.plan()

		self.assertEqual([row["record"] for row in answer["changes"]], [records["Held"]])
		self.assertEqual(
			[(row["record"], row["reason"]) for row in answer["blocked"]],
			[(records["Missing"], "customer_not_synced"), (records["Doubled"], "customer_not_synced")],
		)
		self.on("period", answer["plan"])
		run.run_locked(self.company)
		self.assertEqual(len([one for one in self.kimai.client().projects() if one.end]), 1)

	def test_a_number_another_project_of_the_plan_gives_away_is_shown_as_the_change_it_becomes(self):
		first, first_id = self.project("Invented First Website")
		second, second_id = self.project("Invented Second Website", held={"number": "0815"})
		self.kimai.projects[first_id].number = second
		third, third_id = self.project("Invented Third Website", held={"number": "0816"})
		self.kimai.add_project("Invented Other Website", number=third)

		answer = self.plan("numbers")

		self.assertEqual(
			self.changes(answer),
			[
				(first, first_id, "number", second, first, False),
				(second, second_id, "number", "0815", second, False),
			],
		)
		self.assertEqual(
			[(row["record"], row["reason"], row["held"]) for row in answer["blocked"]],
			[(third, "number_taken", "0816")],
		)
		self.on("numbers", answer["plan"])
		run.run_locked(self.company)
		run.run_locked(self.company)
		held = {one.id: one.number for one in self.kimai.client().projects()}
		self.assertEqual([held[one] for one in (first_id, second_id, third_id)], [first, second, "0816"])

	def test_the_plan_counts_the_projects_whose_other_dates_may_move(self):
		order = self.order("INV-1", "2026-02-14")
		self.project("Invented Dated Website", sales_order=order, held={"end": date(2027, 1, 31)})
		self.project("Invented Open Website", sales_order=order)

		self.assertEqual(self.plan("numbers")["dates_beside"], 1)
		self.assertEqual(self.plan("period")["dates_beside"], 0)

	def test_a_project_kimai_refused_as_it_is_has_no_change_in_the_plan(self):
		record, _ = self.project("Invented Refused Website", expected_end_date="2027-03-31")
		refused = KimaiError(ErrorCode.RECORD_REFUSED, status=400, detail="name: an invented reason")
		hooks.note(self.company, "Project", record)
		with patch.object(KimaiClient, "update_project", side_effect=refused):
			self.assertEqual(run.run_locked(self.company).failed, 1)

		answer = self.plan()

		self.assertEqual(answer["changes"], [])
		self.assertEqual([row["reason"] for row in answer["blocked"]], ["record_refused"])

	def test_a_project_kimai_hides_because_it_is_out_of_use_is_left_out(self):
		for number, values in enumerate(
			({"status": "Completed"}, {"status": "Cancelled"}, {"is_active": "No"})
		):
			self.project(f"Invented Done Website {number}", expected_start_date="2026-12-01", **values)
		kept, _ = self.project("Invented Kept Website", expected_start_date="2026-12-01")

		answer = self.plan()

		self.assertEqual((answer["projects"], answer["uncreated"]), (1, 0))
		self.assertEqual([row["record"] for row in answer["changes"]], [kept])

	def test_the_plan_reads_the_projects_of_kimai_once_and_writes_nothing_anywhere(self):
		for number in range(3):
			self.project(f"Invented Unwritten Website {number}", expected_start_date="2026-12-01")
		before = self.whole_state()

		for group in GROUPS:
			with self.subTest(group=group):
				self.kimai.requests.clear()
				first = self.plan(group)
				self.assertEqual(
					[(request.method, request.route) for request in self.kimai.requests],
					[("GET", "/api/projects")],
				)
				self.assertEqual(self.plan(group), first)

		# A person who closes the dialog calls nothing more: this is what a cancelled plan leaves.
		self.assertEqual(self.writes(), 0)
		self.assertEqual(self.switched(), [])
		self.assertEqual(self.whole_state(), before)

	def test_only_the_released_projects_of_the_company_are_compared(self):
		kept, _ = self.project("Invented Kept Website", expected_start_date="2026-12-01")
		unreleased, _ = self.project("Invented Unreleased Website", expected_start_date="2026-12-01")
		frappe.db.delete(RELEASE, {"reference_name": unreleased})
		foreign, _ = self.project("Invented Foreign Website", expected_start_date="2026-12-01")
		frappe.db.set_value("Project", foreign, "company", site_data.second_company())

		answer = self.plan()

		self.assertEqual(answer["projects"], 1)
		self.assertEqual([row["record"] for row in answer["changes"]], [kept])

	def test_a_released_project_kimai_does_not_hold_yet_is_counted_apart(self):
		self.project("Invented Later Website", mapped=False, expected_start_date="2026-12-01")
		# Out of use and never sent: the sync does not create it, so nothing is promised for it.
		done, _ = self.project("Invented Done Website", mapped=False, expected_start_date="2026-12-01")
		frappe.db.set_value("Project", done, "status", "Cancelled")

		answer = self.plan()

		self.assertEqual((answer["projects"], answer["values"], answer["uncreated"]), (0, 0, 1))

	def test_a_project_with_several_or_no_project_of_kimai_behind_its_mapping_is_not_guessed(self):
		doubled, first = self.project("Invented Doubled Website", expected_start_date="2026-12-01")
		self.map("Project", self.kimai.add_project("Invented Second", customer=self.held_customer), doubled)
		gone, gone_id = self.project("Invented Gone Website", expected_start_date="2026-12-01")
		del self.kimai.projects[gone_id]

		answer = self.plan()

		self.assertEqual((answer["projects"], answer["unchanged"], answer["changes"]), (2, 0, []))
		self.assertCountEqual(
			[(row["record"], row["kimai_id"], row["field"], row["reason"]) for row in answer["blocked"]],
			[(doubled, first, None, "mapped_ambiguous"), (gone, gone_id, None, "kimai_record_gone")],
		)
		self.assertTrue(all(row["text"] for row in answer["blocked"]))

	def test_a_field_that_cannot_go_is_named_with_its_reason_while_the_others_go(self):
		order = self.order("X" * 51, "2026-11-30")
		self.kimai.add_project("Invented Other", customer=self.held_customer, number="Taken-1")
		record, kimai_id = self.project("Invented Blocked Website", sales_order=order)

		answer = self.plan("numbers")

		(row,) = answer["blocked"]
		self.assertEqual(
			(row["record"], row["kimai_id"], row["field"], row["value"], row["reason"]),
			(record, kimai_id, "orderNumber", "X" * 51, "order_number_too_long"),
		)
		self.assertIn("50", row["text"])
		self.assertEqual({row["field"] for row in answer["changes"]}, {"number", "orderDate"})
		self.assertEqual(answer["unchanged"], 0)

		self.kimai.revoke("time_project")
		answer = self.plan("hours")
		self.assertEqual([row["reason"] for row in answer["blocked"]], ["time_right_missing"])
		self.assertIn("time_project", answer["blocked"][0]["text"])

	def test_every_reason_of_the_rules_has_a_sentence_of_its_own(self):
		codes = [
			getattr(project_fields, name)
			for name in (
				"END_BEFORE_START",
				"HOURS_OUT_OF_RANGE",
				"TIME_RIGHT_MISSING",
				"NUMBER_TOO_LONG",
				"NUMBER_CHARACTERS",
				"NUMBER_TAKEN",
				"NUMBER_REFUSED",
				"NUMBER_WAITS",
				"ORDER_NUMBER_TOO_LONG",
				"ORDER_OF_OTHER_COMPANY",
				"VALUE_UNREADABLE",
			)
		]
		texts = [project_fields_plan.reason_text(code, str) for code in (*codes, "invented")]
		self.assertEqual(len(set(texts)), len(texts))
		frappe.local.lang = "de"
		self.addCleanup(setattr, frappe.local, "lang", "en")
		for code, text in zip(codes, texts, strict=False):
			with self.subTest(code=code):
				self.assertNotEqual(project_fields_plan.reason_text(code, frappe._), text)

	def test_a_value_that_cannot_be_read_blocks_its_project_alone(self):
		bad, _ = self.project("Invented Unreadable Website", expected_start_date="2026-12-01")
		good, _ = self.project("Invented Readable Website", expected_start_date="2026-12-01")
		wanted = project_fields.wanted

		def refusing(source, groups):
			if source.name == bad:
				raise project_fields.SyncRuleError(project_fields.VALUE_UNREADABLE)
			return wanted(source, groups)

		with patch.object(project_fields, "wanted", refusing):
			answer = self.plan()

		self.assertEqual([row["record"] for row in answer["changes"]], [good])
		self.assertEqual(
			[(row["record"], row["field"], row["reason"]) for row in answer["blocked"]],
			[(bad, None, "project_value_unreadable")],
		)

	def test_the_plan_says_when_change_in_kimai_is_off(self):
		self.project("Invented Waiting Website", expected_start_date="2026-12-01")
		frappe.db.set_value(CONNECTION, self.company, "sync_update", 0)

		answer = self.plan()

		self.assertEqual((answer["waits"], answer["values"]), (True, 1))
		self.assertEqual([row["waits"] for row in answer["changes"]], [True])

	def test_with_change_in_kimai_off_the_plan_tells_what_waits_from_what_the_next_run_sends(self):
		self.on("period", self.plan()["plan"])
		frappe.db.set_value(CONNECTION, self.company, "sync_update", 0)
		created, _none = self.project(
			"Invented Created Website",
			mapped=False,
			expected_start_date="2026-12-10",
			expected_end_date="2026-12-01",
			stempelwerk_hours_budget=2,
		)
		hooks.note(self.company, "Project", created)
		run.run_locked(self.company)
		frappe.db.set_value("Project", created, "expected_end_date", "2026-12-31")
		old, old_id = self.project(
			"Invented Old Website", expected_start_date="2026-12-01", stempelwerk_hours_budget=3
		)
		created_id = frappe.db.get_value(MAPPING, {"kind": "Project", "target": created}, "kimai_id")

		answer = self.plan("hours")

		self.assertEqual(
			sorted((row["record"], row["field"], row["waits"]) for row in answer["changes"]),
			sorted(
				[
					(created, "start", False),
					(created, "end", False),
					(created, "timeBudget", False),
					(old, "start", True),
					(old, "timeBudget", True),
				]
			),
		)
		self.assertTrue(answer["waits"])
		self.on("hours", answer["plan"])
		run.run_locked(self.company)
		held = {one.id: one for one in self.kimai.client().projects()}
		self.assertEqual(
			[
				(str(held[one].start), str(held[one].end), held[one].time_budget)
				for one in (created_id, old_id)
			],
			[("2026-12-10", "2026-12-31", 7200), ("None", "None", 0)],
		)

	def test_nothing_of_a_project_goes_next_whose_name_or_customer_waits_for_change_in_kimai(self):
		"""The run refuses the change of the project itself and does not come to its fields."""
		self.on("period", self.plan()["plan"])
		frappe.db.set_value(CONNECTION, self.company, "sync_update", 0)
		mapped = site_data.customer("Invented Next Customer Ltd")
		self.map("Customer", self.kimai.add_customer("Invented Next Customer Ltd"), mapped)
		unknown = site_data.customer("Invented Unknown Customer Ltd")
		changes = {
			"Invented Renamed Website": {"project_name": "Invented Website With Another Name"},
			"Invented Moved Website": {"customer": mapped},
			"Invented Website Of An Unknown Customer": {"customer": unknown},
			"Invented Same Website": {},
		}
		records = {}
		for name in changes:
			records[name], _none = self.project(
				name, mapped=False, expected_start_date="2026-12-10", expected_end_date="2026-12-01"
			)
			hooks.note(self.company, "Project", records[name])
		run.run_locked(self.company)
		for name, values in changes.items():
			frappe.db.set_value("Project", records[name], {"expected_end_date": "2026-12-31", **values})

		answer = self.plan("hours")

		same = records["Invented Same Website"]
		self.assertEqual(
			sorted((row["record"], row["field"], row["waits"]) for row in answer["changes"]),
			sorted((one, field, one != same) for one in records.values() for field in ("start", "end")),
		)
		self.on("hours", answer["plan"])
		run.run_locked(self.company)
		held = {one.id: str(one.end) for one in self.kimai.client().projects()}
		ids = {
			one: frappe.db.get_value(MAPPING, {"kind": "Project", "target": one}, "kimai_id")
			for one in records.values()
		}
		self.assertEqual(
			{one: held[ids[one]] for one in ids},
			{one: "2026-12-31" if one == same else "None" for one in ids},
		)

	def test_a_project_whose_customer_is_found_again_by_its_name_goes_next(self):
		"""Its mapping was deleted; the run takes over the customer the project is under already, so nothing changed."""
		self.on("period", self.plan()["plan"])
		frappe.db.set_value(CONNECTION, self.company, "sync_update", 0)
		record, _none = self.project(
			"Invented Website", mapped=False, expected_start_date="2026-12-10", expected_end_date="2026-12-01"
		)
		hooks.note(self.company, "Project", record)
		run.run_locked(self.company)
		frappe.db.set_value("Project", record, "expected_end_date", "2026-12-31")
		frappe.db.delete(MAPPING, {"kind": "Customer", "target": self.customer})

		answer = self.plan("hours")

		self.assertEqual(
			sorted((row["field"], row["waits"]) for row in answer["changes"]),
			[("end", False), ("start", False)],
		)
		self.on("hours", answer["plan"])
		run.run_locked(self.company)
		kimai_id = frappe.db.get_value(MAPPING, {"kind": "Project", "target": record}, "kimai_id")
		self.assertEqual(str(self.kimai.project(kimai_id).end), "2026-12-31")

	def test_the_plan_says_of_a_number_that_is_taken_whether_the_sync_still_sends_it(self):
		self.on("numbers", self.plan("numbers")["plan"])
		frappe.db.set_value(CONNECTION, self.company, "sync_update", 0)
		created = {}
		for name in ("Asked", "Renamed"):
			created[name], _none = self.project(f"Invented {name} Website", mapped=False)
			self.kimai.add_project(f"Invented Holder Of {name}", number=created[name])
			hooks.note(self.company, "Project", created[name])
		run.run_locked(self.company)
		old, _old_id = self.project("Invented Old Website")
		self.kimai.add_project("Invented Holder Of Old", number=old)
		self.kimai.add_project("Invented Holder Of The New One", number="ZNV-9")
		frappe.rename_doc("Project", created["Renamed"], "ZNV-9", force=True)

		def told() -> dict:
			return {row["record"]: (row["reason"], row["text"]) for row in self.plan("numbers")["blocked"]}

		found = told()
		self.assertEqual(
			{record: reason for record, (reason, _text) in found.items()},
			{created["Asked"]: "number_refused", "ZNV-9": "number_taken", old: "number_waits"},
		)
		self.assertIn("sends it once", found["ZNV-9"][1])
		self.assertIn("refused", found[created["Asked"]][1])
		self.assertIn("Change in Kimai", found[old][1])

		frappe.db.set_value(CONNECTION, self.company, "sync_update", 1)
		self.assertEqual({reason for reason, _text in told().values()}, {"number_taken"})

	def test_a_number_that_only_a_waiting_project_gives_away_is_shown_as_taken(self):
		"""The one that has it now keeps it until the switch is on, so the created project may not get it before."""
		self.on("numbers", self.plan("numbers")["plan"])
		frappe.db.set_value(CONNECTION, self.company, "sync_update", 0)
		order = self.order("X" * 51)
		created, _none = self.project("Invented Created Website", mapped=False, sales_order=order)
		old, _old_id = self.project("Invented Old Website", held={"number": created})
		hooks.note(self.company, "Project", created)
		run.run_locked(self.company)
		frappe.db.set_value("Sales Order", order, "po_no", "INV-7")

		answer = self.plan("numbers")

		self.assertEqual(
			sorted((row["record"], row["field"], row["waits"]) for row in answer["changes"]),
			sorted([(created, "orderNumber", False), (old, "number", True)]),
		)
		self.assertEqual(
			[(row["record"], row["reason"]) for row in answer["blocked"]], [(created, "number_taken")]
		)
		self.assertIn("once", answer["blocked"][0]["text"])

	def test_a_connection_that_sends_no_projects_has_no_plan(self):
		self.switch()
		self.kimai.requests.clear()
		for call in (self.plan, lambda: self.on("period", A_PLAN)):
			with self.assertRaises(frappe.ValidationError) as refused:
				call()
			self.assertIn("Sync released projects", str(refused.exception))
		self.assertEqual((self.kimai.requests, self.switched()), ([], []))

	def test_a_kimai_that_cannot_be_read_is_a_refusal_with_its_reason_and_nothing_written(self):
		self.project("Invented Unread Website", expected_start_date="2026-12-01")
		plan = self.plan()["plan"]
		before = self.whole_state()
		failures = {
			"unreachable": lambda: self.kimai.fail_next(ErrorCode.UNREACHABLE),
			"token": lambda: self.kimai.answer_next(401, {"message": "Invalid credentials"}),
			"permission": lambda: self.kimai.answer_next(403, {"message": "Forbidden"}),
		}
		for failure, fail in failures.items():
			for call in (self.plan, lambda: self.on("period", plan)):
				with self.subTest(failure=failure):
					fail()
					with self.assertRaises(frappe.ValidationError) as refused:
						call()
					self.assertNotIsInstance(refused.exception, frappe.PermissionError)
					self.assertIn("Kimai", str(refused.exception))
		self.assertEqual(self.whole_state(), before)

	def test_no_answer_holds_the_token(self):
		order = self.order(f"PO {TOKEN}")
		self.project(f"Invented {TOKEN}", sales_order=order, held={"number": TOKEN})

		answer = json.dumps([self.plan(group) for group in GROUPS])

		self.assertNotIn(TOKEN, answer)

	def test_a_name_of_the_records_stands_in_no_sentence(self):
		hostile = "<img src=x onerror=alert(1)>"
		self.project(
			"Invented Marked Website", sales_order=self.order(hostile * 3), held={"order_number": hostile}
		)

		answer = self.plan("numbers")

		(row,) = answer["blocked"]
		self.assertEqual(row["value"], hostile * 3)
		self.assertNotIn("<img", row["text"])


class SwitchOnTest(ProjectFieldsCase):
	def test_the_confirmed_group_goes_on_its_projects_are_noted_and_kimai_is_not_written_to(self):
		record, kimai_id = self.project("Invented Confirmed Website", expected_start_date="2026-12-01")
		frappe.db.delete(NOTE)
		kimai = self.state_of_kimai()

		done = self.on("period", self.plan()["plan"])

		self.assertEqual(done, {"status": "done", "group": "period", "noted": 1, "message": None})
		self.assertEqual(self.switched(), ["period"])
		self.assertEqual(
			frappe.get_all(NOTE, fields=["kind", "record"]), [{"kind": "Project", "record": record}]
		)
		# The run sends the values, not the request of the person.
		self.assertEqual((self.writes(), self.state_of_kimai()), (0, kimai))
		self.assertIn(kimai_id, self.kimai.projects)

	def test_a_plan_without_a_change_can_be_confirmed_too(self):
		self.project("Invented Even Website")

		answer = self.plan()
		self.assertEqual(answer["values"], 0)

		self.assertEqual(self.on("period", answer["plan"])["status"], "done")
		self.assertEqual(self.switched(), ["period"])

	def test_a_plan_that_is_out_of_date_switches_nothing_on(self):
		def sent_by_hand(record, kimai_id):
			self.kimai.projects[kimai_id].order_number = "BY-HAND"

		changes = {
			"a value of kimai": ("numbers", sent_by_hand),
			"a value of erpnext": (
				"period",
				lambda record, _: frappe.db.set_value("Project", record, "expected_end_date", "2027-06-30"),
			),
			"the name of a project": (
				"period",
				lambda record, _: frappe.db.set_value("Project", record, "project_name", "Invented Renamed"),
			),
			"a number that is taken now": (
				"numbers",
				lambda record, _: self.kimai.add_project(
					"Invented Taker", customer=self.held_customer, number=record
				),
			),
			"the right to see the hours": ("hours", lambda *_: self.kimai.revoke("time_project")),
			"a mapping that is gone": (
				"period",
				lambda record, _: frappe.db.delete(MAPPING, {"kind": "Project", "target": record}),
			),
			"a release that is gone": (
				"period",
				lambda record, _: frappe.db.delete(RELEASE, {"reference_name": record}),
			),
			"another released project": (
				"period",
				lambda *_: self.project("Invented Added Website", mapped=False),
			),
			"change in kimai switched off": (
				"period",
				lambda *_: frappe.db.set_value(CONNECTION, self.company, "sync_update", 0),
			),
		}
		for number, (label, (group, change)) in enumerate(changes.items()):
			with self.subTest(change=label):
				frappe.db.savepoint("before_change")
				self.kimai.grant("time_project")
				record, kimai_id = self.project(
					f"Invented Stale Website {number}",
					expected_start_date="2026-12-01",
					stempelwerk_hours_budget=8,
				)
				plan = self.plan(group)["plan"]
				change(record, kimai_id)
				before = self.whole_state()

				done = self.on(group, plan)

				self.assertEqual((done["status"], done["group"], done["noted"]), ("stale", group, 0))
				self.assertTrue(done["message"])
				self.assertEqual((self.whole_state(), self.switched(), self.writes()), (before, [], 0))
				self.assertNotEqual(self.plan(group)["plan"], plan)
				frappe.db.rollback(save_point="before_change")
				self.kimai.projects.clear()

	def test_the_plan_of_one_group_opens_no_other(self):
		self.project("Invented Single Website")
		plans = {group: self.plan(group)["plan"] for group in GROUPS}

		self.assertEqual(len(set(plans.values())), 3)
		self.assertEqual(self.on("hours", plans["period"])["status"], "stale")
		self.assertEqual(self.on("hours", A_PLAN)["status"], "stale")
		self.assertEqual(self.switched(), [])

	def test_a_call_that_names_no_plan_or_no_group_is_refused_by_the_contract(self):
		self.kimai.requests.clear()
		for value in (None, "", "yes", A_PLAN.upper(), A_PLAN + "0"):
			with self.subTest(plan=value), self.assertRaises(frappe.ValidationError):
				self.on("period", value)
			self.assertEqual(frappe.local.response.pop("refusal"), "bad_plan")
		for value in (None, "", "money", "sync_project_period"):
			for call in (self.plan, lambda value: self.on(value, A_PLAN), self.off):
				with self.subTest(group=value), self.assertRaises(frappe.ValidationError):
					call(value)
				self.assertEqual(frappe.local.response.pop("refusal"), "bad_group")
		self.assertEqual((self.kimai.requests, self.switched()), ([], []))

	def off(self, group: str) -> dict:
		return api.project_fields_off(self.company, group)

	def test_no_way_past_the_plan_switches_a_group_on(self):
		"""Not after a plan was read either: only the confirmation that names it does."""
		self.project("Invented Guarded Website", expected_start_date="2026-12-01")

		def form(fieldname):
			doc = client.get(CONNECTION, self.company)
			doc[fieldname] = 1
			savedocs(json.dumps(doc, default=str), "Save")

		def imported(fieldname):
			frappe.flags.in_import = True
			try:
				doc = frappe.get_doc(CONNECTION, self.company)
				doc.set(fieldname, 1)
				doc.save()
			finally:
				frappe.flags.pop("in_import")

		ways = {
			"form": form,
			"rest": lambda fieldname: client.set_value(CONNECTION, self.company, fieldname, 1),
			"import": imported,
		}
		for group, fieldname in SWITCHES.items():
			self.plan(group)
			for way, save in ways.items():
				with self.subTest(group=group, way=way):
					with self.assertRaises(frappe.ValidationError) as refused:
						save(fieldname)
					self.assertIn("shows first what changes in Kimai", str(refused.exception))
		self.assertEqual((self.switched(), self.writes()), ([], 0))


class SwitchOffTest(ProjectFieldsCase):
	def test_switching_off_leaves_the_values_of_kimai_and_asks_it_nothing(self):
		self.project(
			"Invented Kept Values",
			expected_start_date="2026-12-01",
			held={"start": date(2026, 11, 1), "number": "KEEP-1", "time_budget": 3600},
		)
		for group in GROUPS:
			self.on(group, self.plan(group)["plan"])
		self.assertEqual(self.switched(), list(GROUPS))
		kimai = self.state_of_kimai()
		frappe.db.delete(NOTE)
		self.kimai.requests.clear()

		for group in GROUPS:
			with self.subTest(group=group):
				self.assertEqual(
					api.project_fields_off(self.company, group), {"group": group, "was_on": True}
				)
				self.assertNotIn(group, self.switched())
				self.assertEqual(
					api.project_fields_off(self.company, group), {"group": group, "was_on": False}
				)

		self.assertEqual((self.kimai.requests, self.state_of_kimai()), ([], kimai))
		self.assertEqual(frappe.db.count(NOTE), 0)


class ProjectFieldsAccessTest(ProjectFieldsCase):
	def call(self, name: str, company: str | None = None):
		arguments = {"company": company or self.company, "group": "period"}
		if name == "project_fields_on":
			arguments["plan"] = A_PLAN
		with patch("frappe.enqueue"):
			return getattr(api, name)(**arguments)

	def test_a_system_manager_who_holds_no_other_role_may_read_a_plan(self):
		frappe.set_user(SYSTEM_MANAGER)
		self.assertNotIn("Accounts Manager", frappe.get_roles())
		self.assertEqual(self.call("project_fields_plan")["projects"], 0)

	def test_nobody_without_the_role_reaches_one_of_them(self):
		self.kimai.requests.clear()
		for user in (ACCOUNTS_MANAGER, "Guest"):
			frappe.set_user(user)
			for name in METHODS:
				with self.subTest(user=user, method=name), self.assertRaises(frappe.PermissionError):
					self.call(name)
				self.assertEqual(frappe.local.response.pop("refusal"), "not_permitted")
		frappe.set_user("Administrator")
		self.assertEqual((self.kimai.requests, self.switched()), ([], []))

	def test_a_system_manager_without_the_company_reaches_none_of_them(self):
		if not frappe.db.exists("User", COMPANY_READER):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": COMPANY_READER,
					"first_name": "Invented",
					"send_welcome_email": 0,
					"user_type": "System User",
					"roles": [{"role": "System Manager"}],
				}
			).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": COMPANY_READER,
				"allow": "Company",
				"for_value": site_data.second_company(),
			}
		).insert(ignore_permissions=True)
		self.kimai.requests.clear()
		frappe.set_user(COMPANY_READER)
		for company in (self.company, "Invented Company Nobody Has"):
			for name in METHODS:
				with (
					self.subTest(company=company, method=name),
					self.assertRaises(frappe.PermissionError) as refused,
				):
					self.call(name, company)
				self.assertIn("no Kimai connection of this company", str(refused.exception))
				self.assertEqual(frappe.local.response.pop("refusal"), "not_permitted")
		frappe.set_user("Administrator")
		self.assertEqual((self.kimai.requests, self.switched()), ([], []))

	def test_the_operations_answer_code_of_the_site_what_the_methods_answer(self):
		self.project("Invented Operated Website", expected_start_date="2026-12-01")

		plan = operations.project_fields_plan(self.company, "period")
		self.assertEqual(plan, self.plan())
		with patch("frappe.enqueue"):
			done = operations.project_fields_on(self.company, "period", plan["plan"])
		self.assertEqual(done["status"], "done")
		self.assertEqual(
			operations.project_fields_off(self.company, "period"), {"group": "period", "was_on": True}
		)
		self.assertFalse(
			kimai_connection.switch_project_fields_off(self.company, project_fields.Group.PERIOD)
		)
