"""An Activity Type created in ERPNext is afterwards a global activity of Kimai with the same name, and a Kimai
Mapping ties the two together.

An activity of Kimai is global when it belongs to no project; an Activity Type of ERPNext belongs to none either, so
the run (stempelwerk.sync.run) creates it without one. Before it creates an activity it looks among the global
activities of Kimai for one of the same name that no mapping names yet and takes that one over; an activity of the
same name that belongs to a project is another thing and is never taken. All data is invented."""

import frappe

from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import SYNC_PERMISSIONS
from stempelwerk.tests.test_sync_switch import ACTIVITY_TYPES, ALL, CUSTOMERS, NOTE, SyncSwitchCase

MAPPING = "Kimai Mapping"
LIST = ("GET", "/api/activities")
CREATE = ("POST", "/api/activities")


class SyncActivityCase(SyncSwitchCase):
	"""The activity types switched on, a token that may create and change activities, and no trace of an earlier
	run."""

	def setUp(self):
		super().setUp()
		self.kimai.permissions |= SYNC_PERMISSIONS
		frappe.db.delete(MAPPING, {"kind": ["in", ["Activity", "Customer"]]})
		self.switch(**{ACTIVITY_TYPES: ALL})

	def activity_type(self, name: str, **values) -> str:
		"""A new Activity Type of ERPNext, saved as a person saves it in the desk; the save notes it."""
		return (
			frappe.get_doc({"doctype": "Activity Type", "activity_type": name, **values})
			.insert(ignore_permissions=True)
			.name
		)

	def mappings(self, kind: str = "Activity") -> list[dict]:
		return frappe.get_all(
			MAPPING,
			filters={"kind": kind},
			fields=["name", "kind", "kimai_id", "kimai_name", "target_doctype", "target"],
			order_by="kimai_id asc",
		)

	def pairs(self) -> list[tuple[int, str]]:
		return [(mapping["kimai_id"], mapping["target"]) for mapping in self.mappings()]

	def sent(self) -> list[tuple[str, str]]:
		return [(request.method, request.route) for request in self.kimai.requests]


class SyncActivityCreatedTest(SyncActivityCase):
	def test_a_created_activity_type_is_a_global_activity_of_kimai_with_the_same_name_and_mapped(self):
		name = self.activity_type("Invented Synced Consulting")
		self.assertEqual([(note["kind"], note["record"]) for note in self.notes()], [("Activity", name)])
		self.assertEqual(self.kimai.requests, [])

		result = run.run(self.company)

		(activity,) = self.kimai.activities.values()
		self.assertEqual(
			(activity.name, activity.project, activity.visible), ("Invented Synced Consulting", None, True)
		)
		self.assertEqual(
			self.mappings(),
			[
				{
					"name": self.mapping_name("Activity", activity.id),
					"kind": "Activity",
					"kimai_id": activity.id,
					"kimai_name": "Invented Synced Consulting",
					"target_doctype": "Activity Type",
					"target": name,
				}
			],
		)
		self.assertEqual(self.notes(), [])
		self.assertEqual(self.sent(), [LIST, CREATE])
		self.assertEqual((result.created, result.adopted, result.failed, result.stopped), (1, 0, 0, None))

	def test_the_list_asks_for_the_global_activities_alone_the_hidden_ones_included(self):
		self.activity_type("Invented Activity Behind A List")

		run.run(self.company)

		params = self.kimai.requests[0].params
		self.assertEqual((params["globals"], params["visible"]), ("1", "3"))
		self.assertNotIn("project", params)

	def test_several_activity_types_are_created_in_one_run_with_one_read_of_the_list(self):
		names = [self.activity_type(f"Invented Activity Of Many {number}") for number in range(3)]

		result = run.run(self.company)

		self.assertEqual(sorted(activity.name for activity in self.kimai.activities.values()), sorted(names))
		self.assertEqual(sorted(target for _, target in self.pairs()), sorted(names))
		self.assertEqual((self.sent().count(LIST), self.sent().count(CREATE)), (1, 3))
		self.assertEqual(result.created, 3)
		self.assertEqual(self.notes(), [])

	def test_a_second_run_sends_nothing(self):
		self.activity_type("Invented Activity Synced Once")
		run.run(self.company)
		self.kimai.requests.clear()

		result = run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual((result.created, result.adopted, result.failed), (0, 0, 0))
		self.assertEqual(len(self.kimai.activities), 1)

	def test_customers_and_activity_types_go_in_one_run_each_with_its_own_list(self):
		self.switch(**{CUSTOMERS: ALL, ACTIVITY_TYPES: ALL})
		customer = site_data.customer("Invented Customer Beside An Activity Ltd")
		activity = self.activity_type("Invented Activity Beside A Customer")

		result = run.run(self.company)

		self.assertEqual(self.sent(), [("GET", "/api/customers"), ("POST", "/api/customers"), LIST, CREATE])
		self.assertEqual([mapping["target"] for mapping in self.mappings("Customer")], [customer])
		self.assertEqual([target for _, target in self.pairs()], [activity])
		self.assertEqual(result.created, 2)

	def test_no_request_of_a_run_deletes_anything(self):
		self.activity_type("Invented Never Deleted Activity")

		run.run(self.company)

		self.assertEqual({method for method, _ in self.sent()}, {"GET", "POST"})


