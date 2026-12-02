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

Installing creates the app's DocTypes, the Print Format "Activity Report", the workspace, sidebar and dock entry, the
custom fields on Timesheet and Sales Invoice (below) and one scheduled job. Every migrate brings the custom fields up
to date (`after_install` and `after_migrate` in `stempelwerk/hooks.py`, carried out by `stempelwerk/install.py`).
The app creates no role of its own.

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
| Company | `company` | The company of the invoice drafts when the project of an entry names none. Not required by the form, but the fetch and the billing refuse to run without it. |
| Default invoice item | `default_item` | The item the hours are billed with on a draft. Required once fetching is on. |
| Users must be mapped to employees | `require_employee_mapping` | Ticked by default: an entry is billed only once its Kimai user is mapped to an Employee. Unticked, the user is not needed. |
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
- with fetching on: no address, no token, no start date, no default invoice item;
- a fetch interval outside the four choices.

The transport to Kimai accepts only `https://`, except for `localhost` and `127.0.0.1`, and follows no redirect
(`stempelwerk/kimai/client.py`). The settings form does not check this; the first request does and answers that the
address must start with `https://`.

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

One scheduler entry runs every 15 minutes (`scheduler_events` in `stempelwerk/hooks.py`). It decides from the
settings whether a fetch is due (`is_due` in `stempelwerk/settings_rules.py`): the first run always is; after that a
run is due once the chosen interval has passed since the start of the last run of any kind, less half a step
(7.5 minutes) so that a run that started a few minutes late does not push the next one by a whole step. A stored
interval outside the four choices is due as well: the run then refuses the settings and writes that to the fetch log.
Changing the interval needs no migrate.

A run starts only when fetching is on and the settings are complete, including the company (`refusal` in
`stempelwerk/kimai/fetch_rules.py`); otherwise the fetch log records the refusal as `fetch_disabled` or
`settings_incomplete`. Runs never overlap. "Fetch now" on the billing page starts a run at once.

