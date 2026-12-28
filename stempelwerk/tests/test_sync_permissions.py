"""A call of the master data sync that the API token is not allowed to make names the Kimai permission that is
missing, in the sync log, where an administrator reads it.

Kimai answers each such call with 403 and says no more; which permission the call needs is read in Kimai's source
(stempelwerk.kimai.client.PERMISSION_MESSAGES). Creating a customer, a project or an activity needs
`create_customer`, `create_project` or `create_activity`, changing one `edit_customer`, `edit_project` or
`edit_activity`, and the lists need the API permission alone, `api_access`. A run sends the lists and the creates;
the changes are asked of the client and of the sentence the run would write for them.

A token without a permission lacks it for every record, so a run that is refused one call three notes in a row
for a missing permission sends that call no more, and goes on with every other: the records that would need the call
stay noted without a request. All data is invented."""

import frappe

from stempelwerk.kimai import site
from stempelwerk.kimai.client import WRITES, Call, ErrorCode, KimaiError
from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import SYNC_PERMISSIONS
from stempelwerk.tests.test_sync_switch import (
	ALL,
	CUSTOMERS,
	NOTE,
	PROJECTS,
	RELEASED,
	RELEASED_ONLY,
	SWITCHES,
	SyncSwitchCase,
)

MAPPING = "Kimai Mapping"
LOG = "Kimai Sync Log"
ERROR_LOG = "Error Log"
ROUTES = {"Customer": "/api/customers", "Project": "/api/projects", "Activity": "/api/activities"}
CREATE_PERMISSIONS = {
	"Customer": "create_customer",
	"Project": "create_project",
	"Activity": "create_activity",
}
# The permission each call of the client for master data needs, as the sentence of its 403 has to name it.
PERMISSIONS = {
	Call.CUSTOMERS: "api_access",
	Call.PROJECTS: "api_access",
	Call.ACTIVITIES: "api_access",
	Call.CREATE_CUSTOMER: "create_customer",
	Call.UPDATE_CUSTOMER: "edit_customer",
	Call.CREATE_PROJECT: "create_project",
	Call.UPDATE_PROJECT: "edit_project",
	Call.CREATE_ACTIVITY: "create_activity",
	Call.UPDATE_ACTIVITY: "edit_activity",
}


class SyncPermissionsCase(SyncSwitchCase):
	"""Every kind switched on, a token that may create and change all three, and no trace of an earlier run."""

	def setUp(self):
		super().setUp()
		self.kimai.permissions |= SYNC_PERMISSIONS
		frappe.db.delete(MAPPING, {"kind": ["in", list(ROUTES)]})
		frappe.db.delete(LOG)
		frappe.db.delete(ERROR_LOG)
		self.switch(**dict.fromkeys(SWITCHES.values(), ALL))
		self.addCleanup(frappe.cache.delete_value, run.LOCK)
		self.customer_of_projects: str | None = None

	def make(self, kind: str, name: str) -> str:
		"""A new record of the kind, saved as a person saves it in the desk. A project belongs to a customer that
		is in Kimai and mapped."""
		if kind == "Customer":
			return site_data.customer(name)
		if kind == "Activity":
			return site_data.activity_type(name)
		if self.customer_of_projects is None:
			customer = site_data.customer("Invented Customer Of Projects Without Permission Ltd")
			frappe.get_doc(
				{
					"doctype": MAPPING,
					"company": self.company,
					"kind": "Customer",
					"kimai_id": self.kimai.add_customer(
						"Invented Customer Of Projects Without Permission Ltd"
					),
					"target": customer,
				}
			).insert(ignore_permissions=True)
			frappe.db.delete(NOTE, {"kind": "Customer", "record": customer})
			self.customer_of_projects = customer
		return self.project(name, self.customer_of_projects)

	def project(self, name: str, customer: str, **values) -> str:
		return (
			frappe.get_doc(
				{
					"doctype": "Project",
					"project_name": name,
					"company": self.company,
					"customer": customer,
					**values,
				}
			)
			.insert(ignore_permissions=True, ignore_mandatory=True)
			.name
		)

	def creates(self, kind: str) -> int:
		return self.kimai.counts()[("POST", ROUTES[kind])]

	def logs(self) -> list:
		return [
			frappe.get_doc(LOG, name) for name in frappe.get_all(LOG, pluck="name", order_by="creation asc")
		]

	def states(self) -> list[tuple[str, str, str | None]]:
		return [(note["record"], note["state"], note["error_code"]) for note in self.notes()]


