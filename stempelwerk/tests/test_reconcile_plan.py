"""The reconciliation as the form of the settings calls it: a plan that shows per kind what would be mapped,
created in Kimai and left open and that writes nothing, a confirmation that names the plan it confirms and
carries out exactly that, and "Sync now", which queues a run. All three are for the System Manager alone.

The fake Kimai keeps every request, so "writes nothing" is counted there and in the tables of the site. The form
script is read as a file: no test here drives a browser. All data is invented."""

import json
import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import frappe

from stempelwerk import api, api_contract, operations
from stempelwerk.kimai import site as kimai_site
from stempelwerk.kimai.client import ErrorCode, TransportError
from stempelwerk.sync import reconcile, run
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import TOKEN
from stempelwerk.tests.test_reconcile import EVERY_KIND, KINDS, LOG, MAPPING, ReconcileCase
from stempelwerk.tests.test_sync_switch import ALL, CONNECTION, NOTE

SYSTEM_MANAGER = "stempelwerk-system-manager@example.com"
ACCOUNTS_MANAGER = "stempelwerk-accounts-manager@example.com"
SYNC_METHODS = ("sync_plan", "sync_confirm", "sync_now")
PARTS = ("map", "create", "open")
FORM_SCRIPT = (
	Path(api.__file__).resolve().parent
	/ "stempelwerk"
	/ "doctype"
	/ "kimai_connection"
	/ "kimai_connection.js"
)
A_PLAN = "0123456789abcdef" * 4


def user(email: str, role: str) -> None:
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": role,
				"send_welcome_email": 0,
				"user_type": "System User",
				"roles": [{"role": role}],
			}
		).insert(ignore_permissions=True)


# What each method answers with, by its name.
ANSWERS = {method.name: method.answer for method in api_contract.METHODS}