What a run reads: every stopped, billable, not exported entry of every Kimai user that begins on or after the start
date ([kimai.md](kimai.md#the-timesheet-query)). Each becomes one draft Timesheet with one row, found again by its
Kimai ID on the next run. After a complete read, the draft of an entry that has left that set is deleted. A change
in Kimai to an entry that is already on an invoice is not applied and is reported.

Deleting an imported Timesheet in ERPNext takes the export mark of its entry back in Kimai first, so the next run
imports the entry again ([kimai.md](kimai.md#the-export-toggle)). When Kimai cannot be reached or refuses, for
instance because the role of the token's user lacks `edit_exported_timesheet`, the delete is refused with the reason
and the Timesheet stays. This holds for every delete that runs through Frappe, the bulk delete of the list view
included, one Timesheet at a time. A delete that goes around Frappe's document deletion, such as ERPNext's deletion
of all transactions of a company, calls no hook and leaves the marks in Kimai (`stempelwerk/timesheet_events.py`).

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

## The fetch log

Every run writes one Kimai Fetch Log record, named `KIMAI-FETCH-<year>-<number>`: Started, Finished, Outcome
(Success, Partial, Failed), the counters (Entries Read, Timesheets Created, Updated, Unchanged and Removed, Skipped
While Running, Refused as Unreadable, Not Saved, Unmapped, Export Marks Caught Up, Export Marks Pending, Kimai Users,
Own Entries Only), Error Code and Error Message for a failed run, and one detail row per entry it did not take, with
the Kimai id and a stable reason, never the entry's content. Rows beyond a limit are counted under "Further Entries
Not Listed".

Kimai Users counts the different Kimai users the entries read belong to. When a clean read of at least five entries
belongs to one user alone and that user is the API token's own, the token's role probably lacks
`view_other_timesheet`, and Kimai then hides everyone else's entries without an error: the run adds one detail row
with the reason "Own entries only" (no Kimai id) and a sentence naming the permission, and Own Entries Only holds the
number of entries read. This is a warning, not a failure: the entries are saved as always and the outcome stays
Success, because a team of one gets the same answer on every run and a permanently partial log would hide the real
partial runs. The billing page's fetch status shows "only the API token's own entries" in orange, as it does for
unmapped entries. Why and how it is detected: [kimai.md](kimai.md#what-the-fetch-notices-about-these-permissions).

Only the fetch writes a record; nobody can create or change one by hand
(`stempelwerk/stempelwerk/doctype/kimai_fetch_log/kimai_fetch_log.py`). Records are kept for 90 days
(`RETENTION_DAYS`); older ones are deleted each time a new record is stored.

## Mappings

A Kimai Mapping row ties one Kimai thing to one ERPNext record. Nothing is guessed: an entry with a part that has no
row waits as Unmapped.

| Kind | Target DocType |
|---|---|
| Customer | Customer |
| Project | Project |
| Activity | Activity Type |
| User | Employee (needed only while "Users must be mapped to employees" is ticked) |

A row has Kind, Kimai ID, Kimai Name (for reading only, it decides nothing), Target Type (follows from the kind) and
Target. It is named `<Kind>-<Kimai ID>`, so each Kimai thing has at most one row; Kind and Kimai ID cannot be changed
once the row is saved. Several rows may point at the same ERPNext record.

Applying a mapping: saving, changing or deleting a row resolves again every open draft Timesheet whose stored Kimai
references name that Kimai thing, against the mapping table as it is now, without asking Kimai
(`apply_mapping` in `stempelwerk/mapping/site.py`). A draft becomes Ready when every required part is mapped, and
Unmapped otherwise. It is Unmapped as well when its mapped project belongs to another customer than its mapped
customer. A Timesheet a person excluded stays excluded, but its targets follow the mapping. The company of a draft
Timesheet is that of its project, else the one in the settings; the billing page bills only the settings' company
and leaves the entries of another company out ([billing.md](billing.md#customers)). A Timesheet ERPNext refuses to save stays as it was and is
counted.

Rows are made in the Kimai Mapping list or, for the entries of a customer, with "Map" on the billing page
([billing.md](billing.md#mapping-in-place)).

## Roles

The app gives rights to ERPNext's roles only.

| DocType or page | System Manager | Accounts Manager | Accounts User |
|---|---|---|---|
| Stempelwerk Settings | read, write | read, write | none |
| Kimai Mapping | all | all | read, create |
| Kimai Fetch Log | read, delete, report, export | read, delete, report, export | read, report |
| Billing Run | read, delete, report, export | read, delete, report, export | read, report |
| Billing page | not a role of the page | yes | yes |

The billing page is open to the Accounts Manager and the Accounts User; the System Manager is left out on purpose
(`PAGE_ROLES` in `stempelwerk/api.py`). Every call of the page also needs a right on the DocType the work lands in,
as the site grants it (`NEEDS` and `check_access` in `stempelwerk/api.py`):

| Kind of call | Calls | Right needed besides a page role |
|---|---|---|
| page | `setup_status` | none |
| read | `overview`, `entries`, `preview`, `fetch_status`, `selection_total`, `batch_status`, `batch_runs` | read Timesheet |
| fetch | `fetch_now` | create Timesheet |
| change | `exclude`, `include` | write Timesheet |
| map | `map` | create Kimai Mapping |
| draft | `create_draft`, `create_batch`, `retry_batch` | create Sales Invoice |
| undo | `undo_batch` | delete Sales Invoice |

With the default rights, an Accounts User may map on the page, since the role may create Kimai Mappings. A site that
takes that right away takes the mapping on the page away too.

These are rights on a DocType. Beyond them, what a user sees and changes on the page follows their permissions on
each Timesheet in ERPNext, User Permissions on Customer, Company and Employee included: a user restricted to one
customer or one company sees, excludes and bills only that customer's or company's entries, and sees only the billing
runs and run rows they may read. You see what you may read; a customer is billed only by someone who may read all of
its open entries: one with open entries hidden from the user is blocked by their count, and a run is undone or
retried only by someone who may read every customer it would act on
([billing.md](billing.md#what-a-user-sees-and-changes)).

## What the app adds to stock DocTypes

On **Timesheet**, a section "Stempelwerk" after the last field of ERPNext (`stempelwerk/timesheet_fields.py`). The
fields are read-only, left behind by duplicate and amend, and kept off printouts.

| Field | Label | Purpose |
|---|---|---|
| `stempelwerk_kimai_id` | Kimai ID | The Kimai id of the entry, unique, so a repeated fetch finds the Timesheet it made before. Empty on Timesheets that do not come from Kimai. |
| `stempelwerk_state` | Billing State | Unmapped, Ready or Excluded. "On a draft" and "billed" are not stored; they are derived from the invoices. |
| `stempelwerk_missing_part` | Missing Mapping | Which parts lack a mapping, such as `Project,User`. |
| `stempelwerk_exclusion_reason` | Exclusion Reason | The reason a person gave for excluding the entry. |
| `stempelwerk_last_seen` | Last Seen in Kimai | When a fetch last read the entry. |
| `stempelwerk_export_pending` | Kimai Export Pending | The entry is stored and still has to be marked as exported in Kimai after the import; the next fetch tries again. |
| `stempelwerk_exported_at` | Exported to Kimai | When Kimai took the export mark the app set after the import. Empty while the entry is not marked. |
| `stempelwerk_kimai_references` | Kimai References | The Kimai ids and names of customer, project, activity and user, and the recorded seconds. |

On **Sales Invoice**, one hidden, read-only field `stempelwerk_rounding_rule` (label "Rounding Rule") after
`amended_from`: the rounding rule a draft was billed with, from which the activity report is read back
(`stempelwerk/invoice_fields.py`).

The app also hooks `on_submit` and `on_cancel` of Sales Invoice for the export mark, and lets a Sales Invoice draft
be deleted although a Billing Run names it (`doc_events` and `ignore_links_on_delete` in `stempelwerk/hooks.py`).

## What ERPNext must have before billing works

The code refuses with a message that names what is missing:

- **Stempelwerk Settings** with a Company and a Default invoice item.
- **A default currency of the company.** The draft is in that currency.
- **A fiscal year that covers today,** the posting date of the draft.
- **A selling price list in the company's currency:** the customer's default price list, else the default of the
  Selling Settings. No exchange rate is ever guessed.
- **A rate for every entry.** The app leaves the rates of a Timesheet empty, so ERPNext fills them from the Activity
  Cost or the Activity Type. A ready entry without a rate refuses the draft of its customer.
- **Print Settings that allow printing drafts** (the default) and a working PDF engine (wkhtmltopdf): the draft is
  not created without its activity report.

When "Users must be mapped to employees" is unticked, ERPNext checks overlapping time per user rather than per
employee, and that user is whoever runs the fetch, so two people working at the same time collide: the second entry
is not saved and the fetch log reports it as an overlap. The app neither reads nor changes the Projects Settings
flag `ignore_user_time_overlap` that governs this check.

## Removing the app

```sh
bench --site <site> uninstall-app stempelwerk
```

What goes: the app's DocTypes with their records (the settings with the Kimai address and the token, the mappings,
the fetch log and the billing runs), the custom fields on Timesheet and Sales Invoice and what Customize Form keeps
about them, the Print Format, the workspace, sidebar and dock entry, the copies Frappe keeps of deleted records of
the app, versions, comments and shares on them, the counters of the naming series, the users' saved settings of the
app's views, and the scheduled job (`after_uninstall` in `stempelwerk/install.py`).

What stays: the Timesheets and the Sales Invoices with their attached activity reports, which are ERPNext documents,
and the database columns of the app's fields with their values, the Kimai IDs among them, because Frappe keeps the
column of a deleted custom field. No form, report or API shows those fields any more. The export marks in Kimai stay
as they are.

A CI job checks both lists on a site, before and after the removal ([development.md](development.md#ci)).
