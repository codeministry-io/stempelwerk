# Changelog

All notable changes to Stempelwerk are recorded in this file. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).
Each release gets a section headed `## [X.Y.Z] - YYYY-MM-DD`, which the release workflow copies into the release
notes.

## [Unreleased]

## [0.4.2] - 2026-12-30

Run `bench migrate` and `bench build --app stempelwerk` after the update.

### Changed

- With "Change in Kimai" off, the dialog that switches on the period, the hours budget or the numbers says which values
  the next run sends all the same, because the sync created the project, and which wait for the switch.
- A project number that another project in Kimai has is sent once, so it arrives where Kimai allows duplicate numbers.
  Where it does not, the other fields go as before and the sync log names the reason.
- After a move to a new Kimai address the period, the hours budget and the numbers go off, with a message, unless Kimai
  knows a mapped customer there by its number and its name. Switch them on again after a look at the changes.

### Fixed

- Saving a Kimai Connection no longer waits or fails while the sync sends a customer and its project to a Kimai that
  several companies share.
- A value of a project the sync created that could not go at first, such as an end before the start, goes once it is
  corrected, also with "Change in Kimai" off. For projects created with 0.4.1 it still waits for the switch.
- A project of a shared Kimai can no longer be mapped by hand in one company when its customer belongs to the connection
  of another. Mappings that exist stay as they are.
- A Sales Order no longer has the sync look at projects of another company.

## [0.4.1] - 2026-12-29

Run `bench migrate` and `bench build --app stempelwerk` after the update. Nothing new goes to Kimai until a person
switches it on.

### Added

- The period, the hours budget and the numbers of a released project can go to Kimai: expected start and end, a budget of
  hours for the project or per month, the project number, and the number and the date of the customer's order. Each of
  the three is switched on by itself in the Kimai Connection, off by default, after a look at every value that would
  change in Kimai. From then on ERPNext is right, and an empty field is emptied in Kimai.
- Two fields on Project: "Hours Budget" and "Per Month".
- The user of the API token needs `time_project` in Kimai for the hours budget; without it everything else goes, and the
  sync log says so.

### Changed

- Every assumption about Kimai is backed by the source of 2.78.0, the new form of its API tokens included.

### Fixed

- The import overview shows no entries and no numbers of another company to a user whose permission on Company is
  limited to single DocTypes.
- A new connection takes over the key of a formerly shared Kimai only from someone who may see every company it belongs
  to, and a fetch removes no draft of a company without a connection.
- Open drafts of an employee who moves to another company become unmapped at once, with the reason.
- A customer of a shared Kimai no longer ends up in the lists of two connections when a person and the sync name it at
  the same moment, and a deadlock ends one record of a run instead of the run.
- The sync no longer shows a customer that another connection to the same Kimai names, and sends no project under it.
- The form of a new record no longer shows the releases of the record opened before.
- Logs of background runs are written in the language of the System Settings, whoever started them.
- The dialog before withdrawing a release counts only what the next run really hides in Kimai.
- While the migration from 0.3.0 waits, the sync log names it instead of a missing address or token.
- When the settings of 0.3.0 name a company that is gone, the Error Log names the commands that help.
- The link to the customer in the hint of a project shows its keyboard focus.

## [0.4.0] - 2026-12-28

Several companies of one ERPNext site can import from Kimai, each through a connection of its own, also when they share
one Kimai. What goes from ERPNext to Kimai is now released record by record and connection by connection.

**A site that has the app already needs `bench migrate` and `bench build --app stempelwerk`, and a backup before both.**
Stop the scheduler and the workers first. The migrate turns the Stempelwerk Settings into the Kimai Connection of one
company, the one they name or the default company of the site, moves the API token there, and hands it every Timesheet,
mapping, note and log. It runs in one transaction, counts at its end and stops the migrate when anything would be left
behind. There is no way back but the backup. Three things to know before:

