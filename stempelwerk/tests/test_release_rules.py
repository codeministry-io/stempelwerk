"""Which records may go to the Kimai of a company: only what was released for exactly this company."""

import pytest

from stempelwerk.settings_rules import is_released, kind_on


@pytest.mark.parametrize(
	("release", "record_company", "goes"),
	[
		("a-release", None, True),
		("a-release", "", True),
		("a-release", "One Ltd", True),
		# A project belongs to one company, so a release for another one counts for nothing.
		("a-release", "Two Ltd", False),
		(None, None, False),
		(None, "One Ltd", False),
	],
)
def test_only_the_release_of_the_record_for_this_company_counts(release, record_company, goes):
	assert is_released(release=release, company="One Ltd", record_company=record_company) is goes


@pytest.mark.parametrize(
	("stored", "on"),
	[(1, True), (True, True), (0, False), (None, False), ("All", False), ("1", False), (2, False)],
)
def test_a_kind_is_on_only_with_a_tick(stored, on):
	assert kind_on(stored) is on


def test_a_release_counts_for_nothing_while_the_record_is_restricted_to_other_companies():
	assert not is_released(release="R-1", company="One Ltd", record_company=None, restricted=True)
	assert is_released(release="R-1", company="One Ltd", record_company=None, restricted=False)
