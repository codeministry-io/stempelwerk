# Development

How the code is laid out and how each check runs. The steps of a contribution, the commit rules and the guard rails
are in [CONTRIBUTING.md](https://github.com/codeministry-io/stempelwerk/blob/main/CONTRIBUTING.md) and [AGENTS.md](https://github.com/codeministry-io/stempelwerk/blob/main/AGENTS.md) and are not repeated here.

## Layers

1. **Pure modules, without a Frappe import.** Every decision that can be made without a site: the Kimai client and
   the reading of entries (`stempelwerk/kimai/client.py`, `records.py`), what a fetch does with an entry and what
   its result holds (`fetch_rules.py`, `fetch_result.py`), the export mark (`export_rules.py`), the messages
   (`messages.py`), the mapping (`stempelwerk/mapping/rules.py`), the overview (`stempelwerk/overview/rules.py`),
   the rules of a connection's values (`stempelwerk/settings_rules.py`), the keys that tell two connections, two
   Kimais and their entries apart (`stempelwerk/keys.py`), the fields on Timesheet and on Project
   (`stempelwerk/timesheet_fields.py`, `project_fields.py`), the contract of the page (`stempelwerk/api_contract.py`),
   `stempelwerk/about.py`, and of the master data sync its rules, those of the period, the
   hours and the numbers of a project, its result and the rules of the reconciliation (`stempelwerk/sync/rules.py`,
   `project_fields.py`, `result.py`, `reconcile_rules.py`). The list that
   counts is `[tool.coverage.run] source` in `pyproject.toml`.
2. **The thin Frappe layer.** It reads and writes the site and calls the pure modules: the `site.py` modules in
   `kimai/`, `mapping/` and `overview/`, the fetch (`stempelwerk/kimai/fetch.py`), the export mark on the site
   (`stempelwerk/kimai/export.py`), the hook of a deleted Timesheet (`stempelwerk/timesheet_events.py`), the companies a
   user may see (`stempelwerk/companies.py`), the customers a company may not use
   (`stempelwerk/company_restriction.py`), the search of the link fields (`stempelwerk/search.py`), the language of the
   background jobs (`stempelwerk/jobs.py`), the hooks, the run, the releases and the reconciliation of the master data
   sync and the reading and the plan of the project fields (`stempelwerk/sync/hooks.py`, `run.py`, `release.py`,
   `reconcile.py`, `project_sources.py`, `project_fields_plan.py`, which import Frappe only inside their functions), the
   migration (`stempelwerk/patches/`), the DocType controllers, the hooks, the installer
   (`stempelwerk/install.py`), the functions callers use without the page (`stempelwerk/operations.py`) and the
   whitelisted methods of the page (`stempelwerk/api.py`). `operations.py` itself imports neither Frappe nor `api.py`;
   the `site.py` modules import Frappe only inside their functions.
3. **The page.** The desk page `stempelwerk-import` is a document with a short script and a style under
   `stempelwerk/stempelwerk/page/stempelwerk_import/`: the script makes the frame of the page, names the brand mark
   before the title and hands the element and the page object to the bundle. The interface is a set of Vue
   components under `stempelwerk/public/js/import/`, built by Frappe's own build from `import.bundle.js`. The
   decisions of each component live in a plain module beside it (the route, the store, the keyboard, the menu, the
   states and one per component), so they are tested without a DOM. What the page shows is described in
   [overview.md](overview.md#what-the-page-shows).

`stempelwerk/tests/test_boundary.py` reads the syntax tree of every module and fails when a pure module imports
Frappe or a module of the Frappe layer.

## Checks

### Pre-commit

```sh
python3.14 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pre-commit run --all-files
```

The hooks of `.pre-commit-config.yaml`: whitespace, line endings, JSON, TOML and YAML syntax, private keys, no commit
to `main`, and `ruff` for lint and format with the settings in `pyproject.toml`.

### Tests without a bench

```sh
.venv/bin/python -m pytest --cov
```

Runs the tests that `testpaths` in `pyproject.toml` lists, and fails below 100 % line and branch coverage of the
pure modules. These tests need neither Frappe nor a network.

### The harness of the page

`stempelwerk/tests/page_harness/` checks the import overview, the dashboard and the form
of a connection without a bench. It is development tooling: the app
does not import it and Frappe does not build it. Its `README.md` lists every file; in short:

- `contract.json` is a copy of `stempelwerk.api_contract.describe()`, which the tests of the harness hold the page
  to; `stempelwerk/tests/test_page_harness.py` holds the copy to the contract itself, without bun.
- `*.test.js` are unit tests of the page's plain modules and render each component to HTML with Vue's server
  renderer and a stand-in store; `fixtures.js` holds invented example answers in the shapes of the contract.
- `build.mjs` compiles and bundles the page the way Frappe's build does and checks what the bundle defines.
- `index.html`, `desk.js` and `serve.mjs` show the compiled bundle in a browser on a stand-in desk that answers
  from the fixtures, keeps what a mapping and a fetch change, and draws the head of the page with the app's own
  icon sprite and page style.
- `fetch_desk_css.mjs` reads the desk's real stylesheet and the faces of its font out of Frappe's official image,
  pinned by digest, into `.cache/`; `shoot.mjs` drives the page in the Chromium of the machine. Neither `.cache/`
  nor `shots/` is committed.

With [bun](https://bun.sh) 1.4.4:

```sh
cd stempelwerk/tests/page_harness
bun install --frozen-lockfile
bun test                                        # the unit tests, with coverage
bun build.mjs                                   # the build check
bun fetch_desk_css.mjs                          # once: the desk's stylesheet into .cache/ (needs docker)
CHROMIUM=/usr/bin/google-chrome bun shoot.mjs   # the browser run: screenshots and the keyboard walk into shots/
```

`bun test` fails below 100 % of lines and functions of the page's plain modules (`bunfig.toml`); the components
themselves are rendered, not counted. `bun build.mjs && bun serve.mjs` serves the harness on
`http://127.0.0.1:8137/` to look at the page in a browser. esbuild and Vue are pinned to the versions Frappe
v16.61.0 builds with.

The browser run takes every scenario of `fixtures.js` at 390, 820 and 1440 pixels in the light and the dark theme,
in German, as a screenshot, and walks the page with the keyboard alone at each width in both themes
(`shots/keyboard.md`). It fails on a console error, a failed request, horizontal overflow at 390 pixels, a touch
target under 44 pixels below 1200, a flaw of the look it can measure (a dot that is not round, a pill cut by its
cell, a fetch status of more than two lines, a date over two lines, a line cut without a title that says it whole)
and on a step of the walk that does not land where it should with a focus ring that stands out from its ground.
`bun shoot.mjs --check` runs the checks without screenshots and without the desk's stylesheet. The run proves the
page on a stand-in desk, not inside a running desk.

In CI, the workflow `.github/workflows/app.yml` runs the unit tests and the build check in the job "Import
overview without bench" and the browser run in the job "Import overview in a browser", which keeps `shots/` as an
artifact.

### Tests with a bench

Every other `test_*.py` under `stempelwerk/tests/` needs a site with Frappe 16 and ERPNext 16. The steps are in
[CONTRIBUTING.md](https://github.com/codeministry-io/stempelwerk/blob/main/CONTRIBUTING.md#local-checks); use a site made for testing, because the tests create and delete
records.

### CI

| Workflow | Job | What it proves |
|---|---|---|
| `.github/workflows/linters.yml` | pre-commit | the hooks pass on every file |
| | Workflow audit (zizmor) | the workflows have no finding of zizmor at severity low or above |
| `.github/workflows/app.yml` | Tests without bench | the pure modules pass their tests at 100 % coverage |
| | Semgrep | the app passes the Frappe semgrep rules and the Python correctness rules, at pinned commits, run locally |
| | Frappe site (ERPNext 16) | on a fresh site with Frappe v16.68.0, ERPNext v16.64.1 and MariaDB: the app installs; a second migrate changes nothing the app owns on stock DocTypes; the assets build; the tests with a bench pass; everything the app puts on a site is present (`check_the_site_with_the_app`); after `bench uninstall-app` all of it is gone (`check_the_site_without_the_app`) and the site still migrates. On a second site, "Migrate a site of v0.3.0" (`stempelwerk/tests/ci_migration.py`): filled by the code of 0.3.0, it is migrated twice, the second time without a change, and a fetch and a sync against the same rebuilt Kimai import nothing twice, remove no Timesheet and hide nothing |
| `.github/workflows/release.yml` | | runs both workflows above on a tagged commit before it drafts a release |

The presence and absence checks read one list of kinds in `stempelwerk/tests/ci.py`: DocTypes and their tables,
custom fields and property setters, the module's records, the passwords of the connections, user settings of the app's
views, the naming series, the scheduled jobs, the dock entry, and the traces Frappe keeps of deleted records. Before
the removal the presence step makes one invented example of each kind that exists only once the app was used, so the
removal has something to remove.

## The rebuilt Kimai

`stempelwerk/tests/fake_kimai.py` is an in-memory Kimai 2.74.0, with the period, the hours and the numbers of a
project as 2.78.0 treats them, that plugs into `KimaiClient` as its transport and never opens a socket. It serves the
routes the app calls, with the query requirements, paging, time zones, permissions, error bodies and export toggle of
Kimai's source, each with the file and line it follows; what it could not check it says. It can take a permission
away, fail the next request, change an entry between two pages or toggle a mark in between.
`stempelwerk/tests/test_fake_kimai.py` checks the fake itself. Every test that talks to Kimai uses this one fake. Its
assumptions are collected in [kimai.md](kimai.md); none is confirmed one by one against a running Kimai.

## Test first

The rule is in [CONTRIBUTING.md](https://github.com/codeministry-io/stempelwerk/blob/main/CONTRIBUTING.md) and the repository's `CLAUDE.md`: first a commit with the
failing test, then the commit that makes it pass, and no test is weakened, skipped or deleted to get green. Each
`stempelwerk/tests/test_<topic>.py` stands beside the module it tests, and the history of the repository shows each
test commit before its implementation commit.

## Translations

Texts of the user interface are English in the source, `_()` in Python and `__()` in JavaScript, with a German row in
`stempelwerk/translations/de.csv`. `stempelwerk/tests/test_translations.py` checks in both directions: every text of
the app has its row, and every row belongs to a text that still exists. `stempelwerk/tests/translation_sources.py`
collects the texts from Python, JavaScript, Vue, the DocType files and the field definitions,
reading them as source without running the modules.

## The page held to the Python contract

`stempelwerk/api_contract.py` names every method of the page with its verb and arguments, the keys of its answer,
the limits and the codes of a refusal; `stempelwerk/api.py` has one whitelisted method per entry, and
`describe()` gives all of it as plain values for a tool that does not read Python. Both sides are held to it:

- `stempelwerk/tests/test_api_contract.py` checks the contract itself without a bench;
  `stempelwerk/tests/test_api_access.py` checks on a site that the module holds exactly the methods of the
  contract and that each refuses the wrong verb, a guest and a user without a role of the page, and
  `test_api_interface.py` that a refusal leaves its code in the response;
- `stempelwerk/tests/test_boundary.py` checks that every whitelisted method names one verb, starts with
  `check_access` and calls its namesake in `operations.py`;
- `stempelwerk/tests/test_page_harness.py` holds the harness's copy of the contract to it, and the tests of the
  harness hold the page to that copy.

## The removed invoicing

Version 0.1.0 created invoice drafts; the app no longer does. Two tests keep it that way:
`stempelwerk/tests/test_no_invoicing.py` checks on a site that fetch, mapping and the calls of the page read and
write no Sales Invoice and that no hook or field of the app concerns one, and `stempelwerk/tests/test_app_files.py`
checks without a bench that no file of the app names the removed parts.

## The screenshots

The pictures under `docs/screenshots/` show the app in ERPNext on a throwaway site in English, with the entries of the
in-memory Kimai of the tests. Take them again when a page they show changes, and only ever with invented data.

## The diagrams

GitHub Pages serves the folder `docs/` as the documentation site, with `docs/index.md` as its start page and
`docs/_config.yml` as its settings. `docs/_layouts/default.html` heads every page with the logo, a copy of the one
of the app in `docs/stempelwerk-logo.svg` that a test keeps equal; every page and diagram added there is linked from the start page.

`docs/architecture.html`, `docs/entry-lifecycle.html` and `docs/import-sequence.html` are generated from the
`.archify.json` files beside them with the diagram tool archify, and each `.svg` is exported
from its HTML page. The JSON files are the sources: change them, never the generated files. Each node names the
lines of the code it stands for, so a diagram is rendered again when those move.

```sh
node <archify>/bin/archify.mjs finalize architecture docs/architecture.archify.json docs/architecture.html --repo-root . --quality showcase --no-update-notice --json
node <archify>/bin/export-svg.mjs docs/architecture.html docs/architecture.svg
```

The other two are rendered the same way, with `lifecycle` and `sequence` as the type.
`export-svg.mjs` does not overwrite an existing file, so remove the old `.svg` first.
