# Development

How the code is laid out and how each check runs. The steps of a contribution, the commit rules and the guard rails
are in [CONTRIBUTING.md](../CONTRIBUTING.md) and [AGENTS.md](../AGENTS.md) and are not repeated here.

## Layers

1. **Pure modules, without a Frappe import.** Every decision that can be made without a site: the Kimai client and
   the reading of entries (`stempelwerk/kimai/client.py`, `records.py`, `fetch_rules.py`, `fetch_result.py`,
   `messages.py`), the mapping (`stempelwerk/mapping/rules.py`), rounding, grouping, preview, draft plan, report,
   runs and export mark (`stempelwerk/billing/rounding.py`, `grouping.py`, `preview.py`, `open_entries.py`,
   `draft_plan.py`, `report.py`, `run_rules.py`, `batch_rules.py`, `export_rules.py`), the settings rules
   (`stempelwerk/settings_rules.py`), the fields on stock DocTypes (`stempelwerk/timesheet_fields.py`,
   `stempelwerk/invoice_fields.py`) and the contract of the page (`stempelwerk/api_contract.py`). The list that
   counts is `[tool.coverage.run] source` in `pyproject.toml`.
2. **The thin Frappe layer.** It reads and writes the site and calls the pure modules: the `site.py` modules, the
   fetch (`stempelwerk/kimai/fetch.py`), drafts, batch, export and report on the site
   (`stempelwerk/billing/drafts.py`, `batch.py`, `export.py`, `report_site.py`), the DocType controllers, the hooks,
   the installer (`stempelwerk/install.py`), the functions callers use without the page (`stempelwerk/operations.py`)
   and the whitelisted methods of the page (`stempelwerk/api.py`).
3. **The page.** Vue components under `stempelwerk/public/js/billing/`, built by Frappe's own build from
   `billing.bundle.js`. The decisions of each component live in a plain module beside it (`customer_list.js`,
   `entry_list.js`, `summary_bar.js` and so on), so they are tested without a DOM.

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

With bun, as `stempelwerk/tests/billing_harness/README.md` describes:

```sh
cd stempelwerk/tests/billing_harness
bun install --frozen-lockfile
bun test
bun build.mjs
```

`bun test` runs the unit tests of the page's modules and renders each component and layout to HTML with Vue's
server renderer, with 100 % of lines and functions of the page's modules; `bun build.mjs` compiles and bundles the
page and checks what the bundle defines. esbuild and Vue are pinned to the versions Frappe v16.61.0 builds with. No
CI job runs the harness today; it runs locally.

### Tests with a bench

Every other `test_*.py` under `stempelwerk/tests/` needs a site with Frappe 16 and ERPNext 16. The steps are in
[CONTRIBUTING.md](../CONTRIBUTING.md#local-checks); use a site made for testing, because the tests create and delete
records.

### CI

| Workflow | Job | What it proves |
|---|---|---|
| `.github/workflows/linters.yml` | pre-commit | the hooks pass on every file |
| | Workflow audit (zizmor) | the workflows have no finding of zizmor at severity low or above |
| `.github/workflows/app.yml` | Tests without bench | the pure modules pass their tests at 100 % coverage |
| | Semgrep | the app passes the Frappe semgrep rules and the Python correctness rules, at pinned commits, run locally |
| | Frappe site (ERPNext 16) | on a fresh site with Frappe and ERPNext v16.61.0, MariaDB and wkhtmltopdf: the app installs; a second migrate changes nothing the app owns on stock DocTypes; the assets build; the tests with a bench pass; everything the app puts on a site is present (`check_the_site_with_the_app`); after `bench uninstall-app` all of it is gone (`check_the_site_without_the_app`) and the site still migrates |
| `.github/workflows/release.yml` | | runs both workflows above on a tagged commit before it drafts a release |

The presence and absence checks read one list of kinds in `stempelwerk/tests/ci.py`: DocTypes and their tables,
custom fields and property setters, the module's records, the password of the settings, user settings of the app's
views, the naming series, the scheduled job, the dock entry, and the traces Frappe keeps of deleted records. Before
the removal the presence step makes one invented example of each kind that exists only once the app was used, so the
removal has something to remove.

## The rebuilt Kimai

`stempelwerk/tests/fake_kimai.py` is an in-memory Kimai 2.74.0 that plugs into `KimaiClient` as its transport and
never opens a socket. It serves the routes the app calls, with the query requirements, paging, time zones,
permissions, error bodies and export toggle of Kimai's source, each with the file and line it follows; what it could
not check it says. It can take a permission away, fail the next request, change an entry between two pages or toggle
a mark in between. `stempelwerk/tests/test_fake_kimai.py` checks the fake itself. Every test that talks to Kimai
uses this one fake. Its assumptions are collected in [kimai.md](kimai.md); none is confirmed against a running Kimai.

## Test first

The rule is in [CONTRIBUTING.md](../CONTRIBUTING.md) and the repository's `CLAUDE.md`: first a commit with the
failing test, then the commit that makes it pass, and no test is weakened, skipped or deleted to get green. Each
`stempelwerk/tests/test_<topic>.py` stands beside the module it tests, and the history of the repository shows each
test commit before its implementation commit.

## Translations

Texts of the user interface are English in the source, `_()` in Python and `__()` in JavaScript, with a German row in
`stempelwerk/translations/de.csv`. `stempelwerk/tests/test_translations.py` checks in both directions: every text of
the app has its row, and every row belongs to a text that still exists. `stempelwerk/tests/translation_sources.py`
collects the texts from Python, JavaScript, Vue, the DocType files, the Print Format and the field definitions,
reading them as source without running the modules.

## The page held to the Python contract

`stempelwerk/api_contract.py` names every method of the page with its verb and arguments, the limits and the codes
of a refusal; `stempelwerk/api.py` has one whitelisted method per entry. Both sides are held to it:

- `stempelwerk/tests/test_api_contract.py` and `test_api_interface.py` check the server side;
- `stempelwerk/tests/test_billing_page_contract.py` reads the page's files as text and holds `api.js` to the
  contract, checks that every text of the page has its German row, that the page uses only the desk's custom
  properties and no colour or browser storage of its own, and that the harness stays pinned;
- `server_contract.test.js` and `contract_components.test.js` in the harness check the page's side of the same
  answers.
