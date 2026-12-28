"""One Kimai, two companies: an activity both released stays shown until neither of them releases it any more."""

from stempelwerk.sync import hooks
from stempelwerk.tests import site_data
from stempelwerk.tests.shared_connections import SharedKimaiCase

NAME = "Invented Shared Consulting"


class SharedActivityTest(SharedKimaiCase):
	def test_it_is_hidden_only_when_the_last_release_is_gone(self):
		activity = site_data.activity_type(NAME)
		for side in self.sides:
			self.change(side, sync_activity_types=1)
			self.release(side, "Activity Type", activity)
			hooks.note(side.company, "Activity", activity)
			self.sync(side)
		((held,), (same,)) = [self.mapped(side, "Activity", activity) for side in self.sides]
		self.assertEqual(held, same)

		for side, shown in ((self.a, True), (self.b, False)):
			self.withdraw(side, "Activity Type", activity)
			hooks.note(side.company, "Activity", activity)
			self.sync(side)
			self.assertEqual(self.kimai.activities[held].visible, shown)

		self.release(self.a, "Activity Type", activity)
		hooks.note(self.a.company, "Activity", activity)
		self.sync(self.a)
		self.assertTrue(self.kimai.activities[held].visible)