**The company of a Timesheet is now that of its connection.** 0.3.0 took it from the project. Time on a project or by an
employee of another company becomes unmapped until that company has a connection of its own; the migrate names how many
mapped projects and employees that concerns. When that second connection leads to the same Kimai, the first one imports
nothing either until its own Kimai customers are chosen: its list is empty after the migrate.

**There is no mode "All" any more.** What went to Kimai under it stays released, but a new customer, project or activity
type goes there only once a person releases it.

**Where the old settings name no company and the site has no default company, or they name one that is gone, nothing is
changed,** and the app exchanges nothing with Kimai until a company is named and the migration was run by hand; a second
`bench migrate` does not repeat it. The steps are in `docs/app.md` under "Coming from version 0.3.0".

### Added

- The DocType Kimai Connection, one per company: address, token, fetch interval, start date, switches, customers and the
  state of the last fetch. Each connection has its own schedule, job, lock, mappings and logs, so a Kimai that does not
  answer holds up no other company.
- Several companies in one Kimai: with a second connection to the same Kimai, each lists the Kimai customers of its
  company and imports only their entries. No customer can stand in two lists. Entries of a customer in no list are
  counted in the fetch log ("Entries in No Connection"), named per customer, and neither imported nor marked.
- "Release for Kimai" and "Withdraw release" in the lists of Customer, Project and Activity Type, for many records at
  once, and the section "Released for Kimai" on each record. A release is a document of its own, Stempelwerk Release,
  and counts for one connection. A project can be released only for the connection of its company and loses its release
  when it changes the company.
- "Move to a new Kimai address" in the menu of a connection, for the same Kimai at a new address. It asks for the token
  again and checks that the Kimai there knows a mapped customer by id and name. Where companies share the Kimai, only
  someone who may see all of its connections can move one.
- In the import overview and on the dashboard, a choice of the company (`company` in the address), the state of each
  connection in a row of its own, and "Retry" for the one that failed. An entry names its company where several may
  appear.
- On Timesheet, the fields "Provider" and "Imported for", and the hidden "Entry Key", which keeps an entry from being
  stored twice.
- User Permissions on Company apply to everything the app shows and starts, realtime events included. The stored company
  of a document decides, whatever a request names.
- A connection that joins the Kimai of another one needs a token Kimai accepts, and can name only customers Kimai shows
  to that token.
- The methods `release` and `withdraw`, which require a `company`, and `releases` of `stempelwerk.api`.
- The reasons "Project of other Company" and "Employee of other Company" on an unmapped Timesheet, and the sync code
  `customer_not_released`.
- Customers restricted to companies in ERPNext ("Restrict to Companies") are kept out of the connections of the other
  companies: their time stays unmapped with the reason "Customer of other Company", they can be neither mapped nor
  released there, and a restriction set later takes the release back. A submitted Timesheet is left as it is.
- The page "About Stempelwerk" (`/desk/stempelwerk-about`), in the place of the tab in the settings.
- A CI step that fills a site with version 0.3.0, migrates it twice and fetches and syncs again.

### Changed

- "Settings" in the sidebar and in the menu of the pages opens the list of the Kimai Connections.
- The methods of `stempelwerk.api` take a `company`: `map`, `sync_plan`, `sync_confirm` and `sync_now` require it;
  `setup_status`, `fetch_status`, `fetch_now`, `overview` and `entries` take all permitted companies without it.
  `setup_status`, `fetch_status` and `fetch_now` answer with a list, `connections`.
- The three kinds of the master data sync are switches, on or off, and send the released records alone. Switching a kind
  on sends what is released for it by then.
- A released project no longer takes its customer along. It waits, says so once in the sync log, and follows when the
  customer is released. A customer is shown and hidden by its own release and use alone.
- "Kimai ID" on Timesheet is no longer unique, since two Kimais may use the same id. New mappings are named after their
  connection; existing ones keep their names.
- A connection that has Timesheets or mappings can be neither deleted nor led to another Kimai.
- The fields of the app on Timesheet are written by the app alone. A value sent with a Timesheet over the API or a Data
  Import is not taken.
