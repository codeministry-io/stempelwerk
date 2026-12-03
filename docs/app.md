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

Installing creates the app's DocTypes (Stempelwerk Settings, Kimai Mapping, Kimai Fetch Log with its detail rows),
the workspace, sidebar and dock entry, the custom fields on Timesheet (below) and one scheduled job. Every migrate
brings the custom fields up to date (`after_install` and `after_migrate` in `stempelwerk/hooks.py`, carried out by
`stempelwerk/install.py`). The app creates no role of its own and adds nothing to Sales Invoice.

## Stempelwerk Settings

A single DocType. The labels are those of
`stempelwerk/stempelwerk/doctype/stempelwerk_settings/stempelwerk_settings.json`.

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

The last two form the section "Actions in Kimai": what the app changes in Kimai itself, each for the administrator
to switch on and off. Both ship ticked, and a switch is off only once someone saved it unticked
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
- a fetch interval outside the four choices.

The transport to Kimai accepts only `https://`, except for `localhost` and `127.0.0.1`, and follows no redirect
(`stempelwerk/kimai/client.py`). The settings form does not check this; the first request does and answers that the
address must start with `https://`.

### The actions of the master data sync

The section "Master data sync" holds one mode per kind (Customers, Projects, Activity types: Off, Released only,
All) and three switches for what the sync may do in Kimai. The kinds ship Off and the three actions ship ticked, so
switching a kind on is all it takes to sync it in full; settings saved before the switches existed get them ticked
on the next migrate (`ensure_switches` in `stempelwerk/install.py`), and a switch nobody ever saved is read as on
(`sync_action` in `stempelwerk/kimai/site.py`).

| Switch | The calls it stands for | Switched off |
|---|---|---|
| Create in Kimai (`sync_create`) | `POST` of a customer, a project or an activity | No record is created. Taking over a record Kimai holds already under the same name sends nothing, is no create and still happens. |
| Change in Kimai (`sync_update`) | `PATCH` that names the name of a record and, for a project, its customer | Kimai keeps the name and the customer it has. |
| Hide and show in Kimai (`sync_hide`) | `PATCH` that names `visible`, whether it hides a record or shows it again, the hiding of a deleted record among it | Nothing is hidden or shown. |

An action that is off sends no call of its kind. A change that would carry both a name and a visibility sends
only the part whose action is on (`parts` in `stempelwerk/sync/rules.py`). What an action keeps from Kimai stays
noted as Refused with the code `create_switched_off`, `update_switched_off` or `hide_switched_off`: the sync log
names it once, and the first run after the switch is on sends it (`stempelwerk/tests/test_sync_actions.py`). Reading
the lists of Kimai is none of the three and goes on.

### A release that is taken away

In the mode Released only the field "Sync to Kimai" of a record decides more than whether it is sent: a record the
sync sent before, whose field is unticked since, is hidden in Kimai, keeps its row in the table and is shown again
when the field is ticked again (`shown` in `stempelwerk/sync/rules.py`,
`stempelwerk/tests/test_sync_release_removed.py`). In the mode All the field says nothing, and with the kind Off
nothing is sent. A record that was never released and that the sync never sent, one a person only mapped by hand
among them, is left alone: the rule reads the fingerprint only the sync writes to the row.

One record is shown without its release. A released project takes its customer along to Kimai, whether the customer
is released or not, and Kimai lists a project only under a visible customer and takes no new project under a hidden
one (`docs/kimai.md`, "Showing and hiding"). So a customer that is not released stays shown while a project that
Kimai shows belongs to it: a project in use that is released, or any project in use where every project goes, or,
while the settings send no projects, a project in use that has its row. Once no such project is left the customer is
hidden, and it is shown again when one is back; the save or the delete of a project notes its customer for that. A
customer that is out of use is hidden whatever its projects say.

