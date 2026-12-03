# Stempelwerk

Stempelwerk is a Frappe app that keeps time tracked in [Kimai](https://www.kimai.org) in ERPNext 16. It fetches
finished time entries through Kimai's REST API, keeps each one as an ERPNext Timesheet, marks it as exported in
Kimai, and shows what it imported on a page of its own. Billing the Timesheets stays with ERPNext. Switched on, it
also keeps the customers, projects and activity types of ERPNext in Kimai, so the time booked there arrives
mapped.

The parts of the app, the way of an hour through them and the way of master data to Kimai. The
[interactive version](https://codeministry-io.github.io/stempelwerk/architecture.html) names the source of each part.

[![The parts of Stempelwerk inside ERPNext: the Kimai client, the fetch, the Timesheets and the export mark that goes back to Kimai, beside them the settings, the scheduler, the mapping and the import overview, and below them the master data sync from the save hooks over the sync notes and the sync run to Kimai, with the reconciliation](architecture.svg)](https://codeministry-io.github.io/stempelwerk/architecture.html)

- [Architecture](architecture.html): an interactive overview of the parts, how an hour gets from Kimai into a
  Timesheet and how master data gets to Kimai.
- [Entry lifecycle](entry-lifecycle.html): the states one Kimai entry passes through and what moves it between them.
- [Import sequence](import-sequence.html): an interactive sequence of what one fetch does, from the read of the
  open entries over the stored and committed Timesheets to the export mark in Kimai, including the catch-up by the
  next fetch.
- [The app](app.md): installing, every setting with the switches for Kimai, the token, the schedule, the export
  mark, deleting a Timesheet, the fetch log, mappings, roles, the fields on Timesheet and on Customer, Project and
  Activity Type, removing the app and what changes for a site that ran version 0.1.0.
- [The master data sync](sync.md): what goes from ERPNext to Kimai for a customer, a project and an activity type
  and what never does, the modes and switches, the way from a save to Kimai, hiding and showing, the
  reconciliation with a Kimai that holds records already, the sync log, every reason code and the known limits.
- [The import overview](overview.md): the page, its calls, states and filters, who may read, fetch and map, and the
  way from a Timesheet to an invoice with ERPNext's own means.
- [Kimai](kimai.md): every assumption about the Kimai API with its source in Kimai 2.74.0, and the permissions the
  role of the token's user needs for the import and for the master data sync.
- [Development](development.md): the layers, the checks and the rebuilt Kimai of the tests.

The source is at [github.com/codeministry-io/stempelwerk](https://github.com/codeministry-io/stempelwerk).