class PlanCase(ReconcileCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		user(SYSTEM_MANAGER, "System Manager")
		user(ACCOUNTS_MANAGER, "Accounts Manager")

	def setUp(self):
		super().setUp()
		self.addCleanup(lambda: [frappe.local.response.pop(key, None) for key in api_contract.REFUSAL_KEYS])
		self.addCleanup(frappe.clear_messages)

	def some_of_each(self) -> dict:
		"""Records of each kind that are to be mapped, to be created and left open, and what the fake Kimai holds
		for them."""
		known = self.kimai.add_customer("Invented Planned Customer Ltd")
		held = {
			"Customer": known,
			"Project": self.kimai.add_project("Invented Planned Website", customer=known),
			"Activity": self.kimai.add_activity("Invented Planned Consulting", visible=False),
			"foreign": self.kimai.add_customer("Invented Foreign Planned Customer Ltd"),
			"doubled": [
				self.kimai.add_activity("Invented Doubled Planned Consulting"),
				self.kimai.add_activity("Invented Doubled Planned Consulting"),
			],
		}
		customer = site_data.customer("Invented Planned Customer Ltd")
		new_customer = site_data.customer("Invented New Planned Customer Ltd")
		return {
			"held": held,
			"map": {
				"Customer": customer,
				"Project": site_data.project("Invented Planned Website", customer),
				"Activity": site_data.activity_type("Invented Planned Consulting"),
			},
			"create": {
				"Customer": new_customer,
				"Project": site_data.project("Invented New Planned Website", new_customer),
				"Activity": site_data.activity_type("Invented New Planned Consulting"),
			},
			"open": site_data.activity_type("Invented Doubled Planned Consulting"),
		}

	def state_of_the_site(self) -> dict:
		"""Everything a reconciliation could write on the site, as one value to compare."""
		return {
			"mappings": frappe.get_all(MAPPING, fields=["*"], order_by="name asc"),
			"notes": frappe.get_all(NOTE, fields=["*"], order_by="name asc"),
			"logs": frappe.get_all(LOG, fields=["*"]),
			"errors": frappe.get_all("Error Log", fields=["name"]),
			"records": [
				frappe.get_all(doctype, fields=["name", "modified"], order_by="name asc")
				for doctype in ("Customer", "Project", "Activity Type")
			],
		}

	def state_of_kimai(self) -> str:
		return repr((self.kimai.customers, self.kimai.projects, self.kimai.activities))

	def kind(self, answer: dict, kind: str) -> dict:
		return next(one for one in answer["kinds"] if one["kind"] == kind)

	def mapped(self, kind: str) -> dict[str, int]:
		rows = frappe.get_all(MAPPING, filters={"kind": kind}, fields=["target", "kimai_id"])
		return {row.target: row.kimai_id for row in rows}


class PlanTest(PlanCase):
	def test_the_plan_shows_per_kind_what_it_would_map_create_and_leave_open(self):
		records = self.some_of_each()

		answer = api.sync_plan(self.company)

		self.assertEqual(tuple(answer), ("plan", "writes", "remaining", "kinds"))
		self.assertEqual(answer["remaining"], 0)
		self.assertRegex(answer["plan"], r"\A[0-9a-f]{64}\Z")
		self.assertEqual(answer["writes"], 6)
		self.assertEqual([one["kind"] for one in answer["kinds"]], list(KINDS))
		for kind in KINDS:
			with self.subTest(kind=kind):
				shown = self.kind(answer, kind)
				self.assertEqual(tuple(shown), api_contract.SYNC_KIND_KEYS)
				self.assertTrue(shown["takes_part"])
				self.assertEqual(
					[(row["record"], row["kimai_id"]) for row in shown["map"]],
					[(records["map"][kind], records["held"][kind])],
				)
				self.assertEqual([row["record"] for row in shown["create"]], [records["create"][kind]])
				self.assertEqual((shown["map_total"], shown["create_total"]), (1, 1))
				self.assertEqual(
					(shown["map_more"], shown["create_more"], shown["open_more"]), (False, False, False)
				)
				for part in PARTS:
					for row in shown[part]:
						self.assertEqual(tuple(row), api_contract.SYNC_ROW_KEYS)
		# A project names the customer of Kimai it goes under, or none while the plan creates that customer.
		projects = self.kind(answer, "Project")
		self.assertEqual(
			[row["kimai_customer"] for row in (*projects["map"], *projects["create"])],
			[records["held"]["Customer"], None],
		)
		activities = self.kind(answer, "Activity")
		self.assertTrue(activities["map"][0]["hidden"])
		self.assertEqual(
			[(row["record"], row["kimai_id"], row["reason"]) for row in activities["open"]],
			[
				(records["open"], None, "ambiguous_name"),
				(None, records["held"]["doubled"][0], "ambiguous_name"),
				(None, records["held"]["doubled"][1], "ambiguous_name"),
			],
		)
		(foreign,) = self.kind(answer, "Customer")["open"]
		self.assertEqual(
			(foreign["kimai_id"], foreign["kimai_name"], foreign["reason"]),
			(records["held"]["foreign"], "Invented Foreign Planned Customer Ltd", "foreign"),
		)
		# Every row left open says why in a sentence, and a row to map or to create needs none.
		self.assertTrue(all(row["text"] for one in answer["kinds"] for row in one["open"]))
		self.assertFalse(any(row["text"] for one in answer["kinds"] for row in (*one["map"], *one["create"])))

	def test_the_plan_writes_nothing_to_erpnext_or_kimai(self):
		self.some_of_each()
		site, kimai = self.state_of_the_site(), self.state_of_kimai()

		first = api.sync_plan(self.company)
		second = api.sync_plan(self.company)

		self.assertEqual(first, second)
		self.assertEqual([request.method for request in self.kimai.requests if request.method != "GET"], [])
		self.assertEqual(self.state_of_kimai(), kimai)
		self.assertEqual(self.state_of_the_site(), site)
		self.assertFalse(frappe.cache.lock(run.lock_key(self.company)).locked())

	def test_a_kind_that_is_off_is_shown_as_taking_no_part(self):
		self.some_of_each()
		self.switch(sync_activity_types=ALL)

		answer = api.sync_plan(self.company)

		self.assertEqual([one["takes_part"] for one in answer["kinds"]], [False, False, True])
		self.assertEqual(answer["writes"], 2)
		for kind in ("Customer", "Project"):
			shown = self.kind(answer, kind)
			self.assertEqual((shown["map"], shown["create"], shown["open"]), ([], [], []))

	def test_each_list_is_cut_at_the_bound_and_says_how_many_rows_it_has(self):
		for number in range(5):
			site_data.activity_type(f"Invented Many Consulting {number}")
			self.kimai.add_customer(f"Invented Many Foreign Customer {number}")

		with patch.object(api_contract, "MAX_SYNC_ROWS", 3):
			answer = api.sync_plan(self.company)
			done = api.sync_confirm(self.company, plan=answer["plan"])

		activities, customers = self.kind(answer, "Activity"), self.kind(answer, "Customer")
		self.assertEqual(
			(len(activities["create"]), activities["create_total"], activities["create_more"]), (3, 5, True)
		)
		self.assertEqual(
			(len(customers["open"]), customers["open_total"], customers["open_more"]), (3, 5, True)
		)
		# What a confirmation writes are the rows the answer lists; the rest waits for the next plan.
		self.assertEqual((answer["writes"], answer["remaining"]), (3, 2))
		self.assertEqual((done["status"], done["created"]), ("done", 3))
		self.assertEqual(sorted(self.mapped("Activity")), [row["record"] for row in activities["create"]])
		self.assertEqual(api_contract.MAX_SYNC_ROWS, 100)


class PartTest(PlanCase):
	"""A site with more records than one answer lists: a confirmation writes the rows that were shown and no
	other, and the plans that follow hold the rest."""

	BOUND = 2

	def setUp(self):
		super().setUp()
		bound = patch.object(api_contract, "MAX_SYNC_ROWS", self.BOUND)
		bound.start()
		self.addCleanup(bound.stop)

	def many(self) -> dict:
		"""Of each kind more records to map and more to create than the bound, more records of Kimai nobody names,
		and two projects whose customers stand at the two ends of the list of customers."""
		known, records = {}, {"Customer": [], "Project": [], "Activity": []}
		for number in range(3):
			name = f"Invented Part Known Customer {number} Ltd"
			known[site_data.customer(name)] = self.kimai.add_customer(name)
			name = f"Invented Part Known Consulting {number}"
			known[site_data.activity_type(name)] = self.kimai.add_activity(name)
			self.kimai.add_customer(f"Invented Part Foreign Customer {number} Ltd")
		for number in range(5):
			records["Customer"].append(site_data.customer(f"Invented Part New Customer {number} Ltd"))
			records["Activity"].append(site_data.activity_type(f"Invented Part New Consulting {number}"))
		# The project that comes first in the order of the plan belongs to the customer that comes last.
		first = site_data.project("Invented Part A Website", records["Customer"][-1])
		second = site_data.project("Invented Part B Website", records["Customer"][0])
		records["Project"] = sorted([first, second])
		return {"known": known, "new": records, "late": first, "early": second}

	def listed(self, answer: dict) -> dict[str, list[str]]:
		"""The records of ERPNext an answer lists to map or to create, by kind."""
		return {
			one["kind"]: [row["record"] for part in ("map", "create") for row in one[part]]
			for one in answer["kinds"]
		}

	def test_a_confirmation_writes_exactly_the_rows_the_plan_listed(self):
		records = self.many()
		everything = sorted([*records["known"], *(one for kind in records["new"].values() for one in kind)])

		answer = api.sync_plan(self.company)

		customers, projects, activities = answer["kinds"]
		self.assertEqual(
			[(len(one["map"]), one["map_total"], one["map_more"]) for one in (customers, activities)],
			[(2, 3, True), (2, 3, True)],
		)
		self.assertEqual(
			[
				(len(one["create"]), one["create_total"], one["create_more"])
				for one in (customers, activities)
			],
			[(2, 5, True), (2, 5, True)],
		)
		self.assertEqual(
			(len(customers["open"]), customers["open_total"], customers["open_more"]), (2, 3, True)
		)
		# The project of the customer the answer does not list waits with it, although it comes first.
		self.assertEqual([row["record"] for row in projects["create"]], [records["early"]])
		self.assertEqual((projects["create_total"], projects["create_more"]), (2, True))
		self.assertIn(
			frappe.db.get_value("Project", records["early"], "customer"),
			[row["record"] for row in customers["create"]],
		)
		listed = self.listed(answer)
		self.assertEqual(answer["writes"], sum(len(rows) for rows in listed.values()))
		self.assertEqual((answer["writes"], answer["remaining"]), (9, len(everything) - 9))

		done = api.sync_confirm(self.company, plan=answer["plan"])

		self.assertEqual(
			(done["status"], done["mapped"], done["created"], done["failed"], done["stopped"]),
			("done", 4, 5, 0, None),
		)
		for kind in KINDS:
			with self.subTest(kind=kind):
				self.assertEqual(sorted(self.mapped(kind)), sorted(listed[kind]))
		self.assertEqual(self.sent("POST"), {"Customer": 2, "Project": 1, "Activity": 2})
		for row in (*customers["map"], *activities["map"]):
			self.assertEqual(records["known"][row["record"]], row["kimai_id"])

	def test_the_plans_that_follow_offer_the_rest_until_nothing_is_left(self):
		records = self.many()
		everything = sorted([*records["known"], *(one for kind in records["new"].values() for one in kind)])
		written, rounds = [], 0

		while True:
			answer = api.sync_plan(self.company)
			if not answer["writes"]:
				break
			listed = [record for rows in self.listed(answer).values() for record in rows]
			# No plan offers what an earlier one wrote, and none holds a project before its customer.
			self.assertEqual(set(listed) & set(written), set())
			for row in self.kind(answer, "Project")["create"]:
				customer = frappe.db.get_value("Project", row["record"], "customer")
				self.assertTrue(
					customer in self.mapped("Customer") or customer in self.listed(answer)["Customer"]
				)
			done = api.sync_confirm(self.company, plan=answer["plan"])
			self.assertEqual((done["status"], done["failed"]), ("done", 0))
			self.assertEqual(done["mapped"] + done["created"], len(listed))
			written += listed
			rounds += 1
			self.assertLess(rounds, 10)

		self.assertEqual((answer["remaining"], sorted(written)), (0, everything))
		self.assertGreater(rounds, 1)
		self.assertEqual(len(self.kimai.customers), 3 + 3 + 5)
		late = self.kimai.projects[self.mapped("Project")[records["late"]]]
		self.assertEqual(
			late.customer,
			self.mapped("Customer")[frappe.db.get_value("Project", records["late"], "customer")],
		)

	def test_a_name_of_kimai_is_data_of_its_row_and_stands_in_no_sentence(self):
		hostile = "Invented <img src=x onerror=alert(1)> & Co"
		held = self.kimai.add_customer(hostile)
		self.kimai.add_customer(hostile)

		answer = api.sync_plan(self.company)

		rows = self.kind(answer, "Customer")["open"]
		self.assertEqual((rows[0]["kimai_id"], rows[0]["kimai_name"]), (held, hostile))
		for row in rows:
			self.assertNotIn("<", row["text"])
			self.assertNotIn("Invented", row["text"])

	def test_a_kimai_that_cannot_be_read_is_a_refusal_with_its_reason_and_nothing_written(self):
		self.some_of_each()
		site = self.state_of_the_site()
		self.kimai.fail_next(ErrorCode.UNREACHABLE)

		with self.assertRaises(frappe.ValidationError) as refused:
			api.sync_plan(self.company)

		self.assertNotIsInstance(refused.exception, frappe.PermissionError)
		self.assertIn("Kimai", str(refused.exception))
		self.assertEqual(self.state_of_the_site(), site)

	def test_settings_without_an_address_are_refused_before_kimai_is_asked(self):
		frappe.db.set_value("Kimai Connection", self.company, "kimai_url", "")

		with self.assertRaises(frappe.ValidationError):
			api.sync_plan(self.company)

		self.assertEqual(self.kimai.requests, [])


class ConfirmTest(PlanCase):
	def test_the_confirmed_run_does_what_the_plan_showed_and_nothing_else(self):
		records = self.some_of_each()
		plan = api.sync_plan(self.company)

		done = api.sync_confirm(self.company, plan=plan["plan"])

		self.assertEqual(tuple(done), ANSWERS["sync_confirm"])
		self.assertEqual(
			(
				done["status"],
				done["mapped"],
				done["created"],
				done["failed"],
				done["stopped"],
				done["failures"],
			),
			("done", 3, 3, 0, None, []),
		)
		for kind in KINDS:
			with self.subTest(kind=kind):
				shown, mapped = self.kind(plan, kind), self.mapped(kind)
				to_map = {row["record"]: row["kimai_id"] for row in shown["map"]}
				to_create = [row["record"] for row in shown["create"]]
				self.assertEqual({record: mapped[record] for record in to_map}, to_map)
				self.assertEqual(sorted(mapped), sorted([*to_map, *to_create]))
				self.assertEqual(len(mapped), shown["map_total"] + shown["create_total"])
				# Each created record is a new one of Kimai under the name the plan showed.
				store = getattr(
					self.kimai, {"Customer": "customers", "Project": "projects"}.get(kind, "activities")
				)
				for row in shown["create"]:
					self.assertNotIn(mapped[row["record"]], records["held"].values())
					self.assertEqual(store[mapped[row["record"]]].name, row["name"])
		self.assertEqual(self.sent("POST"), {"Customer": 1, "Project": 1, "Activity": 1})
		self.assertEqual(self.sent("PATCH"), {"Customer": 0, "Project": 0, "Activity": 0})
		# What was left open is open still, and nothing is left to write.
		after = api.sync_plan(self.company)
		self.assertEqual(after["writes"], 0)
		for kind in KINDS:
			self.assertEqual(self.kind(after, kind)["open"], self.kind(plan, kind)["open"])
		self.assertEqual(len(self.logs()), 1)

	def test_a_plan_that_is_out_of_date_is_refused_and_nothing_is_written(self):
		def mapped_by_hand(customer: str) -> None:
			frappe.get_doc(
				{
					"doctype": MAPPING,
					"company": self.company,
					"kind": "Customer",
					"kimai_id": self.kimai.add_customer("Invented By Hand Ltd"),
					"target": customer,
				}
			).insert(ignore_permissions=True)

		changes = {
			"a record of kimai was added": lambda _: self.kimai.add_customer("Invented Stale Customer Ltd"),
			"a record of erpnext was added": lambda _: site_data.activity_type("Invented Later Consulting"),
			"a record was mapped by hand": mapped_by_hand,
			"creating was switched off": lambda _: self.switch(**EVERY_KIND, sync_create=0),
			"a kind was switched off": lambda _: self.switch(sync_customers=ALL, sync_projects=ALL),
		}
		for number, (label, change) in enumerate(changes.items()):
			with self.subTest(change=label):
				self.switch(**EVERY_KIND, sync_create=1)
				customer = site_data.customer(f"Invented Stale Customer Ltd {number}")
				site_data.activity_type(f"Invented Stale Consulting {number}")
				plan = api.sync_plan(self.company)
				self.assertGreater(plan["writes"], 0)
				change(customer)
				site, kimai = self.state_of_the_site(), self.state_of_kimai()
				writes = self.writes()

				done = api.sync_confirm(self.company, plan=plan["plan"])

				self.assertEqual(
					(done["status"], done["mapped"], done["created"], done["failed"]), ("stale", 0, 0, 0)
				)
				self.assertTrue(done["message"])
				self.assertEqual(self.writes(), writes)
				self.assertEqual(self.state_of_kimai(), kimai)
				self.assertEqual(self.state_of_the_site(), site)
				self.assertNotEqual(api.sync_plan(self.company)["plan"], plan["plan"])
				self.assertFalse(frappe.cache.lock(run.lock_key(self.company)).locked())

	def test_a_customer_mapped_to_another_record_of_kimai_since_the_plan_makes_it_out_of_date(self):
		"""The plan shows the customer of Kimai a project would be created under. With the customers off their
		list is not compared, so the row of the project alone says that the mapping of its customer changed."""
		self.switch(sync_projects=ALL)
		first = self.kimai.add_customer("Invented First Home Ltd")
		second = self.kimai.add_customer("Invented Second Home Ltd")
		customer = site_data.customer("Invented Moving Customer Ltd")

		def map_to(kimai_id: int) -> None:
			frappe.db.delete(MAPPING, {"kind": "Customer", "target": customer})
			frappe.get_doc(
				{
					"doctype": MAPPING,
					"company": self.company,
					"kind": "Customer",
					"kimai_id": kimai_id,
					"target": customer,
				}
			).insert(ignore_permissions=True)

		map_to(first)
		project = site_data.project("Invented Moving Website", customer)
		plan = api.sync_plan(self.company)
		(row,) = self.kind(plan, "Project")["create"]
		self.assertEqual((row["record"], row["kimai_customer"]), (project, first))
		map_to(second)

		done = api.sync_confirm(self.company, plan=plan["plan"])

		self.assertEqual((done["status"], self.writes(), self.mapped("Project")), ("stale", 0, {}))
		(row,) = self.kind(api.sync_plan(self.company), "Project")["create"]
		self.assertEqual(row["kimai_customer"], second)

	def test_a_plan_nobody_made_is_refused_like_one_out_of_date(self):
		site_data.activity_type("Invented Unplanned Consulting")

		done = api.sync_confirm(self.company, plan=A_PLAN)

		self.assertEqual((done["status"], self.writes(), self.mapped("Activity")), ("stale", 0, {}))

	def test_a_confirmation_that_names_no_plan_is_refused_by_the_contract(self):
		site_data.activity_type("Invented Unnamed Consulting")
		# A value that is no text never reaches the method: Frappe refuses it by the type the method names.
		for value in (None, "", "yes", A_PLAN.upper(), A_PLAN + "0"):
			with self.subTest(value=value), self.assertRaises(frappe.ValidationError):
				api.sync_confirm(self.company, plan=value)
			self.assertEqual(frappe.local.response.pop("refusal"), "bad_plan")
		self.assertEqual(self.kimai.requests, [])

	def test_while_a_run_holds_the_lock_the_confirmation_says_so_and_writes_nothing(self):
		site_data.activity_type("Invented Busy Consulting")
		plan = api.sync_plan(self.company)
		lock = frappe.cache.lock(run.lock_key(self.company), timeout=60, blocking=False)
		self.assertTrue(lock.acquire())
		self.addCleanup(run._release, lock)

		done = api.sync_confirm(self.company, plan=plan["plan"])

		self.assertEqual((done["status"], done["created"], self.writes()), ("busy", 0, 0))
		self.assertTrue(done["message"])

	def test_what_failed_is_named_with_its_reason_and_the_list_is_cut_at_the_bound(self):
		# One bound cuts the lists of a plan and the list of what failed, and a plan is the rows its answer lists:
		# two failures under a bound of one are a record of each of two kinds.
		customer = site_data.customer("Invented Failing Customer Ltd")
		site_data.activity_type("Invented Failing Consulting")
		self.kimai.revoke("create_customer")
		self.kimai.revoke("create_activity")

		with patch.object(api_contract, "MAX_SYNC_ROWS", 1):
			plan = api.sync_plan(self.company)
			done = api.sync_confirm(self.company, plan=plan["plan"])

		self.assertEqual((done["status"], done["created"], done["failed"]), ("done", 0, 2))
		self.assertEqual((done["failures_total"], done["failures_more"]), (2, True))
		(failure,) = done["failures"]
		self.assertEqual(tuple(failure), api_contract.SYNC_FAILURE_KEYS)
		self.assertEqual(
			(failure["kind"], failure["record"], failure["code"]),
			("Customer", customer, "permission_missing"),
		)
		self.assertIn("create_customer", failure["text"])

	def test_a_confirmation_that_runs_out_of_time_says_so_and_the_next_plan_offers_the_rest(self):
		for number in range(3):
			site_data.activity_type(f"Invented Slow Consulting {number}")
		plan = api.sync_plan(self.company)
		ticks = iter([0.0, 0.0, 10_000.0, 10_000.0])

		with patch.object(run, "clock", lambda: next(ticks)):
			done = api.sync_confirm(self.company, plan=plan["plan"])

		self.assertEqual((done["status"], done["created"], done["stopped"]), ("done", 1, "time_budget"))
		self.assertTrue(done["message"])
		self.assertEqual(api.sync_plan(self.company)["writes"], 2)

	def test_no_answer_holds_the_token(self):
		"""The token as the name of a record of Kimai, in the reasons of a refused create and in the text of a
		transport error: no answer of the three methods and no refusal carries it."""
		self.kimai.add_customer(f"Invented {TOKEN} Customer")
		site_data.customer("Invented Refused With A Token Ltd")
		site_data.activity_type("Invented Token Consulting")
		answers = [api.sync_plan(self.company)]
		answer = self.kimai.transport()
		waiting = [
			{
				"code": 400,
				"message": f"Validation Failed for Bearer {TOKEN}",
				"errors": {"children": {"name": {"errors": [f"Refused with {TOKEN}"]}}},
			}
		]

		def refusing(request):
			if request.method == "POST" and waiting:
				self.kimai.answer_next(400, waiting.pop())
			return answer(request)

		def failing(request):
			raise TransportError(
				ErrorCode.TLS, f"invented: Bearer {TOKEN} to https://kimai.example.com/?t={TOKEN}"
			)

		with patch.object(kimai_site, "transport", refusing):
			answers.append(api.sync_confirm(self.company, plan=answers[0]["plan"]))
		with (
			patch.object(kimai_site, "transport", failing),
			self.assertRaises(frappe.ValidationError) as refused,
		):
			api.sync_plan(self.company)
		answers.append(str(refused.exception))
		with patch("frappe.enqueue", return_value=MagicMock()):
			answers.append(api.sync_now(self.company))

		self.assertEqual((answers[1]["created"], answers[1]["failures"][0]["code"]), (1, "record_refused"))
		self.assertEqual(answers[0]["kinds"][0]["open_total"], 1)
		text = json.dumps(answers, default=str) + json.dumps(frappe.get_message_log(), default=str)
		self.assertNotIn(TOKEN, text)


class SyncNowTest(PlanCase):
	def test_sync_now_queues_the_run_once(self):
		with (
			patch("frappe.enqueue", return_value=MagicMock()) as enqueue,
			patch("frappe.utils.background_jobs.is_job_enqueued", return_value=False),
		):
			answer = api.sync_now(self.company)

		self.assertEqual(answer, {"queued": True, "job": run.job_id(self.company), "noted": 0})
		enqueue.assert_called_once_with(
			run.JOB_METHOD,
			queue="short",
			job_id=run.job_id(self.company),
			deduplicate=True,
			company=self.company,
		)
		self.assertEqual(self.kimai.requests, [])

	def test_sync_now_answers_how_many_records_are_noted_for_kimai(self):
		"""A run works off what is noted and leaves a record in the sync log only when it had something to do, so
		the answer says whether there is anything."""
		site_data.customer("Invented Noted Customer Ltd")
		site_data.activity_type("Invented Noted Consulting")
		self.assertEqual(len(self.notes()), 2)

		with (
			patch("frappe.enqueue", return_value=MagicMock()),
			patch("frappe.utils.background_jobs.is_job_enqueued", return_value=False),
		):
			answer = api.sync_now(self.company)

		self.assertEqual(answer, {"queued": True, "job": run.job_id(self.company), "noted": 2})
		self.assertEqual((self.kimai.requests, len(self.notes())), ([], 2))

	def test_a_run_that_is_queued_or_running_already_is_not_queued_again(self):
		with (
			patch("frappe.enqueue") as enqueue,
			patch("frappe.utils.background_jobs.is_job_enqueued", return_value=True),
		):
			self.assertEqual(
				api.sync_now(self.company), {"queued": False, "job": run.job_id(self.company), "noted": 0}
			)
		enqueue.assert_not_called()
		with (
			patch("frappe.enqueue", return_value=None),
			patch("frappe.utils.background_jobs.is_job_enqueued", return_value=False),
		):
			self.assertEqual(
				api.sync_now(self.company), {"queued": False, "job": run.job_id(self.company), "noted": 0}
			)


class AccessTest(PlanCase):
	def call(self, name: str):
		arguments = {"company": self.company, **({"plan": A_PLAN} if name == "sync_confirm" else {})}
		with patch("frappe.enqueue", return_value=MagicMock()):
			return getattr(api, name)(**arguments)

	def test_the_three_methods_are_those_of_the_contract_and_for_the_system_manager(self):
		self.assertEqual(api_contract.SYNC_METHODS, SYNC_METHODS)
		self.assertEqual(api_contract.SYNC_ROLE, "System Manager")
		self.assertNotIn(api_contract.SYNC_ROLE, api_contract.PAGE_ROLES)
		verbs = {method.name: method.verb for method in api_contract.METHODS if method.name in SYNC_METHODS}
		# The plan reads only, yet it sends the stored token to Kimai, so no link may start it.
		self.assertEqual(verbs, dict.fromkeys(SYNC_METHODS, "POST"))

	def test_a_system_manager_who_holds_no_other_role_may_call_all_three(self):
		site_data.activity_type("Invented System Manager Consulting")
		frappe.set_user(SYSTEM_MANAGER)
		self.assertNotIn("Accounts Manager", frappe.get_roles())

		plan = api.sync_plan(self.company)
		done = api.sync_confirm(self.company, plan=plan["plan"])
		queued = self.call("sync_now")

		self.assertEqual(
			(plan["writes"], done["status"], done["created"], queued["queued"]), (1, "done", 1, True)
		)

	def test_an_accounts_manager_who_may_write_the_settings_reaches_none_of_them(self):
		site_data.activity_type("Invented Accounts Manager Consulting")
		frappe.set_user(ACCOUNTS_MANAGER)
		self.assertTrue(frappe.has_permission(CONNECTION, "write"))
		self.assertNotIn("System Manager", frappe.get_roles())

		for name in SYNC_METHODS:
			with self.subTest(method=name), self.assertRaises(frappe.PermissionError):
				self.call(name)
			self.assertEqual(frappe.local.response.pop("refusal"), "not_permitted")

		self.assertEqual((self.kimai.requests, self.mapped("Activity")), ([], {}))

	def test_a_guest_reaches_none_of_them(self):
		frappe.set_user("Guest")

		for name in SYNC_METHODS:
			with self.subTest(method=name), self.assertRaises(frappe.PermissionError):
				self.call(name)

		self.assertEqual(self.kimai.requests, [])

	def test_the_operations_answer_code_of_the_site_what_the_methods_answer(self):
		site_data.activity_type("Invented Operated Consulting")

		plan = operations.sync_plan(self.company)
		asked = api.sync_plan(self.company)
		done = operations.sync_confirm(self.company, plan["plan"])

		self.assertEqual(plan, asked)
		self.assertEqual((done["status"], done["created"]), ("done", 1))
		self.assertEqual(reconcile.plan(self.company).writes, 0)


class FormScriptTest(PlanCase):
	"""The dialog of the form, read as a file. What a browser does with it is not exercised here."""

	def script(self) -> str:
		return FORM_SCRIPT.read_text(encoding="utf-8")

	def test_the_script_calls_its_six_methods_and_no_other_of_the_api(self):
		named = set(re.findall(r"[\"'](stempelwerk\.[A-Za-z0-9_.]+)[\"']", self.script()))

		self.assertEqual(
			named,
			{
				"stempelwerk.api.sync_plan",
				"stempelwerk.api.sync_confirm",
				"stempelwerk.api.sync_now",
				"stempelwerk.api.project_fields_plan",
				"stempelwerk.api.project_fields_on",
				"stempelwerk.api.project_fields_off",
				# Asked of the connection itself, and none of the methods of the page.
				"stempelwerk.stempelwerk.doctype.kimai_connection.kimai_connection.sharing",
			},
		)
		for name in (*SYNC_METHODS, *(method.name for method in api_contract.PROJECT_FIELDS_METHODS)):
			self.assertTrue(callable(getattr(api, name)))

	def test_the_script_builds_its_lists_from_text_and_never_from_markup(self):
		script = self.script()

		for markup in (
			"innerHTML",
			"outerHTML",
			"insertAdjacentHTML",
			".html(",
			".append(`",
			"$(`",
			"document.write",
		):
			with self.subTest(markup=markup):
				self.assertNotIn(markup, script)
		self.assertIn("textContent", script)

	def test_the_script_offers_the_dialog_to_the_system_manager_and_confirms_with_the_plan_it_showed(self):
		script = self.script()

		self.assertIn('frappe.user.has_role("System Manager")', script)
		self.assertIn("frappe.ui.Dialog", script)
		# The confirmation sends the checksum of the plan on the screen, and the button is off while the
		# plan would write nothing.
		self.assertRegex(script, r"args:\s*\{\s*company,\s*plan:")
		self.assertRegex(script, r"writes\s*(===|<=|<)\s*[01]|!\s*\w+\.writes")
		self.assertIn('"stale"', script)

	def test_the_script_numbers_its_readings_of_the_plan_and_holds_read_again_while_one_is_under_way(self):
		"""As far as the file shows it; the stand-in desk of the harness drives two readings whose answers cross
		(stempelwerk/tests/page_harness/settings_form.test.js)."""
		script = self.script()

		# An answer is taken only when its number is still the one of the dialog.
		self.assertRegex(script, r"dialog\.plan_request\s*(\+=\s*1|=\s*[^;]*\+\s*1)")
		self.assertRegex(script, r"!==\s*dialog\.plan_request")
		self.assertRegex(script, r"get_secondary_btn\(\)\.prop\(\"disabled\"")

	def test_the_script_does_not_promise_a_record_of_a_run_that_had_nothing_to_do(self):
		script = self.script()

		# A run without a note, with skipped notes only or beside another run writes no record in the sync log.
		self.assertNotIn("shows what it did", script)
		self.assertIn("noted", script)
