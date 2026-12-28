"""Many records released and withdrawn in one call, each with a release and a result of its own, and none for a record
nobody named: not a new one, not a copy."""

import frappe

from stempelwerk import api
from stempelwerk.tests.release_case import RELEASE, ReleaseCase

READER = "release-reader@example.com"


class ReleaseBulkTest(ReleaseCase):
	def test_each_record_gets_its_own_release_and_its_own_result(self):
		names = [self.customer(f"Invented Bulk {number}") for number in range(3)]
		self.release(self.a, "Customer", names[0])

		answer = self.release(self.a, "Customer", *names, "Invented Nobody")

		self.assertEqual(
			self.states(answer),
			{
				names[0]: "already",
				names[1]: "released",
				names[2]: "released",
				"Invented Nobody": "not_permitted",
			},
		)
		self.assertEqual(answer["counts"], {"released": 2, "already": 1, "not_permitted": 1})
		for name in names:
			self.assertEqual(self.released("Customer", name), [self.a.company])
		self.assertEqual(frappe.db.count(RELEASE, {"reference_doctype": "Customer"}), 3)

		self.assertEqual(
			self.states(self.withdraw(self.a, "Customer", names[1], names[2])),
			{names[1]: "withdrawn", names[2]: "withdrawn"},
		)
		self.assertEqual(self.states(self.withdraw(self.a, "Customer", names[1])), {names[1]: "not_released"})
		self.assertEqual(self.released("Customer", names[0]), [self.a.company])

	def test_a_withdrawn_record_is_hidden_in_that_kimai_and_released_again_shown(self):
		name = self.customer("Invented Hidden Later")
		for side in self.sides:
			self.release(side, "Customer", name)
		self.sync()
		self.withdraw(self.a, "Customer", name)
		self.sync()

		def shown(side) -> bool:
			(one,) = [one for one in side.kimai.customers.values() if one.name == name]
			return one.visible

		self.assertEqual((shown(self.a), shown(self.b)), (False, True))
		self.release(self.a, "Customer", name)
		self.sync()
		self.assertEqual((shown(self.a), shown(self.b)), (True, True))

	def test_a_new_and_a_copied_record_have_no_release(self):
		name = self.customer("Invented Original")
		self.release(self.a, "Customer", name)
		copy = frappe.copy_doc(frappe.get_doc("Customer", name))
		copy.customer_name = "Invented Copy"
		copy.insert()
		self.assertEqual(self.released("Customer", copy.name), [])
		self.assertEqual(self.released("Customer", self.customer("Invented New")), [])

	def test_releases_answers_what_the_form_and_the_dialog_show(self):
		name = self.customer("Invented Shown")
		self.release(self.a, "Customer", name)
		self.sync(self.a)
		answer = api.releases(record_type="Customer", records=[name])
		self.assertEqual(answer["records"][0]["released"], [self.a.company])
		self.assertEqual(
			{one["company"]: (one["sync"], one["hides"]) for one in answer["connections"]},
			{self.a.company: (True, 1), self.b.company: (True, 0)},
		)

	def test_who_may_not_change_the_record_releases_nothing(self):
		name = self.customer("Invented Not Theirs")
		if not frappe.db.exists("User", READER):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": READER,
					"first_name": "Invented Reader",
					"send_welcome_email": 0,
					"roles": [{"role": "Projects User"}],
				}
			).insert(ignore_permissions=True)
		frappe.set_user(READER)
		answer = self.release(self.a, "Customer", name)
		frappe.set_user("Administrator")
		self.assertEqual(self.states(answer), {name: "not_permitted"})
		self.assertEqual(self.released("Customer", name), [])
