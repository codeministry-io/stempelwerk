# Stempelwerk

Stempelwerk is a Frappe app that bills time tracked in [Kimai](https://www.kimai.org) from
[ERPNext](https://erpnext.com) 16. It fetches finished time entries through Kimai's REST API, keeps each one as an
ERPNext Timesheet, and turns them into Sales Invoice drafts that a person checks and submits.

[Deutsch: README.de.md](README.de.md)

> **Status: under construction, not ready for use.** The fetch from Kimai, the mapping, the invoice drafts, the
> billing runs and the export mark are built and tested: without a bench against an in-memory Kimai that follows the
> source of Kimai 2.74.0, and in CI on a site with Frappe and ERPNext v16.61.0 and invented data. **Stempelwerk has
> never run against a real Kimai or a productive ERPNext.** The billing page is only partly built: it shows the
> period, the fetch and the list of customers, while the entries, the invoice preview and the buttons that create
> drafts are still to come. The activity report is computed but not yet attached to a draft. No version has been
> released. Do not install it on a site with real data.

## Essentials

- **Kimai to ERPNext, one way.** Every stopped, billable, not yet exported time entry of every Kimai user that begins
  on or after the start date of the settings becomes one draft Timesheet with one row. A repeated fetch updates that
  draft instead of making a second one, and deletes the draft of an entry that has left this set in Kimai.
- **The only thing written back to Kimai is the export mark.** It is set when a person submits the invoice that
  bills an entry and taken back when that invoice is cancelled. Nothing else in Kimai is ever changed.
- **ERPNext owns master data and prices.** Customers, projects, activity types and employees are ERPNext records that
  Kimai's customers, projects, activities and users are mapped to. Kimai's rates are ignored; the rate of an hour is
  the one ERPNext fills in on the Timesheet.
- **Drafts only.** The app creates Sales Invoice drafts and never submits an invoice. It submits only the Timesheets
  that go onto a draft, because ERPNext bills submitted Timesheets only.
- **Fail closed.** An entry that cannot be read or mapped with certainty is never billed: it is counted, reported and
  waits. A customer with an unmapped entry gets no draft, and neither does one with an entry that has no rate.
- **The token stays secret.** The API token is kept in a Password field, which Frappe stores encrypted. It is sent
  only in the Authorization header to Kimai, over https unless Kimai runs on the same machine, and is never logged,
  returned or put into a message.

## How it works

```mermaid
flowchart LR
    K[(Kimai)] -->|fetch: stopped, billable,<br/>not exported entries| T[Draft Timesheets,<br/>one per entry]
    M[Kimai Mapping] -->|customer, project,<br/>activity, user| T
    T --> B[Billing page]
    B --> D[Sales Invoice draft<br/>with activity report]
    D -->|a person submits| S[Submitted invoice]
    S -->|export mark set| K
    S -->|a person cancels:<br/>export mark taken back| K
```

1. **Fetch.** On a schedule or with "Fetch now" on the billing page, the app reads the open entries from Kimai and
   writes one draft Timesheet per entry. Every run is recorded in the Kimai Fetch Log, with counters and one detail
   row per entry it did not take, and the record is kept for 90 days.
2. **Mapping.** Each Kimai customer, project and activity, and each user when the settings ask for it, needs a
   Kimai Mapping row to an ERPNext Customer, Project, Activity Type or Employee. An entry whose parts are not all
   mapped waits as unmapped. Saving, changing or deleting a row applies it at once to the open drafts, without
   asking Kimai.
3. **Billing.** For a period and a customer, the app rounds each entry (not at all, or up to 6 or 15 minutes),
   groups the entries into invoice lines (per project, activity, project and activity, or entry) and creates one
   Sales Invoice draft. A billing run does this for every ready customer of a period in the background and can be
   undone while none of its invoices is submitted. Today these steps are called from code
   (`stempelwerk/operations.py`); the billing page does not offer them yet.
4. **Export mark.** When a person submits the invoice, the app marks its entries as exported in Kimai after the
   submit is committed. When a mark cannot be set at once, the Timesheet keeps a pending flag and the next fetch
   tries again. Cancelling the invoice takes the mark back in the same way. A credit note never changes the mark.

## Requirements

- Frappe 16 and ERPNext 16. CI tests against v16.61.0 of both, on MariaDB 11.8.
- Python 3.14.
- A Kimai reachable over https (plain http is accepted only for `localhost` and `127.0.0.1`), and the API token of
  a Kimai user who may read the time entries of all users and set and take back the export mark.

The exact Kimai permissions are still to be confirmed against a real Kimai. The source of Kimai 2.74.0, as the
comments in `stempelwerk/kimai/client.py` and `stempelwerk/tests/fake_kimai.py` cite it, shows these on the role of
the API user:

| Permission | What it is needed for |
|---|---|
| `api_access` | any API call with a token |
| `view_own_timesheet`, `view_other_timesheet` | reading the entries of every user; without `view_other_timesheet` Kimai silently returns only the API user's own entries |
| `edit_export_own_timesheet`, `edit_export_other_timesheet` | setting the export mark |
| `edit_exported_timesheet` | taking the export mark back, since an exported entry is locked |

## What ERPNext needs before billing works

The app checks these and refuses with a message that names what is missing:

- **Stempelwerk Settings:** a Company and a Default invoice item. Without them the billing refuses to read the open
  entries, and fetching cannot be switched on without the default item.
- **The company has a default currency.** The draft is in that currency.
- **A fiscal year covers today,** the posting date of the draft.
- **A selling price list in the company's currency:** the customer's default price list, or else the default of
  the Selling Settings. No exchange rate is ever guessed.
- **A rate for every entry.** The app leaves the rates of a Timesheet empty so that ERPNext fills them from the
  Activity Cost or the Activity Type. A ready entry without a rate is left out and refuses the draft of its
  customer.
- **Overlapping time without employees.** When "Users must be mapped to employees" is unticked, ERPNext checks
  overlapping time per user rather than per employee, and the user is whoever runs the fetch. Two people working at
  the same time then collide: the second entry is not saved and the fetch log reports it as an overlap. The app
  neither reads nor changes the Projects Settings flag `ignore_user_time_overlap` that governs this check.

## Installation, to try it on a test site

Only on a site made for testing, with invented data. See the status above.

```sh
bench get-app https://github.com/codeministry/stempelwerk
bench --site <site> install-app stempelwerk
```

ERPNext must be installed on the site first; the app declares it as a required app.

## First steps

1. **Stempelwerk Settings.** Enter the Kimai address and the API token, choose the fetch interval and the start
   date (entries that began before it are never fetched), the company and the default invoice item, and decide
   whether users must be mapped to employees. Then tick "Fetch time entries from Kimai"; while it is unticked,
   nothing is fetched.
2. **Check Connection.** The button on the settings form asks Kimai for its version with the saved address and
   token, and either says which Kimai answered or why it could not connect.
3. **Kimai Mapping.** Create one row per Kimai customer, project, activity and user, with its Kimai ID and the
   ERPNext record it stands for. The billing page does not offer mapping yet.
4. **Fetch.** Wait for the scheduled fetch, or use "Fetch now" on the billing page. The Kimai Fetch Log shows what
   each run did.
5. **Billing page.** "Billing" in the Stempelwerk workspace, open to the Accounts Manager and the Accounts User.
   Today it shows the period, the state of the fetch and the customers with open hours, under construction beyond
   that.

## Removing the app

```sh
bench --site <site> uninstall-app stempelwerk
```

What stays: the Timesheets and the Sales Invoices, which are ERPNext documents, and the columns of the app's fields
on Timesheet with their values, the Kimai IDs among them, because Frappe keeps the column of a deleted custom field.
No form, report or API shows those fields any more. The export marks in Kimai stay as they are.

What goes: the app's DocTypes with their records (the settings with the Kimai address and the token, the mappings,
the fetch log and the billing runs), the custom fields on Timesheet and what Customize Form keeps about them, the
workspace, sidebar and dock entry, the copies Frappe keeps of deleted records of the app, versions, comments and
shares on them, the counters of the fetch log's naming series, the users' saved settings of the app's views, and
the scheduled job. A CI job removes the app from a site and checks each of these (`stempelwerk/tests/ci.py`).

## Development

Contributions follow [CONTRIBUTING.md](CONTRIBUTING.md): local checks, tests first, commits and pull requests.
[AGENTS.md](AGENTS.md) describes the layout of the repository and its guard rails.
Security reports go the way [SECURITY.md](SECURITY.md) describes.

## Documentation

A `docs/` folder that writes down every assumption about the Kimai API and about ERPNext with its source is still to
come. Until then, the sources are cited in the comments of the code, above all in `stempelwerk/kimai/client.py` and
`stempelwerk/tests/fake_kimai.py`.

## Disclaimer

Stempelwerk is distributed in the hope that it will be useful, but without any warranty, without even the implied
warranty of merchantability or fitness for a particular purpose. It creates invoice drafts from data another system
supplies; checking every draft before it is submitted, and the invoices that result, remains the responsibility of
whoever submits them. Kimai, Frappe and ERPNext are projects of their own; Stempelwerk is not affiliated with them.

## Licence

Copyright the Stempelwerk contributors. Stempelwerk is free software under the
[GNU Affero General Public License v3.0 or later](LICENSE).
