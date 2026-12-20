"""What Stempelwerk states about itself: its name, installed version, licence and repository, and the block "About
Stempelwerk" the settings form shows in its last tab. No Frappe import, so it is tested completely without a bench:
the controller of the settings hands in `frappe._` and the language of the user, the tests an identity.

Each text is written out in its own `_()` call, so the translation guard of the tests and Frappe's own extraction both
see it. Every value that enters the markup is escaped, the translations too, which a site may change. The block loads
nothing: its links are followed by a person, in a tab that cannot reach back to the desk."""

from collections.abc import Callable
from html import escape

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


def render(_: Translate, version: str | None = VERSION, language: str | None = "en") -> str:
	"""The block as markup in the language of `_`, with the colours and the spacing of the desk."""
	sentences = (
		_(
			"Stempelwerk is free software under the GNU Affero General Public License v3.0 or later "
			"(AGPL-3.0-or-later). Copyright the Stempelwerk contributors."
		),
		_(
			"No warranty. Stempelwerk creates Timesheets from the time entries of Kimai and submits none of them. "
			"Whoever submits a Timesheet checks it first."
		),
		_("Kimai, Frappe and ERPNext are projects of their own; Stempelwerk is not affiliated with them."),
	)
	new_tab = _("(opens in a new tab)")
	paragraphs = "".join(f'<p style="margin: 0 0 8px;">{escape(sentence)}</p>' for sentence in sentences)
	items = "".join(_item(label, address, new_tab) for label, address in links(_, language))
	return (
		'<section class="stempelwerk-about" aria-labelledby="stempelwerk-about-title" style="max-width: 720px; '
		"margin: 0 0 var(--margin-md); "
		"padding: var(--padding-lg); border: 1px solid var(--border-color); "
		'border-radius: var(--border-radius-lg); background: var(--card-bg); color: var(--text-color);">'
		'<h2 id="stempelwerk-about-title" style="display: flex; align-items: center; gap: 8px; margin: 0 0 8px; '
		'font-size: var(--text-lg); font-weight: 600;">'
		f'<svg width="20" height="20" aria-hidden="true" style="flex: none;"><use href="{MARK}"></use></svg>'
		f"<span>{escape(title(version, _))}</span></h2>"
		f"{paragraphs}"
		'<ul style="display: flex; flex-wrap: wrap; gap: 6px 18px; margin: var(--margin-md) 0 0; '
		'padding: var(--padding-md) 0 0; border-top: 1px solid var(--border-color); list-style: none;">'
		f"{items}</ul></section>"
	)


def _item(label: str, address: str, new_tab: str) -> str:
	return (
		f'<li><a href="{escape(address)}" target="_blank" rel="noopener noreferrer" style="font-weight: 600;">{escape(label)}'
		f'<span aria-hidden="true"> ↗</span><span class="sr-only"> {escape(new_tab)}</span></a></li>'
	)
