# Notes for coding agents and contributors

This file is the entry point for anyone who changes Stempelwerk, a person or a coding agent. The same rules apply to
both; [CONTRIBUTING.md](CONTRIBUTING.md) describes how a contribution reaches the repository, and the person who
opens a pull request answers for every line in it.

> **Stempelwerk is under construction.** Parts of what this file describes exist only as signatures that refuse
> with a message until they are built. Nothing has run against a real Kimai or a productive ERPNext yet.

## What Stempelwerk is

Stempelwerk is a Frappe app for Frappe 16 and ERPNext 16. It fetches finished time entries from
[Kimai](https://www.kimai.org) through Kimai's REST API and keeps each one as an ERPNext Timesheet. On a billing page
of its own it turns open Timesheets into Sales Invoice drafts, which a person checks and submits in ERPNext.

## How the repository is laid out

- **Pure modules, without a Frappe import.** `stempelwerk/kimai/` holds the HTTP client for Kimai (`client.py`,
  standard library only, the network behind a transport), the reading of a time entry into fixed values
  (`records.py`), the messages of the client (`messages.py`) and the result of a fetch (`fetch_result.py`).
  `stempelwerk/billing/` holds the rounding of an entry (`rounding.py`), the grouping into invoice lines
  (`grouping.py`), the invoice preview (`preview.py`), the activity report (`report.py`) and the rules of a billing
  run (`run_rules.py`). `stempelwerk/mapping/rules.py` maps a Kimai entry to customer, project, activity type and
  employee. At the top level sit `about.py`, `api_contract.py` (what each method of the billing page accepts and
  answers), `settings_rules.py` and `timesheet_fields.py` (the fields on Timesheet). Every module listed under
  `[tool.coverage.run] source` in `pyproject.toml` is tested with plain pytest, without a bench, at 100 % line and
  branch coverage.
- **The Frappe layer.** The DocTypes live under `stempelwerk/stempelwerk/doctype/`: `Stempelwerk Settings` (the Kimai
  address, the encrypted API token and the fetch settings), `Kimai Mapping`, `Kimai Fetch Log` with `Kimai Fetch Log
  Detail`, and `Billing Run` with `Billing Run Customer`. `stempelwerk/install.py` is the one place that writes
  outside the app's own DocTypes: it creates the custom fields of the registry on install and migrate and removes
  them, the menu remnants and the copies of deleted documents on uninstall. `stempelwerk/timesheet_events.py` holds the
  hook on a Timesheet that is deleted, which takes the export mark in Kimai back or refuses the delete.
  `stempelwerk/api.py` holds the
  whitelisted methods of the billing page; `stempelwerk/operations.py` holds their plain counterparts for callers
  without the page. The `site.py` modules in `kimai/`, `billing/` and `mapping/` connect the pure modules to a site
  and import Frappe only inside their functions. The workspace, the sidebar and the entry on the rail of the desk
  are files under `stempelwerk/stempelwerk/workspace/`, `stempelwerk/stempelwerk/sidebar/` and `stempelwerk/dock/`.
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
- **The fake Kimai.** `stempelwerk/tests/fake_kimai.py` is an in-memory Kimai 2.74.0 that plugs into `KimaiClient`
  as its transport and never opens a socket. Every test that talks to Kimai uses it, and
  `stempelwerk/tests/test_fake_kimai.py` proves it against the real client and parser. Each behaviour names the
  place in the Kimai source it follows.

## Guard rails

1. **Test first, visible in the history.** First a commit with the failing test, then the commit that makes it
   pass. No test is weakened, skipped or deleted to get green. The pure modules stay at 100 % line and branch
   coverage; `fail_under = 100` in `pyproject.toml` enforces it.
2. **Fail closed.** An entry that cannot be read or mapped with certainty is never billed, only counted and
   reported. A value that could mean two things is refused, not guessed.
3. **The app never submits an invoice.** It creates Sales Invoice drafts; submitting stays with a person in ERPNext.
4. **Exact arithmetic, no floats.** Durations are whole seconds and stay integers through rounding and summing;
   hours and amounts are `Decimal` and never pass through a `float`.
5. **No real data.** No real customer, employee, project, time entry, host name or company in code, tests,
   fixtures, logs, issues, commits or pull requests. Test data is invented; addresses use `example.com`.
6. **No secrets, and the token never in a log.** An agent never asks for, reads or stores a token of a real system.
   The Kimai API token leaves `stempelwerk/kimai/client.py` only in the Authorization header: it is masked in every
   `repr`, never part of a message and cut out of every detail meant for a log. The client accepts only `https://`
   (plain `http://` only for a Kimai on the same machine) and follows no redirect.
7. **One pull request, one topic,** with its documentation in the same pull request. Small steps.
8. **Nothing unreviewed on `main`.** Changes reach `main` only through a pull request that a person reviews and
   merges, with green CI. Never push to `main`, merge, force-push, set a tag or change the visibility of the
   repository. The pre-commit hook `no-commit-to-branch` refuses local commits on `main`.
9. **Pinned dependencies and actions.** Every tool is pinned exactly (`requirements-dev.txt`, the `rev` of each hook
   in `.pre-commit-config.yaml`, the versions installed in the workflows); every action by commit SHA with its
   version as a comment; Frappe, ERPNext and the semgrep rules in CI at a fixed tag or commit. A new dependency
   needs a reason in the pull request.
10. **Sources, not memory.** Every assumption about the Kimai API or about Frappe and ERPNext is backed by their
    documentation or their source at a named version, such as Kimai 2.74.0 or Frappe v16.61.0. Until the
    documentation under `docs/` exists, the evidence sits in the docstring or comment next to the code that relies
    on it, as in `stempelwerk/kimai/client.py` and `stempelwerk/tests/fake_kimai.py`. Where something could not be
    checked, the comment says so.
11. **English in code and documentation.** Code, comments, commits, documentation, issues and pull requests are in
    English. Texts of the user interface are English in the source, each with a German row in
    `stempelwerk/translations/de.csv`.
12. **No mention of AI tools.** Code, documentation, commits and pull requests name no AI tool, coding agent or
    assistant that worked on a change, not in a footer either.
13. **Nothing individual in a tracked file.** The repository is public: no person, customer, machine or private
    repository appears in it.

## Recurring tasks

- **Add a pure module.** Write the test `stempelwerk/tests/test_<topic>.py` first and add it to `testpaths` under
  `[tool.pytest.ini_options]` in `pyproject.toml`; without that entry plain pytest never collects it. Then the
  module, and its dotted name in `source` under `[tool.coverage.run]`. From then on `test_boundary.py` holds it to
  the rules of a pure module, and the coverage gate to 100 %.
- **Add a text of the user interface.** Write it in English in the source: `_()` in Python, `__()` in JavaScript, a
  label or description in a DocType JSON or a field definition. Add its row `English,German` to
  `stempelwerk/translations/de.csv`. A name that stays the same in German still gets a row with both columns equal.
  `python -m pytest stempelwerk/tests/test_translations.py` shows what is missing or left over.
- **Add a field on Timesheet.** Test it in `stempelwerk/tests/test_timesheet_fields.py`, and what a site makes of it
  in `stempelwerk/tests/test_timesheet_fields_site.py`. Add the definition to `_FIELDS` in
  `stempelwerk/timesheet_fields.py`, with a fieldname that begins with `stempelwerk_` (`install.PREFIX`); `FIELDS`
  chains each field after the one before it. Add the German rows for its label and description. `install.CUSTOM_FIELDS` registers the module, so install, migrate and
  uninstall handle the field without further code. A field on another stock DocType gets a pure module of its own
  and an entry in `install.CUSTOM_FIELDS`.
- **Add a DocType.** Create it in the module `Stempelwerk` under `stempelwerk/stempelwerk/doctype/<name>/`, with a
  test with a bench and German rows for its name, labels and descriptions. `bench uninstall-app` removes what links
  to the module, and `stempelwerk/tests/ci.py` checks the site afterwards. What Frappe leaves behind has to be
  removed in `install.after_uninstall` and checked in `ci.py`: for a single DocType or one whose deleted documents
  hold data, an entry in `install.DELETED_COPIES`; for a naming series, its counters in the table `Series`, as
  `remove_fetch_log_traces` does for the fetch log.
- **Add a call to the Kimai API.** First the evidence: the controller and voter in the Kimai source at the tag the
  client is built against, named in the docstring of the new method. Then the test in
  `stempelwerk/tests/test_kimai_client.py` against a fake transport, the method in `stempelwerk/kimai/client.py`,
  and the answer in `stempelwerk/tests/fake_kimai.py` with its own test in `stempelwerk/tests/test_fake_kimai.py`.
  A new `ErrorCode` needs its text in `stempelwerk/kimai/messages.py` and a German row; `test_kimai_messages.py`
  refuses a code without one.
