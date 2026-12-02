# Billing

How open Timesheets become Sales Invoice drafts, and how the export mark in Kimai follows the invoices. Everything
here is built and tested in this repository, but has never run against a real Kimai or a productive ERPNext, and the
billing page has not yet been checked in a browser at its three widths.

## The billing page

"Billing" in the Stempelwerk workspace (page `stempelwerk-billing`), open to the Accounts Manager and the Accounts
User ([app.md](app.md#roles)). The page is built with Vue under `stempelwerk/public/js/billing/` and has three
layouts (`layouts/`): below 768 pixels two levels with push navigation, from 768 the customer list beside a detail
area with tabs, from 1200 three columns (`layout.js`). States for loading, empty, errors and missing access are in
`states.js` and `components/States.vue`.

Missing access is recognised by the HTTP status as well as by the type of the error. The desk's `frappe.call` hands
its error callback nothing for a 403 (frappe/public/js/frappe/request.js:125-151 at v16.61.0), so `api.js` keeps the
parsed body that `always` receives before the error callback (:300-322) and reads the status of the returned jqXHR;
a 403 is reported as `PermissionError`. Where the desk does not call the error callback at all (:141-147), the
rejection of the jqXHR settles the request.

When billing is not set up, the page says what is missing instead of showing data (`setup_status`; codes under
[setup problems](#setup-problems)).

### Period

A month or a first and last day, at most 366 days (`stempelwerk/api_contract.py`, `MAX_PERIOD_DAYS`). Without a
period the server takes the previous month (`default_period` in `stempelwerk/billing/site.py`).

### Customers

Stempelwerk bills one company: the one in the settings. Every draft is a Sales Invoice of that company, so an open
entry whose Timesheet belongs to another company (the fetch gives a Timesheet the company of its project) is never
billed: it is left out with the reason `other_company`, it blocks its customer, the overview counts it under
`counts.other_company`, and a draft or a billing run for that customer is refused with the code `other_company`
(`OpenEntry.other_company` and `LeftOutReason.OTHER_COMPANY` in `stempelwerk/billing/preview.py`, read in
`stempelwerk/billing/open_entries.py`). An unmapped or excluded entry keeps its own reason whatever its company.

The list shows every customer with open entries in the period, each with a status (`CustomerStatus` in
`stempelwerk/billing/preview.py`):

| Status | Meaning |
|---|---|
| ready | at least one entry can be billed, and nothing blocks the customer |
| blocked | at least one entry of the customer in the period is Unmapped; the draft button is disabled until it is mapped |
| nothing_open | nothing to bill: every entry is excluded, has no duration or has no rate |

A customer is blocked as a whole because billing the mapped part would let the unmapped work slip to a later
invoice unnoticed. The same holds for an entry without a rate: it refuses the draft of its customer
(`refusal` in `stempelwerk/billing/draft_plan.py`).

### Entries

The entries of the chosen customer, each with date, person, project, activity, description, recorded and billed
duration. An entry that is not on the invoice says why (`LeftOutReason`): `unmapped`, `excluded`, `zero_duration`
or `no_rate`. Entries the app cannot read with certainty are counted and not billed.

### Excluding and taking back

"Exclude…" asks for a reason of at most 140 characters (`MAX_REASON`) and sets the Timesheets to Excluded with that
reason; an excluded entry offers to be included again. Up to 500 Timesheets go in one request (`MAX_TIMESHEETS`).
Refusals are listed under [exclude and include](#exclude-and-include).

### Mapping in place

"Map…" on an unmapped entry opens a form for the missing Kimai customer, project, activity or user and an ERPNext
target. It saves a Kimai Mapping row and applies it at once to every open entry of the same Kimai thing
([app.md](app.md#mappings)).

### Options, preview and summary

The options bar chooses the rounding and the grouping. The preview shows the invoice lines exactly as the draft will
store them; the summary bar shows the totals and the button "Create draft".

### The states of an entry

An entry is fetched, ready, on a draft, pending for the export mark and billed; beside this path it can be
unmapped, excluded, freed by a deleted draft or a cancelled invoice, stale, or removed. The
[interactive version](https://codeministry-io.github.io/stempelwerk/entry-lifecycle.html) names the source of each state.

[![The states of a Kimai entry in Stempelwerk: fetched, ready, on a draft, export pending and billed on the main path; unmapped, excluded, draft removed, freed, release pending, stale and Timesheet cancelled beside it, with what moves an entry from one to the other](entry-lifecycle.svg)](https://codeministry-io.github.io/stempelwerk/entry-lifecycle.html)

## Rounding

Each entry is rounded on its own, always **up** to the next full step (`stempelwerk/billing/rounding.py`). Billed
time never falls below recorded time, and the difference is shown next to the entry. Durations are whole seconds
throughout and become hours only at the end, as a `Decimal`.

| Rule | Step |
|---|---|
| `none` | one second: the recorded duration is billed |
| `6` | 6 minutes |
| `15` | 15 minutes |

Worked examples, taken from `stempelwerk/tests/test_rounding.py`:

| Recorded | Rule | Billed | Difference |
|---|---|---|---|
| 1:08 | 15 | 1:15 | +0:07 |
| 1:47 | 15 | 2:00 | +0:13 |
| 1:08 | 6 | 1:12 | +0:04 |
| 1:12 | 6 | 1:12 | +0:00 |
| 1:12:01 | 6 | 1:18 | +0:05:59 |
| 0:00:01 | 15 | 0:15 | +0:14:59 |
| 0:15:01 | 15 | 0:30 | +0:14:59 |
| 1:08:30 | none | 1:08:30 | 0 |
| 0:00 | any | 0:00 | 0 |

Totals are summed from the rounded entries and never rounded again: 1:08 and 1:47 at 15 minutes are recorded
2:55 and billed 3:15, a difference of 0:20.

## Grouping

The billed entries become invoice lines (`stempelwerk/billing/grouping.py`):

| Grouping | Entries on one line share |
|---|---|
| `project` | project, item and rate |
| `activity` | activity, item and rate |
| `project_activity` | project, activity, item and rate |
| `entry` | nothing: each entry is a line, in date order |

A line always has exactly one item and one rate, so a project billed at two rates gives two lines.

**Amounts are quantity times rate as ERPNext computes them.** ERPNext rounds the quantity to the precision it
stores (three decimals unless the site sets another), and computes the amount of each row as quantity times rate,
rounded to the currency; the app cannot override it. The preview prices each line the same way, which is why it
equals the draft. The price is that the total can depend on the grouping. With invented numbers:

- **It holds** where every billed quantity times the rate is a whole number of cents. At 6 or 15 minutes the
  quantities are multiples of 0.1 h or 0.25 h, and at a rate of 120.00 that is 12.00 or 30.00 per step: two
  entries of 0:15 cost 30.00 each, and one line of 0.5 h costs 60.00. Same total.
- **Rule `none`:** two entries of 50 minutes at 120.00 are 0.833 h and 99.96 each, 199.92 per entry, but one
  project line of 6000 seconds is 1.667 h and 200.04.
- **A rate that does not fit the step:** 0.25 h at 95.50 is 23.875, stored as 23.88 per entry, so two entries are
  47.76, while one line of 0.5 h is 47.75.

## The preview equals the draft

The page's preview and the draft are built by the same functions from the same reader. When the draft is created,
the app reads back the item rows ERPNext stored and compares item, quantity, rate and amount with the preview; if
anything differs, there is no draft (`draft_differs`). Pricing rules are ignored on the draft, because a rule that
changed the rate would make it differ.

## Creating a draft

"Create draft" for one customer and period (`create_draft` in `stempelwerk/billing/drafts.py`):

1. checks the user's right to create a Sales Invoice;
2. builds the preview again and refuses a blocked customer, an entry without a rate, or nothing to bill;
3. locks the Timesheets and checks that none is already on another invoice;
4. submits each draft Timesheet, because ERPNext bills submitted Timesheets only;
5. inserts the Sales Invoice draft in the company's currency with its selling price list, the period as from and to
   date, and today as posting date;
6. compares the stored rows with the preview;
7. attaches the activity report as a private PDF.

All of it happens in one savepoint: any refusal or error rolls back everything, so no half-made draft and no
Timesheet submitted for nothing stays. The app never submits the invoice; a person checks and submits it.

## The activity report

Every draft gets an activity report, attached to it as a private PDF made with the Print Format "Activity Report"
(`stempelwerk/stempelwerk/print_format/activity_report/`). The customer sees the customer, the invoice and the
period, then one row per billed entry with date, employee, project, activity, description and billed duration, a
subtotal per project, the total of the entries and the hours on the invoice. Its totals come from the same rounding
functions as the invoice quantities.

The PDF is a snapshot of the draft, and it is made again when a person submits the invoice. The Print Format renders
the report from the invoice's Timesheets, which no fetch changes any more once they are on an invoice, with the
rounding rule kept on the invoice. An invoice Stempelwerk did not create shows a note that it has no activity report.

### At submit

When a person submits an invoice that lists Timesheets of the app (`stempelwerk.billing.report_submit`), the report
is built again from the Timesheets the invoice lists at that moment and the rule kept on it, rendered, attached as a
new private PDF, and the draft's report is deleted. The app recognises its own report by the File's name, kept in
the hidden field `stempelwerk_report_file` of the invoice; a renamed report is still replaced, and every other
attachment stays. Exactly one report of the app hangs on the submitted invoice. A credit note, an invoice without
Timesheets of the app and an amended copy (which keeps no rounding rule) are left alone. The hook runs before the
export mark's hook; neither depends on the other.

Each item line of a draft remembers the Timesheets it bills in the hidden field `stempelwerk_timesheets` of the item
row, so the submit compares the lines with the new report one by one. The submit is never refused for a difference;
instead the person gets one orange notice, "Activity report made again", that names each one:

- a line whose hours differ from the hours of its entries on the report (a quantity changed by hand);
- a Timesheet a line names but the invoice no longer lists (a Timesheet row removed): the report leaves it out, and
  because ERPNext sets the invoice only on the time logs the invoice lists, that Timesheet stays submitted with no
  invoice on its time log, keeps its state Ready, is not marked exported in Kimai and is open for billing again;
- a Timesheet the invoice lists but no line bills, or one billed on two lines.

A line the person added that bills no Timesheet (travel, a flat fee) is no difference and gives no notice. If the
notice names something that was not intended, cancel the invoice and correct it.

If the report cannot be made at submit (no PDF generator, a rendering error, a site that protects the attachments
of submitted documents), the submit still goes through: the draft's report stays attached, one Error Log names the
invoice and the kind of failure (no text of the entries), and the person gets the orange notice "Activity report of
the draft kept": the attached report is the one from the draft and may not show later changes to it.

Two refusals keep a draft from going out without its report:

- `report_differs`: the report read back from the draft is not the preview's, or its hours are not the invoice's
  quantities line by line;
- `no_report`: the PDF could not be made, for example because wkhtmltopdf is missing or Print Settings forbid
  printing drafts.

## What a user sees and changes

What the page shows follows the calling user's permissions on Timesheet in ERPNext, User Permissions on Customer
and Company included: `customer` and `company` are Link fields of Timesheet, so a user restricted to one customer or
one company sees only that customer's or company's Timesheets in the desk, and the page shows them no more
(`stempelwerk/billing/site.py`). Every reader selects the candidate Timesheets and then keeps only those the user may
read, learnt with one `frappe.get_list` over the candidate names, which applies the user's User Permissions and the
site's permission query conditions (`frappe/__init__.py:1362-1382` and `frappe/model/qb_query.py:40-41`, `:194-213`
at v16.61.0). A user without any User Permission sees what they saw before.

You see what you may read; a customer is billed only by someone who may read all of its open entries. A User
Permission on Employee hides the Timesheets of every other employee, and ERPNext creates one for every user linked to
an employee, so a bookkeeper who is also an employee would otherwise see and bill only their own hours. The open
Timesheets a reader drops are therefore counted by the customer their record names (`count_hidden` in
`stempelwerk/billing/open_entries.py`), and that count is all that is said of them: it is answered as `hidden`, and
while it is above zero the customer is blocked, `create_draft` refuses with `hidden_entries`, and a billing run skips
the customer as blocked with the reason code `hidden_entries`. A hidden Timesheet without a customer counts with the
entries without a customer. One of a customer the user may not read as a Customer document is counted nowhere: that
customer is not listed, and its work is not attributed to anyone the user can see.

- **Overview:** customers, totals, counts, unreadable entries and entries without a customer are all made of the
  permitted Timesheets only, and the hidden ones are counted under `counts.hidden` per customer,
  `unassigned_counts.hidden` and `totals.hidden`. A customer the user may not read does not appear; one they may read
  all of whose open Timesheets are hidden appears blocked, with nothing but its count.
- **Entries and preview** of a customer the user may not read (a document-level `frappe.has_permission` on the
  Customer) are refused with a permission error; otherwise they hold only permitted Timesheets and count the hidden
  ones under `counts.hidden`, the preview's `status` then `blocked`. The entries without a customer hold only
  Timesheets the user may read and count the hidden ones without a customer.
- **Selection total:** a Timesheet the user may not read refuses the selection like one that is not open.
- **Exclude, include and drafts** check `frappe.has_permission("Timesheet", "write", doc)` for every Timesheet they
  would change, all or nothing, and refuse with `not_permitted`.
- **Billing runs:** the job runs as the person who started it (see below) and reads the overview with their
  permissions, so a run covers only the customers its starter may bill; a retry works only the failed customers the
  person retrying may read. `batch_runs` and `batch_status` show only runs the user may read (Billing Run's own
  permissions, with User Permissions on its Company), and inside a run only the rows, and totals, of customers the
  user may read. A run is undone only by someone who may read every customer it made a draft for, and retried only
  by someone who may read every customer that failed; anyone else gets `allowed: false` with the reason
  `not_all_visible` in `batch_status`, and `undo_batch` and `retry_batch` refuse them before they change anything.
  The progress event of a run (`stempelwerk_batch`) names customers, so its full message goes only to the person the
  job runs as (who started or retried the run) and to the person who started it; every other enabled user with a
  role of the page gets the same event with `run`, `done`, `total` and `finished` alone, so their page reloads
  `batch_status`, filtered for them. The fetch event carries counters only, no customer, and still goes to every
  user of the page.

Mapping on the page is not filtered: a Kimai Mapping is a rule of the whole site, and saving it applies it to every
open draft of the same Kimai thing, as a save in the desk does.

## Billing runs

A billing run creates a draft for every customer of a period in a background job, with one rounding and one
grouping, and records it as a Billing Run named `SW-RUN-<year>-<number>` (`stempelwerk/billing/batch.py`). The
server offers it (`create_batch`, `batch_status`, `batch_runs`, `undo_batch`, `retry_batch` in `stempelwerk/api.py`),
and the page's API module knows these calls, but no component of the page starts a run yet; today a run is started
from code (`stempelwerk/operations.py`).

Each customer of the run gets an outcome: Draft created, Skipped: blocked, Skipped: nothing open, Skipped: missing
rate, or Failed with the refusal code of the draft. The run ends as Finished or Finished with errors. A run whose job
died (killed, or lost from the queue) is recognised and ended as Finished with errors
(`stempelwerk/billing/batch_rules.py`): by a scheduler entry every 15 minutes (`close_stale_runs` in
`stempelwerk/billing/batch.py`, listed in `stempelwerk/hooks.py`), by the next start before any of its checks, by a
retry, and by an undo of that run, which can then go ahead. `batch_status` and `batch_runs` only read: Frappe rolls a
GET request back instead of committing it (`after_request` in `frappe/app.py:445` at v16.61.0), so a dead run shows
as running there until one of those has closed it. A customer blocked by entries of another company is skipped as
blocked with the reason code `other_company`.

- **Undo** deletes the drafts of a finished run and marks it Undone. It is refused while the run has not finished,
  once it is undone, as soon as one of its invoices is submitted, and for a user who may not read every customer
  the run made a draft for. It needs the right to delete Sales Invoices.
- **Retry** attempts again the customers that failed, only for a run that finished with errors and has failed
  customers, and only by a user who may read every one of them.

A customer named in a run can be deleted later (`stempelwerk/hooks.py` lists the Billing Run under
`ignore_links_on_delete`). Such a customer is hidden from no one: it never refuses a retry or an undo, and a retry
records it as Skipped: nothing open (`hidden_customers` in `stempelwerk/billing/run_rules.py`). A customer with an
invoice cannot be deleted, so an undo never meets a draft of a deleted customer.

The progress of a run goes in full to the person the job runs as and to the person who started the run, and with its
counts alone to every other user of the page who may read the run: the right to read Billing Runs and the run's
Company, the rule `batch_status` applies. A user restricted to another company gets no event of the run.

Start, retry and undo take their locks in one order: the Company row of the run first, then the rows of dead runs
they close (`_lock_company`, then `_close_stale` in `stempelwerk/billing/batch.py`), so two of them never wait for
each other in a circle. After the Company lock, a start or retry reads the queued and running runs of an overlapping
period with a locking read (`_refuse_overlap`). Frappe sets no isolation level for MariaDB
(`frappe/database/mariadb/database.py` at v16.61.0 names none, and `begin` in `frappe/database/database.py` issues
a bare `START TRANSACTION`), so InnoDB's default REPEATABLE READ holds: a plain read would see the snapshot of the
request's first read, taken before the wait on the lock, and miss a run another start committed meanwhile. A locking
read sees the newest committed rows (Locking Reads in the MariaDB and MySQL InnoDB manuals).

### Freed Timesheets

A Timesheet stays submitted when its invoice leaves it: a draft deleted by hand or by undoing a run, a Timesheet row
removed from an invoice, an invoice cancelled. ERPNext offers no way back to a draft and refuses to edit or delete a
submitted Timesheet, so such a "freed" Timesheet is open for billing again with the data it had. The fetch never lets
it be billed with data Kimai no longer has (`stempelwerk/kimai/fetch.py`, `_check_freed`, `remove_vanished`):

- A freed Timesheet that matches Kimai stays billable.
- When a clean read shows that its entry left Kimai's open set (deleted, exported elsewhere, no longer billable),
  the fetch sets its Stale Reason (`stempelwerk_stale_reason`) to "Gone from Kimai"; when the entry or its mapping
  differs from the Timesheet, to "Changed". A changed mapping marks it as well (`stempelwerk/mapping/site.py`).
- A freed Timesheet whose "Kimai Export Pending" flag is still set is never marked "Gone from Kimai": its invoice
  was cancelled and the app's own release of the entry has not gone through yet (the token lacks the permission,
  Kimai was unreachable, or another round was busy with it), so the entry is still exported in Kimai and missing
  from the open set for that reason alone. The fetch log counts it under "Export Marks Pending", and once the
  release goes through, the next fetch reads the entry open again and the Timesheet is billable.
- The fetch reads in a fixed order: it catches up the pending export marks, reads the stored Timesheets, their
  pending flags and the invoices that list them, reads Kimai's open set, ends its transaction, looks at the
  invoices and pending flags of the freed Timesheets once more, and only then writes. A freed Timesheet is marked
  only when it was free before the read of Kimai and is still free after it (`fetch_rules.marks_stale`): for "Gone
  from Kimai" on no draft or submitted invoice and without a pending flag, for "Changed" on no such invoice (a
  changed one is marked whatever its flag, as it would otherwise stay billable with old values).
  - A Timesheet freed by a cancel that lands after the first look counts as invoiced for the rest of that run, so
    an entry that was still exported when Kimai answered is not taken for gone; the next run decides on it.
  - A freed Timesheet that a person puts on an invoice during the read of Kimai is on that invoice in the second
    look. A submit exports its entry, which is then missing from the open set although it is billed; it is not
    marked gone, and a change to its entry is reported as `billed_changed`, as for every Timesheet an invoice lists.
  - The second look sees that invoice only in a fresh read view. Frappe sets no isolation level, so MariaDB runs at
    REPEATABLE READ and every read of a transaction sees the view of its first read
    (`frappe/database/database.py:1190-1193`, `begin`, at v16.61.0). The fetch therefore ends its transaction after
    the read of Kimai (`_end_read`); it has written nothing since the catch-up, so the commit commits nothing, and
    it fires none of the fetch's callbacks, since the release of the run lock is registered only after the run.
- A Timesheet with a Stale Reason is left out of billing and never billed. Each fetch reports it again
  (`stale_gone` or `stale_changed`, counted as not saved) and clears the reason once Kimai matches it again, for
  example when an export mark of a cancelled invoice is taken back late or the entry is restored.
- A person resolves one that stays stale by cancelling it in the desk; the cancelled Timesheet keeps the Kimai id
  (it is unique), so the fetch reports the entry as `timesheet_cancelled` from then on.

The fetch does not cancel a freed Timesheet itself: the entry may be missing from the open set only for a while (an
export mark still pending), and a cancelled Timesheet holds the unique Kimai id, so a fresh draft of the entry could
not be created beside it. A Timesheet that a draft or submitted invoice lists is never touched; a difference is
reported as `billed_changed`.

The billing reader reads the Stale Reason with every row (`stempelwerk/billing/site.py`, `_rows`) and the preview
leaves a marked entry out with the reason `stale` and `left_out[].stale` set to `gone` or `changed`
(`LeftOutReason.STALE` in `stempelwerk/billing/preview.py`). Only a person's exclusion is named before it; it comes
before every reason read from the stored record, because Kimai no longer vouches for that record. It does not block
its customer: an entry gone from Kimai must not hold up the work Kimai still has, and the overview names it under
`counts.stale` per customer and `totals.stale`. A selection holding it is refused, and `create_draft` reads the
mark again under its row locks, refusing with `draft_differs` when a fetch marked a Timesheet after the preview was
read. Excluding and including a stale Timesheet is allowed, so a person may set it aside.

A description a person edits by hand on a draft Timesheet is no longer taken for a difference from Kimai: the fetch
compares what Kimai sent last time with what it sends now. A stale Timesheet a person cancels is not fetched again;
the fetch reports its entry as cancelled (`timesheet_cancelled`).

## The export mark

The only thing the app writes to Kimai is the export mark (`stempelwerk/billing/export.py`,
`stempelwerk/billing/export_rules.py`).

What happens from the submit until Kimai shows the entries as exported, and how the next fetch catches up when Kimai
could not be told. The [interactive version](https://codeministry-io.github.io/stempelwerk/submit-sequence.html)
names the source of each participant.

[![The person submits the Sales Invoice; ERPNext runs the report hook, then the export hook, which sets the pending flag on the Timesheets and queues the export job after the commit; the person gets the submitted invoice; the job asks the Kimai client per entry, which reads the entry in Kimai and toggles its export mark only when it differs, then the job clears the flag; when Kimai does not answer or refuses, the flag stays set and the person gets one notice; the next fetch first asks the export job to catch up every pending entry through the client and Kimai, and only then reads Kimai's open entries](submit-sequence.svg)](https://codeministry-io.github.io/stempelwerk/submit-sequence.html)

- **When Kimai is told:** when a person submits a Sales Invoice that bills Kimai entries, the hook only sets
  "Kimai Export Pending" on its Timesheets inside the submit, and a job runs after the submit is committed. The job
  asks Kimai to mark each entry as exported. If the submit is rolled back, the flag and the job go with it, so Kimai
  never shows as exported what is not billed.
- **Which state:** an entry must be exported exactly while its Timesheet is listed on a submitted invoice that is not
  a credit note. The state is derived from the invoices each time Kimai is asked.
- **When Kimai is unreachable:** the Timesheet keeps its flag and the next fetch tries again ("Export Marks Caught
  Up" and "Export Marks Pending" in the fetch log). A round stops at the first entry that gets no answer at all and
  leaves the rest pending. The person who submitted gets one notice, and the Error Log one entry with Timesheets and
  codes only. An entry left only because another round was asking Kimai about it at that moment (`busy`) is no
  failure: it gets neither a notice nor an Error Log entry, keeps its flag and is counted as pending by the fetch
  until it is settled.
- **No database lock while Kimai answers:** the pending Timesheets are read without a lock, and when an entry's turn
  comes, under its lock in the cache, its flag and the state its invoices ask for are read once more in a fresh
  transaction: an entry another round settled meanwhile is left alone, and any other is asked for the state wanted
  at that moment, not the one read at the start of the round. Kimai is asked, and only then, entry by entry, the Timesheet is locked and the invoices that list it are read again under a lock just
  before the flag is cleared; the flag is committed at once, so a person submitting or cancelling an invoice never
  waits for Kimai. The Timesheet is locked first, as creating a draft and excluding or including do; ERPNext's
  submit and cancel lock the invoice first, so the invoices are read with `FOR UPDATE NOWAIT` and never waited
  for: when one of them is locked at that moment, the flag is set (`locked`) and the next round finds the mark
  in place. If an invoice
  was submitted or cancelled while Kimai answered, the flag stays set (`state_changed`) and the next round sets the
  state the invoices ask for now. An entry another round is asking Kimai about at that moment is left to it
  (`busy`). When the Timesheet row itself cannot be locked in time, the flag is set by a write that never waits
  (`SELECT … FOR UPDATE NOWAIT` on the row, then the update), because a second wait for the same row could time out
  again; if that is refused too, nothing is written, and the round goes on with the next entry. Neither the job nor
  the fetch ends because of one entry's lock.

The codes of an entry the export leaves pending, as the fetch log and the Error Log name them:

| Code | What happened | Reported to the person and in the Error Log |
|---|---|---|
| `busy` | another live round holds the entry's lock in the cache and is asking Kimai about it at this moment; a lock left by a worker that died expires after its timeout (120 seconds, `ENTRY_LOCK_SECONDS`) and the next fetch settles the entry | no: the round holding it reports its own failure |
| `lock_unavailable` | the entry's lock could not be asked for at all, because the cache that holds the locks did not answer; no request was sent | yes |
| `locked` | Kimai was set, but the Timesheet row or an invoice that lists it was locked when the flag was to be written; the flag is set again by a write that never waits. Residue: if the entry's cache lock was lost and another round cleared the flag meanwhile, and that write is refused as well, the flag may stay cleared while Kimai shows the wrong state; the next submit or cancel of an invoice listing the Timesheet sets it again, or a person corrects the mark | no: only the flag waits, the next round finds the mark in place |
| `state_changed` | an invoice was submitted or cancelled while Kimai answered | yes |
| a client code such as `unreachable`, `forbidden` | Kimai refused or did not answer | yes |
- **An entry deleted in Kimai** is final: nothing is left to mark, so it is no longer pending, and it is reported.
- **Cancel:** cancelling the invoice takes the mark back the same way.
- **Credit notes** never change the mark: a credit note may be partial or a price correction, and whether the work
  is to be billed again is a person's decision, made by cancelling the invoice.
- **Deleting a draft** does not touch Kimai, since a draft never set a mark.

Kimai can only toggle the mark; how the app avoids toggling the wrong way is described in
[kimai.md](kimai.md#the-export-toggle).

## Refusal codes

Every refusal carries a stable code; the page and the server translate it into a sentence.

### Draft

`DraftRefusal` in `stempelwerk/billing/draft_plan.py`. In a billing run `hidden_entries`, `other_company` and the first three below are skips, every other one a
failure under its own code, and an error with no code is `unexpected_error` (`stempelwerk/billing/batch_rules.py`).

| Code | Meaning |
|---|---|
| `hidden_entries` | the customer has open entries in the period the user may not read; checked first; a skip in a billing run, recorded as blocked with this code |
| `other_company` | an entry of the customer belongs to another company than the one in the settings; a skip in a billing run, recorded as blocked with this code |
| `blocked` | the customer has entries without a mapping in the period |
| `no_rate` | a ready entry has no rate in ERPNext |
| `nothing_billable` | nothing to bill for the customer in the period |
| `settings_incomplete` | the settings lack something billing needs, or the company has no default currency |
| `already_billed` | a Timesheet is already on another invoice |
| `timesheet_not_submittable` | ERPNext refused to submit a Timesheet |
| `no_fiscal_year` | no fiscal year covers today, the posting date |
| `no_price_list` | neither the customer nor the Selling Settings name an existing selling price list |
| `price_list_currency` | the selling price list is in another currency than the company |
| `invoice_refused` | ERPNext did not accept the invoice draft |
| `draft_differs` | ERPNext would store the lines otherwise than the preview shows them |
| `report_differs` | the activity report is not the preview's, or its hours are not the invoice's |
| `no_report` | the activity report could not be made as a PDF |
| `not_permitted` | the user may not write a Timesheet of the draft in ERPNext (checked document by document) |

### Exclude and include

`ChangeRefusal` in `stempelwerk/billing/draft_plan.py`.

| Code | Meaning |
|---|---|
| `no_reason` | excluding needs a reason |
| `reason_too_long` | the reason has more than 140 characters |
| `not_found` | a Timesheet does not exist |
| `not_from_kimai` | a Timesheet does not come from Kimai |
| `cancelled` | a Timesheet is cancelled |
| `on_invoice` | a Timesheet is on an invoice |
| `unknown_state` | a Timesheet has a billing state the app does not know |
| `unreadable` | a Timesheet cannot be read with certainty |
| `targets_fixed` | a Timesheet is submitted and the mapping has changed since, so it cannot be included again |
| `not_saved` | ERPNext refused to save a Timesheet |
| `not_permitted` | the user may not write a Timesheet in ERPNext, for example through a User Permission on Customer or Company; every such Timesheet is named in `refused` and nothing is changed |

### Billing runs

`stempelwerk/billing/run_rules.py`.

| Code | Meaning |
|---|---|
| `not_finished` | undo: the run has not finished |
| `already_undone` | undo: the run is already undone |
| `invoice_submitted` | undo: one of its invoices is submitted |
| `not_all_visible` | undo: the run made a draft for a customer the user may not read; retry: a customer that failed is one the user may not read; no invoice is named |
| `not_finished_with_errors` | retry: the run did not finish with errors |
| `nothing_failed` | retry: no customer of the run failed |

### Export mark

`stempelwerk/billing/export_rules.py`. A pending Timesheet keeps the code of its last attempt.

| Code | Meaning |
|---|---|
| `settings_disabled` | fetching is switched off, so no request was sent |
| `settings_incomplete` | the settings are incomplete, so no request was sent |
| `entry_gone` | the entry no longer exists in Kimai; final |
| `state_changed` | an invoice listing the entry was submitted or cancelled while Kimai answered; the next round sets the state asked for now |
| `busy` | another round was asking Kimai about the entry at that moment, so no request was sent |
| `locked` | Kimai took the mark, but the Timesheet or an invoice listing the entry was locked when the flag was to be written; the flag is set again without waiting, and the next round confirms the mark or sets the state wanted then. If that write is refused too after another round cleared the flag, the flag can stay cleared while Kimai is wrong: the next submit or cancel of an invoice listing the Timesheet, or a person, corrects it |
| a code of the client | why Kimai did not take the mark, such as `unreachable` or `export_conflict` ([kimai.md](kimai.md#error-answers)) |

### Requests of the page

`Code` in `stempelwerk/api_contract.py`, each for a field such as Month, Customer or Reason.

| Code | Meaning |
|---|---|
| `missing` | the field is missing |
| `not_text` | the field must be text |
| `blank` | the field must not be blank |
| `too_long` | the field is too long; for the last day: the period covers more than a year |
| `not_a_month` | not a month in the form YYYY-MM |
| `not_a_date` | not a date in the form YYYY-MM-DD |
| `both_periods` | a month and a first and last day were both given |
| `reversed` | the period ends before it starts |
| `unknown_choice` | not one of the choices |
| `not_a_list` | not a list of Timesheet names |
| `empty_list` | no entry selected |
| `too_many` | more entries selected than one request takes |
| `duplicate` | the same entry selected twice |
| `not_an_id` | not a whole number above zero |

### Setup problems

`SetupProblem` in `stempelwerk/api_contract.py`: what the page shows when billing is not set up.

| Code | Meaning |
|---|---|
| `disabled` | fetching is switched off |
| `address_missing` | no Kimai address |
| `token_missing` | no API token |
| `start_date_missing` | no start date |
| `company_missing` | no company |
| `default_item_missing` | no default invoice item |
| `price_list_missing` | no selling price list |
| `price_list_currency` | the selling price list is in another currency than the company |
| `fiscal_year_missing` | no fiscal year covers today |
