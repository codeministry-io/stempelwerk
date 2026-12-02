"""An entry without a complete mapping is kept as a draft Timesheet in the state Unmapped, with what is known and the
missing part named, and becomes Mapped on the next run once the mapping is added.

This is also the bench evidence for the open point of the spec: ERPNext saves a draft Timesheet without an activity
type and without a project (erpnext/projects/doctype/timesheet/timesheet.py:183-196 at v16.61.0 checks the
activity type only on submit, and timesheet_detail.json marks neither field as required).

With the export mark on, as the app ships, such an entry is imported and marked like any other: it leaves Kimai's
open set, no later fetch reads it again, and its Timesheet keeps the reason until a mapping resolves it. The page
lists it with that reason and with the Kimai value to map."""

from datetime import datetime
from typing import ClassVar

from stempelwerk import api
from stempelwerk.kimai.fetch_result import Outcome
from stempelwerk.mapping.rules import PROJECT_OF_OTHER_CUSTOMER
from stempelwerk.tests import site_data
from stempelwerk.tests.fetch_case import FetchCase
from stempelwerk.tests.mark_case import MarkCase
from stempelwerk.timesheet_fields import MISSING_PART, REFERENCES, STATE, State, load_references


class FetchUnmappedTest(FetchCase):
	# The entries stay in Kimai's open set after their import, so that a later fetch reads them again.
	marks_after_import = False

	def kimai_id_of(self, kind: str) -> int:
		return {
			"Customer": self.kimai_customer,
			"Project": self.kimai_project,
			"Activity": self.kimai_activity,
			"User": self.kimai_user,
		}[kind]

	def test_each_missing_kind_keeps_a_draft_that_names_it(self):
		for kind in ("Customer", "Project", "Activity", "User"):
			with self.subTest(kind=kind):
				self.unmap(kind, self.kimai_id_of(kind))
				entry_id = self.entry()

				result = self.run_fetch()

				doc = self.timesheet(entry_id)
				row = doc.time_logs[0]
				self.assertEqual(doc.docstatus, 0)
				self.assertEqual(doc.get(STATE), State.UNMAPPED)
				self.assertEqual(doc.get(MISSING_PART), kind)
				self.assertEqual(doc.customer or None, None if kind == "Customer" else self.customer)
				self.assertEqual(row.project or None, None if kind == "Project" else self.project)
				self.assertEqual(
					row.activity_type or None, None if kind == "Activity" else self.activity_type
				)
				self.assertEqual(doc.employee or None, None if kind == "User" else self.employee)
				self.assertAlmostEqual(row.hours, 1.0, places=6)
				# The page names the unmapped Kimai value from the references, without asking Kimai again.
				self.assertEqual(load_references(doc.get(REFERENCES)).of(kind).id, self.kimai_id_of(kind))
				self.assertEqual(result.counters.unmapped, 1)
				self.assertEqual(result.outcome, Outcome.SUCCESS)

				self.map(kind, self.kimai_id_of(kind), getattr(self, self.target_attribute(kind)))
				self.kimai.entries.clear()
				self.run_fetch()

	@staticmethod
	def target_attribute(kind: str) -> str:
		return {
			"Customer": "customer",
			"Project": "project",
			"Activity": "activity_type",
			"User": "employee",
		}[kind]

	def test_every_kind_missing_is_named_in_the_fixed_order(self):
		for kind in ("User", "Activity", "Project", "Customer"):
			self.unmap(kind, self.kimai_id_of(kind))
		entry_id = self.entry()

		self.run_fetch()

		doc = self.timesheet(entry_id)
		self.assertEqual(doc.get(MISSING_PART), "Customer,Project,Activity,User")
		self.assertFalse(doc.time_logs[0].activity_type)
		self.assertFalse(doc.time_logs[0].project)

	def test_an_unmapped_user_is_no_gap_when_employees_are_not_required(self):
		self.settings(require_employee_mapping=0)
		self.unmap("User", self.kimai_user)
		entry_id = self.entry()

		result = self.run_fetch()

		doc = self.timesheet(entry_id)
		self.assertEqual(doc.get(STATE), State.MAPPED)
		self.assertFalse(doc.employee)
		self.assertEqual(result.counters.unmapped, 0)

	def test_the_entry_is_mapped_after_the_mapping_was_added_and_the_next_run_keeps_it_so(self):
		self.unmap("Activity", self.kimai_activity)
		entry_id = self.entry()
		self.run_fetch()
		self.assertEqual(self.timesheet(entry_id).get(STATE), State.UNMAPPED)
		# Saving the row resolves the waiting draft at once (stempelwerk.mapping.site.apply_mapping), so the next run
		# finds it as it would write it.
		self.map("Activity", self.kimai_activity, self.activity_type)

		result = self.run_fetch()

		doc = self.timesheet(entry_id)
		self.assertEqual(doc.get(STATE), State.MAPPED)
		self.assertFalse(doc.get(MISSING_PART))
		self.assertEqual(doc.time_logs[0].activity_type, self.activity_type)
		self.assertEqual((result.counters.unchanged, result.counters.unmapped), (1, 0))

	def test_a_project_of_another_customer_is_not_mapped(self):
		other_customer = site_data.customer(name="Fetch Test Other Customer")
		foreign_project = site_data.project(name="Fetch Test Foreign Project", customer=other_customer)
		self.map("Project", self.kimai_project, foreign_project)
		entry_id = self.entry()

		result = self.run_fetch()

		doc = self.timesheet(entry_id)
		self.assertEqual(doc.get(STATE), State.UNMAPPED)
		self.assertEqual(doc.get(MISSING_PART), PROJECT_OF_OTHER_CUSTOMER)
		self.assertEqual(result.counters.unmapped, 1)


