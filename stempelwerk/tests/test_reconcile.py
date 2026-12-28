"""The reconciliation against the fake Kimai: a customer, a project and an activity type of ERPNext whose name
exactly one free record of Kimai has is mapped to it, a project only under the customer its own customer is mapped
to, what Kimai lacks is created, and what the names leave open is reported and neither mapped nor created.

What is counted are the records the fake Kimai holds, the requests it received and the Kimai Mappings of the site.
All data is invented."""

from unittest.mock import patch

import frappe

from stempelwerk.kimai import site
from stempelwerk.kimai.client import ErrorCode, KimaiError
from stempelwerk.sync import reconcile, reconcile_rules, run
from stempelwerk.sync.rules import Kind
from stempelwerk.tests import site_data
from stempelwerk.tests.fake_kimai import SYNC_PERMISSIONS
from stempelwerk.tests.test_sync_switch import (
	ACTIVITY_TYPES,
	ALL,
	CUSTOMERS,
	NOTE,
	OFF,
	PROJECTS,
	SWITCHES,
	SyncSwitchCase,
)

MAPPING = "Kimai Mapping"
LOG = "Kimai Sync Log"
ERROR_LOG = "Error Log"
KINDS = ("Customer", "Project", "Activity")
ROUTES = {"Customer": "/api/customers", "Project": "/api/projects", "Activity": "/api/activities"}
DOCTYPES = {"Customer": "Customer", "Project": "Project", "Activity": "Activity Type"}
EVERY_KIND = dict.fromkeys(SWITCHES.values(), ALL)


def out_of_use() -> None:
	"""Take every customer, project and activity type the site holds out of use, so that the records a test makes
	after it are the only ones that take part. Written past the saves, and taken back by the rollback of the test."""
	for doctype in ("Customer", "Activity Type"):
		frappe.db.set_value(doctype, {"disabled": 0}, "disabled", 1, update_modified=False)
	frappe.db.set_value(
		"Project", {"status": ["!=", "Cancelled"]}, "status", "Cancelled", update_modified=False
	)


class ReconcileCase(SyncSwitchCase):
	"""Every kind switched on, a token that may create all three, and a site on which the invented records of the
	test are the only ones of their kinds that take part: every other record of the site is taken out of use for
	the test, which the rollback of the test takes back."""

	def setUp(self):
		super().setUp()
		self.kimai.permissions |= SYNC_PERMISSIONS
		frappe.db.delete(MAPPING, {"kind": ["in", list(KINDS)]})
		frappe.db.delete(LOG)
		frappe.db.delete(ERROR_LOG)
		out_of_use()
		self.switch(**EVERY_KIND)
		self.addCleanup(frappe.cache.delete_value, run.LOCK)

	def mapped(self, kind: str) -> dict[str, int]:
		"""The Kimai id of each record of ERPNext the mappings of a kind name."""
		rows = frappe.get_all(MAPPING, filters={"kind": kind}, fields=["target", "kimai_id"])
		return {row.target: row.kimai_id for row in rows}

	def sent(self, method: str) -> dict[str, int]:
		"""How many requests of a method reached the fake Kimai, by kind; the calls on one record among them."""
		counts = self.kimai.counts()
		return {
			kind: counts[(method, route)] + counts[(method, route + "/{id}")]
			for kind, route in ROUTES.items()
		}

	def writes(self) -> int:
		return sum(1 for request in self.kimai.requests if request.method != "GET")

	def rows(self, kind: str, part: str) -> list[tuple]:
		"""The rows of one list of the plan as the site reads it now: the record of ERPNext, the id of Kimai and the
		reason."""
		rows = getattr(reconcile.plan(self.company).of(kind), part)
		return [(row.record, row.kimai_id, row.reason) for row in rows]

	def logs(self) -> list:
		return [
			frappe.get_doc(LOG, name) for name in frappe.get_all(LOG, pluck="name", order_by="creation asc")
		]


