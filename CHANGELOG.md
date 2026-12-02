# Changelog

All notable changes to Stempelwerk are recorded in this file. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).
Each release gets a section headed `## [X.Y.Z] - YYYY-MM-DD`, which the release workflow copies into the release
notes.

## [Unreleased]

## [0.1.0] - 2026-12-02

The first version. It is tested on a Frappe 16 site with ERPNext 16 and against a rebuilt Kimai that follows Kimai's
source at 2.74.0; it has never run against a real Kimai or a productive ERPNext, so try it on a test site first.

### Added

#### Fetch

- Finished time entries come from Kimai through its REST API: every stopped, billable, not exported entry of every
  user that begins on or after the start date. Each becomes one draft Timesheet with one row, found again by its
  Kimai ID on the next fetch, so a repeated fetch never makes a second one.
- A draft whose entry has left Kimai's open set (deleted, exported elsewhere or no longer billable) is deleted after
  a complete read. A change in Kimai to an entry that is already on an invoice is not applied and is reported.
- Fetches run on a schedule (every 15 minutes, hourly, every 6 hours or daily) or with "Fetch now" on the billing
  page, one at a time. An entry that cannot be read with certainty, or that ERPNext refuses, is not taken and is
  named in the fetch log with the reason, never with its content.

#### Mapping

- Kimai Mapping ties a Kimai customer, project, activity or user to an ERPNext Customer, Project, Activity Type or
  Employee. Nothing is guessed: an entry with a part that is not mapped waits as unmapped.
- Whether users must be mapped to employees is a setting.
- Saving, changing or deleting a mapping row applies it at once to the open drafts, without asking Kimai.

#### Billing

- Rounding of each entry: not at all, or up to the next 6 or 15 minutes; billed time never falls below recorded
  time.
- Grouping of entries into invoice lines per project, per activity, per project and activity, or per entry, priced
  exactly as ERPNext prices them, so the preview equals the draft.
- One Sales Invoice draft per customer and period, in the company's currency with a selling price list in that
  currency. A customer with an unmapped entry, or with an entry without a rate, gets no draft. Entries can be
  excluded from billing with a reason and included again.
- Billing runs that create a draft for every ready customer of a period in the background, recorded as a Billing
  Run, and can be undone while none of their invoices is submitted.
- The activity report: every draft gets it attached as a private PDF made with the Print Format "Activity Report",
  with one row per billed entry, a subtotal per project and the hours on the invoice. No draft is created without
  it, or when its hours differ from the invoice.
- The billing page: the period picker, the state of the fetch with "Fetch now", the list of customers with open
  hours, the entries with excluding, including and mapping in place, the options for rounding and grouping, the
  invoice preview, the summary with "Create draft", three layouts for phone, tablet and desktop widths, and states
  for loading, empty, errors and missing access. It has not yet been checked in a browser at the three widths, and
  it does not start billing runs yet.
- Documentation under `docs/`: the app, every assumption about the Kimai API with its source, billing and
  development.
- The app never submits an invoice; it submits only the Timesheets that go onto a draft.

#### Export mark

- Submitting an invoice marks its entries as exported in Kimai once the submit is committed; cancelling it takes the
  mark back. A credit note never changes the mark.
- A mark Kimai could not take at once stays pending on the Timesheet, and the next fetch tries again.

#### Settings and log

- Stempelwerk Settings with the Kimai address, the API token in an encrypted password field, the fetch interval, the
  start date, the company, the default invoice item and the employee setting. Fetching cannot be switched on while a
  required value is missing.
- "Check Connection" on the settings form asks Kimai for its version with the saved values.
- https only to Kimai, except for a Kimai on the same machine; redirects are not followed, and the token never
  appears in a log or a message.
- The Kimai Fetch Log records every run with its counters and the entries it did not take, kept for 90 days.
- German translations of every text of the app.

#### Removal

- Removing the app deletes its DocTypes and their records, its fields on Timesheet, its menu, its scheduled job and
  what Frappe would otherwise leave of it. The Timesheets and invoices stay, and so do the columns of the app's
  fields on Timesheet with the Kimai IDs, because Frappe keeps the column of a deleted custom field.

[Unreleased]: https://github.com/codeministry-io/stempelwerk/compare/v0.1.0...main
[0.1.0]: https://github.com/codeministry-io/stempelwerk/releases/tag/v0.1.0