class SyncActivityAdoptedTest(SyncActivityCase):
	def test_a_global_activity_of_kimai_with_the_same_name_is_taken_over_instead_of_created_twice(self):
		existing = self.kimai.add_activity("Invented Known Activity ", number="A-0007")
		self.kimai.add_activity("Invented Other Activity")
		name = self.activity_type("Invented Known Activity")

		result = run.run(self.company)

		self.assertEqual(len(self.kimai.activities), 2)
		self.assertEqual(self.pairs(), [(existing, name)])
		self.assertEqual(self.sent(), [LIST])
		self.assertEqual(self.kimai.activity(existing).number, "A-0007")
		self.assertEqual((result.created, result.adopted), (0, 1))
		self.assertEqual(self.notes(), [])

	def test_a_hidden_global_activity_of_kimai_is_found_and_taken_over_as_well(self):
		existing = self.kimai.add_activity("Invented Hidden Known Activity", visible=False)
		name = self.activity_type("Invented Hidden Known Activity")

		run.run(self.company)

		self.assertEqual(self.pairs(), [(existing, name)])
		self.assertEqual(len(self.kimai.activities), 1)

	def test_an_activity_of_a_project_with_the_same_name_is_never_taken_over(self):
		"""An activity of a project serves that project alone. Tying the Activity Type to it would send every
		entry of another project past its mapping."""
		project = self.kimai.add_project("Invented Project With An Activity")
		bound = self.kimai.add_activity("Invented Twice Named Activity", project=project)
		name = self.activity_type("Invented Twice Named Activity")

		result = run.run(self.company)

		self.assertEqual(len(self.kimai.activities), 2)
		created = max(self.kimai.activities)
		self.assertNotEqual(created, bound)
		self.assertIsNone(self.kimai.activity(created).project)
		self.assertEqual(self.pairs(), [(created, name)])
		self.assertEqual(self.kimai.activity(bound).project, project)
		self.assertEqual((result.created, result.adopted), (1, 0))

	def test_an_activity_of_a_project_is_not_taken_over_even_when_kimai_lists_it_among_the_global_ones(self):
		project = self.kimai.add_project("Invented Project Of A Listed Activity")
		bound = self.kimai.add_activity("Invented Listed Bound Activity", project=project)
		name = self.activity_type("Invented Listed Bound Activity")
		self.kimai.answer_next(
			200,
			[{"id": bound, "name": "Invented Listed Bound Activity", "visible": True, "project": project}],
		)

		run.run(self.company)

		created = max(self.kimai.activities)
		self.assertNotEqual(created, bound)
		self.assertEqual(self.pairs(), [(created, name)])

	def test_a_global_activity_that_a_mapping_names_already_is_not_taken_over(self):
		taken = self.kimai.add_activity("Invented Taken Activity")
		other = self.activity_type("Invented Owner Of The Taken Activity")
		frappe.db.delete(NOTE)
		frappe.get_doc(
			{
				"doctype": MAPPING,
				"company": self.company,
				"kind": "Activity",
				"kimai_id": taken,
				"target": other,
			}
		).insert(ignore_permissions=True)
		name = self.activity_type("Invented Taken Activity")

		run.run(self.company)

		self.assertEqual(len(self.kimai.activities), 2)
		self.assertEqual(self.pairs(), [(taken, other), (max(self.kimai.activities), name)])

	def test_several_free_global_activities_of_the_same_name_are_left_alone_and_none_is_created(self):
		self.kimai.add_activity("Invented Ambiguous Activity")
		self.kimai.add_activity("Invented Ambiguous Activity")
		name = self.activity_type("Invented Ambiguous Activity")

		result = run.run(self.company)

		self.assertEqual(len(self.kimai.activities), 2)
		self.assertEqual(self.mappings(), [])
		self.assertEqual([note["record"] for note in self.notes()], [name])
		self.assertEqual(self.sent(), [LIST])
		self.assertEqual([outcome.code for outcome in result.outcomes], ["ambiguous_name"])


class SyncActivityLeftTest(SyncActivityCase):
	def test_a_kind_switched_off_since_the_note_sends_nothing_and_keeps_the_note(self):
		name = self.activity_type("Invented Activity Switched Off Later")
		self.switch()

		result = run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual([note["record"] for note in self.notes()], [name])
		self.assertEqual((result.created, result.failed), (0, 0))

	def test_a_disabled_activity_type_is_not_created_in_kimai(self):
		self.activity_type("Invented Disabled Activity", disabled=1)

		result = run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(self.kimai.activities, {})
		self.assertEqual(self.notes(), [])
		self.assertEqual(result.created, 0)

	def test_a_name_kimai_would_refuse_is_not_sent_and_stays_noted(self):
		name = self.activity_type("X")

		result = run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual([note["record"] for note in self.notes()], [name])
		self.assertEqual([outcome.code for outcome in result.outcomes], ["name_too_short"])

	def test_a_missing_permission_leaves_the_note_and_the_run_goes_on_to_the_next(self):
		names = [self.activity_type(f"Invented Activity Without Permission {number}") for number in range(2)]
		self.kimai.revoke("create_activity")

		result = run.run(self.company)

		self.assertEqual(self.sent().count(CREATE), 2)
		self.assertEqual(self.kimai.activities, {})
		self.assertEqual(sorted(note["record"] for note in self.notes()), sorted(names))
		self.assertEqual((result.failed, result.stopped), (2, None))
		self.assertEqual({outcome.code for outcome in result.outcomes}, {"permission_missing"})