class MatchTest(ReconcileCase):
	def test_each_kind_is_mapped_where_the_name_matches_and_created_where_kimai_has_none(self):
		known = self.kimai.add_customer("Invented Known Customer Ltd")
		website = self.kimai.add_project("Invented Known Website", customer=known)
		consulting = self.kimai.add_activity("Invented Known Consulting")
		customer = site_data.customer("Invented Known Customer Ltd")
		new_customer = site_data.customer("Invented New Customer Ltd")
		records = {
			"Customer": [customer, new_customer],
			"Project": [
				site_data.project("Invented Known Website", customer),
				site_data.project("Invented New Website", new_customer),
			],
			"Activity": [
				site_data.activity_type("Invented Known Consulting"),
				site_data.activity_type("Invented New Consulting"),
			],
		}
		frappe.db.delete(NOTE)

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, result.created, result.failed, result.stopped), (3, 3, 0, None))
		self.assertEqual(self.sent("POST"), {"Customer": 1, "Project": 1, "Activity": 1})
		self.assertEqual(self.sent("PATCH"), {"Customer": 0, "Project": 0, "Activity": 0})
		self.assertEqual(
			(len(self.kimai.customers), len(self.kimai.projects), len(self.kimai.activities)), (2, 2, 2)
		)
		for kind, (matching, missing) in records.items():
			with self.subTest(kind=kind):
				mapped = self.mapped(kind)
				self.assertEqual(sorted(mapped), sorted([matching, missing]))
				self.assertEqual(
					mapped[matching], {"Customer": known, "Project": website, "Activity": consulting}[kind]
				)
		# The new project went under the new customer, which was created before it.
		new_project = self.kimai.projects[self.mapped("Project")[records["Project"][1]]]
		self.assertEqual(new_project.customer, self.mapped("Customer")[new_customer])
		self.assertEqual(new_project.name, "Invented New Website")

	def test_a_second_reconciliation_finds_nothing_to_do_and_writes_no_record(self):
		self.kimai.add_customer("Invented Once Customer Ltd")
		site_data.customer("Invented Once Customer Ltd")
		site_data.activity_type("Invented Once Consulting")
		reconcile.carry_out(self.company)
		writes = self.writes()

		again = reconcile.carry_out(self.company)

		self.assertEqual((again.mapped, again.created, again.failed), (0, 0, 0))
		self.assertEqual(self.writes(), writes)
		self.assertEqual((len(self.kimai.customers), len(self.kimai.activities)), (1, 1))
		self.assertEqual(len(self.logs()), 1)
		self.assertEqual(reconcile.plan(self.company).writes, 0)

	def test_the_spaces_around_a_name_do_not_count_and_upper_and_lower_case_do(self):
		spaced = self.kimai.add_activity("  Invented Spaced Consulting ")
		self.kimai.add_activity("invented cased consulting")
		site_data.activity_type("Invented Spaced Consulting")
		site_data.activity_type("Invented Cased Consulting")

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, result.created), (1, 1))
		self.assertEqual(self.mapped("Activity")["Invented Spaced Consulting"], spaced)
		self.assertEqual(
			sorted(activity.name for activity in self.kimai.activities.values()),
			sorted(
				["  Invented Spaced Consulting ", "invented cased consulting", "Invented Cased Consulting"]
			),
		)
		self.assertEqual(
			frappe.db.get_value(MAPPING, {"kind": "Activity", "kimai_id": spaced}, "kimai_name"),
			"  Invented Spaced Consulting ",
		)

	def test_a_hidden_record_of_kimai_that_matches_is_mapped_and_left_hidden(self):
		hidden = self.kimai.add_customer("Invented Hidden Customer Ltd", visible=False)
		customer = site_data.customer("Invented Hidden Customer Ltd")

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, self.writes()), (1, 0))
		self.assertEqual(self.mapped("Customer"), {customer: hidden})
		self.assertFalse(self.kimai.customers[hidden].visible)
		self.assertEqual(
			frappe.db.get_value(MAPPING, {"kind": "Customer", "kimai_id": hidden}, "hidden_in_kimai"), 1
		)

	def test_a_mapped_record_takes_its_note_along(self):
		self.kimai.add_customer("Invented Noted Customer Ltd")
		customer = site_data.customer("Invented Noted Customer Ltd")
		self.assertEqual([note["record"] for note in self.notes()], [customer])

		reconcile.carry_out(self.company)

		self.assertEqual(self.notes(), [])
		# The run that follows finds the record in Kimai as it is and sends nothing.
		run.run(self.company)
		self.assertEqual(self.writes(), 0)


