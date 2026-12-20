# The app: installing, settings, mapping, roles

Stempelwerk is under construction and has never run against a real Kimai or a productive ERPNext. Everything on
this page describes the code as it is in this repository; install it only on a site made for testing, with invented
data.

## Installing on a test site

ERPNext must be on the site first; the app declares it as a required app (`required_apps` in `stempelwerk/hooks.py`).

```sh
bench get-app https://github.com/codeministry-io/stempelwerk
bench --site <site> install-app stempelwerk
```

Installing creates the app's DocTypes (Stempelwerk Settings, Kimai Mapping, Kimai Fetch Log and Kimai Sync Log,
each with its detail rows, and Kimai Sync Item), the workspace, sidebar and dock entry, the custom fields on
Timesheet (below), the check field "Sync to Kimai" on Customer, Project and Activity Type, and two scheduled jobs,
one for the fetch and one for the master data sync. Every migrate brings the custom fields up to date and ticks a
switch of the settings that was added since they were last saved (`after_install` and `after_migrate` in
`stempelwerk/hooks.py`, carried out by `stempelwerk/install.py`). A site that had the app before the master data
sync existed gets all of this with `bench migrate`. The app creates no role of its own and adds nothing to Sales
Invoice.

## Stempelwerk Settings

A single DocType, opened from the item "Settings" in the sidebar of the app. The labels are those of
`stempelwerk/stempelwerk/doctype/stempelwerk_settings/stempelwerk_settings.json`. The form has four tabs:

