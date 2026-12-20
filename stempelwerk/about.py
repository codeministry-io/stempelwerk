"""What Stempelwerk states about itself: its name, installed version, licence and repository, and the block "About
Stempelwerk" the settings form shows in its last tab. No Frappe import, so it is tested completely without a bench:
the controller of the settings hands in `frappe._` and the language of the user, the tests an identity.

Each text is written out in its own `_()` call, so the translation guard of the tests and Frappe's own extraction both
see it. The block is texts and addresses, never markup: the form script builds the elements and writes every text as
text, the translations too, which a site may change (show_about in stempelwerk_settings.js)."""

from collections.abc import Callable

from stempelwerk import __version__

type Translate = Callable[[str], str]

TITLE = "Stempelwerk"
# Read from the package rather than written again, so the version shown is the one flit and Frappe see.
VERSION = __version__
# The SPDX identifier of pyproject.toml; a test keeps the two equal.
LICENCE = "AGPL-3.0-or-later"
REPOSITORY = "https://github.com/codeministry-io/stempelwerk"
DOCUMENTATION = "https://codeministry-io.github.io/stempelwerk/"
# The readme with its section on the missing warranty; a test keeps both headings in place.
DISCLAIMER = "README.md#disclaimer"
DISCLAIMER_DE = "README.de.md#haftungsausschluss"
# The mark of the app in the sprite the desk inserts into every page (app_include_icons in hooks.py).
MARK = "#icon-stempelwerk-lg"


def title(version: str | None, _: Translate) -> str:
	"""The name of the app with its version.

	A missing or blank version is named as unknown: a bare title would read like a complete answer and hide that
	the installed version could not be read.
	"""
	version = (version or "").strip()
	# An early return rather than a conditional expression, so coverage measures both outcomes as a branch.
	if not version:
		return _("Stempelwerk (version unknown)")
	return f"{TITLE} {version}"


def lines(version: str | None = VERSION) -> tuple[str, str, str]:
	"""The title with the version, the licence and the repository, one line each."""
	return (title(version, str), LICENCE, REPOSITORY)


def links(_: Translate, language: str | None = "en") -> tuple[tuple[str, str], ...]:
	"""The five links as label and address. The disclaimer is the German one for every kind of German, such as
	"de-AT", and the English one for any other language of the desk."""
	german = (language or "").lower().replace("_", "-").partition("-")[0] == "de"
	return (
		(_("Source Code"), REPOSITORY),
		(_("Documentation"), DOCUMENTATION),
		(_("Report a Problem"), f"{REPOSITORY}/issues"),
		(_("Disclaimer"), f"{REPOSITORY}/blob/main/{DISCLAIMER_DE if german else DISCLAIMER}"),
		(_("Licence"), f"{REPOSITORY}/blob/main/LICENSE"),
	)


def block(_: Translate, version: str | None = VERSION, language: str | None = "en") -> dict:
	"""What the tab shows, in the language of `_`: the mark, the title, three sentences, the links and what is said
	about each of them."""
	return {
		"mark": MARK,
		"title": title(version, _),
		"sentences": [
			_(
				"Stempelwerk is free software under the GNU Affero General Public License v3.0 or later "
				"(AGPL-3.0-or-later). Copyright the Stempelwerk contributors."
			),
			_(
				"No warranty. Stempelwerk creates Timesheets from the time entries of Kimai and submits none of them. "
				"Whoever submits a Timesheet checks it first."
			),
			_(
				"Kimai, Frappe and ERPNext are projects of their own; Stempelwerk is not affiliated with them."
			),
		],
		"links": [{"label": label, "address": address} for label, address in links(_, language)],
		"new_tab": _("(opens in a new tab)"),
	}