- A record whose release was withdrawn is hidden in Kimai and nothing else of it is sent there. Until now a later change
  of its name still went there.
- A Timesheet that is deleted and restored knows its Kimai entry again only when that was not imported anew meanwhile.
- Permissions a site had set for the Stempelwerk Settings are carried over to the Kimai Connections and reported.
- The assumptions about the Kimai API are checked against Kimai 2.77.0. CI runs Frappe v16.68.0 and ERPNext v16.64.1.

### Removed

- The Stempelwerk Settings as a form. The DocType stays for one version, read by nothing but the migration.
- The mode "All" of the master data sync, and the field "Sync to Kimai" on Customer, Project and Activity Type. Its
  column stays in the database, unseen.
- The setup problem `company_missing` of `setup_status`, since a connection always has a company.

## [0.3.0] - 2026-12-20

The app opens on a dashboard of its own, the import overview has a period picker and more room, and the settings are
sorted into tabs. What the app reads from Kimai, stores as Timesheets and writes back to Kimai is that of 0.2.1.

**A site that has the app already needs `bench migrate` and `bench build --app stempelwerk`:** the migrate brings the
new page, the sidebar and the tabs of the settings, the build the second bundle. No setting changes its value.

### Added

- The page "Dashboard" (`/desk/stempelwerk-dashboard`): the state of the import with "Fetch now", and four tiles, the
  hours and the entries of the running month, the unmapped entries and the entries whose export mark is pending, or
  the outdated Timesheets while the mark is switched off. Each tile opens the import overview on what it counts.
  While nothing was ever fetched, three first steps take their place. It is open to the roles of the import overview
  and shows no money.
- In the import overview, the filter "Outdated" (`state=stale`) with a tile of its own: the submitted Timesheets that
  no longer match Kimai.
- In the import overview, the chosen customer as a chip that removes the filter, and "Mappings" in the menu of the
  page.
- In the Stempelwerk Settings, the tab "About Stempelwerk": the installed version, the licence, the disclaimer and
  the links to the source code, the documentation and the place to report a problem.

### Changed

- The period of the import overview is chosen from the months of a year, from a quick choice or with two date fields
  of the desk.
- The import overview keeps a margin of its own in the desk, its ten columns fit a page element of 1200 pixels, and
  the state of the fetch is never cut off beside its action. The foot of the list says how many entries are shown and
  the hours of all of them.
- The sidebar of the app holds the dashboard, the import overview and the settings, and the app opens on the
  dashboard.
- The form of the Stempelwerk Settings has the tabs "Connection", "Timesheets", "Master data sync" and "About
  Stempelwerk".

### Fixed

- The import overview says when the last fetch ran in words again, such as "12 minutes ago". On Frappe 16.61.0 it
  showed the bare time of the server with its fractions of a second.
- The links of the pages to a Timesheet, the fetch log, the mappings and the settings open within the desk again. On
  Frappe 16 they loaded the whole desk anew.
- What the import overview could not read is said on the page alone. The desk opened a dialog with the same message,
  also while another page was open.
- "Fetch now" no longer loses sight of the fetch it asked for when an answer from before it arrives late.
- The hours of all entries are shown only beside the list they belong to, not beside that of the next customer.

## [0.2.1] - 2026-12-13

No change to the app: the code, the DocTypes, the fields and the scheduled jobs are those of 0.2.0, so a site that
runs 0.2.0 needs no `bench migrate` for this version. 0.2.1 is the first version with an annotated tag, which a
build that installs the app with `bench get-app` from a tag can pin and check; the tag `v0.2.0` stays as it is.

### Changed

- The start page of the documentation site at https://codeministry-io.github.io/stempelwerk/ now shows all three
  diagrams, each linking to its interactive version, beside the list of pages. Every other page is headed by the
  logo of the app as the link back to the start page, and both readmes link the site.
