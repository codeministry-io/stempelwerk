"""The app never deletes a customer, a project or an activity in Kimai.

Kimai offers the call: DELETE on a customer takes its projects, their activities and every time entry booked on them
with it (src/API/CustomerController.php:190-207 at Kimai 2.74.0). The fake Kimai answers it the way Kimai does and
counts every request by method and route, so a test can ask how many deletes arrived; the first tests here prove that
the count would show one. The client offers no call that could send one, and no path of the master data sync that
exists sends one. All data is invented."""

import ast
import inspect
import json
from collections import Counter
from pathlib import Path

import frappe

from stempelwerk.kimai import client as client_module
from stempelwerk.kimai.client import KimaiClient, Request
from stempelwerk.sync import reconcile, run
from stempelwerk.tests.fake_kimai import BASE_URL, DEFAULT_PERMISSIONS, SYNC_PERMISSIONS, TOKEN, FakeKimai
from stempelwerk.tests.test_reconcile import out_of_use
from stempelwerk.tests.test_sync_switch import ALL, RELEASED_ONLY, SWITCHES, SyncSwitchCase

APP = Path(client_module.__file__).resolve().parents[1]
MASTER_DATA = ("customers", "projects", "activities")
# Every method of HTTP that changes or removes something, and the ones the client may send.
HTTP_METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT"}
SENT_BY_THE_CLIENT = {"GET", "POST", "PATCH"}
DELETING_NAMES = ("delete", "remove", "destroy", "purge", "erase")


def send(kimai: FakeKimai, method: str, path: str, payload: dict | None = None):
	"""One raw request to the fake, as any code with the token could send it."""
	return kimai.transport()(
		Request(
			method=method,
			url=f"{BASE_URL}/api/{path}",
			headers={
				"Accept": "application/json",
				"Content-Type": "application/json",
				"Authorization": f"Bearer {TOKEN}",
			},
			body=None if payload is None else json.dumps(payload).encode(),
		)
	)


def site_data_activity(name: str) -> str:
	from stempelwerk.tests import site_data

	return site_data.activity_type(name)


def deletes(kimai: FakeKimai) -> dict[tuple[str, str], int]:
	"""The deletes the fake Kimai received, by route, whatever it answered."""
	return {key: count for key, count in kimai.counts().items() if key[0] == "DELETE"}


def string_constants(path: Path) -> set[str]:
	tree = ast.parse(path.read_text(encoding="utf-8"))
	return {
		node.value
		for node in ast.walk(tree)
		if isinstance(node, ast.Constant) and isinstance(node.value, str)
	}


class FakeKimaiCountsTest(SyncSwitchCase):
	def test_the_fake_kimai_counts_every_method_per_route_whatever_it_answers(self):
		kimai = FakeKimai(token=TOKEN, permissions=DEFAULT_PERMISSIONS | SYNC_PERMISSIONS)
		customer = kimai.add_customer("Invented Counted Customer")
		project = kimai.add_project("Invented Counted Project", customer=customer)
		activity = kimai.add_activity("Invented Counted Activity")

		for _ in range(2):
			send(kimai, "GET", "customers")
		send(kimai, "POST", "customers", {"name": "Invented Created Customer"})
		send(kimai, "PATCH", f"customers/{customer}", {"visible": False})
		send(kimai, "POST", "projects", {"name": "Invented Created Project", "customer": customer})
		send(kimai, "PATCH", f"projects/{project}", {"name": "Invented Renamed Project"})
		send(kimai, "GET", "activities")
		send(kimai, "PATCH", f"activities/{activity}", {"visible": False})
		for kind, record in (("customers", customer), ("projects", project), ("activities", activity)):
			send(kimai, "DELETE", f"{kind}/{record}")
		send(kimai, "DELETE", "customers/987654")
		send(kimai, "DELETE", "customers")

		self.assertEqual(
			kimai.counts(),
			Counter(
				{
					("GET", "/api/customers"): 2,
					("POST", "/api/customers"): 1,
					("PATCH", "/api/customers/{id}"): 1,
					("POST", "/api/projects"): 1,
					("PATCH", "/api/projects/{id}"): 1,
					("GET", "/api/activities"): 1,
					("PATCH", "/api/activities/{id}"): 1,
					("DELETE", "/api/customers/{id}"): 2,
					("DELETE", "/api/projects/{id}"): 1,
					("DELETE", "/api/activities/{id}"): 1,
					("DELETE", "/api/customers"): 1,
				}
			),
		)
		self.assertEqual(sum(deletes(kimai).values()), 5)

	def test_a_delete_is_refused_without_its_permission_and_counted_all_the_same(self):
		kimai = FakeKimai(token=TOKEN, permissions=DEFAULT_PERMISSIONS | SYNC_PERMISSIONS)
		records = {
			"customers": kimai.add_customer("Invented Kept Customer"),
			"projects": kimai.add_project("Invented Kept Project"),
			"activities": kimai.add_activity("Invented Kept Activity"),
		}

		for kind, record in records.items():
			with self.subTest(kind=kind):
				self.assertEqual(send(kimai, "DELETE", f"{kind}/{record}").status, 403)
				self.assertIn(record, getattr(kimai, kind))
				self.assertEqual(deletes(kimai)[("DELETE", f"/api/{kind}/{{id}}")], 1)

	def test_a_delete_that_kimai_permits_removes_the_record_and_what_hangs_on_it(self):
		"""What the app must never cause: with the permission, one DELETE on a customer takes its projects, their
		activities and their time entries along. The count shows the request, so a sync that sent it would be seen."""
		permissions = DEFAULT_PERMISSIONS | {"delete_customer", "delete_project", "delete_activity"}
		kimai = FakeKimai(token=TOKEN, permissions=permissions)
		customer = kimai.add_customer("Invented Doomed Customer")
		project = kimai.add_project("Invented Doomed Project", customer=customer)
		activity = kimai.add_activity("Invented Doomed Activity", project=project)
		shared = kimai.add_activity("Invented Global Activity")
		entry = kimai.add_entry(project=project, activity=shared)
		other = kimai.add_project(
			"Invented Other Project", customer=kimai.add_customer("Invented Other Customer")
		)

		answer = send(kimai, "DELETE", f"customers/{customer}")

		self.assertEqual((answer.status, answer.body), (204, b""))
		self.assertNotIn(customer, kimai.customers)
		self.assertNotIn(project, kimai.projects)
		self.assertNotIn(activity, kimai.activities)
		self.assertNotIn(entry, kimai.entries)
		self.assertIn(shared, kimai.activities)
		self.assertIn(other, kimai.projects)
		self.assertEqual(deletes(kimai), {("DELETE", "/api/customers/{id}"): 1})
		self.assertEqual(send(kimai, "DELETE", f"projects/{other}").status, 204)
		self.assertEqual(send(kimai, "DELETE", f"activities/{shared}").status, 204)
		self.assertEqual((list(kimai.projects), list(kimai.activities)), ([], []))