class OpenTest(ReconcileCase):
	def test_two_records_of_kimai_with_the_name_are_reported_and_none_is_mapped_or_created(self):
		first = self.kimai.add_customer("Invented Twice Customer Ltd")
		second = self.kimai.add_customer("Invented Twice Customer Ltd ")
		customer = site_data.customer("Invented Twice Customer Ltd")

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, result.created, self.writes()), (0, 0, 0))
		self.assertEqual(self.mapped("Customer"), {})
		self.assertEqual(
			self.rows("Customer", "open"),
			[
				(customer, None, reconcile_rules.AMBIGUOUS_NAME),
				(None, first, reconcile_rules.AMBIGUOUS_NAME),
				(None, second, reconcile_rules.AMBIGUOUS_NAME),
			],
		)

	def test_two_customers_of_erpnext_with_one_name_are_reported_and_none_is_mapped_or_created(self):
		held = self.kimai.add_customer("Invented Namesake Customer Ltd")
		first = site_data.customer("Invented Namesake Customer Ltd")
		second = frappe.copy_doc(frappe.get_doc("Customer", first)).insert(ignore_permissions=True).name
		self.assertNotEqual(first, second)

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, result.created, self.writes()), (0, 0, 0))
		self.assertEqual(
			self.rows("Customer", "open"),
			[
				(first, None, reconcile_rules.SEVERAL_RECORDS),
				(second, None, reconcile_rules.SEVERAL_RECORDS),
				(None, held, reconcile_rules.SEVERAL_RECORDS),
			],
		)

	def test_a_record_of_kimai_that_is_mapped_already_is_not_mapped_again_and_gets_no_namesake(self):
		held = self.kimai.add_activity("Invented Taken Consulting")
		other = site_data.activity_type("Invented Other Consulting")
		frappe.get_doc(
			{
				"doctype": MAPPING,
				"company": self.company,
				"kind": "Activity",
				"kimai_id": held,
				"target": other,
			}
		).insert(ignore_permissions=True)
		taken = site_data.activity_type("Invented Taken Consulting")

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, result.created, self.writes()), (0, 0, 0))
		self.assertEqual(self.mapped("Activity"), {other: held})
		self.assertEqual(self.rows("Activity", "open"), [(taken, None, reconcile_rules.ALREADY_MAPPED)])

	def test_a_record_of_kimai_no_record_of_erpnext_names_is_reported_and_left_exactly_as_it_is(self):
		foreign = self.kimai.add_customer("Invented Foreign Customer Ltd")
		hidden = self.kimai.add_project("Invented Foreign Website", customer=foreign, visible=False)
		activity = self.kimai.add_activity("Invented Foreign Consulting")

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, result.created, self.writes()), (0, 0, 0))
		self.assertEqual(self.rows("Customer", "open"), [(None, foreign, reconcile_rules.FOREIGN)])
		self.assertEqual(self.rows("Project", "open"), [(None, hidden, reconcile_rules.FOREIGN)])
		self.assertEqual(self.rows("Activity", "open"), [(None, activity, reconcile_rules.FOREIGN)])
		self.assertEqual(frappe.db.count(MAPPING, {"kind": ["in", list(KINDS)]}), 0)
		self.assertTrue(self.kimai.customers[foreign].visible)
		self.assertFalse(self.kimai.projects[hidden].visible)
		self.assertEqual(self.logs(), [])

	def test_a_record_out_of_use_is_neither_mapped_nor_created(self):
		held = self.kimai.add_customer("Invented Disabled Customer Ltd")
		site_data.customer("Invented Disabled Customer Ltd", disabled=True)
		site_data.customer("Invented Disabled And Missing Customer Ltd", disabled=True)

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, result.created, self.writes()), (0, 0, 0))
		self.assertEqual(self.rows("Customer", "open"), [(None, held, reconcile_rules.FOREIGN)])

	def test_a_name_kimai_would_refuse_is_reported_and_not_sent(self):
		customer = site_data.customer("X")

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.created, self.writes()), (0, 0))
		self.assertEqual(self.rows("Customer", "open"), [(customer, None, "name_too_short")])


