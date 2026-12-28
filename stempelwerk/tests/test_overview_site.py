"""The overview and its entries on a real site: what the two calls of the page answer for a period, a customer and a
state, read with the rights of the user who asks. All data is invented.

The Timesheets are made by the fetch from a fake Kimai, as on a site in use; a state the fetch reaches only over
several runs (a pending mark, a stale reason, an empty state) is written onto the stored Timesheet directly. Every
begin is around noon at +01:00, so the day of an entry is the same in every time zone a test site may have."""

import json
import re
from datetime import date, datetime

import frappe
from frappe.permissions import add_user_permission

from stempelwerk import api, api_contract, operations
from stempelwerk.overview import site as overview_site
from stempelwerk.tests import site_data
from stempelwerk.tests.fetch_case import FetchCase
from stempelwerk.timesheet_fields import EXPORT_PENDING, EXPORTED_AT, KIMAI_ID, STALE, STATE

PROJECTS_USER = "stempelwerk-overview-projects@example.com"
ACCOUNTS_USER = "stempelwerk-overview-accounts@example.com"
RESTRICTED_USER = "stempelwerk-overview-restricted@example.com"
# A role of the page that ERPNext gives no right on Timesheet (timesheet.json at v16.61.0, permissions).
PROJECTS_MANAGER = "stempelwerk-overview-manager@example.com"
# A role that reads Timesheets, is none of the page and has no right on Customer.
MANUFACTURING_USER = "stempelwerk-overview-manufacturing@example.com"
WITHOUT_ROLE = "stempelwerk-overview-no-role@example.com"
USERS = {
	PROJECTS_USER: ("Projects User",),
	ACCOUNTS_USER: ("Accounts User",),
	RESTRICTED_USER: ("Accounts User",),
	PROJECTS_MANAGER: ("Projects Manager",),
	MANUFACTURING_USER: ("Manufacturing User",),
	WITHOUT_ROLE: (),
}

NOVEMBER = "2026-11"
MOMENT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}")


def answer_keys(name: str) -> set[str]:
	return set(next(method.answer for method in api_contract.METHODS if method.name == name))


class OverviewCase(FetchCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(self.forget_refusals)

	def as_user(self, email: str):
		"""Go on as one of USERS, made with its roles inside the transaction of the test, which takes it back."""
		frappe.set_user("Administrator")
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": "Invented",
					"send_welcome_email": 0,
					"user_type": "System User",
					"roles": [{"role": role} for role in USERS[email]],
				}
			).insert(ignore_permissions=True)
			# What Frappe remembers of a user outlives the transaction.
			self.addCleanup(frappe.clear_cache, user=email)
		frappe.set_user(email)

	def forget_refusals(self):
		# A refused call leaves its code in the response and its message in the log; no later test starts with them.
		for key in api_contract.REFUSAL_KEYS:
			frappe.local.response.pop(key, None)
		frappe.clear_messages()

	def at(self, day: int, hour: int = 12, minute: int = 0, month: int = 11) -> datetime:
		return datetime(2026, month, day, hour, minute)

	def overview(self, period: str = NOVEMBER, customer: str | None = None) -> dict:
		return api.overview(period=period, customer=customer)

	def entries(self, period: str = NOVEMBER, **arguments) -> dict:
		return api.entries(period=period, **arguments)

	def ids(self, answer: dict) -> list[int]:
		return [entry["kimai_id"] for entry in answer["entries"]]

	def set_values(self, entry_id: int, **values):
		frappe.db.set_value("Timesheet", self.timesheet(entry_id).name, values, update_modified=False)


