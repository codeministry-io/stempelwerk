# <img src="stempelwerk/public/images/stempelwerk-logo.svg" alt="Stempelwerk" height="32">

Stempelwerk is a Frappe app that keeps time tracked in [Kimai](https://www.kimai.org) in [ERPNext](https://erpnext.com)
16. It fetches finished time entries through Kimai's REST API, keeps each one as an ERPNext Timesheet, marks it as
exported in Kimai, and shows what it imported on a page of its own. Billing the Timesheets stays with ERPNext. Each
company of ERPNext has a Kimai connection of its own, and several may share one Kimai. Switched on, the master data sync
also keeps the released customers, projects and activity types in Kimai, so the time booked there arrives mapped.

[Deutsch: README.de.md](README.de.md)

> **Status: young, with little use behind it.** The fetch from Kimai, the mapping, the export mark after the import
> with its release when a Timesheet is deleted, and the import overview are built and tested: without a bench against
> an in-memory Kimai that follows the source of Kimai, whose assumptions are checked against Kimai 2.78.0, and in CI
> on a site with Frappe v16.68.0, ERPNext v16.64.1 and invented data, the migration from version 0.3.0 among it. The
> page "Import overview" is driven in a browser on a stand-in desk with the desk's stylesheet, at three widths in both
> themes and with the keyboard alone. The master data sync and its reconciliation are built and tested the same way;
> their dialogs were not driven in a browser by the tests. **Version 0.4.0 was the first to run against a real Kimai,
> 2.78.0, on a single productive site.** Version 0.4.1 was tried on a copy of a site against a Kimai 2.78.0 with
> invented entries: the migration, the fetch, the export mark, and the period and the hours of a project. Version 0.4.2
> was tried on a copy as well, with the update, the fetch, the period and the hours of a project, a draft invoice and
> the way back to 0.4.1, and runs on that productive site. The numbers of a project, two connections and a move to a new
> Kimai address have not been tried like that. Try it on a site made for testing before you let it near real data.

## Essentials

- **Time from Kimai to ERPNext, one way.** Every stopped, billable, not yet exported time entry of every Kimai user
  that begins on or after the start date of the connection becomes one draft Timesheet with one row, found again by
  its Kimai and its id there, so no entry is ever stored twice.
- **One connection per company, kept apart.** Each company has a Kimai Connection with its own address, token, schedule,
  mappings and logs, and every Timesheet belongs to the company of its connection. Two companies may share one Kimai:
  the Kimai customers listed in each connection then decide whose an entry is, and an entry of a customer in no list is
  reported and left alone. A User Permission on Company limits what a user sees and starts.
- **On a time entry, the only thing written back to Kimai is the export mark.** It is set once the Timesheet of an
  entry is stored, and taken back when that Timesheet is deleted. Both can be switched off per connection; with
  the mark switched off the app changes no time entry in Kimai.
- **ERPNext owns master data and prices.** Customers, projects, activity types and employees are ERPNext records that
  Kimai's customers, projects, activities and users are mapped to. Kimai's rates are ignored; the rate of an hour is
  the one ERPNext fills in on the Timesheet.
- **Master data from ERPNext to Kimai, when switched on.** The master data sync ships switched off. It sends the records
  a person released for a connection and no other, one by one or many at once from a list: a released Customer, Project
  or Activity Type is created or renamed in Kimai and mapped, one that goes out of use or loses its release is hidden
  there, and a reconciliation maps what Kimai holds already by its name instead of creating it twice. The name, the
  visibility and the customer of a project are sent. The period, the hours budget and the numbers of a project go only
  once each is switched on, after a look at what changes in Kimai. Nothing is ever deleted in Kimai, and no save in
  ERPNext waits for Kimai.
- **The app creates no invoice.** It never creates, changes, submits or reads a Sales Invoice. A person submits a
  Timesheet and bills it with ERPNext's own "Create Sales Invoice".
- **Fail closed, and lose nothing.** Nothing is guessed: an entry whose parts are not all mapped is imported as
  unmapped, with the missing part named, and waits for its mapping. An entry that cannot be read with certainty is
  not imported; it is counted and named in the fetch log.
- **The token stays secret.** The API token is kept in a Password field, which Frappe stores encrypted. It is sent
  only in the Authorization header to Kimai, over https unless Kimai runs on the same machine, and is never logged,
  returned or put into a message.

## What it looks like

Version 0.4.1 in ERPNext 16. Companies, customers, people and entries are invented.

The dashboard shows whether the import runs and what is open:

![The dashboard: the last fetch of two companies, the hours and entries of the month, the unmapped entries and the pending marks](docs/screenshots/dashboard.png)

The import overview lists every imported entry, with its state and what it still lacks:

![The import overview: a month of entries counted by state, a notice about two entries without a mapping, and the list with customer, project, activity, person and duration](docs/screenshots/import-overview.png)

Before you switch on the period, the hours or the numbers of the projects, you see what changes in Kimai. A project
released later gets its values without this look:

![The dialog before the period of the projects goes to Kimai: each date Kimai holds now beside the one from ERPNext](docs/screenshots/project-fields.png)

## How it works

```mermaid
flowchart LR
    K[(Kimai)] -->|fetch: stopped, billable,<br/>not exported entries| T[Draft Timesheets,<br/>one per entry]
    M[Kimai Mapping] -->|customer, project,<br/>activity, user| T
    T -->|stored and committed:<br/>export mark set| K
    T -->|deleted:<br/>export mark taken back| K
    T --> O[Import overview]
    O -->|map in place| M
    T -.->|a person submits and bills<br/>with ERPNext| S[Sales Invoice]
    D[Customer, Project,<br/>Activity Type] -.->|master data sync, when switched on:<br/>create, rename, hide,<br/>project fields on request| K
    D -.->|row written by the sync| M
```

1. **Fetch.** On the schedule of each connection or with "Fetch now" on the import overview, the app reads the open
   entries from Kimai and writes one draft Timesheet per entry. Every run is recorded in the Kimai Fetch Log, with
   counters and one detail row per entry it did not take, and the record is kept for 90 days.
2. **Mapping.** Each Kimai customer, project and activity, and each user when the connection asks for it, needs a Kimai
   Mapping row of that connection to an ERPNext Customer, Project, Activity Type or Employee. An entry whose parts are
   not all mapped is imported as unmapped. Saving, changing or deleting a row applies it at once to the drafts, without
   asking Kimai.
3. **Export mark.** Once the Timesheets of a run are stored and committed, the app marks their entries as exported
   in Kimai, so Kimai shows what is in ERPNext and the next fetch does not read it again. When a mark cannot be set
   at once, the Timesheet keeps a pending flag and the next fetch tries again. Deleting an imported Timesheet takes
   the mark back first, so the entry is imported again; while Kimai cannot do that, the delete is refused.
4. **Import overview.** For a period and, if wanted, a company and a customer, the page shows the imported entries in
   numbers per state (mapped, unmapped, mark set, mark pending, outdated) and as a list, with the missing part of every
   unmapped entry and "Map" to add the mapping in place.
5. **Billing, with ERPNext.** A person submits a Timesheet and uses ERPNext's "Create Sales Invoice". The fetch
   leaves the row billable with the hours of the Kimai entry and the rate empty, so ERPNext prices it.
6. **Master data sync, when switched on.** Releasing a Customer, a Project or an Activity Type for a connection, and
   saving it later, notes it; a queued run, and a scheduled one every 15 minutes, sends what is noted to Kimai: it takes
   over a record of the same name that Kimai holds already or creates one, writes the Kimai Mapping row, and later
   changes the name, moves a project to another customer and hides or shows the record. The period, the hours budget and
   the numbers of a project go as well once they are switched on, each after a look at what changes in Kimai; a project
   released later follows without one. The number and the date of the customer's order come from the Sales Order the
   project is linked to. A released project waits until its customer is released too. "Reconcile master data with Kimai"
   on the form of a connection compares both systems as a whole, shows what it would map, create and leave open, and
   writes only on a confirmation. Every run that had something to do is recorded in the Kimai Sync Log, kept for 90
   days. What is sent, every reason code and the known limits are in [docs/sync.md](docs/sync.md).

### The parts

The parts of the app, the way of an hour through them and the way of master data to Kimai. The
[documentation site](https://codeministry-io.github.io/stempelwerk/) shows this and the other diagrams in their interactive versions, which
name the source of each part, together with every page of the documentation.

[![The parts of Stempelwerk inside ERPNext: the Kimai client, the fetch, the Timesheets and the export mark that goes back to Kimai, beside them the settings, the scheduler, the mapping and the import overview, and below them the master data sync from the save hooks over the sync notes and the sync run to Kimai, with the reconciliation and the plan of the project fields](docs/architecture.svg)](https://codeministry-io.github.io/stempelwerk/)

## Requirements

- Frappe 16 and ERPNext 16. CI tests against Frappe v16.68.0 and ERPNext v16.64.1, on MariaDB 11.8.
- Python 3.14.
- For each connection, a Kimai reachable over https (plain http is accepted only for `localhost` and `127.0.0.1`), and
  the API token of a Kimai user who may read the time entries of all users and, unless the switches are off, set and
  take back the export mark and, for the master data sync, create and change customers, projects and activities.

The exact Kimai permissions are still to be confirmed one by one against a running Kimai. The source of Kimai 2.78.0, as
[docs/kimai.md](docs/kimai.md#permissions-of-the-tokens-user) cites it, shows these on the role of the API user:

| Permission | What it is needed for |
|---|---|
| `api_access` | any API call with a token |
| `view_own_timesheet`, `view_other_timesheet` | reading the entries of every user; without `view_other_timesheet` Kimai silently returns only the API user's own entries |
| `edit_export_own_timesheet`, `edit_export_other_timesheet` | setting the export mark after the import; not needed while "Mark entries as exported after import" is unticked |
| `edit_exported_timesheet` | taking the export mark back when a Timesheet is deleted, since an exported entry is locked; not needed while "Release the mark when a Timesheet is deleted" is unticked |
| `create_customer`, `create_project`, `create_activity` | the master data sync creating a record in Kimai; each only for a kind that is switched on, and none while "Create in Kimai" is unticked |
| `edit_customer`, `edit_project`, `edit_activity` | the master data sync changing a name or the customer of a project, and hiding or showing a record; each only for a kind that is switched on |
| `time_project` | the master data sync sending the hours budget of a project; only once that is switched on |
| `view_all_data` | the master data sync seeing every customer, project and activity in Kimai's lists when some belong to a team the API user is not in; without it a record it cannot see would be created a second time |

The app never deletes in Kimai: the role needs none of `delete_customer`, `delete_project` and `delete_activity`
and should not hold them.

## What ERPNext needs

- **A Company per Kimai connection.** Its Timesheets belong to that company, so time booked on a project or by an
  employee of another company, or for a customer ERPNext restricts to other companies, stays unmapped.
- **An Employee per Kimai user** in the company of the connection, while "Users must be mapped to employees" is ticked.
  Without an employee on the Timesheet, ERPNext checks overlapping time per user alone, across all companies, and the
  user is whoever runs the fetch: two people working at the same time then collide, the second entry is not saved and
  the fetch log reports it as an overlap. The app neither reads nor changes the Projects Settings flags that govern this
  check.
- **For billing, whatever ERPNext itself asks for:** a rate from the Activity Cost or the Activity Type, an item
  for the invoice line, and a submitted Timesheet.

## Installation, to try it on a test site

First on a site made for testing, with invented data. See the status above.

```sh
bench get-app https://github.com/codeministry-io/stempelwerk
bench --site <site> install-app stempelwerk
```

ERPNext must be installed on the site first; the app declares it as a required app.

### Upgrading from version 0.4.0 or 0.4.1

```sh
bench --site <site> migrate
bench build --app stempelwerk
```

Coming from 0.4.0, nothing new goes to Kimai until a person switches it on. Coming from 0.4.1, the period, the hours and
the numbers of the projects stay on or off as they are. Where the numbers are on, a project number that waited because
another project in Kimai has it is now sent once, and Kimai decides whether it takes it.

### Upgrading from version 0.3.0

The migrate turns the one set of settings of 0.3.0 into the Kimai Connection of one company. Back the site up first,
stop the scheduler and the workers, then:

```sh
bench --site <site> migrate
bench build --app stempelwerk
```

The way back is the backup. What is carried over, what the migration reports and what to do on a site without a default
company is in [docs/app.md](docs/app.md#coming-from-version-030).

## First steps

1. **Kimai Connection.** Open "Settings" in the sidebar of the app and make one connection per company. Enter the Kimai
   address and the API token, choose the fetch interval and the start date (entries that began before it are never
   fetched), and on the tab "Timesheets" decide whether users must be mapped to employees, whether the app marks entries
   as exported after the import and whether deleting a Timesheet takes the mark back; all three are ticked as shipped.
   Then tick "Enabled"; while it is unticked, nothing is fetched. When a second connection leads to the same Kimai,
   choose in each one which Kimai customers belong to its company.
2. **Check Connection.** The button on the form asks Kimai for its version with the saved address and token, and either
   says which Kimai answered and whether the token reads the entries of every user, or why it could not connect.
3. **Kimai Mapping.** Create one row per Kimai customer, project, activity and user, with its Kimai ID and the
   ERPNext record it stands for, or use "Map" on an unmapped entry on the import overview. The master data sync
   writes the rows of the customers, projects and activity types it sends itself; users are always mapped by hand.
4. **Fetch.** Wait for the scheduled fetch, or use "Fetch now" on the import overview. The Kimai Fetch Log shows
   what each run did.
5. **Dashboard.** The app opens on it: whether the import runs, how much there is and what is open. While nothing was
   ever fetched it leads through the first steps.
6. **Import overview.** Reached from the sidebar of the app, from the dashboard or at `/desk/stempelwerk-import`, and
   open to the
   Accounts Manager, the Accounts User, the Projects Manager and the Projects User, as far as the role may read
   Timesheets. Choose the period and, if wanted, a company, a customer and a state, and map what is listed as unmapped.
7. **Bill with ERPNext.** Submit a mapped Timesheet and use "Create Sales Invoice" on it.
8. **Master data, if wanted.** On the tab "Master data sync" of the connection, switch on the kinds to send. Then
   release the records: tick them in the list of Customer, Project or Activity Type and choose "Release for Kimai" under
   Actions ([docs/sync.md](docs/sync.md#releasing-records)). For a Kimai that holds records already,
   untick "Create in Kimai" and "Change in Kimai" before you switch a kind on: records of the same name are then
   mapped and nothing is written. "Reconcile master data with Kimai" shows what is left; tick both again to send it.
9. **Period, hours and numbers of the projects, if wanted.** On the same tab, "Switch on …" shows a System Manager for
   each of the three what would change in Kimai, and switches it on only on a confirmation. From then on ERPNext is
   right: an empty field is emptied in Kimai, also for a project you release later, which gets its values without
   another look. The hours are planned on the Project, in "Hours Budget" and "Per Month"
   ([docs/sync.md](docs/sync.md#the-period-the-hours-and-the-numbers-of-a-project)).

## Removing the app

```sh
bench --site <site> uninstall-app stempelwerk
```

What stays: the Timesheets, which are ERPNext documents, and the columns of the app's fields on Timesheet and Project
with their values, the Kimai IDs among them, because Frappe keeps the column of a deleted custom field. No form,
report or API shows those fields any more. The export marks in Kimai stay as they are, and so do the customers,
projects and activities the master data sync created there.

What goes: the app's DocTypes with their records (the connections with their addresses and tokens, the releases, the
mappings, the fetch log, the sync log and the notes of the sync), the custom fields on Timesheet and Project and what
Customize Form keeps about them, the workspace, sidebar and dock entry, the copies Frappe keeps of deleted records of
the app, versions, comments and shares on them, the counters of the fetch log's naming series, the users' saved
settings of the app's views, and the two scheduled jobs. A CI job removes the app from a site and checks each of these
(`stempelwerk/tests/ci.py`).

## Development

Contributions follow [CONTRIBUTING.md](CONTRIBUTING.md): local checks, tests first, commits and pull requests.
[AGENTS.md](AGENTS.md) describes the layout of the repository and its guard rails.
Security reports go the way [SECURITY.md](SECURITY.md) describes.

## Documentation

Everything below is also served as one site, with the diagrams in their interactive versions:
**[codeministry-io.github.io/stempelwerk](https://codeministry-io.github.io/stempelwerk/)**.

- [docs/app.md](docs/app.md): installing, the Kimai Connection of each company with every setting, several companies in
  one Kimai, the token, the schedule, the export mark, deleting a Timesheet, the fetch log, mappings, roles, the fields
  on Timesheet and Project, removing the app and the migration from version 0.3.0.
- [docs/sync.md](docs/sync.md): the master data sync from ERPNext to Kimai: what it does and never does, releasing
  records, the switches, the way from a save to Kimai, what is sent, hiding and showing, the reconciliation, the sync
  log, every reason code and the known limits.
- [docs/overview.md](docs/overview.md): the import overview, its calls, states and filters, who may read, fetch and
  map, and the way from a Timesheet to an invoice with ERPNext's own means.
- [docs/kimai.md](docs/kimai.md): every assumption about the Kimai API with its source in Kimai 2.78.0, and the
  permissions of the token's user for the import and for the master data sync. None is confirmed one by one against a
  running Kimai yet.
- [docs/development.md](docs/development.md): the layers, the checks and the rebuilt Kimai of the tests.
- [Architecture](https://codeministry-io.github.io/stempelwerk/architecture.html): an interactive overview of the
  parts, how an hour gets from Kimai into a Timesheet and how master data gets to Kimai. It is served from
  [docs/architecture.html](docs/architecture.html); its source is
  [docs/architecture.archify.json](docs/architecture.archify.json).
- [Entry lifecycle](https://codeministry-io.github.io/stempelwerk/entry-lifecycle.html): the states one Kimai entry
  passes through and what moves it between them.
- [Import sequence](https://codeministry-io.github.io/stempelwerk/import-sequence.html): what one fetch does, from
  the read of the open entries over the stored and committed Timesheets to the export mark in Kimai.

The sources about ERPNext and Frappe are cited in the comments of the code, each with the version it was read at.

## Disclaimer

Stempelwerk is distributed in the hope that it will be useful, but without any warranty, without even the implied
warranty of merchantability or fitness for a particular purpose. It creates Timesheets from data another system
supplies; checking them before they are submitted and billed remains the responsibility of whoever does that. Kimai, Frappe and ERPNext are projects of their own; Stempelwerk is not affiliated with them.

## Licence

Copyright the Stempelwerk contributors. Stempelwerk is free software under the
[GNU Affero General Public License v3.0 or later](LICENSE).