class ClientNeverDeletesTest(SyncSwitchCase):
	def test_the_client_offers_no_call_that_deletes(self):
		names = [name for name in dir(KimaiClient) if any(word in name.lower() for word in DELETING_NAMES)]

		self.assertEqual(names, [])
		self.assertEqual(
			[name for name in vars(client_module) if any(word in name.lower() for word in DELETING_NAMES)], []
		)

	def test_the_client_sends_no_method_but_get_post_and_patch(self):
		methods = {
			text for text in string_constants(Path(client_module.__file__)) if text.upper() in HTTP_METHODS
		}

		self.assertIn("GET", methods)
		self.assertEqual(methods - SENT_BY_THE_CLIENT, set())

	def test_no_module_of_the_app_names_the_method_delete(self):
		"""Every request to Kimai goes through the client; a module that built a DELETE of its own would have to
		name the method."""
		modules = [
			path
			for path in sorted(APP.rglob("*.py"))
			if "tests" not in path.relative_to(APP).parts and "__pycache__" not in path.parts
		]
		self.assertGreater(len(modules), 20)

		named = [
			str(path.relative_to(APP))
			for path in modules
			if any(text.strip().upper() == "DELETE" for text in string_constants(path))
		]

		self.assertEqual(named, [])

	def test_every_call_of_the_client_reaches_kimai_without_a_delete(self):
		for request in self.requests_of_every_call():
			self.assertIn(request.method, SENT_BY_THE_CLIENT)

	def requests_of_every_call(self) -> list:
		"""Every public call of the client, made once against the fake Kimai with an entry to read and to mark and a
		customer, a project and an activity to create and to change. A call that needs an argument this test does not know fails here, so a new
		call cannot stay unseen."""
		kimai = FakeKimai(token=TOKEN, permissions=DEFAULT_PERMISSIONS | SYNC_PERMISSIONS)
		customer = kimai.add_customer("Invented Customer Of Every Call")
		known = {
			"entry_id": kimai.add_entry(),
			"exported": True,
			"customer_id": customer,
			"activity_id": kimai.add_activity("Invented Activity Of Every Call"),
			"project_id": kimai.add_project("Invented Project Of Every Call", customer=customer),
			"customer": customer,
			"name": "Invented Name Of Every Call",
			"visible": True,
			"fields": {"orderNumber": "Invented Order Of Every Call"},
		}
		client = kimai.client()
		called = []
		for name, member in vars(KimaiClient).items():
			if name.startswith("_") or not inspect.isfunction(member):
				continue
			required = [
				parameter.name
				for parameter in list(inspect.signature(member).parameters.values())[1:]
				if parameter.default is inspect.Parameter.empty
			]
			result = getattr(client, name)(**{parameter: known[parameter] for parameter in required})
			# A call that reads page by page sends its requests only when it is read.
			if inspect.isgenerator(result):
				list(result)
			called.append(name)
		self.assertGreater(len(called), 5)
		self.assertEqual(deletes(kimai), {})
		return kimai.requests


