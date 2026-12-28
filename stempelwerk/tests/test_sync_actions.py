"""Creating, changing and hiding in Kimai are switched on and off one by one in a Kimai Connection, and an
action that is switched off sends no call of its kind to Kimai.

The three actions, as the fake Kimai sees them: a create is a POST; taking over a record Kimai holds already sends
nothing and is no create. An update is a PATCH that names the name of a record, and for a project its customer. A
hide is a PATCH that names `visible`, whether it hides the record or shows it again. A change that would carry both
sends only the part whose action is on. What an action that is off keeps from Kimai stays noted and is reported
once, until the switch or the record changes. All data is invented."""

import json
from unittest.mock import patch

import frappe

from stempelwerk import settings_rules
from stempelwerk.kimai import site
from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.test_sync_delete import DeletedCase
from stempelwerk.tests.test_sync_switch import ALL, CONNECTION, SWITCHES
from stempelwerk.tests.test_sync_update import DOCTYPES

CREATE, UPDATE, HIDE = "sync_create", "sync_update", "sync_hide"
ACTIONS = (CREATE, UPDATE, HIDE)


class ActionsCase(DeletedCase):
	def actions(self, **switches) -> None:
		"""Every kind on and every action on unless named, saved as the form saves them."""
		self.switch(**{**dict.fromkeys(SWITCHES.values(), ALL), **dict.fromkeys(ACTIONS, 1), **switches})

	def bodies(self) -> list[dict]:
		"""The bodies of the requests that change something, collected from now on."""
		answer = self.kimai.transport()
		seen: list[dict] = []

		def transport(request):
			if request.body is not None:
				seen.append(json.loads(request.body))
			return answer(request)

		hook = patch.object(site, "transport", transport)
		hook.start()
		self.addCleanup(hook.stop)
		return seen

	def posts(self) -> int:
		return sum(1 for request in self.kimai.requests if request.method == "POST")

	def changes(self) -> int:
		return sum(1 for request in self.kimai.requests if request.method == "PATCH")


class ActionSwitchesTest(ActionsCase):
	def test_the_section_holds_a_switch_per_action_and_each_ships_switched_on(self):
		meta = frappe.get_meta(CONNECTION)
		names = [field.fieldname for field in meta.fields]
		section = names.index("section_master_data_sync")

		found = [
			(field.fieldname, field.fieldtype, field.label, field.default)
			for field in meta.fields
			if field.fieldname in ACTIONS
		]
		self.assertEqual(
			found,
			[
				(CREATE, "Check", "Create in Kimai", "1"),
				(UPDATE, "Check", "Change in Kimai", "1"),
				(HIDE, "Check", "Hide and show in Kimai", "1"),
			],
		)
		# One switch under the mode of each of the three columns, which reads as a second row of the section.
		self.assertNotIn(
			"Section Break", [field.fieldtype for field in meta.fields[section + 1 : names.index(HIDE)]]
		)
		self.assertEqual(
			[names[names.index(action) - 1] for action in ACTIONS],
			["sync_customers", "sync_projects", "sync_activity_types"],
		)
		self.assertEqual(settings_rules.SYNC_ACTIONS, ACTIONS)

	def test_an_action_nobody_ever_saved_is_on_and_a_saved_one_is_read_as_it_was_saved(self):
		other = site_data.second_company()
		self.assertEqual([site.sync_action(other, action) for action in ACTIONS], [True] * 3)
		# A Kimai of its own: one that is shared asks for a token.
		site_data.connection(other, kimai_url="https://kimai-other.example.com")
		self.assertEqual([site.sync_action(other, action) for action in ACTIONS], [True] * 3)

		self.actions(**dict.fromkeys(ACTIONS, 0))
		self.assertEqual([site.sync_action(self.company, action) for action in ACTIONS], [False] * 3)

	def test_only_an_action_can_be_asked(self):
		with self.assertRaises(ValueError):
			site.sync_action(self.company, "sync_customers")


