"""A Project of ERPNext that has a customer is afterwards a project of Kimai under the Kimai customer of its
customer, and a Kimai Mapping ties the two together.

A project of Kimai always belongs to a customer, so the run (stempelwerk.sync.run) needs the Kimai customer first. A
customer that has a mapping is used as it is; one that Kimai does not hold yet is sent ahead of the project, also
when the customer itself is not released while the customers are sent as "Released only". With the customers
switched off the project is not sent and says so. A project without a customer is not sent, is reported once with
that reason and waits until it is saved again. A project of Kimai is taken over only under the Kimai customer of
its customer. All data is invented."""

from unittest.mock import patch

import frappe

from stempelwerk.mapping import site as mapping_site
from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import SYNC_PERMISSIONS
from stempelwerk.tests.test_sync_switch import (
	ALL,
	CUSTOMERS,
	NOTE,
	OFF,
	PROJECTS,
	RELEASED,
	RELEASED_ONLY,
	SyncSwitchCase,
)

MAPPING = "Kimai Mapping"
LOG = "Kimai Sync Log"
ERROR_LOG = "Error Log"
CUSTOMER_LIST = ("GET", "/api/customers")
CUSTOMER_CREATE = ("POST", "/api/customers")
LIST = ("GET", "/api/projects")
CREATE = ("POST", "/api/projects")


class SyncProjectCase(SyncSwitchCase):
	"""The projects and the customers switched on, a token that may create and change both, and no trace of an
	earlier run."""

	def setUp(self):
		super().setUp()
		self.kimai.permissions |= SYNC_PERMISSIONS
		frappe.db.delete(MAPPING, {"kind": ["in", ["Customer", "Project"]]})
		frappe.db.delete(LOG)
		frappe.db.delete(ERROR_LOG)
		self.switch(**{CUSTOMERS: ALL, PROJECTS: ALL})
		self.addCleanup(frappe.cache.delete_value, run.LOCK)

	def customer(self, name: str, **values) -> str:
		return site_data.customer(name, **values)

	def mapped_customer(self, name: str, *, visible: bool = True) -> tuple[str, int]:
		"""A customer of ERPNext that a person mapped to a customer of Kimai by hand, with no note of its own."""
		customer = self.customer(name)
		kimai_id = self.kimai.add_customer(name, visible=visible)
		self.map("Customer", kimai_id, customer)
		frappe.db.delete(NOTE, {"kind": "Customer", "record": customer})
		return customer, kimai_id

	def map(self, kind: str, kimai_id: int, target: str) -> None:
		frappe.get_doc(
			{
				"doctype": MAPPING,
				"company": self.company,
				"kind": kind,
				"kimai_id": kimai_id,
				"target": target,
			}
		).insert(ignore_permissions=True)

	def project(self, name: str, customer: str | None = None, **values) -> str:
		"""A new project of ERPNext, saved as a person saves it in the desk; the save notes it."""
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

	def mappings(self, kind: str = "Project") -> list[dict]:
		return frappe.get_all(
			MAPPING,
			filters={"kind": kind},
			fields=["name", "kind", "kimai_id", "kimai_name", "target_doctype", "target"],
			order_by="kimai_id asc",
		)

	def pairs(self, kind: str = "Project") -> list[tuple[int, str]]:
		return [(mapping["kimai_id"], mapping["target"]) for mapping in self.mappings(kind)]

	def sent(self) -> list[tuple[str, str]]:
		return [(request.method, request.route) for request in self.kimai.requests]

	def outcomes(self, result) -> list[tuple[str, str, str, str | None]]:
		return [(one.kind, one.record, one.result, one.code) for one in result.outcomes]

	def logs(self) -> list:
		return [
			frappe.get_doc(LOG, name) for name in frappe.get_all(LOG, pluck="name", order_by="creation asc")
		]


