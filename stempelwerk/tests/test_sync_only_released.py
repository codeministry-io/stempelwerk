"""Where only the released records of a kind go to Kimai, a record nobody released never arrives there: its save
notes nothing, a run sends nothing for it, and the reconciliation neither maps it nor creates it, whatever Kimai
holds under its name. The one exception is the customer of a released project, which goes along with it.

What is read are the records and the requests of the fake Kimai and the Kimai Mappings of the site. All data is
invented."""

import frappe

from stempelwerk.sync import reconcile, run
from stempelwerk.tests import site_data
from stempelwerk.tests.test_reconcile import out_of_use
from stempelwerk.tests.test_sync_release_removed import FIELD, ReleaseCase
from stempelwerk.tests.test_sync_switch import RELEASED_ONLY
from stempelwerk.tests.test_sync_update import DOCTYPES, MAPPING


class OnlyReleasedCase(ReleaseCase):
	"""Every kind sends its released records only, and the invented records of the test are the only ones of the
	site that are in use."""

	def setUp(self):
		super().setUp()
		out_of_use()
		self.modes(RELEASED_ONLY)

	def unreleased(self, label: str) -> dict[str, str]:
		"""A customer, a project of it and an activity type that nobody released."""
		customer = site_data.customer(f"Invented {label} Customer Ltd")
		return {
			"Customer": customer,
			"Project": site_data.project(f"Invented {label} Project", customer),
			"Activity": site_data.activity_type(f"Invented {label} Consulting"),
		}

	def targets(self, kind: str) -> set[str]:
		"""The records of ERPNext the mappings of a kind name."""
		return set(frappe.get_all(MAPPING, filters={"kind": kind}, pluck="target"))

	def writes(self) -> list[tuple[str, str]]:
		return [(request.method, request.route) for request in self.kimai.requests if request.method != "GET"]


class SaveTest(OnlyReleasedCase):
	def test_saving_changing_and_renaming_a_record_nobody_released_notes_nothing_and_a_run_sends_nothing(
		self,
	):
		records = self.unreleased("Never Released")

		for kind, record in records.items():
			self.touch(DOCTYPES[kind], record)
		self.rename("Activity", records["Activity"], "Invented Never Released Renamed")
		result = run.run()

		self.assertEqual(self.notes(), [])
		self.assertEqual(self.outcomes(result), [])
		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.count(), {"Customer": 0, "Project": 0, "Activity": 0})
		self.assertEqual([self.targets(kind) for kind in records], [set(), set(), set()])


class RunTest(OnlyReleasedCase):
	def test_a_noted_record_whose_release_is_gone_when_the_run_comes_is_neither_created_nor_taken_over(self):
		records = self.unreleased("Released Too Briefly")
		# Kimai holds a record of the very name of the customer and of the activity type.
		self.kimai.add_customer("Invented Released Too Briefly Customer Ltd")
		self.kimai.add_activity("Invented Released Too Briefly Consulting")
		for kind, record in records.items():
			self.set(kind, record, **{FIELD: 1})
		self.assertEqual(len(self.notes()), 3)
		# The release is taken away past the save, as it stands when a run reads the record after its note.
		for kind, record in records.items():
			frappe.db.set_value(DOCTYPES[kind], record, FIELD, 0, update_modified=False)

		result = run.run()

		self.assertEqual({one[2:] for one in self.outcomes(result)}, {("skipped", "not_released")})
		self.assertEqual(self.notes(), [])
		self.assertEqual(self.writes(), [])
		self.assertEqual(self.count(), {"Customer": 1, "Project": 0, "Activity": 1})
		self.assertEqual([self.targets(kind) for kind in records], [set(), set(), set()])

	def test_the_customer_of_a_released_project_goes_along_and_no_other_unreleased_customer_does(self):
		records = self.unreleased("Along")
		lone = site_data.customer("Invented Lone Customer Ltd")
		self.set("Project", records["Project"], **{FIELD: 1})

		run.run()

		self.assertEqual(self.targets("Customer"), {records["Customer"]})
		self.assertEqual(self.targets("Project"), {records["Project"]})
		self.assertEqual(self.targets("Activity"), set())
		self.assertEqual(self.count(), {"Customer": 1, "Project": 1, "Activity": 0})
		self.assertNotIn(lone, self.targets("Customer"))

	def test_a_project_whose_release_was_taken_away_takes_no_unreleased_customer_along_when_it_moves(self):
		records = self.released("Moved Unreleased")
		self.set("Project", records["Project"], **{FIELD: 0})
		run.run()
		before = self.count()
		was_under = self.held("Project", records["Project"]).customer
		other = site_data.customer("Invented Moved Unreleased Next Customer Ltd")

		self.set("Project", records["Project"], customer=other)
		run.run()

		self.assertEqual(self.count(), before)
		self.assertNotIn(other, self.targets("Customer"))
		self.assertEqual(self.held("Project", records["Project"]).customer, was_under)

		# Released again, the project takes its customer along as any released project does.
		self.set("Project", records["Project"], **{FIELD: 1})
		run.run()

		self.assertIn(other, self.targets("Customer"))
		held = self.held("Project", records["Project"])
		self.assertEqual((held.customer, held.visible), (self.kimai_id("Customer", other), True))