class CreateOffTest(ActionsCase):
	def test_with_create_off_no_record_is_created_and_each_is_reported_once_until_it_is_on(self):
		self.actions(**{CREATE: 0})
		customer = site_data.customer("Invented Uncreated Customer Ltd")
		records = {
			"Customer": customer,
			"Project": site_data.project("Invented Uncreated Project", customer),
			"Activity": site_data.activity_type("Invented Uncreated Consulting"),
		}

		first = run.run(self.company)
		second = run.run(self.company)

		self.assertEqual(self.posts(), 0)
		self.assertEqual(self.count(), {"Customer": 0, "Project": 0, "Activity": 0})
		self.assertEqual(
			self.outcomes(first),
			[
				("Customer", customer, "failed", "create_switched_off"),
				("Project", records["Project"], "failed", "customer_not_synced"),
				("Activity", records["Activity"], "failed", "create_switched_off"),
			],
		)
		self.assertIn("Create in Kimai", first.outcomes[0].text)
		self.assertEqual({one[2:] for one in self.outcomes(second)}, {("skipped", "refused_unchanged")})
		self.assertEqual([note["state"] for note in self.notes()], ["Refused"] * 3)

		self.actions()
		third = run.run(self.company)

		self.assertEqual([one[2] for one in self.outcomes(third)], ["created"] * 3)
		self.assertEqual(self.notes(), [])

	def test_taking_over_a_record_kimai_holds_is_no_create_and_goes_on_with_create_off(self):
		self.actions(**{CREATE: 0})
		kimai_id = self.kimai.add_activity("Invented Known Before Consulting")
		activity = site_data.activity_type("Invented Known Before Consulting")

		result = run.run(self.company)

		self.assertEqual(self.outcomes(result), [("Activity", activity, "adopted", None)])
		self.assertEqual(self.kimai_id("Activity", activity), kimai_id)
		self.assertEqual(self.posts(), 0)

	def test_with_create_off_a_mapped_record_is_still_changed_and_hidden(self):
		records = self.synced("Create Off Changed")
		self.actions(**{CREATE: 0})

		self.set("Customer", records["Customer"], customer_name="Invented Create Off Renamed Ltd", disabled=1)
		result = run.run(self.company)

		held = self.held("Customer", records["Customer"])
		self.assertEqual((held.name, held.visible), ("Invented Create Off Renamed Ltd", False))
		self.assertEqual(self.outcomes(result), [("Customer", records["Customer"], "hidden", None)])


class UpdateOffTest(ActionsCase):
	def test_with_update_off_a_changed_name_sends_nothing_and_is_reported_once_until_it_is_on(self):
		records = self.synced("Update Off")
		self.actions(**{UPDATE: 0})

		self.set("Customer", records["Customer"], customer_name="Invented Update Off Renamed Ltd")
		self.set("Project", records["Project"], project_name="Invented Update Off Renamed Project")
		activity = self.rename("Activity", records["Activity"], "Invented Update Off Renamed Consulting")
		first = run.run(self.company)
		second = run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual({one[2:] for one in self.outcomes(first)}, {("failed", "update_switched_off")})
		self.assertEqual(len(first.outcomes), 3)
		self.assertIn("Change in Kimai", first.outcomes[0].text)
		self.assertEqual({one[2:] for one in self.outcomes(second)}, {("skipped", "refused_unchanged")})
		self.assertEqual(self.held("Customer", records["Customer"]).name, "Invented Update Off Customer Ltd")

		self.actions()
		third = run.run(self.company)

		self.assertEqual([one[2] for one in self.outcomes(third)], ["updated"] * 3)
		self.assertEqual(self.held("Activity", activity).name, "Invented Update Off Renamed Consulting")
		self.assertEqual(self.notes(), [])

	def test_with_update_off_a_move_of_a_project_to_another_customer_is_not_sent(self):
		records = self.synced("Update Off Moved")
		other = site_data.customer("Invented Update Off Next Customer Ltd")
		run.run(self.company)
		before = self.held("Project", records["Project"]).customer
		self.actions(**{UPDATE: 0})
		self.kimai.requests.clear()

		self.set("Project", records["Project"], customer=other)
		result = run.run(self.company)

		self.assertEqual(
			self.outcomes(result), [("Project", records["Project"], "failed", "update_switched_off")]
		)
		self.assertEqual(self.changes(), 0)
		self.assertEqual(self.held("Project", records["Project"]).customer, before)

	def test_with_update_off_a_change_of_name_and_visibility_sends_the_visibility_alone(self):
		records = self.synced("Update Off Both")
		self.actions(**{UPDATE: 0})
		bodies = self.bodies()

		self.set(
			"Customer", records["Customer"], customer_name="Invented Update Off Both Renamed", disabled=1
		)
		first = run.run(self.company)
		second = run.run(self.company)

		self.assertEqual(bodies, [{"visible": False}])
		held = self.held("Customer", records["Customer"])
		self.assertEqual((held.name, held.visible), ("Invented Update Off Both Customer Ltd", False))
		self.assertEqual(
			self.outcomes(first),
			[
				("Customer", records["Customer"], "hidden", None),
				("Customer", records["Customer"], "failed", "update_switched_off"),
			],
		)
		self.assertEqual(
			self.outcomes(second), [("Customer", records["Customer"], "skipped", "refused_unchanged")]
		)
		self.assertEqual([note["state"] for note in self.notes()], ["Refused"])

		self.actions()
		third = run.run(self.company)

		self.assertEqual(bodies[1:], [{"name": "Invented Update Off Both Renamed"}])
		self.assertEqual(self.outcomes(third), [("Customer", records["Customer"], "updated", None)])
		self.assertEqual(self.notes(), [])