class SyncProjectWithMappedCustomerTest(SyncProjectCase):
	def test_a_project_with_a_mapped_customer_is_a_project_of_kimai_under_that_customer_and_mapped(self):
		customer, kimai_customer = self.mapped_customer("Invented Mapped Customer Of A Project Ltd")
		name = self.project("Invented Synced Project", customer)
		self.assertEqual([(note["kind"], note["record"]) for note in self.notes()], [("Project", name)])
		self.assertEqual(self.kimai.requests, [])

		result = run.run(self.company)

		(project,) = self.kimai.projects.values()
		self.assertEqual(
			(project.name, project.customer, project.visible),
			("Invented Synced Project", kimai_customer, True),
		)
		self.assertEqual(
			self.mappings(),
			[
				{
					"name": self.mapping_name("Project", project.id),
					"kind": "Project",
					"kimai_id": project.id,
					"kimai_name": "Invented Synced Project",
					"target_doctype": "Project",
					"target": name,
				}
			],
		)
		self.assertEqual(self.notes(), [])
		# The customer is known by its mapping; Kimai is not asked for the customers at all.
		self.assertEqual(self.sent(), [LIST, CREATE])
		self.assertEqual(self.outcomes(result), [("Project", name, "created", None)])
		self.assertEqual(len(self.kimai.customers), 1)

	def test_the_list_holds_every_project_whatever_its_dates_and_the_visibility_of_its_customer(self):
		customer, _ = self.mapped_customer("Invented Customer Behind A List Of Projects Ltd")
		self.project("Invented Project Behind A List", customer)

		run.run(self.company)

		params = self.kimai.requests[0].params
		self.assertEqual((params["ignoreDates"], params["visible"]), ("1", "3"))
		self.assertNotIn("customer", params)

	def test_several_projects_are_created_in_one_run_with_one_read_of_the_list(self):
		customer, kimai_customer = self.mapped_customer("Invented Customer Of Many Projects Ltd")
		names = [self.project(f"Invented Project Of Many {number}", customer) for number in range(3)]

		result = run.run(self.company)

		self.assertEqual(sorted(target for _, target in self.pairs()), sorted(names))
		self.assertEqual({project.customer for project in self.kimai.projects.values()}, {kimai_customer})
		self.assertEqual((self.sent().count(LIST), self.sent().count(CREATE)), (1, 3))
		self.assertEqual(result.created, 3)

	def test_a_mapped_customer_is_used_even_while_the_customers_are_switched_off(self):
		"""The switch of the customers decides what the app writes of customers. A customer that is in Kimai and
		mapped needs no write."""
		customer, kimai_customer = self.mapped_customer("Invented Mapped Customer While Off Ltd")
		self.switch(**{CUSTOMERS: OFF, PROJECTS: ALL})
		name = self.project("Invented Project Under A Mapped Customer While Off", customer)

		result = run.run(self.company)

		(project,) = self.kimai.projects.values()
		self.assertEqual((project.customer, self.pairs()), (kimai_customer, [(project.id, name)]))
		self.assertEqual(result.created, 1)

	def test_a_missing_permission_leaves_the_note_and_names_the_permission(self):
		customer, _ = self.mapped_customer("Invented Customer Of A Refused Project Ltd")
		name = self.project("Invented Project Without Permission", customer)
		self.kimai.revoke("create_project")

		result = run.run(self.company)

		self.assertEqual(self.kimai.projects, {})
		self.assertEqual([note["record"] for note in self.notes()], [name])
		self.assertEqual(self.outcomes(result), [("Project", name, "failed", "permission_missing")])
		self.assertIn("create_project", result.outcomes[0].text)

	def test_a_project_under_a_customer_that_kimai_hides_is_refused_by_kimai_and_stays_noted(self):
		"""Kimai takes only a visible customer for a new project. The run does not look at the customer of Kimai
		before it asks, so the refusal is Kimai's, with its status."""
		customer, _ = self.mapped_customer("Invented Customer Hidden In Kimai Ltd", visible=False)
		name = self.project("Invented Project Under A Hidden Customer", customer)

		result = run.run(self.company)

		self.assertEqual(self.kimai.projects, {})
		self.assertEqual(self.outcomes(result), [("Project", name, "failed", "record_refused")])
		self.assertEqual([note["record"] for note in self.notes()], [name])

	def test_a_customer_that_several_customers_of_kimai_are_mapped_to_leaves_the_project_unsent(self):
		customer, _ = self.mapped_customer("Invented Twice Mapped Customer Ltd")
		self.map("Customer", self.kimai.add_customer("Invented Twice Mapped Customer Second Ltd"), customer)
		name = self.project("Invented Project Of A Twice Mapped Customer", customer)

		result = run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.outcomes(result), [("Project", name, "failed", "customer_ambiguous")])
		self.assertEqual([note["record"] for note in self.notes()], [name])