class RefusedCreateTest(SyncPermissionsCase):
	def test_the_403_of_each_create_names_its_permission_in_the_detail_of_the_log(self):
		for kind, permission in CREATE_PERMISSIONS.items():
			with self.subTest(kind=kind):
				frappe.db.delete(LOG)
				record = self.make(kind, f"Invented {kind} Without The Permission")
				self.kimai.revoke(permission)

				run.run_locked(self.company)

				self.kimai.grant(permission)
				(log,) = self.logs()
				(detail,) = log.details
				self.assertEqual(
					(detail.kind, detail.record, detail.error_code), (kind, record, "permission_missing")
				)
				self.assertIn(permission, detail.text)
				# No other permission of the sync is named: the sentence is about this call.
				for other in SYNC_PERMISSIONS - {permission}:
					self.assertNotIn(other, detail.text)
				self.assertEqual((log.status, log.records_failed), ("Partial", 1))
				self.assertEqual(self.creates(kind), 1)
				self.assertEqual(self.states(), [(record, "Pending", "permission_missing")])
				frappe.db.delete(NOTE)

	def test_the_403_of_a_customer_sent_ahead_of_its_project_names_create_customer(self):
		customer = site_data.customer("Invented Customer Ahead Without The Permission Ltd")
		frappe.db.delete(NOTE)
		name = self.project("Invented Project Behind It", customer)
		self.kimai.revoke("create_customer")

		run.run_locked(self.company)

		(log,) = self.logs()
		self.assertEqual(
			[(row.kind, row.record, row.error_code) for row in log.details],
			[("Customer", customer, "permission_missing"), ("Project", name, "customer_not_synced")],
		)
		self.assertIn("create_customer", log.details[0].text)
		self.assertEqual(frappe.get_all(ERROR_LOG), [])


class RefusedListTest(SyncPermissionsCase):
	def test_the_403_of_each_list_names_the_api_permission_in_the_detail_and_on_the_run(self):
		for kind in ROUTES:
			with self.subTest(kind=kind):
				frappe.db.delete(LOG)
				frappe.db.delete(NOTE)
				record = self.make(kind, f"Invented {kind} Behind A Refused List")
				self.kimai.requests.clear()
				self.kimai.revoke("api_access")

				run.run_locked(self.company)

				self.kimai.grant("api_access")
				self.assertEqual(
					[(request.method, request.route) for request in self.kimai.requests],
					[("GET", ROUTES[kind])],
				)
				(log,) = self.logs()
				(detail,) = log.details
				self.assertEqual(
					(detail.kind, detail.record, detail.error_code), (kind, record, "permission_missing")
				)
				self.assertIn("api_access", detail.text)
				# Without the list nothing of the kind can be sent, so the run ends there with the same reason.
				self.assertEqual((log.status, log.error_code), ("Failed", "permission_missing"))
				self.assertIn("api_access", log.error_message)


class EveryCallTest(SyncPermissionsCase):
	def test_every_call_for_master_data_has_a_sentence_that_names_its_permission(self):
		"""The run writes `site.describe` of the error into the detail, whichever call was refused; the changes,
		which no run sends yet, are asked here."""
		calls = [
			call
			for call in Call
			if call in WRITES or call in (Call.CUSTOMERS, Call.PROJECTS, Call.ACTIVITIES)
		]
		self.assertEqual(set(calls), set(PERMISSIONS))

		for language in ("en", "de"):
			frappe.local.lang = language
			self.addCleanup(setattr, frappe.local, "lang", "en")
			for call, permission in PERMISSIONS.items():
				with self.subTest(language=language, call=call):
					text = site.describe(KimaiError(ErrorCode.PERMISSION_MISSING, status=403, call=call))

					self.assertIn(permission, text)
					for other in set(PERMISSIONS.values()) - {permission}:
						self.assertNotIn(other, text)

	def test_the_403_of_each_change_reaches_the_sentence_with_its_permission(self):
		client = site.client(self.company)
		customer = self.kimai.add_customer("Invented Kept Customer Ltd")
		project = self.kimai.add_project("Invented Kept Project", customer=customer)
		activity = self.kimai.add_activity("Invented Kept Work")
		changes = {
			"edit_customer": lambda: client.update_customer(customer, "Invented Renamed Customer Ltd", True),
			"edit_project": lambda: client.update_project(
				project, "Invented Renamed Project", True, customer
			),
			"edit_activity": lambda: client.update_activity(activity, "Invented Renamed Work", True),
		}

		for permission, change in changes.items():
			with self.subTest(permission=permission):
				self.kimai.revoke(permission)

				with self.assertRaises(KimaiError) as refused:
					change()

				self.assertEqual(refused.exception.code, ErrorCode.PERMISSION_MISSING)
				self.assertIn(permission, site.describe(refused.exception))