class OverviewTest(OverviewCase):
	"""Five entries in November and one in December: three mapped ones of two customers, one whose project is not
	mapped, and one whose customer and project are not. The fetch marked all of them; afterwards the mark of one is
	pending, one has none, and one Timesheet is stale."""

	def setUp(self):
		super().setUp()
		self.customer_b = site_data.customer(name="Overview Test Customer B")
		self.project_b = site_data.project(name="Overview Test Project B", customer=self.customer_b)
		self.kimai_customer_b = self.kimai.add_customer("Invented Second Ltd")
		self.kimai_project_b = self.kimai.add_project("Invented Shop", customer=self.kimai_customer_b)
		self.map("Customer", self.kimai_customer_b, self.customer_b)
		self.map("Project", self.kimai_project_b, self.project_b)
		self.unknown_project = self.kimai.add_project("Invented Unknown", customer=self.kimai_customer)
		self.stranger = self.kimai.add_customer("Invented Stranger Ltd")
		self.stranger_project = self.kimai.add_project("Invented Stranger Project", customer=self.stranger)

		self.first = self.entry(begin=self.at(3), minutes=60, description="Invented first hour")
		self.second = self.entry(begin=self.at(3, 13, 30), minutes=30)
		self.third = self.entry(begin=self.at(4), minutes=90, project=self.kimai_project_b)
		self.no_project = self.entry(begin=self.at(5), minutes=45, project=self.unknown_project)
		self.no_customer = self.entry(begin=self.at(5, 13), minutes=15, project=self.stranger_project)
		self.december = self.entry(begin=self.at(1, month=12), minutes=60)
		result = self.run_fetch()
		self.assertIsNone(result.error_code)
		self.assertEqual(self.kimai_timesheets(), 6)

		self.set_values(self.second, **{EXPORTED_AT: None, EXPORT_PENDING: 1})
		self.set_values(self.third, **{EXPORTED_AT: None, EXPORT_PENDING: 0})
		self.set_values(self.first, **{STALE: "Changed"})

	# --- the overview ---------------------------------------------------------------------------------------------

	def test_the_overview_answers_the_totals_per_state_of_the_period(self):
		answer = self.overview()

		self.assertEqual(set(answer), answer_keys("overview"))
		self.assertEqual(answer["period"], {"value": NOVEMBER, "first": "2026-11-01", "last": "2026-11-30"})
		self.assertIsNone(answer["customer"])
		self.assertEqual(
			answer["totals"],
			{
				"all": {"entries": 5, "hours": 4.0},
				"mapped": {"entries": 3, "hours": 3.0},
				"unmapped": {"entries": 2, "hours": 1.0},
				"stale": {"entries": 1, "hours": 1.0},
				"mark_set": {"entries": 3, "hours": 2.0},
				"mark_pending": {"entries": 1, "hours": 0.5},
			},
		)
		self.assertEqual(answer["missing"], {"Customer": 1, "Project": 2, "Activity": 0, "User": 0})
		# What Frappe sends as the answer of a request.
		self.assertEqual(json.loads(frappe.as_json(answer)), answer)

	def test_the_overview_lists_the_customers_of_the_period_and_the_total_without_one(self):
		frappe.db.set_value("Customer", self.customer, "customer_name", "Aardvark Example Ltd")
		frappe.db.set_value("Customer", self.customer_b, "customer_name", "Zebra Example Ltd")

		answer = self.overview()

		self.assertEqual(
			answer["customers"],
			[
				{
					"customer": self.customer,
					"label": "Aardvark Example Ltd",
					"entries": 3,
					"hours": 2.25,
					"unmapped": 1,
				},
				{
					"customer": self.customer_b,
					"label": "Zebra Example Ltd",
					"entries": 1,
					"hours": 1.5,
					"unmapped": 0,
				},
			],
		)
		self.assertEqual(answer["without_customer"], {"entries": 1, "hours": 0.25})

	def test_a_customer_narrows_the_totals_and_leaves_the_customers_of_the_period_whole(self):
		whole = self.overview()

		answer = self.overview(customer=self.customer)

		self.assertEqual(answer["customer"], self.customer)
		self.assertEqual(answer["totals"]["all"], {"entries": 3, "hours": 2.25})
		self.assertEqual(answer["totals"]["mapped"], {"entries": 2, "hours": 1.5})
		self.assertEqual(answer["totals"]["unmapped"], {"entries": 1, "hours": 0.75})
		self.assertEqual(answer["totals"]["mark_pending"], {"entries": 1, "hours": 0.5})
		self.assertEqual(answer["missing"], {"Customer": 0, "Project": 1, "Activity": 0, "User": 0})
		self.assertEqual(answer["customers"], whole["customers"])
		self.assertEqual(answer["without_customer"], whole["without_customer"])

	def test_the_value_for_no_customer_counts_the_entries_without_one(self):
		answer = self.overview(customer=api_contract.NO_CUSTOMER)

		self.assertEqual(answer["customer"], api_contract.NO_CUSTOMER)
		self.assertEqual(answer["totals"]["all"], {"entries": 1, "hours": 0.25})
		self.assertEqual(answer["totals"]["unmapped"], {"entries": 1, "hours": 0.25})
		self.assertEqual(answer["missing"], {"Customer": 1, "Project": 1, "Activity": 0, "User": 0})
		self.assertEqual(len(answer["customers"]), 2)

	def test_a_customer_without_entries_in_the_period_counts_nothing_and_is_not_refused(self):
		answer = self.overview(customer="Invented Nobody Ltd")

		self.assertEqual(answer["totals"]["all"], {"entries": 0, "hours": 0.0})
		self.assertEqual(len(answer["customers"]), 2)

	def test_the_period_bounds_what_is_counted_with_both_days_included(self):
		self.assertEqual(self.overview("2026-12")["totals"]["all"], {"entries": 1, "hours": 1.0})
		self.assertEqual(self.overview("2026-11-04..2026-11-05")["totals"]["all"]["entries"], 3)
		self.assertEqual(self.overview("2026-11-05..2026-12-01")["totals"]["all"]["entries"], 3)
		empty = self.overview("2026-10")
		self.assertEqual(empty["totals"]["all"], {"entries": 0, "hours": 0.0})
		self.assertEqual(empty["customers"], [])
		self.assertEqual(empty["without_customer"], {"entries": 0, "hours": 0.0})

	def test_only_timesheets_of_the_app_that_are_not_cancelled_count(self):
		self.set_values(self.third, docstatus=2)
		self.set_values(self.second, **{KIMAI_ID: None})

		self.assertEqual(self.overview()["totals"]["all"], {"entries": 3, "hours": 2.0})
		self.assertEqual(self.ids(self.entries()), [self.no_customer, self.no_project, self.first])

	def test_an_empty_state_counts_as_unmapped_in_the_totals_and_in_the_list(self):
		self.set_values(self.third, **{STATE: None})

		totals = self.overview()["totals"]

		self.assertEqual((totals["mapped"]["entries"], totals["unmapped"]["entries"]), (2, 3))
		self.assertEqual(
			self.ids(self.entries(state="unmapped")), [self.no_customer, self.no_project, self.third]
		)
		self.assertEqual(self.ids(self.entries(state="mapped")), [self.second, self.first])

	def test_what_was_imported_stays_readable_while_the_import_is_switched_off(self):
		self.settings(enabled=0)

		self.assertEqual(self.overview()["totals"]["all"]["entries"], 5)
		self.assertEqual(self.entries()["total"], 5)

	# --- the export mark ------------------------------------------------------------------------------------------

	def test_the_overview_says_whether_the_export_mark_is_switched_on(self):
		self.assertIs(overview_site.export_mark_on(self.company), True)
		self.assertIs(self.overview()["export_mark"], True)

		self.settings(mark_after_import=0)

		self.assertIs(overview_site.export_mark_on(self.company), False)
		self.assertIs(self.overview()["export_mark"], False)

		self.settings(mark_after_import=1)

		self.assertIs(self.overview()["export_mark"], True)

	def test_the_marks_are_counted_and_filtered_whether_the_export_mark_is_switched_on_or_not(self):
		def marks() -> tuple:
			totals = self.overview()["totals"]
			return (
				totals["mark_set"],
				totals["mark_pending"],
				self.ids(self.entries(state="mark_set")),
				self.ids(self.entries(state="mark_pending")),
			)

		# What the Timesheets hold: three marks with the time they were set, and one that is pending.
		november = {KIMAI_ID: ["is", "set"], "start_date": ["between", ["2026-11-01", "2026-11-30"]]}
		held = (
			frappe.db.count("Timesheet", {**november, EXPORTED_AT: ["is", "set"]}),
			frappe.db.count("Timesheet", {**november, EXPORT_PENDING: 1}),
		)
		self.assertEqual(held, (3, 1))
		switched_on = marks()
		self.assertEqual(
			switched_on,
			(
				{"entries": 3, "hours": 2.0},
				{"entries": 1, "hours": 0.5},
				[self.no_customer, self.no_project, self.first],
				[self.second],
			),
		)

		self.settings(mark_after_import=0)

		self.assertIs(self.overview()["export_mark"], False)
		self.assertEqual(marks(), switched_on)

	# --- the entries ----------------------------------------------------------------------------------------------

	def test_the_entries_are_listed_latest_day_and_start_first_with_the_request_as_read(self):
		answer = self.entries()

		self.assertEqual(set(answer), answer_keys("entries"))
		self.assertEqual(
			self.ids(answer), [self.no_customer, self.no_project, self.third, self.second, self.first]
		)
		self.assertEqual(answer["period"]["value"], NOVEMBER)
		self.assertEqual((answer["customer"], answer["state"], answer["page"]), (None, "all", 1))
		self.assertEqual((answer["page_size"], answer["total"], answer["remaining"]), (100, 5, 0))
		self.assertIs(answer["more"], False)
		self.assertEqual(
			answer["days"],
			[
				{"date": "2026-11-05", "entries": 2, "hours": 1.0},
				{"date": "2026-11-04", "entries": 1, "hours": 1.5},
				{"date": "2026-11-03", "entries": 2, "hours": 1.5},
			],
		)
		for entry in answer["entries"]:
			self.assertEqual(set(entry), set(api_contract.ENTRY_KEYS))
		self.assertEqual(json.loads(frappe.as_json(answer)), answer)

	def test_an_entry_names_its_timesheet_its_parts_and_its_states(self):
		frappe.db.set_value("Customer", self.customer, "customer_name", "Aardvark Example Ltd")
		doc = self.timesheet(self.first)

		entry = self.entries()["entries"][-1]

		self.assertEqual(entry["timesheet"], doc.name)
		self.assertEqual(entry["kimai_id"], self.first)
		self.assertEqual(entry["date"], "2026-11-03")
		self.assertEqual(entry["hours"], 1.0)
		self.assertEqual(entry["description"], "Invented first hour")
		self.assertEqual(
			entry["customer"],
			{
				"value": self.customer,
				"label": "Aardvark Example Ltd",
				"kimai": {"id": self.kimai_customer, "name": "Invented Customer Ltd"},
			},
		)
		self.assertEqual(
			entry["project"],
			{
				"value": self.project,
				"label": "Fetch Test Project",
				"kimai": {"id": self.kimai_project, "name": "Invented Website"},
			},
		)
		self.assertEqual(
			entry["activity"],
			{
				"value": self.activity_type,
				"label": self.activity_type,
				"kimai": {"id": self.kimai_activity, "name": "Invented Consulting"},
			},
		)
		self.assertEqual(
			entry["user"],
			{
				"value": self.employee,
				"label": doc.employee_name,
				"kimai": {"id": self.kimai_user, "name": "Ada Example"},
			},
		)
		self.assertTrue(doc.employee_name)
		self.assertEqual((entry["state"], entry["missing"], entry["stale"]), ("mapped", [], "changed"))
		self.assertEqual(entry["mark"], "set")
		self.assertRegex(entry["marked_at"], MOMENT)
		self.assertEqual(entry["marked_at"], str(doc.get(EXPORTED_AT).replace(microsecond=0)))

	def test_an_unmapped_entry_names_the_missing_kinds_and_the_kimai_values_to_map(self):
		no_customer, no_project = self.entries(state="unmapped")["entries"]

		self.assertEqual((no_project["state"], no_project["missing"]), ("unmapped", ["Project"]))
		self.assertEqual(
			no_project["project"],
			{"value": None, "label": None, "kimai": {"id": self.unknown_project, "name": "Invented Unknown"}},
		)
		self.assertEqual(no_project["customer"]["value"], self.customer)
		self.assertEqual(no_project["hours"], 0.75)
		self.assertEqual(
			(no_customer["state"], no_customer["missing"]), ("unmapped", ["Customer", "Project"])
		)
		self.assertEqual(
			no_customer["customer"],
			{"value": None, "label": None, "kimai": {"id": self.stranger, "name": "Invented Stranger Ltd"}},
		)
		self.assertEqual(no_customer["project"]["kimai"]["id"], self.stranger_project)
		# The parts that are mapped stay named.
		self.assertEqual(no_customer["activity"]["value"], self.activity_type)
		self.assertEqual(no_customer["user"]["value"], self.employee)

	def test_the_marks_and_the_stale_reasons_stand_beside_the_state(self):
		by_id = {entry["kimai_id"]: entry for entry in self.entries()["entries"]}
		self.set_values(self.third, **{STALE: "Gone from Kimai"})
		gone = {entry["kimai_id"]: entry for entry in self.entries()["entries"]}[self.third]

		self.assertEqual((by_id[self.second]["mark"], by_id[self.second]["marked_at"]), ("pending", None))
		self.assertEqual((by_id[self.third]["mark"], by_id[self.third]["marked_at"]), ("none", None))
		self.assertEqual(by_id[self.no_project]["mark"], "set")
		self.assertEqual(
			[by_id[entry_id]["stale"] for entry_id in (self.first, self.second)], ["changed", None]
		)
		self.assertEqual((gone["stale"], gone["state"]), ("gone", "mapped"))

	def test_the_list_is_filtered_by_one_state_and_its_days_follow(self):
		self.assertEqual(self.ids(self.entries(state="mapped")), [self.third, self.second, self.first])
		self.assertEqual(self.ids(self.entries(state="unmapped")), [self.no_customer, self.no_project])
		self.assertEqual(
			self.ids(self.entries(state="mark_set")), [self.no_customer, self.no_project, self.first]
		)
		pending = self.entries(state="mark_pending")
		self.assertEqual(self.ids(pending), [self.second])
		self.assertEqual((pending["state"], pending["total"]), ("mark_pending", 1))
		self.assertEqual(pending["days"], [{"date": "2026-11-03", "entries": 1, "hours": 0.5}])
		self.assertEqual(self.ids(self.entries(state="all")), self.ids(self.entries()))

	def test_the_list_of_the_stale_entries_holds_exactly_those_the_total_counts(self):
		self.set_values(self.third, **{STALE: "Gone from Kimai"})
		# A reason the app does not write is none, neither in the total nor in the list.
		self.set_values(self.no_project, **{STALE: "Invented reason"})

		answer = self.entries(state="stale")

		self.assertEqual(answer["state"], "stale")
		self.assertEqual(self.ids(answer), [self.third, self.first])
		self.assertEqual({entry["stale"] for entry in answer["entries"]}, {"gone", "changed"})
		for customer in (None, self.customer, self.customer_b, api_contract.NO_CUSTOMER):
			with self.subTest(customer=customer):
				counted = self.overview(customer=customer)["totals"]["stale"]
				listed = self.entries(customer=customer, state="stale")
				self.assertEqual(listed["total"], counted["entries"])
				self.assertEqual(sum(day["hours"] for day in listed["days"]), counted["hours"])

	def test_the_list_is_filtered_by_a_customer_by_none_and_by_both_filters_together(self):
		self.assertEqual(
			self.ids(self.entries(customer=self.customer)), [self.no_project, self.second, self.first]
		)
		self.assertEqual(self.ids(self.entries(customer=self.customer_b)), [self.third])
		without = self.entries(customer=api_contract.NO_CUSTOMER)
		self.assertEqual(self.ids(without), [self.no_customer])
		self.assertEqual(without["customer"], api_contract.NO_CUSTOMER)
		self.assertEqual(self.ids(self.entries(customer=self.customer, state="unmapped")), [self.no_project])
		self.assertEqual(self.ids(self.entries(customer=self.customer_b, state="unmapped")), [])

	def test_the_period_bounds_the_list(self):
		self.assertEqual(self.ids(self.entries("2026-12")), [self.december])
		self.assertEqual(
			self.ids(self.entries("2026-11-04..2026-11-05")), [self.no_customer, self.no_project, self.third]
		)
		empty = self.entries("2026-10")
		self.assertEqual((empty["entries"], empty["days"], empty["total"]), ([], [], 0))

	def test_a_page_after_the_last_is_answered_empty_with_the_count(self):
		answer = self.entries(page=2)

		self.assertEqual((answer["entries"], answer["days"]), ([], []))
		self.assertEqual((answer["page"], answer["total"], answer["remaining"]), (2, 5, 0))
		self.assertIs(answer["more"], False)

	def test_references_that_cannot_be_read_leave_the_kimai_values_out_and_the_entry_in_the_list(self):
		self.set_values(self.first, stempelwerk_kimai_references="not what the app writes")

		entry = self.entries()["entries"][-1]

		self.assertEqual(entry["kimai_id"], self.first)
		self.assertEqual([entry[part]["kimai"] for part in api_contract.PARTS], [None] * 4)
		self.assertEqual(entry["customer"]["value"], self.customer)

	# --- the operations without the page --------------------------------------------------------------------------

	def test_the_operations_answer_a_request_the_contract_read_as_the_page_gets_it(self):
		self.assertEqual(
			operations.overview(api_contract.read_overview(NOVEMBER, self.customer)),
			self.overview(customer=self.customer),
		)
		self.assertEqual(
			operations.entries(api_contract.read_entries(NOVEMBER, None, "mapped", "1")),
			self.entries(state="mapped", page=1),
		)

	# --- the refusals ---------------------------------------------------------------------------------------------

	def refusal(self, call, **arguments) -> str:
		frappe.local.response.pop("refusal", None)
		with self.assertRaises(frappe.ValidationError) as caught:
			call(**arguments)
		self.assertNotIsInstance(caught.exception, frappe.PermissionError)
		return frappe.local.response.get("refusal")

	def test_a_refused_argument_answers_the_code_of_its_field(self):
		self.assertEqual(self.refusal(api.overview), "bad_period")
		self.assertEqual(self.refusal(api.overview, period="2026-13"), "bad_period")
		self.assertEqual(self.refusal(api.overview, period="2026-11-30..2026-11-01"), "bad_period")
		self.assertEqual(self.refusal(api.overview, period=NOVEMBER, customer="x" * 141), "bad_customer")
		self.assertEqual(self.refusal(api.entries, customer=self.customer), "bad_period")
		self.assertEqual(self.refusal(api.entries, period=NOVEMBER, state="outdated"), "bad_state")
		self.assertEqual(self.refusal(api.entries, period=NOVEMBER, page="0"), "bad_page")
		self.assertEqual(self.refusal(api.entries, period=NOVEMBER, page=10_001), "bad_page")

	# --- the rights of the user -----------------------------------------------------------------------------------

	def permitted(self) -> list[str]:
		"""The Timesheets of the app in November that Frappe lets the session user read, by its own list query."""
		return frappe.get_list(
			"Timesheet",
			filters={KIMAI_ID: ["is", "set"], "start_date": ["between", ["2026-11-01", "2026-11-30"]]},
			pluck="name",
			limit=1000,
		)

	def restrict(self, user: str, customer: str):
		self.as_user(user)
		frappe.set_user("Administrator")
		add_user_permission("Customer", customer, user, ignore_permissions=True)
		self.addCleanup(frappe.cache.hdel, "user_permissions", user)

	def test_every_role_that_reads_timesheets_gets_the_whole_period(self):
		for user in (PROJECTS_USER, ACCOUNTS_USER):
			with self.subTest(user=user):
				self.as_user(user)
				self.assertEqual(len(self.permitted()), 5)
				self.assertEqual(self.overview()["totals"]["all"], {"entries": 5, "hours": 4.0})
				self.assertEqual(self.entries()["total"], 5)

	def test_a_user_restricted_to_a_customer_sees_only_what_frappe_lets_them_read(self):
		self.restrict(RESTRICTED_USER, self.customer_b)
		self.as_user(RESTRICTED_USER)
		permitted = set(self.permitted())
		names = {entry_id: self.timesheet(entry_id).name for entry_id in (self.first, self.third)}
		# Frappe's own list is the measure: it holds the Timesheet of the customer and none of the other one.
		self.assertIn(names[self.third], permitted)
		self.assertNotIn(names[self.first], permitted)

		overview = self.overview()
		listed = self.entries()

		self.assertEqual({entry["timesheet"] for entry in listed["entries"]}, permitted)
		self.assertEqual(listed["total"], len(permitted))
		self.assertEqual(overview["totals"]["all"]["entries"], len(permitted))
		self.assertEqual([customer["customer"] for customer in overview["customers"]], [self.customer_b])
		self.assertEqual(sum(day["entries"] for day in listed["days"]), len(permitted))
		# Asking for the other customer by name opens nothing.
		self.assertEqual(self.entries(customer=self.customer)["total"], 0)
		self.assertEqual(self.overview(customer=self.customer)["totals"]["all"]["entries"], 0)

	def test_a_strictly_restricted_user_does_not_see_the_entries_without_a_customer_either(self):
		self.restrict(RESTRICTED_USER, self.customer_b)
		frappe.db.set_single_value("System Settings", "apply_strict_user_permissions", 1)
		self.as_user(RESTRICTED_USER)
		permitted = self.permitted()
		self.assertEqual(permitted, [self.timesheet(self.third).name])

		overview = self.overview()

		self.assertEqual([entry["timesheet"] for entry in self.entries()["entries"]], permitted)
		self.assertEqual(overview["totals"]["all"], {"entries": 1, "hours": 1.5})
		self.assertEqual(overview["without_customer"], {"entries": 0, "hours": 0.0})
		self.assertEqual(self.entries(customer=api_contract.NO_CUSTOMER)["total"], 0)

	def test_a_name_to_show_is_read_only_from_a_document_the_user_may_read_or_select(self):
		frappe.db.set_value("Customer", self.customer, "customer_name", "Aardvark Example Ltd")
		request = api_contract.read_entries(NOVEMBER)

		# ERPNext lets the Accounts User read Customers and select Projects, the Projects User the other way round,
		# and gives the Manufacturing User, who reads Timesheets, no right on Customers at all (customer.json,
		# project.json and timesheet.json at v16.61.0, permissions). That role is none of the page, so all three ask
		# through the operation. Frappe gives the title of a document to a user who may only select it where the
		# DocType shows its title in links, which Project does and Customer does not
		# (frappe/model/__init__.py at v16.62.0, get_permitted_fields).
		shown = {}
		for user in (ACCOUNTS_USER, PROJECTS_USER, MANUFACTURING_USER):
			self.as_user(user)
			entry = operations.entries(request)["entries"][-1]
			customers = operations.overview(api_contract.read_overview(NOVEMBER))["customers"]
			shown[user] = (entry["customer"], entry["project"]["label"], customers[0]["label"])

		customer, project, listed = shown[ACCOUNTS_USER]
		self.assertEqual((customer["label"], listed), ("Aardvark Example Ltd", "Aardvark Example Ltd"))
		self.assertEqual(project, "Fetch Test Project")
		self.assertFalse(frappe.has_permission("Customer", "select"))
		for user in (PROJECTS_USER, MANUFACTURING_USER):
			customer, project, listed = shown[user]
			# Without the name to show, the entry shows what its Timesheet holds, the name of the document.
			self.assertEqual((customer["label"], listed), (self.customer, self.customer), user)
			self.assertEqual(customer["value"], self.customer, user)
			self.assertEqual(project, "Fetch Test Project", user)

	def test_a_user_without_a_role_of_the_page_is_refused_with_the_code(self):
		for user in (WITHOUT_ROLE, "Guest"):
			for call in (api.overview, api.entries):
				with self.subTest(user=user, call=call.__name__):
					self.as_user(user)
					frappe.local.response.pop("refusal", None)
					with self.assertRaises(frappe.PermissionError):
						call(period=NOVEMBER)
					self.assertEqual(frappe.local.response["refusal"], "not_permitted")

	def test_a_role_of_the_page_without_the_right_to_read_timesheets_is_refused_with_the_code(self):
		self.as_user(PROJECTS_MANAGER)
		self.assertIn("Projects Manager", frappe.get_roles())
		self.assertFalse(frappe.has_permission("Timesheet", "read"))
		for call in (api.overview, api.entries):
			frappe.local.response.pop("refusal", None)
			with self.subTest(call=call.__name__), self.assertRaises(frappe.PermissionError):
				call(period=NOVEMBER)
			self.assertEqual(frappe.local.response["refusal"], "not_permitted")

	def test_the_operations_read_with_the_rights_of_the_session_user_too(self):
		self.as_user(PROJECTS_MANAGER)
		with self.assertRaises(frappe.PermissionError):
			operations.overview(api_contract.read_overview(NOVEMBER))
		with self.assertRaises(frappe.PermissionError):
			operations.entries(api_contract.read_entries(NOVEMBER))