class SyncProjectCustomerFirstTest(SyncProjectCase):
	def test_a_customer_that_is_not_in_kimai_yet_is_created_first_and_the_project_under_it(self):
		customer = self.customer("Invented New Customer Of A Project Ltd")
		name = self.project("Invented Project Of A New Customer", customer)

		result = run.run(self.company)

		(kimai_customer,) = self.kimai.customers.values()
		(project,) = self.kimai.projects.values()
		self.assertEqual(kimai_customer.name, "Invented New Customer Of A Project Ltd")
		self.assertEqual(
			(project.name, project.customer), ("Invented Project Of A New Customer", kimai_customer.id)
		)
		self.assertEqual(self.pairs("Customer"), [(kimai_customer.id, customer)])
		self.assertEqual(self.pairs(), [(project.id, name)])
		self.assertEqual(self.sent(), [CUSTOMER_LIST, CUSTOMER_CREATE, LIST, CREATE])
		self.assertEqual(
			self.outcomes(result),
			[("Customer", customer, "created", None), ("Project", name, "created", None)],
		)
		self.assertEqual(self.notes(), [])

	def test_a_released_project_waits_for_its_unreleased_customer_and_goes_after_the_release(self):
		self.switch(**{CUSTOMERS: RELEASED_ONLY, PROJECTS: RELEASED_ONLY})
		customer = self.customer("Invented Unreleased Customer Of A Released Project Ltd")
		name = self.project("Invented Released Project", customer, **{RELEASED: 1})
		self.assertEqual([(note["kind"], note["record"]) for note in self.notes()], [("Project", name)])

		waiting = run.run(self.company)

		self.assertEqual(self.outcomes(waiting), [("Project", name, "failed", "customer_not_released")])
		self.assertEqual(self.sent(), [])
		self.assertIn("not released", waiting.outcomes[0].text)

		self.give_release("Customer", customer)
		result = run.run(self.company)

		(kimai_customer,) = self.kimai.customers.values()
		(project,) = self.kimai.projects.values()
		self.assertEqual(project.customer, kimai_customer.id)
		self.assertEqual(self.sent(), [CUSTOMER_LIST, CUSTOMER_CREATE, LIST, CREATE])
		self.assertEqual(
			self.outcomes(result),
			[("Customer", customer, "created", None), ("Project", name, "created", None)],
		)
		self.assertEqual(self.notes(), [])

	def test_an_unreleased_project_takes_no_customer_along(self):
		self.switch(**{CUSTOMERS: RELEASED_ONLY, PROJECTS: RELEASED_ONLY})
		customer = self.customer("Invented Unreleased Customer Of An Unreleased Project Ltd")
		self.project("Invented Unreleased Project", customer)

		run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual((self.kimai.customers, self.kimai.projects), ({}, {}))

	def test_a_customer_of_kimai_with_the_same_name_is_taken_over_for_the_project(self):
		existing = self.kimai.add_customer("Invented Known Customer Of A Project Ltd", number="C-0011")
		customer = self.customer("Invented Known Customer Of A Project Ltd")
		frappe.db.delete(NOTE, {"kind": "Customer"})
		name = self.project("Invented Project Of A Known Customer", customer)

		result = run.run(self.company)

		(project,) = self.kimai.projects.values()
		self.assertEqual(len(self.kimai.customers), 1)
		self.assertEqual(project.customer, existing)
		self.assertEqual(self.pairs("Customer"), [(existing, customer)])
		self.assertEqual(
			self.outcomes(result),
			[("Customer", customer, "adopted", None), ("Project", name, "created", None)],
		)
		self.assertEqual((result.created, result.mapped), (1, 1))

	def test_two_projects_of_one_new_customer_create_the_customer_once(self):
		customer = self.customer("Invented Customer Of Two Projects Ltd")
		frappe.db.delete(NOTE, {"kind": "Customer"})
		names = [self.project(f"Invented Project Of Two {number}", customer) for number in range(2)]

		result = run.run(self.company)

		self.assertEqual(len(self.kimai.customers), 1)
		self.assertEqual(sorted(target for _, target in self.pairs()), sorted(names))
		self.assertEqual((self.sent().count(CUSTOMER_LIST), self.sent().count(CUSTOMER_CREATE)), (1, 1))
		self.assertEqual(result.created, 3)

	def test_a_project_whose_own_name_kimai_would_refuse_sends_no_customer_ahead(self):
		customer = self.customer("Invented Customer Of A Badly Named Project Ltd")
		frappe.db.delete(NOTE, {"kind": "Customer"})
		name = self.project("P", customer)

		result = run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.outcomes(result), [("Project", name, "failed", "name_too_short")])

	def test_a_customer_that_could_not_be_sent_leaves_its_projects_unsent_and_is_tried_once(self):
		self.kimai.add_customer("Invented Ambiguous Customer Of Projects Ltd")
		self.kimai.add_customer("Invented Ambiguous Customer Of Projects Ltd")
		customer = self.customer("Invented Ambiguous Customer Of Projects Ltd")
		names = [
			self.project(f"Invented Project Behind An Ambiguous Customer {number}", customer)
			for number in range(2)
		]

		result = run.run(self.company)

		self.assertEqual(self.sent(), [CUSTOMER_LIST])
		self.assertEqual(self.kimai.projects, {})
		self.assertEqual(
			self.outcomes(result),
			[
				("Customer", customer, "failed", "ambiguous_name"),
				*(("Project", name, "failed", "customer_not_synced") for name in sorted(names)),
			],
		)
		self.assertEqual(len(self.notes()), 3)

	def test_a_customer_sent_ahead_that_fails_is_a_failed_record_of_its_own_beside_the_project(self):
		customer = self.customer("Invented Customer Without Permission Of A Project Ltd")
		frappe.db.delete(NOTE, {"kind": "Customer"})
		name = self.project("Invented Project Behind A Refused Customer", customer)
		self.kimai.revoke("create_customer")

		result = run.run(self.company)

		self.assertEqual(self.sent(), [CUSTOMER_LIST, CUSTOMER_CREATE])
		self.assertEqual(
			self.outcomes(result),
			[
				("Customer", customer, "failed", "permission_missing"),
				("Project", name, "failed", "customer_not_synced"),
			],
		)
		self.assertIn("create_customer", result.outcomes[0].text)
		self.assertTrue(result.outcomes[1].text.strip())

	def test_a_disabled_customer_that_is_not_in_kimai_leaves_the_project_unsent(self):
		customer = self.customer("Invented Disabled Customer Of A Project Ltd")
		name = self.project("Invented Project Of A Disabled Customer", customer)
		frappe.db.set_value("Customer", customer, "disabled", 1)
		frappe.db.delete(NOTE, {"kind": "Customer"})

		result = run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.outcomes(result), [("Project", name, "failed", "customer_disabled")])
		self.assertEqual([note["record"] for note in self.notes()], [name])

	def test_a_run_that_stopped_after_the_customer_leaves_no_second_customer(self):
		customer = self.customer("Invented Customer Of A Stopped Project Run Ltd")
		frappe.db.delete(NOTE, {"kind": "Customer"})
		name = self.project("Invented Project Of A Stopped Run", customer)
		real = mapping_site.write_synced

		def failing(company, kind, kimai_id, kimai_name, target):
			if kind == "Project":
				raise RuntimeError("invented crash")
			return real(company, kind, kimai_id, kimai_name, target)

		with patch.object(mapping_site, "write_synced", side_effect=failing):
			first = run.run(self.company)
		# What the site wrote for the note went with it, the mapping of the customer among it; Kimai keeps both.
		self.assertEqual(self.outcomes(first), [("Project", name, "failed", "unexpected_error")])
		self.assertEqual((self.pairs("Customer"), self.pairs()), ([], []))
		self.assertEqual((len(self.kimai.customers), len(self.kimai.projects)), (1, 1))

		second = run.run(self.company)

		(kimai_customer,) = self.kimai.customers
		(project,) = self.kimai.projects
		self.assertEqual(self.pairs("Customer"), [(kimai_customer, customer)])
		self.assertEqual(self.pairs(), [(project, name)])
		self.assertEqual(
			self.outcomes(second),
			[("Customer", customer, "adopted", None), ("Project", name, "adopted", None)],
		)
		self.assertEqual(self.notes(), [])