class ProjectTest(ReconcileCase):
	def test_a_project_is_mapped_only_under_the_customer_its_customer_is_mapped_to(self):
		ours = self.kimai.add_customer("Invented Our Customer Ltd")
		theirs = self.kimai.add_customer("Invented Their Customer Ltd")
		under_ours = self.kimai.add_project("Invented Shared Website", customer=ours)
		under_theirs = self.kimai.add_project("Invented Shared Website", customer=theirs)
		only_theirs = self.kimai.add_project("Invented Their Website", customer=theirs)
		customer = site_data.customer("Invented Our Customer Ltd")
		shared = site_data.project("Invented Shared Website", customer)
		their_name = site_data.project("Invented Their Website", customer)

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, result.created), (2, 1))
		mapped = self.mapped("Project")
		self.assertEqual(mapped[shared], under_ours)
		# The name exists under another customer alone: that is another project, and ours is created.
		self.assertNotIn(mapped[their_name], (under_theirs, only_theirs))
		self.assertEqual(self.kimai.projects[mapped[their_name]].customer, ours)
		self.assertEqual(
			self.rows("Project", "open"),
			[(None, under_theirs, reconcile_rules.FOREIGN), (None, only_theirs, reconcile_rules.FOREIGN)],
		)

	def test_a_project_under_a_customer_mapped_before_is_compared_under_that_customer(self):
		held = self.kimai.add_customer("Invented Renamed In Kimai Ltd")
		website = self.kimai.add_project("Invented Old Website", customer=held)
		customer = site_data.customer("Invented Mapped By Hand Ltd")
		frappe.get_doc(
			{
				"doctype": MAPPING,
				"company": self.company,
				"kind": "Customer",
				"kimai_id": held,
				"target": customer,
			}
		).insert(ignore_permissions=True)
		project = site_data.project("Invented Old Website", customer)

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, result.created, self.writes()), (1, 0, 0))
		self.assertEqual(self.mapped("Project"), {project: website})

	def test_a_project_is_not_sent_under_another_customer_of_kimai_than_the_plan_named(self):
		held = self.kimai.add_customer("Invented Planned Home Ltd")
		other = self.kimai.add_customer("Invented Other Home Ltd")
		customer = site_data.customer("Invented Customer Mapped Meanwhile Ltd")
		frappe.get_doc(
			{
				"doctype": MAPPING,
				"company": self.company,
				"kind": "Customer",
				"kimai_id": held,
				"target": customer,
			}
		).insert(ignore_permissions=True)
		project = site_data.project("Invented Website Of A Customer Mapped Meanwhile", customer)
		ids_of = run._kimai_ids_of

		def mapped_meanwhile(company, kind, record):
			# What a person who maps the customer by hand, while the plan is carried out, leaves behind.
			return [other] if (kind, record) == ("Customer", customer) else ids_of(company, kind, record)

		with patch.object(run, "_kimai_ids_of", mapped_meanwhile):
			result = reconcile.carry_out(self.company)

		self.assertEqual(
			[(one.kind, one.record, one.result, one.code) for one in result.outcomes],
			[("Project", project, "failed", "customer_not_synced")],
		)
		self.assertEqual((self.writes(), self.mapped("Project")), (0, {}))

	def test_a_project_without_a_customer_and_one_whose_customer_stays_open_are_reported(self):
		self.kimai.add_customer("Invented Doubled Customer Ltd")
		self.kimai.add_customer("Invented Doubled Customer Ltd")
		customer = site_data.customer("Invented Doubled Customer Ltd")
		alone = site_data.project("Invented Website Without A Customer")
		waiting = site_data.project("Invented Website Of A Doubled Customer", customer)

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, result.created, self.writes()), (0, 0, 0))
		self.assertEqual(
			sorted(self.rows("Project", "open")),
			sorted(
				[
					(alone, None, reconcile_rules.PROJECT_WITHOUT_CUSTOMER),
					(waiting, None, reconcile_rules.CUSTOMER_NOT_SYNCED),
				]
			),
		)


