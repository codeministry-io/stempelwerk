"""On a real site: an entry excluded with a reason is missing from the draft and stays open for a later
period, also after the next fetch; taken back in, it is billable again and goes onto the next draft. Every refusal
changes nothing, for the whole list. All data is invented."""

import json
from datetime import datetime
from unittest.mock import patch

import frappe
from erpnext.projects.doctype.timesheet.timesheet import Timesheet

from stempelwerk import api, operations
from stempelwerk.tests import site_data
from stempelwerk.tests.draft_case import NOVEMBER, DraftCase
from stempelwerk.timesheet_fields import EXCLUSION_REASON, KIMAI_ID, MISSING_PART, REFERENCES, STATE

WITHOUT_ROLE = "stempelwerk-exclude-no-role@example.com"
REASON = "Invented goodwill: the second visit is not billed"


class TestExclude(DraftCase):
	# The entries stay in Kimai's open set after their import, so that a later fetch reads them again.
	marks_after_import = False

	# --- requests and reading back --------------------------------------------------------------------------------

	def exclude(self, *entry_ids: int, reason: str = REASON) -> dict:
		names = [self.name_of(entry_id) for entry_id in entry_ids]
		# A list arrives from the page as a JSON array in a form, which the contract reads.
		return api.exclude(timesheets=json.dumps(names), reason=reason)

	def include(self, *entry_ids: int) -> dict:
		return api.include(timesheets=json.dumps([self.name_of(entry_id) for entry_id in entry_ids]))

	def stored(self, entry_id: int) -> tuple:
		"""The state, the exclusion reason and the docstatus as the database holds them."""
		values = frappe.db.get_value(
			"Timesheet", self.name_of(entry_id), [STATE, EXCLUSION_REASON, "docstatus"], as_dict=True
		)
		return values[STATE], values[EXCLUSION_REASON] or None, values.docstatus

	def assert_change_refused(self, code: str, call, *, unchanged: tuple[int, ...] = ()):
		"""The call is refused with the stable code, and the entries named keep what they held."""
		before = [self.stored(entry_id) for entry_id in unchanged]
		with self.assertRaises(frappe.ValidationError) as caught:
			call()
		self.assertEqual(getattr(caught.exception, "refusal", None), code, str(caught.exception))
		self.assertEqual([self.stored(entry_id) for entry_id in unchanged], before)
		frappe.clear_messages()
		return caught.exception

	@staticmethod
	def billed_references(preview: dict) -> list[str]:
		return sorted(name for line in preview["lines"] for name in line["entries"])

	@staticmethod
	def left_out(preview: dict) -> dict[str, tuple[str, str]]:
		return {
			value["reference"]: (value["reason"], value["exclusion_reason"]) for value in preview["left_out"]
		}

	def status(self, customer: str | None = None) -> str:
		overview = api.overview(**NOVEMBER)
		return next(
			row["status"] for row in overview["customers"] if row["customer"] == (customer or self.customer)
		)

	# --- excluding ------------------------------------------------------------------------------------------------

	def test_an_excluded_entry_is_missing_from_the_preview_and_the_draft(self):
		answer = self.exclude(self.a1, reason=f"  {REASON}  ")

		a1 = self.name_of(self.a1)
		self.assertEqual(
			answer, {"timesheets": [{"name": a1, "state": "Excluded", "exclusion_reason": REASON}]}
		)
		self.assertEqual(self.stored(self.a1), ("Excluded", REASON, 0))
		preview = self.preview()
		self.assertEqual(self.billed_references(preview), [self.name_of(self.a2)])
		self.assertEqual(self.left_out(preview), {a1: ("excluded", REASON)})
		self.assertEqual(preview["status"], "ready")

		invoice = self.create()
		self.assertEqual(self.billed(invoice), [self.name_of(self.a2)])
		self.assertEqual(self.stored(self.a1), ("Excluded", REASON, 0))

	def test_an_excluded_entry_stays_open_for_a_later_period_and_after_the_next_fetch(self):
		self.exclude(self.a1)
		self.create()

		# A later run over a period that still covers the entry finds it open and set aside, not billed.
		later = api.preview(
			customer=self.customer, first="2026-11-01", last="2026-12-31", rule="15", grouping="project"
		)
		self.assertEqual(self.left_out(later), {self.name_of(self.a1): ("excluded", REASON)})
		self.assertEqual(self.billed_references(later), [])

		# The next fetch keeps the exclusion and its reason, also when the entry changed in Kimai.
		self.kimai.update_entry(self.a1, description="Invented work, described anew in Kimai")
		result = self.run_fetch()
		self.assertIsNone(result.error_code)
		doc = self.timesheet(self.a1)
		self.assertEqual(doc.time_logs[0].description, "Invented work, described anew in Kimai")
		self.assertEqual(self.stored(self.a1), ("Excluded", REASON, 0))
		self.assertEqual(self.left_out(self.preview()), {self.name_of(self.a1): ("excluded", REASON)})

	def test_excluding_an_excluded_entry_changes_its_reason(self):
		self.exclude(self.a1)
		answer = self.exclude(self.a1, reason="Invented: billed with the fixed price")
		self.assertEqual(answer["timesheets"][0]["exclusion_reason"], "Invented: billed with the fixed price")
		self.assertEqual(self.stored(self.a1), ("Excluded", "Invented: billed with the fixed price", 0))

	def test_an_unmapped_entry_can_be_set_aside_and_returns_unmapped_when_taken_back(self):
		workshop = self.kimai.add_activity("Invented Unmapped Workshop")
		waiting = self.entry(activity=workshop, begin=datetime(2026, 11, 6, 12, 0))
		self.run_fetch()
		self.assertEqual(self.status(), "blocked")

		self.exclude(waiting, reason="Invented: never billed, recorded by mistake")
		# Set aside, it no longer blocks the customer, and the rest can be billed.
		self.assertEqual(self.status(), "ready")
		self.assertEqual(self.billed(self.create()), sorted([self.name_of(self.a1), self.name_of(self.a2)]))

		answer = self.include(waiting)
		self.assertEqual(
			answer["timesheets"][0],
			{"name": self.name_of(waiting), "state": "Unmapped", "exclusion_reason": None},
		)
		doc = self.timesheet(waiting)
		self.assertEqual(
			(doc.get(STATE), doc.get(MISSING_PART), doc.get(EXCLUSION_REASON) or None),
			("Unmapped", "Activity", None),
		)

	# --- taking back in -------------------------------------------------------------------------------------------

	def test_an_entry_taken_back_in_is_billable_and_goes_onto_the_next_draft(self):
		self.exclude(self.a1)
		first = self.create()
		self.assertEqual(self.billed(first), [self.name_of(self.a2)])

		answer = self.include(self.a1)
		a1 = self.name_of(self.a1)
		self.assertEqual(answer, {"timesheets": [{"name": a1, "state": "Ready", "exclusion_reason": None}]})
		self.assertEqual(self.stored(self.a1), ("Ready", None, 0))
		# ERPNext set the rate of the Activity Type again when the draft was saved.
		self.assertGreater(self.timesheet(self.a1).time_logs[0].billing_rate, 0)
		self.assertEqual(self.billed_references(self.preview()), [a1])
		self.assertEqual(self.billed(self.create()), [a1])

	def test_including_an_entry_that_is_not_excluded_changes_nothing(self):
		modified = frappe.db.get_value("Timesheet", self.name_of(self.a1), "modified")
		answer = self.include(self.a1)
		self.assertEqual(
			answer["timesheets"][0],
			{"name": self.name_of(self.a1), "state": "Ready", "exclusion_reason": None},
		)
		self.assertEqual(frappe.db.get_value("Timesheet", self.name_of(self.a1), "modified"), modified)

	def test_a_submitted_timesheet_whose_draft_was_deleted_can_be_set_aside_and_taken_back(self):
		# The state and the reason are no allow_on_submit fields (stempelwerk.timesheet_fields), so they are written
		# with db_set, which Frappe does not check against the submitted document.
		frappe.delete_doc("Sales Invoice", self.create())
		self.assertEqual(self.docstatus(self.a1), 1)

		self.exclude(self.a1)
		self.assertEqual(self.stored(self.a1), ("Excluded", REASON, 1))
		self.assertEqual(self.billed(self.create()), [self.name_of(self.a2)])

		self.include(self.a1)
		self.assertEqual(self.stored(self.a1), ("Ready", None, 1))
		self.assertEqual(self.billed(self.create()), [self.name_of(self.a1)])

	# --- refusals -------------------------------------------------------------------------------------------------

	def test_an_entry_on_a_draft_invoice_is_refused(self):
		self.create()
		self.assert_change_refused("on_invoice", lambda: self.exclude(self.a1), unchanged=(self.a1,))
		self.assert_change_refused("on_invoice", lambda: self.include(self.a1), unchanged=(self.a1,))

	def test_a_timesheet_without_a_kimai_id_is_refused(self):
		name = self.name_of(self.a1)
		frappe.db.set_value("Timesheet", name, KIMAI_ID, None)
		self.assert_change_refused(
			"not_from_kimai", lambda: api.exclude(timesheets=json.dumps([name]), reason=REASON)
		)
		self.assertIsNone(frappe.db.get_value("Timesheet", name, EXCLUSION_REASON))

	def test_a_cancelled_timesheet_is_refused(self):
		frappe.db.set_value("Timesheet", self.name_of(self.a1), "docstatus", 2)
		self.assert_change_refused("cancelled", lambda: self.exclude(self.a1), unchanged=(self.a1,))

	def test_a_timesheet_that_does_not_exist_is_refused(self):
		self.assert_change_refused(
			"not_found", lambda: api.exclude(timesheets=json.dumps(["TS-INVENTED-NONE"]), reason=REASON)
		)

	def test_a_caller_without_the_page_gives_a_reason_too(self):
		names = (self.name_of(self.a1),)
		self.assert_change_refused(
			"no_reason", lambda: operations.exclude(names, "   "), unchanged=(self.a1,)
		)

	def test_one_refused_name_refuses_the_whole_list_and_is_named(self):
		self.create()
		error = self.assert_change_refused(
			"on_invoice", lambda: self.exclude(self.b1, self.a1), unchanged=(self.a1, self.b1)
		)
		self.assertIn(self.name_of(self.a1), str(error))
		self.assertNotIn(self.name_of(self.b1), str(error))
		self.assertEqual(error.refused, {self.name_of(self.a1): "on_invoice"})

	def test_a_submitted_timesheet_is_not_taken_back_once_the_mapping_names_other_targets(self):
		frappe.delete_doc("Sales Invoice", self.create())
		self.exclude(self.a1)
		self.map("Activity", self.kimai_activity, site_data.activity_type(name="Exclude Test Training"))
		self.assert_change_refused("targets_fixed", lambda: self.include(self.a1), unchanged=(self.a1,))

	def test_a_timesheet_whose_references_cannot_be_read_is_not_taken_back(self):
		self.exclude(self.a1)
		frappe.db.set_value("Timesheet", self.name_of(self.a1), REFERENCES, "{}")
		self.assert_change_refused("unreadable", lambda: self.include(self.a1), unchanged=(self.a1,))

	def test_a_draft_erpnext_refuses_to_save_leaves_every_entry_set_aside(self):
		self.exclude(self.a1, self.a2)
		original = Timesheet.validate
		refused = self.name_of(self.a2)

		def validate(doc):
			# The first entry of the list is saved, the second refused: the first must be rolled back with it.
			if doc.name == refused:
				raise frappe.ValidationError("Invented reason")
			return original(doc)

		with patch.object(Timesheet, "validate", validate):
			error = self.assert_change_refused(
				"not_saved", lambda: self.include(self.a1, self.a2), unchanged=(self.a1, self.a2)
			)
		self.assertEqual(error.refused, {refused: "not_saved"})

	def test_a_user_without_a_role_of_the_page_is_refused(self):
		if not frappe.db.exists("User", WITHOUT_ROLE):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": WITHOUT_ROLE,
					"first_name": "Without Role",
					"send_welcome_email": 0,
					"user_type": "System User",
				}
			).insert(ignore_permissions=True)
		a1 = self.name_of(self.a1)
		frappe.set_user(WITHOUT_ROLE)
		for call in (
			lambda: api.exclude(timesheets=json.dumps([a1]), reason=REASON),
			lambda: api.include(timesheets=json.dumps([a1])),
		):
			with self.assertRaises(frappe.PermissionError):
				call()
		frappe.set_user("Administrator")
		self.assertEqual(self.stored(self.a1), ("Ready", None, 0))
