# The app: installing, connections, mapping, roles

Stempelwerk has little use behind it: version 0.4.0 was the first to run against a real Kimai, on a single productive
site. Everything on this page describes the code as it is in this repository; install it first on a site made for
testing, with invented data.

## Installing on a test site

ERPNext must be on the site first; the app declares it as a required app (`required_apps` in `stempelwerk/hooks.py`).

```sh
bench get-app https://github.com/codeministry-io/stempelwerk
bench --site <site> install-app stempelwerk
```

Installing creates the app's DocTypes (Kimai Connection, Stempelwerk Release, Kimai Mapping, Kimai Fetch Log and Kimai
Sync Log, those with their detail rows, and Kimai Sync Item), the workspace, sidebar and dock entry, the custom fields
on Timesheet and Project (below), and two scheduled jobs, one for the fetch and one for the master data sync. Every
migrate brings the custom fields up to date and deletes those a former version registered and this one does not
(`after_install` and `after_migrate` in `stempelwerk/hooks.py`, carried out by `stempelwerk/install.py`). The app
creates no role of its own and adds nothing to Sales Invoice.

The DocType Stempelwerk Settings is created as well, but nothing reads it any more. It held the one set of settings of
version 0.3.0 and stays for one version, so that its values are at hand should the
[migration](#coming-from-version-030) have to be run again. Only the Administrator may open it.

## The Kimai connection

Every company of ERPNext that imports time has a **Kimai Connection** of its own: an address, a token, a schedule, the
switches for what the app may change in Kimai, mappings, releases and logs. Nothing of one connection is used for
another (`stempelwerk/tests/test_connection_isolation.py`, `stempelwerk/tests/test_two_instances.py`). A company without
a connection takes no part in anything the app does.

The item "Settings" in the sidebar of the app opens the list of the connections. Each row shows its state as a pill
with a text: Fetching off, Not fetched yet, Fetched, Partial or Failed. The menu of the list leads to the page
[About Stempelwerk](#about-stempelwerk).

A connection is named like its company, and a company has at most one
(`stempelwerk/tests/test_connection_unique.py`). The company cannot be changed once the connection is saved, and the
connection cannot be renamed; when the *company* is renamed, its connection follows with its token. Two companies that
both have a connection cannot be merged into one: delete one of the connections first. That works only for one that never
imported or mapped anything ([below](#what-protects-the-data)); where both did, the companies stay apart.

### The fields

The labels are those of `stempelwerk/stempelwerk/doctype/kimai_connection/kimai_connection.json`. The form has three
tabs, "Connection", "Timesheets" and "Master data sync". The fields, in the order of the form:

| Label | Field | What it does |
|---|---|---|
| Company | `company` | The company this connection imports for. Every Timesheet it fetches belongs to this company. |
| Enabled | `enabled` | While unticked, nothing is fetched for this company. Unticked by default, so a connection can be filled in over several visits. |
| Provider | `provider` | The time tracking system the connection leads to. "Kimai", set by the app; there is no other yet. |
| Kimai address | `kimai_url` | The address Kimai is opened with in the browser. On save it is cleaned up: a trailing slash and a pasted `/api` at the end are removed. Required once fetching is on. |
| API token | `api_token` | The API token of the Kimai user the app fetches with. A Password field ([see below](#the-token)). Required once fetching is on. |
| Kimai customers of this company | `kimai_customers` | Shown and used only while another connection leads to the same Kimai ([below](#several-companies-in-one-kimai)). |
| Fetch interval | `fetch_interval` | Every 15 minutes, Hourly (the default), Every 6 hours or Daily. Always required. |
| Start date | `start_date` | Entries that began before this day are never fetched. Defaults to today; required once fetching is on. |
| Last fetch, Last outcome | `last_fetch`, `last_outcome` | When the last fetch of this connection ran and how it ended. Written by the fetch alone. |
| Connection ID, Instance ID | `connection_id`, `instance_id` | Hidden. Two keys the app sets itself. The first stays with the connection for good, also when its company is renamed. The second is the same for every connection that leads to the same Kimai. |
| Users must be mapped to employees | `require_employee_mapping` | Ticked by default: an entry counts as mapped only once its Kimai user is mapped to an Employee. Unticked, the user is not needed. |
| Mark entries as exported after import | `mark_after_import` | Ticked by default: once the Timesheet of an entry is stored, the fetch marks the entry as exported in Kimai. Unticked, the entry stays in Kimai's open set and every fetch follows it there. |
| Release the mark when a Timesheet is deleted | `release_on_delete` | Ticked by default: deleting an imported Timesheet takes the export mark of its entry back in Kimai first, or is refused. Unticked, the Timesheet is deleted without a request to Kimai and its entry stays marked. |
| Sync released customers, Sync released projects, Sync released activity types | `sync_customers`, `sync_projects`, `sync_activity_types` | Whether the [released](sync.md#releasing-records) records of the kind go from ERPNext to this Kimai. Unticked by default. |
| Create in Kimai | `sync_create` | Ticked by default: the master data sync may create a record in Kimai. Without effect while every kind is off. |
| Change in Kimai | `sync_update` | Ticked by default: the sync may change the name of a record in Kimai, and the customer of a project. |
| Hide and show in Kimai | `sync_hide` | Ticked by default: the sync may hide a record in Kimai and show it again. |
| Project fields in Kimai | `sync_project_period`, `sync_project_hours`, `sync_project_numbers` | Off by default: whether the period, the hours budget and the numbers of the released projects go to Kimai. Switched on by a button that first shows what changes there ([sync.md](sync.md#the-period-the-hours-and-the-numbers-of-a-project)), never by a save. |

What the app writes itself (`connection_id`, `instance_id`, `last_fetch`, `last_outcome`) is never taken from a request
(`OWN_FIELDS` in `kimai_connection.py`), although Frappe would store what a request names for a read-only field.

What the switches of the tab "Master data sync" mean and everything the sync does with them is described in
[sync.md](sync.md#the-settings).

### The export mark and its two switches

The two switches "Mark entries as exported after import" and "Release the mark when a Timesheet is deleted" form the
section "Actions in Kimai": what the app changes on a time entry in Kimai, each for the administrator to switch on
and off, per connection. Both ship ticked.

With "Mark entries as exported after import" unticked the app sends Kimai no request that changes a time entry:
a fetch sets no mark and catches up none that is pending (`settle` in `stempelwerk/kimai/export.py`), and no mark
is taken back. The two switches therefore decide a delete together (`release_for_delete`):

| Mark | Release | Deleting a Timesheet that carries a mark of the app, or a pending one |
|---|---|---|
| on | on | The mark is taken back in Kimai first; when that fails, the delete is refused with the reason. |
| on or off | off | The Timesheet is deleted without a request; its entry stays marked in Kimai. |
| off | on | The delete is refused without a request, and the message names both switches as the ways out. |

The switches are those of the connection that imported the Timesheet ("Imported for"), whatever company a person gave
the Timesheet since. A Timesheet that carries neither a mark nor a pending one is deleted without a request in every row
(`stempelwerk/tests/test_export_switches.py`, `stempelwerk/tests/test_export_off_no_writes.py`).

While the mark is unticked, a fetch follows every entry in Kimai's open set as before the mark existed: it creates
nothing twice, takes over what changed and removes the draft of an entry that left the open set. A Timesheet that
still carries a pending flag or the time of a mark from the days the mark was ticked loses both once a fetch reads
its entry in the open set, where Kimai shows it without the mark, and is followed like the others from then on
(`seen_open` in `stempelwerk/kimai/fetch_rules.py`). A Timesheet whose entry is not in the open set keeps what it
carries and is never removed: Kimai may hold its mark (`stempelwerk/tests/test_fetch_mark_off.py`).

Ticking the mark later needs no further step: the next fetch marks every entry it reads in Kimai's open set whose
Timesheet is stored, the ones imported before as well, drafts and submitted Timesheets that match Kimai alike, and
it catches up the flags that stayed pending. A submitted Timesheet that differs from Kimai is not marked; it stays
reported as stale. Unticking the mark takes nothing back: the marks that are set stay, with their Timesheets, and a
pending flag whose entry Kimai does not show open waits until the mark is ticked again
(`stempelwerk/tests/test_export_switch_later.py`).

### What saving refuses

The rules are in `stempelwerk/settings_rules.py` (`check`), turned into messages in `kimai_connection.py`, and all
reported together:

- an address that is not a complete `http://` or `https://` address, one with a user name, a query or a fragment, or
  one with plain `http://` to anything but `localhost` and `127.0.0.1`, whether fetching is on or not. The last one has
  the sentence the client refuses it with (`client.is_secure_address`);
- with fetching on: no address, no token, no start date;
- a fetch interval outside the four choices;
- a kind of the master data sync switched on while the address or the token is missing, whether fetching is on or not
  (`Problem.SYNC_NEEDS_CONNECTION`).

Then, one at a time:

- another Kimai, or no address, on a connection that has imported Timesheets or mappings
  ([below](#what-protects-the-data));
- a list of Kimai customers with a row that names none, with a customer twice, or with one that another connection to
  the same Kimai names already;
- a connection that joins the Kimai of another one without a token Kimai accepts, or that newly names a customer this
  token does not show ([below](#several-companies-in-one-kimai)).

The transport to Kimai follows no redirect (`stempelwerk/kimai/client.py`).

### Several companies in one Kimai

Two connections may lead to the same Kimai. The app recognises that by the address: the same host, port and path, where
the case of the host, a written-out default port, a trailing slash, `/api` at the end and http in place of https make no
difference (`same_instance` in `stempelwerk/keys.py`). Two host names of one server cannot be told from their addresses;
use the same one in both connections.

As soon as a second connection leads to the same Kimai, the customer of Kimai decides whose an entry is. The form then
shows the table "Kimai customers of this company" with a notice that the Kimai is shared, and the button "Choose Kimai
customers", which reads the customers from Kimai and offers those no other connection names. The form says only that
another connection exists, never whose it is.

- **Each connection imports the entries of its own customers and of no other** (`split` in
  `stempelwerk/kimai/fetch_rules.py`). A shared connection whose list is empty imports nothing.
- **A Kimai customer stands in one list at most.** The save reads the lists of the other connections under a lock, so
  two saves at the same moment cannot both take one (`stempelwerk/tests/test_shared_no_duplicates.py`).
- **An address alone opens nothing.** A connection that joins a Kimai another one uses needs a token Kimai accepts
  there, and each customer it newly names has to be one Kimai shows to that token. The save asks Kimai and is refused
  while Kimai cannot answer. Otherwise knowing the address would be enough to take the entries of another company away
  (`_check_claims` in `kimai_connection.py`, `stempelwerk/tests/test_shared_claims.py`). A row of the list is therefore
  written and deleted with its connection only: Frappe can save a row of a child table on its own, past the checks of
  the document it belongs to, and that is refused (`kimai_connection_customer.py`).
- **An entry of a customer in no list is neither imported nor marked.** It is counted under "Entries in No Connection"
  of the fetch log, with one detail row per customer that names its id, its name and how many entries wait. It does not
  make the run partial. Once the customer stands in a list, the next fetch of that connection reads its entries
  (`stempelwerk/tests/test_shared_undistributed.py`).
- **Taking a customer out of a list** changes nothing that was imported: its Timesheets stay as they are.
- **A customer that moves from one list to the other** takes its open entries along. The next fetch of the connection it
  left removes their drafts, and the next fetch of the other one imports them for its company. When the other one
  fetches first, the entry still has its old Timesheet, so it is reported as not saved and imported by a later run; it
  is never stored twice. Where the connection it left is switched off, the other one removes that draft itself. A draft
  whose company has no connection was never given away: it stays, and its entry is reported as `held_elsewhere`. A mark
  that was still pending is not set any more. A submitted Timesheet stays with the company it was submitted for and is
  marked stale; the fetch log of that company names it as `stale_moved`, the one of the other company as
  `held_elsewhere`, on every run until the entry is marked as exported in Kimai.
- **The master data sync** enters a customer it creates or takes over in the list of its own connection by itself, also
  before the Kimai is shared where the connection has a list already; what else it does in a shared Kimai is in [sync.md](sync.md#one-kimai-for-several-companies).

While a connection has its Kimai for itself, the list is neither shown nor read, and every entry is its own. So before
you add the second connection to a Kimai, know which customers belong to the first: from the moment the second one is
saved, the first imports only what its list names. Whoever saves the second one is told when the first lists no
customer. A connection counts for this also while its fetching is switched off. Once it is deleted or leads to another
Kimai, the remaining one has the Kimai for itself again: its list is no longer read, and its next fetch imports the
entries of every customer.

### What protects the data

An id of Kimai says nothing without its Kimai: every instance counts from 1. So a connection that has imported
Timesheets or mappings holds on to its Kimai (`stempelwerk/tests/test_connection_address.py`):

- It **cannot be deleted.** Switch fetching and the sync off instead. A connection that never imported or mapped
  anything can be deleted and takes its releases and waiting notes along.
- **Timesheets of a former installation** keep their fields when the app is removed. A new connection of their company is
  saved only with the address and a token of a Kimai that knows a customer one of them names, by id and name, and goes
  on with their keys; another Kimai would overwrite them, since the ids are the same there
  (`_instance_of_former_installation`, `stempelwerk/tests/test_connection_upkeep.py`). Where that Kimai is shared, make
  this connection before the others. When the keys belong to other companies too, by their Timesheets or connections,
  and no other connection leads to this address, only someone who may see all of these companies can make it
  (`stempelwerk/tests/test_shared_reinstall.py`). Until the company has its connection again, a Timesheet that carries a mark or a
  pending one cannot be deleted, because there is no Kimai to take the mark back in.
- Its address **cannot be changed to another Kimai or emptied** by a save. A different Kimai needs a connection, and so
  a company, of its own. A connection that holds data but no address, as after a migration of settings without one,
  takes an address under the checks of the move below.
- A connection without Timesheets and mappings may go to another Kimai. The customers it named before are taken off its
  list then, because their ids name others there, and the notes that wait to hide a deleted record there go as well.
  The three switches of the project fields go off, since their plan was one of the former Kimai.
- **ERPNext's deletion of all transactions of a company** leaves the connection, its mappings, releases and logs alone
  (`company_data_to_be_ignored` in `stempelwerk/hooks.py`).
- **"Move to a new Kimai address"** in the menu of the form is the way for the same Kimai at a new address
  (`move_address` in `kimai_connection.py`). It asks for the new address and for the API token, typed anew, and checks
  before it saves anything that the address is allowed and Kimai answers there with this token, that no other connection
  uses the address for a different Kimai, and that this Kimai knows at least one of the mapped customers by its id *and*
  its name. The last check is left out where no customer is mapped with a name or the token may not list customers.
  Every Timesheet, mapping and release stays; nothing is imported twice. The three switches of the project fields stay
  on only where a mapped customer was recognised. Where that check was left out they go off with a message, since nothing
  shows that their plan was one of this Kimai, and what was sent of these fields before counts no more. A new token for the same address changes nothing about them. A customer
  that was mapped on the import overview has no stored name and is not recognised. Where another company uses the same Kimai, only
  someone who may see all of its connections can move one: they count as one Kimai by their Instance ID, and at a
  server of someone's own one would speak for the entries and customers of the others. Only the connection the move is
  made in gets the new address and token; move the others one by one.

Whether it is really the same Kimai remains the statement of the person who moves it: a copy of the instance with the
same customers passes the check.

### About Stempelwerk

The page "About Stempelwerk" (`/desk/stempelwerk-about`), reached from the menu of the list of the connections, shows
the installed version, the licence, that the app comes without warranty, that Kimai, Frappe and ERPNext are projects of
their own, and five links: source code, documentation, reporting a problem, disclaimer and licence. The disclaimer opens
in German for a user whose desk is German. The links open in a new tab; the page itself loads nothing from another site
(`block` in `stempelwerk/about.py`). It is open to the four roles of the pages and to the System Manager.

### The token

The API token lives in a Password field of its connection, which Frappe stores encrypted; the form shows it masked, and
saving again with the masked value keeps the stored token (`test_saving_again_keeps_the_token_it_shows_masked` in
`stempelwerk/tests/test_connection_form.py`). Each request takes the address and the token from one connection, read at
one moment, so a token never travels to the address of another one (`stempelwerk/tests/test_connection_token.py`).
Changing the address to another server (another scheme, host or port; the path, the case and a written-out default port
do not count) is refused unless a new token is typed in the same save, or the token is emptied, which deletes it:
otherwise the stored token would be sent to the new server, and the Accounts Manager, who may edit a connection without
being able to read the token, could carry it off that way. The rule is the same for every role (`same_origin` and
`Problem.NEW_ADDRESS_NEEDS_TOKEN` in `stempelwerk/settings_rules.py`). A stored token is only used for the address it
was saved with, so a save that names an address while no address is stored needs the token typed again too: that covers
a first setup in two saves (the token saved first while fetching is off, the address entered later) and an address
emptied in one save and filled in again in the next. That case has a sentence of its own, which asks for the token
together with the address instead of speaking of another server (`Problem.STORED_TOKEN_NEEDS_ADDRESS`). A typed token
may hold letters, digits and `-._~+/=` only; any other character is refused on save (`Problem.TOKEN_INVALID`,
`TOKEN_CHARACTERS`). Kimai 2.78.0 creates every token itself as `kimai_` and 25 lowercase hexadecimal digits, older ones
without the prefix, and the user cannot choose it (see [kimai.md](kimai.md#authentication)), so no real token is refused. The rule exists for safety: Frappe
strips markup from a text before it stores a password (`Document._sanitize_content`, then `_save_passwords`,
`frappe/model/document.py:1066-1077` at v16.61.0), so asterisks followed by a tag would arrive as asterisks alone, which
Frappe reads as the mask and which would keep the stored token for a new address. The rule applies to a save only: when
a connection is read before a fetch, a token stored earlier is never refused for its characters; the client checks what
it sends. A connection that is switched off may otherwise stay incomplete over several visits. The client sends it only
in the `Authorization` header and masks it in every `repr` and every detail meant for a log. Tests assert that it never
appears in the answer of "Check Connection", in a refusal or in the Error Log
(`test_neither_the_answer_nor_a_refusal_nor_the_error_log_carries_the_token`), in the fetch result
(`test_the_token_appears_nowhere_in_the_result` in `stempelwerk/tests/test_fetch.py`), in a message
(`stempelwerk/tests/test_kimai_messages.py`), in an error of the export calls
(`stempelwerk/tests/test_kimai_export.py`), and that the fetch log withholds a text that contains it
(`test_a_text_with_the_configured_token_is_withheld_and_never_stored` in `stempelwerk/tests/test_kimai_fetch_log.py`).

### Check Connection

The button "Check Connection" on the form of a connection asks Kimai for its version (`GET /api/version`) with its saved
address and token, and then, with reads only, whether the token may read the time entries of every user
(`KimaiClient.access`). It answers in a dialog: "Connected to Kimai 2.78.0." or similar, then one sentence each for

- **reading all entries** (`view_other_timesheet`): "yes", "no" or "cannot be told". Kimai lists only the token
  user's own entries, without an error, when that permission is missing, so the check compares: an entry of another
  user proves "yes"; when every entry is the token user's own, it asks for a colleague by id (taken from
  `GET /api/users`, which needs `view_user`) and the token user's own entries in that answer prove "no". Without any
  entry, or without `view_user`, it cannot be told. The dialog is green only for "yes".
- **setting the export mark** (`edit_export_own_timesheet`, `edit_export_other_timesheet`,
  `edit_exported_timesheet`): always "cannot be told", since Kimai checks it only in the toggle itself, which changes
  the entry, and the check never changes anything in Kimai.

Each sentence names the Kimai permission to grant. The answer also carries `all_entries` and `export_mark` as
`yes`, `no` or `unknown`. A failure of the permission reads after the version succeeded counts as "cannot be told",
not as a refusal. Without a connection it refuses with the reason under the title "No connection to Kimai"; a 403
names the permission the refused call needs. It saves nothing and writes no log. Whoever may write the connection may
use it, nobody else (`check_connection` in `kimai_connection.py`). What each failure means and where each answer
comes from is listed in [kimai.md](kimai.md#permissions-of-the-tokens-user).

## The dashboard

The page "Dashboard" (`/desk/stempelwerk-dashboard`) says whether the import runs, how much there is and what is open.
It asks the methods the import overview asks (`setup_status`, `fetch_status`, `overview`, and `fetch_now` for "Fetch
now") and shows no money. Every number is the server's and follows what the user may read.

- **The company.** A user who may see more than one connection chooses between "All permitted companies" and one of
  them; the choice stands in the address (`?company=`) and every number and link of the page follows it. A user with one
  company sees no choice.
- **Status of the import.** When the last fetch ran and what it counted, in the sentences of the import overview, or
  that fetching is switched off or incomplete, with the way to the connections in the place of "Fetch now". With several
  connections in view one line speaks for all of them and a row for each follows, the ones that need a look first; a row
  whose fetch failed has a "Retry" of its own. At most five rows stand open, the rest behind a button.
- **Four tiles.** The hours of the running month with those of the month before, its entries with the number of
  customers, the unmapped entries and the entries whose mark is pending, the last two over the last 12 months. While the
  [export mark](#the-export-mark) is switched off for every connection in view, the fourth counts the outdated
  Timesheets instead. Each tile is a link into the import overview with the period and the state its number counts.
- **The first steps.** While no connection the user may see was ever fetched, three steps take the place of the status
  and the tiles: the connection to Kimai with what it still lacks, or the way to make one, the first fetch, and the
  mapping.
- **What cannot be loaded** is said once at the top with "Try again". The other blocks stay, and the tile of a number
  that could not be read says "Not available", never 0. For a lost connection or an error of the server itself the desk
  may add a dialog of its own.

"Fetch now" is offered to a user who may create Timesheets. It fetches the chosen company, or every
permitted connection that is switched on. The fetch log and the mappings are offered to a user who may read them, the
connections to one who may open or create them. A user who may not read the fetch log learns that a fetch failed,
not why.

The page is a bundle of its own (`stempelwerk/public/js/dashboard/`, entry `dashboard.bundle.js`), so `bench build`
makes two. It reads the state of the fetch again every five seconds while a fetch is under way, in case the realtime
event with its result never arrives.

## The schedule

Two scheduler entries run every 15 minutes (`scheduler_events` in `stempelwerk/hooks.py`), one for the fetch and
one for the master data sync. The entry of the sync (`scheduled` in `stempelwerk/sync/run.py`) queues a run for each
connection that has a kind switched on and a record noted, and does nothing for the others. The entry of the fetch
queues one job for each connection that is switched on and due (`scheduled` in `stempelwerk/kimai/fetch.py`,
`is_due` in `stempelwerk/settings_rules.py`): the first run always is; after that a run is due once the chosen interval
has passed since the start of the last run of that connection, less half a step (7.5 minutes) so that a run that started
a few minutes late does not push the next one by a whole step. A stored interval outside the four choices is due as
well: the run then refuses it and writes that to the fetch log. Changing the interval needs no migrate.

Each connection has a job, a lock and a log of its own, so a Kimai that answers slowly or not at all costs the other
companies nothing (`stempelwerk/tests/test_connection_schedule.py`). Two runs of one connection never overlap.

A run starts only when its connection is switched on and complete (`refusal` in `stempelwerk/kimai/fetch_rules.py`);
otherwise the fetch log records the refusal as `fetch_disabled` or `settings_incomplete`. While Timesheets or mappings
of version 0.3.0 belong to no connection, every run ends as `migration_pending`
([below](#when-the-site-names-no-company)). "Fetch now" on the [import overview](overview.md) queues a run of the chosen
company at once, or of every permitted connection that is switched on; it is refused for a company whose fetching is
switched off, and when none is on.

What a run reads: every stopped, billable, not exported entry of every Kimai user that begins on or after the start date
([kimai.md](kimai.md#the-timesheet-query)), Kimai's open set. Where several connections share a Kimai, only the entries
of the connection's own customers count ([above](#several-companies-in-one-kimai)). Each becomes one draft Timesheet
with one row, found again by its entry key, which names the provider, the Kimai and the id, so no entry is ever stored
twice, whichever connection reads it, and entries of two Kimais with the same id stay apart.

**The company of a Timesheet is always that of its connection.** A mapping row to a project or an employee of another
company cannot be made, but a project may change its company later. Such a project or employee would carry the hours
into the other company's books, so it is left off the Timesheet, and the entry stays Unmapped with the reason "Project
of other Company" or "Employee of other Company" (`resolution_for` in `stempelwerk/kimai/fetch_rules.py`,
`stempelwerk/tests/test_foreign_company.py`). A customer ERPNext restricts to other companies is left off in the same
way, with the reason "Customer of other Company" ([below](#customers-restricted-to-companies)). A draft whose entry is
marked in Kimai already is read by no later fetch: it becomes unmapped as soon as its *project* or its
*employee* moves to another company, and is mapped again when an employee comes back (`employee_moved` in
`stempelwerk/mapping/site.py`, `stempelwerk/tests/test_moved_employee.py`). A draft ERPNext does not save without its
employee, because two of them would overlap, keeps the name and gets the state and the reason alone. A submitted
Timesheet of an employee who moved stays as it is and is not marked stale.

An entry whose parts are not all mapped is stored as well, as Unmapped with the missing part named (see
[Mappings](#mappings)). An entry that cannot be read with certainty, or whose Timesheet ERPNext refuses, is not stored
and is named in the fetch log.

What a run does in order (`_run` in `stempelwerk/kimai/fetch.py`):

1. It catches up the export marks that are still pending from earlier runs.
2. It reads the open set and writes the Timesheets, each in a savepoint of its own, so one that ERPNext refuses
   rolls back alone.
3. After a complete read it removes the draft of an entry that left the open set while it was expected there, and
   sets the Stale Reason "Gone from Kimai" on a submitted Timesheet of such an entry. An entry the app marked is not
   expected there (below).
4. It commits what it stored, and only then marks the entries of the stored Timesheets as exported in Kimai, when
   "Mark entries as exported after import" is ticked.

## The export mark

Kimai knows one flag per entry that says "exported", and locks an entry that carries it. The app sets that flag
after the import, so that Kimai shows which entries are in ERPNext and the next fetch does not read them again
([kimai.md](kimai.md#the-export-toggle)). It is the only thing the app ever changes on a time entry in Kimai;
the customers, projects and activities of Kimai are the matter of the [master data sync](sync.md), which ships
switched off.

- **After the import.** The fetch flags a stored Timesheet as "Kimai Export Pending" in the transaction that stores
  it, commits, and then asks Kimai to mark the entry. Kimai cannot be rolled back with the site's database, so an
  entry is marked only for a Timesheet that is durably stored. Once Kimai shows the mark, the flag is cleared and
  "Exported to Kimai" holds the time (`settle` in `stempelwerk/kimai/export.py`).
- **When Kimai does not take the mark.** The Timesheet stays stored and keeps its pending flag; the fetch log counts
  it under Export Marks Pending and names it in a detail row with the reason, and every later fetch tries again
  first and counts what it settled under Export Marks Caught Up. A failure of one entry never fails the run. An
  entry that no longer exists in Kimai has nothing left to mark: its flag is cleared and the case is reported.
- **A round of marking ends early** instead of asking Kimai about every entry at any price; each entry costs two
  requests. It ends at a Kimai that does not answer, at a refused token, which is the same answer for every entry,
  after three missing permissions in a row, and when its time is up (below). Kimai decides the permission per
  entry, by its owner ([kimai.md](kimai.md#permissions-of-the-tokens-user)), so one refusal says nothing about the
  next entry and the round goes on; three in a row without a mark Kimai took in between are taken for a role that
  lacks the permission altogether, which would otherwise cost two requests per pending entry on every run
  (`PERMISSION_REFUSALS` in `stempelwerk/kimai/export_rules.py`). The entries a round did not get to stay pending,
  are counted under Export Marks Pending and share one detail row that names the reason and how many wait.
- **Where the catch-up starts.** A catch-up that stopped notes the Timesheet it stopped at, and the next one
  starts behind it and goes around, so entries Kimai refuses every time, or a few slow ones, do not keep the
  others from their turn; a catch-up that got through starts with the first name again. The note is the
  catch-up's alone: the marks of the Timesheets a run stored are worked from the front of their own list and
  neither read nor change it (`settle` and `RESUME_KEY` in `stempelwerk/kimai/export.py`).
- **The time a run may mark.** A fetch is a queue job, and Frappe stops a job of the queues it runs in after 300
  seconds unless the site configures another timeout ([`get_queues_timeout`](https://github.com/frappe/frappe/blob/v16.61.0/frappe/utils/background_jobs.py#L54-L73);
  "Fetch now" runs in `short`, a fetch the scheduler queues in `default`, `enqueue` and `scheduled` in
  `stempelwerk/kimai/fetch.py`).
  The app reads that timeout as Frappe does (`job_timeout` in `stempelwerk/kimai/fetch.py`) and gives the marking a
  share of it, counted from the start of the run: the catch-up of pending marks stops asking at 30 % (90 seconds),
  the marks of the Timesheets the run stored at 70 % (210 seconds). An entry whose turn came before the deadline is
  finished, at most two requests of the client's 15 seconds. Reading the open set and writing the Timesheets have
  no budget of their own.
- **When the queue stops the run all the same,** it raises its timeout inside the job once
  ([rq 2.6.1, `rq/timeouts.py`](https://github.com/rq/rq/blob/v2.6.1/rq/timeouts.py#L61-L68), an `Exception`,
  [lines 6-17](https://github.com/rq/rq/blob/v2.6.1/rq/timeouts.py#L6-L17)). No handler of the fetch takes it for
  a failure of an entry: the run ends, frees its lock so the next one can start, and leaves a failed record with
  the code `job_timeout`, which says that Timesheets and marks from before the stop may have been kept. The lock
  itself expires after 15 minutes, longer than the job may run, for a worker that died without freeing it.
- **When the entry changed in Kimai meanwhile.** Before it marks an entry, the app holds what Kimai shows against
  what the Timesheet was stored from ([kimai.md](kimai.md#the-export-toggle)). An entry that was edited since is
  not marked, and its Timesheet is not left pending: the entry is still in the open set, so the next read of it
  brings the draft up to date and marks it, or sets the Stale Reason "Changed" on a submitted Timesheet. The run
  counts every such entry under "Export Marks Not Set, Entry Changed" and names it in a detail row
  (`entry_changed`), whether it met the entry in its catch-up or among the Timesheets it had just stored, so a run
  that marked nothing for that reason says why. Such an entry is counted nowhere else: not as caught up, since
  Kimai shows no mark, and not as pending, since no later run tries the mark for the old values. The outcome of
  the run is not changed by it: nothing was refused and nothing is left for a retry. After a catch-up the same run
  then reads, updates and marks the entry; an entry edited between the read and the mark of one run is taken up by
  the next run.
- **A marked entry is no longer followed.** It has left the open set, so a fetch neither reads it again nor takes
  its absence for a deletion: a Timesheet that carries the time of the mark or a pending flag is never removed and
  never marked stale because its entry is missing (`marked` in `stempelwerk/kimai/fetch_rules.py`). A later change
  to such an entry in Kimai, which Kimai allows only with the permission to edit exported entries, does not reach
  ERPNext.
- **With the mark switched off** the app changes no entry in Kimai, the entries stay in the open set, and every
  fetch follows them there: it takes over what changed and removes the draft of an entry that vanished
  ([the switches](#the-export-mark-and-its-two-switches) above).
- **When a Timesheet is deleted** the mark is taken back first, as the next section describes.

## Deleting an imported Timesheet

Deleting an imported Timesheet in ERPNext takes the export mark of its entry back in Kimai first, so the next run
imports the entry again ([kimai.md](kimai.md#the-export-toggle)). When Kimai cannot be reached or refuses, for
instance because the role of the token's user lacks `edit_exported_timesheet`, the delete is refused with the reason
and the Timesheet stays: an entry that stayed marked in Kimai without a Timesheet would be in neither system's open
work and would never be fetched again. An entry that no longer exists in Kimai counts as released. Kimai is asked
only for a Timesheet that carries the time of a mark or a pending flag; a Timesheet with neither, and one that does
not come from Kimai, is deleted without a request (`release_for_delete` in `stempelwerk/kimai/export.py`,
`stempelwerk/tests/test_timesheet_delete.py`). The two switches of the connection that imported the Timesheet decide the
rest, as the table under [The export mark and its two switches](#the-export-mark-and-its-two-switches) shows.

This holds for every delete that runs through Frappe's `delete_doc`: the desk, the bulk delete of the list view, one
Timesheet at a time, and the REST API. A submitted Timesheet never gets that far, since Frappe refuses to delete it;
cancelling a Timesheet changes nothing in Kimai, and deleting the cancelled Timesheet releases its entry like any
other.

**Deletes that bypass the hook.** A delete that goes around `delete_doc` calls no hook of any app and leaves the
marks in Kimai: ERPNext's deletion of all transactions of a company, which deletes by SQL, and any statement run
against the database directly. The entries of such Timesheets stay marked as exported in Kimai and are not imported
again; to get them back, take the mark off in Kimai by hand. The same holds once the app is uninstalled: the hook
is gone with it (`stempelwerk/timesheet_events.py`).

The draft the fetch itself removes, because its entry left the open set, carries no mark of the app, and the fetch
does not ask Kimai about it.

## Billing an imported Timesheet

The app bills nothing; ERPNext does, with its own means: a person submits the Timesheet and uses "Create Sales
Invoice" on it. What the fetch leaves on the Timesheet for that and what ERPNext does with it is described in
[overview.md](overview.md#billing-an-imported-timesheet).

## The fetch log

Every run of a connection writes one Kimai Fetch Log record, named `KIMAI-FETCH-<year>-<number>`: Company, Provider,
Started, Finished, Outcome (Success, Partial, Failed), the counters (Entries Read, Timesheets Created, Updated,
Unchanged and Removed, Skipped While Running, Refused as Unreadable, Not Saved, Unmapped, Marked as Exported, Export
Marks Caught Up, Export Marks Pending, "Export Marks Not Set, Entry Changed", Kimai Users, Own Entries Only, Entries in
No Connection), Error Code and Error Message for a failed run, and one detail row per entry it did not take or could not
mark, with the Kimai id, a reason (Unreadable, Not saved, Export mark, Own entries only, Customer in no connection) and
a short text with a stable code, never the entry's content. The row of a customer in no connection stands for the
customer: it names the customer and the number of its entries, not one entry. Rows beyond 50 are counted under "Further
Entries Not Listed" (`MAX_DETAILS` in `stempelwerk/kimai/fetch_result.py`).

The texts are written in the language of the System Settings, whoever started the run: several people read a log. The
same holds for the sync log (`stempelwerk/jobs.py`, `stempelwerk/tests/test_job_language.py`). The reconciliation runs
in the request of a person and writes in the language of that person.

Each counter of the export mark has one meaning. Marked as Exported: entries this run stored and Kimai then showed
as exported. Export Marks Caught Up: marks pending from earlier runs that this run settled, because Kimai shows
the mark now or the entry no longer exists there. Export Marks Pending: marks Kimai has not taken, which the next
run tries again; they make the run Partial. "Export Marks Not Set, Entry Changed": entries left unmarked in either
round because Kimai showed them changed since their Timesheet was stored; they are not pending, the next read of
the open set takes them up, and they leave the outcome as it is.

Kimai Users counts the different Kimai users the entries read belong to. When a clean read of at least five entries
belongs to one user alone and that user is the API token's own, the token's role probably lacks
`view_other_timesheet`, and Kimai then hides everyone else's entries without an error: the run adds one detail row
with the reason "Own entries only" (no Kimai id) and a sentence naming the permission, and Own Entries Only holds the
number of entries read. This is a warning, not a failure: the entries are saved as always and the outcome stays
Success, because a team of one gets the same answer on every run and a permanently partial log would hide the real
partial runs. The count is part of the answer of `fetch_status`, so the import overview can show it. Why and how it
is detected: [kimai.md](kimai.md#what-the-fetch-notices-about-these-permissions).

Entries in No Connection counts the entries of a shared Kimai whose customer no connection names
([above](#several-companies-in-one-kimai)). They are not among the Entries Read, which count the connection's own, and
they leave the outcome as it is.

Only the fetch writes a record; nobody can create or change one by hand
(`stempelwerk/stempelwerk/doctype/kimai_fetch_log/kimai_fetch_log.py`). Records are kept for 90 days
(`RETENTION_DAYS`); older ones are deleted each time a new record is stored.

## The sync log and the notes

The master data sync keeps two DocTypes of its own: Kimai Sync Item, one note per record that waits to be sent to
Kimai, and Kimai Sync Log with its detail rows, one record per run that had something to do, kept for 90 days.
Each note and each record belongs to one connection.
Both are read by the System Manager alone and written by the sync alone. Their fields, the counters and every
reason code are described in [sync.md](sync.md#the-sync-log-and-the-notes).

## Mappings

A Kimai Mapping row ties one Kimai thing to one ERPNext record, for one connection. Nothing is guessed: an entry with a
part that has no row is imported as Unmapped and waits for the row.

| Kind | Target DocType |
|---|---|
| Customer | Customer |
| Project | Project |
| Activity | Activity Type |
| User | Employee (needed only while "Users must be mapped to employees" is ticked) |

A row has Company, Kind, Kimai ID, Kimai Name (for reading only, it decides nothing), Target Type (follows from the
kind), Target, and Sent Fingerprint and Hidden in Kimai (the bookkeeping of the master data sync, see below). It is
named `<Connection ID>-<Kind>-<Kimai ID>`, so each Kimai thing has at most one row per connection; rows of a site that
came from version 0.3.0 keep their old names. Company, Kind and Kimai ID cannot be changed once the row is saved.
Several rows may point at the same ERPNext record, but a project or an employee of another company than the row's is
refused, and so is a customer restricted to other companies. Two companies that share a Kimai map each for itself: a user or an activity both work with needs a row in each
connection.

Where another connection leads to the same Kimai, a project mapped by hand is checked there: the row does not know the
customer of the project, so saving a new row, or another target, asks Kimai and is refused when the customer belongs to
the other connection or Kimai cannot say. A customer that both map and neither lists counts as one of the other; name it
in the list of its own connection first. Rows that exist stay (`check_customer_in_kimai` in `kimai_mapping.py`,
`stempelwerk/tests/test_shared_project_mapping.py`).

An unmapped entry is kept, not skipped: its draft Timesheet holds the hours, every part that is mapped, the Mapping
State "Unmapped", the missing kinds under "Missing Mapping" (such as `Project,User`) and the Kimai ids and names of
all four parts, so the Kimai value to map can be named without asking Kimai again. ERPNext saves a draft Timesheet
without an activity type and without a project (`erpnext/projects/doctype/timesheet/timesheet.py:183-196` at
v16.61.0 checks the activity type only on submit). The entry is marked as exported in Kimai like a mapped one and is
listed on the import overview with its reason (`stempelwerk/tests/test_fetch_unmapped.py`).

Applying a mapping: saving, changing or deleting a row resolves again every draft Timesheet whose stored Kimai
references name that Kimai thing, against the mapping table as it is now, without asking Kimai (`apply_mapping` in
`stempelwerk/mapping/site.py`). A draft becomes Mapped when every required part is mapped, and Unmapped otherwise. It is
Unmapped as well when its mapped project belongs to another customer than its mapped customer; the reason then reads
"Project of other Customer". A project or an employee of another company, or a customer restricted to others, is left
off and named as the reason ([above](#the-schedule)). A Timesheet ERPNext refuses to save stays as it was and is counted. A submitted Timesheet is
never edited: when the mapping no longer gives what it holds, it gets the Stale Reason "Changed"; an employee who only
moved to another company is no such change. A cancelled Timesheet
is never touched.

Rows are made in the Kimai Mapping list or with "Map" on an unmapped entry of the
[import overview](overview.md#what-the-page-shows).

### Rows the master data sync writes

With the master data sync switched on, the app writes rows itself: one for every Customer, Project or Activity Type
it created in Kimai or took over there by its name, by the run or by the reconciliation. Such a row carries a Sent
Fingerprint, a checksum of what Kimai answered last, and "Hidden in Kimai"; both are read-only and written by the
sync alone, since the controller takes them back to what the row held on every insert and save, whatever the form or
the API names (`keep_what_the_sync_wrote`, `stempelwerk/tests/test_kimai_mapping_sync_fields.py`), empty on a row
made by hand, and decide nothing about how an entry is resolved. When a person points the row at another record the
fingerprint is emptied, and "Hidden in Kimai" stays, as it is said about the Kimai record the row still names. A
record the sync sent or that is released is kept up to date in Kimai, and deleting the record removes its rows. All of
it is described in [sync.md](sync.md#a-record-that-has-its-mapping).

## Roles

The app gives rights to ERPNext's roles only (the `permissions` of each DocType file under
`stempelwerk/stempelwerk/doctype/`).

| DocType | System Manager | Accounts Manager | Accounts User |
|---|---|---|---|
| Kimai Connection | read, write, create, delete, report | read, write, create, delete, report | none |
| Stempelwerk Release | read, create, delete, report | read, create, delete, report | none |
| Kimai Mapping | all | all | read, create |
| Kimai Fetch Log | read, delete, report, export | read, delete, report, export | read, report |
| Kimai Sync Log | read, delete, report, export | none | none |
| Kimai Sync Item | read, report | none | none |

No role may create or change a record of either log, or create, change or delete a Kimai Sync Item: the fetch and
the sync write them. The sync writes a Kimai Mapping row for whoever saved the record of ERPNext, whatever right
that person holds on Kimai Mapping (`write_synced` in `stempelwerk/mapping/site.py`).

"Check Connection", "Choose Kimai customers" and "Move to a new Kimai address" on the form of a connection are open to
whoever may write it. "Reconcile master data with Kimai", "Sync master data now" and switching the period, the hours and
the numbers of the projects on or off on the same form are for the System Manager alone, although the Accounts Manager
may write the connection. Switching a group off changes nothing in Kimai, so a save over the API by anyone who may write
the connection does that too.

Releasing a record and withdrawing a release, in a list, on a record or over the API, need one of the four roles of the
pages and the right to change that very record. Someone who makes or deletes a Stempelwerk Release in its own list needs
the rights on that DocType and the right to change the record as well ([sync.md](sync.md#releasing-records)).

**Which companies a user sees** follows from ERPNext's own User Permission on Company (`stempelwerk/companies.py`,
`stempelwerk/tests/test_company_permissions.py`). A user without one sees every connection. A user with one sees and
starts only what belongs to the companies it names: in the pages, in every method of the app, in the lists and forms of
Kimai Connection, Kimai Mapping, the logs and Stempelwerk Release, and in the event that ends a fetch. A User Permission
on Company that is limited to one DocType counts here as well. A company of someone else, one without a connection and
one that does not exist are refused with the same words, so a refusal tells nobody which companies there are. Only the
import overview goes on showing the entries of a company whose connection is gone to those who may see that company.

For a document that is saved already, the stored company decides, not the one a request sends along (`has_permission` in
`stempelwerk/hooks.py` and `stempelwerk/companies.py`): Frappe checks a User Permission against the document in memory,
which a save over the API fills with the values of the request before it checks (`frappe/client.py` and
`frappe/permissions.py` at v16.68.0). A new document is judged by the company it is made for, and the lists, reports and
links of these DocTypes are filtered by the same rule (`permission_query_conditions`), since Frappe leaves out a User
Permission that is limited to another DocType.

The dashboard and the import overview are open to the Accounts Manager, the Accounts User, the Projects Manager and
the Projects User;
the System Manager is left out on purpose (`PAGE_ROLES` in `stempelwerk/api_contract.py`). Every call of the pages
also needs a right on the DocType the work lands in, as the site grants it: reading needs read on Timesheet,
"Fetch now" needs create on Timesheet, and mapping needs create on Kimai Mapping. Which of the four roles can read,
fetch and map with the permissions ERPNext ships, and how User Permissions narrow what a user sees, is described in
[overview.md](overview.md#who-may-do-what). The sidebar of the app holds three items in this order: the dashboard, the
import overview and "Settings", the list of the Kimai Connections
(`stempelwerk/stempelwerk/sidebar/stempelwerk/stempelwerk.json`). The app opens on
the first. Frappe leaves out an item whose target the user may not open, so of the four roles the Accounts Manager
alone sees "Settings" (`stempelwerk/tests/test_site_navigation.py`). The workspace "Stempelwerk" is shown to the same
four roles and is no longer in the sidebar; it keeps shortcuts to the same three places for a bookmark from before
(`stempelwerk/stempelwerk/workspace/stempelwerk/stempelwerk.json`).

The Timesheets themselves are ERPNext documents: who may open, submit, cancel or delete one follows ERPNext's
permissions on Timesheet, which the app does not change.

## What the app adds to Timesheet

A section "Stempelwerk" after the last field of ERPNext, shown only on a Timesheet that has a Kimai ID
(`stempelwerk/timesheet_fields.py`). The fields are read-only, left behind by duplicate and amend, and kept off
printouts.

| Field | Label | Purpose |
|---|---|---|
| `stempelwerk_kimai_id` | Kimai ID | The Kimai id of the entry. Not unique: two Kimais may use the same id. Empty on Timesheets that do not come from Kimai. |
| `stempelwerk_provider` | Provider | Where the entry comes from: "Kimai". |
| `stempelwerk_company` | Imported for | The company whose connection fetched the entry. It stays when a person changes the company of a draft, and it is what the fetch, the export mark and the filter of the pages go by. |
| `stempelwerk_entry_key` | Entry Key | Hidden. The provider, the Instance ID and the Kimai id in one text, unique in the table, so a repeated fetch finds the Timesheet it made before and the database refuses a second one. |
| `stempelwerk_state` | Mapping State | Unmapped or Mapped. Empty on Timesheets that do not come from Kimai. |
| `stempelwerk_missing_part` | Missing Mapping | Which kinds lack a mapping, such as `Project,User`, or why a mapped part was not taken, such as "Project of other Company". Empty when nothing is missing. |
| `stempelwerk_stale_reason` | Stale Reason | Set on a submitted Timesheet that no longer matches Kimai: "Gone from Kimai" or "Changed". The fetch clears it once Kimai matches the Timesheet again. |
| `stempelwerk_last_seen` | Last Seen in Kimai | When a fetch last read the entry. |
| `stempelwerk_export_pending` | Kimai Export Pending | The entry is stored and still has to be marked as exported in Kimai after the import; the next fetch tries again. |
| `stempelwerk_exported_at` | Exported to Kimai | When Kimai took the export mark the app set after the import. Empty while the entry is not marked. |
| `stempelwerk_kimai_references` | Kimai References | Hidden. The Kimai ids and names of customer, project, activity and user, the recorded seconds and a digest of the description as Kimai sent it. |

Only the app writes these fields. Read only is a property of the form and holds back no request, so before each insert,
save, submit and cancel of a Timesheet they are taken back to what the database holds, and emptied on a new Timesheet,
unless the app itself writes (`keep_own_fields` in `stempelwerk/timesheet_events.py`,
`stempelwerk/tests/test_timesheet_own_fields.py`). They decide whose connection an entry belongs to and whether its mark
is taken back in Kimai. A Data Import cannot fill them either. A deleted Timesheet that a System Manager restores gets
them back, and is refused when its entry was imported again meanwhile. One that was deleted before the migration from
version 0.3.0 comes back without them, as a plain Timesheet: the app no longer knows its entry, and an entry that is open
in Kimai is imported beside it.

The last five may change on a submitted Timesheet too: the fetch still sees its entry, and a mark Kimai did not
take at once is settled by a later fetch.

## What the app adds to Project

Two fields below the expected end date (`stempelwerk/project_fields.py`), since ERPNext has none for them: "Hours Budget"
(`stempelwerk_hours_budget`) and "Per Month" (`stempelwerk_hours_monthly`), whether the hours count for each month
instead of the whole project. A person fills them in; they are always shown and go to Kimai only once a connection sends
the [hours budget](sync.md#the-period-the-hours-and-the-numbers-of-a-project). ERPNext does not reckon with them.

## What the app adds to Customer, Project and Activity Type

No field but the two on Project above. Whether a record goes to Kimai is a document of its own, a Stempelwerk Release
for one connection ([sync.md](sync.md#releasing-records)). The lists of the three DocTypes get the actions "Release
for Kimai" and "Withdraw release", and each record gets the section "Released for Kimai" (`doctype_list_js` and
`doctype_js` in `stempelwerk/hooks.py`, the scripts under `stempelwerk/public/js/release/`). Frappe runs these scripts
after those of ERPNext and takes nothing of theirs away (`add_code_via_hook` in `frappe/desk/form/meta.py` at
v16.68.0). Only the four roles of the pages see them.

## The hooks on stock DocTypes

The app adds no field to any DocType but Timesheet and Project. It hooks `on_trash` of Timesheet, for the release of the
export mark; `before_validate`, `before_update_after_submit` and `before_cancel` of Timesheet, for the fields of its
own; `on_update`, `after_rename` and `on_trash` of Customer, Project and Activity Type, for the master data sync and the
releases; `on_submit`, `on_update_after_submit` and `on_cancel` of Sales Order, which note the projects linked to the
order, since the number and the date of the customer's order it holds go to Kimai with them; `on_update` of Employee,
which resolves the open drafts again when the employee went to another company; and `before_rename` and `after_rename`
of Company, so that a connection follows its company (`doc_events` in `stempelwerk/hooks.py`). The hooks of the sync
write a note per connection the record concerns and call Kimai never; a record no connection wants is left alone
([sync.md](sync.md#from-a-save-to-kimai)). The app reads, writes and hooks no Sales Invoice
(`stempelwerk/tests/test_no_invoicing.py`).

## What ERPNext must have

- **A Company** for each Kimai Connection. The company of a Timesheet is that of its connection, never one a project
  names.
- **Projects of that company.** A project of ERPNext belongs to one company; time booked on a project of another company
  stays unmapped.
- **Customers that company may use**, where "Restrict to Companies" is ticked on them
  ([below](#customers-restricted-to-companies)).
- **An Employee per Kimai user** in the company of the connection, while "Users must be mapped to employees" is ticked.
  Someone who works for two companies needs an Employee in each.

### Customers restricted to companies

ERPNext can restrict a Customer, an Item or a Supplier to some companies: "Restrict to Companies" with the table
"Allowed Companies" (`restrict_to_companies` and `allowed_companies`, a table of Company Restriction, in
`erpnext/selling/doctype/customer/customer.json` at v16.64.1; frappe/erpnext#57124, brought to version 16 with #63045).
It then refuses every document with a company outside that list which names the record by a link or a dynamic link
(`validate_transaction_company`, a `validate` hook on every DocType,
`erpnext/stock/doctype/company_restriction/company_restriction.py`). That covers a Timesheet, a Project, a Kimai Mapping
and a Stempelwerk Release. The app names no item and no supplier, so only the customer matters to it. An ERPNext 16 from
before the feature has no such fields, and there nothing is restricted (`stempelwerk/company_restriction.py`).

For a connection of a company the customer is not open to (`stempelwerk/tests/test_customer_restriction.py`):

- **Import.** The entry is kept, Unmapped, without the customer and with the reason "Customer of other Company", instead
  of being refused by ERPNext.
- **Mapping.** A row to the customer is refused, and the import overview does not offer it (`stempelwerk/search.py`).
- **Release.** The customer cannot be released there, and a release it still has counts for nothing: neither the sync
  nor the reconciliation sends, takes over or proposes it.
- **A restriction set later** takes the releases for the companies it leaves out back, so the next run hides the customer
  in the Kimai it was sent to, and resolves the draft Timesheets of the customer again. A submitted Timesheet for the
  customer stays as it is and is not marked stale: ERPNext took it, and the restriction is about what comes after.
- **Lifting it** maps the drafts again. It gives no release back; release the customer again if it should go to Kimai.

Someone limited to some companies by User Permissions does not see a restricted customer of the others, nor documents
that link to it. That is ERPNext's own rule (`has_permission` and `has_inherited_permission` there), and the app adds
nothing to it.

**Two entries at the same time.** ERPNext refuses a Timesheet whose time overlaps another one of the same user or the
same employee, and looks at the Timesheets of every company when it does (`validate_overlap` and `get_overlap_for`,
`erpnext/projects/doctype/timesheet/timesheet.py:325-381` at v16.64.1). A Timesheet without an employee, because users
need no mapping, or because its user is not mapped yet or is mapped to an employee of another company, is held against
the user alone, and that user is whoever runs the fetch. So two people working at the same time collide there, also when
they work for two different companies: the second entry is not saved and the fetch log reports it as an overlap. The app
neither reads nor changes the flags `ignore_user_time_overlap` and `ignore_employee_time_overlap` of the Projects
Settings that govern this check.

What ERPNext needs to bill a Timesheet (a rate from the Activity Cost or the Activity Type, an item, a price list,
a fiscal year) is ERPNext's own matter and is checked by ERPNext when the invoice is made.

## Removing the app

```sh
bench --site <site> uninstall-app stempelwerk
```

What goes: the app's DocTypes with their records (the connections with their addresses and tokens, the releases, the
mappings, the fetch log, the sync log and the notes of the sync), the custom fields on Timesheet and Project and what
Customize Form keeps about them, the three pages, the workspace, sidebar and dock entry, the copies Frappe
keeps of deleted records of the app, versions, comments and shares on them, the counters of the fetch log's naming
series, the users' saved settings of the app's views, and the two scheduled jobs (`after_uninstall` in
`stempelwerk/install.py`). The sync log and the notes are named by hashes and leave no counter behind.

What stays: the Timesheets, Customers, Projects and Activity Types, which are ERPNext documents, and the database
columns of the app's fields with their values, the Kimai IDs among them, and on a site that came from version 0.3.0 the
ticks of the former field "Sync to Kimai", because Frappe keeps the column of a deleted custom field. No form, report or
API shows those fields any more. The export marks in Kimai stay as they are, and deleting a Timesheet afterwards no
longer takes one back. The customers, projects and activities the sync created in Kimai stay there as they are, shown or
hidden; with the app gone, nothing follows a change in ERPNext any more, and a note that was still waiting is lost with
its table.

A CI job checks both lists on a site, before and after the removal ([development.md](development.md#ci)).

**Installing it again** on a site whose Timesheets came from version 0.3.0: these know their entry by its Kimai id alone
and belong to no connection, so nothing is exchanged with Kimai until they do. The installation says so in the Error Log.
Set the default company in the Global Defaults, make its Kimai Connection to the Kimai they came from, and run the
command [below](#when-the-site-names-no-company) (`stempelwerk/tests/test_connection_upkeep.py`). Only the Timesheets
are taken over; the mappings went with the app and are made again.

## Coming from version 0.3.0

Version 0.3.0 had one set of settings for the whole site. `bench migrate` turns them into the Kimai Connection of one
company and hands it everything the app has written so far. A CI job fills a site with the code of 0.3.0, migrates it,
migrates it again without a change, and then fetches and syncs once more: no Timesheet twice, none removed, nothing
hidden in Kimai ([development.md](development.md#ci)). It has run on a single site with real data so far.

### Step by step

1. **Back up the site** with its files and its configuration: `bench --site <site> backup --with-files`. Keep
   `site_config.json` too: it holds the `encryption_key`, without which the stored API token cannot be read.
2. **Stop what works in the background,** so that no fetch and no sync runs into the migration:
   `bench --site <site> scheduler pause`, let running jobs end, and stop the workers. A job of 0.3.0 that still waits in
   the queue fails once afterwards and does no harm; the next scheduled one takes its place.
3. **Get the new code,** then `bench --site <site> migrate` and `bench build --app stempelwerk`. Without the build the
   pages keep the old bundles, which do not know the companies.
4. **Read what the migration says.** It prints what the connection holds now, in numbers, and writes what a person has
   to look at to the Error Log under "Stempelwerk migration to 0.4.0" ([below](#what-it-reports)).
5. **Look at the connection** (Settings in the sidebar) and use "Check Connection". Then start the workers and
   `bench --site <site> scheduler resume`.

### What is carried over

One patch does it all in one transaction (`stempelwerk/patches/v0_4/connections.py`,
`stempelwerk/tests/test_migration.py`). At its end it counts: when a single Timesheet, mapping, note, log or the token
was left behind, or a record would be hidden by the next sync, it raises, `bench migrate` stops and the site holds what
0.3.0 left. It is listed in the hook `never_skip_patches`, so `--skip-failing` does not pass it over either
(`frappe/modules/patch_handler.py:226-239` at v16.68.0). Run again, it changes nothing.

| In 0.3.0 | Afterwards |
|---|---|
| Stempelwerk Settings | The Kimai Connection of the company the settings name, or of the default company of the site when they name none, with every value and switch. A company the settings name that no longer exists is not replaced by another one. |
| The API token | Moved: stored for the connection, read back, and only then deleted from the old settings. |
| Imported Timesheets | Get Provider, "Imported for" and Entry Key. Nothing else changes, not even the time of the last change. |
| Mappings, notes, fetch and sync logs | Belong to the connection. The mappings keep their names. |
| The modes Off, Released only and All | A kind that was Released only or All is switched on, one that was Off stays off. There is no mode "All" any more. |
| The field "Sync to Kimai" on a record | The field goes; its column stays in the database, unseen. A [release](sync.md#releasing-records) takes its place. |

The releases are written so that Kimai stays as it is and nothing new goes there
(`stempelwerk/patches/v0_4/releases.py`, `stempelwerk/tests/test_migration_releases.py`):

| The kind was | Released afterwards |
|---|---|
| All | Every record that is mapped or waits to be sent. A record that never went to Kimai is not released, and from now on neither is a new one. |
| Released only | Every ticked record, and each customer that is in Kimai only because a released project took it along. |
| Off | The records the sync sent before and Kimai still shows, so that nothing disappears once the kind is switched on. |

A project gets a release only when it belongs to the company of the connection.

### What it reports

- **Mapped or released projects of other companies.** Version 0.3.0 took the company of a Timesheet from its project; a
  connection imports for one company. New time on such a project becomes unmapped, and so does a draft whose entry is
  still open in Kimai, at the first fetch, when it moves to the company of the connection. The sync leaves these
  projects as they are in Kimai. The way out is a second connection with the same address for the company they belong to
  ([above](#several-companies-in-one-kimai)). The Kimai is shared from then on: choose the Kimai customers of the first
  connection too, since its list is empty after the migration and it imports nothing without one. A Kimai customer
  belongs to one connection with all its projects, so one with projects of both companies has to be split in Kimai
  first. A submitted Timesheet keeps its company and its project; when its entry is still open in Kimai, the fetch marks
  it stale as "Changed" and reports it on every run.
- **Mapped employees of other companies.** Their time becomes unmapped in the same way.
- **Mapped or released customers that are restricted to other companies.** Their time becomes unmapped in the same way.
  They get no release, and the sync leaves them as they are in Kimai.
- **Permissions the site had set for the Stempelwerk Settings** in the Role Permissions Manager. They are carried over to
  the Kimai Connections, where a role can also create and delete; check them there. Permissions of the connections that
  exist already are kept instead.
- **Records Kimai still shows although their release was taken back in 0.3.0.** The sync leaves them as they are; hide
  them in Kimai, or release them.

### When the site names no company

When the settings name no company and the Global Defaults name none either, or when the settings name one that no longer
exists, there is nobody to belong to. The patch
then changes nothing, says so in the Error Log, and `bench migrate` goes on. While Timesheets or mappings of 0.3.0 wait
like that, the app exchanges nothing with Kimai at all: a fetch ends as `migration_pending`, and the sync, "Check
Connection" and the release of an export mark are refused with the same sentence (`migration_pending` in
`stempelwerk/kimai/site.py`). Make no Kimai Connection by hand. Where the settings name no company, set the default
company in the Global Defaults. Where they name one that is gone, the default company is not asked; name the right
one, as the Error Log says:

```sh
bench --site <site> execute frappe.db.set_single_value --args "['Stempelwerk Settings', 'company', '<company>']"
```

Then run:

```sh
bench --site <site> execute stempelwerk.patches.v0_4.connections.execute
```

### The way back

There is no patch back to 0.3.0. Restore the backup from step 1, with the old code and the same `encryption_key`. What
the app changed in Kimai since, marks and sent records, is not undone by that.

Starting anew instead, by importing everything from Kimai again, works only after the imported Timesheets are deleted:
deleting one takes its export mark back, so the next fetch reads its entry again
([above](#deleting-an-imported-timesheet)). An entry that is marked in Kimai without a Timesheet is not read.

## Coming from version 0.1.0

Version 0.1.0 was never released: no tag carries it, and the number names the state of the main branch the changelog
records under it. This section is for a site that installed the app from that state. Version 0.1.0 created Sales
Invoice drafts itself. That part is removed, and no patch carries a site of 0.1.0 over:
the app was never meant for a site with real data in that version. The first `bench migrate` with the newer code
takes away what belonged to the invoicing:

| On the site | What happens on migrate |
|---|---|
| The page "Billing" | Deleted by Frappe, which removes a standard page whose file is gone (`remove_orphan_entities` in `frappe/model/sync.py` at v16.62.0). |
| The DocTypes Billing Run and Billing Run Customer | Deleted as DocTypes by Frappe (`remove_orphan_doctypes`, same file), so no list or form shows a billing run any more. Frappe deletes no data with them: the two tables stay in the database, and a later uninstall of the app does not drop them. |
| The Print Format "Activity Report" | Deleted (`remove_orphaned_print_formats` in `stempelwerk/install.py`). The PDFs already attached to invoices are files of those invoices and stay. |
| The fields of the app on Sales Invoice ("Rounding Rule", "Activity Report File") and on Sales Invoice Item ("Billed Timesheets"), and the field "Exclusion Reason" on Timesheet | The custom fields are deleted (`remove_unregistered_fields`). Their database columns and values stay, as after an uninstall, but nothing shows them. |
| The setting "Default invoice item" | The field is gone from the form; a stored value is no longer read. |
| The settings | Become the Kimai Connection of their company, as [above](#coming-from-version-030). The switches that did not exist yet are ticked in it, and the three kinds of the master data sync are off. |

What stays untouched: every Timesheet and every Sales Invoice, drafts included. An invoice draft 0.1.0 created is an
ordinary ERPNext draft from then on.

What changes in behaviour:

- **The export mark moves from the invoice to the import.** 0.1.0 marked an entry when its invoice was submitted and
  took the mark back when the invoice was cancelled. Now the first fetch after the migrate marks every entry it
  reads in Kimai's open set whose Timesheet is stored, drafts and submitted Timesheets that match Kimai alike.
  Submitting or cancelling an invoice no longer changes anything in Kimai. Untick "Mark entries as exported after
  import" before that fetch if the entries should stay open in Kimai.
- **The state of a Timesheet is Unmapped or Mapped.** A Timesheet that still holds a state 0.1.0 wrote (Ready or
  Excluded) counts as unmapped on the import overview. A draft gets its state written again by a fetch that reads
  its entry in the open set or by a mapping saved for one of its Kimai values. An exclusion a person made in 0.1.0
  is not kept.
- **Timesheets 0.1.0 submitted are reported as stale.** ERPNext lets nobody edit a submitted Timesheet, so the old
  state stays on it, and a fetch that reads its entry reports it as "Changed" instead of marking the entry. A
  Timesheet whose entry 0.1.0 already marked as exported, for a submitted invoice, carries no time of a mark,
  because 0.1.0 kept none: its entry is missing from the open set, so each fetch reports it as "Gone from Kimai"
  (`remove_vanished` in `stempelwerk/kimai/fetch.py`). Neither changes the Timesheet beyond its Stale Reason, and
  neither touches its invoice.
- **Deleting an imported Timesheet asks Kimai first** when the Timesheet carries a mark
  ([above](#deleting-an-imported-timesheet)).
