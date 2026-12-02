"""What Stempelwerk states about itself: its name, installed version, licence and repository, and the short lines
the about block of the workspace shows. No Frappe import, so it is tested completely without a bench."""

from stempelwerk import __version__

TITLE = "Stempelwerk"
# Read from the package rather than written again, so the version shown is the one flit and Frappe see.
VERSION = __version__
# The SPDX identifier of pyproject.toml; a test keeps the two equal.
LICENCE = "AGPL-3.0-or-later"
REPOSITORY = "https://github.com/codeministry-io/stempelwerk"


def lines(version: str | None = VERSION) -> tuple[str, str, str]:
	"""The title with the version, the licence and the repository, one line each.

	A missing or blank version is named as unknown: a bare title would read like a complete answer and hide that
	the installed version could not be read.
	"""
	version = (version or "").strip()
	# An early return rather than a conditional expression, so coverage measures both outcomes as a branch.
	if not version:
		return (f"{TITLE} (version unknown)", LICENCE, REPOSITORY)
	return (f"{TITLE} {version}", LICENCE, REPOSITORY)
