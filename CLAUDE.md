# CLAUDE.md

Working notes for every agent in this repository.

## What Stempelwerk is

Stempelwerk is a Frappe app for Frappe 16 and ERPNext 16. It fetches finished time entries from Kimai through its
REST API, keeps them as ERPNext Timesheets, marks them as exported in Kimai after the import, and shows what it
imported on a page of its own, the import overview. It creates no invoice; billing a Timesheet stays with ERPNext.
Its master data sync, shipped switched off, creates, renames and hides the customers, projects and activity types of
ERPNext in Kimai and maps them; it never deletes in Kimai.
It is built like the app part of Bankbote and is meant to be one entry in `apps.json` of erpnext_germanized.

## Rules

- **Python for the app, as Frappe requires.** Python 3.14, tabs, `ruff`. The Vue components of the import overview
  are built by Frappe's own build; no other toolchain.
- **Agents commit on a feature branch, push it and open a pull request; a human reviews and merges it.** Never push
  to `main`, never merge, never force-push, never set a tag, never change the visibility of the repository.
- **Every pull request and issue is assigned to the maintainer:** `gh pr create --assignee @me`.
- **Work in a worktree under `.worktrees/`,** never in the main checkout; link `ISA.md` and `specs/` into it.
- **`ISA.md` and `specs/` are untracked planning material** in the maintainer's own language. The master `ISA.md` is
  never hand-edited; nothing from either is quoted into a tracked file.
- **English in code, comments, commits, documentation and pull requests.** `README.de.md` is the German entry point.
  Texts of the user interface are English in the source with a German row in `stempelwerk/translations/de.csv`.
- **Commits:** imperative, lower case, no prefixes, no footers, no mention of AI tools or agents.
- **Test first, visible in the history:** first the commit with the failing test, then the commit that makes it
  pass. No test is weakened, skipped or deleted to get green. Modules without a Frappe import stay at 100 % line and
  branch coverage.
- **Fail closed.** Nothing is guessed: an entry that cannot be read with certainty is not imported, only counted and
  reported, and one that cannot be mapped with certainty is imported as unmapped with its reason. The app never
  creates, changes or submits an invoice.
- **No real data and no secrets** in code, tests, fixtures, logs, issues, commits or pull requests. Test data is
  invented; addresses use `example.com`. An agent never asks for, reads or stores a token of a real system.
- **Sources, not memory.** Every assumption about the Kimai API or about ERPNext is backed by the documentation or
  the source at a named version, and written down under `docs/`.
- **Pin every dependency and tool version;** actions by commit SHA with the version as a comment.
- **Nothing individual in a tracked file.** The repository is public: no person, customer, machine or private
  repository appears in it.

## Spec-driven workflow

`specs/constitution.md` names the binding sources, gates and lanes. Each feature lives in `specs/NNN-slug/` with
`spec.md` (the what, every claim and its probe), `plan.md` (the how), `tasks.md` (atomic steps) and, for a user
interface, `design.md`. A claim closes only on its probe's evidence.

Every spec that builds code passes a code review and a security review after the build and before it closes
(`specs/workflow.md`); findings are fixed only on the maintainer's yes. No release tag is set on code that has not
passed both.