class FetchUnmappedKeptTest(MarkCase):
	"""The export mark is on, as shipped. Every begin is at noon at +01:00, so the day is the same in every time
	zone a test site may have."""

	PERIOD = "2026-11"
	# The key of each kind in an entry of the page, the Kimai name the fake answers for it, and its fixtures.
	PARTS: ClassVar[dict[str, tuple[str, str, str, str]]] = {
		"Customer": ("customer", "Invented Customer Ltd", "kimai_customer", "customer"),
		"Project": ("project", "Invented Website", "kimai_project", "project"),
		"Activity": ("activity", "Invented Consulting", "kimai_activity", "activity_type"),
		"User": ("user", "Ada Example", "kimai_user", "employee"),
	}

	def unmapped_entry(self, kind: str = "Project", day: int = 10) -> int:
		self.unmap(kind, getattr(self, self.PARTS[kind][2]))
		return self.entry(begin=datetime(2026, 11, day, 12, 0), minutes=45)

	def listed(self, **arguments) -> list[dict]:
		return api.entries(period=self.PERIOD, **arguments)["entries"]

	def test_an_unmapped_entry_is_imported_and_marked_like_a_mapped_one(self):
		entry_id = self.unmapped_entry()

		result = self.run_fetch()

		doc = self.timesheet(entry_id)
		self.assertIsNone(result.error_code)
		self.assertEqual(result.outcome, Outcome.SUCCESS)
		self.assertEqual(
			(result.counters.created, result.counters.unmapped, result.counters.marked), (1, 1, 1)
		)
		self.assertEqual(doc.docstatus, 0)
		self.assertEqual((doc.get(STATE), doc.get(MISSING_PART)), (State.UNMAPPED, "Project"))
		self.assertTrue(self.exported(entry_id))
		self.assertIsNotNone(self.exported_at(entry_id))
		self.assertEqual(self.pending(entry_id), 0)

	def test_it_keeps_its_reason_over_the_fetches_that_no_longer_read_it(self):
		entry_id = self.unmapped_entry()
		self.run_fetch()
		name = self.name_of(entry_id)

		for _ in range(2):
			result = self.run_fetch()

			self.assertIsNone(result.error_code)
			self.assertEqual((result.counters.read, result.counters.removed), (0, 0))
			doc = self.timesheet(entry_id)
			self.assertEqual(doc.name, name)
			self.assertEqual((doc.get(STATE), doc.get(MISSING_PART)), (State.UNMAPPED, "Project"))
			self.assertEqual(load_references(doc.get(REFERENCES)).of("Project").id, self.kimai_project)
			self.assertEqual([entry["missing"] for entry in self.listed(state="unmapped")], [["Project"]])

	def unknown(self, kind: str) -> tuple[int, str, dict]:
		"""A Kimai thing of a kind that no mapping row names and no other entry uses: its id, its name and what an
		entry needs to carry it."""
		match kind:
			case "Customer":
				customer = self.kimai.add_customer("Invented Unknown Ltd")
				project = self.kimai.add_project("Invented Side Project", customer=customer)
				self.map("Project", project, self.project)
				return customer, "Invented Unknown Ltd", {"project": project}
			case "Project":
				project = self.kimai.add_project("Invented Unknown Project", customer=self.kimai_customer)
				return project, "Invented Unknown Project", {"project": project}
			case "Activity":
				activity = self.kimai.add_activity("Invented Unknown Activity")
				return activity, "Invented Unknown Activity", {"activity": activity}
			case _:
				user = self.kimai.add_user("grace.example", alias="Grace Example")
				return user, "Grace Example", {"user": user}

	def test_the_page_lists_it_with_the_missing_kind_and_the_kimai_value_to_map(self):
		for day, (kind, (key, _name, _attribute, target)) in enumerate(self.PARTS.items(), 10):
			with self.subTest(kind=kind):
				kimai_id, kimai_name, carried = self.unknown(kind)
				entry_id = self.entry(begin=datetime(2026, 11, day, 12, 0), minutes=45, **carried)
				self.run_fetch()

				(entry,) = self.listed(state="unmapped")
				overview = api.overview(period=self.PERIOD)

				self.assertEqual(entry["kimai_id"], entry_id)
				self.assertEqual(entry["timesheet"], self.name_of(entry_id))
				self.assertEqual((entry["state"], entry["missing"]), ("unmapped", [kind]))
				self.assertEqual(
					entry[key], {"value": None, "label": None, "kimai": {"id": kimai_id, "name": kimai_name}}
				)
				# Every other part is named with its target.
				for other in self.PARTS.values():
					if other[0] != key:
						self.assertEqual(entry[other[0]]["value"], getattr(self, other[3]))
				self.assertEqual(entry["hours"], 0.75)
				self.assertEqual(entry["mark"], "set")
				self.assertEqual(overview["totals"]["unmapped"], {"entries": 1, "hours": 0.75})
				self.assertEqual(overview["missing"], {name: int(name == kind) for name in self.PARTS})
				self.assertIn(entry_id, [listed["kimai_id"] for listed in self.listed()])

				# The mapping resolves the waiting draft, and the entry leaves the unmapped ones of the page.
				self.map(kind, kimai_id, getattr(self, target))
				self.assertEqual(self.listed(state="unmapped"), [])
				self.assertEqual(api.overview(period=self.PERIOD)["totals"]["unmapped"]["entries"], 0)
				self.assertEqual(self.timesheet(entry_id).get(STATE), State.MAPPED)

	def test_every_missing_kind_is_listed_in_the_fixed_order(self):
		for kind in ("User", "Activity", "Project", "Customer"):
			self.unmap(kind, getattr(self, self.PARTS[kind][2]))
		entry_id = self.entry(begin=datetime(2026, 11, 10, 12, 0))
		self.run_fetch()

		(entry,) = self.listed(state="unmapped")

		self.assertEqual(entry["kimai_id"], entry_id)
		self.assertEqual(entry["missing"], list(self.PARTS))
		for key, kimai_name, kimai_attribute, _target in self.PARTS.values():
			self.assertEqual(
				entry[key],
				{
					"value": None,
					"label": None,
					"kimai": {"id": getattr(self, kimai_attribute), "name": kimai_name},
				},
			)
		self.assertEqual(api.overview(period=self.PERIOD)["missing"], dict.fromkeys(self.PARTS, 1))