class OverviewUnmappedTest(OverviewCase):
	"""An entry whose Kimai activity has no mapping, beside one that is mapped."""

	def setUp(self):
		super().setUp()
		self.unknown_activity = self.kimai.add_activity("Invented Unknown Activity")
		self.mapped = self.entry(begin=self.at(2), minutes=60)
		self.no_activity = self.entry(begin=self.at(3), minutes=30, activity=self.unknown_activity)
		result = self.run_fetch()
		self.assertIsNone(result.error_code)

	def by_id(self, **arguments) -> dict[int, dict]:
		return {entry["kimai_id"]: entry for entry in self.entries(**arguments)["entries"]}

	def test_an_entry_without_an_activity_or_a_user_names_that_kind_and_its_kimai_value(self):
		unknown_user = self.kimai.add_user("grace.example", alias="Grace Example")
		no_user = self.entry(begin=self.at(4), minutes=15, user=unknown_user)
		self.run_fetch()

		listed = self.by_id(state="unmapped")
		overview = self.overview()

		self.assertEqual(set(listed), {self.no_activity, no_user})
		self.assertEqual(listed[self.no_activity]["missing"], ["Activity"])
		self.assertEqual(
			listed[self.no_activity]["activity"],
			{
				"value": None,
				"label": None,
				"kimai": {"id": self.unknown_activity, "name": "Invented Unknown Activity"},
			},
		)
		self.assertEqual(listed[self.no_activity]["user"]["value"], self.employee)
		self.assertEqual(listed[no_user]["missing"], ["User"])
		self.assertEqual(
			listed[no_user]["user"],
			{"value": None, "label": None, "kimai": {"id": unknown_user, "name": "Grace Example"}},
		)
		self.assertEqual(listed[no_user]["customer"]["value"], self.customer)
		self.assertEqual(listed[no_user]["activity"]["value"], self.activity_type)
		self.assertEqual(overview["totals"]["unmapped"], {"entries": 2, "hours": 0.75})
		self.assertEqual(overview["totals"]["mapped"], {"entries": 1, "hours": 1.0})
		self.assertEqual(overview["missing"], {"Customer": 0, "Project": 0, "Activity": 1, "User": 1})

	def test_a_project_of_another_customer_reads_as_customer_and_project_to_map(self):
		other = site_data.customer(name="Overview Test Other Customer")
		foreign = site_data.project(name="Overview Test Foreign Project", customer=other)
		kimai_project = self.kimai.add_project("Invented Foreign", customer=self.kimai_customer)
		self.map("Project", kimai_project, foreign)
		conflict = self.entry(begin=self.at(5), minutes=30, project=kimai_project)
		self.run_fetch()

		entry = self.by_id(state="unmapped")[conflict]

		self.assertEqual((entry["state"], entry["missing"]), ("unmapped", ["Customer", "Project"]))
		self.assertEqual(entry["project"]["kimai"], {"id": kimai_project, "name": "Invented Foreign"})
		self.assertEqual(entry["customer"]["kimai"]["id"], self.kimai_customer)
		self.assertEqual(self.overview()["missing"], {"Customer": 1, "Project": 1, "Activity": 1, "User": 0})

	def test_an_unmapped_entry_is_counted_and_listed_under_its_customer_and_its_day(self):
		answer = self.entries(customer=self.customer, state="unmapped")
		overview = self.overview(customer=self.customer)

		self.assertEqual(self.ids(answer), [self.no_activity])
		self.assertEqual(answer["days"], [{"date": "2026-11-03", "entries": 1, "hours": 0.5}])
		self.assertEqual(overview["totals"]["unmapped"], {"entries": 1, "hours": 0.5})
		self.assertEqual(
			[(customer["customer"], customer["unmapped"]) for customer in overview["customers"]],
			[(self.customer, 1)],
		)
		self.assertEqual(self.ids(self.entries(state="mapped")), [self.mapped])

	def test_the_unmapped_entry_stays_listed_with_its_reason_after_the_next_fetch(self):
		before = self.by_id(state="unmapped")[self.no_activity]

		result = self.run_fetch()

		self.assertIsNone(result.error_code)
		self.assertEqual(self.by_id(state="unmapped"), {self.no_activity: before})
		self.assertEqual((before["mark"], before["missing"]), ("set", ["Activity"]))