class ActivityTest(ReconcileCase):
	def test_only_a_global_activity_of_kimai_is_mapped(self):
		customer = self.kimai.add_customer("Invented Activity Customer Ltd")
		project = self.kimai.add_project("Invented Activity Website", customer=customer)
		of_project = self.kimai.add_activity("Invented Project Consulting", project=project)
		site_data.activity_type("Invented Project Consulting")

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, result.created), (0, 1))
		mapped = self.mapped("Activity")["Invented Project Consulting"]
		self.assertNotEqual(mapped, of_project)
		self.assertIsNone(self.kimai.activities[mapped].project)
		self.assertEqual(self.rows("Activity", "open"), [])


class SettingsTest(ReconcileCase):
	def test_a_kind_that_is_off_takes_no_part_and_its_list_is_not_even_read(self):
		self.kimai.add_customer("Invented Off Customer Ltd")
		self.kimai.add_activity("Invented On Consulting")
		site_data.customer("Invented Off Customer Ltd")
		site_data.activity_type("Invented On Consulting")
		self.switch(**{CUSTOMERS: OFF, PROJECTS: OFF, ACTIVITY_TYPES: ALL})

		plan = reconcile.plan(self.company)
		result = reconcile.carry_out(self.company)

		self.assertEqual([one.takes_part for one in plan.kinds], [False, False, True])
		self.assertEqual((result.mapped, result.created), (1, 0))
		self.assertEqual(self.mapped("Customer"), {})
		self.assertEqual({request.route for request in self.kimai.requests}, {"/api/activities"})

	def test_with_every_kind_off_kimai_is_not_asked_at_all(self):
		site_data.customer("Invented All Off Customer Ltd")
		self.switch()

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, result.created, result.failed), (0, 0, 0))
		self.assertEqual(self.kimai.requests, [])

	def test_with_create_off_nothing_is_created_and_a_match_is_still_mapped(self):
		held = self.kimai.add_customer("Invented Kept Customer Ltd")
		kept = site_data.customer("Invented Kept Customer Ltd")
		missing = site_data.customer("Invented Uncreated Customer Ltd")
		project = site_data.project("Invented Uncreated Website", missing)
		self.switch(**EVERY_KIND, sync_create=0)

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, result.created, result.failed, self.writes()), (1, 0, 0, 0))
		self.assertEqual(self.mapped("Customer"), {kept: held})
		self.assertEqual(
			self.rows("Customer", "open"), [(missing, None, reconcile_rules.CREATE_SWITCHED_OFF)]
		)
		self.assertEqual(self.rows("Project", "open"), [(project, None, reconcile_rules.CUSTOMER_NOT_SYNCED)])
		# What is left open keeps the note its save wrote, as it was: the reconciliation refused nothing.
		self.assertEqual(
			[(note["record"], note["state"], note["error_code"]) for note in self.notes()],
			[(missing, "Pending", None), (project, "Pending", None)],
		)

	def test_the_other_actions_being_off_change_nothing_as_a_reconciliation_changes_no_record_of_kimai(self):
		self.kimai.add_customer("Invented Quiet Customer Ltd", visible=False)
		site_data.customer("Invented Quiet Customer Ltd")
		site_data.customer("Invented Loud Customer Ltd")
		self.switch(**EVERY_KIND, sync_update=0, sync_hide=0)

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, result.created), (1, 1))
		self.assertEqual(self.sent("PATCH")["Customer"], 0)

	def test_the_reasons_are_the_codes_of_the_run(self):
		self.assertEqual(
			(
				reconcile_rules.AMBIGUOUS_NAME,
				reconcile_rules.PROJECT_WITHOUT_CUSTOMER,
				reconcile_rules.CUSTOMER_SWITCHED_OFF,
				reconcile_rules.CUSTOMER_NOT_SYNCED,
				reconcile_rules.CUSTOMER_AMBIGUOUS,
			),
			(
				run.AMBIGUOUS_NAME,
				run.PROJECT_WITHOUT_CUSTOMER,
				run.CUSTOMER_SWITCHED_OFF,
				run.CUSTOMER_NOT_SYNCED,
				run.CUSTOMER_AMBIGUOUS,
			),
		)
		self.assertEqual([kind.value for kind in Kind], list(KINDS))