class SyncNeverDeletesTest(SyncSwitchCase):
	def test_saving_and_deleting_master_data_in_erpnext_sends_no_delete_to_kimai(self):
		self.switch(**dict.fromkeys(SWITCHES.values(), ALL))

		for doctype in SWITCHES:
			with self.subTest(doctype=doctype):
				name = self.record(doctype, f"Invented {doctype} Never Deleted In Kimai")
				self.touch(doctype, name)
				frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)

		self.assertEqual(deletes(self.kimai), {})
		self.assertEqual(self.kimai.requests, [])

	def test_changing_and_renaming_a_mapped_record_sends_no_delete_to_kimai(self):
		self.switch(**dict.fromkeys(SWITCHES.values(), ALL))
		self.kimai.permissions |= SYNC_PERMISSIONS | {"delete_customer", "delete_project", "delete_activity"}
		frappe.db.delete("Kimai Mapping", {"kind": ["in", ["Customer", "Project", "Activity"]]})
		self.addCleanup(frappe.cache.delete_value, run.LOCK)
		names = {
			doctype: self.record(doctype, f"Invented {doctype} Changed In Kimai") for doctype in SWITCHES
		}
		frappe.db.set_value("Project", names["Project"], "customer", names["Customer"])
		self.assertEqual(run.run(self.company).created, 3)
		before = (len(self.kimai.customers), len(self.kimai.projects), len(self.kimai.activities))

		frappe.db.set_value("Customer", names["Customer"], "customer_name", "Invented Changed Customer Name")
		frappe.db.set_value("Project", names["Project"], "project_name", "Invented Changed Project Name")
		for doctype, name in names.items():
			self.touch(doctype, name)
		frappe.rename_doc(
			"Activity Type", names["Activity Type"], "Invented Renamed Activity Never Deleted", force=True
		)
		result = run.run(self.company)

		self.assertEqual(result.updated, 3)
		self.assertEqual(deletes(self.kimai), {})
		self.assertEqual({request.method for request in self.kimai.requests}, {"GET", "POST", "PATCH"})
		self.assertEqual(
			(len(self.kimai.customers), len(self.kimai.projects), len(self.kimai.activities)), before
		)

	def test_hiding_and_showing_a_mapped_record_sends_no_delete_to_kimai(self):
		self.switch(**dict.fromkeys(SWITCHES.values(), ALL))
		self.kimai.permissions |= SYNC_PERMISSIONS | {"delete_customer", "delete_project", "delete_activity"}
		frappe.db.delete("Kimai Mapping", {"kind": ["in", ["Customer", "Project", "Activity"]]})
		self.addCleanup(frappe.cache.delete_value, run.LOCK)
		names = {doctype: self.record(doctype, f"Invented {doctype} Hidden In Kimai") for doctype in SWITCHES}
		frappe.db.set_value("Project", names["Project"], "customer", names["Customer"])
		self.assertEqual(run.run(self.company).created, 3)
		out_of_use = {"Customer": ("disabled", 1, 0), "Project": ("status", "Cancelled", "Open")}
		out_of_use["Activity Type"] = out_of_use["Customer"]

		counted = []
		for step in (1, 2):
			for doctype, name in names.items():
				frappe.db.set_value(doctype, name, out_of_use[doctype][0], out_of_use[doctype][step])
				self.touch(doctype, name)
			result = run.run(self.company)
			counted.append((result.hidden, result.updated))

		self.assertEqual(counted, [(3, 0), (0, 3)])
		self.assertEqual(deletes(self.kimai), {})
		self.assertEqual(
			(len(self.kimai.customers), len(self.kimai.projects), len(self.kimai.activities)), (1, 1, 1)
		)

	def test_deleting_a_mapped_record_in_erpnext_hides_it_in_kimai_and_sends_no_delete(self):
		self.switch(**dict.fromkeys(SWITCHES.values(), ALL))
		self.kimai.permissions |= SYNC_PERMISSIONS | {"delete_customer", "delete_project", "delete_activity"}
		frappe.db.delete("Kimai Mapping", {"kind": ["in", ["Customer", "Project", "Activity"]]})
		self.addCleanup(frappe.cache.delete_value, run.LOCK)
		names = {
			doctype: self.record(doctype, f"Invented {doctype} Deleted In ERPNext") for doctype in SWITCHES
		}
		frappe.db.set_value("Project", names["Project"], "customer", names["Customer"])
		self.assertEqual(run.run(self.company).created, 3)

		for doctype in ("Activity Type", "Project", "Customer"):
			frappe.delete_doc(doctype, names[doctype], ignore_permissions=True)
		result = run.run(self.company)

		self.assertEqual(result.hidden, 3)
		self.assertEqual(deletes(self.kimai), {})
		self.assertEqual({request.method for request in self.kimai.requests}, {"GET", "POST", "PATCH"})
		records = [
			*self.kimai.customers.values(),
			*self.kimai.projects.values(),
			*self.kimai.activities.values(),
		]
		self.assertEqual([record.visible for record in records], [False, False, False])

	def test_no_setting_of_the_actions_makes_the_sync_send_a_delete(self):
		self.kimai.permissions |= SYNC_PERMISSIONS | {"delete_customer", "delete_project", "delete_activity"}
		frappe.db.delete("Kimai Mapping", {"kind": ["in", ["Customer", "Project", "Activity"]]})
		self.addCleanup(frappe.cache.delete_value, run.LOCK)
		actions = ("sync_create", "sync_update", "sync_hide")

		for off in (None, *actions):
			with self.subTest(off=off):
				switches = {**dict.fromkeys(actions, 1), **({off: 0} if off else {})}
				self.switch(**dict.fromkeys(SWITCHES.values(), ALL), **switches)
				self.assertEqual(
					frappe.db.get_value("Kimai Connection", self.company, off or "sync_hide"), int(not off)
				)
				label = f"Invented Without {off or 'Nothing Off'}"
				kept = site_data_activity(f"{label} Kept Consulting")
				gone = site_data_activity(f"{label} Gone Consulting")
				run.run(self.company)
				frappe.db.set_value("Activity Type", kept, "disabled", 1)
				self.touch("Activity Type", kept)
				if frappe.db.exists("Kimai Mapping", {"kind": "Activity", "target": gone}):
					frappe.delete_doc("Activity Type", gone, ignore_permissions=True)
				run.run(self.company)

		self.assertEqual(deletes(self.kimai), {})
		self.assertEqual({request.method for request in self.kimai.requests}, {"GET", "POST", "PATCH"})

	def test_taking_the_release_of_a_mapped_record_away_hides_it_and_sends_no_delete(self):
		self.kimai.permissions |= SYNC_PERMISSIONS | {"delete_customer", "delete_project", "delete_activity"}
		frappe.db.delete("Kimai Mapping", {"kind": ["in", ["Customer", "Project", "Activity"]]})
		self.addCleanup(frappe.cache.delete_value, run.LOCK)
		self.switch(**dict.fromkeys(SWITCHES.values(), RELEASED_ONLY))
		activity = site_data_activity("Invented Release Taken Away Consulting")
		for released in (1, 0, 1, 0):
			(self.give_release if released else self.take_release)("Activity Type", activity)
			self.touch("Activity Type", activity)
			run.run(self.company)

		self.assertEqual([record.visible for record in self.kimai.activities.values()], [False])
		self.assertEqual(deletes(self.kimai), {})
		self.assertEqual({request.method for request in self.kimai.requests}, {"GET", "POST", "PATCH"})

	def test_a_reconciliation_maps_and_creates_and_sends_no_delete_and_no_change(self):
		"""With the permissions to delete granted: the reconciliation reads the lists and creates what is missing,
		and a record of Kimai it does not map is neither deleted nor changed."""
		self.switch(**dict.fromkeys(SWITCHES.values(), ALL))
		self.kimai.permissions |= SYNC_PERMISSIONS | {"delete_customer", "delete_project", "delete_activity"}
		frappe.db.delete("Kimai Mapping", {"kind": ["in", ["Customer", "Project", "Activity"]]})
		self.addCleanup(frappe.cache.delete_value, run.LOCK)
		out_of_use()
		foreign = self.kimai.add_customer("Invented Foreign Customer Never Deleted")
		self.kimai.add_project("Invented Foreign Project Never Deleted", customer=foreign)
		self.kimai.add_activity("Invented Doubled Activity Never Deleted")
		self.kimai.add_activity("Invented Doubled Activity Never Deleted")
		self.kimai.add_activity("Invented Known Activity Never Deleted", visible=False)
		site_data_activity("Invented Doubled Activity Never Deleted")
		site_data_activity("Invented Known Activity Never Deleted")
		names = {doctype: self.record(doctype, f"Invented {doctype} Reconciled") for doctype in SWITCHES}
		frappe.db.set_value("Project", names["Project"], "customer", names["Customer"])

		for _ in range(2):
			result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, result.created), (0, 0))
		self.assertEqual(deletes(self.kimai), {})
		self.assertEqual({request.method for request in self.kimai.requests}, {"GET", "POST"})
		self.assertEqual(
			(len(self.kimai.customers), len(self.kimai.projects), len(self.kimai.activities)), (2, 2, 4)
		)
