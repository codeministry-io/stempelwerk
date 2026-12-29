# Security policy

## Supported versions

Security fixes go to the branch `main` and come with the next release; there is no older version that is maintained.

## Reporting a vulnerability

Do **not** report a vulnerability in a public issue, discussion or pull request. Report it privately through
GitHub's private vulnerability reporting: open the tab *Security* of
[the repository](https://github.com/codeministry-io/stempelwerk) and choose *Report a vulnerability*. Only you and the
maintainers of the repository see the report, and a fix and its publication are agreed there.

## What a report should contain

- the affected version or commit of `main`, and the versions of Frappe, ERPNext and Kimai you used;
- the steps to reproduce, ideally against a test site and the invented data of the tests;
- the impact you see: what an attacker can read, change or cause;
- a proposed fix, if you have one.

Do not send real API tokens, passwords, host names, customer or employee names, time entries or invoices. Replace
them with invented values and addresses under `example.com`.

## In scope

- **The Kimai API token.** It is stored encrypted in the `Kimai Connection` of a company and read through Frappe's
  password store. It must leave `stempelwerk/kimai/client.py` only in the Authorization header of a request to the
  configured Kimai address, never appear in a log, a message, an answer of the server or a `repr`, and never be sent
  on after a redirect. A way to read it in clear text, or to send it to another address, is a vulnerability.
- **The permissions of the whitelisted methods** in `stempelwerk/api.py`. Each accepts one HTTP verb, refuses every
  user without one of the roles Accounts Manager, Accounts User, Projects Manager and Projects User, and then
  demands the right on the DocType the call works on. The methods of the master data sync and of the project fields ask
  for the System Manager instead of these roles. The overview and the list of entries read only Timesheets the
  session user may read. A call that reads or changes data without these, as a guest or with the wrong verb, or an
  answer that counts or shows a Timesheet the user may not read, is a vulnerability.
- **What the app writes into ERPNext:** the custom fields it adds to Timesheet and Project, the Timesheets it keeps
  for Kimai entries, and its own DocTypes. The app never creates, changes or submits an invoice. Storing an entry
  twice, with the wrong customer, project or person, or as mapped although a part could not be mapped with certainty,
  or leaving data behind after `bench uninstall-app`, is in scope.
- **What the app writes into Kimai:** the export mark of an entry, set after its Timesheet is stored and taken back
  when that Timesheet is deleted; and, for the kinds of the master data sync that are switched on, the customers,
  projects and activities of the records released for the connection. A mark set for an entry that has no stored
  Timesheet, a change of an entry while "Mark entries as exported after import" is unticked, a record sent that nobody
  released, a project field sent whose group is off, a deleted record or any other change in Kimai is in scope.
- **The pins of dependencies and workflows:** the exact versions in `requirements-dev.txt`, the hook revisions in
  `.pre-commit-config.yaml`, and the actions, tools, Frappe and ERPNext tags and rule commits in
  `.github/workflows/`.

## Out of scope

- Vulnerabilities in Kimai, Frappe or ERPNext themselves; report them to the project concerned.
- The security of the server, the database and the network the site runs on, and the roles an administrator grants
  on a site.
- Findings that need a malicious administrator of the site or of the Kimai instance, who can already read and change
  everything.
