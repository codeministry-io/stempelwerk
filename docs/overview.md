# The import overview

The page "Import overview" shows what the fetch has imported from Kimai: the Timesheets of a period, counted per state
and listed entry by entry, with the entries that still lack a mapping and a way to map them in place. It shows one
company or all the user may see. It creates no invoice and changes no Timesheet beyond its mapping. How an imported
Timesheet gets onto an invoice with ERPNext's own means is described [at the end of this
page](#billing-an-imported-timesheet).

The page is built against one file, `stempelwerk/api_contract.py`: every method it calls, the arguments each
accepts, the shape of each answer and every code of a refusal. This page describes the server side from that file
and from the code behind it; the section [What the page shows](#what-the-page-shows) describes the user interface as
the components under `stempelwerk/public/js/import/` build it.

## The calls of the page

Each method is a whitelisted function in `stempelwerk/api.py` that accepts exactly one HTTP verb, checks who calls
(`check_access`), reads its arguments through the contract and then calls the function of the same name in
`stempelwerk/operations.py`. The table is `METHODS` in `stempelwerk/api_contract.py`.

| Method | Verb | Arguments | Answer |
|---|---|---|---|
| `setup_status` | GET | `company` | `connections`: per connection `company`, `enabled`, `complete`, `ready`, `problems` and `can_open_settings`: whether the import of this company is set up, each gap a code (`disabled`, `address_missing`, `token_missing`, `start_date_missing`), and whether the user may open the connection. `can_create`: whether the user may make a connection. Never any part of the token. |
| `fetch_status` | GET | `company` | `connections`: per connection `company`, `enabled`, `last_run`, `running`, `queued` and `export_mark`. `last_run`: the newest record of its fetch log with `name`, `started`, `finished`, `status` (`success`, `partial`, `failed`), `counts` and `error` (`code` and `message`, or null), or null before the first run. A user who may not read the DocType Kimai Fetch Log, which the app grants to the System Manager, the Accounts Manager and the Accounts User and not to the two project roles of the page, gets of `counts` only the counters the page draws its line from (`read`, `refused`, `not_saved`, `unmapped`, `export_pending`, `own_only`) and null as the `message` of the error: the code says that and why the run failed, the sentence stays a field of the log. `running`: whether a fetch runs at this moment, the scheduler's or one asked for. `queued`: whether a fetch asked for with `fetch_now` waits in the queue. `export_mark`: whether the export mark is switched on. The page shows a fetch as under way while `running` or `queued` is true. |
| `fetch_now` | POST | `company` | `connections`: per connection `company`, `queued`, `job`. Queues one fetch per connection unless one is queued or running already. Without a company it takes every connection the user may see that is switched on, and is refused when there is none; for a named company it is refused while its fetching is switched off. When a run ends, the `fetch_status` answer for its connection is published as the realtime event `stempelwerk_fetch` to every user of the page who may see the company and to the user who asked, to each one as that user would get it from `fetch_status` (the event goes to the room of one user at a time, `frappe/realtime/__init__.py:71-73` at v16.61.0); `running` is false in it, and `queued` says whether another fetch waits behind the run. |
| `overview` | GET | `period`, `customer`, `company` | `period`, `customer`, `company`, `export_mark`, `totals`, `missing`, `customers`, `without_customer`: the numbers of a period, see below. |
| `entries` | GET | `period`, `customer`, `state`, `page`, `company` | `period`, `customer`, `state`, `company`, `page`, `page_size`, `total`, `remaining`, `more`, `entries`, `days`: one page of the list, see below. |
| `map` | POST | `company`, `kind`, `kimai_id`, `target` | Saves the Kimai Mapping row of the connection and applies it to its open drafts of the same Kimai value. The company is required: the same Kimai id may mean something else in another connection. For a project of a Kimai that several connections share it asks Kimai first and is refused when the customer belongs to another connection or Kimai cannot say. `mapping`: the name of the row. `mapped`: the drafts it made mapped. `unmapped`: the drafts of the Kimai value that still miss another mapping. `not_saved`: the Timesheets it could not change, a submitted one that is stale now or a draft ERPNext refused to save. `affected`: every Timesheet of the Kimai value the page may show differently now, each with `timesheet`, `state`, `missing` and `stale`, in the order of their names and at most 500 (`MAX_AFFECTED`); `affected_total` counts them all, and `affected_more` says that the list was cut. |

The contract also holds the methods the desk calls elsewhere: `release`, `withdraw` and `releases`
([sync.md](sync.md#releasing-over-the-api)) and `sync_plan`, `sync_confirm`, `sync_now`,
`project_fields_plan`, `project_fields_on` and `project_fields_off`
([sync.md](sync.md#the-plan-on-the-screen-and-the-confirmation)).

`stempelwerk/operations.py` holds the same functions for callers without the page (a console session, a test,
another app). They take values the contract has read already and apply no role check of the page; what they read is
still read with the rights of the session user.

### The company, the period, the customer and the state

- **`company`** is the name of a Company, or left out for every company the user may see. It means the company an entry
  was imported for ("Imported for" on the Timesheet), not the one a person gave the Timesheet since. A company the user
  may not see, one without a connection and one that does not exist are refused alike as `not_permitted`. The entries of
  a company whose connection was deleted stay readable.

- **`period`** is required and has two forms: `YYYY-MM`, a calendar month, or `YYYY-MM-DD..YYYY-MM-DD`, two days
  with both included, the first not after the last and at most 366 days in all (`read_period`, `MAX_PERIOD_DAYS`).
  An entry belongs to the day its Timesheet starts (`start_date` of the Timesheet).
- **`customer`** is the name of an ERPNext Customer, or `<none>` for the entries without one, or left out for all
  (`NO_CUSTOMER`). A customer without entries in the period counts nothing and is not refused.
- **`state`** is one of `all`, `mapped`, `unmapped`, `mark_set`, `mark_pending`, `stale`, left out for `all`
  (`StateFilter`). One state at a time, combined with the company and the customer.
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
| `mapped` | Mapping State is exactly "Mapped" | Customer, project, activity type and, where the connection asks for it, employee are known. |
| `unmapped` | anything else, an empty state included | At least one Kimai value has no mapping. `missing` names the kinds, in the order Customer, Project, Activity, User. A mapped project that belongs to another customer than the mapped customer reads as Customer and Project; a project or an employee of another company than the connection's reads as Project or User, a customer restricted to other companies as Customer. |
| mark `set` | Exported to Kimai holds a time | Kimai took the export mark the app set after the import. |
| mark `pending` | Kimai Export Pending is ticked and no time is kept | The Timesheet is stored and its entry is still to be marked; the next fetch tries again. |
| mark `none` | neither | The app neither marked the entry nor is about to. |
| stale `gone`, `changed` | Stale Reason | A submitted Timesheet that no longer matches Kimai. It stands beside the state of an entry; the filter `stale` lists these. |

An entry that cannot be mapped is imported all the same. It is kept as a draft Timesheet with what is known, the
missing kinds as its reason and the Kimai ids and names of all four parts, it is marked as exported in Kimai like a
mapped one, and no later fetch removes it. It stays in the list with its reason until a mapping resolves it
(`stempelwerk/tests/test_fetch_unmapped.py`, `stempelwerk/tests/test_overview_site.py`).

### The answer of `overview`

- `export_mark`: whether "Mark entries as exported after import" is ticked in the connection of the company, or, without
  a company, in any connection the user may see (`export_mark_on` in `stempelwerk/overview/site.py`). Unticked, the page
  hides the tiles, the column and the texts of the mark. The marks are counted and filtered by what the Timesheets hold
  in both cases.
- `totals`: entries and hours for `all`, `mapped`, `unmapped`, `stale`, `mark_set` and `mark_pending`. They follow
  the company, the period and the customer, never the state filter.
- `missing`: how many unmapped entries lack a mapping of each kind (`Customer`, `Project`, `Activity`, `User`). An
  entry that misses two kinds is counted under both.
- `customers`: every customer of the period with `customer`, `label`, `entries`, `hours` and `unmapped`, in the
  order of the name shown; `without_customer`: entries and hours of the entries without a customer. Both follow the
  company and the period alone, so the list of the customer filter stays whole while one customer is chosen.

### The answer of `entries`

`total` is the number of matching entries on all pages, `remaining` how many follow this page, `more` whether any
do. `days` holds, for each day on the page, the total of all its matching entries, also those on another page. Each
entry has:

| Key | Content |
|---|---|
| `timesheet` | the name of the Timesheet |
| `company` | the company the entry was imported for |
| `kimai_id` | the id of the entry in Kimai |
| `date`, `hours`, `description` | the day the Timesheet starts, its total hours as a number, the description of its row |
| `customer`, `project`, `activity`, `user` | each with `value` (the ERPNext record, or null when the part is not mapped), `label` (the name to show) and `kimai` (`id` and `name` of the Kimai value, read from the Kimai References on the Timesheet, or null when they cannot be read) |
| `state`, `missing` | `mapped` or `unmapped`, and the missing kinds |
| `stale` | `gone`, `changed` or null |
| `mark`, `marked_at` | `set`, `pending` or `none`, and the time Kimai took the mark |

So an unmapped entry names what to map without a request to Kimai: the part with `value` null carries the Kimai id and
name under `kimai`, which are the `kimai_id` and the text for the call `map`, and with `company` the connection to map
it in.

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
| `bad_company` | a company that is missing where one is required, or that is no name |
| `bad_kind`, `bad_kimai_id`, `bad_target` | an argument of `map` the contract does not accept |
| `not_permitted` | a user without a role of the page or without the right the call needs, or a company the user may not see |

Nothing is guessed: a value that could mean two things is refused.

## Who may do what

The app creates no role. The page is open to four roles of ERPNext: Accounts Manager, Accounts User, Projects
Manager and Projects User (`PAGE_ROLES` in `stempelwerk/api_contract.py`). The System Manager is not among them on
purpose. Every call needs one of these roles and, besides, a right on the DocType the work lands in, as the site
grants it (`NEEDS` and `check_access` in `stempelwerk/api.py`):

| Kind of call | Calls | Right needed besides a role of the page |
|---|---|---|
| page | `setup_status` | none |
| release | `release`, `withdraw`, `releases` | write on each record named, asked record by record |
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

These are rights on a DocType. Beyond them, which Timesheets a user sees is decided by Frappe: the overview
and the list read only Timesheets Frappe's own list query lets the session user read, so a role restricted to its
own documents, User Permissions on a link field of the Timesheet (a customer, a company, an employee), permission
query conditions and shares all apply, and no count and no row comes from a Timesheet the user may not read
(`_permitted` in `stempelwerk/overview/site.py`). The name shown for a customer or a project is read only from a
document the user may read or select; otherwise the page shows the name of the document, which the Timesheet itself
holds.

**A User Permission on Company limits all of it:** the companies the page offers, the connections it reports on, the
numbers, the list, what "Fetch now" starts, the mapping and the realtime event (`stempelwerk/companies.py`,
`stempelwerk/tests/test_overview_company.py`, `stempelwerk/tests/test_company_permissions.py`). One that is limited to a
single DocType counts here as well. A Timesheet names two companies, the one whose connection imported it and the one it
is booked for; the user has to be allowed both.

The connections are a matter of their own: a Kimai Connection can be read and written by the System Manager and the
Accounts Manager ([app.md](app.md#roles)).

## What the page shows

The page is the desk page `stempelwerk-import`, reached at `/desk/stempelwerk-import`, from the
sidebar of the app and from the [dashboard](app.md#the-dashboard). Its head carries the brand mark before the title "Import overview". It is one
working list in every width, in one column: no customer column, no second level and no tabs. The width of the
page's own element decides between three arrangements: below 768 pixels, from 768 and from 1200.

### In the address

The period, the customer, the state and the company are the query string of the page's address, in this order:
`?period=2026-12&customer=CUST-0001&state=unmapped&company=Example%20Ltd`. `period` is a month or a range of days as the
contract takes it, `customer` the name of a Customer or `<none>` for the entries without one, `state` one of `mapped`,
`unmapped`, `mark_set`, `mark_pending` and `stale`, `company` the name of a Company; all customers, all states and all
companies are left out. An address without a period gets the running month of the site written into it. A value the page
does not know falls back to its default, so a hand-edited address never sends the server something the page did not
mean. A view can be reloaded and passed on, the browser's back and forward move between views, and the page stores
nothing per user. The desk keeps the page alive while a person works elsewhere in it; shown again at another address it
loads that view, and shown again at the same address it reads the totals, every page of the list shown and the fetch
status again, the rows staying in place until the new ones are there and the focus returning to the entry that held it.

The desk's router copies the query parameters of every address it reads into the global `frappe.route_options`
(`frappe/public/js/frappe/router.js:210-217` and `800-817` at v16.61.0, `parse` and `set_route_options_from_url`), where
the next list or new document of the desk takes them for its filters or defaults. So each time the page reads its
address, when it starts, when it is shown again and on back and forward, it takes `period`, `customer`, `state` and
`company` out of them again, each only while it holds the value of the address; a key of another view, or one of these
with another value, stays (`forget_route_options` in `stempelwerk/public/js/import/route.js`).

### Toolbar and fetch

- **Period.** The month shown by its name, with a step to the period before and after. The button opens
  a quick choice (this month, the previous month, this quarter of the calendar, this year up to today), the months
  of a year under its heading with a step to the year before and after, and a custom range of two days, at most 366
  days, in the date fields of the desk. The months have their short names in the language of the user; those after
  the running month of the site cannot be chosen. The arrow keys move between the months, Page Up and Page Down
  between the years, Enter chooses, Escape closes.
- **Company.** Shown only to a user who may see more than one, or when the address names one that cannot be shown: "All
  permitted companies" or one of them, a sheet from the bottom below 768 pixels, a popover from there. A chosen customer
  that has no entries at the new company in this period is lifted, and the page says so.
- **Customer.** All customers, the entries without a customer with their count, or one customer of the period with
  its entries, its hours and how many of them are unmapped, with a search field: a sheet from the bottom below 768
  pixels, a popover from there. A chosen customer is a chip with a button that removes it. While a company, a customer
  or a state is set, "Reset filters" lifts them all.
- **Fetch status.** When the last fetch ended, what it read, how many entries are unmapped or were not saved and how
  many marks are pending, in at most two lines below 1200 pixels and as a pill from there. Its dot is green only
  when nothing is open, orange for what is open, red for a failed run, which shows its error and "Retry", blue while
  a fetch is under way and gray before the first. "Details" leads to the record of the run in the Kimai Fetch Log
  and is shown only to a user who may read that DocType.
- **Several connections.** With more than one connection in view the line speaks for all of them: how many failed, that
  a fetch is under way, or when the latest one ended with the counts added up. "Details" then opens a row per
  connection, a sheet below 768 pixels and a popover from there: first the failed ones, then partial, incomplete,
  running, done, never fetched and switched off, by name within each. A failed row has a "Retry" that fetches its
  company alone. At most five rows stand open, on a phone with four or more only those that need a look; a button shows
  the rest.
- **"Fetch now"** stands beside its status in every width and is the only action of the page besides mapping; it
  fetches the chosen company, or every permitted connection that is switched on; below
  768 pixels it is a symbol. While a fetch is under way, asked for here, running or queued, the button is busy. The
  result arrives as the realtime event and reloads the totals and every page of the list shown, with the same
  filters and without a reload of the page; the rows it brings glow once. In case the event never arrives, the page
  reads `fetch_status` again every five seconds while a fetch is under way, one request at a time, and stops when
  none runs or waits; after twelve failed reads in a row it shows the failure with "Retry" instead.
- **A fetch status that could not be read** is told apart from a failed fetch: the line says that the state of the
  fetch could not be read, and its "Retry" reads `fetch_status` again. Only the "Retry" of a fetch that failed, or
  that the server refused to start, fetches again; a read that failed never starts a fetch, which would mark
  entries in Kimai. When the page had been following a fetch until its reads failed and that fetch is over by the
  time of the "Retry", the totals and the list are read again as on its event, so they belong to the run the line
  names.

### State totals

One tile per state with the number of entries and the hours: All, Mapped, Unmapped, Mark set, Mark pending and
Outdated, the submitted Timesheets that no longer match Kimai. Each tile is a filter of the list, one at a time, and
pressing the pressed tile again lifts it. Below 768 pixels two states stand in a row and there is no tile "All". The
totals follow the company, the period and the customer, never the state, and are always computed by the server. With
the export mark switched off, the tiles, the column and the texts of the mark are not shown.

### The list

The entries of the company, the period, the customer and the state, latest day and start first, a hundred at a time with
"Load more" and the number that remain; the focus then moves to the first of the new entries. Its head says what is
shown: entries, hours and the filters set. Its foot says how many of the entries are shown and the hours of all of them,
those not loaded yet included, as the server counts them; from 1200 pixels it stays in view while the rows scroll. While
entries are unmapped, a notice above the list names how many and which parts are missing, with a way to them. There is
no selection and no amount: the page shows hours only. A part without a mapping shows its Kimai name, set apart; a
submitted Timesheet that no longer matches Kimai carries the gray pill "Outdated"; an unmapped entry has an orange edge
and "Map". While entries of several companies may stand in the list, each one names its company.

| Width | What a row shows |
|---|---|
| below 768 pixels | Grouped by day, each day with its total. Person and customer with the duration, then project and activity, then the state as text with "Map". The first line is the link to the Timesheet and covers the row. |
| from 768 pixels | A grid with five columns: date; customer and project above activity and person, with what is missing, its Kimai value and "Map" below; duration; mapping state above export mark; a link to the Timesheet. |
| from 1200 pixels | A grid with ten columns: date, person, customer, project above the description, activity, duration, mapping with the missing parts, export mark, the Timesheet by its name above the Kimai id, and "Map". The list scrolls for itself below its sticky head. |

### Mapping in place

"Map" on an unmapped entry opens one form in every width, a sheet from the bottom below 768 pixels and a row below
the entry from there: the Kimai value by its name, a Link field of the desk for the ERPNext record (Customer,
Project, Activity Type or Employee), which offers only what the company of the entry may use
(`stempelwerk/search.py`), a switch between the parts when several are missing, and the sentence that
the mapping applies to all entries of that Kimai value and to future fetches. Saving calls `map`; the rows of the
same Kimai value switch from its answer without a fetch, the totals are read again, and the focus returns to the
entry. Under the filter "Unmapped" the rows stay where they are until the filter or the period changes. A refusal
stands in the form, which stays open. The button is offered to everybody who sees an unmapped entry; whether the
mapping is saved follows the rights on Kimai Mapping ([Who may do what](#who-may-do-what)), and a user without
them is told so in the form.

### States of the page

Loading, with skeletons in the shape of what follows; a period without entries, with "Fetch now" and the period
before; a filter that matches nothing, with "Reset filters"; an import that is not set up, with each gap named
and its company, and the way to the connections, or to a new one, for whoever may open or make them; a company that
cannot be shown, with "All permitted companies"; no access; and an error with "Try again". A failure after data
was shown keeps the data and says since when it stands.

### Keyboard

The same keys in every width (`SHORTCUTS` in `stempelwerk/public/js/import/keyboard.js`); "?" or the menu of the
page shows them.

| Keys | What they do |
|---|---|
| F6, Shift+F6 | Move to the next or previous region: toolbar, totals, list |
| ↑, ↓, Home, End | Move in the list |
| ←, → | Move into the controls of the entry and back |
| Enter | Open the Timesheet of the entry |
| M | Map the entry |
| [, ] | Previous or next unmapped entry |
| / | Filter by customer |
| Alt+←, Alt+→ | Previous or next period |
| Alt+R | Fetch now |
| ? | Show the keyboard shortcuts |

The list is one stop of the Tab key. Back from a Timesheet, the entry that held the focus takes it again. What
changes without a reload (the result of a fetch, a saved mapping, more entries, another period) is said through
one polite live region, which goes empty again ten seconds later or as soon as the view changes.

### The menu of the page

The menu in the head of the page holds "Keyboard shortcuts", "Mappings", the list of the Kimai Mappings, for a user who
may read them, "Fetch log" for a user who may read the Kimai Fetch Log, and "Settings", the list of the Kimai
Connections, for a user who may open or create them (`can_open_settings` and `can_create` of `setup_status`). With the
permissions the app ships, the mappings and the fetch log are readable for the Accounts Manager and the Accounts User
and the connections for the Accounts Manager ([app.md](app.md#roles)); a user who holds only a Projects role sees the
shortcuts alone.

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