class RefusedThenMappedTest(OnlyReleasedCase):
	def test_a_refused_customer_that_a_person_maps_by_hand_loses_its_note_and_its_project_is_sent(self):
		"""The customer nobody released went ahead of its released project and was refused for its name, which
		left a note on it. The person maps it by hand instead: nothing is left to send for the customer, so its
		note goes, and nothing waits any more once the project is in Kimai."""
		records = self.unreleased("Refused Then Mapped")
		customer, project = records["Customer"], records["Project"]
		frappe.db.set_value("Customer", customer, "customer_name", "X")
		self.set("Project", project, **{FIELD: 1})
		run.run()
		self.assertEqual(
			[(note["kind"], note["state"]) for note in self.notes()],
			[("Customer", "Refused"), ("Project", "Refused")],
		)
		kimai_id = self.kimai.add_customer("Invented Customer Kimai Holds Already Ltd")
		frappe.get_doc(
			{"doctype": MAPPING, "kind": "Customer", "kimai_id": kimai_id, "target": customer}
		).insert(ignore_permissions=True)
		self.kimai.requests.clear()

		result = run.run()

		self.assertEqual(
			[(one.kind, one.record, one.result, one.code) for one in result.outcomes],
			[("Customer", customer, "skipped", "not_released"), ("Project", project, "created", None)],
		)
		self.assertEqual(self.notes(), [])
		self.assertEqual(self.writes(), [("POST", "/api/projects")])
		# The customer of Kimai is the person's choice and keeps its name: the sync never sent this customer.
		self.assertEqual(self.kimai.customers[kimai_id].name, "Invented Customer Kimai Holds Already Ltd")
		self.assertEqual(self.kimai.projects[self.kimai_id("Project", project)].customer, kimai_id)


class ReconcileTest(OnlyReleasedCase):
	def test_the_reconciliation_maps_and_creates_the_released_records_and_no_other(self):
		kept_out = self.unreleased("Kept Out")
		self.kimai.add_customer("Invented Kept Out Customer Ltd")
		self.kimai.add_activity("Invented Kept Out Consulting")
		known = self.kimai.add_customer("Invented Let In Customer Ltd")
		let_in = self.unreleased("Let In")
		for kind, record in let_in.items():
			frappe.db.set_value(DOCTYPES[kind], record, FIELD, 1, update_modified=False)

		plan = reconcile.plan()
		result = reconcile.carry_out()

		listed = {row.record for one in plan.kinds for row in (*one.map, *one.create, *one.open)}
		self.assertEqual(listed & set(kept_out.values()), set())
		self.assertEqual((result.mapped, result.created, result.failed), (1, 2, 0))
		self.assertEqual([self.targets(kind) for kind in let_in], [{record} for record in let_in.values()])
		self.assertEqual(self.kimai_id("Customer", let_in["Customer"]), known)
		# The namesakes of the records kept out are still there, and nothing was added beside them.
		self.assertEqual(self.count(), {"Customer": 2, "Project": 1, "Activity": 2})
		self.assertEqual({method for method, _route in self.writes()}, {"POST"})
		self.assertEqual(len(self.writes()), 2)

	def test_the_reconciliation_takes_the_customer_of_a_released_project_along_and_no_other(self):
		records = self.unreleased("Reconciled Along")
		lone = site_data.customer("Invented Reconciled Lone Customer Ltd")
		frappe.db.set_value("Project", records["Project"], FIELD, 1, update_modified=False)

		result = reconcile.carry_out()

		self.assertEqual((result.created, result.failed), (2, 0))
		self.assertEqual(self.targets("Customer"), {records["Customer"]})
		self.assertEqual(self.targets("Project"), {records["Project"]})
		self.assertEqual(self.targets("Activity"), set())
		self.assertNotIn(lone, self.targets("Customer"))
		self.assertEqual(self.count(), {"Customer": 1, "Project": 1, "Activity": 0})