- The guard rail in `AGENTS.md` on what the app changes in Kimai names the master data sync beside the export mark,
  each behind its switches, and the tests that hold it.

## [0.2.0] - 2026-12-03

Stempelwerk no longer creates invoices. It imports time entries from Kimai as Timesheets, marks them as exported in
Kimai and shows what it imported; billing a Timesheet is done with ERPNext's own "Create Sales Invoice". New is the
master data sync, which keeps the customers, projects and activity types of ERPNext in Kimai. It ships switched
off.

**A site that has the app already needs `bench migrate`** for the master data sync: it creates the DocTypes Kimai
Sync Item, Kimai Sync Log and Kimai Sync Log Detail, the field "Sync to Kimai" on Customer, Project and Activity
Type, the new fields of Kimai Mapping and of the settings, and the scheduled job of the sync. Until a kind is
switched on in the Stempelwerk Settings nothing goes to Kimai.

**If you tried 0.1.0 on a site:** the first `bench migrate` with this version removes the page "Billing", the
DocTypes Billing Run and Billing Run Customer (their tables stay in the database, unseen), the Print Format
"Activity Report", the fields of the app on Sales Invoice and Sales Invoice Item, the field "Exclusion Reason" on
Timesheet and the setting "Default invoice item". The columns of the removed fields stay in the database, unseen.
Timesheets and Sales Invoices stay, drafts included. No patch converts the rest: a Timesheet keeps the state 0.1.0
wrote until a fetch or a mapping writes it again, an exclusion is not kept, and the first fetch marks every open
entry it has a Timesheet for as exported in Kimai unless "Mark entries as exported after import" is unticked before.
The details are in `docs/app.md` under "Coming from version 0.1.0".

### Added

- The master data sync from ERPNext to Kimai: a Customer, a Project or an Activity Type that is created or changed
  in ERPNext is created in Kimai under the same name, or taken over from a record of that name Kimai holds
  already, and mapped; a changed name and the changed customer of a project follow; a record that is disabled,
  completed, cancelled, inactive or deleted in ERPNext is hidden in Kimai and shown again once it is back in use.
  Only the name, the visibility and the customer of a project are sent, a project always under the Kimai customer
  of its customer, an activity type as a global activity. Nothing is ever deleted in Kimai, and no save in ERPNext
  calls Kimai: a save writes a note, and a queued run and a scheduled one every 15 minutes send it.
- In the Stempelwerk Settings, the section "Master data sync": a mode per kind (Customers, Projects, Activity
  types: Off, Released only, All), shipped Off, and the switches "Create in Kimai", "Change in Kimai" and "Hide and
  show in Kimai", shipped ticked and ticked by a migrate on a site whose settings were saved before they existed.
  A kind cannot be switched on while the Kimai address or the token is missing.
- The check field "Sync to Kimai" on Customer, Project and Activity Type, which releases one record in the mode
  "Released only" and is a filter of the list. A released project takes its customer along.
- The reconciliation: "Reconcile with Kimai" on the settings form compares the customers, projects and activity
  types of both systems by their exact names, shows per kind what it would map, create in Kimai and leave open
  with the reason, and writes only when the plan on the screen is confirmed and still current. A plan lists at most
  100 records per list and a confirmation writes the listed ones and no other; the plans after it hold the rest.
  "Sync now" beside it queues a run and says how many records wait for Kimai. Both are for the System Manager
  alone.
- The DocTypes Kimai Sync Log with Kimai Sync Log Detail, one record per run that had something to do with its
  counters (created, updated, hidden, mapped, failed, still open) and the reason of each failed record, kept for
  90 days, and Kimai Sync Item, the note of a record that waits for Kimai. Both are read by the System Manager
  alone and written by the sync alone.
- On Kimai Mapping, the read-only fields "Sent Fingerprint" and "Hidden in Kimai", the bookkeeping of the sync.
- A record that cannot be sent is reported with a stable code and a sentence: one that failed at an outage stays
  pending and is caught up by the scheduled run, one that Kimai or a rule of the app refuses is reported once and
  sent again when what stood in its way has changed. A 403 names the Kimai permission of the refused call.
