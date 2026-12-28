"""What the migration of a site of 0.3.0 releases (stempelwerk.patches.v0_4.releases): every record the sync brought to
Kimai or still had to bring, none besides, and the first run of the sync hides nothing. All data is invented."""

from unittest.mock import patch

import frappe

from stempelwerk.keys import release_key
from stempelwerk.patches.v0_4 import connections, releases
from stempelwerk.sync import hooks, rules, run
from stempelwerk.tests import site_data
from stempelwerk.tests.migration_case import CONNECTION, MAPPING, NOTE, RELEASE, MigrationCase


class MigrationReleasesTest(MigrationCase):
	def modes(self, customers="Off", projects="Off", activity_types="Off", **values):
		self.settings(
			sync_customers=customers,
			sync_projects=projects,
			sync_activity_types=activity_types,
			sync_update=1,
			**values,
		)

	def customer(self, name: str, **values) -> str:
		return self.changed("Customer", site_data.customer(name=f"Release Migration {name}"), values)

	def project(self, name: str, customer: str | None = None, company: str | None = None, **values) -> str:
		made = site_data.project(
			name=f"Release Migration {name}", customer=customer, company=company or self.company
		)
		return self.changed("Project", made, values)

	def activity_type(self, name: str, **values) -> str:
		return self.changed(
			"Activity Type", site_data.activity_type(name=f"Release Migration {name}"), values
		)

	def changed(self, doctype: str, name: str, values: dict) -> str:
		tick = values.pop("tick", 0)
		self.tick(doctype, name, tick)
		if values:
			frappe.db.set_value(doctype, name, values, update_modified=False)
		return name

	def sent(self, kind: str, target: str, *, visible: bool = True, customer: int | None = None) -> int:
		"""A record of ERPNext as the sync of 0.3.0 left it in Kimai, with the mapping that says so."""
		doctype = rules.doctype_of(kind)
		name = frappe.db.get_value(doctype, target, run.NAME_FIELDS[doctype])
		if kind == "Project":
			kimai_id = self.kimai.add_project(name, customer=customer, visible=visible)
		else:
			add = {"Customer": self.kimai.add_customer, "Activity": self.kimai.add_activity}[kind]
			kimai_id = add(name, visible=visible)
		payload = rules.payload(kind, name, visible=visible, customer=customer)
		row = self.mapping(kind, kimai_id, target, hidden=not visible)
		frappe.db.set_value(
			MAPPING, row, "sent_fingerprint", rules.fingerprint(payload), update_modified=False
		)
		return kimai_id

	def first_runs(self):
		"""What the scheduler does after the migration, twice, and what Kimai showed before and shows after."""
		shown = self.shown()
		for _ in range(2):
			run.note_drift(self.company)
			run.run(self.company)
		self.assertLessEqual(shown, self.shown())
		return shown

	def shown(self) -> set[tuple[str, int]]:
		return {
			(kind, record.id)
			for kind in ("customers", "projects", "activities")
			for record in getattr(self.kimai, kind).values()
			if record.visible
		}

	def writes(self) -> list:
		return [request for request in self.kimai.requests if request.method != "GET"]

	def test_all_becomes_a_release_of_what_is_mapped_or_noted(self):
		self.modes("All", "All", "All")
		mapped, by_hand, noted, unknown = (
			self.customer(name) for name in ("Mapped", "By Hand", "Noted", "Unknown")
		)
		kimai_customer = self.sent("Customer", mapped)
		self.mapping("Customer", 900, by_hand)
		self.note("Customer", noted)
		self.note("Customer", "Invented Customer That Is Gone")
		project = self.project("Project", mapped)
		self.sent("Project", project, customer=kimai_customer)
		activity_type = self.activity_type("Consulting")
		self.sent("Activity", activity_type)
		self.migrate()
		self.assertEqual(
			self.released(),
			{
				("Customer", mapped),
				("Customer", by_hand),
				("Customer", noted),
				("Project", project),
				("Activity Type", activity_type),
			},
		)
		self.assertNotIn(("Customer", unknown), self.released())
		doc = self.connection()
		self.assertEqual([doc.sync_customers, doc.sync_projects, doc.sync_activity_types], [1, 1, 1])
		for row in frappe.get_all(RELEASE, fields=["*"]):
			key = release_key("Kimai", self.company, row.reference_doctype, row.reference_name)
			self.assertEqual((row.provider, row.release_key), ("Kimai", key))
		self.first_runs()
		# The noted customer is created; nothing else had anything to tell.
		self.assertEqual([request.method for request in self.writes()], ["POST"])

	def test_released_only_becomes_a_release_of_what_is_ticked(self):
		self.modes("Released only", "Released only", "Released only")
		ticked, waiting = self.customer("Ticked", tick=1), self.customer("Waiting", tick=1)
		unticked, by_hand = self.customer("Unticked"), self.customer("By Hand Unticked")
		self.sent("Customer", ticked)
		self.note("Customer", waiting)
		self.note("Customer", unticked)
		self.mapping("Customer", 900, by_hand)
		project = self.project("Ticked Project", ticked, tick=1)
		activity_type = self.activity_type("Ticked Type", tick=1)
		self.migrate()
		self.assertEqual(
			self.released(),
			{
				("Customer", ticked),
				("Customer", waiting),
				("Project", project),
				("Activity Type", activity_type),
			},
		)
		self.first_runs()

	def test_the_customer_taken_along_by_a_released_project_is_released(self):
		self.modes("Released only", "Released only")
		along, new = self.customer("Along"), self.customer("Not Sent Yet")
		kimai_customer = self.sent("Customer", along)
		project, waiting = (
			self.project("Along Project", along, tick=1),
			self.project("Waiting Project", new, tick=1),
		)
		self.sent("Project", project, customer=kimai_customer)
		self.note("Project", waiting)
		self.migrate()
		# A customer Kimai does not hold yet is not released by the way: its project waits for a person.
		self.assertEqual(self.released(), {("Customer", along), ("Project", project), ("Project", waiting)})
		self.first_runs()
		self.assertEqual(self.writes(), [])

	def test_a_release_that_was_taken_back_is_not_given_again(self):
		self.modes("Released only", "Released only", "Released only")
		hidden, shown = self.customer("Hidden"), self.activity_type("Still Shown")
		self.sent("Customer", hidden, visible=False)
		kimai_id = self.sent("Activity", shown)
		self.note("Activity", shown)
		self.migrate()
		self.assertEqual(self.released(), set())
		self.first_runs()
		self.assertEqual(self.writes(), [])
		# Kimai keeps showing it, and the app leaves it alone from now on, as one that was mapped by hand.
		self.assertFalse(hooks.synced(self.company, "Activity", shown))
		self.assertTrue(self.kimai.activity(kimai_id).visible)
		self.assertIn("records Kimai still shows without a release: 1", self.reports()[0])
		self.assertNotIn(shown, self.reports()[0])

	def test_a_kind_that_is_off_keeps_what_was_sent_and_stays_off(self):
		self.modes()
		sent, hidden = self.customer("Sent"), self.customer("Sent And Hidden")
		self.customer("Ticked But Off", tick=1)
		self.sent("Customer", sent)
		self.sent("Customer", hidden, visible=False)
		self.migrate()
		self.assertEqual(self.released(), {("Customer", sent)})
		self.assertEqual(self.connection().sync_customers, 0)
		self.first_runs()
		# Switched on later, it still hides nothing.
		frappe.db.set_value(CONNECTION, self.company, "sync_customers", 1)
		self.first_runs()
		self.assertEqual(self.writes(), [])

	def test_a_project_of_another_company_is_counted_and_left_alone_in_the_mode_all(self):
		self.check_project_of_another_company("All")

	def test_a_project_of_another_company_is_counted_and_left_alone_in_the_mode_released_only(self):
		self.check_project_of_another_company("Released only")

	def test_a_project_of_another_company_is_counted_and_left_alone_in_the_mode_off(self):
		self.check_project_of_another_company("Off")

	def check_project_of_another_company(self, mode: str):
		self.modes(mode, mode)
		customer = self.customer("Shared", tick=1)
		kimai_customer = self.sent("Customer", customer)
		own = self.project("Own", customer, tick=1)
		foreign = self.project("Foreign", customer, self.other_company, tick=1)
		self.sent("Project", own, customer=kimai_customer)
		kimai_id = self.sent("Project", foreign, customer=kimai_customer)
		self.note("Project", foreign)
		self.migrate()
		self.assertEqual(self.released(), {("Customer", customer), ("Project", own)})
		(report,) = self.reports()
		self.assertIn("projects of other companies: 1", report)
		self.assertNotIn(foreign, report)
		self.assertNotIn("Release Migration", report)
		self.first_runs()
		# A save does not send it either.
		frappe.get_doc("Project", foreign).save()
		self.first_runs()
		self.assertTrue(self.kimai.project(kimai_id).visible)
		self.assertEqual(self.writes(), [])

	def test_a_record_out_of_use_is_hidden_as_before(self):
		self.modes("All")
		disabled = self.customer("Disabled", disabled=1)
		kimai_id = self.sent("Customer", disabled)
		self.migrate()
		run.note_drift(self.company)
		run.run(self.company)
		self.assertFalse(self.kimai.customer(kimai_id).visible)

	def test_a_release_taken_back_after_the_migration_does_not_return(self):
		self.modes("All")
		customer = self.customer("Taken Back")
		self.sent("Customer", customer)
		self.migrate()
		frappe.db.delete(RELEASE)
		self.migrate()
		self.assertEqual(self.released(), set())

	def test_the_notes_stay_and_the_releases_note_nothing(self):
		self.modes("All")
		self.sent("Customer", self.customer("Quiet"))
		self.migrate()
		self.assertEqual(frappe.db.count(NOTE), 0)
		self.queue.assert_not_called()

	def test_a_release_that_was_not_written_stops_the_migration(self):
		self.modes("All")
		self.sent("Customer", self.customer("Left Behind"))
		with patch.object(releases, "_release"), self.assertRaises(connections.Incomplete):
			self.migrate()
