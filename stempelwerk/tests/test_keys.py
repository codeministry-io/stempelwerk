"""The keys that keep two providers, two instances and two connections apart, and when two addresses mean the same
instance. All addresses are invented."""

import pytest

from stempelwerk import keys


def test_an_entry_key_names_provider_instance_and_id():
	assert keys.entry_key("Kimai", "a1b2c3d4e5", 7) == "Kimai:a1b2c3d4e5:7"


def test_the_same_id_of_another_provider_or_instance_is_another_key():
	made = {
		keys.entry_key(provider, instance, 7)
		for provider in ("Kimai", "Invented Tracker")
		for instance in ("a1b2c3d4e5", "f6a7b8c9d0")
	}
	assert len(made) == 4


def test_a_mapping_key_names_connection_kind_and_id():
	assert keys.mapping_key("a1b2c3d4e5", "Customer", 7) == "a1b2c3d4e5:Customer:7"
	assert keys.mapping_key("a1b2c3d4e5", "Project", 7) != keys.mapping_key("a1b2c3d4e5", "Customer", 7)
	assert keys.mapping_key("f6a7b8c9d0", "Customer", 7) != keys.mapping_key("a1b2c3d4e5", "Customer", 7)


def test_a_release_key_is_short_and_differs_with_every_part():
	parts = ("Kimai", "Example Ltd", "Customer", "Example Customer")
	key = keys.release_key(*parts)
	assert key == keys.release_key(*parts)
	assert len(key) == 40
	for position in range(4):
		other = list(parts)
		other[position] = "Another"
		assert keys.release_key(*other) != key


def test_the_parts_of_a_release_key_cannot_run_into_each_other():
	assert keys.release_key("Kimai", "A", "B C", "D") != keys.release_key("Kimai", "A B", "C", "D")


@pytest.mark.parametrize("entry_id", [0, -1, True, "7", 1.0, None])
def test_an_id_that_is_no_positive_whole_number_makes_no_key(entry_id):
	with pytest.raises(ValueError):
		keys.entry_key("Kimai", "a1b2c3d4e5", entry_id)
	with pytest.raises(ValueError):
		keys.mapping_key("a1b2c3d4e5", "Customer", entry_id)


@pytest.mark.parametrize("empty", ["", "  ", None])
def test_a_missing_part_makes_no_key(empty):
	with pytest.raises(ValueError):
		keys.entry_key(empty, "a1b2c3d4e5", 7)
	with pytest.raises(ValueError):
		keys.entry_key("Kimai", empty, 7)
	with pytest.raises(ValueError):
		keys.mapping_key(empty, "Customer", 7)
	with pytest.raises(ValueError):
		keys.release_key("Kimai", empty, "Customer", "Example Customer")


@pytest.mark.parametrize(
	"other",
	[
		"https://kimai.example.com",
		"https://KIMAI.example.com/",
		"https://kimai.example.com:443",
		"https://kimai.example.com/api",
		"https://kimai.example.com./",
		"http://kimai.example.com",
		"http://kimai.example.com:80/",
		" https://kimai.example.com ",
	],
)
def test_the_same_instance_written_differently(other):
	assert keys.same_instance("https://kimai.example.com", other)
	assert keys.same_instance(other, "https://kimai.example.com")


@pytest.mark.parametrize(
	"other",
	[
		"https://kimai.example.org",
		"https://kimai.example.com:8443",
		"https://kimai.example.com/second",
		"",
		None,
		"no address",
		"https://kimai.example.com:port",
	],
)
def test_another_instance_or_no_readable_address(other):
	assert not keys.same_instance("https://kimai.example.com", other)
	assert not keys.same_instance(other, "https://kimai.example.com")


def test_two_addresses_nobody_can_read_are_not_the_same_instance():
	assert not keys.same_instance("", "")
	assert not keys.same_instance(None, None)


def test_a_path_keeps_two_instances_on_one_server_apart():
	assert keys.same_instance("https://example.com/kimai", "https://example.com/kimai/api/")
	assert not keys.same_instance("https://example.com/one", "https://example.com/two")