class ThreeInARowTest(SyncPermissionsCase):
	def test_three_refusals_of_one_call_in_a_row_leave_the_rest_of_the_kind_and_the_run_goes_on(self):
		names = sorted(
			self.make("Customer", f"Invented Customer Without Permission {number}") for number in range(5)
		)
		project = self.make("Project", "Invented Project Behind Refused Customers")
		activity = self.make("Activity", "Invented Work Behind Refused Customers")
		self.kimai.revoke("create_customer")

		result = run.run_locked(self.company)

		# The three refusals, no fourth request for a customer, and the kinds whose permissions exist are reached.
		self.assertEqual([self.creates(kind) for kind in ROUTES], [3, 1, 1])
		self.assertEqual((result.failed, result.created, result.stopped), (3, 2, None))
		self.assertEqual(
			[(one.record, one.result, one.code) for one in result.outcomes if one.kind == "Customer"],
			[(name, "failed", "permission_missing") for name in names[:3]]
			+ [(name, "skipped", "permission_missing") for name in names[3:]],
		)
		self.assertEqual(
			self.states(),
			[(name, "Pending", "permission_missing") for name in names[:3]]
			+ [(name, "Pending", None) for name in names[3:]],
		)
		self.assertEqual(
			sorted(frappe.get_all(MAPPING, filters={"kind": ["!=", "Customer"]}, pluck="target")),
			sorted([project, activity]),
		)
		(log,) = self.logs()
		self.assertEqual((log.status, log.error_code, log.records_failed), ("Partial", None, 3))
		self.assertEqual([row.record for row in log.details], names[:3])
		self.assertIn("create_customer", log.details[0].text)
		self.assertEqual(log.records_open, 5)
		self.assertFalse(frappe.cache.lock(run.lock_key(self.company)).locked())

		self.kimai.grant("create_customer")
		later = run.run_locked(self.company)

		self.assertEqual((later.created, later.stopped), (5, None))
		self.assertEqual(self.notes(), [])

	def save(self, record: str, **values) -> None:
		"""Change fields of a customer and save it, as a person does in the desk."""
		doc = frappe.get_doc("Customer", record)
		doc.update(values)
		doc.save(ignore_permissions=True)

	def sent_customers(self, *words: str) -> dict[str, int]:
		"""Customers a run sent to Kimai while the token held every permission, each with its Kimai id. The
		requests of that run are forgotten."""
		records = [self.make("Customer", f"Invented Customer {word} Kimai Holds Ltd") for word in words]
		self.assertEqual(run.run_locked(self.company).created, len(records))
		frappe.db.delete(LOG)
		self.kimai.requests.clear()
		return {
			record: frappe.db.get_value(MAPPING, {"kind": "Customer", "target": record}, "kimai_id")
			for record in records
		}

	def changes(self) -> int:
		return sum(request.method == "PATCH" for request in self.kimai.requests)

	def test_three_refused_creates_leave_the_changes_and_the_hides_of_the_kind_to_be_sent(self):
		"""The token lacks `create_customer` alone. The customers Kimai holds stand behind the new ones in the
		order of the run, and what changed about them needs another permission, which the token has."""
		held = self.sent_customers("X Disabled", "Y Deleted", "Z Renamed")
		disabled, deleted, renamed = held
		new = sorted(
			self.make("Customer", f"Invented Customer A{number} Without Permission") for number in range(4)
		)
		self.save(disabled, disabled=1)
		frappe.delete_doc("Customer", deleted, ignore_permissions=True)
		self.save(renamed, customer_name="Invented Customer With A New Name Ltd")
		self.kimai.revoke("create_customer")

		result = run.run_locked(self.company)

		self.assertEqual((self.creates("Customer"), self.changes()), (3, 3))
		self.assertEqual(
			[(one.record, one.result, one.code) for one in result.outcomes],
			[(name, "failed", "permission_missing") for name in new[:3]]
			+ [
				(new[3], "skipped", "permission_missing"),
				(disabled, "hidden", None),
				(renamed, "updated", None),
				(deleted, "hidden", None),
			],
		)
		self.assertFalse(self.kimai.customers[held[disabled]].visible)
		self.assertFalse(self.kimai.customers[held[deleted]].visible)
		self.assertEqual(self.kimai.customers[held[renamed]].name, "Invented Customer With A New Name Ltd")
		self.assertEqual(
			self.states(),
			[(name, "Pending", "permission_missing") for name in new[:3]] + [(new[3], "Pending", None)],
		)

	def test_a_call_that_is_left_is_passed_over_without_a_request_and_the_count_of_another_goes_on(self):
		"""The token lacks `create_customer` and `edit_customer`. After the third refused create the new customers
		between the changed ones ask Kimai nothing, which says nothing about the other permission: the changes are
		refused three notes in a row all the same, and the fourth and the hide of a deleted record are left."""
		held = self.sent_customers("B Renamed", "D Renamed", "F Renamed", "G Renamed", "H Deleted")
		*renamed, deleted = held
		new = sorted(
			self.make("Customer", f"Invented Customer A{number} Without Permission") for number in range(3)
		)
		between = [self.make("Customer", f"Invented Customer {letter} Without Permission") for letter in "CE"]
		for number, record in enumerate(renamed):
			self.save(record, customer_name=f"Invented Customer With Another Name {number} Ltd")
		frappe.delete_doc("Customer", deleted, ignore_permissions=True)
		self.kimai.revoke("create_customer")
		self.kimai.revoke("edit_customer")

		result = run.run_locked(self.company)

		self.assertEqual((self.creates("Customer"), self.changes()), (3, 3))
		self.assertEqual(
			[(one.record, one.result, one.code) for one in result.outcomes],
			[(name, "failed", "permission_missing") for name in new]
			+ [
				(renamed[0], "failed", "permission_missing"),
				(between[0], "skipped", "permission_missing"),
				(renamed[1], "failed", "permission_missing"),
				(between[1], "skipped", "permission_missing"),
				(renamed[2], "failed", "permission_missing"),
				(renamed[3], "skipped", "permission_missing"),
				(deleted, "skipped", "permission_missing"),
			],
		)
		self.assertEqual(result.stopped, None)
		self.assertEqual(len(self.notes()), 10)

		self.kimai.grant("create_customer")
		self.kimai.grant("edit_customer")
		later = run.run_locked(self.company)

		self.assertEqual((later.created, later.updated, later.hidden, later.stopped), (5, 4, 1, None))
		self.assertEqual(self.notes(), [])

	def test_two_refusals_in_a_row_leave_no_record_out(self):
		for number in range(2):
			self.make("Customer", f"Invented Customer Refused Twice {number}")
		activity = self.make("Activity", "Invented Work Behind Two Refusals")
		self.kimai.revoke("create_customer")

		result = run.run_locked(self.company)

		self.assertEqual((result.failed, result.created, result.stopped), (2, 1, None))
		self.assertEqual(frappe.db.get_value(MAPPING, {"kind": "Activity"}, "target"), activity)

	def test_a_record_kimai_takes_starts_the_count_again(self):
		"""A customer Kimai takes over between the refused ones: never three in a row, so every one is asked."""
		for letter in "ABDE":
			self.make("Customer", f"Invented Customer {letter} Without Permission")
		self.kimai.add_customer("Invented Customer C Kimai Holds")
		self.make("Customer", "Invented Customer C Kimai Holds")
		self.kimai.revoke("create_customer")

		result = run.run_locked(self.company)

		self.assertEqual((result.failed, result.adopted, result.stopped), (4, 1, None))
		self.assertEqual(self.creates("Customer"), 4)

	def test_a_record_refused_for_another_reason_starts_the_count_again_as_well(self):
		for name in ("Invented Customer A Without Permission", "Invented Customer B Without Permission"):
			self.make("Customer", name)
		# In the order of the run it stands between the two pairs, and its refusal is the name rule's.
		self.make("Customer", "Invented Customer C")
		frappe.db.set_value("Customer", "Invented Customer C", "customer_name", "X")
		for name in ("Invented Customer D Without Permission", "Invented Customer E Without Permission"):
			self.make("Customer", name)
		self.kimai.revoke("create_customer")

		result = run.run_locked(self.company)

		self.assertEqual((result.failed, result.stopped), (5, None))
		self.assertEqual(self.creates("Customer"), 4)

	def test_a_note_that_asks_kimai_nothing_leaves_the_count_as_it_is(self):
		"""The refused customer between the others was reported by an earlier run and is passed over without a
		request, which says nothing about the permission: the count goes on past it."""
		self.make("Customer", "Invented Customer C")
		frappe.db.set_value("Customer", "Invented Customer C", "customer_name", "X")
		run.run_locked(self.company)
		for letter in "ABDE":
			self.make("Customer", f"Invented Customer {letter} Without Permission")
		self.kimai.revoke("create_customer")

		result = run.run_locked(self.company)

		self.assertEqual(
			[(one.result, one.code) for one in result.outcomes],
			[("failed", "permission_missing")] * 2
			+ [("skipped", "refused_unchanged"), ("failed", "permission_missing")]
			+ [("skipped", "permission_missing")],
		)
		self.assertEqual(self.creates("Customer"), 3)

	def test_refusals_of_different_calls_are_counted_apart(self):
		"""Two customers and two activities Kimai refuses to create: no call is refused three times in a row."""
		for number in range(2):
			self.make("Customer", f"Invented Customer Before Refused Work {number}")
		for number in range(2):
			self.make("Activity", f"Invented Refused Work {number}")
		self.kimai.revoke("create_customer")
		self.kimai.revoke("create_activity")

		result = run.run_locked(self.company)

		self.assertEqual((result.failed, result.stopped), (4, None))
		self.assertEqual([self.creates(kind) for kind in ROUTES], [2, 0, 2])

	def test_customers_refused_ahead_of_their_projects_count_and_the_next_project_asks_for_none(self):
		"""Each project brings a customer of its own that Kimai refuses to create: the refusal is counted with the
		note of the project. After the third no customer is asked for again in this run, and the project behind
		it waits for its customer with that reason."""
		self.switch(**{CUSTOMERS: RELEASED_ONLY, PROJECTS: RELEASED_ONLY})
		projects = []
		for number in range(4):
			customer = site_data.customer(f"Invented Customer Ahead Of Project {number} Ltd")
			# Released past its save, so the project is the first to ask for it.
			self.give_release("Customer", customer)
			projects.append(
				self.project(f"Invented Project Behind Customer {number}", customer, **{RELEASED: 1})
			)
		self.kimai.revoke("create_customer")

		result = run.run_locked(self.company)

		self.assertIsNone(result.stopped)
		self.assertEqual([self.creates(kind) for kind in ROUTES], [3, 0, 0])
		self.assertEqual(
			[(one.kind, one.result, one.code) for one in result.outcomes][-2:],
			[("Project", "failed", "customer_not_synced")] * 2,
		)
		self.assertEqual(
			sorted((note["record"], note["state"]) for note in self.notes(kind="Project")),
			sorted((project, "Pending") for project in projects),
		)