class LogAndFailureTest(ReconcileCase):
	def test_one_record_of_the_sync_log_counts_what_was_mapped_created_and_failed_with_its_reason(self):
		self.kimai.add_customer("Invented Logged Customer Ltd")
		site_data.customer("Invented Logged Customer Ltd")
		site_data.customer("Invented Created And Logged Customer Ltd")
		refused = site_data.activity_type("Invented Refused Consulting")
		self.kimai.revoke("create_activity")

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.mapped, result.created, result.failed), (1, 1, 1))
		(log,) = self.logs()
		self.assertEqual(
			(log.status, log.records_mapped, log.records_created, log.records_failed),
			("Partial", 1, 1, 1),
		)
		self.assertEqual(
			[(detail.kind, detail.record, detail.error_code) for detail in log.details],
			[("Activity", refused, "permission_missing")],
		)
		self.assertIn("create_activity", log.details[0].text)
		# What failed is not mapped, and the next reconciliation offers it again.
		self.assertEqual(self.mapped("Activity"), {})
		self.assertEqual(self.rows("Activity", "create"), [(refused, None, None)])

	def test_three_refusals_for_a_missing_permission_in_a_row_end_it_with_the_rest_left_alone(self):
		for number in range(5):
			site_data.activity_type(f"Invented Unpermitted Consulting {number}")
		self.kimai.revoke("create_activity")

		result = reconcile.carry_out(self.company)

		self.assertEqual((result.failed, result.stopped), (3, "permission_missing"))
		self.assertEqual(self.sent("POST")["Activity"], 3)
		self.assertEqual(self.logs()[0].status, "Failed")

	def test_a_project_whose_customer_kimai_refused_is_not_sent(self):
		customer = site_data.customer("Invented Refused Customer Ltd")
		project = site_data.project("Invented Website Of A Refused Customer", customer)
		self.kimai.revoke("create_customer")

		result = reconcile.carry_out(self.company)

		self.assertEqual(
			[(one.kind, one.record, one.result, one.code) for one in result.outcomes],
			[
				("Customer", customer, "failed", "permission_missing"),
				("Project", project, "failed", "customer_not_synced"),
			],
		)
		self.assertEqual(self.sent("POST"), {"Customer": 1, "Project": 0, "Activity": 0})

	def test_a_kimai_that_cannot_be_read_ends_it_before_anything_is_written(self):
		self.kimai.add_customer("Invented Unread Customer Ltd")
		site_data.customer("Invented Unread Customer Ltd")
		self.kimai.fail_next(ErrorCode.UNREACHABLE)

		with self.assertRaises(KimaiError) as failed:
			reconcile.carry_out(self.company)

		self.assertIs(failed.exception.code, ErrorCode.UNREACHABLE)
		self.assertEqual((self.writes(), self.mapped("Customer"), self.logs()), (0, {}, []))
		self.assertFalse(frappe.cache.lock(run.lock_key(self.company)).locked())

	def test_while_a_run_holds_the_lock_nothing_is_carried_out(self):
		site_data.customer("Invented Locked Out Customer Ltd")
		lock = frappe.cache.lock(run.lock_key(self.company), timeout=60, blocking=False)
		self.assertTrue(lock.acquire())
		self.addCleanup(run._release, lock)

		result = reconcile.carry_out(self.company)

		self.assertIsNone(result)
		self.assertEqual((self.kimai.requests, self.mapped("Customer")), ([], {}))

	def test_a_run_cannot_start_while_the_reconciliation_carries_its_plan_out(self):
		site_data.customer("Invented Customer Created Under The Lock Ltd")
		during = []
		answer = self.kimai.transport()

		def transport(request):
			if request.method == "POST":
				during.append(run.run_locked(self.company))
			return answer(request)

		with patch.object(site, "transport", transport):
			result = reconcile.carry_out(self.company)

		self.assertEqual((result.created, during), (1, [None]))
		self.assertEqual(len(self.kimai.customers), 1)

	def test_the_time_of_the_request_ends_it_with_the_rest_left_for_the_next_one(self):
		for number in range(3):
			site_data.activity_type(f"Invented Late Consulting {number}")
		ticks = iter([0.0, 0.0, 1.0, 10_000.0, 10_000.0, 10_000.0])

		with patch.object(run, "clock", lambda: next(ticks)):
			result = reconcile.carry_out(self.company)

		self.assertEqual((result.created, result.stopped), (2, "time_budget"))
		self.assertEqual(reconcile.plan(self.company).writes, 1)
		self.assertEqual(self.logs()[0].status, "Partial")


