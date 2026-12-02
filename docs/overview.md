# The import overview

The page "Import overview" shows what the fetch has imported from Kimai: the Timesheets of a period, counted per
state and listed entry by entry, with the entries that still lack a mapping and a way to map them in place. It
creates no invoice and changes no Timesheet beyond its mapping. How an imported Timesheet gets onto an invoice with
ERPNext's own means is described [at the end of this page](#billing-an-imported-timesheet).

The page is built against one file, `stempelwerk/api_contract.py`: every method it calls, the arguments each
accepts, the shape of each answer and every code of a refusal. This page describes the server side from that file
and from the code behind it; the section [What the page shows](#what-the-page-shows) describes the user interface as
it is designed.

## The calls of the page

Each method is a whitelisted function in `stempelwerk/api.py` that accepts exactly one HTTP verb, checks who calls
(`check_access`), reads its arguments through the contract and then calls the function of the same name in
`stempelwerk/operations.py`. The table is `METHODS` in `stempelwerk/api_contract.py`.

| Method | Verb | Arguments | Answer |
|---|---|---|---|
| `setup_status` | GET | none | `enabled`, `complete`, `ready`, `problems`, `can_open_settings`: whether the import is set up, each gap a code (`disabled`, `address_missing`, `token_missing`, `start_date_missing`, `company_missing`), and whether the user may open the settings. Never any part of the token. |
| `fetch_status` | GET | none | `last_run`: the newest record of the fetch log with `name`, `started`, `finished`, `status` (`success`, `partial`, `failed`), `counts` and `error` (`code` and `message`, or null), or null before the first run. |
| `fetch_now` | POST | none | `queued`, `job`: queues one fetch unless one is queued or running already. Refused while fetching is switched off in the settings. When the run ends, its `fetch_status` answer is published to the user who asked as the realtime event `stempelwerk_fetch`. |
| `overview` | GET | `period`, `customer` | `period`, `customer`, `export_mark`, `totals`, `missing`, `customers`, `without_customer`: the numbers of a period, see below. |
| `entries` | GET | `period`, `customer`, `state`, `page` | `period`, `customer`, `state`, `page`, `page_size`, `total`, `remaining`, `more`, `entries`, `days`: one page of the list, see below. |
| `map` | POST | `kind`, `kimai_id`, `target` | `mapping`, `mapped`: saves the Kimai Mapping row and applies it to the open drafts of the same Kimai value; answers the name of the row and how many entries became mapped by it. |

`stempelwerk/operations.py` holds the same six functions for callers without the page (a console session, a test,
another app). They take values the contract has read already and apply no role check of the page; what they read is
still read with the rights of the session user.

### The period, the customer and the state

- **`period`** is required and has two forms: `YYYY-MM`, a calendar month, or `YYYY-MM-DD..YYYY-MM-DD`, two days
  with both included, the first not after the last and at most 366 days in all (`read_period`, `MAX_PERIOD_DAYS`).
  An entry belongs to the day its Timesheet starts (`start_date` of the Timesheet).
- **`customer`** is the name of an ERPNext Customer, or `<none>` for the entries without one, or left out for all
  (`NO_CUSTOMER`). A customer without entries in the period counts nothing and is not refused.
- **`state`** is one of `all`, `mapped`, `unmapped`, `mark_set`, `mark_pending`, left out for `all`
  (`StateFilter`). One state at a time, combined with the customer.
- **`page`** counts from 1, left out for 1, at most 10 000. A page holds 100 entries, the latest day and start
  first; a page after the last is answered empty, with the count.

What counts as an imported entry: a Timesheet with a Kimai ID that is not cancelled, drafts and submitted Timesheets
alike (`_in_period` in `stempelwerk/overview/rules.py`). Neither method refuses because the import is switched off
or not set up: what was imported stays readable, and `setup_status` tells the page what to say.

### The states of an entry

Every state is read from the fields the app keeps on the Timesheet
([app.md](app.md#what-the-app-adds-to-timesheet)), by `stempelwerk/overview/rules.py`:

| State | Read from | Meaning |
|---|---|---|
| `mapped` | Mapping State is exactly "Mapped" | Customer, project, activity type and, where the settings ask for it, employee are known. |
| `unmapped` | anything else, an empty state included | At least one Kimai value has no mapping. `missing` names the kinds, in the order Customer, Project, Activity, User. A mapped project that belongs to another customer than the mapped customer reads as Customer and Project. |
| mark `set` | Exported to Kimai holds a time | Kimai took the export mark the app set after the import. |
| mark `pending` | Kimai Export Pending is ticked and no time is kept | The Timesheet is stored and its entry is still to be marked; the next fetch tries again. |
| mark `none` | neither | The app neither marked the entry nor is about to. |
| stale `gone`, `changed` | Stale Reason | A submitted Timesheet that no longer matches Kimai. It stands beside the state of an entry and is no filter. |

An entry that cannot be mapped is imported all the same. It is kept as a draft Timesheet with what is known, the
missing kinds as its reason and the Kimai ids and names of all four parts, it is marked as exported in Kimai like a
mapped one, and no later fetch removes it. It stays in the list with its reason until a mapping resolves it
(`stempelwerk/tests/test_fetch_unmapped.py`, `stempelwerk/tests/test_overview_site.py`).

### The answer of `overview`

- `export_mark`: whether "Mark entries as exported after import" is ticked in the settings (`export_mark_on` in
  `stempelwerk/overview/site.py`). Unticked, the page hides the tiles, the column and the texts of the mark. The
  marks are counted and filtered by what the Timesheets hold in both cases.
- `totals`: entries and hours for `all`, `mapped`, `unmapped`, `stale`, `mark_set` and `mark_pending`. They follow
  the period and the customer, never the state filter.
- `missing`: how many unmapped entries lack a mapping of each kind (`Customer`, `Project`, `Activity`, `User`). An
  entry that misses two kinds is counted under both.
- `customers`: every customer of the period with `customer`, `label`, `entries`, `hours` and `unmapped`, in the
  order of the name shown; `without_customer`: entries and hours of the entries without a customer. Both follow the
  period alone, so the list of the customer filter stays whole while one customer is chosen.

### The answer of `entries`

`total` is the number of matching entries on all pages, `remaining` how many follow this page, `more` whether any
do. `days` holds, for each day on the page, the total of all its matching entries, also those on another page. Each
entry has:

| Key | Content |
|---|---|
| `timesheet` | the name of the Timesheet |
| `kimai_id` | the id of the entry in Kimai |
| `date`, `hours`, `description` | the day the Timesheet starts, its total hours as a number, the description of its row |
| `customer`, `project`, `activity`, `user` | each with `value` (the ERPNext record, or null when the part is not mapped), `label` (the name to show) and `kimai` (`id` and `name` of the Kimai value, read from the Kimai References on the Timesheet, or null when they cannot be read) |
| `state`, `missing` | `mapped` or `unmapped`, and the missing kinds |
| `stale` | `gone`, `changed` or null |
| `mark`, `marked_at` | `set`, `pending` or `none`, and the time Kimai took the mark |

So an unmapped entry names what to map without a request to Kimai: the part with `value` null carries the Kimai id
and name under `kimai`, which are the `kimai_id` and the text for the call `map`.

The totals, the customers and the days are grouped and summed by the database, and a page reads its hundred
Timesheets in one statement, so an answer takes a fixed number of statements however many entries the period holds
(`test_a_page_and_the_overview_take_a_fixed_number_of_statements_whatever_the_period_holds`).

### Refusals

A call the server refuses fails as Frappe fails any call: HTTP 417 for a validation error and 403 for a permission
error, with the translated message. Where the refusal has a stable code, the error response carries it at its top
level as `refusal` (`refusal_codes` and `contract` in `stempelwerk/api.py`):

| Code | When |
|---|---|
| `bad_period`, `bad_customer`, `bad_state`, `bad_page` | an argument of `overview` or `entries` the contract does not accept |
| `bad_kind`, `bad_kimai_id`, `bad_target` | an argument of `map` the contract does not accept |
| `not_permitted` | a user without a role of the page, or without the right the call needs |

Nothing is guessed: a value that could mean two things is refused.

## Who may do what

The app creates no role. The page is open to four roles of ERPNext: Accounts Manager, Accounts User, Projects
Manager and Projects User (`PAGE_ROLES` in `stempelwerk/api_contract.py`). The System Manager is not among them on
purpose. Every call needs one of these roles and, besides, a right on the DocType the work lands in, as the site
grants it (`NEEDS` and `check_access` in `stempelwerk/api.py`):

| Kind of call | Calls | Right needed besides a role of the page |
|---|---|---|
| page | `setup_status` | none |
| read | `overview`, `entries`, `fetch_status` | read Timesheet |
| fetch | `fetch_now` | create Timesheet |
| map | `map` | create Kimai Mapping; changing the target of a row that exists needs write |

What that means with the permissions ERPNext v16.61.0 ships for Timesheet
(`erpnext/projects/doctype/timesheet/timesheet.json`) and the ones the app ships for Kimai Mapping
(`stempelwerk/stempelwerk/doctype/kimai_mapping/kimai_mapping.json`), for a user who holds only the one role:

| Role | Open the page | Read the overview and the entries | Fetch now | Map |
|---|---|---|---|---|
| Accounts User | yes | yes | yes | yes, new rows only: the role may create Kimai Mappings but not change them |
| Accounts Manager | yes | no: ERPNext gives the role no right on Timesheet | no | yes, new rows and changed targets |
| Projects User | yes | yes | yes | no: the role has no right on Kimai Mapping |
| Projects Manager | yes | no: ERPNext gives the role no right on Timesheet | no | no |

A user usually holds several roles, and the rights add up: an Accounts Manager who is an Accounts User as well
reads, fetches and maps. A site that changes these permissions changes the page with them, and nothing in the app
overrides it. A call without its right is refused with `not_permitted`
(`test_a_role_of_the_page_without_the_right_to_read_timesheets_is_refused_with_the_code` in
`stempelwerk/tests/test_overview_site.py`).

These are rights on a DocType. Beyond them, which Timesheets a user sees is decided by Frappe alone: the overview
and the list read only Timesheets Frappe's own list query lets the session user read, so a role restricted to its
own documents, User Permissions on a link field of the Timesheet (a customer, a company, an employee), permission
query conditions and shares all apply, and no count and no row comes from a Timesheet the user may not read
(`_permitted` in `stempelwerk/overview/site.py`). The name shown for a customer or a project is read only from a
document the user may read or select; otherwise the page shows the name of the document, which the Timesheet itself
holds.

The settings are a matter of their own: Stempelwerk Settings can be read and written by the System Manager and the
Accounts Manager ([app.md](app.md#roles)).

## What the page shows

One working list in every width, in one column: no customer column, no second level and no tabs.

- **Toolbar.** The period, preset to the current month, with steps to the month before and after, and the customer
  filter: all customers, "Without customer", or one customer of the period with its entries and hours.
- **Fetch status.** When the last fetch ran, what it read, how many entries are unmapped and how many marks are
  pending, with a link to the fetch log, and "Fetch now", the only action of the page besides mapping. A failed run
  shows its error. The result of a run arrives over the realtime event and reloads the totals and the list with the
  same filters.
- **State totals.** One tile per state with the number of entries and the hours: All, Mapped, Unmapped, Mark set,
  Mark pending. Each tile is a filter of the list, one at a time. The totals follow the period and the customer and
  are always computed by the server. With the export mark switched off, the tiles of the mark are not shown.
- **The list.** The entries of the period, the customer and the state, latest day and start first, a hundred at a
  time with a button to load more. An entry shows its date, person, customer, project, activity, duration, its
  mapping state with the missing part, its export mark and a link to its Timesheet. Where a part is not mapped, the
  Kimai name stands in its place. A submitted Timesheet that no longer matches Kimai carries a note that it is
  stale. There is no selection and no amount: the page shows hours only.
- **Mapping in place.** An unmapped entry offers "Map": a form with the Kimai value, a link field for the ERPNext
  record and, when several parts are missing, a switch between them. Saving calls `map`, which applies the row to
  every open draft of the same Kimai value, so all rows of that value change without a fetch.
- **States of the page.** Loading, an empty period, an empty filter, an import that is not set up (with a link to
  the settings for those who may open them), no access, and an error with a way to try again.
- **In the address.** The period, the customer and the state are part of the address of the page, so a view can be
  reloaded and passed on. The page stores nothing per user.

Texts of the page are English in the source with a German row in `stempelwerk/translations/de.csv`.

## Billing an imported Timesheet

The app bills nothing; ERPNext does, with its own means. A person submits the Timesheet and uses "Create Sales
Invoice" on it, which calls `make_sales_invoice` (`erpnext/projects/doctype/timesheet/timesheet.py:550-602` at
v16.61.0) with the customer and the currency of the Timesheet and the item chosen in the dialog
(`timesheet.js:236-247`). That function refuses a Timesheet without billable hours and takes every billable row
that is on no invoice yet, with its billing hours and its billing amount; the item line gets the open hours as
quantity. The invoice can be saved only for a submitted Timesheet (`validate_time_sheets_are_submitted` in
`erpnext/accounts/doctype/sales_invoice/sales_invoice.py`), and submitting it writes the invoice onto the rows and
counts the Timesheet as billed.

What the fetch leaves on the Timesheet for this: the one row is billable and holds the hours of the Kimai entry as
billing hours, the Timesheet names the mapped customer, and the billing rate is left empty, so that ERPNext fills it
from the Activity Cost of the employee or from the Activity Type (`update_cost` in
`erpnext/projects/doctype/timesheet_detail/timesheet_detail.py:74-89`). The currency of the Timesheet is the
default currency of the site, as for a Timesheet made by hand. `stempelwerk/tests/test_erpnext_billing.py` walks
this path on a site: fetch, submit, pull, save and submit the invoice, without a difference in hours.

What to know before submitting:

- **Only a mapped entry can be submitted as it should be.** ERPNext checks the activity type of a row on submit, and
  an unmapped entry may lack it, its project or its customer. Map first; the overview lists what is missing.
- **A submitted Timesheet is no longer brought up to date.** ERPNext refuses to edit or delete it, so the fetch and
  a changed mapping leave it as it is and set the Stale Reason instead: "Changed" when the entry or its mapping
  changed, "Gone from Kimai" when the entry left Kimai's open set while it was expected there.
- **The app never looks at an invoice.** It reads, writes and hooks no Sales Invoice
  (`stempelwerk/tests/test_no_invoicing.py`); whether a Timesheet is billed is ERPNext's knowledge alone.
