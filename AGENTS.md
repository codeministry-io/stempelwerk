# Notes for coding agents and contributors

This file is the entry point for anyone who changes Stempelwerk, a person or a coding agent. The same rules apply to
both; [CONTRIBUTING.md](CONTRIBUTING.md) describes how a contribution reaches the repository, and the person who
opens a pull request answers for every line in it.

> **Stempelwerk has little use behind it.** Version 0.4.0 was the first to run against a real Kimai, on a single
> productive site; no assumption about Kimai is confirmed one by one yet (`docs/kimai.md`).

## What Stempelwerk is

Stempelwerk is a Frappe app for Frappe 16 and ERPNext 16. It fetches finished time entries from
[Kimai](https://www.kimai.org) through Kimai's REST API, keeps each one as an ERPNext Timesheet and marks it as exported
in Kimai once it is stored. A page of its own, the import overview, shows the imported entries and the ones that still
lack a mapping. The app creates no invoice: a person bills a Timesheet with ERPNext's own means. Each company has a
Kimai Connection of its own, and several may share one Kimai. The master data sync, shipped switched off, goes the other
way: it creates, renames and hides the released customers, projects and activity types of ERPNext in Kimai and maps
them, and never deletes there (`docs/sync.md`).

## How the repository is laid out

- **Pure modules, without a Frappe import.** `stempelwerk/kimai/` holds the HTTP client for Kimai (`client.py`,
  standard library only, the network behind a transport), the reading of a time entry into fixed values
  (`records.py`), what a fetch does with an entry (`fetch_rules.py`), the result of a fetch (`fetch_result.py`), the
  decisions about the export mark (`export_rules.py`) and the messages (`messages.py`). `stempelwerk/mapping/rules.py`
  maps a Kimai entry to customer, project, activity type and employee. `stempelwerk/overview/rules.py` decides which
  Timesheets a request of the overview means and how their stored values read as states and totals.
  `stempelwerk/sync/` holds the pure half of the master data sync: what is sent per kind and what a run does with a
  note (`rules.py`), the period, the hours and the numbers of a project (`project_fields.py`), the result of a run
  (`result.py`) and the plan of the reconciliation (`reconcile_rules.py`). At the top level sit `about.py`,
  `api_contract.py` (what each method of the page accepts and answers), `keys.py` (the keys that tell connections,
  Kimais and entries apart), `settings_rules.py` (the values of a connection), `timesheet_fields.py` (the fields on
  Timesheet) and `project_fields.py` (those on Project). Every module listed under `[tool.coverage.run] source` in
  `pyproject.toml` is tested with plain pytest, without a bench, at 100 % line and branch coverage.
- **The Frappe layer.** The DocTypes live under `stempelwerk/stempelwerk/doctype/`: `Kimai Connection`, one per
  company (the Kimai address, the encrypted API token, the fetch settings, the two switches for what the app changes
  on a time entry in Kimai, and the switches of the master data sync), with `Kimai Connection Customer`, `Stempelwerk
  Release` (a record released for a connection), `Kimai Mapping`, `Kimai Fetch Log` with `Kimai Fetch Log Detail`,
  `Kimai Sync Item` (the note of a record that waits for Kimai) and `Kimai Sync Log` with `Kimai Sync Log Detail`.
  `Stempelwerk Settings` is left from 0.3.0 for one version and read by the migration alone.
  `stempelwerk/companies.py` says which companies the session user may see, and `stempelwerk/patches/` holds the
  migration. `stempelwerk/install.py` is the one place that writes outside the app's own DocTypes: it creates the
  custom fields of the registry on install and migrate, removes on migrate what a former version left, and removes the
  fields, the menu remnants and the copies of deleted documents on uninstall. `stempelwerk/kimai/fetch.py` is the
  fetch as the site runs it, `stempelwerk/kimai/export.py` sets the export mark after the import and takes it back,
  and `stempelwerk/timesheet_events.py` is the `on_trash` hook of Timesheet that asks for the release.
  `stempelwerk/sync/hooks.py` notes a saved, renamed or deleted Customer, Project or Activity Type, and the projects
  of a changed Sales Order, and never calls Kimai, `stempelwerk/sync/run.py` is the run that sends the notes,
  `stempelwerk/sync/release.py` releases records and withdraws that, `stempelwerk/sync/reconcile.py` carries out the
  reconciliation, `stempelwerk/sync/project_sources.py` reads the period, the hours and the numbers of the projects
  and `stempelwerk/sync/project_fields_plan.py` shows what they change in Kimai and switches them on for that plan;
  all six import Frappe only inside their functions. `stempelwerk/jobs.py` gives the background jobs the language of
  the site. `stempelwerk/api.py` holds the whitelisted methods of the page, the three of the master data sync and the
  three of the project fields that the form of a connection calls, and the three of the releases that the lists and
  forms call; `stempelwerk/operations.py` holds their plain counterparts for callers without the page. The `site.py`
  modules in `kimai/`, `mapping/` and `overview/` connect the pure modules to a site and import Frappe only inside
  their functions. The workspace, the sidebar and the entry on the rail of the desk are files under
  `stempelwerk/stempelwerk/workspace/`, `stempelwerk/stempelwerk/sidebar/` and `stempelwerk/dock/`.
- **The page.** The import overview is the desk page `stempelwerk-import`. Its document, a short script and a
  style lie under `stempelwerk/stempelwerk/page/stempelwerk_import/`; the script makes the frame of the page, names
  the brand mark before the title and hands over to the bundle `stempelwerk/public/js/import/import.bundle.js`,
  which Frappe's own build makes from the Vue components and plain modules beside it. The bundle alone writes the
  address of the page and fills the menu of its head. `stempelwerk/tests/page_harness/` tests the plain modules at
  100 % of lines and functions with bun, renders the components, checks the build and drives the page in a browser
  on a stand-in desk; its `README.md` lists the files and the commands, and the workflow runs it in the jobs
  "Import overview without bench" and "Import overview in a browser".
- **Tests with a bench.** Every other `test_*.py` under `stempelwerk/tests/` needs a site. The workflow
  `.github/workflows/app.yml` builds a bench with Frappe and ERPNext at a pinned release tag, installs the app,
  migrates twice, runs `bench --site test_site run-tests --app stempelwerk`, removes the app and checks with
  `stempelwerk/tests/ci.py` that the site holds nothing of it any more.
- **The import boundary.** `stempelwerk/tests/test_boundary.py` reads the syntax tree of every module: a pure module
  imports neither `frappe` nor `erpnext`, the app imports only the standard library, Frappe, ERPNext and itself, a
  Frappe-layer module inside a package of pure modules imports Frappe only inside its functions, and every
  whitelisted method names exactly one HTTP verb, starts with `check_access` and calls its namesake in
  `operations.py`.
- **The translation guard.** `stempelwerk/tests/test_translations.py` checks in both directions that every text of
  the user interface has its row in `stempelwerk/translations/de.csv` and every row there belongs to a text of the
  source. `stempelwerk/tests/translation_sources.py` decides what counts as a text, following Frappe's own
  extraction.
- **The fake Kimai.** `stempelwerk/tests/fake_kimai.py` is an in-memory Kimai 2.74.0, with the period, the hours
  and the numbers of a project as 2.78.0 treats them, that plugs into `KimaiClient` as its transport and never opens a
  socket. Every test that talks to Kimai uses it, and
  `stempelwerk/tests/test_fake_kimai.py` proves it against the real client and parser. Each behaviour names the
  place in the Kimai source it follows.

## Guard rails

1. **Test first, visible in the history.** First a commit with the failing test, then the commit that makes it
   pass. No test is weakened, skipped or deleted to get green. The pure modules stay at 100 % line and branch
   coverage; `fail_under = 100` in `pyproject.toml` enforces it.
2. **Fail closed.** An entry that cannot be read with certainty is not imported, only counted and reported. An
   entry that cannot be mapped with certainty is imported as unmapped, with the missing part as its reason. A value
   that could mean two things is refused, not guessed.
3. **The app creates no invoice.** It never creates, changes, submits or reads a Sales Invoice; billing a Timesheet
   stays with a person and ERPNext. `stempelwerk/tests/test_no_invoicing.py` and `test_app_files.py` hold that.
4. **Kimai is changed in two ways only, each behind its switches.** The export mark of an entry is set after its
   Timesheet is stored and committed, and taken back when that Timesheet is deleted. The master data sync creates,
   renames, moves, hides and shows a customer, a project or an activity of Kimai for a record of ERPNext; it never calls
   Kimai inside a save and never deletes anything there, and it creates nothing before it looked for a free record of
   the same name. It sends only what is released for the connection, and nothing goes along with another record. The
   period, the hours and the numbers of a project go only for a group a person switched on after confirming the plan of
   what it changes; a project released later follows without a plan. With the mark and every kind of the sync switched
   off, the app sends no request that changes anything in Kimai. Kimai cannot be rolled back, so no mark is set for a
   Timesheet that is not durably stored. `stempelwerk/tests/test_export_off_no_writes.py`, `test_sync_switch.py`,
   `test_sync_never_deletes.py`, `test_sync_no_duplicates.py`, `test_release_strict.py` and
   `test_project_field_switches.py` hold that.
5. **Connections stay apart.** Code that reads or writes a row of the app names the company of its connection, a Kimai
   id is never used without it, and a Timesheet belongs to the company of its connection.
   `stempelwerk/tests/test_connection_access.py` and `test_connection_isolation.py` hold that.
6. **Exact durations.** A duration is a whole number of seconds and stays an integer until it becomes the hours of
   a Timesheet row (`fetch_rules.hours_of`); the exact seconds are kept in the Kimai references. The overview adds
   hours as decimals, as the database sums them.
7. **No real data.** No real customer, employee, project, time entry, host name or company in code, tests,
   fixtures, logs, issues, commits or pull requests. Test data is invented; addresses use `example.com`.
8. **No secrets, and the token never in a log.** An agent never asks for, reads or stores a token of a real system.
   The Kimai API token leaves `stempelwerk/kimai/client.py` only in the Authorization header: it is masked in every
   `repr`, never part of a message and cut out of every detail meant for a log. The client accepts only `https://`
   (plain `http://` only for a Kimai on the same machine) and follows no redirect.
9. **One pull request, one topic,** with its documentation in the same pull request. Small steps.
10. **Nothing unreviewed on `main`.** Changes reach `main` only through a pull request that a person reviews and
   merges, with green CI. Never push to `main`, merge, force-push, set a tag or change the visibility of the
   repository. The pre-commit hook `no-commit-to-branch` refuses local commits on `main`.
11. **Pinned dependencies and actions.** Every tool is pinned exactly (`requirements-dev.txt`, the `rev` of each hook
   in `.pre-commit-config.yaml`, the versions installed in the workflows); every action by commit SHA with its
   version as a comment; Frappe, ERPNext and the semgrep rules in CI at a fixed tag or commit. A new dependency
   needs a reason in the pull request.
12. **Sources, not memory.** Every assumption about the Kimai API or about Frappe and ERPNext is backed by their
    documentation or their source at a named version, such as Kimai 2.78.0 or Frappe v16.68.0. The evidence is
    written down under `docs/` (`docs/kimai.md` for the Kimai API) and named in the docstring or comment next to
    the code that relies on it, as in `stempelwerk/kimai/client.py` and `stempelwerk/tests/fake_kimai.py`. Where
    something could not be checked, the comment says so.
13. **English in code and documentation.** Code, comments, commits, documentation, issues and pull requests are in
    English. Texts of the user interface are English in the source, each with a German row in
    `stempelwerk/translations/de.csv`.
14. **No mention of AI tools.** Code, documentation, commits and pull requests name no AI tool, coding agent or
    assistant that worked on a change, not in a footer either.
15. **Nothing individual in a tracked file.** The repository is public: no person, customer, machine or private
    repository appears in it.

## Recurring tasks

- **Add a pure module.** Write the test `stempelwerk/tests/test_<topic>.py` first and add it to `testpaths` under
  `[tool.pytest.ini_options]` in `pyproject.toml`; without that entry plain pytest never collects it. Then the
  module, and its dotted name in `source` under `[tool.coverage.run]`. From then on `test_boundary.py` holds it to
  the rules of a pure module, and the coverage gate to 100 %.
- **Change the page.** Write the test in `stempelwerk/tests/page_harness/` first: a decision belongs in the plain
  module beside its component and is tested there, what a component shows in a state is asserted on its rendered
  HTML, and what only a browser shows is a check or a step of `shoot.mjs`. Then `bun test`, `bun build.mjs` and
  the browser run, as `docs/development.md` describes. When the contract of the page changes, write
  `contract.json` again from `stempelwerk.api_contract.describe()`; `stempelwerk/tests/test_page_harness.py` holds
  the copy to the contract.
- **Add a text of the user interface.** Write it in English in the source: `_()` in Python, `__()` in JavaScript, a
  label or description in a DocType JSON or a field definition. Add its row `English,German` to
  `stempelwerk/translations/de.csv`. A name that stays the same in German still gets a row with both columns equal.
  `python -m pytest stempelwerk/tests/test_translations.py` shows what is missing or left over.
- **Add a field on Timesheet.** Test it in `stempelwerk/tests/test_timesheet_fields.py`, and what a site makes of it
  in `stempelwerk/tests/test_timesheet_fields_site.py`. Add the definition to `_FIELDS` in
  `stempelwerk/timesheet_fields.py`, with a fieldname that begins with `stempelwerk_` (`install.PREFIX`); `FIELDS`
  chains each field after the one before it. Add the German rows for its label and description.
  `install.CUSTOM_FIELDS` registers the module, so install, migrate and uninstall handle the field without further
  code. A field on another stock DocType gets a pure module of its own and an entry in `install.CUSTOM_FIELDS`.
- **Add a DocType.** Create it in the module `Stempelwerk` under `stempelwerk/stempelwerk/doctype/<name>/`, with a
  test with a bench and German rows for its name, labels and descriptions. `bench uninstall-app` removes what links
  to the module, and `stempelwerk/tests/ci.py` checks the site afterwards. What Frappe leaves behind has to be
  removed in `install.after_uninstall` and checked in `ci.py`: the DocType gets its entry in `install.DOCTYPES`,
  by which `remove_traces` takes the records other DocTypes keep about it (and in `install.SINGLES` when it is a
  single); for a naming series, its counters in the table `Series`, as `remove_fetch_log_traces` does for the fetch
  log.
- **Add a call to the Kimai API.** First the evidence: the controller and voter in the Kimai source at the tag the
  client is built against, named in the docstring of the new method. Then the test in
  `stempelwerk/tests/test_kimai_client.py` against a fake transport, the method in `stempelwerk/kimai/client.py`,
  and the answer in `stempelwerk/tests/fake_kimai.py` with its own test in `stempelwerk/tests/test_fake_kimai.py`.
  A new `ErrorCode` needs its text in `stempelwerk/kimai/messages.py` and a German row; `test_kimai_messages.py`
  refuses a code without one.