class OverviewPagesTest(OverviewCase):
	"""205 entries of ten minutes, twenty a day from the second of November on, so the list has three pages and a
	day that lies on two of them."""

	# The entries stay unmarked: the pages do not depend on the mark, and the fetch sends Kimai nothing per entry.
	marks_after_import = False
	COUNT = 205

	def setUp(self):
		super().setUp()
		# Twenty begins a day, ten minutes apart from 11:00 on; made in the order of their begin.
		self.ids_by_begin = [
			self.entry(
				begin=self.at(2 + number // 20, 11 + (number % 20) // 6, 10 * (number % 20 % 6)), minutes=10
			)
			for number in range(self.COUNT)
		]
		result = self.run_fetch()
		self.assertIsNone(result.error_code)
		self.assertEqual(self.kimai_timesheets(), self.COUNT)

	def test_a_page_holds_a_hundred_entries_and_says_how_many_follow(self):
		pages = [self.entries(page=page) for page in (1, 2, 3, 4)]

		self.assertEqual([len(page["entries"]) for page in pages], [100, 100, 5, 0])
		self.assertEqual([page["total"] for page in pages], [205] * 4)
		self.assertEqual([page["remaining"] for page in pages], [105, 5, 0, 0])
		self.assertEqual([page["more"] for page in pages], [True, True, False, False])
		self.assertEqual([page["page"] for page in pages], [1, 2, 3, 4])

	def test_the_pages_hold_every_entry_once_latest_day_and_start_first(self):
		listed = [entry_id for page in (1, 2, 3) for entry_id in self.ids(self.entries(page=page))]

		# The entries were made in the order of their begin, so the latest is the last one made.
		self.assertEqual(listed, list(reversed(self.ids_by_begin)))

	def test_the_total_of_a_day_covers_all_its_entries_also_those_on_another_page(self):
		first, second = self.entries(page=1), self.entries(page=2)
		# The first page ends inside the seventh of November: 5 entries of the 12th, 80 of four days, 15 of the 7th.
		split = date(2026, 11, 7).isoformat()

		self.assertEqual(sum(entry["date"] == split for entry in first["entries"]), 15)
		self.assertEqual(sum(entry["date"] == split for entry in second["entries"]), 5)
		# ERPNext keeps the hours of a row rounded, so twenty times ten minutes are not exactly 20 / 6 hours.
		whole = {"date": split, "entries": 20, "hours": 20 / 6}
		self.assertEqual(first["days"][-1]["date"], split)
		self.assertEqual(second["days"][0]["date"], split)
		for day in (first["days"][-1], second["days"][0]):
			self.assertEqual((day["date"], day["entries"]), (whole["date"], whole["entries"]))
			self.assertAlmostEqual(day["hours"], whole["hours"], places=3)
		self.assertEqual(
			[day["date"] for day in first["days"]], [f"2026-11-{day:02d}" for day in range(12, 6, -1)]
		)
		self.assertEqual(first["days"][0]["entries"], 5)
		self.assertEqual(sum(day["entries"] for day in first["days"]), 105)

	def test_the_totals_of_the_overview_count_every_page(self):
		totals = self.overview()["totals"]

		self.assertEqual(totals["all"]["entries"], 205)
		self.assertAlmostEqual(totals["all"]["hours"], 205 / 6, places=3)
		self.assertEqual(totals["mark_set"]["entries"], 0)

	def test_a_page_and_the_overview_take_a_fixed_number_of_statements_whatever_the_period_holds(self):
		# Read once, so that what Frappe caches per user and DocType is not counted.
		self.entries(page=2)
		self.overview()

		with self.assertQueryCount(8):
			self.entries(page=2)
		with self.assertQueryCount(8):
			self.overview()
