"""The budget of hours of a project of ERPNext stands in Kimai to the minute and of the same kind, for the whole project
or per month. All data is invented."""

from stempelwerk.sync.project_fields import Group
from stempelwerk.tests.project_fields_case import ProjectFieldsCase

HOURS = "stempelwerk_hours_budget"
MONTHLY = "stempelwerk_hours_monthly"
# Hours as a person enters them, and the seconds Kimai should hold: whole minutes, half a minute and more goes up.
BUDGETS = (
	(8, 28800),
	(8.2, 29520),
	(0.25, 900),
	(1.01, 3660),
	(0.333, 1200),
	(37.125, 133680),
	(1234.5, 4444200),
)


class SyncProjectHoursTest(ProjectFieldsCase):
	def budget(self, project: str | None = None) -> tuple:
		held = self.held(project)
		return held.time_budget, held.budget_type

	def test_a_changed_budget_stands_in_kimai_to_the_minute_and_of_its_kind(self):
		self.on(Group.HOURS)
		for monthly, kind in ((0, None), (1, "month"), (0, None)):
			for hours, seconds in BUDGETS:
				with self.subTest(hours=hours, monthly=monthly):
					self.save(self.a.project, **{HOURS: hours, MONTHLY: monthly})

					result = self.run_a()

					self.assertEqual(self.budget(), (seconds, kind))
					self.assertEqual((result.updated, result.failed), (1, 0))

	def test_a_new_project_gets_its_budget(self):
		self.on(Group.HOURS)
		self.run_a()
		for monthly, kind in ((0, None), (1, "month")):
			for hours, seconds in BUDGETS:
				with self.subTest(hours=hours, monthly=monthly):
					project = self.new_project(
						f"Invented Budget {hours} {monthly}", **{HOURS: hours, MONTHLY: monthly}
					)

					result = self.run_a()

					self.assertEqual(self.budget(project), (seconds, kind))
					self.assertEqual((result.created, result.updated, result.failed), (1, 0, 0))

	def test_no_budget_leaves_the_kind_of_a_budget_of_money_kept_in_kimai(self):
		theirs = self.a.kimai.project(self.mapped_id())
		theirs.budget, theirs.budget_type, theirs.time_budget = 5000.0, "month", 7200
		self.on(Group.HOURS)

		self.run_a()

		self.assertEqual(self.budget(), (0, "month"))
		self.assertEqual(self.named(), [{"timeBudget": "0:00"}])
		self.assertEqual(theirs.budget, 5000.0)

		self.save(self.a.project, **{HOURS: 10})
		self.run_a()

		self.assertEqual(self.budget(), (36000, None))
		self.assertEqual(theirs.budget, 5000.0)

	def test_the_kind_alone_goes_when_it_alone_changes(self):
		self.on(Group.HOURS)
		self.save(self.a.project, **{HOURS: 10, MONTHLY: 0})
		self.run_a()

		self.save(self.a.project, **{MONTHLY: 1})
		self.run_a()

		self.assertEqual(self.budget(), (36000, "month"))