class RefusedNoteTest(ReconcileCase):
	"""A record that has a note from its save and that Kimai refuses in a reconciliation: the refusal is kept on
	that note, as the run keeps it, so the run behind it knows the refusal."""

	def refusing(self):
		"""Kimai answers every create with the errors of its form."""
		answer = self.kimai.transport()
		body = {
			"code": 400,
			"message": "Validation Failed",
			"errors": {"children": {"name": {"errors": ["Invented refusal"]}}},
		}

		def transport(request):
			if request.method == "POST":
				self.kimai.answer_next(400, body)
			return answer(request)

		return patch.object(site, "transport", transport)

	def noted(self) -> list[tuple]:
		return [(note["record"], note["state"], note["error_code"]) for note in self.notes()]

	def test_a_refusal_of_kimai_lands_on_the_note_the_save_left_and_the_run_does_not_repeat_it(self):
		customer = site_data.customer("Invented Refused By Kimai Ltd")
		self.assertEqual(self.noted(), [(customer, "Pending", None)])

		with self.refusing():
			result = reconcile.carry_out(self.company)
			after = run.run(self.company)

		self.assertEqual(
			[(one.record, one.result, one.code) for one in result.outcomes],
			[(customer, "failed", "record_refused")],
		)
		self.assertEqual(self.noted(), [(customer, "Refused", "record_refused")])
		self.assertTrue(self.notes()[0]["sent_fingerprint"])
		# The run behind it holds the same values against the note, sends nothing and reports nothing.
		self.assertEqual(self.sent("POST")["Customer"], 1)
		self.assertEqual(
			[(one.record, one.result, one.code) for one in after.outcomes],
			[(customer, "skipped", "refused_unchanged")],
		)

	def test_a_reconciliation_sends_a_record_again_whose_note_says_that_kimai_refused_these_values(self):
		customer = site_data.customer("Invented Refused Before Ltd")
		with self.refusing():
			run.run(self.company)
			self.assertEqual((self.sent("POST")["Customer"], self.noted()[0][1]), (1, "Refused"))
			fingerprint = self.notes()[0]["sent_fingerprint"]

			again = reconcile.carry_out(self.company)

		# A person asked for it: it is sent once more, and the refusal is reported once more.
		self.assertEqual(self.sent("POST")["Customer"], 2)
		self.assertEqual(
			[(one.record, one.result, one.code) for one in again.outcomes],
			[(customer, "failed", "record_refused")],
		)
		self.assertEqual(
			[(note["state"], note["error_code"], note["sent_fingerprint"]) for note in self.notes()],
			[("Refused", "record_refused", fingerprint)],
		)
		# Once Kimai takes the record, the note has nothing left to say.
		result = reconcile.carry_out(self.company)
		self.assertEqual((result.created, self.notes()), (1, []))

	def test_an_outage_in_a_reconciliation_leaves_a_refused_note_refused(self):
		customer = site_data.customer("Invented Refused Then Unreached Ltd")
		with self.refusing():
			run.run(self.company)
		refused = self.notes()
		answer = self.kimai.transport()

		def unreachable(request):
			if request.method == "POST":
				self.kimai.fail_next(ErrorCode.UNREACHABLE)
			return answer(request)

		with patch.object(site, "transport", unreachable):
			result = reconcile.carry_out(self.company)

		self.assertEqual(
			[(one.record, one.result, one.code) for one in result.outcomes],
			[(customer, "failed", "unreachable")],
		)
		self.assertEqual(self.notes(), refused)