- Documentation of the master data sync (`docs/sync.md`), and in `docs/kimai.md` every assumption about the lists,
  the creating and the changing of customers, projects and activities with its source in Kimai 2.74.0 and the
  permissions the token's user needs for the sync. None of it has run against a real Kimai yet.
- The export mark after the import: once the Timesheets of a fetch are stored and committed, their entries are
  marked as exported in Kimai, so the next fetch does not read them again. A mark Kimai did not take at once stays
  pending on the Timesheet, is named in the fetch log and is caught up by the next fetch.
- The release on delete: deleting an imported Timesheet takes the export mark of its entry back in Kimai first, so
  the next fetch imports the entry again. While Kimai cannot do that, the delete is refused with the reason.
- Two switches in the Stempelwerk Settings under "Actions in Kimai": "Mark entries as exported after import" and
  "Release the mark when a Timesheet is deleted". Both are ticked as shipped and on a site whose settings were saved
  before they existed. With the mark unticked the app sends Kimai no request that changes a time entry.
- The import overview: the imported entries of a period and a customer in numbers per state (mapped, unmapped, mark
  set, mark pending) and as a list in pages, with the missing part and the Kimai value of every unmapped entry, read
  with the rights of the user who asks. It is open to the Projects Manager and the Projects User as well as to the
  Accounts Manager and the Accounts User.
- On Timesheet, the field "Exported to Kimai" with the time Kimai took the mark; the fetch log counts the entries
  marked as exported.
- Documentation of the import overview and of the way from a Timesheet to an invoice with ERPNext
  (`docs/overview.md`).

### Changed

- An entry that cannot be mapped is imported, marked and kept like any other, as unmapped with the missing part as
  its reason, and is listed on the import overview until a mapping resolves it.
- The state of a Timesheet is "Mapping State" with Unmapped and Mapped, instead of "Billing State" with Unmapped,
  Ready and Excluded.
- The export mark no longer follows an invoice: submitting or cancelling a Sales Invoice changes nothing in Kimai.
- A Timesheet whose entry the app marked is no longer expected in Kimai's open set, so it is neither removed nor
  reported as gone when a later fetch does not read it.
- A fetch needs the Kimai address, the token, the start date and the company; the default invoice item is gone.

### Removed

- The invoicing flow: rounding, grouping, the invoice preview, Sales Invoice drafts, the activity report with its
  Print Format, billing runs with the DocTypes Billing Run and Billing Run Customer, excluding and including entries,
  and the billing page.
- Everything the app added to Sales Invoice and Sales Invoice Item: its fields and its hooks on submit and cancel.
- The setting "Default invoice item" and the field "Exclusion Reason" on Timesheet.
- The documentation of billing (`docs/billing.md`) and the diagram of the invoice submit.

## [0.1.0] - 2026-12-02

The first version. It was recorded here but never released: no tag and no release carry it, so it names the state
of the main branch on that day. It is tested on a Frappe 16 site with ERPNext 16 and against a rebuilt Kimai that follows Kimai's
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

[Unreleased]: https://github.com/codeministry-io/stempelwerk/compare/v0.4.2...main
[0.4.2]: https://github.com/codeministry-io/stempelwerk/releases/tag/v0.4.2
[0.4.1]: https://github.com/codeministry-io/stempelwerk/releases/tag/v0.4.1
[0.4.0]: https://github.com/codeministry-io/stempelwerk/releases/tag/v0.4.0
[0.3.0]: https://github.com/codeministry-io/stempelwerk/releases/tag/v0.3.0
[0.2.1]: https://github.com/codeministry-io/stempelwerk/releases/tag/v0.2.1
[0.2.0]: https://github.com/codeministry-io/stempelwerk/releases/tag/v0.2.0
[0.1.0]: https://github.com/codeministry-io/stempelwerk/releases/tag/v0.1.0