class HideOffTest(ActionsCase):
	def test_with_hide_off_no_record_is_hidden_or_shown_and_each_is_reported_once_until_it_is_on(self):
		records = self.synced("Hide Off")
		self.set("Activity", records["Activity"], disabled=1)
		run.run(self.company)
		self.actions(**{HIDE: 0})
		self.kimai.requests.clear()

		self.set("Customer", records["Customer"], disabled=1)
		self.set("Project", records["Project"], status="Completed")
		self.set("Activity", records["Activity"], disabled=0)
		first = run.run(self.company)
		second = run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual({one[2:] for one in self.outcomes(first)}, {("failed", "hide_switched_off")})
		self.assertEqual(len(first.outcomes), 3)
		self.assertIn("Hide and show in Kimai", first.outcomes[0].text)
		self.assertEqual({one[2:] for one in self.outcomes(second)}, {("skipped", "refused_unchanged")})
		self.assertEqual(
			[self.held(kind, record).visible for kind, record in records.items()], [True, True, False]
		)

		self.actions()
		third = run.run(self.company)

		self.assertEqual([one[2] for one in self.outcomes(third)], ["hidden", "hidden", "updated"])
		self.assertEqual(
			[self.held(kind, record).visible for kind, record in records.items()], [False, False, True]
		)

	def test_with_hide_off_a_change_of_name_and_visibility_sends_the_name_alone(self):
		records = self.synced("Hide Off Both")
		customer_id = self.kimai_id("Customer", records["Customer"])
		self.actions(**{HIDE: 0})
		bodies = self.bodies()

		self.set("Customer", records["Customer"], customer_name="Invented Hide Off Both Renamed", disabled=1)
		self.set(
			"Project", records["Project"], project_name="Invented Hide Off Both Project Two", is_active="No"
		)
		first = run.run(self.company)

		self.assertEqual(
			bodies,
			[
				{"name": "Invented Hide Off Both Renamed"},
				{"name": "Invented Hide Off Both Project Two", "customer": customer_id},
			],
		)
		for kind in ("Customer", "Project"):
			self.assertTrue(self.held(kind, records[kind]).visible)
		self.assertEqual(
			[one[2:] for one in self.outcomes(first)],
			[("updated", None), ("failed", "hide_switched_off")] * 2,
		)
		self.assertEqual(self.outcomes(run.run(self.company))[0][2:], ("skipped", "refused_unchanged"))

	def test_with_hide_off_a_deleted_record_is_not_hidden_and_its_note_waits(self):
		records = self.synced("Hide Off Deleted")
		kimai_id = self.kimai_id("Activity", records["Activity"])
		self.actions(**{HIDE: 0})

		self.delete("Activity", records["Activity"])
		first = run.run(self.company)
		second = run.run(self.company)

		self.assertEqual(self.kimai.requests, [])
		self.assertEqual(
			self.outcomes(first), [("Activity", records["Activity"], "failed", "hide_switched_off")]
		)
		self.assertEqual(
			self.outcomes(second), [("Activity", records["Activity"], "skipped", "refused_unchanged")]
		)
		self.assertEqual(len(self.hide_notes()), 1)

		self.actions()
		third = run.run(self.company)

		self.assertEqual(self.outcomes(third), [("Activity", records["Activity"], "hidden", None)])
		self.assertFalse(self.kimai.activities[kimai_id].visible)


class EveryActionOffTest(ActionsCase):
	def test_with_every_action_off_kimai_gets_nothing_but_the_lists_it_is_asked_for(self):
		records = self.synced("All Off")
		self.actions(**dict.fromkeys(ACTIONS, 0))

		self.set("Customer", records["Customer"], customer_name="Invented All Off Renamed Ltd", disabled=1)
		self.delete("Activity", records["Activity"])
		new = site_data.activity_type("Invented All Off New Consulting")
		result = run.run(self.company)

		self.assertEqual({request.method for request in self.kimai.requests}, {"GET"})
		self.assertEqual(
			sorted(one[2:] for one in self.outcomes(result)),
			[
				("failed", "create_switched_off"),
				("failed", "hide_switched_off"),
				("failed", "update_switched_off"),
			],
		)
		self.assertTrue(frappe.db.exists(DOCTYPES["Activity"], new))
