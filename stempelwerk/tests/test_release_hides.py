"""How many records the dialog says taking a release back hides is how many the next run hides: none that Kimai hides
already, none another connection to the same Kimai still needs, and none the run leaves alone. All data is invented."""

import frappe

from stempelwerk import api
from stempelwerk.sync import run
from stempelwerk.tests import site_data
from stempelwerk.tests.shared_connections import SharedKimaiCase

READER = "release-hides-reader@example.com"
KINDS = {"Customer": "Customer", "Project": "Project", "Activity Type": "Activity"}


class ReleaseHidesTest(SharedKimaiCase):
	def setUp(self):
		super().setUp()
		for side in self.sides:
			self.change(side, sync_customers=1, sync_projects=1, sync_activity_types=1)

	def sent(self, doctype: str, *names: str, sides=None) -> list[str]:
		"""Records that are released for the connections, the first alone unless others are given, and sent there."""
		for side in sides or (self.a,):
			api.release(record_type=doctype, records=list(names), company=side.company)
			self.sync(side)
			for name in names:
				self.assertTrue(self.mapped(side, KINDS[doctype], name))
		return list(names)

	def disabled(self, doctype: str, name: str, **values) -> None:
		"""Take a record out of use and let the run hide it."""
		doc = frappe.get_doc(doctype, name)
		doc.update(values or {"disabled": 1})
		doc.save()
		self.assertEqual(self.hidden(), 1)

	def hidden(self) -> int:
		return sum(one.result == run.HIDDEN for one in self.sync(self.a).outcomes)

	def hides(self, doctype: str, names: list[str]) -> int:
		answer = api.releases(record_type=doctype, records=names)
		return {one["company"]: one["hides"] for one in answer["connections"]}[self.a.company]

	def assert_told_as_done(self, doctype: str, names: list[str], number: int) -> None:
		told = self.hides(doctype, names)
		api.withdraw(record_type=doctype, records=names, company=self.a.company)
		self.assertEqual((told, self.hidden()), (number, number))

	def test_records_kimai_hides_already_are_not_counted(self):
		customers = self.sent(
			"Customer", *(site_data.customer(f"Invented Hides {number}") for number in range(3))
		)
		projects = self.sent(
			"Project",
			*(
				site_data.project(f"Invented Hides Project {number}", customers[0], self.a.company)
				for number in range(3)
			),
		)
		activities = self.sent(
			"Activity Type",
			*(site_data.activity_type(f"Invented Hides Work {number}") for number in range(3)),
		)
		self.disabled("Customer", customers[1])
		self.disabled("Project", projects[1], status="Completed")
		self.disabled("Activity Type", activities[1])

		self.assert_told_as_done("Activity Type", activities, 2)
		self.assert_told_as_done("Project", projects, 2)
		self.assert_told_as_done("Customer", customers, 2)

	def test_an_activity_type_the_other_connection_still_needs_is_not_counted(self):
		(own,) = self.sent("Activity Type", site_data.activity_type("Invented Hides Own Work"))
		(both,) = self.sent(
			"Activity Type", site_data.activity_type("Invented Hides Work Of Both"), sides=self.sides
		)
		# The other connection has mapped the record of Kimai by hand and never released anything for it.
		(by_hand,) = self.sent("Activity Type", site_data.activity_type("Invented Hides Work By Hand"))
		self.map(self.b, "Activity", self.mapped(self.a, "Activity", by_hand)[0], by_hand)

		self.assert_told_as_done("Activity Type", [own, both, by_hand], 1)

	def test_a_customer_the_other_connection_names_is_not_counted(self):
		names = self.sent("Customer", *(site_data.customer(f"Invented Hides Named {one}") for one in "ab"))
		(kimai_id,) = self.mapped(self.a, "Customer", names[0])
		frappe.db.set_value(
			"Kimai Connection Customer", {"kimai_customer_id": kimai_id}, "parent", self.b.company
		)

		self.assert_told_as_done("Customer", names, 1)

	def test_a_record_with_several_records_of_kimai_is_not_counted(self):
		names = self.sent(
			"Activity Type", *(site_data.activity_type(f"Invented Hides Twice {one}") for one in "ab")
		)
		self.map(self.a, "Activity", self.kimai.add_activity("Invented Second Record"), names[0])

		self.assert_told_as_done("Activity Type", names, 1)

	def test_a_record_the_user_may_only_read_is_not_counted(self):
		names = self.sent("Customer", site_data.customer("Invented Hides Only Read"))
		if not frappe.db.exists("User", READER):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": READER,
					"first_name": "Invented Reader",
					"send_welcome_email": 0,
					"roles": [{"role": "Accounts User"}],
				}
			).insert(ignore_permissions=True)
		frappe.set_user(READER)

		told = self.hides("Customer", names)
		answer = api.withdraw(record_type="Customer", records=names, company=self.a.company)

		frappe.set_user("Administrator")
		self.assertEqual(answer["counts"], {"not_permitted": 1})
		self.assertEqual((told, self.hidden()), (0, 0))
