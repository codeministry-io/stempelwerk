# Stempelwerk

Stempelwerk is a Frappe app that bills time tracked in [Kimai](https://www.kimai.org) from ERPNext 16. It fetches
finished time entries through Kimai's REST API, keeps each one as an ERPNext Timesheet, and turns them into Sales
Invoice drafts that a person checks and submits.

- [Architecture](architecture.html): an interactive overview of the parts and how an hour gets from Kimai to an
  invoice draft.
- [The app](app.md): installing, every setting, the token, the schedule, the fetch log, mappings, roles, the fields
  on stock DocTypes and removing the app.
- [Kimai](kimai.md): every assumption about the Kimai API with its source in Kimai 2.74.0.
- [Billing](billing.md): the billing page, rounding and grouping with examples, drafts, the activity report, billing
  runs, the export mark and every refusal code.
- [Development](development.md): the layers, the checks and the rebuilt Kimai of the tests.

The source is at [github.com/codeministry-io/stempelwerk](https://github.com/codeministry-io/stempelwerk).
