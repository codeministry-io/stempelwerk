# Contributing to Stempelwerk

Issues and pull requests are welcome. Stempelwerk is a Frappe app that fetches finished time entries from Kimai into
ERPNext 16 as Timesheets, marks them as exported in Kimai and shows what it imported. It also keeps
the released customers, projects and activity types of ERPNext in Kimai, when switched on.
This page describes how a contribution works; the rules apply to people and coding agents alike, see
[AGENTS.md](AGENTS.md).

## Reporting a bug or a wish

Open an [issue](https://github.com/codeministry-io/stempelwerk/issues). Say what you did, what you expected and what
happened instead, with the versions of Stempelwerk, Frappe, ERPNext and Kimai.

**No real customer or employee names, time entries, project names, amounts, API tokens or host names** in issues,
screenshots, logs or pull requests. Replace them with invented values and addresses under `example.com` before you
post. A security vulnerability is not reported in public; [SECURITY.md](SECURITY.md) says how.

## A pull request, step by step

1. **Fork and branch.** Name the branch after the topic, such as `fetch-interval-of-two-hours`.
2. **Test first.** Commit the test that fails without your change on its own, before the code that makes it pass.
   No existing test is weakened, skipped or deleted to get green. The modules without a Frappe import stay at
   100 % line and branch coverage.
3. **Name the source.** Every behaviour of the Kimai API, Frappe or ERPNext the change relies on needs evidence:
   the documentation or the place in the source at a named version. Write it next to the code that relies on it,
   as `stempelwerk/kimai/client.py` and `stempelwerk/tests/fake_kimai.py` do, and in the pull request.
4. **One topic per pull request,** with its documentation and its German translation rows in the same pull request.
5. **Check locally** with the commands below.
6. **Open the pull request** against `main`. Describe the change, the source behind it and how you checked it. The
   CI must be green: the workflow `Linters` runs pre-commit and a workflow audit with `zizmor`, the workflow `App`
   runs the tests without a bench, semgrep and a real Frappe 16 site with ERPNext 16.
7. **Review.** A maintainer reviews and merges. Changes to the handling of the API token, to permissions, to the
   mapping or to what the app writes to Kimai get a close look.

## Local checks

With Python 3.14, from the root of the repository:

```sh
python3.14 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pre-commit run --all-files
.venv/bin/python -m pytest --cov
```

`pre-commit run --all-files` runs the hooks of `.pre-commit-config.yaml`, `ruff` among them. `python -m pytest --cov`
runs the tests without a bench that `testpaths` in `pyproject.toml` lists and fails below 100 % coverage of the
modules without a Frappe import.

The tests with a bench run in CI (`.github/workflows/app.yml`). To run them on a bench of your own with Frappe 16 and
ERPNext 16, the steps of that workflow are the reference:

```sh
bench get-app stempelwerk /path/to/your/checkout
bench setup requirements --dev
bench --site <site> install-app stempelwerk
bench --site <site> set-config allow_tests true
bench --site <site> run-tests --app stempelwerk
```

Use a site made for testing, never one with real data: the tests create and delete records.

## Rules in the code

- **Exact arithmetic.** Durations are whole seconds as integers and are added as integers; hours become a number
  only where ERPNext or an answer of the page needs one.
- **Fail closed.** Nothing is guessed. What cannot be read with certainty is not imported, only counted and
  reported; what cannot be mapped with certainty is imported as unmapped with its reason. The app never creates,
  changes or submits an invoice.
- **No secrets in logs or messages.** The Kimai API token is stored encrypted and appears only in the Authorization
  header of a request, never in a log, a message or a `repr`.
- **The import boundary.** Modules listed under `[tool.coverage.run] source` in `pyproject.toml` import neither
  `frappe` nor `erpnext`; `stempelwerk/tests/test_boundary.py` enforces this and the other import rules.
- **English in code and documentation.** Texts of the user interface are English in the source with a German row in
  `stempelwerk/translations/de.csv`; `stempelwerk/tests/test_translations.py` fails on a missing or orphaned row.
- **Comments explain why,** not what and not the history of a change.
- **No new dependency without a reason,** and every version pinned exactly; actions by commit SHA with the version
  as a comment.
- **Style:** Python 3.14 with tabs, checked and formatted by `ruff` with the settings in `pyproject.toml` (110
  characters, double quotes).
- **Written independently.** Other projects may inspire; code is not copied from them. Stempelwerk talks to Kimai
  only through its REST API.

## Commits

Commit messages are in English, in the imperative and in lower case, without prefixes and without footers. They
complete the sentence "If applied, this commit will …". Two examples from this repository's history, the test and
then the code that makes it pass:

```text
test the reading of a kimai time entry into fixed values
read a kimai time entry into fixed values and refuse what is unclear
```

A message names no AI tool, coding agent or assistant.

## Code of conduct

Treat each other with respect. Criticism is about the work, not the person, and everyone is assumed to act in good
faith. The maintainers speak to anyone who does not keep to this and may exclude them from the project.

## Licence of contributions

Stempelwerk is licensed under the [GNU Affero General Public License v3.0 or later](LICENSE). By contributing, you
agree that your contribution is published under that licence, and you confirm that you have the right to contribute
it under it.
