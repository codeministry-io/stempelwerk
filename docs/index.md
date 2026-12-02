# Stempelwerk

Stempelwerk is a Frappe app that bills time tracked in [Kimai](https://www.kimai.org) from ERPNext 16. It fetches
finished time entries through Kimai's REST API, keeps each one as an ERPNext Timesheet, and turns them into Sales
Invoice drafts that a person checks and submits.

The parts of the app and the way of an hour through them. The
[interactive version](https://codeministry-io.github.io/stempelwerk/architecture.html) names the source of each part.

[![The parts of Stempelwerk inside ERPNext: the Kimai client, the fetch, the Timesheets, billing, the Sales Invoice draft, and beside them the settings, the scheduler, the mapping, the billing page and the export mark](architecture.svg)](https://codeministry-io.github.io/stempelwerk/architecture.html)

- [Architecture](architecture.html): an interactive overview of the parts and how an hour gets from Kimai to an
  invoice draft.
- [Entry lifecycle](entry-lifecycle.html): the states one Kimai entry passes through and what moves it between them.
- [Submit sequence](submit-sequence.html): an interactive sequence of what happens when a person submits an invoice
  that bills Kimai entries, until Kimai shows them as exported, including the catch-up by the next fetch.
- [The app](app.md): installing, every setting, the token, the schedule, the fetch log, mappings, roles, the fields
  on stock DocTypes and removing the app.
- [Kimai](kimai.md): every assumption about the Kimai API with its source in Kimai 2.74.0.
- [Billing](billing.md): the billing page, rounding and grouping with examples, drafts, the activity report, billing
  runs, the export mark and every refusal code.
- [Development](development.md): the layers, the checks and the rebuilt Kimai of the tests.

The source is at [github.com/codeministry-io/stempelwerk](https://github.com/codeministry-io/stempelwerk).
