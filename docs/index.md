# <img src="stempelwerk-logo.svg" alt="Stempelwerk" height="32">

Stempelwerk is a Frappe app that keeps time tracked in [Kimai](https://www.kimai.org) in ERPNext 16. It fetches
finished time entries through Kimai's REST API, keeps each one as an ERPNext Timesheet, marks it as exported in
Kimai, and shows what it imported on a page of its own. Billing the Timesheets stays with ERPNext. Each company
has a Kimai connection of its own; several may share one Kimai. Switched on, the app also keeps the released customers,
projects and activity types of ERPNext in Kimai, so the time booked there arrives mapped, and, each once it is
switched on by itself, the period, the hours budget and the numbers of the projects.

This site is the documentation of the app: the pages below and three diagrams, each drawn from the code and
linked to the lines it stands for.

## Documentation

- [The app](app.md): installing, the Kimai Connection of each company with every setting, several companies in one
  Kimai, the token, the schedule, the export mark, deleting a Timesheet, the fetch log, mappings, roles, the fields on
  Timesheet and Project, removing the app, and [the migration from version 0.3.0](app.md#coming-from-version-030).
- [The master data sync](sync.md): what goes from ERPNext to Kimai for a customer, a project and an activity type
  and what never does, releasing records, the switches,
  [the period, the hours and the numbers of a project](sync.md#the-period-the-hours-and-the-numbers-of-a-project), the
  way from a save to Kimai, hiding and showing, the
  reconciliation with a Kimai that holds records already, the sync log, every reason code and the known limits.
- [The import overview](overview.md): the page, its calls, states and filters, who may read, fetch and map, and the
  way from a Timesheet to an invoice with ERPNext's own means.
- [Kimai](kimai.md): every assumption about the Kimai API with its source in Kimai 2.78.0, and the permissions the
  role of the token's user needs for the import and for the master data sync.
- [Development](development.md): the layers, the checks and the rebuilt Kimai of the tests.

## What it looks like

Version 0.4.1 in ERPNext 16. Companies, customers, people and entries are invented.

The dashboard shows whether the import runs and what is open:

![The dashboard: the last fetch of two companies, the hours and entries of the month, the unmapped entries and the pending marks](screenshots/dashboard.png)

The import overview lists every imported entry, with its state and what it still lacks:

![The import overview: a month of entries counted by state, a notice about two entries without a mapping, and the list with customer, project, activity, person and duration](screenshots/import-overview.png)

Before you switch on the period, the hours or the numbers of the projects, you see what changes in Kimai. A project
released later gets its values without this look:

![The dialog before the period of the projects goes to Kimai: each date Kimai holds now beside the one from ERPNext](screenshots/project-fields.png)

## Diagrams

Each drawing opens its interactive version, which names the source of every part.

### Architecture

The parts of the app, the way of an hour through them and the way of master data to Kimai.

[![The parts of Stempelwerk inside ERPNext: the Kimai client, the fetch, the Timesheets and the export mark that goes back to Kimai, beside them the settings, the scheduler, the mapping and the import overview, and below them the master data sync from the save hooks over the sync notes and the sync run to Kimai, with the reconciliation and the plan of the project fields](architecture.svg)](architecture.html)

[Open the interactive architecture](architecture.html)

### Entry lifecycle

The states one Kimai entry passes through, from the open set over the Timesheet to the export mark, and what moves it
between them.

[![The states of a Kimai entry: open, mapped or unmapped, marked and submitted, beside them a pending mark, an entry followed open, a removed draft and a stale Timesheet](entry-lifecycle.svg)](entry-lifecycle.html)

[Open the interactive lifecycle](entry-lifecycle.html)

### Import sequence

What one fetch does: the catch-up of pending marks, the read of the open entries, the stored and committed
Timesheets, the export mark in Kimai, and what happens when Kimai fails.

[![One fetch between the scheduler or the page, the fetch, the Timesheets, the export mark, the Kimai client and Kimai, in four parts: catch-up first, read and store, commit and then mark, and when Kimai fails](import-sequence.svg)](import-sequence.html)

[Open the interactive sequence](import-sequence.html)

## Source

The source is at [github.com/codeministry-io/stempelwerk](https://github.com/codeministry-io/stempelwerk); the
[README](https://github.com/codeministry-io/stempelwerk/blob/main/README.md) there is the short entry, [README.de.md](https://github.com/codeministry-io/stempelwerk/blob/main/README.de.md) the German one, and the
[changelog](https://github.com/codeministry-io/stempelwerk/blob/main/CHANGELOG.md) records every version.