class CatchUpTest(ReconcileCase):
	"""A record saved while a reconciliation holds the lock: the job its save queued finds the lock held and ends,
	and the reconciliation works off no note. So a reconciliation that held the lock queues a run for after the
	commit of its request, when a note is there by then."""

	def setUp(self):
		super().setUp()
		frappe.flags.pop(run.QUEUED_FLAG, None)
		self.addCleanup(frappe.flags.pop, run.QUEUED_FLAG, None)
		self.addCleanup(frappe.db.after_commit.reset)

	def saved(self, name: str) -> str:
		"""A customer saved as a person saves it, without what its own save registered for after the commit."""
		customer = site_data.customer(name)
		frappe.db.after_commit.reset()
		frappe.flags.pop(run.QUEUED_FLAG, None)
		return customer

	def queued_by(self, work) -> tuple[list, list]:
		"""The calls for the job of the sync that reached the queue while `work` ran, and those that reached it
		with the commit behind it."""
		with patch.object(frappe, "enqueue") as enqueue:
			work()
			during = [call for call in enqueue.call_args_list if call.args[:1] == (run.JOB_METHOD,)]
			frappe.db.after_commit.run()
		return during, [call for call in enqueue.call_args_list if call.args[:1] == (run.JOB_METHOD,)]

	def test_a_reconciliation_that_leaves_a_note_queues_a_run_for_after_its_commit(self):
		# Left open for its name, so its note stays.
		customer = self.saved("X")

		during, after = self.queued_by(lambda: reconcile.carry_out(self.company))

		self.assertEqual([note["record"] for note in self.notes()], [customer])
		self.assertEqual(during, [])
		(queued,) = after
		self.assertEqual(queued.args, (run.JOB_METHOD,))
		self.assertEqual(
			queued.kwargs,
			{
				"queue": "short",
				"job_id": run.job_id(self.company),
				"deduplicate": True,
				"company": self.company,
			},
		)
		self.assertFalse(frappe.cache.lock(run.lock_key(self.company)).locked())

	def test_a_note_that_arrives_before_the_commit_is_counted(self):
		def reconcile_and_save():
			reconcile.carry_out(self.company)
			self.assertEqual(self.notes(), [])
			# The save of another request: what it registers for its own commit is not counted here, and what
			# the reconciliation registered stays.
			frappe.flags[run.QUEUED_FLAG] = {self.company}
			site_data.customer("Invented Customer Saved Behind The Reconciliation Ltd")
			self.assertEqual(len(self.notes()), 1)

		_during, after = self.queued_by(reconcile_and_save)

		self.assertEqual(len(after), 1)

	def test_a_confirmation_of_a_plan_out_of_date_held_the_lock_and_queues_the_run_as_well(self):
		self.saved("X")

		_during, after = self.queued_by(lambda: reconcile.confirm(self.company, "0123456789abcdef" * 4))

		self.assertEqual(len(after), 1)

	def test_without_a_note_no_run_is_queued(self):
		self.kimai.add_customer("Invented Customer Without A Note Left Ltd")
		self.saved("Invented Customer Without A Note Left Ltd")

		during, after = self.queued_by(lambda: reconcile.carry_out(self.company))

		self.assertEqual((self.notes(), during, after), ([], [], []))

	def test_a_reconciliation_that_found_the_lock_held_queues_nothing(self):
		self.saved("X")
		lock = frappe.cache.lock(run.lock_key(self.company), timeout=60, blocking=False)
		self.assertTrue(lock.acquire())
		self.addCleanup(run._release, lock)

		during, after = self.queued_by(lambda: reconcile.carry_out(self.company))

		# The run that holds the lock takes the notes.
		self.assertEqual((during, after), ([], []))
