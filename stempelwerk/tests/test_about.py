"""What Stempelwerk states about itself, checked without a bench: the facts must agree with the package metadata,
the short about lines must stay honest when the version cannot be read, and the block of the settings must hold the
version, the licence, the three sentences and five links, each to a place that exists, and nothing else."""

import re
import tomllib
from pathlib import Path

import pytest

from stempelwerk import __version__, about

ROOT = Path(__file__).resolve().parents[2]
PYPROJECT = ROOT / "pyproject.toml"
SPRITE = ROOT / "stempelwerk" / "public" / "icons" / "module-icons.svg"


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


# What the settings form shows in its tab "About Stempelwerk", as the texts and the links it is sent

FILES = f"{about.REPOSITORY}/blob/main/"


def same(text: str) -> str:
	return text


def anchors(readme: str) -> set[str]:
	"""The anchors GitHub gives the headings of a file: lower case, without punctuation, a hyphen for a space."""
	headings = re.findall(r"^#+ (.+)$", (ROOT / readme).read_text(encoding="utf-8"), re.MULTILINE)
	return {re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-") for heading in headings}


def links_of(**options) -> dict[str, str]:
	"""The links of the block as label and address."""
	return {link["label"]: link["address"] for link in about.block(same, **options)["links"]}


def test_the_block_names_the_installed_version_the_licence_the_warranty_and_the_other_projects():
	block = about.block(same)
	assert block["title"] == f"Stempelwerk {__version__}"
	assert block["sentences"] == [
		"Stempelwerk is free software under the GNU Affero General Public License v3.0 or later "
		"(AGPL-3.0-or-later). Copyright the Stempelwerk contributors.",
		"No warranty. Stempelwerk creates Timesheets from the time entries of Kimai and submits none of them. "
		"Whoever submits a Timesheet checks it first.",
		"Kimai, Frappe and ERPNext are projects of their own; Stempelwerk is not affiliated with them.",
	]
	assert block["new_tab"] == "(opens in a new tab)"


def test_the_block_is_texts_and_addresses_and_nothing_else():
	# The form writes each of them as text (show_about in stempelwerk_settings.js), so nothing here is markup.
	block = about.block(same)
	assert list(block) == ["mark", "title", "sentences", "links", "new_tab"]
	assert all(list(link) == ["label", "address"] for link in block["links"])
	assert "<" not in str(block)


def test_the_licence_and_the_authors_of_the_block_are_those_of_the_package():
	licence = about.block(same)["sentences"][0]
	assert f"({project()['license']})" in licence
	(author,) = project()["authors"]
	assert author == {"name": "Stempelwerk contributors"}
	assert licence.endswith(f"Copyright the {author['name']}.")


@pytest.mark.parametrize("version", [None, "", "   "])
def test_the_block_says_so_when_the_version_cannot_be_read(version):
	assert about.block(same, version=version)["title"] == "Stempelwerk (version unknown)"


def test_the_block_has_exactly_five_links():
	assert list(links_of().items()) == [
		("Source Code", "https://github.com/codeministry-io/stempelwerk"),
		("Documentation", "https://codeministry-io.github.io/stempelwerk/"),
		("Report a Problem", "https://github.com/codeministry-io/stempelwerk/issues"),
		("Disclaimer", "https://github.com/codeministry-io/stempelwerk/blob/main/README.md#disclaimer"),
		("Licence", "https://github.com/codeministry-io/stempelwerk/blob/main/LICENSE"),
	]


def test_the_links_are_those_of_the_package_and_of_the_readme():
	links = links_of()
	urls = project()["urls"]
	assert links["Source Code"] == urls["Homepage"]
	assert links["Report a Problem"] == urls["Bug Reports"]
	assert f"]({links['Documentation']})" in (ROOT / "README.md").read_text(encoding="utf-8")


@pytest.mark.parametrize(
	("language", "target"),
	[
		("en", "README.md#disclaimer"),
		("fr", "README.md#disclaimer"),
		("den", "README.md#disclaimer"),
		(None, "README.md#disclaimer"),
		("", "README.md#disclaimer"),
		("de", "README.de.md#haftungsausschluss"),
		("de-AT", "README.de.md#haftungsausschluss"),
		("DE_ch", "README.de.md#haftungsausschluss"),
	],
)
def test_the_disclaimer_is_the_one_in_the_language_of_the_reader(language, target):
	assert links_of(language=language)["Disclaimer"] == FILES + target


@pytest.mark.parametrize("language", ["en", "de"])
def test_every_link_into_the_repository_names_a_file_and_a_heading_that_exist(language):
	targets = [
		address.removeprefix(FILES).partition("#")
		for address in links_of(language=language).values()
		if address.startswith(FILES)
	]
	assert len(targets) == 2
	for path, _hash, anchor in targets:
		assert (ROOT / path).is_file(), path
		assert not anchor or anchor in anchors(path), (path, anchor)


def test_every_address_is_one_of_the_project_over_https():
	for address in links_of().values():
		assert address.startswith(
			("https://github.com/codeministry-io/", "https://codeministry-io.github.io/")
		)


def test_the_block_names_the_mark_of_the_sprite():
	mark = about.block(same)["mark"]
	assert mark == "#icon-stempelwerk-lg"
	assert f'id="{mark.removeprefix("#")}"' in SPRITE.read_text(encoding="utf-8")


def test_every_text_of_the_block_is_translated_and_handed_on_as_it_is():
	asked = []

	def marked(text: str) -> str:
		asked.append(text)
		return f"<b>{text}</b> & more"

	block = about.block(marked, version="<i>1</i>")

	assert block["title"] == "Stempelwerk <i>1</i>"
	assert block["sentences"] == [f"<b>{text}</b> & more" for text in asked if text.endswith(".")]
	assert [link["label"] for link in block["links"]] == [
		f"<b>{text}</b> & more"
		for text in ("Source Code", "Documentation", "Report a Problem", "Disclaimer", "Licence")
	]
	assert block["new_tab"] == "<b>(opens in a new tab)</b> & more"


def test_the_block_names_no_channel_and_no_provider():
	said = str(about.block(same)).lower()
	for word in ("community", "matrix", "discord", "support", "gmbh", "sponsor", "mailto:", "?ref="):
		assert word not in said, word