Nothing else that nobody released arrives in Kimai (`stempelwerk/tests/test_sync_only_released.py`). The save of
such a record notes nothing, the run asks for the release again when it reads a noted record, since the release may
be gone by then, and the reconciliation leaves the record out of its plan, whatever Kimai holds under its name. A
project that is only looked at because its release was taken away takes no customer along either: moved under a
customer that is not in Kimai and not released, it stays where it was in Kimai and is reported once, until the
project or the customer is released. What the sync does keep up for a record whose release was taken away is its
row: the record is hidden, and a later change of its name still reaches the hidden record of Kimai.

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
([kimai.md](kimai.md#the-export-toggle)). It is the only thing the app ever changes in Kimai.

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
Target and Sent Fingerprint (the bookkeeping of the master data sync, see below). It is named `<Kind>-<Kimai ID>`,
so each Kimai thing has at most one row; Kind and Kimai ID cannot be changed once the row is saved. Several rows may point at the same ERPNext record.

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

### Mapped records and the master data sync

While the kind of a record is switched on in the section "Master data sync", a Customer, Project or Activity Type
that has a row is kept up to date in Kimai: its name, whether Kimai shows it and, for a project, its customer go to
the Kimai record of the row as one `PATCH`, and no record is created (`_update` in `stempelwerk/sync/run.py`,
`stempelwerk/tests/test_sync_update.py`).

| What | How |
|---|---|
| A save that changes none of the three | Sends nothing. The row keeps a checksum of what Kimai answered last (Sent Fingerprint), which outlives the note of the save; the run compares what Kimai should hold with it. |
| A row made by hand | Has no checksum, so the first save of its record brings the Kimai record to the name of ERPNext. |
| Renaming the record | `rename_doc` writes the new name into the Target of every row, since Target is a Dynamic Link (`rename_dynamic_links`, `frappe/model/rename_doc.py:651-670`, called in line 178, at v16.61.0), so the row stays. A rename is no save and runs no `on_update` (`rename_doc.py:108-232`); the app follows it with `after_rename` (line 198), which takes away the note of the old name, since a note names its record as plain text that no rename follows, and notes the record under the new one. |
| Kimai Name | Follows the name Kimai answers after a change. |
| A record out of use | Is hidden in Kimai (`visible` false) and shown again once it is in use again. Out of use is a Customer or an Activity Type with "Disabled" ticked (`erpnext/selling/doctype/customer/customer.json:266-270`, `erpnext/projects/doctype/activity_type/activity_type.json:46-49` at v16.61.0) and a Project whose "Is Active" is No or whose status is Completed or Cancelled (`erpnext/projects/doctype/project/project.json:137-142` and `114-122`); a project on hold stays shown. The row says so in "Hidden in Kimai". The sync log counts the change that hid a record under Hidden and the one that shows it again under Updated. |
| A record out of use that Kimai never held | Is not created in Kimai, whatever its kind; it is sent once it is in use and saved. |
| Deleting the record | Removes its rows and hides each of their Kimai records with a `PATCH` that names `visible` alone; nothing is deleted in Kimai (`on_trash` in `stempelwerk/sync/hooks.py`, `stempelwerk/tests/test_sync_delete.py`). Frappe refuses to delete a document a Dynamic Link names unless its DocType is in the hook `ignore_links_on_delete` (`frappe/model/delete_doc.py:411-510` at v16.61.0, the hook in line 421), but it runs `on_trash` first and looks for links after it (`delete_doc.py:178` and `183-186`), so the rows are gone by then and the hook is not used. The rows go by their own delete, which resolves again every draft Timesheet that was resolved through them, as described above: the draft becomes Unmapped in that part, and a submitted Timesheet is marked stale. ERPNext still refuses to delete a record that another document names, a submitted Timesheet among them; the refused delete then takes back what the app did. While the kind is switched off the app does nothing, and a row holds the delete up as it did before the sync. |
| The Kimai record is gone | A change Kimai answers with 404, while its list can be read and does not hold the record, is reported once as `kimai_record_gone`. Nothing is created in its place, and the row stays until a person removes or changes it. |
| Several rows point at the record | None of the Kimai records is changed; the record is reported once as `mapped_ambiguous`. A record merged into another one by a rename hands its rows to that one and ends up here. |

### The reconciliation

The run decides record by record. The reconciliation compares the customers, projects and activity types of both
systems as a whole (`stempelwerk/sync/reconcile_rules.py`, without Frappe, and `stempelwerk/sync/reconcile.py`): it
is meant for the first time the sync is switched on for a Kimai that holds records already, and can be repeated at
any time, as a record that has its row is no longer part of it.

| What | How |
|---|---|
| A name matches | When it is the same letter for letter after the spaces around both names are cut off. Upper and lower case count. |
| Exactly one free Kimai record has the name | The record is mapped to it. A row is written as the run writes one, and no call changes the Kimai record: a hidden one stays hidden until the next save of the record in ERPNext. |
| Kimai has no record of the name | The record is created in Kimai and mapped. With "Create in Kimai" switched off it is left open (`create_switched_off`). |
| Several Kimai records have the name | Left open (`ambiguous_name`), the record of ERPNext and each of the Kimai records. |
| Several records of ERPNext have the name | Left open (`several_records`); two customers may share a customer name. None is created either. |
| The one Kimai record of the name has a row already | Left open (`already_mapped`). No namesake is created beside it. |
| A Kimai record no record of ERPNext names | Reported as `foreign` and left exactly as it is: never mapped, changed, hidden or deleted. |
| A project | Is compared only with the Kimai projects of the Kimai customer its own customer is mapped to, by a row or by the same plan. Under a customer the plan creates, the project is created. A project without a customer (`project_without_customer`), under a customer that is left open (`customer_not_synced`), that several rows name (`customer_ambiguous`) or that cannot go because customers are Off (`customer_switched_off`) is left open. |
| An activity type | Is compared with the global Kimai activities only; an activity of a Kimai project is not part of the reconciliation. |
| Who takes part | What the run would send: a kind that is Off takes no part and its Kimai list is not read; with "Released only" the released records and the customer of a released project; never a record out of use or one that has its row. A record that takes no part is not listed, and a Kimai record only such a record names is `foreign`. |
| Carrying out | Under the lock of the sync, customers before projects, each record by the steps of the run (`_send` in `stempelwerk/sync/run.py`), with one record in the Kimai Sync Log: mapped, created and failed with the reason. It ends like a run at a refused token or at three missing permissions in a row. It runs inside a request and stops after a share of the time a request may take (`http_timeout` of the site, 120 seconds unless set: `bench/config/supervisor.py:47` and `bench/config/templates/nginx.conf:99` at bench 5.31.1); what is left is part of the next plan. |

The form of the Stempelwerk Settings offers the reconciliation to a System Manager under "Master data sync", beside
"Sync now" (`stempelwerk_settings.js`, a plain form script with a `frappe.ui.Dialog`). "Reconcile with Kimai" asks
the server for the plan and shows it per kind in three lists, each with its count: the records to map, the ones to
create in Kimai and the ones left open with the reason. Nothing is written until "Confirm and write" is pressed; the
button is off while the plan would write nothing. The dialog writes every name with `textContent`, so a name of
Kimai or of ERPNext is never read as markup.

| Method of `stempelwerk.api` | Verb | Argument | Answer |
|---|---|---|---|
| `sync_plan` | POST | none | `plan`, the checksum that names the plan (SHA-256 over every row of it, `Plan.digest` in `reconcile_rules.py`); `writes`, how many records it would map or create; `kinds`, per kind `takes_part` and the lists `map`, `create` and `open`, each cut at 100 rows with `<list>_total` and `<list>_more`. It writes nothing, on the site or in Kimai. It is a POST although it only reads: it sends the stored token to Kimai, as "Check Connection" does, and no link may start that. |
| `sync_confirm` | POST | `plan`, the checksum of the plan on the screen | `status`: `done`, `stale` or `busy`; `mapped`, `created`, `failed`; `stopped` and `message` when it ended early; `failures`, the failed records with code and sentence, cut at 100. The plan is made anew under the lock of the sync and carried out only when its checksum is the one named; otherwise the answer is `stale` and nothing is written. `busy` means a run held the lock. |
| `sync_now` | POST | none | `queued`, `job`: queues the run a save queues, unless one is queued or running already. |

The three methods are for the System Manager alone (`SYNC_ROLE` in `stempelwerk/api_contract.py`, `check_access` in
`stempelwerk/api.py`); a role of the import overview does not open them, and neither does the right to write the
settings, which the Accounts Manager has. `stempelwerk.operations` offers the same three as plain functions for
code of the site. A confirmation runs inside its request, not as a queued job: it stops when 70 % of the time a
request may take is used up and says so (`stopped` is `time_budget`), and the next plan holds what is left, so a
site with thousands of records is reconciled in several confirmations instead of one request that times out. The
sentences of a failure are those of the sync log, with a text of Kimai escaped for HTML; the dialog writes them as
plain text. No answer holds the API token: the client masks it in every text of Kimai, and a name that contains it
is answered as `***`.

The dialog was not exercised in a browser by the tests: they cover the three methods on a site, and of the script
that it calls only these methods, sends the checksum of the plan it showed and builds nothing from markup
(`stempelwerk/tests/test_reconcile_plan.py`).

## Roles

The app gives rights to ERPNext's roles only (the `permissions` of each DocType file under
`stempelwerk/stempelwerk/doctype/`).

| DocType | System Manager | Accounts Manager | Accounts User |
|---|---|---|---|
| Stempelwerk Settings | read, write | read, write | none |
| Kimai Mapping | all | all | read, create |
| Kimai Fetch Log | read, delete, report, export | read, delete, report, export | read, report |

"Check Connection" on the settings form is open to whoever may write the settings. "Reconcile with Kimai" and "Sync
now" on the same form are for the System Manager alone, although the Accounts Manager may write the settings.

The import overview is open to the Accounts Manager, the Accounts User, the Projects Manager and the Projects User;
the System Manager is left out on purpose (`PAGE_ROLES` in `stempelwerk/api_contract.py`). Every call of the page
also needs a right on the DocType the work lands in, as the site grants it: reading needs read on Timesheet,
"Fetch now" needs create on Timesheet, and mapping needs create on Kimai Mapping. Which of the four roles can read,
fetch and map with the permissions ERPNext ships, and how User Permissions narrow what a user sees, is described in
[overview.md](overview.md#who-may-do-what). The workspace "Stempelwerk" is shown to the same four roles and holds
one shortcut, to the import overview (`stempelwerk/stempelwerk/workspace/stempelwerk/stempelwerk.json`); the
sidebar of the app links the workspace and the page.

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

The app adds no field to any other DocType and hooks one event of a stock DocType: `on_trash` of Timesheet, for the
release of the export mark (`doc_events` in `stempelwerk/hooks.py`). It reads, writes and hooks no Sales Invoice
(`stempelwerk/tests/test_no_invoicing.py`).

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

What goes: the app's DocTypes with their records (the settings with the Kimai address and the token, the mappings
and the fetch log), the custom fields on Timesheet and what Customize Form keeps about them, the workspace, sidebar
and dock entry, the copies Frappe keeps of deleted records of the app, versions, comments and shares on them, the
counters of the fetch log's naming series, the users' saved settings of the app's views, and the scheduled job
(`after_uninstall` in `stempelwerk/install.py`).

What stays: the Timesheets, which are ERPNext documents, and the database columns of the app's fields with their
values, the Kimai IDs among them, because Frappe keeps the column of a deleted custom field. No form, report or API
shows those fields any more. The export marks in Kimai stay as they are, and deleting a Timesheet afterwards no
longer takes one back.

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
| The two switches under "Actions in Kimai" | Written as ticked on a site whose settings were saved before they existed (`ensure_switches`). |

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
