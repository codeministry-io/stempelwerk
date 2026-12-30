# The master data sync: customers, projects and activity types to Kimai

ERPNext owns the master data. With the sync switched on, a Customer, a Project or an Activity Type that is
[released](#releasing-records) for a Kimai Connection is afterwards in its Kimai under the same name and has its row in
the Kimai Mapping table, so the time booked on it in Kimai is imported as mapped. A record that goes out of use in
ERPNext is hidden in Kimai, and a reconciliation maps the records Kimai holds already by their names instead of creating
them a second time.

Each company has a connection and so a sync of its own ([app.md](app.md#the-kimai-connection)). "Kimai" on this page is
the Kimai of the connection in question, and "released" means released for that connection.

> **Little on this page has been seen against a real Kimai.** The sync is tested against the in-memory Kimai of the
> tests, which follows the source of Kimai ([kimai.md](kimai.md#customers-projects-and-activities), read at 2.78.0),
> and on a site with Frappe v16.68.0, ERPNext v16.64.1 and invented data. A run that confirms each statement against a
> running Kimai is still open. The dialogs were not exercised in a browser by the tests.

## What the sync does and what it never does

| It does | Where |
|---|---|
| Create a customer, a project or a global activity in Kimai for a record of ERPNext that Kimai lacks (`POST`). | `_send` in `stempelwerk/sync/run.py` |
| Take over a record Kimai holds already under the same name, instead of creating a second one. | `adoption` in `stempelwerk/sync/rules.py` |
| Change the name of a mapped record in Kimai, and the customer of a project (`PATCH`). | `_update` in `run.py` |
| Hide a record in Kimai and show it again (`PATCH` of `visible`). | `_update`, `_hide` in `run.py` |
| Write the Kimai Mapping row of every record it created or took over. | `write_synced` in `stempelwerk/mapping/site.py` |

| It never does | Held by |
|---|---|
| Delete anything in Kimai. The client has no call that sends `DELETE`, and a record deleted in ERPNext is hidden in Kimai. | `stempelwerk/tests/test_sync_never_deletes.py`, [kimai.md](kimai.md#the-app-never-deletes-in-kimai) |
| Send anything as shipped. The three kinds ship switched off; until one is switched on, a save writes no note and no request goes to Kimai. | `stempelwerk/tests/test_sync_switch.py` |
| Create, change, hide or map a record nobody released for this connection. There is no switch that sends every record, and no record goes along with another one. The one exception is a record that was sent and whose release was withdrawn: it is hidden. | `stempelwerk/tests/test_release_strict.py` |
| Call Kimai inside a save. A save only writes a note in its own transaction; a run outside the save sends it. A slow or unreachable Kimai therefore never holds up or fails a save. | `stempelwerk/sync/hooks.py`, `stempelwerk/tests/test_sync_retry.py` |
| Send anything but the name, the visibility and, for a project, its customer and the [fields](#the-period-the-hours-and-the-numbers-of-a-project) that are switched on. | `Payload` in `rules.py`, `_master_body` in `stempelwerk/kimai/client.py` |
| Read from Kimai into ERPNext. Kimai follows ERPNext; a name changed in Kimai is not taken over, and the next change in ERPNext writes ERPNext's name over it. | `_update` in `run.py` |
| Leave the API token in the sync log, a note, the Error Log, an answer or the error a job ends with. | `stempelwerk/tests/test_sync_token.py` |

## Releasing records

A record goes to Kimai when two things hold: its kind is switched on in the connection, and the record is **released**
for that connection. A release is a document of its own, a Stempelwerk Release, with the kind, the record, the company
and the provider; a record has at most one per connection (`stempelwerk/sync/release.py`,
`stempelwerk/stempelwerk/doctype/stempelwerk_release/`). It is a document and no table on the record because Frappe
checks the User Permissions of a user against the links in the child tables of a document too (`frappe/permissions.py`
at v16.68.0): a customer released for a second company would close to everyone who may see only the first.

**In a list.** Tick records in the list of Customer, Project or Activity Type and choose "Release for Kimai" or
"Withdraw release" under Actions. The dialog names the number of records and asks for the Kimai Connection, which is
filled in when there is only one to choose. It says when the connection does not send this kind at the moment, and
before a withdrawal how many of them the sync sent before and the next run may hide. The answer counts what happened:
released, already released, belonging to another company, restricted to other companies, without permission. When
released projects wait for customers that are not released, "Show these customers" opens their list.

**On a record.** The section "Released for Kimai" shows each connection with its state: released, released while the
sync of the kind is switched off, not released, or, for a customer, restricted to other companies. "Change" ticks and
unticks them, without the restricted ones. A project shows the connection of its own company alone, with "Release for
Kimai" or "Withdraw release" in place of "Change", and names the customer it waits for when that one is not released.

| Record | May be released for |
|---|---|
| Activity Type | any connection, several at once. Each release stands for itself. |
| Customer | the same, but where ERPNext restricts the customer to companies, only the connections of those. |
| Project | the connection of its own company alone, since its time is booked there. |

**A new record is not released,** and neither is a copy of a released one (`stempelwerk/tests/test_release_bulk.py`). To
release everything, tick everything in the list.

**Releasing** notes the record and queues a run. While the kind is switched off the release is kept and nothing is
noted or sent. Switching the kind on later notes every record released for it by then.
**Withdrawing** hides a record the sync sent before; its mapping stays, and releasing it again shows it again. Until then
nothing else of the record goes to Kimai, no new name and no other customer (`_visibility_only` in `run.py`). A record
that was never sent, one a person only mapped by hand among them, is left as it is in Kimai. A release withdrawn while
the kind is switched off hides nothing yet: the first scheduled run after the kind is switched on does
([A change without a save](#a-change-without-a-save)).

**A project that changes its company** loses its release, with a message, because it was given for another one. The save
hides it in the Kimai it was sent to. Release it anew for the new company. The open drafts of the project become
unmapped at once, with the reason "Project of other Company".

**A customer that is restricted to other companies** ("Restrict to Companies" in ERPNext) loses its releases for the
companies left out, with a message, and the save hides it there in the same way. Lifting the restriction gives none back
([app.md](app.md#customers-restricted-to-companies)).

A release follows its record when that is renamed or merged into another one, and goes when it is deleted
(`stempelwerk/tests/test_release.py`). Who may release is in [app.md](app.md#roles).

### Releasing over the API

| Method of `stempelwerk.api` | Verb | Arguments | Answer |
|---|---|---|---|
| `release` | POST | `record_type` (Customer, Project or Activity Type), `records` (a list of document names, at most 2500), `company` | `counts` per result, `records` with the result of each one, and `waiting_for`, the customers released projects wait for. Results: `released`, `already`, `other_company`, `restricted` (a customer ERPNext keeps to other companies), `not_permitted`. |
| `withdraw` | POST | the same | The same, with the results `withdrawn`, `not_released` and `not_permitted`. |
| `releases` | POST | `record_type`, `records` | `connections`, those the user may see, each with `sync`, whether it sends this kind, and `hides`, how many of these records the next run hides in Kimai once the release is withdrawn, so without those that are hidden already, that another connection to the same Kimai still needs, that several Kimai records are mapped to, or that the user may not change; and `records`, those the user may read, each with the `company` of a project, the companies it is `released` for, under `waiting_for` the customer a released project waits for and, under `unavailable`, the companies a customer is restricted from. It writes nothing; it is a POST because it may name more records than an address holds. |

A record that does not exist and one the user may not change get the same `not_permitted`. Other refusals:
`bad_record_type`, `bad_records`, `bad_company` and, for a company the user may not see or that has no connection,
`not_permitted`.

## The settings

The tab "Master data sync" of a Kimai Connection holds a switch per kind and three switches for the actions
(`kimai_connection.json`, `SYNC_SWITCHES` and `SYNC_ACTIONS` in `stempelwerk/settings_rules.py`).

### The switch of a kind

| Field | Kind | DocType of ERPNext |
|---|---|---|
| Sync released customers (`sync_customers`) | Customer | Customer |
| Sync released projects (`sync_projects`) | Project | Project |
| Sync released activity types (`sync_activity_types`) | Activity | Activity Type |

Switched on, the released records of the kind go to Kimai. Switched off, as shipped, none does: a save notes nothing, a
run sends nothing, and the reconciliation leaves the kind out and does not read its list from Kimai.

The switch and the release are asked twice: by the save that notes a record and again by the run that sends it, since
both may change in between (`stempelwerk/tests/test_sync_modes.py`, `stempelwerk/tests/test_sync_only_released.py`).
Saving a connection with a kind switched on is refused while the Kimai address or the API token is missing
(`Problem.SYNC_NEEDS_CONNECTION`).

### The three actions

Each action is a check field of the connection, ticked as shipped (`sync_action` in `stempelwerk/kimai/site.py`). So
switching a kind on is all it takes to sync its released records in full.

| Switch | What counts as this action | Switched off |
|---|---|---|
| Create in Kimai (`sync_create`) | A `POST` of a customer, a project or an activity. | Nothing is created. Taking over a record Kimai holds already sends nothing, is no create and still happens. |
| Change in Kimai (`sync_update`) | A `PATCH` that names the name of a record and, for a project, its customer. | Kimai keeps the name and the customer it has. |
| Hide and show in Kimai (`sync_hide`) | A `PATCH` that names `visible`, in either direction, the hiding of a deleted record among it. | Nothing is hidden or shown. |

An action that is off sends no call of its kind. A change of a mapped record that would carry both a name and a
visibility sends only the part whose action is on (`parts` in `rules.py`, `_change` in `run.py`). What an action
keeps from Kimai stays noted as Refused with the code `create_switched_off`, `update_switched_off` or
`hide_switched_off`: the sync log names it once, and the first run after the switch is on sends it
(`stempelwerk/tests/test_sync_actions.py`). Reading the lists of Kimai is none of the three and goes on.

### What the token's user needs in Kimai

Beside `api_access`: `create_customer`, `create_project` and `create_activity` for creating, `edit_customer`,
`edit_project` and `edit_activity` for changing, hiding and showing, each only for a kind that is switched on, and
`view_all_data` where records of Kimai belong to teams the user is not in, since the sync has to see every record
to find one by its name. No delete permission is needed, and none should be granted. The table per action and the
sources are in [kimai.md](kimai.md#what-the-master-data-sync-needs).

## From a save to Kimai

1. **The save writes a note.** The app hooks `on_update`, `after_rename` and `on_trash` of Customer, Project and
   Activity Type (`doc_events` in `stempelwerk/hooks.py`). Frappe runs `on_update` after an insert as well
   (`frappe/model/document.py:1723-1739` at v16.61.0), so one event covers a new record and a changed one. For every
   connection that has the kind switched on and for which the record is released, or was sent before, the hook writes a
   Kimai Sync Item, the note, in the transaction of the save: the note exists exactly when the save does. Releasing a
   record and withdrawing its release write the same note. There is one note per connection, kind and record; a record
   saved again before a run counts the save on its note (`note` in `hooks.py`). The note is written by one statement, an
   insert that counts where the row exists, with no read before it: at the isolation level a site's MariaDB runs at,
   REPEATABLE READ, which Frappe v16.61.0 does not change (`frappe/database/mariadb/database.py` sets none), a read that
   locks a row that is not there would make two saves of different records wait for each other and end one of them as a
   deadlock (`stempelwerk/tests/test_sync_note_lock.py`).
2. **A run is queued for after the commit.** One job per connection and transaction, in the queue `short`, under the job
   id `stempelwerk_sync-<Connection ID>`; a run that is queued or started already is not queued again (`queue` and
   `_enqueue` in `run.py`, `deduplicate` of `frappe.enqueue`, `frappe/utils/background_jobs.py:119-129` at v16.61.0). A
   queue that cannot be reached does not fail the save: the note stays and the reason goes to the Error Log.
3. **The scheduled run catches up.** A scheduler entry runs every 15 minutes (`scheduler_events` in `hooks.py`,
   `scheduled` in `run.py`) for what no queued run has sent: the queue did not take the job, a run ran out of time,
   or Kimai did not answer. First it notes the records that went out of use or into use without a save
   ([below](#a-change-without-a-save)). It queues one job
   per connection in the queue `default`, so a Kimai that does not answer holds back no other connection; one with every
   kind switched off or with nothing noted gets none. "Sync master data now" on the form of the connection queues the
   same run at once.
4. **One run at a time per Kimai.** A run takes a lock in the cache of the site (`stempelwerk_sync_lock|<Instance ID>`)
   without waiting and frees it on every path; a job that finds the lock taken ends at once. The run that holds it also
   takes the notes of its own connection that arrive while it works; where two connections share a Kimai, it queues the
   other one again when it is done (`_wake_waiting` in `run.py`). For a worker that died holding it the lock expires
   after 15 minutes, or, on a site that gives the queues `short` or `default` a longer timeout, two minutes after the
   longer of the two (`lock_seconds` in `rules.py` and `run.py`, `stempelwerk/tests/test_sync_lock_time.py`): a run that
   still works never loses it. It is not the lock of the fetch: a fetch and a sync may run at the same time.
5. **The run works the notes off** in a fixed order: customers, then projects, then activity types, since a project
   of Kimai needs its customer; inside a kind the notes that send a record before the ones that hide one, by the
   name of the record (`in_order` in `rules.py`, `_notes` in `run.py`). Each note is worked in a savepoint and
   committed on its own, so the mapping of a record Kimai holds is durable before the next record is sent, and a
   note that fails takes nothing back but its own writes. One commit comes earlier: a customer that is entered in the
   list of a shared Kimai is durable before the run asks Kimai for more, its project for instance, since the lock on the
   connections would otherwise keep a person from saving one (`_keep` in `run.py`,
   `stempelwerk/tests/test_shared_claim_race.py`).
6. **The note goes when its record is in Kimai.** It is deleted in the transaction that writes the mapping. A note
   whose record was saved again while the run was sending it stays for the next run, by the count of its saves
   (`_forget_note` in `run.py`, `stempelwerk/tests/test_sync_no_duplicates.py`).

**The time of a run** is 70 % of the timeout of its job, read as Frappe reads it (`RUN_SHARE` in `rules.py`,
`job_timeout` in `stempelwerk/kimai/fetch.py`): 210 of 300 seconds unless the site configures another timeout. The
clock is read before every note; a note whose turn came in time is finished. What a run does not get to stays noted.

**A run ends early** (`ends_run` in `rules.py`, `_send`, `_outage` and `run` in `run.py`) when the next note would
fail the same way:

| What happened | Code of the run | Status of its log record |
|---|---|---|
| The connection holds no address or no token | `not_configured` | Failed |
| The site still waits for its [migration](app.md#when-the-site-names-no-company) | `migration_pending` | Failed |
| Kimai refused the token, did not answer, or the client refused the address or the token before a request | `token_refused`, `unreachable`, `timeout`, `tls`, `insecure_address`, `invalid_address`, `invalid_token` | Failed |
| The list of a kind could not be read from Kimai, for any reason | the code of that failure | Failed |
| The time of the run was used up | `time_budget` | Partial |
| The queue stopped the job at its timeout | `job_timeout` | Failed |
| An error no rule foresaw came up outside the work on a note | `unexpected_error`, with the traceback in the Error Log | Failed |

A missing permission does not end a run: Kimai decides it per call and per record
([kimai.md](kimai.md#permissions-of-the-tokens-user)). The run counts the refusals per call, creating a customer
or changing a project for instance. Once Kimai refused the same call for three notes in a row
(`PERMISSION_REFUSALS`), the token lacks the permission as a whole, and the run sends that call no more: a note
that would need it is left as it is, without a request. Every other call goes on, those of the same kind among
them, whose permissions may exist: with a token that may not create customers, a customer Kimai holds is still
renamed, hidden and shown, and one of Kimai with the name of a new customer is still taken over, which needs no
create. Creating a record asks for one permission of Kimai per kind and every change of one, its name or whether
Kimai shows it, for another. The three refused records stand in the log with the permission to grant; the ones
left are counted under "Still open" and tried by the next run. A project whose customer would have to be created
waits as `customer_not_synced` once the create of customers is left. A note that asked Kimai nothing, because it
is refused as before, unchanged, of a kind that is switched off or passed over for a call that is left, neither
counts nor starts the count again, except that a refused show of the customer of a project counts for the customer
even when the project is passed over; any other answer of Kimai does start it again (`refusals_in_a_row` and
`refused_too_often` in `rules.py`, `run` and `_left` in `run.py`). A reconciliation, which a person
waits for, still ends at the third refusal of a call in a row. A single failed record never ends a run either; it
keeps its note, and the run goes on with the next one. The timeout of the queue is the one exception a run lets pass, and it
still writes its log record and frees the lock first (`run_locked` in `run.py`,
`stempelwerk/tests/test_sync_customer.py`, `stempelwerk/tests/test_sync_permissions.py`). It is a subclass of
`Exception`, so every handler on the way of a run that catches `Exception` names it first and raises it again,
also the one around the Timesheets a new row resolves (`apply_mapping` in `stempelwerk/mapping/site.py`);
`stempelwerk/tests/test_sync_timeout_passes.py` reads that in the source of the hooks, the run, the reconciliation,
the mapping and the three DocTypes.

## What goes to Kimai

| Kind | Name sent | Also sent | Kimai fills in itself, and the sync never sends |
|---|---|---|---|
| Customer | "Customer Name" (`customer_name`) | `visible` | number, country, language, currency and time zone of a new customer |
| Project | "Project Name" (`project_name`) | `visible`, and `customer`, the Kimai id of the Kimai customer its customer is mapped to | the number of a new project |
| Activity Type | "Activity Type" (`activity_type`) | `visible` | the number of a new activity; no project is named, so the activity is a global one |

The name is the one a person reads, not the name of the document, which may be a number of a naming series
(`NAME_FIELDS` in `run.py`). It is sent without the spaces around it and never shortened or cleaned: a name Kimai
would refuse (fewer than 2 or more than 150 characters, or one of `<`, `>`, `"`, `=`) is refused by the app before
any request (`name_problem` in `rules.py`). Besides these only the
[period, the hours and the numbers of a project](#the-period-the-hours-and-the-numbers-of-a-project) go, each once it
is switched on. No other value of ERPNext is sent, on a create or on a change: no address, tax id, currency, budget of
money, rate, comment or team. A `PATCH` of Kimai changes only the fields it
names, so everything else a person keeps on the record in Kimai stays. The sources of each statement about Kimai
are in [kimai.md](kimai.md#customers-projects-and-activities).

An Activity Type of ERPNext belongs to no project, so it becomes a global activity of Kimai, and only a global
activity is ever taken over or compared for it (`_candidates` in `run.py`,
`stempelwerk/tests/test_sync_activity.py`).

### The period, the hours and the numbers of a project

Three groups of fields, each switched on for a connection by itself and off as shipped:

| Group | From ERPNext | In Kimai |
|---|---|---|
| Period | "Expected Start Date", "Expected End Date" of the project | start, end |
| Hours budget | "Hours Budget" and "Per Month", two fields the app adds to Project | time budget, its type |
| Numbers | the name of the project such as `PROJ-0001`; the number and the date of the customer's order from the Sales Order the project is linked to | project number, order number, order date |

**ERPNext is right.** For a group that is on, the values of ERPNext replace those of Kimai, and a field that is empty in
ERPNext is emptied in Kimai (`stempelwerk/tests/test_sync_project_fields_win.py`). A value a person changes in Kimai is
not watched: it is replaced with the next change of one of these fields in ERPNext. The type of the budget stays when
the hours are empty, since Kimai uses it for a budget of money as well. Only a submitted Sales Order counts; the fields
of a draft or a cancelled one are empty. An order of another company than that of the project sends nothing and
changes nothing in Kimai, and a change of it notes no project of another company: ERPNext offers only orders of the same
company in the form, but takes any. Hours are sent
to the minute, half a minute and more rounded up.

**Switching on** is a step of its own on the tab "Master data sync", for the System Manager alone, since a tick saved
with the form would overwrite values nobody has seen. "Switch on …" shows for every released project Kimai holds already
which value stands there and which one comes, the ones that are emptied first, and what cannot go with its reason
(`stempelwerk/sync/project_fields_plan.py`). It writes nothing. Where other groups are on already, their differences are
shown as well, since the run holds them against Kimai again too. Projects Kimai hides because they are out of use are
left out: the run sends them no field. A project the run would refuse before its fields, for its name or for a customer
it could not bring to Kimai, is named with the reason instead of a change. A number that another project of the plan
gives away counts as free. One that is taken otherwise is sent once and else goes by itself once it is free in Kimai, so
the plan shows what Kimai holds there now, and says so where Kimai refused this number before or where it waits for
"Change in Kimai". With "Change in Kimai" off each value says whether it waits for that switch
or goes with the next run, because the sync still owes it to a project it created (`next_step` in `project_fields.py`,
which the run asks as well). A project whose own name or customer changed waits with all its values, since the run ends
at that change (`waits_before_fields` in `run.py`). It also counts the projects that hold a date of a group that is off, since Kimai may show that
one a day off afterwards (docs/kimai.md). "Switch on and send" switches the group on for exactly this plan and notes
every released project; when anything changed in ERPNext, in Kimai or in the connection since, it switches nothing on
and asks to look again. No other way switches a group on: a save of the form, REST and an import are refused
(`stempelwerk/tests/test_project_field_switches.py`). Switching off leaves the values in Kimai as they are.

A project that is released later, created by the sync or taken over by its name gets the values with the next run, over
those Kimai holds, without a plan. So look at the dates and numbers in ERPNext before you release a project.

**The run** sends the fields in a request of their own, after the name, the customer and the visibility are settled
(`_fields` in `run.py`). The row keeps a checksum of what was sent of each group (`sent_fields_fingerprint`),
beside that of the record: while those of the groups that are on are the ones of the values in ERPNext, nothing is asked
and nothing is sent. Submitting, changing or
cancelling a Sales Order notes its projects, and the scheduled run compares the checksum with ERPNext for changes that
came without an event. With "Change in Kimai" off the fields of a project that is in Kimai already wait. One the sync
created gets each field that never went or that Kimai did not store, also when that takes a later run or a correction
in ERPNext; a value that went
and is changed later waits like any other. The row names the fields that are still owed,
and keeps them and the checksum of a group that is switched off, so that switching it on again changes nothing about it. After a reconciliation created a project, they follow with the next
scheduled run.

**A field that cannot go holds nothing else back.** The app leaves it out of the request, and where Kimai refuses all
fields together it sends them once more in parts: the dates, the hours, the project number, the order number. Each
reason is written into the sync log once ([below](#about-a-field-of-a-project)). Where a field waits for a change in
Kimai, a right or a number that is taken, every run looks again and then sends this field alone.
A number another project has is sent once in a request of its own, after the other fields: Kimai's API does not say
whether it allows duplicate numbers, so Kimai decides. When it refuses, the row keeps a checksum of that
number, which is not sent again while the other project has it; another number is sent once like the first. The dates
always go together, because
Kimai keeps one time zone for all dates of a project. A date a person keeps there for a group that is off can shift by a
day when the user of the token has another time zone than that person.

What Kimai does with these fields, and the permission the hours need, is in
[kimai.md](kimai.md#the-period-the-hours-and-the-numbers-of-a-project).

## A record Kimai does not know yet

For a noted record without a mapping the run reads the list of its kind from Kimai, once per run and with the
hidden records, and looks for a record of the same name that no Kimai Mapping row of this connection names yet
(`adoption` in `rules.py`); in a shared Kimai the customers of another connection are left out
([below](#one-kimai-for-several-companies)). The names are compared letter for letter after the spaces around both are cut off; upper and lower
case count. A project is compared only with the projects of its own customer in Kimai, an activity type only with
the global activities.

| Kimai holds | What the run does | Counted as |
|---|---|---|
| exactly one free record of the name | Takes it over: the mapping is written, and no call changes the record in Kimai. | Mapped |
| no record of the name | Creates one with `POST` and writes the mapping, when "Create in Kimai" is on; otherwise the record is refused as `create_switched_off`. | Created |
| several free records of the name | Neither: taking one would be a guess, and a create would add one more. Refused as `ambiguous_name`. | Failed |

Taking over before creating is what keeps a record from being created twice. Kimai has no call that creates a
record only when its name is free, and it cannot be rolled back with the site's database: a run that stops between
the create in Kimai and the mapping on the site leaves a record in Kimai that nothing points at, and the next run
finds it by its name (`stempelwerk/tests/test_sync_no_duplicates.py`). A record that is taken over while Kimai
hides it is shown at once, with a `PATCH` of `visible`: its record of ERPNext is in use, or it would not be sent.
While "Hide and show in Kimai" is off, or when that change fails, the record stays hidden, the row says so in
"Hidden in Kimai", and its note stays, so the next run treats it as any record that has its mapping
(`_show` in `run.py`, `stempelwerk/tests/test_sync_hidden_customer.py`).

The mapping is written by the mapping's own code, so the draft Timesheets that waited for it are resolved the
moment it exists ([app.md](app.md#mappings)).

**A record out of use that Kimai never held** is not created there only to be hidden; its note is taken away, and
taking the record into use is a save, which notes it again.

**A project** is sent under the Kimai customer of its customer. A released customer that is not in Kimai yet is sent
first, in the same step, and its outcome stands in the log before the project's. A customer that is neither mapped nor
released is not sent for the sake of its project: the project [waits for it](#a-project-waits-for-its-customer). A
project without a customer is refused
(`project_without_customer`); so is one whose customer cannot go to Kimai, with the reason
([the table of codes](#every-code-and-what-to-do)) (`_customer_in_kimai` in `run.py`,
`stempelwerk/tests/test_sync_project.py`).

**A customer that Kimai hides** takes no new project and no project that moves to it
([kimai.md](kimai.md#showing-and-hiding)). So before a project is sent, the run looks at "Hidden in Kimai" of its
customer's row. A customer that should be shown, because it is in use and released, is shown first, and that change
stands in the log before the project as Updated (`_show_customer` in `run.py`). It is not shown while customers are
switched off, while "Hide and show in Kimai" is off, or when its own change failed in the same run. A customer that
could not be shown, because Kimai refused the change or did not answer, is asked for once per run: its next projects in
that run send no second request, and a refusal for a missing permission counts toward the three in a row after which the
run sends no more changes of customers, also when the project itself is passed over because the run sends no more
changes of projects (`stempelwerk/tests/test_sync_permissions.py`). A project that would then be created under the
hidden customer is refused before Kimai is asked, as `customer_hidden`; a project Kimai holds under that customer
already is still taken over. No such project needs a save to get going: every run asks again, and the first one after
the customer is shown sends it (`stempelwerk/tests/test_sync_hidden_customer.py`).

## A record that has its mapping

A Customer, Project or Activity Type that has a row in the Kimai Mapping table is changed in Kimai, never created:
its name, whether Kimai shows it and, for a project, its customer go to the Kimai record of the row
(`_update` in `run.py`, `stempelwerk/tests/test_sync_update.py`).

| What | How |
|---|---|
| A save that changes none of the three | Sends nothing. The row keeps a checksum of what Kimai answered last ("Sent Fingerprint"), and the run compares what Kimai should hold with it. |
| A changed name | Goes as a `PATCH`; "Kimai Name" of the row follows the name Kimai answers. |
| Renaming the document | `rename_doc` writes the new name into the Target of every row, since Target is a Dynamic Link (`rename_dynamic_links`, `frappe/model/rename_doc.py:651-670`, called in line 178, at v16.61.0), so the row stays. A rename is no save and runs no `on_update`; the app follows it with `after_rename` (line 198), takes away the note of the old name and notes the record under the new one. Kimai gets a change only when the name a person reads changed with it. |
| A project that moves to another customer | Moves in Kimai to the Kimai customer of the new one with the same `PATCH`; its time entries stay on the project and so follow it. A new customer that is not in Kimai yet is sent first, and one in use that Kimai hides is shown first. Kimai takes the move only to a customer it shows; a move under a hidden one is answered with 400 and reported as `record_refused`, and sent again once the row of that customer says something else, that Kimai shows it for instance. |
| A row made by hand | Has no checksum, so the first save of its record brings the Kimai record to the name and the visibility of ERPNext. With one of the two actions off, the part that may go is sent, and the action that is off is reported only when Kimai's answer shows that it really held something back: a record Kimai shows as it should is not reported as `hide_switched_off` (`stempelwerk/tests/test_sync_hand_mapped.py`). With both off nothing is sent, and the record is reported as `update_switched_off`, since the app has not seen what Kimai holds. |
| A row a person points at another record | Becomes a row made by hand: saving a row with another Target, in the desk or on the page, empties its checksum, which was said about the record before, and keeps "Hidden in Kimai", which is said about the Kimai record the row still names (`keep_what_the_sync_wrote` in `kimai_mapping.py`). The new record does not count as sent by the sync, so no scheduled run renames or hides the Kimai record for it; its first save brings the Kimai record to its values, as for every row made by hand, and a customer the row says Kimai hides is shown before a project of the new record goes under it (`stempelwerk/tests/test_sync_release_removed.py`). |
| The Kimai record is gone | A change Kimai answers with 404, while its list can be read and does not hold the record, is refused as `kimai_record_gone`. Nothing is created in its place, and the row stays until a person removes or changes it. |
| Several rows point at the record | None of the Kimai records is changed; the record is refused as `mapped_ambiguous`. A record merged into another one by a rename hands its rows to that one and ends up here. |

### Hiding and showing

Kimai shows a record while it is in use in ERPNext (`visible` and `shown` in `rules.py`,
`stempelwerk/tests/test_sync_visibility.py`, `stempelwerk/tests/test_sync_release_removed.py`):

| Kind | Hidden in Kimai when | Source at v16.61.0 |
|---|---|---|
| Customer | "Disabled" is ticked | `erpnext/selling/doctype/customer/customer.json:266-270` |
| Project | "Is Active" is No, or the status is Completed or Cancelled. A project on hold stays shown, and so does one whose "Is Active" was never set. | `erpnext/projects/doctype/project/project.json:137-142` and `114-122` |
| Activity Type | "Disabled" is ticked | `erpnext/projects/doctype/activity_type/activity_type.json:46-49` |
| Any | The release for this connection was withdrawn from a record the sync sent before. The record keeps its row. In a shared Kimai it is hidden only once no other connection needs it ([below](#one-kimai-for-several-companies)). | `shown` in `rules.py` |

The record is shown again by the save that takes it into use again, or by its next release, and a change that came
without a save is caught up by the scheduled run ([below](#a-change-without-a-save)). Hiding a customer leaves its
projects as they are: Kimai asks for no order and stops listing them by itself
([kimai.md](kimai.md#showing-and-hiding)). The row says in "Hidden in Kimai" whether the sync last knew Kimai to hide
the record. The sync log counts the change that hid a record under Hidden and the one that shows it again under Updated.

**Whether Kimai shows a record goes before a refusal of the rest.** A record with its row that is out of use, or
in use again, while something else about it is refused, a name that does not fit, a project without a customer or
with one that cannot go to Kimai, is first hidden or shown with a `PATCH` that names `visible` alone, when its row
says Kimai has it the other way round and "Hide and show in Kimai" is on. The log then holds the change and the
refusal of the same record, and the note stays Refused for the rest. So a disabled customer or a completed project
does not stay bookable in Kimai for a reason that has nothing to do with it (`_visibility_first` in `run.py`,
`stempelwerk/tests/test_sync_visibility_first.py`). A record that several rows point at is the exception: none of
its Kimai records is changed.

With the kind switched off nothing is sent. A record that was never released and that the sync never sent, one a person
only mapped by hand among them, is left alone: the rule reads the checksum only the sync writes to the row (`synced` in
`hooks.py`). A record whose release was taken away is hidden and nothing more: a later change of its name or its
customer is not sent until it is released again (`_visibility_only` in `run.py`).

### A change without a save

Not every change of a record is a save. ERPNext sets the status of a project to Completed when its last task is
completed, and back to Open when a task is opened again, and writes the project with `db_update`, which runs no
`on_update`: `Project.update_project` and `update_percent_complete`
(`erpnext/projects/doctype/project/project.py:231-235` and `248-286` at v16.61.0), called by `Task.on_update` and
`Task.update_project` (`erpnext/projects/doctype/task/task.py:352-357` and `389-391`). An import or a script may set
a field the same way, and a change that should have shown a record
may have failed with no note left.

So every scheduled run compares, for each kind that is switched on, what Kimai should show with "Hidden in Kimai"
of the row, and notes each record where the two differ; the run that follows sends the change like that of a saved
record (`note_drift` and `wants_shown` in `run.py`, `stempelwerk/tests/test_sync_drift.py`). Such a change reaches
Kimai up to 15 minutes late.

- Only a row that holds the checksum of the sync is compared. A row made by hand says nothing about Kimai and is
  left alone until its record is saved.
- A record that has a note already is left to that note, so a difference that may not be sent, with "Hide and
  show in Kimai" off for instance, is reported once and not noted again.
- One run notes at most 100 records (`DRIFT_NOTES`); the next one goes on.
- The comparison reads the rows, the records and the releases of each kind that is switched on, every 15 minutes.
- Of a project the period, the hours and the numbers are compared with what was sent last as well, where they are
  switched on.
- Nothing else is compared. A name changed past a save is not noticed until the record is saved.

### A project waits for its customer

A project of Kimai needs its customer. Releasing a project releases no customer with it, so a project whose customer is
neither released for the connection nor mapped in it waits (`_customer_in_kimai` in `run.py`,
`stempelwerk/tests/test_sync_project_waits.py`):

- The project is refused as `customer_not_released` and stands in the sync log once. Its note stays.
- Releasing the customer queues a run, which sends the customer and then the project. The project needs no save.
- A person may map the customer by hand instead; a mapping is enough, released or not.
- A project already in Kimai that moves to such a customer stays where it was in Kimai until then.

With customers switched off the app writes no customer to Kimai, released or not: a project whose customer has no
mapping is refused as `customer_switched_off`. A disabled customer is not created either (`customer_disabled`).

A customer is shown and hidden by its own release and use alone. Withdrawing the release of a customer hides it in Kimai
even while its projects are released; Kimai then lists those projects no more and takes no new one under it. Withdraw
the projects with it, or keep the customer released.

### Deleting a record in ERPNext

Deleting a mapped Customer, Project or Activity Type removes its rows and hides each of their Kimai records with a
`PATCH` that names `visible` alone; the record keeps its name, its projects and its time entries in Kimai, and
nothing is deleted there (`on_trash` in `hooks.py`, `_hide` in `run.py`, `stempelwerk/tests/test_sync_delete.py`).

- Frappe refuses to delete a document a Dynamic Link names unless the linking DocType is in the hook
  `ignore_links_on_delete` (`frappe/model/delete_doc.py:411-510` at v16.61.0), but it runs `on_trash` first and
  looks for links after it (`delete_doc.py:178` and `183-186`). The app removes the rows in `on_trash`, so Frappe
  finds none, and the hook is not used.
- The rows go by their own delete, which resolves again every draft Timesheet that was resolved through them: the
  draft becomes Unmapped in that part, and a submitted Timesheet is marked stale ([app.md](app.md#mappings)).
- For each row a note with the action Hide is written, which holds the Kimai id and the name the record had and
  outlives the record.
- ERPNext still refuses to delete a record that another document names, a submitted Timesheet among them. The
  refused delete takes back the removed rows and the notes with everything else.
- A Kimai record that a row names again by the time the run comes to it, because a person mapped it or a record
  made anew under the same name took it over, is not hidden. A record Kimai no longer has leaves nothing to hide.
- With "Hide and show in Kimai" off the note waits as `hide_switched_off`.

The releases of the record go with it in every case. While its kind is switched off, or the record is not released and
was never sent, the app does nothing else here, and a row holds the delete up ([Known limits](#known-limits)).

## One Kimai for several companies

Two connections may lead to the same Kimai ([app.md](app.md#several-companies-in-one-kimai)). The sync of one then keeps
off what belongs to the other:

- **A customer another connection names** is neither shown, hidden nor renamed by this one, also while it maps it still.
- **Customers belong to one connection.** A Kimai customer that another connection lists or maps is never taken over, by
  the run or by the reconciliation, and the reconciliation does not list it either. A customer of ERPNext that both
  companies release therefore becomes two customers of the same name in Kimai, one for each
  (`stempelwerk/tests/test_shared_customers.py`).
- **A customer the sync creates or takes over is entered in the list of its own connection,** in the same transaction as
  its mapping, so the next fetch knows whose its entries are (`stempelwerk/tests/test_shared_customer_list.py`). A
  connection that has its Kimai for itself needs no list and starts none; one that has a list already gets the customer
  entered as well, so the list is whole when a second connection joins.
- **Global activities may be shared.** An activity type both companies release is one activity in Kimai, mapped by each
  connection. It is hidden only when no connection needs it any more: none releases it, and none has a row for it made by
  hand whose activity type is in use (`_held_elsewhere` in `run.py`, `stempelwerk/tests/test_shared_activity.py`). A
  record deleted in ERPNext stays shown while another connection maps its Kimai record.
- **What one connection sent is noted on the mappings of the other** that name the same Kimai record, so neither sends
  it again.


## The reconciliation

The run decides record by record. The reconciliation works on one connection and compares the customers, projects and
activity types of both systems as a whole, shows what it would do and writes only on a confirmation
(`stempelwerk/sync/reconcile_rules.py`, without Frappe, and `stempelwerk/sync/reconcile.py`). It is meant for the first
time the sync is switched on for a Kimai that holds records already, and can be repeated at any time, since a record
that has its row is no longer part of it.

Switching a kind on notes every record released for it by then, also while it was off (`on_update` in
`kimai_connection.py`), and the run behind the save sends them at once. To look at the plan before anything is written
in Kimai, untick all three actions before switching the kind on: with "Hide and show in Kimai" left on, the run would
show a hidden record it takes over. The run then only maps the records whose name Kimai holds, the plan shows the
others as left open, and what was held back goes once the actions are ticked again.

### What is compared

A name matches when it is the same letter for letter after the spaces around both names are cut off. Upper and
lower case count, and nothing else is cleaned.

| Who takes part | |
|---|---|
| A kind that is switched off | Takes no part, and its list is not read from Kimai. Its rows are read all the same, since a project is compared under the Kimai customer its customer is mapped to. |
| A kind that is switched on | Its released records and no other. A project brings no customer along. |
| A Kimai customer of another connection to the same Kimai | Takes no part and is not listed. Its projects are never mapped here, but the plan lists them as `foreign`. |
| A record that has its row | Is done and not looked at. |
| A record out of use in ERPNext | Neither mapped nor created: a Kimai Mapping refuses a target out of use, and the run creates no record only to hide it. |
| A project | Is compared only with the Kimai projects of the Kimai customer its own customer is mapped to, by a row or by the same plan. Under a customer the plan creates, the project is created. |
| An activity type | Is compared with the global activities of Kimai only. |

A record that takes no part is not listed, and a Kimai record only such a record names is listed as `foreign`.

### What the plan holds

| Finding | In the plan | Reason code |
|---|---|---|
| Exactly one free Kimai record has the name | Map. The row is written as the run writes one, and no call of the reconciliation changes the Kimai record: a hidden one stays hidden until the next scheduled run, which shows it when its record of ERPNext is in use ([A change without a save](#a-change-without-a-save)). | |
| Kimai has no record of the name | Create in Kimai, then map. | |
| Kimai has no record of the name, and "Create in Kimai" is off | Left open | `create_switched_off` |
| Several Kimai records have the name | Left open, the record of ERPNext and each of the Kimai records | `ambiguous_name` |
| Several records of ERPNext have the name, two customers with one customer name for instance | Left open, each of them and the Kimai record; none is created | `several_records` |
| The one Kimai record of the name has a row already | Left open; no namesake is created beside it | `already_mapped` |
| A Kimai record no record of ERPNext that takes part names | Left open and left exactly as it is: never mapped, changed, hidden or deleted | `foreign` |
| The name does not fit Kimai | Left open | `name_blank`, `name_too_short`, `name_too_long`, `name_forbidden_character` |
| A project without a customer | Left open | `project_without_customer` |
| A project whose customer is neither mapped nor released for the connection | Left open | `customer_not_released` |
| A project whose customer is left open itself or takes no part for another reason | Left open | `customer_not_synced` |
| A project whose customer cannot go because customers are switched off | Left open | `customer_switched_off` |
| A project whose customer several rows name | Left open | `customer_ambiguous` |
| A project whose customer stands in the list of another connection to the same Kimai | Left open | `customer_elsewhere` |

The reconciliation sends no change of a record Kimai holds, so the switches "Change in Kimai" and "Hide and show in
Kimai" say nothing here (`stempelwerk/tests/test_reconcile_rules.py`, `stempelwerk/tests/test_reconcile.py`).

### The plan on the screen, and the confirmation

The form of a Kimai Connection offers "Reconcile master data with Kimai" and "Sync master data now" under "Master data
sync" (`kimai_connection.js`). The dialog asks the server for the plan and shows it per kind in three lists, each
with its count: the records to map, the ones to create in Kimai and the ones left open with the sentence of the
reason. Nothing is written until "Confirm and write" is pressed, and the button is off while the plan would write
nothing. "Read again" is off while a plan is being read, and of two readings under way the dialog takes the answer
of the later one alone, so the plan on the screen is the plan a confirmation names. The dialog writes every name
with `textContent`, so a name of Kimai or of ERPNext is never read as markup.

**A plan is the rows its answer lists.** An answer lists at most 100 rows per list (`MAX_SYNC_ROWS` in
`stempelwerk/api_contract.py`), and a plan holds no other row: of each list the first 100 in the order of the
document names (`Plan.first` in `reconcile_rules.py`, read once in `_read` of `reconcile.py`). What the dialog
shows, what the checksum names and what a confirmation writes are therefore the same rows, on a site of any size.
A project whose customer the plan maps or creates is in it only when that customer is, so no project is listed
before its customer; the projects that wait make room for the next ones. The rows a plan leaves out are counted
(`<list>_total`, `remaining`), the dialog says above the lists that they are not written now, and the plan that
is read after a confirmation holds them: a site with thousands of records is reconciled plan by plan, and the
dialog reads the next plan by itself after each confirmation. A record whose confirmation fails every time keeps
its place at the head of its list; 100 such records of one list would keep the ones behind them from ever being
listed, until they are renamed, mapped by hand or taken out of use.

| Method of `stempelwerk.api` | Verb | Arguments | Answer |
|---|---|---|---|
| `sync_plan` | POST | `company` | `plan`, the checksum that names the plan (SHA-256 over every row of it, `Plan.digest` in `reconcile_rules.py`); `writes`, how many records a confirmation maps or creates, which are the rows of `map` and `create`; `remaining`, how many more records to map or to create wait for the plans after it; `kinds`, per kind `takes_part` and the lists `map`, `create` and `open`, each with at most 100 rows, `<list>_total` with the rows left out counted in, and `<list>_more`. A project to map or to create names the Kimai customer it goes under as `kimai_customer`, which is empty while the plan creates that customer; the dialog shows it. It writes nothing, on the site or in Kimai. It is a POST although it only reads: it sends the stored token to Kimai, as "Check Connection" does, and no link may start that. |
| `sync_confirm` | POST | `company`, and `plan`, the checksum of the plan on the screen | `status`: `done`, `stale` or `busy`; `mapped`, `created`, `failed`; `stopped` and `message` when it ended early; `failures`, the failed records with code and sentence, cut at 100. |
| `project_fields_plan` | POST | `company`, `group` (`period`, `hours` or `numbers`) | `plan`, the checksum that names the plan; `projects`, how many were compared, `changed`, `unchanged`, `values`, `cleared`; `uncreated`, the released projects Kimai does not hold yet; `waits`, whether "Change in Kimai" is off; `dates_beside`, how many projects hold a date of a group that is off, which may move; `changes`, each with the project, `field`, `old`, `new`, `clears` and `waits`, whether it goes only with "Change in Kimai" on; `blocked`, each with `reason`, `text` and `held`, what Kimai holds where the run replaces it once something changes there. It writes nothing. |
| `project_fields_on` | POST | `company`, `group`, `plan` | `status`: `done` or `stale`; `noted`, how many projects the next run looks at; `message`. |
| `project_fields_off` | POST | `company`, `group` | `was_on`. Kimai is not asked. |
| `sync_now` | POST | `company` | `queued`, `job`: queues the run a save queues, unless one is queued or running already. `noted`: how many notes the connection holds at that moment. A run works the notes off and leaves a record in the Kimai Sync Log only when it had something to do, so the form says after "Sync master data now" how many records wait, or that none does and the run will leave no record. |

The company is always named: none of the three falls back to a connection by itself.

**The checksum refuses a plan that is out of date.** A confirmation makes the plan anew under the lock of the sync, from
both sides as they are at that moment, and carries it out only when its checksum is the one named. When a record of the
plan, a mapping or a setting changed since the plan was shown, the checksums differ, the answer is `stale`, nothing is
written, and the dialog shows the plan as it is now. The row of a project holds the Kimai customer it goes under, so a
customer that was mapped to another Kimai record meanwhile makes the plan stale as well, also while customers are
switched off and their list is not compared; and a project is not sent when the row of its customer names another Kimai
customer at the moment it is carried out (`customer_not_synced`). A change behind the rows of the plan, a record that
would be listed by a later plan for instance, leaves the checksum as it is: the plan on the screen is carried out as it
was shown. `busy` means a run held the lock; nothing was read or written (`confirm` and `_locked` in `reconcile.py`,
`stempelwerk/tests/test_reconcile_plan.py`).

**Carrying out.** Customers before projects, inside a kind the records to map before the ones to create, each
record by the steps of the run for a record without a mapping (`_send` in `run.py`), with one record in the Kimai
Sync Log. It ends like a run at a refused token, and at the third refusal of one call in a row for a missing permission. It runs inside the
request, not as a queued job, and stops when 70 % of the time a request may take is used up (`http_timeout` of the
site, 120 seconds unless set: `bench/config/supervisor.py:47` and `bench/config/templates/nginx.conf:99` at bench
5.31.1); `stopped` is then `time_budget`, and the next plan holds what is left. A record the reconciliation maps loses the note a save left for
it.

**A save during a reconciliation.** The job such a save queues finds the lock held and ends, as it does beside a
run, which takes the note along; the reconciliation works off no note. So a reconciliation that held the lock,
also one that answered `stale` or ended early, queues one run for after the commit of its request when a note is
there by then (`catch_up` in `run.py`, `_locked` in `reconcile.py`), and the record does not wait for the next
scheduled run. A request that ends in an error, a Kimai that cannot be read for instance, is rolled back, and what
it registered for its commit goes with it (`frappe/database/database.py:1256` at v16.61.0); the scheduled run takes
such a note.

**Who may call it.** The three methods are for the System Manager alone (`SYNC_ROLE` in
`stempelwerk/api_contract.py`, `check_access` in `stempelwerk/api.py`). A role of the import overview does not open
them, and neither does the right to write the connection, which the Accounts Manager has: the form shows the two
buttons to a System Manager only, and the server refuses everyone else. `stempelwerk.operations` offers the same
three as plain functions for code of the site, without the role check. No answer holds the API token: the client
masks it in every text of Kimai, and a name that contains it is answered as `***`. The sentences of a failure are
those of the sync log, with a text of Kimai escaped for HTML; the dialog writes them as plain text.

## The sync log and the notes

### Kimai Sync Log

One record per run of a connection, and per reconciliation that was carried out, that had something to do: it created,
took over, changed or hid a record, a record failed, or it ended early. A run that found no note, or only notes it
passed over, leaves no record (`worth_a_record` in `stempelwerk/sync/result.py`, `store` in `kimai_sync_log.py`,
`stempelwerk/tests/test_sync_log.py`).

| Field | Meaning |
|---|---|
| Company, Provider | The connection the run was for. |
| Started, Finished | The time of the run. |
| Status | Success; Partial when a record failed or the run used up its time; Failed when it ended early for another reason. |
| Created | Records of ERPNext the run created in Kimai. |
| Updated | Records the run changed in Kimai, showing one again among them. |
| Hidden | Records the run hid in Kimai. |
| Mapped | Records the run tied to a record of the same name Kimai held already. |
| Failed | Records the run could not send; each is listed under "Records Not Sent". |
| Still open | How many notes the connection held when the run ended: everything that still waits, the refused records, the notes of a kind that is switched off, the notes a run left for a missing permission and the notes that wait to hide a record among them. |
| Error Code, Error Message | Why the run ended early, as a stable code and a sentence. |
| Details ("Records Not Sent") | One row per failed record: Kind, Record, Error Code and Reason. At most 50 rows; the rest is counted under "Further Records Not Listed". |

Only the sync writes a record, and nobody can change one. A System Manager may read, delete, report and export the
log; no other role sees it, since it names customers and projects whatever the reader may see of those and holds
what Kimai answered to the user of the API token. Records are kept for 90 days (`RETENTION_DAYS`); older ones are
deleted each time a new record is stored. A text that contains the API token is replaced as a whole before it is
stored.

### Kimai Sync Item, the note

| Field | Meaning |
|---|---|
| Company, Provider, Connection ID | The connection the record waits for. A record released for two connections has two notes. |
| Kind, Record | The kind and the name of the record in ERPNext, as plain text and no link, so a note never stands in the way of renaming or deleting the record. |
| Kimai ID | For a note that hides: the Kimai record to hide. |
| Action | Upsert, to create the record in Kimai or bring it up to date, or Hide. |
| State | Pending waits for the next run. Refused was turned down and is sent again only once something changed. |
| Error Code | Why the last attempt failed. |
| Sent Fingerprint | A checksum of what was refused. |
| Saves | How often the record was saved again while the note waited. |

The list of notes is what "Still open" counts. Only a System Manager reads it, and no role may create, change or
delete a note (`kimai_sync_item.json`): a note made by hand would send a record past the switch of its kind, and a
deleted one would leave a record unsent without a trace. A note of a kind that is switched off afterwards stays
and waits; nothing is sent for it.

A note no run could ever work off is taken away by the run that finds it, with the outcome `not_released`, which
no log lists (`_work` in `run.py`, `stempelwerk/tests/test_sync_dead_notes.py`):

- The note of a record that is not released and that the sync never sent: one that was noted while it was released.
  Releasing the record again notes it again.
- The note of a project that waited for its customer, once the project is not released any more or is deleted.

So the notes that remain are the ones something can still happen to, and a site without any takes no lock in the
scheduled run.

## Failure and retry

What keeps a record from Kimai is one of two things, and the note says which (`_pending` and `_refuse` in `run.py`,
`stempelwerk/tests/test_sync_retry.py`).

| | An outage | A refusal |
|---|---|---|
| What it is | Says nothing about the record: Kimai does not answer or answers with an error of its own, the token is refused or lacks a permission, the connection is incomplete. | Is about the record or what it depends on: a name that does not fit, a record Kimai answers with 400, a project whose customer cannot go, several records of the name, an action that is switched off. |
| State of the note | Pending, with the code. A note that is Refused already stays Refused through an outage, so its refusal is not reported again afterwards. | Refused, with the code and a checksum of what was refused |
| The next run | Tries again. The scheduled run catches it up without a save. | Looks at the record again and goes the same way up to the point of the refusal. |
| In the sync log | Named by every run that fails for it: while Kimai is down or a permission is missing, each scheduled run leaves a record. | Named once. A run that meets the same refusal with the same checksum says and writes nothing; one that meets another reason reports that one. |
| It is sent | By the first run that gets through | Once what stood in its way has changed: the record, another record, a release, a mapping or the connection. |

One refusal is narrower than the others. A record Kimai itself refused with 400 (`record_refused`) is held against
the checksum of the values that would be sent, before anything is sent: the same values are not sent a second
time. Such a record is sent again only after its name, its visibility or, for a project, its customer changed in
ERPNext, also when the cause lay in Kimai and was put right there ([Known limits](#known-limits)). For a project
the checksum also holds what the row of its customer says Kimai holds of the customer, its "Sent Fingerprint" and
"Hidden in Kimai": Kimai refuses a project for its customer as well, so a refused project is sent again when the
customer was renamed, hidden or shown through the sync (`_refused_by_kimai` in `run.py`). A reconciliation sends a
record whatever its note says, since a person asked for it, and names a refusal in its answer also when the note
held that very refusal already. It keeps the refusal on the note a save left for the record, with the code and the
checksum, as a run does: the run that follows holds the same values against the note, sends nothing and reports
nothing (`_one` in `reconcile.py`, `again` of `_send`, `stempelwerk/tests/test_reconcile.py`).

## Every code and what to do

The codes a person meets: under "Error Code" of a sync log record and of its details, on a note, and as the reason
of a record the reconciliation leaves open. The sentences are in `record_text` and `run_text` of
`stempelwerk/sync/result.py`, `reason_text` of `stempelwerk/sync/reconcile_rules.py` and, for a failed call to
Kimai, `stempelwerk/kimai/messages.py`; each has a German row.

### About a record

| Code | Meaning | What to do |
|---|---|---|
| `name_blank` | The name is empty. | Give the record a name. |
| `name_too_short` | The name has fewer than the 2 characters Kimai asks for. | Lengthen the name. |
| `name_too_long` | The name has more than the 150 characters Kimai allows. | Shorten the name. |
| `name_forbidden_character` | The name holds `<`, `>`, `"` or `=`, which Kimai refuses. | Take the character out of the name. |
| `ambiguous_name` | Kimai holds several records of this name that no row names. | Map the right one by hand, or rename the others in Kimai. |
| `mapped_ambiguous` | Several Kimai records are mapped to this record, so no change was sent to any. | Leave it, if the rows are meant; the record is then no longer kept up to date in Kimai. Otherwise remove the rows that are wrong and save the record. |
| `kimai_record_gone` | The Kimai record of the row no longer exists. Nothing was created in its place. | Remove the row, or change it to the record that stands for it now. |
| `record_refused` | Kimai answered the record with 400; the sentence gives Kimai's reasons. | Change the record in ERPNext; it is sent again once it has changed, a project also once the row of its customer has. |
| `project_without_customer` | The project has no customer, and Kimai has no project without one. | Set the customer of the project. |
| `customer_switched_off` | The customer of the project is not in Kimai, and customers are switched off. | Switch customers on, or map the customer by hand. |
| `customer_not_released` | The customer of the project is neither released for this connection nor mapped in it. | Release the customer; the project follows with the same run. Or map the customer by hand. Where the customer is restricted to other companies, allow this one in ERPNext first. |
| `customer_disabled` | The customer of the project is disabled and not in Kimai. | Enable the customer, or map it by hand. |
| `customer_hidden` | Kimai hides the customer of the project, by what its row says, and takes no new project under it. | Nothing, when the customer's own entry in the log says why it is not shown and that is put right: the project follows by itself. Otherwise take the customer into use, release it, or switch customers or "Hide and show in Kimai" on. |
| `customer_not_synced` | The customer of the project could not be sent, or is left open by the reconciliation. | See the customer's own entry in the log or the plan. |
| `customer_ambiguous` | Several Kimai customers are mapped to the customer of the project. | Create the project in Kimai and map it by hand. |
| `customer_elsewhere` | The customer of the project stands in the list of another connection to the same Kimai, so no project of this one goes under it. | Give the project another customer, or move the customer to the list of this connection. |
| `customer_contested` | The customer lists of this Kimai were changed at the same moment. | Nothing, the next run tries again. |
| `create_switched_off` | Kimai lacks the record, and "Create in Kimai" is off. | Switch it on, or create the record in Kimai and map it. |
| `update_switched_off` | The name, or the customer of the project, differs from Kimai, and "Change in Kimai" is off. | Switch it on. |
| `hide_switched_off` | The record is to be hidden or shown, and "Hide and show in Kimai" is off. | Switch it on. |
| `unexpected_error` | An error no rule foresaw stopped this record. | Read the Error Log, title "Stempelwerk master data sync". |

A code of the rules without a sentence of its own gets the general one, "This record could not be sent to Kimai."

### About a field of a project

The project itself is in Kimai as it should be; only the named field did not go.

| Code | Meaning | What to do |
|---|---|---|
| `end_before_start` | The expected end is before the expected start, so neither goes. | Correct the dates of the project. |
| `hours_out_of_range` | Kimai takes 0 to 596000 hours. | Correct the hours budget. |
| `time_right_missing` | The user of the token may not see or change the hours of the project in Kimai. | Give its role the permission `time_project`; the next run sends the hours. |
| `number_too_long` | The project number has more than the 10 characters Kimai allows. | Rename the project, or switch the numbers off. |
| `number_characters` | The project number holds `<`, `>`, `"` or `=`. | Rename the project. |
| `number_taken` | Another project in Kimai has this number, and Kimai refused it for this one. | Give that one another number in Kimai; the next run sends it. |
| `order_number_too_long` | The order number has more than the 50 characters Kimai allows. | Shorten it in the Sales Order. |
| `order_of_other_company` | The sales order of the project belongs to another company, so its number and its date do not go. | Choose an order of the project's company, or none. |
| `project_value_unreadable` | A value of the project or its order cannot be read with certainty, so none of the fields goes. | Enter the value again and save. |
| `project_field_refused` | Kimai refused the field; the sentence gives Kimai's reason. | Change it in ERPNext; it is sent again with the next change of one of these fields. |
| `project_field_not_stored` | Kimai took the change and holds another value. | Compare the project in Kimai with ERPNext. |
| `project_fields_switched_off` | The fields differ from Kimai, and "Change in Kimai" is off. | Switch it on. |

### Only in the plan of the reconciliation

| Code | Meaning | What to do |
|---|---|---|
| `foreign` | No record of ERPNext that takes part has the name of this Kimai record. | Nothing, or map it by hand if it belongs to a record of ERPNext. |
| `already_mapped` | The one Kimai record of this name is mapped to another record already. | Rename one of the two, or create the record in Kimai and map it by hand. |
| `several_records` | Several records of ERPNext have this name. | Map them by hand, or rename them. |

### About a call to Kimai, on a record or as the reason a run ended

| Code | Meaning | What to do |
|---|---|---|
| `not_configured` | The Kimai address or the API token of the connection is missing. | Enter both. |
| `migration_pending` | The site still waits for its migration from 0.3.0. | Finish the [migration](app.md#when-the-site-names-no-company). |
| `token_refused` | Kimai answered 401. | Check that the token is complete and neither expired nor deleted. |
| `permission_missing` | Kimai answered 403; the sentence names the permission of the refused call. | Grant it to the role of the token's user ([kimai.md](kimai.md#what-the-master-data-sync-needs)). |
| `unreachable`, `timeout`, `tls` | Kimai did not answer, not in time, or the secure connection failed. | Check the server and its certificate; the scheduled run tries again. |
| `insecure_address`, `invalid_address`, `invalid_token` | The client refused the address or the token before any request. | Correct the connection. |
| `redirected` | The address redirects to another one. | Enter the address Kimai itself answers at. |
| `not_found` | A 404: no Kimai API at this address, or, on a change, a record whose absence the list did not confirm. | Check the address. |
| `server_error`, `unexpected_status` | Kimai answered with a 5xx or another status the client does not expect. | Check the logs of Kimai; the scheduled run tries again. |
| `not_kimai`, `paging_inconsistent` | An answer that is no JSON or not of the expected shape, or a list that came in pages though the whole was asked for. | Check that the address points to a Kimai of a version this app was checked against ([kimai.md](kimai.md)). |
| `time_budget` | The run or the reconciliation used up its time. | Nothing: the next run goes on; start the reconciliation again. |
| `job_timeout` | The queue stopped the run. | Nothing: what it did before is kept, the rest stays noted. |
| `unexpected_error` | An error no rule foresaw ended the run. | Read the Error Log. |

## Known limits

- **No statement here was confirmed one by one against a real Kimai.** Every statement about Kimai is read in its
  source at 2.78.0 and rebuilt in the fake of the tests ([kimai.md](kimai.md)). The run that confirms them is still
  open.
- **The dialog of the reconciliation was not exercised in a browser.** The tests cover the three methods on a site, and
  of the form script that it calls only these methods, sends the checksum of the plan it showed and builds nothing from
  markup (`stempelwerk/tests/test_reconcile_plan.py`). The script itself runs in the tests on a stand-in for `frappe`,
  `document` and the dialog of the desk (`stempelwerk/tests/page_harness/settings_form.test.js`): what it shows of a
  plan row by row, what it says after "Sync master data now", which plan a confirmation names and what it does with two
  readings whose answers cross. What a real desk does with it, the dialog of Frappe, its buttons, the freeze during a
  confirmation and the look, is not exercised.
- **A project number that is held twice in Kimai blocks every change of that project.** While Kimai does not allow
  duplicate numbers it checks the number with each change, so it refuses the name and the visibility of such a project as
  well (`record_refused`).
- **A field Kimai refused by itself is tried again only with the next change in ERPNext,** for instance a number that a
  project has which the token cannot see.
- **Duplicate numbers allowed in Kimai later are not noticed.** A number Kimai refused before goes once the other project
  gives it up, when the project in ERPNext gets another number, or after the numbers were switched off and on again in the connection while "Change in Kimai" is on.
- **A change of a name that came without a save is not noticed.** The scheduled run compares the visibility alone.
- **A mapping blocks the delete in ERPNext while its kind is switched off.** The app removes the rows of a deleted
  record only for a kind that goes to Kimai; otherwise Frappe refuses the delete for the link, as it did before the
  sync, and the row has to be removed by hand first. The same holds for a record that is not released and was never
  sent.
- **A row made by hand is brought to ERPNext's name at the first save of its record.** It has no checksum, so the
  sync takes the Kimai record for unknown and sends the name and the visibility of ERPNext, which renames the
  Kimai record if it was named differently and shows it if it was hidden. This holds for a released record only.
- **A record Kimai refused for a cause that lies in Kimai is sent again only after a change the app can see.** A
  project refused because its Kimai customer was hidden by hand there is an example: showing the customer in Kimai
  changes nothing on the site, so the project waits until it is saved with another name, visibility or customer,
  until a change of its customer went to Kimai through the sync, or until a reconciliation sends it.
- **A record the reconciliation maps while Kimai hides it stays hidden until the next scheduled run.** The run
  shows such a record at once.
- **Several Kimai records mapped to one record of ERPNext are not kept up to date.** The mapping table allows it
  for the import; the sync then changes none of them (`mapped_ambiguous`), sends no project under such a customer
  (`customer_ambiguous`), and the note stays among "Still open".
- **Changes made in Kimai are not read back.** A record renamed, shown or hidden by hand in Kimai keeps that at
  first: the sync compares with what Kimai answered last, so a save in ERPNext that changes nothing sends nothing,
  and the difference is noticed only after the next change the sync sends for the record.
