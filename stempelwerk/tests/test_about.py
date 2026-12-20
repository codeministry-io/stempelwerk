"""What Stempelwerk states about itself, checked without a bench: the facts must agree with the package metadata,
the short about lines must stay honest when the version cannot be read, and the block of the settings must hold the
version, the licence, the three sentences and five links, each to a place that exists, and nothing else."""

import re
import tomllib
from html.parser import HTMLParser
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


# The block "About Stempelwerk" of the settings form

FILES = f"{about.REPOSITORY}/blob/main/"


class Block(HTMLParser):
	"""What a person gets of the block: its texts in their order, and each link with its text, its attributes and
	what a screen reader says after it."""

	def __init__(self, html: str):
		super().__init__()
		self.tags: list[str] = []
		self.texts: list[str] = []
		self.links: list[dict] = []
		self.icons: list[str] = []
		self.open: list[tuple[str, dict]] = []
		self.feed(html)
		self.close()
		assert self.open == [], "every element is closed"

	def handle_starttag(self, tag, attrs):
		values = dict(attrs)
		self.tags.append(tag)
		self.open.append((tag, values))
		if tag == "a":
			self.links.append({**values, "text": "", "spoken": "", "drawn": ""})
		if tag == "use":
			self.icons.append(values["href"])

	def handle_endtag(self, tag):
		assert self.open.pop()[0] == tag

	def handle_data(self, data):
		if "a" not in [tag for tag, _values in self.open]:
			self.texts.append(data)
			return
		_tag, values = self.open[-1]
		part = "text"
		if values.get("aria-hidden") == "true":
			part = "drawn"
		elif values.get("class") == "sr-only":
			part = "spoken"
		self.links[-1][part] += data


def same(text: str) -> str:
	return text


def anchors(readme: str) -> set[str]:
	"""The anchors GitHub gives the headings of a file: lower case, without punctuation, a hyphen for a space."""
	headings = re.findall(r"^#+ (.+)$", (ROOT / readme).read_text(encoding="utf-8"), re.MULTILINE)
	return {re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-") for heading in headings}


def test_the_block_names_the_installed_version_the_licence_the_warranty_and_the_other_projects():
	assert Block(about.render(same)).texts == [
		f"Stempelwerk {__version__}",
		"Stempelwerk is free software under the GNU Affero General Public License v3.0 or later "
		"(AGPL-3.0-or-later). Copyright the Stempelwerk contributors.",
		"No warranty. Stempelwerk creates Timesheets from the time entries of Kimai and submits none of them. "
		"Whoever submits a Timesheet checks it first.",
		"Kimai, Frappe and ERPNext are projects of their own; Stempelwerk is not affiliated with them.",
	]


def test_the_licence_and_the_authors_of_the_block_are_those_of_the_package():
	licence = Block(about.render(same)).texts[1]
	assert f"({project()['license']})" in licence
	(author,) = project()["authors"]
	assert author == {"name": "Stempelwerk contributors"}
	assert licence.endswith(f"Copyright the {author['name']}.")


@pytest.mark.parametrize("version", [None, "", "   "])
def test_the_block_says_so_when_the_version_cannot_be_read(version):
	assert Block(about.render(same, version=version)).texts[0] == "Stempelwerk (version unknown)"


def test_the_block_has_exactly_five_links():
	links = [(link["text"], link["href"]) for link in Block(about.render(same)).links]
	assert links == [
		("Source Code", "https://github.com/codeministry-io/stempelwerk"),
		("Documentation", "https://codeministry-io.github.io/stempelwerk/"),
		("Report a Problem", "https://github.com/codeministry-io/stempelwerk/issues"),
		("Disclaimer", "https://github.com/codeministry-io/stempelwerk/blob/main/README.md#disclaimer"),
		("Licence", "https://github.com/codeministry-io/stempelwerk/blob/main/LICENSE"),
	]


def test_the_links_are_those_of_the_package_and_of_the_readme():
	links = {link["text"]: link["href"] for link in Block(about.render(same)).links}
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
	(disclaimer,) = [
		link["href"]
		for link in Block(about.render(same, language=language)).links
		if link["text"] == "Disclaimer"
	]
	assert disclaimer == FILES + target


@pytest.mark.parametrize("language", ["en", "de"])
def test_every_link_into_the_repository_names_a_file_and_a_heading_that_exist(language):
	targets = [
		link["href"].removeprefix(FILES).partition("#")
		for link in Block(about.render(same, language=language)).links
		if link["href"].startswith(FILES)
	]
	assert len(targets) == 2
	for path, _hash, anchor in targets:
		assert (ROOT / path).is_file(), path
		assert not anchor or anchor in anchors(path), (path, anchor)


def test_a_link_opens_a_new_tab_that_cannot_reach_back_and_says_so_to_the_eye_and_to_a_screen_reader():
	for link in Block(about.render(same)).links:
		assert (link["target"], link["rel"]) == ("_blank", "noopener noreferrer"), link["text"]
		# The space keeps the sign off the label, and the words a screen reader says apart from it.
		assert (link["drawn"], link["spoken"]) == (" ↗", " (opens in a new tab)"), link["text"]


def test_the_block_draws_the_mark_of_the_sprite_and_loads_and_runs_nothing():
	html = about.render(same)
	block = Block(html)
	assert block.icons == ["#icon-stempelwerk-lg"]
	assert f'id="{block.icons[0].removeprefix("#")}"' in SPRITE.read_text(encoding="utf-8")
	assert not {"script", "img", "iframe", "link", "style", "form", "input"} & set(block.tags)
	assert "src=" not in html and "url(" not in html and not re.search(r"\son\w+=", html)


def test_the_block_keeps_its_distance_to_the_line_below_the_tab():
	# The desk gives an HTML field no margin, so the border of the card would lie on the border of its section.
	section = about.render(same).split(">", 1)[0]
	assert "margin: 0 0 var(--margin-md);" in section


def test_every_text_of_the_block_is_translated_and_none_is_taken_for_markup():
	asked = []

	def marked(text: str) -> str:
		asked.append(text)
		return f"<b>{text}</b> & more"

	html = about.render(marked, version="<i>1</i>")
	block = Block(html)

	assert "b" not in block.tags and "i" not in block.tags
	assert block.texts[0] == "Stempelwerk <i>1</i>"
	assert block.texts[1:] == [f"<b>{text}</b> & more" for text in asked if text.endswith(".")]
	assert [link["text"] for link in block.links] == [
		f"<b>{text}</b> & more"
		for text in ("Source Code", "Documentation", "Report a Problem", "Disclaimer", "Licence")
	]
	assert {link["spoken"] for link in block.links} == {" <b>(opens in a new tab)</b> & more"}


def test_the_block_names_no_channel_and_no_provider():
	html = about.render(same).lower()
	for word in ("community", "matrix", "discord", "support", "gmbh", "sponsor", "mailto:", "?ref="):
		assert word not in html, word