| Tab | What it holds |
|---|---|
| Connection | "Connection to Kimai": whether to fetch, the address and the token. "Fetching": the interval and the start date. |
| Timesheets | "Timesheets": the company. "Employees": whether users must be mapped. "Actions in Kimai": the two switches for the export mark. |
| Master data sync | The mode of each kind and the three switches for what the sync may do. |
| About Stempelwerk | The app itself, see [below](#about-stempelwerk). |

The settings, in the order of the form:

| Label | Field | What it does |
|---|---|---|
| Fetch time entries from Kimai | `enabled` | While unticked, nothing is fetched. Unticked by default, so the settings can be filled in over several visits. |
| Kimai address | `kimai_url` | The address Kimai is opened with in the browser. On save it is cleaned up: a trailing slash and a pasted `/api` at the end are removed. Required once fetching is on. |
| API token | `api_token` | The API token of the Kimai user the app fetches with. A Password field (see below). Required once fetching is on. |
| Fetch interval | `fetch_interval` | Every 15 minutes, Hourly (the default), Every 6 hours or Daily. Always required. |
| Start date | `start_date` | Entries that began before this day are never fetched. Defaults to today; required once fetching is on. |
| Company | `company` | The company a Timesheet belongs to when the project of its entry names none. Not required by the form, but a fetch refuses to run without it. |
| Users must be mapped to employees | `require_employee_mapping` | Ticked by default: an entry counts as mapped only once its Kimai user is mapped to an Employee. Unticked, the user is not needed. |
| Mark entries as exported after import | `mark_after_import` | Ticked by default: once the Timesheet of an entry is stored, the fetch marks the entry as exported in Kimai. Unticked, the entry stays in Kimai's open set and every fetch follows it there. |
| Release the mark when a Timesheet is deleted | `release_on_delete` | Ticked by default: deleting an imported Timesheet takes the export mark of its entry back in Kimai first, or is refused. Unticked, the Timesheet is deleted without a request to Kimai and its entry stays marked. |
| Customers, Projects, Activity types | `sync_customers`, `sync_projects`, `sync_activity_types` | The section "Master data sync": which records of each kind go from ERPNext to Kimai. Off (the default), Released only or All. See [sync.md](sync.md#the-settings). |
| Create in Kimai | `sync_create` | Ticked by default: the master data sync may create a record in Kimai. Without effect while every kind is Off. |
| Change in Kimai | `sync_update` | Ticked by default: the sync may change the name of a record in Kimai, and the customer of a project. |
| Hide and show in Kimai | `sync_hide` | Ticked by default: the sync may hide a record in Kimai and show it again. |

The two switches "Mark entries as exported after import" and "Release the mark when a Timesheet is deleted" form the
section "Actions in Kimai": what the app changes on a time entry in Kimai, each for the administrator to switch on
and off. Both ship ticked, and a switch is off only once someone saved it unticked
(`switch_on` in `stempelwerk/settings_rules.py`, read by `switch` in `stempelwerk/kimai/site.py`). Frappe answers 0
for a Check of a single document that has no stored value (`Database.get_single_value`,
`frappe/database/database.py:931-942` at v16.61.0), and it fills a form with the defaults of its fields only while
the document was never saved (`Document.load_from_db`, `frappe/model/document.py:497-502` at v16.61.0). So on a
site whose settings were saved before a switch existed the app reads the missing value as on, and `bench migrate`
writes it as ticked (`ensure_switches` in `stempelwerk/install.py`), leaving a switch that was saved, ticked or
not, as it is.

With "Mark entries as exported after import" unticked the app sends Kimai no request that changes a time entry:
a fetch sets no mark and catches up none that is pending (`settle` in `stempelwerk/kimai/export.py`), and no mark
is taken back. The two switches therefore decide a delete together (`release_for_delete`):

| Mark | Release | Deleting a Timesheet that carries a mark of the app, or a pending one |
|---|---|---|
| on | on | The mark is taken back in Kimai first; when that fails, the delete is refused with the reason. |
| on or off | off | The Timesheet is deleted without a request; its entry stays marked in Kimai. |
| off | on | The delete is refused without a request, and the message names both switches as the ways out. |

A Timesheet that carries neither a mark nor a pending one is deleted without a request in every row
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

What saving refuses (`stempelwerk/settings_rules.py`, `check`, turned into messages in
`stempelwerk_settings.py`), all reported together, in the order of the form:

- an address that is not a complete `http://` or `https://` address, or one with a user name, a query or a fragment,
  whether fetching is on or not;
- with fetching on: no address, no token, no start date;
- a fetch interval outside the four choices;
- a mode of the master data sync that is none of Off, Released only and All, and a kind switched on while the
  address or the token is missing, whether fetching is on or not (`Problem.SYNC_MODE_UNKNOWN`,
  `Problem.SYNC_NEEDS_CONNECTION`).

The transport to Kimai accepts only `https://`, except for `localhost` and `127.0.0.1`, and follows no redirect
(`stempelwerk/kimai/client.py`). The settings form does not check this; the first request does and answers that the
address must start with `https://`.

### The master data sync

The section "Master data sync" holds one mode per kind (Customers, Projects, Activity types: Off, Released only,
All) and three switches for what the sync may do in Kimai (Create in Kimai, Change in Kimai, Hide and show in
Kimai). The kinds ship Off, so nothing goes to Kimai until one is switched on; the three actions ship ticked. What
each mode and each switch means, the field "Sync to Kimai" on a record and everything the sync does with them is
described in [sync.md](sync.md#the-settings).

### About Stempelwerk

The last tab shows the installed version, the licence, that the app comes without warranty, that Kimai, Frappe and
ERPNext are projects of their own, and five links: source code, documentation, reporting a problem, disclaimer and
licence. The disclaimer opens in German for a user whose desk is German. The links open in a new tab; the block
itself loads nothing from another site. It is no setting: the server sends its texts and addresses when the form opens
(`block` in `stempelwerk/about.py`, `onload` in `stempelwerk_settings.py`) and stores nothing of them. Whoever may read the
settings sees it.

### The token

The API token lives in a Password field, which Frappe stores encrypted; the form shows it masked, and saving again
with the masked value keeps the stored token (`test_saving_again_keeps_the_token_it_shows_masked` in
`stempelwerk/tests/test_settings.py`). Changing the address to another server (another scheme, host or port; the
path, the case and a written-out default port do not count) is refused unless a new token is typed in the same
save, or the token is emptied, which deletes it: otherwise the stored token would be sent to the new server, and
the Accounts Manager, who may edit the settings without being able to read the token, could carry it off that way.
The rule is the same for every role (`same_origin` and `Problem.NEW_ADDRESS_NEEDS_TOKEN` in
`stempelwerk/settings_rules.py`). A stored token is only used for the address it was saved with, so a save that
names an address while no address is stored needs the token typed again too: that covers a first setup in two
saves (the token saved first while fetching is off, the address entered later) and an address emptied in one save
and filled in again in the next. That case has a sentence of its own, which asks for the token together with the
address instead of speaking of another server (`Problem.STORED_TOKEN_NEEDS_ADDRESS`). A typed token may hold
letters, digits and `-._~+/=` only; any other character is refused on save (`Problem.TOKEN_INVALID`,
`TOKEN_CHARACTERS`). Kimai 2.74.0 creates every token itself as 25 lowercase hexadecimal digits, and the user cannot
choose it (see [kimai.md](kimai.md#authentication)), so no real token is refused. The rule exists for safety: Frappe
strips markup from a text before it stores a password (`Document._sanitize_content`, then `_save_passwords`,
`frappe/model/document.py:1066-1077` at v16.61.0), so asterisks followed by a tag would arrive as asterisks alone,
which Frappe reads as the mask and which would keep the stored token for a new address. The rule applies to a save
only: when the settings are read before a fetch, a token stored earlier is never refused for its characters; the
client checks what it sends. Switched-off settings may otherwise stay incomplete over several visits. The client sends it only in the `Authorization` header and masks it in every
`repr` and every detail meant for a log. Tests assert that it never appears in the answer of "Check Connection", in
a refusal or in the Error Log (`test_neither_the_answer_nor_a_refusal_nor_the_error_log_carries_the_token`), in the
fetch result (`test_the_token_appears_nowhere_in_the_result` in `stempelwerk/tests/test_fetch.py`), in a message
(`stempelwerk/tests/test_kimai_messages.py`), in an error of the export calls
(`stempelwerk/tests/test_kimai_export.py`), and that the fetch log withholds a text that contains it
(`test_a_text_with_the_configured_token_is_withheld_and_never_stored` in
`stempelwerk/tests/test_kimai_fetch_log.py`).

### Check Connection

The button "Check Connection" on the settings form asks Kimai for its version (`GET /api/version`) with the saved
address and token, and then, with reads only, whether the token may read the time entries of every user
(`KimaiClient.access`). It answers in a dialog: "Connected to Kimai 2.74.0." or similar, then one sentence each for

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
names the permission the refused call needs. It saves nothing and writes no log. Whoever may write the settings may
use it, nobody else (`check_connection` in `stempelwerk_settings.py`). What each failure means and where each answer
comes from is listed in [kimai.md](kimai.md#permissions-of-the-tokens-user).

Saving the settings refuses an address with plain `http://` to anything but `localhost` and `127.0.0.1`, with the
same sentence the client refuses it with (`client.is_secure_address`, used by the transport and by
`settings_rules.check`). A stored address of that kind still opens the form, so it can be corrected.

## The dashboard

The page "Dashboard" (`/desk/stempelwerk-dashboard`) says whether the import runs, how much there is and what is open.
It asks the methods the import overview asks (`setup_status`, `fetch_status`, `overview`, and `fetch_now` for "Fetch
now") and shows no money. Every number is the server's and follows what the user may read.

- **Status of the import.** When the last fetch ran and what it counted, in the sentences of the import overview, or
  that fetching is switched off or incomplete, with the way to the settings in the place of "Fetch now".
- **Four tiles.** The hours of the running month with those of the month before, its entries with the number of
  customers, the unmapped entries and the entries whose mark is pending, the last two over the last 12 months. While
  the [export mark](#the-export-mark) is switched off, the fourth counts the outdated Timesheets instead. Each tile is
  a link into the import overview with the period and the state its number counts.
- **The first steps.** While the fetch log holds no run, three steps take the place of the status and the tiles: the
  connection to Kimai with what the settings still lack, the first fetch, and the mapping.
- **What cannot be loaded** is said once at the top with "Try again". The other blocks stay, and the tile of a number
  that could not be read says "Not available", never 0. For a lost connection or an error of the server itself the desk
  may add a dialog of its own.

"Fetch now" is offered to a user who may create Timesheets. The fetch log and the mappings are offered to a user who may
read them, the settings to one who may open them. A user who may not read the fetch log learns that a fetch failed,
not why.

The page is a bundle of its own (`stempelwerk/public/js/dashboard/`, entry `dashboard.bundle.js`), so `bench build`
makes two. It reads the state of the fetch again every five seconds while a fetch is under way, in case the realtime
event with its result never arrives.

## The schedule

Two scheduler entries run every 15 minutes (`scheduler_events` in `stempelwerk/hooks.py`), one for the fetch and
one for the master data sync. The entry of the sync (`scheduled` in `stempelwerk/sync/run.py`) sends what the saves
noted and no run has sent yet, and does nothing while every kind is switched off or nothing is noted. The entry of
the fetch decides from the
settings whether a fetch is due (`is_due` in `stempelwerk/settings_rules.py`): the first run always is; after that a
run is due once the chosen interval has passed since the start of the last run of any kind, less half a step
(7.5 minutes) so that a run that started a few minutes late does not push the next one by a whole step. A stored
interval outside the four choices is due as well: the run then refuses the settings and writes that to the fetch log.
Changing the interval needs no migrate.

A run starts only when fetching is on and the settings are complete, including the company (`refusal` in
`stempelwerk/kimai/fetch_rules.py`); otherwise the fetch log records the refusal as `fetch_disabled` or
`settings_incomplete`. Runs never overlap. "Fetch now" on the [import overview](overview.md) queues a run at once; it
is refused while fetching is switched off.

What a run reads: every stopped, billable, not exported entry of every Kimai user that begins on or after the start
date ([kimai.md](kimai.md#the-timesheet-query)), Kimai's open set. Each becomes one draft Timesheet with one row,
found again by its Kimai ID, so no entry is ever stored twice. An entry whose parts are not all mapped is stored as
well, as Unmapped with the missing part named (see [Mappings](#mappings)). An entry that cannot be read with
certainty, or whose Timesheet ERPNext refuses, is not stored and is named in the fetch log.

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
  "Fetch now" runs in `short`, the scheduler's entry in `default`,
  [`get_queue_name`](https://github.com/frappe/frappe/blob/v16.61.0/frappe/core/doctype/scheduled_job_type/scheduled_job_type.py#L190-L191)).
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
  ([the switches](#stempelwerk-settings) above).
- **When a Timesheet is deleted** the mark is taken back first, as the next section describes.

## Deleting an imported Timesheet

Deleting an imported Timesheet in ERPNext takes the export mark of its entry back in Kimai first, so the next run
imports the entry again ([kimai.md](kimai.md#the-export-toggle)). When Kimai cannot be reached or refuses, for
instance because the role of the token's user lacks `edit_exported_timesheet`, the delete is refused with the reason
and the Timesheet stays: an entry that stayed marked in Kimai without a Timesheet would be in neither system's open
work and would never be fetched again. An entry that no longer exists in Kimai counts as released. Kimai is asked
only for a Timesheet that carries the time of a mark or a pending flag; a Timesheet with neither, and one that does
not come from Kimai, is deleted without a request (`release_for_delete` in `stempelwerk/kimai/export.py`,
`stempelwerk/tests/test_timesheet_delete.py`). The two switches of the settings decide the rest, as the table under
[Stempelwerk Settings](#stempelwerk-settings) shows.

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

Every run writes one Kimai Fetch Log record, named `KIMAI-FETCH-<year>-<number>`: Started, Finished, Outcome
(Success, Partial, Failed), the counters (Entries Read, Timesheets Created, Updated, Unchanged and Removed, Skipped
While Running, Refused as Unreadable, Not Saved, Unmapped, Marked as Exported, Export Marks Caught Up, Export Marks
Pending, "Export Marks Not Set, Entry Changed", Kimai Users, Own Entries Only), Error Code and Error Message for a
failed run, and one detail row per entry it did not take or could not mark, with the Kimai id, a reason
(Unreadable, Not saved, Export mark, Own entries only) and a short text with a stable code, never the entry's
content. Rows beyond 50 are counted under "Further Entries Not Listed" (`MAX_DETAILS` in
`stempelwerk/kimai/fetch_result.py`).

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

Only the fetch writes a record; nobody can create or change one by hand
(`stempelwerk/stempelwerk/doctype/kimai_fetch_log/kimai_fetch_log.py`). Records are kept for 90 days
(`RETENTION_DAYS`); older ones are deleted each time a new record is stored.

## The sync log and the notes

The master data sync keeps two DocTypes of its own: Kimai Sync Item, one note per record that waits to be sent to
Kimai, and Kimai Sync Log with its detail rows, one record per run that had something to do, kept for 90 days.
Both are read by the System Manager alone and written by the sync alone. Their fields, the counters and every
reason code are described in [sync.md](sync.md#the-sync-log-and-the-notes).

## Mappings

A Kimai Mapping row ties one Kimai thing to one ERPNext record. Nothing is guessed: an entry with a part that has no
row is imported as Unmapped and waits for the row.

| Kind | Target DocType |
|---|---|
| Customer | Customer |
| Project | Project |
| Activity | Activity Type |
| User | Employee (needed only while "Users must be mapped to employees" is ticked) |

A row has Kind, Kimai ID, Kimai Name (for reading only, it decides nothing), Target Type (follows from the kind),
Target, and Sent Fingerprint and Hidden in Kimai (the bookkeeping of the master data sync, see below). It is named
`<Kind>-<Kimai ID>`, so each Kimai thing has at most one row; Kind and Kimai ID cannot be changed once the row is
saved. Several rows may point at the same ERPNext record.

An unmapped entry is kept, not skipped: its draft Timesheet holds the hours, every part that is mapped, the Mapping
State "Unmapped", the missing kinds under "Missing Mapping" (such as `Project,User`) and the Kimai ids and names of
all four parts, so the Kimai value to map can be named without asking Kimai again. ERPNext saves a draft Timesheet
without an activity type and without a project (`erpnext/projects/doctype/timesheet/timesheet.py:183-196` at
v16.61.0 checks the activity type only on submit). The entry is marked as exported in Kimai like a mapped one and is
listed on the import overview with its reason (`stempelwerk/tests/test_fetch_unmapped.py`).

Applying a mapping: saving, changing or deleting a row resolves again every draft Timesheet whose stored Kimai
references name that Kimai thing, against the mapping table as it is now, without asking Kimai
(`apply_mapping` in `stempelwerk/mapping/site.py`). A draft becomes Mapped when every required part is mapped, and
Unmapped otherwise. It is Unmapped as well when its mapped project belongs to another customer than its mapped
customer; the reason then reads "Project of other Customer". The company of a draft Timesheet is that of its
project, else the one in the settings. A Timesheet ERPNext refuses to save stays as it was and is counted. A
submitted Timesheet is never edited: when the mapping no longer gives what it holds, it gets the Stale Reason
"Changed". A cancelled Timesheet is never touched.

Rows are made in the Kimai Mapping list or with "Map" on an unmapped entry of the
[import overview](overview.md#what-the-page-shows).

### Rows the master data sync writes

With the master data sync switched on, the app writes rows itself: one for every Customer, Project or Activity Type
it created in Kimai or took over there by its name, by the run or by the reconciliation. Such a row carries a Sent
Fingerprint, a checksum of what Kimai answered last, and "Hidden in Kimai"; both are read-only and written by the
sync alone, since the controller takes them back to what the row held on every insert and save, whatever the form or
the API names (`keep_what_the_sync_wrote`, `stempelwerk/tests/test_kimai_mapping_sync_fields.py`), empty on a row
made by hand, and decide nothing about how an entry is resolved. When a person points the row at another record the
fingerprint is emptied, and "Hidden in Kimai" stays, as it is said about the Kimai record the row still names. A record that has a row is kept up to date in
Kimai, and deleting the record removes its rows. All of it is described in
[sync.md](sync.md#a-record-that-has-its-mapping).

## Roles

The app gives rights to ERPNext's roles only (the `permissions` of each DocType file under
`stempelwerk/stempelwerk/doctype/`).

| DocType | System Manager | Accounts Manager | Accounts User |
|---|---|---|---|
| Stempelwerk Settings | read, write | read, write | none |
| Kimai Mapping | all | all | read, create |
| Kimai Fetch Log | read, delete, report, export | read, delete, report, export | read, report |
| Kimai Sync Log | read, delete, report, export | none | none |
| Kimai Sync Item | read, report | none | none |

No role may create or change a record of either log, or create, change or delete a Kimai Sync Item: the fetch and
the sync write them. The sync writes a Kimai Mapping row for whoever saved the record of ERPNext, whatever right
that person holds on Kimai Mapping (`write_synced` in `stempelwerk/mapping/site.py`).

"Check Connection" on the settings form is open to whoever may write the settings. "Reconcile with Kimai" and "Sync
now" on the same form are for the System Manager alone, although the Accounts Manager may write the settings.

The dashboard and the import overview are open to the Accounts Manager, the Accounts User, the Projects Manager and
the Projects User;
the System Manager is left out on purpose (`PAGE_ROLES` in `stempelwerk/api_contract.py`). Every call of the pages
also needs a right on the DocType the work lands in, as the site grants it: reading needs read on Timesheet,
"Fetch now" needs create on Timesheet, and mapping needs create on Kimai Mapping. Which of the four roles can read,
fetch and map with the permissions ERPNext ships, and how User Permissions narrow what a user sees, is described in
[overview.md](overview.md#who-may-do-what). The sidebar of the app holds three items in this order: the dashboard, the
import overview and the settings (`stempelwerk/stempelwerk/sidebar/stempelwerk/stempelwerk.json`). The app opens on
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
| `stempelwerk_kimai_id` | Kimai ID | The Kimai id of the entry, unique, so a repeated fetch finds the Timesheet it made before. Empty on Timesheets that do not come from Kimai. |
| `stempelwerk_state` | Mapping State | Unmapped or Mapped. Empty on Timesheets that do not come from Kimai. |
| `stempelwerk_missing_part` | Missing Mapping | Which kinds lack a mapping, such as `Project,User`. Empty when nothing is missing. |
| `stempelwerk_stale_reason` | Stale Reason | Set on a submitted Timesheet that no longer matches Kimai: "Gone from Kimai" or "Changed". The fetch clears it once Kimai matches the Timesheet again. |
| `stempelwerk_last_seen` | Last Seen in Kimai | When a fetch last read the entry. |
| `stempelwerk_export_pending` | Kimai Export Pending | The entry is stored and still has to be marked as exported in Kimai after the import; the next fetch tries again. |
| `stempelwerk_exported_at` | Exported to Kimai | When Kimai took the export mark the app set after the import. Empty while the entry is not marked. |
| `stempelwerk_kimai_references` | Kimai References | Hidden. The Kimai ids and names of customer, project, activity and user, the recorded seconds and a digest of the description as Kimai sent it. |

The last five may change on a submitted Timesheet too: the fetch still sees its entry, and a mark Kimai did not
take at once is settled by a later fetch.

## What the app adds to Customer, Project and Activity Type

One check field each, "Sync to Kimai" (`stempelwerk_sync_to_kimai`), behind "Disabled" on Customer and Activity
Type and behind "Is Active" on Project (`stempelwerk/sync/fields.py`). It is unticked by default, is not copied by
a duplicate, is kept off printouts and is offered as a filter of the list. A person ticks it to release one record
for Kimai; it counts while the settings send the kind as "Released only" ([sync.md](sync.md#the-settings)).

## The hooks on stock DocTypes

The app adds no field to any other DocType. It hooks `on_trash` of Timesheet, for the release of the export mark,
and `on_update`, `after_rename` and `on_trash` of Customer, Project and Activity Type, for the master data sync
(`doc_events` in `stempelwerk/hooks.py`). The three hooks of the sync write a note and call Kimai never; while the
kind of the record is Off they do nothing at all ([sync.md](sync.md#from-a-save-to-kimai)). The app reads, writes
and hooks no Sales Invoice (`stempelwerk/tests/test_no_invoicing.py`).

## What ERPNext must have

- **A company** in the Stempelwerk Settings, for the Timesheets whose project names none. A fetch refuses to run
  without it and writes `settings_incomplete` to the fetch log.
- **An Employee per Kimai user,** while "Users must be mapped to employees" is ticked.

When "Users must be mapped to employees" is unticked, ERPNext checks overlapping time per user rather than per
employee, and that user is whoever runs the fetch, so two people working at the same time collide: the second entry
is not saved and the fetch log reports it as an overlap. The app neither reads nor changes the Projects Settings
flag `ignore_user_time_overlap` that governs this check.

What ERPNext needs to bill a Timesheet (a rate from the Activity Cost or the Activity Type, an item, a price list,
a fiscal year) is ERPNext's own matter and is checked by ERPNext when the invoice is made.

## Removing the app

```sh
bench --site <site> uninstall-app stempelwerk
```

What goes: the app's DocTypes with their records (the settings with the Kimai address and the token, the mappings,
the fetch log, the sync log and the notes of the sync), the custom fields on Timesheet, Customer, Project and
Activity Type and what Customize Form keeps about them, the two pages, the workspace, sidebar and dock entry, the copies Frappe
keeps of deleted records of the app, versions, comments and shares on them, the counters of the fetch log's naming
series, the users' saved settings of the app's views, and the two scheduled jobs (`after_uninstall` in
`stempelwerk/install.py`). The sync log and the notes are named by hashes and leave no counter behind.

What stays: the Timesheets, Customers, Projects and Activity Types, which are ERPNext documents, and the database
columns of the app's fields with their values, the Kimai IDs and the ticks of "Sync to Kimai" among them, because
Frappe keeps the column of a deleted custom field. No form, report or API shows those fields any more. The export
marks in Kimai stay as they are, and deleting a Timesheet afterwards no longer takes one back. The customers,
projects and activities the sync created in Kimai stay there as they are, shown or hidden; with the app gone,
nothing follows a change in ERPNext any more, and a note that was still waiting is lost with its table.

A CI job checks both lists on a site, before and after the removal ([development.md](development.md#ci)).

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
| The two switches under "Actions in Kimai" and the three under "Master data sync" | Written as ticked on a site whose settings were saved before they existed (`ensure_switches`). The three modes of the master data sync are not written and read as Off. |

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