class SyncProjectCustomersOffTest(SyncProjectCase):
	def test_with_the_customers_switched_off_a_project_of_a_customer_that_is_not_in_kimai_is_not_sent(self):
		customer = self.customer("Invented Customer While Customers Are Off Ltd")
		self.switch(**{CUSTOMERS: OFF, PROJECTS: ALL})
		frappe.db.delete(NOTE)
		name = self.project("Invented Project While Customers Are Off", customer)

		result = run.run_locked(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual((self.kimai.customers, self.kimai.projects), ({}, {}))
		self.assertEqual(self.outcomes(result), [("Project", name, "failed", "customer_switched_off")])
		self.assertEqual((self.pairs("Customer"), self.pairs()), ([], []))
		# It waits as refused, and every run looks at it again: switching the customers on is no save of the
		# project.
		self.assertEqual([(note["record"], note["state"]) for note in self.notes()], [(name, "Refused")])
		(log,) = self.logs()
		self.assertEqual(
			[(row.kind, row.record, row.error_code) for row in log.details],
			[("Project", name, "customer_switched_off")],
		)
		self.assertTrue(log.details[0].text.strip())

		self.switch(**{CUSTOMERS: RELEASED_ONLY, PROJECTS: ALL})
		later = run.run(self.company)

		self.assertEqual(
			self.outcomes(later),
			[("Customer", customer, "created", None), ("Project", name, "created", None)],
		)


class SyncProjectWithoutCustomerTest(SyncProjectCase):
	def test_a_project_without_a_customer_is_not_sent_and_reported_with_that_reason(self):
		name = self.project("Invented Project Without A Customer")

		result = run.run_locked(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.kimai.projects, {})
		self.assertEqual(self.mappings(), [])
		self.assertEqual(self.outcomes(result), [("Project", name, "failed", "project_without_customer")])
		(log,) = self.logs()
		self.assertEqual((log.status, log.records_failed), ("Partial", 1))
		self.assertEqual(
			[(row.kind, row.record, row.error_code) for row in log.details],
			[("Project", name, "project_without_customer")],
		)
		self.assertIn("customer", log.details[0].text)
		self.assertEqual(frappe.get_all(ERROR_LOG), [])

	def test_it_is_reported_once_and_not_again_while_it_has_no_customer(self):
		name = self.project("Invented Project Reported Once")
		run.run_locked(self.company)
		self.assertEqual(
			[(note["record"], note["state"], note["error_code"]) for note in self.notes()],
			[(name, "Refused", "project_without_customer")],
		)

		again = run.run_locked(self.company)

		self.assertEqual([one for one in again.outcomes if one.result == "failed"], [])
		self.assertEqual(len(self.logs()), 1)
		self.assertEqual(self.kimai.requests, [])

		# Saved without a customer still, nothing has changed: it is not reported a second time.
		self.touch("Project", name)
		third = run.run_locked(self.company)

		self.assertEqual([one for one in third.outcomes if one.result == "failed"], [])
		self.assertEqual(len(self.logs()), 1)
		self.assertEqual(
			[(note["state"], note["error_code"]) for note in self.notes()],
			[("Refused", "project_without_customer")],
		)

	def test_once_it_has_a_customer_it_is_sent(self):
		name = self.project("Invented Project That Gets A Customer")
		run.run(self.company)
		customer, kimai_customer = self.mapped_customer("Invented Customer Given Later Ltd")
		doc = frappe.get_doc("Project", name)
		doc.customer = customer
		doc.save(ignore_permissions=True)

		result = run.run(self.company)

		(project,) = self.kimai.projects.values()
		self.assertEqual((project.customer, self.pairs()), (kimai_customer, [(project.id, name)]))
		self.assertEqual(self.outcomes(result), [("Project", name, "created", None)])
		self.assertEqual(self.notes(), [])

	def test_the_projects_beside_it_go_through(self):
		customer, _ = self.mapped_customer("Invented Customer Beside A Lone Project Ltd")
		lone = self.project("Invented Lone Project A")
		good = self.project("Invented Project B With A Customer", customer)

		result = run.run(self.company)

		self.assertEqual([target for _, target in self.pairs()], [good])
		self.assertEqual(
			self.outcomes(result),
			[("Project", lone, "failed", "project_without_customer"), ("Project", good, "created", None)],
		)


class SyncProjectAdoptedTest(SyncProjectCase):
	def test_a_project_of_kimai_with_the_same_name_under_the_customer_is_taken_over(self):
		customer, kimai_customer = self.mapped_customer("Invented Customer Of A Known Project Ltd")
		existing = self.kimai.add_project("Invented Known Project ", customer=kimai_customer, number="P-0007")
		name = self.project("Invented Known Project", customer)

		result = run.run(self.company)

		self.assertEqual(len(self.kimai.projects), 1)
		self.assertEqual(self.pairs(), [(existing, name)])
		self.assertEqual(self.sent(), [LIST])
		self.assertEqual(self.kimai.project(existing).number, "P-0007")
		self.assertEqual((result.created, result.adopted), (0, 1))

	def test_a_hidden_project_under_the_customer_is_found_and_taken_over_as_well(self):
		customer, kimai_customer = self.mapped_customer("Invented Customer Of A Hidden Project Ltd")
		existing = self.kimai.add_project(
			"Invented Hidden Known Project", customer=kimai_customer, visible=False
		)
		name = self.project("Invented Hidden Known Project", customer)

		run.run(self.company)

		self.assertEqual(self.pairs(), [(existing, name)])

	def test_a_project_of_the_same_name_under_another_customer_is_never_taken_over(self):
		customer, kimai_customer = self.mapped_customer("Invented Customer Of The Right Project Ltd")
		other_customer = self.kimai.add_customer("Invented Other Customer With A Project Ltd")
		foreign = self.kimai.add_project("Invented Twice Named Project", customer=other_customer)
		name = self.project("Invented Twice Named Project", customer)

		result = run.run(self.company)

		self.assertEqual(len(self.kimai.projects), 2)
		created = max(self.kimai.projects)
		self.assertNotEqual(created, foreign)
		self.assertEqual(self.kimai.project(created).customer, kimai_customer)
		self.assertEqual(self.kimai.project(foreign).customer, other_customer)
		self.assertEqual(self.pairs(), [(created, name)])
		self.assertEqual((result.created, result.adopted), (1, 0))

	def test_of_two_projects_of_the_name_the_one_under_the_customer_is_taken(self):
		customer, kimai_customer = self.mapped_customer("Invented Customer Of One Of Two Projects Ltd")
		other_customer = self.kimai.add_customer("Invented Customer Of The Other Of Two Projects Ltd")
		self.kimai.add_project("Invented Shared Project Name", customer=other_customer)
		right = self.kimai.add_project("Invented Shared Project Name", customer=kimai_customer)
		name = self.project("Invented Shared Project Name", customer)

		run.run(self.company)

		self.assertEqual(self.pairs(), [(right, name)])
		self.assertEqual(len(self.kimai.projects), 2)

	def test_several_free_projects_of_the_name_under_the_customer_are_left_alone(self):
		customer, kimai_customer = self.mapped_customer("Invented Customer Of Ambiguous Projects Ltd")
		for _ in range(2):
			self.kimai.add_project("Invented Ambiguous Project", customer=kimai_customer)
		name = self.project("Invented Ambiguous Project", customer)

		result = run.run(self.company)

		self.assertEqual(len(self.kimai.projects), 2)
		self.assertEqual(self.mappings(), [])
		self.assertEqual(self.outcomes(result), [("Project", name, "failed", "ambiguous_name")])

	def test_a_project_that_a_mapping_names_already_is_not_taken_over(self):
		customer, kimai_customer = self.mapped_customer("Invented Customer Of A Taken Project Ltd")
		taken = self.kimai.add_project("Invented Taken Project", customer=kimai_customer)
		owner = self.project("Invented Owner Of The Taken Project", customer)
		frappe.db.delete(NOTE)
		self.map("Project", taken, owner)
		name = self.project("Invented Taken Project", customer)

		run.run(self.company)

		self.assertEqual(len(self.kimai.projects), 2)
		self.assertEqual(self.pairs(), [(taken, owner), (max(self.kimai.projects), name)])

	def test_no_request_of_a_run_deletes_anything(self):
		customer = self.customer("Invented Customer Of A Never Deleted Project Ltd")
		self.project("Invented Never Deleted Project", customer)

		run.run(self.company)

		self.assertEqual({method for method, _ in self.sent()}, {"GET", "POST"})