class RefusedShowOfACustomerTest(SyncPermissionsCase):
	"""A customer in use that the mapping says Kimai hides is shown before a project goes under it. The token
	lacks `edit_customer`, so Kimai refuses that change."""

	def hidden(self, *words: str) -> list[str]:
		"""Customers in use that a run sent to Kimai and that Kimai hides since, as their mappings say."""
		customers = [site_data.customer(f"Invented Customer {word} Kimai Hides Ltd") for word in words]
		self.assertEqual(run.run_locked(self.company).created, len(customers))
		for customer in customers:
			row = frappe.db.get_value(MAPPING, {"kind": "Customer", "target": customer}, ["name", "kimai_id"])
			frappe.db.set_value(MAPPING, row[0], "hidden_in_kimai", 1)
			self.kimai.customers[row[1]].visible = False
		frappe.db.delete(LOG)
		return customers

	def shows(self) -> int:
		return sum(request.method == "PATCH" for request in self.kimai.requests)

	def test_a_refused_show_of_a_customer_is_not_sent_again_for_its_next_project_in_the_run(self):
		(customer,) = self.hidden("With Two Projects")
		projects = [
			self.project(f"Invented Project {number} Under A Hidden Customer", customer)
			for number in range(2)
		]
		self.kimai.requests.clear()
		self.kimai.revoke("edit_customer")

		result = run.run_locked(self.company)

		self.assertEqual(self.shows(), 1)
		self.assertEqual(
			[(one.kind, one.record, one.result, one.code) for one in result.outcomes],
			[("Project", project, "failed", "customer_hidden") for project in projects],
		)
		self.assertEqual(self.creates("Project"), 0)

	def test_the_refused_shows_count_as_refusals_of_the_call_and_the_fourth_customer_is_not_asked_for(self):
		customers = self.hidden("One", "Two", "Three", "Four")
		for number, customer in enumerate(customers):
			self.project(f"Invented Project Under Hidden Customer {number}", customer)
		self.kimai.requests.clear()
		self.kimai.revoke("edit_customer")

		result = run.run_locked(self.company)

		self.assertEqual(self.shows(), 3)
		self.assertEqual(
			[(one.kind, one.result, one.code) for one in result.outcomes],
			[("Project", "failed", "customer_hidden")] * 4,
		)
		self.assertIsNone(result.stopped)

		self.kimai.grant("edit_customer")
		later = run.run_locked(self.company)

		self.assertEqual((later.updated, later.created, later.stopped), (4, 4, None))
		self.assertEqual(self.notes(), [])

	def test_a_refused_show_counts_though_the_note_of_its_project_is_passed_over_for_a_call_that_is_left(
		self,
	):
		"""The token lacks `edit_project` and `edit_customer`. Three changed projects under a customer Kimai shows
		are refused, and the change of a project is left. The changed projects behind them stand each under a
		customer of its own that Kimai hides: the show of the customer is refused while the note of the project is
		passed over, and that refusal is one of the note all the same. After three of them the change of a customer
		is left as well, and the fourth customer is not asked for."""
		under_shown = [
			self.make("Project", f"Invented Project {number} Under A Shown Customer") for number in range(3)
		]
		customers = [
			site_data.customer(f"Invented Customer {word} Kimai Will Hide Ltd")
			for word in ("One", "Two", "Three", "Four")
		]
		under_hidden = [
			self.project(f"Invented Project Under A Customer Kimai Will Hide {number}", customer)
			for number, customer in enumerate(customers)
		]
		self.assertEqual(run.run_locked(self.company).created, 11)
		for customer in customers:
			row = frappe.db.get_value(MAPPING, {"kind": "Customer", "target": customer}, ["name", "kimai_id"])
			frappe.db.set_value(MAPPING, row[0], "hidden_in_kimai", 1)
			self.kimai.customers[row[1]].visible = False
		for number, project in enumerate([*under_shown, *under_hidden]):
			doc = frappe.get_doc("Project", project)
			doc.project_name = f"Invented Project With Another Name {number}"
			doc.save(ignore_permissions=True)
		frappe.db.delete(LOG)
		self.kimai.requests.clear()
		self.kimai.revoke("edit_project")
		self.kimai.revoke("edit_customer")

		result = run.run_locked(self.company)

		self.assertEqual(
			[(one.kind, one.record, one.result, one.code) for one in result.outcomes],
			[("Project", project, "failed", "permission_missing") for project in under_shown]
			+ [("Project", project, "skipped", "permission_missing") for project in under_hidden],
		)
		counts = self.kimai.counts()
		self.assertEqual(
			(counts[("PATCH", "/api/projects/{id}")], counts[("PATCH", "/api/customers/{id}")]), (3, 3)
		)
		self.assertIsNone(result.stopped)

		self.kimai.grant("edit_project")
		self.kimai.grant("edit_customer")
		later = run.run_locked(self.company)

		self.assertEqual((later.updated, later.stopped), (11, None))
		self.assertEqual(self.notes(), [])
