"""What Stempelwerk states about itself, checked without a bench: the facts must agree with the package metadata,
and the short about lines must stay honest when the version cannot be read."""

import tomllib
from pathlib import Path

import pytest

from stempelwerk import __version__, about

PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"


def project() -> dict:
	with PYPROJECT.open("rb") as file:
		return tomllib.load(file)["project"]


def test_title_names_the_app():
	assert about.TITLE == "Stempelwerk"


def test_version_is_the_one_of_the_package():
	# A second copy of the version would drift from the one flit and Frappe read.
	assert __version__ == about.VERSION


def test_licence_matches_the_package_metadata():
	assert project()["license"] == about.LICENCE


def test_repository_matches_the_package_metadata():
	assert about.REPOSITORY == "https://github.com/codeministry-io/stempelwerk"
	assert project()["urls"]["Homepage"] == about.REPOSITORY


def test_lines_name_title_with_version_licence_and_repository():
	assert about.lines("1.2.3") == (
		"Stempelwerk 1.2.3",
		"AGPL-3.0-or-later",
		"https://github.com/codeministry-io/stempelwerk",
	)


def test_lines_default_to_the_installed_version():
	assert about.lines()[0] == f"Stempelwerk {__version__}"


def test_lines_strip_whitespace_around_the_version():
	assert about.lines("  1.2.3\n")[0] == "Stempelwerk 1.2.3"


@pytest.mark.parametrize("version", [None, "", "   "])
def test_lines_without_a_version_say_so_instead_of_showing_a_bare_title(version):
	# A blank version would otherwise render as "Stempelwerk " and look like a complete answer.
	assert about.lines(version)[0] == "Stempelwerk (version unknown)"
