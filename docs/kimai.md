# What Stempelwerk assumes about Kimai

Stempelwerk talks to Kimai through its REST API and nothing else. This page lists every assumption the app makes
about that API, where the app relies on it and where in Kimai's source it comes from.

> **None of these assumptions has been confirmed against a running Kimai.** Each one was read in the source of Kimai
> at tag [2.77.0](https://github.com/kimai/kimai/tree/2.77.0) and is rebuilt in the in-memory Kimai the tests use,
> `stempelwerk/tests/fake_kimai.py`. The app has never talked to a real Kimai. A first run against a test instance of
> Kimai 2.77.0 with invented data has to confirm at least:
>
> 1. that `GET /api/version` and `GET /api/timesheets` accept the token as `Authorization: Bearer <token>`, and what
>    a wrong token, a missing `api_access` and a missing `view_other_timesheet` each answer;
> 2. the paging headers on every page, and that the page after the last one answers 404;
> 3. that `begin` is read in the time zone of the API user and `modified_after` in UTC, with an API user whose zone
>    is not UTC;
> 4. the shape of an entry with `full=true`, field by field, including `duration` of an entry that Kimai rounded;
> 5. that `PATCH /api/timesheets/{id}/export` toggles, and the 403 for taking back a mark without
>    `edit_exported_timesheet`;
> 6. the 404 body for a deleted entry;
> 7. that `GET /api/users/me` and `GET /api/users` answer with an integer `id` per user, that `full=false` gives the
>    `user` of an entry as its id, and that a token without `view_other_timesheet` gets its own entries for
>    `user=<a colleague's id>` while one with it gets only the colleague's (the basis of "Check Connection");
> 8. the 403 of each call for its permission: the list without `view_own_timesheet` and `view_other_timesheet`, one
>    entry of another user without `view_other_timesheet`, and the list for a colleague the token may not access.
> 9. for the master data sync: that `POST` and `PATCH` on `/api/customers`, `/api/projects` and `/api/activities`
>    accept a JSON body with `name`, `visible` and, for a project, `customer`, and answer the record with 200; what
>    a new customer looks like with only a name sent; that a `PATCH` naming `visible` alone, or the name alone,
>    leaves the rest of the record as it is; the 400 of a name of one character, of a project without a customer
>    and of a project created for or moved to a hidden customer, with the shape of its body; the 404 of a `PATCH`
>    for an id Kimai does not have; that `visible=3` with `ignoreDates=1` lists every project and `globals=1` the
>    global activities alone, each as one answer without paging headers; and the 403 of each call for its
>    permission ([below](#what-the-master-data-sync-needs)).

The column "Status" says "read in the source" for every row today. A row moves to "confirmed against a running
Kimai" only with a test run that shows it.

Line numbers are those of the tag 2.77.0. The column "Line checked" says whether the cited line was compared with the
source at that tag: "yes" means the cited line says what the row claims, "no" means the citation was taken over from
a code comment without a check. The comments in the code and in the fake still give the lines of the tag 2.74.0,
which this page cited before; where the two differ, this page is right for 2.77.0.

## Version

The assumptions on this page are backed by the source of Kimai **2.77.0**. The client was written against 2.74.0
(`stempelwerk/kimai/client.py`, first line of the module), and the fake Kimai of the tests reports that version. The
app does not check the version Kimai reports; "Check Connection" only shows it.

### What changed from 2.74.0 to 2.77.0

Every file this page cites was compared between the two tags. No call the app makes is answered differently to a
client that logs in with an API token; what moved is mostly line numbers. The changes nearest to the app:

| Change in Kimai | Source in Kimai 2.77.0 | What it means for the app |
|---|---|---|
| A `POST`, `PATCH`, `PUT` or `DELETE` that is authenticated by a browser session needs a same-origin proof, or is answered with 403. | [src/API/Authentication/SessionCsrfProtectionSubscriber.php:44-84](https://github.com/kimai/kimai/blob/2.77.0/src/API/Authentication/SessionCsrfProtectionSubscriber.php#L44-L84), the way out for the firewall `api` in [:62-64](https://github.com/kimai/kimai/blob/2.77.0/src/API/Authentication/SessionCsrfProtectionSubscriber.php#L62-L64) | Nothing: a request with `Authorization: Bearer` always runs in the firewall `api` ([src/API/Authentication/ApiRequestMatcher.php:34-38](https://github.com/kimai/kimai/blob/2.77.0/src/API/Authentication/ApiRequestMatcher.php#L34-L38)), which the check leaves out. |
| `GET /api/users` and the `DELETE` calls also ask for `IS_AUTHENTICATED_FULLY`, which a remembered browser session lacks. | [src/API/UserController.php:83-84](https://github.com/kimai/kimai/blob/2.77.0/src/API/UserController.php#L83-L84), [src/API/CustomerController.php:196-197](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L196-L197) | Nothing: Kimai states that an API token is always fully authenticated ([src/Voter/ApiVoter.php:61-63](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/ApiVoter.php#L61-L63)). |
| The break of a time entry must not be negative. | [src/Entity/Timesheet.php:138](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Timesheet.php#L138) | Nothing new: `records.py` refuses a negative break anyway, and one stored earlier may still arrive. The export toggle does not validate the entry ([src/Timesheet/TimesheetService.php:164-178](https://github.com/kimai/kimai/blob/2.77.0/src/Timesheet/TimesheetService.php#L164-L178)). |
| A meta field whose name starts with `_` cannot be written through the API. | [src/API/TimesheetController.php:585-587](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L585-L587) | Nothing: the app writes no meta field. |

The libraries behind three assumptions moved as well: Symfony from 6.4.51 to 6.4.53, Pagerfanta from 4.11.0 to 4.12.0
and the JMS serializer from 3.32.9 to 3.33.0 (`composer.lock` of each tag). The classes the assumptions rest on,
`AccessTokenAuthenticator` and `Pagerfanta`, are the same in both versions, and `DateHandler` of the serializer
changed only how it declares its properties.

## Authentication

| Assumption | Relied on in | Source in Kimai 2.77.0 | Line checked | Status |
|---|---|---|---|---|
| An API call is authenticated with the user's API token in the header `Authorization: Bearer <token>`. | `stempelwerk/kimai/client.py` (`_exchange`) | [config/packages/security.yaml:20-31](https://github.com/kimai/kimai/blob/2.77.0/config/packages/security.yaml#L20-L31), firewall `api` with `access_token` | yes; the firewall lists a further `custom_authenticators` entry (`TokenAuthenticator`), which the app does not use | read in the source |
| Every controller the app calls requires the attribute `API`. | `stempelwerk/kimai/client.py` | [src/API/TimesheetController.php:49](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L49), [src/API/StatusController.php:23](https://github.com/kimai/kimai/blob/2.77.0/src/API/StatusController.php#L23) | yes | read in the source |
| A token login passes `API` only when the user's role holds `api_access`; otherwise Kimai answers 403. | `stempelwerk/kimai/client.py` (`_STATUS_CODES`), `stempelwerk/kimai/messages.py` | [src/Voter/ApiVoter.php:76-77](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/ApiVoter.php#L76-L77) (`voteOnAttribute`) | yes | read in the source |
| A request without credentials gets 401 with the body `{"message": "Unauthorized", "code": 401}`. | `stempelwerk/tests/fake_kimai.py` | [tests/API/APIControllerBaseTestCase.php:160-173](https://github.com/kimai/kimai/blob/2.77.0/tests/API/APIControllerBaseTestCase.php#L160-L173) (`assertRequestIsSecured`) | yes | read in the source |
| A token Kimai does not know gets 401 with an empty body and the reason in `WWW-Authenticate`. | `stempelwerk/tests/fake_kimai.py` | Symfony security-http 6.4.53, the version in Kimai's `composer.lock`: [Authenticator/AccessTokenAuthenticator.php:91-95](https://github.com/symfony/security-http/blob/v6.4.53/Authenticator/AccessTokenAuthenticator.php#L91-L95) | yes | read in the source |
| Kimai creates every API token itself, as the first 25 characters of `bin2hex(random_bytes(100))`: 25 lowercase hexadecimal digits. The user chooses only the token's name and expiry, never the token; the column takes 2 to 100 characters. The form of a Kimai Connection therefore refuses a typed token with a character outside letters, digits and `-._~+/=` (`token_invalid`), on a save only: a token stored earlier is never refused when a connection is read. | `stempelwerk/settings_rules.py` (`TOKEN_CHARACTERS`, `Problem.TOKEN_INVALID`) | [src/Controller/ProfileController.php:190](https://github.com/kimai/kimai/blob/2.77.0/src/Controller/ProfileController.php#L190), [src/Form/AccessTokenForm.php:25-28](https://github.com/kimai/kimai/blob/2.77.0/src/Form/AccessTokenForm.php#L25-L28), [src/Entity/AccessToken.php:33-36](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/AccessToken.php#L33-L36) | yes | read in the source |
| The legacy API password, which a user chooses freely (8 to 60 characters), is deprecated since 2.55 and is no Bearer token; the app never sends it. | `stempelwerk/kimai/client.py` | [src/Entity/User.php:140-151](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/User.php#L140-L151) | yes | read in the source |

The app never sends the token anywhere but in that header: the transport refuses plain `http://` except to
`localhost` and `127.0.0.1` and follows no redirect, so the token is never resent to another address
(`stempelwerk/kimai/client.py`, `UrllibTransport` and `NoRedirectHandler`). These are the app's own decisions, not
assumptions about Kimai.

## The version call

| Assumption | Relied on in | Source in Kimai 2.77.0 | Line checked | Status |
|---|---|---|---|---|
| `GET /api/version` answers an object with the string `version`, the whole number `versionId` and the string `copyright`. Any other shape is classified as `not_kimai`. | `stempelwerk/kimai/client.py` (`KimaiClient.version`), used by "Check Connection" | [src/API/StatusController.php:47-51](https://github.com/kimai/kimai/blob/2.77.0/src/API/StatusController.php#L47-L51), [src/API/Model/Version.php:18-47](https://github.com/kimai/kimai/blob/2.77.0/src/API/Model/Version.php#L18-L47) | yes | read in the source |
| The call needs a valid token with `api_access`, so it proves both. | `stempelwerk/stempelwerk/doctype/kimai_connection/kimai_connection.py` (`check_connection`) | [src/API/StatusController.php:23](https://github.com/kimai/kimai/blob/2.77.0/src/API/StatusController.php#L23) | yes | read in the source |

## The timesheet query

The fetch asks `GET /api/timesheets` for the complete open set (`stempelwerk/kimai/fetch_rules.py`, `query`), and a
second time with `active=1`, `full=false` and `size=1` only to count running entries from the header
`X-Total-Count` (`running_query`). The count is one request (`KimaiClient.timesheet_count`): it reads the header of
the first page and never pages, so the page limit of a read (`MAX_PAGES`) does not apply and any number of running
timers is counted. The parameters are built in `TimesheetQuery.parameters` (`stempelwerk/kimai/client.py`).

A stored Timesheet counts as changed by what Kimai sent last time, not by what Frappe stored: Frappe sanitises a text
with markup when it saves the Timesheet (`frappe/model/document.py:3355-3391`, `_sanitize_content`, at v16.61.0), so
"&" comes back as "&amp;". The Kimai references on the Timesheet therefore carry, from version 2 on, the SHA-256 of
the description exactly as Kimai sent it (`description_sha256`, `stempelwerk/timesheet_fields.py`), and the fetch
compares that digest (`fetch_rules.changed`). References without a version (version 1) compare the stored text once;
the next save or unchanged fetch stores the digest. A description a person edits by hand on a draft Timesheet is
therefore no longer taken for a difference from Kimai, since the fetch compares what Kimai sent last time with what it
sends now; and a stale Timesheet a person cancels is not fetched again, the fetch reports its entry as cancelled.

| Parameter the app sends | Why | Source in Kimai 2.77.0 | Line checked | Status |
|---|---|---|---|---|
| `user=all` | Entries of every user, not only the API user's. Needs `view_other_timesheet`; without it Kimai ignores the parameter and silently returns the API user's own entries. | [src/API/TimesheetController.php:114](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L114) (requirement `\d+\|all`), [:141-166](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L141-L166) | yes | read in the source |
| `active=0` | Stopped entries only: a running entry has no end and no final duration. `0` means stopped, `1` running. | [:130](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L130), [:234-242](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L234-L242), repository [:691-695](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/TimesheetRepository.php#L691-L695) | yes | read in the source |
| `exported=0` | Entries not yet marked as exported: the app sets that mark once an entry is imported, so the open set is what is not in ERPNext yet. | [:129](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L129), [:254-262](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L254-L262), repository [:702-706](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/TimesheetRepository.php#L702-L706) | yes | read in the source |
| `billable=1` | Only entries Kimai flags as billable. | [:131](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L131), [:244-252](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L244-L252), repository [:708-712](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/TimesheetRepository.php#L708-L712) | yes | read in the source |
| `full=true` | User, project with its customer, and activity as objects instead of ids, which `records.py` reads. | [:132](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L132), [:278-281](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L278-L281) | yes | read in the source |
| `begin=<start date>T00:00:00` | Nothing that began before the start date of the connection. `begin` bounds the start of an entry (`t.begin >= :begin`). | [:127](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L127), repository [:686-689](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/TimesheetRepository.php#L686-L689) | yes | read in the source |
| `orderBy=id`, `order=ASC` | Kimai hands out ids in ascending order, so an entry created while paging lands behind every entry already read. Kimai adds `t.id` as a tie-breaker in the same direction. | [:125-126](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L125-L126) (requirement `id\|begin\|end\|rate`), repository [:626-649](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/TimesheetRepository.php#L626-L649) | yes; `BaseQuery::setOrderBy` takes any name, so `id` works although `TimesheetQuery.php` does not list it ([src/Repository/Query/BaseQuery.php:159-168](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/Query/BaseQuery.php#L159-L168)) | read in the source |
| `size=500` | The largest page Kimai serves; a larger size is cut to 500 without notice, which the client would read as a contradicting header, so it never asks for more. | [src/API/BaseApiController.php:23](https://github.com/kimai/kimai/blob/2.77.0/src/API/BaseApiController.php#L23) (`MAX_PAGE_SIZE`), [:83-95](https://github.com/kimai/kimai/blob/2.77.0/src/API/BaseApiController.php#L83-L95) | yes | read in the source |
| `page=<n>` | Pages from 1 up to the last one the headers name. | [TimesheetController.php:122](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L122) | yes | read in the source |

Every parameter has a strict requirement; a value outside it is answered with 400 and without paging headers
([tests/API/APIControllerBaseTestCase.php:139-145](https://github.com/kimai/kimai/blob/2.77.0/tests/API/APIControllerBaseTestCase.php#L139-L145),
`assertInvalidPaginationIsRejected`; line checked: yes). The client only builds values inside the requirements.

`end` and `modified_after` are supported by the client (`TimesheetQuery`) but not sent by the fetch today.

### The filter by customer

`GET /api/timesheets` can be narrowed to customers. The client does not send this filter. Where one Kimai holds the
customers of several companies, the fetch reads the entries of all of them and divides them by the customer each entry
names under `project.customer` (`split` in `stempelwerk/kimai/fetch_rules.py`); it reads the running entries whole there
for the same reason, instead of only their count. What Kimai does with the filter is written down here because it is
why: an id Kimai does not know would silently lift it.

| What Kimai does | Source in Kimai 2.77.0 | Line checked | Status |
|---|---|---|---|
| `customers[]=1&customers[]=2` lists the entries of all the customers named; `customer=<id>` names one more. Each value is digits only. | [src/API/TimesheetController.php:116-117](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L116-L117), [:168-180](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L168-L180) | yes | read in the source |
| An entry belongs to the customer its project has at the moment of the read; the entry itself names none. | [src/Repository/TimesheetRepository.php:729-733](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/TimesheetRepository.php#L729-L733) | yes | read in the source |
| **An id Kimai does not know is dropped without an error. When no known id is left, there is no filter at all, and the entries of every customer come back.** | [src/Repository/CustomerRepository.php:43-63](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/CustomerRepository.php#L43-L63) (`findByIds`), [src/API/TimesheetController.php:175-180](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L175-L180), [src/Repository/TimesheetRepository.php:729-733](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/TimesheetRepository.php#L729-L733) | yes | read in the source; concluded from the three places together |
| A customer of a team the token's user is not in is answered with 403 for the whole list, unless the user may see all data. | [src/API/TimesheetController.php:176-178](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L176-L178), [src/Voter/CustomerVoter.php:69-73](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/CustomerVoter.php#L69-L73), [src/Security/RolePermissionManager.php:121-138](https://github.com/kimai/kimai/blob/2.77.0/src/Security/RolePermissionManager.php#L121-L138) | yes | read in the source |

So the filter alone does not keep the entries of one company apart from those of another: whoever sends it still has to
check the customer of every entry that comes back.

## Paging and the total headers

| Assumption | Relied on in | Source in Kimai 2.77.0 | Line checked | Status |
|---|---|---|---|---|
| Every page carries `X-Page`, `X-Total-Count`, `X-Total-Pages` and `X-Per-Page`. A missing or malformed header fails the fetch as `paging_inconsistent`. | `stempelwerk/kimai/client.py` (`_PAGING_HEADERS`, `_page`) | [src/API/ViewHandler.php:56-64](https://github.com/kimai/kimai/blob/2.77.0/src/API/ViewHandler.php#L56-L64) | yes | read in the source |
| `X-Total-Pages` is at least 1, also for an empty result (Pagerfanta). The client checks it against `X-Total-Count` and the page size, and the number of entries against the headers. | `stempelwerk/kimai/client.py` (`_page`) | Pagerfanta 4.12.0, the version in Kimai's `composer.lock`: [lib/Core/Pagerfanta.php:300-329](https://github.com/BabDev/Pagerfanta/blob/v4.12.0/lib/Core/Pagerfanta.php#L300-L329) | yes | read in the source |
| An API call does not normalise a page out of range, and Kimai answers it with 404. The client asks for a later page only when the headers of the page before promise it, so a 404 for it means the set shrank while paging: it raises `paging_inconsistent`, the read is not clean and nothing is removed. The legitimate end is the last page the headers name; page 1 always exists (Pagerfanta reports at least one page). | `stempelwerk/kimai/client.py` (`timesheet_pages`) | [src/Utils/Pagination.php:32-34](https://github.com/kimai/kimai/blob/2.77.0/src/Utils/Pagination.php#L32-L34), [TimesheetController.php:122](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L122) ("renders a 404 if not found"), [src/EventSubscriber/PagerfantaExceptionSubscriber.php:37-39](https://github.com/kimai/kimai/blob/2.77.0/src/EventSubscriber/PagerfantaExceptionSubscriber.php#L37-L39) (turns Pagerfanta's out-of-range exception into the 404) | yes | read in the source |
| The default page size is 50, used for a size below 1. | `stempelwerk/tests/fake_kimai.py` | [BaseApiController.php:87-89](https://github.com/kimai/kimai/blob/2.77.0/src/API/BaseApiController.php#L87-L89), [TimesheetController.php:123](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L123) | yes | read in the source |

What the app decides on top, without an assumption about Kimai: a total that shrinks between two pages fails the
fetch (`paging_inconsistent`), because an entry dropping out of an earlier page pulls a later one onto a page
already read; a total that grows is accepted, and an entry seen twice is kept once by its id. More than 200 pages
fail the fetch as `too_many_pages` (`MAX_PAGES`).

## Time zones

| Assumption | Relied on in | Source in Kimai 2.77.0 | Line checked | Status |
|---|---|---|---|---|
| `begin` and `end` are read as wall-clock times in the time zone of the API user (Kimai's DateTimeFactory of that user). The client therefore takes only a naive time for them and refuses an aware one. | `stempelwerk/kimai/client.py` (`TimesheetQuery`), `stempelwerk/kimai/fetch_rules.py` (`query`: midnight of the start date) | [TimesheetController.php:222-232](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L222-L232) | yes | read in the source |
| Both `begin` and `end` bound the **start** of an entry, and `end` is inclusive (`t.begin <= :end`). | `stempelwerk/kimai/client.py` | repository [:697-700](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/TimesheetRepository.php#L697-L700) | yes | read in the source |
| `modified_after` is read as UTC and matches entries changed at or after it (`t.modifiedAt >= :modified_at`). The client takes only an aware time and sends it in UTC. | `stempelwerk/kimai/client.py` | [TimesheetController.php:269-272](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L269-L272), repository [:714-717](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/TimesheetRepository.php#L714-L717) | yes | read in the source |
| The query format is `Y-m-d\TH:i:s`: whole seconds, no offset. The client refuses fractions of a second. | `stempelwerk/kimai/client.py` (`KIMAI_DATETIME`) | [BaseApiController.php:26](https://github.com/kimai/kimai/blob/2.77.0/src/API/BaseApiController.php#L26) (`DATE_FORMAT_PHP`), [TimesheetController.php:127-128, 134](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L127-L134) | yes | read in the source |
| Kimai writes every date-time of an answer as `Y-m-d\TH:i:sO`, whole seconds with an offset such as `+0100`. `records.py` refuses anything else; it also accepts the colon form and `Z`. | `stempelwerk/kimai/records.py` (`_DATETIME`, `_moment`) | [config/packages/jms_serializer.yaml:4](https://github.com/kimai/kimai/blob/2.77.0/config/packages/jms_serializer.yaml#L4) | yes | read in the source |

The begin of an entry becomes the start of its Timesheet row as the wall-clock time of the site's time zone
(`stempelwerk/kimai/fetch_rules.py`, `local_naive`).

## The duration

| Assumption | Relied on in | Source in Kimai 2.77.0 | Line checked | Status |
|---|---|---|---|---|
| `duration` and `break` are whole seconds; `break` may be null and then counts as no break. | `stempelwerk/kimai/records.py` (`_seconds`, `_entry`) | [src/Entity/Timesheet.php:131-134](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Timesheet.php#L131-L134) (integer column), [:135-142](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Timesheet.php#L135-L142) (the break, "in seconds, can be null"), [:366-369](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Timesheet.php#L366-L369) (`getBreak`: null counts as 0) | yes | read in the source |
| Kimai may have rounded the duration it reports. The app therefore computes the duration itself as end less begin less break, in seconds of real time, as `Timesheet::getCalculatedDuration` does, and keeps Kimai's value beside it as `reported_duration`. | `stempelwerk/kimai/records.py` (`KimaiEntry.duration`, `duration_mismatch`) | [src/Entity/Timesheet.php:357-364](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Timesheet.php#L357-L364) (`getCalculatedDuration`) | yes | read in the source |
| A running entry keeps the stored default duration of 0. | `stempelwerk/tests/fake_kimai.py` | [src/Entity/Timesheet.php:134](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Timesheet.php#L134) | yes | read in the source |

## "Exported" and "billable"

| Assumption | Relied on in | Source in Kimai 2.77.0 | Line checked | Status |
|---|---|---|---|---|
| `exported` is a boolean on the entry. An exported entry is locked: editing it, the export mark included, needs `edit_exported_timesheet`. The app reads "not exported" as "not imported yet", and sets the mark itself after the import. | `stempelwerk/kimai/records.py`, `stempelwerk/kimai/fetch_rules.py`, `stempelwerk/kimai/client.py` | [TimesheetController.php:552-559](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L552-L559) | yes | read in the source |
| `billable` is a boolean on the entry, filterable with `billable=1`. | as above | [TimesheetController.php:131](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L131), repository [:708-712](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/TimesheetRepository.php#L708-L712) | yes | read in the source |

## The export toggle

| Assumption | Relied on in | Source in Kimai 2.77.0 | Line checked | Status |
|---|---|---|---|---|
| Kimai has no call that **sets** the export mark. `PATCH /api/timesheets/{id}/export` **toggles** it and answers the entry. | `stempelwerk/kimai/client.py` (`set_exported`) | [TimesheetController.php:551-566](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L551-L566) (`exportAction`) | yes | read in the source |
| `GET /api/timesheets/{id}` answers the entry with its boolean `exported`, with ids instead of objects. | `stempelwerk/kimai/client.py` (`is_exported`) | [TimesheetController.php:289-296](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L289-L296), [:53](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L53) (`GROUPS_ENTITY` with `Not_Expanded`) | yes | read in the source |
| The single entry carries the same fields as an entry of the list, group `Default`: `id`, `begin`, `end`, `duration`, `break`, `description`, `exported`, `billable`; `user`, `project` and `activity` are their ids (group `Not_Expanded`). The customer is not in it; it belongs to the project. | `stempelwerk/kimai/records.py` (`parse_entry_values`), `stempelwerk/kimai/export_rules.py` (`same_entry`) | [Timesheet.php:46-48](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Timesheet.php#L46-L48) (the ids), [:89-90](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Timesheet.php#L89-L90), [:106](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Timesheet.php#L106), [:117](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Timesheet.php#L117), [:133-142](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Timesheet.php#L133-L142), [:166-167](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Timesheet.php#L166-L167), [:216-224](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Timesheet.php#L216-L224) | yes | read in the source |
| The toggle takes no body and no condition: Kimai cannot be asked to mark an entry only if it is unchanged. | `stempelwerk/kimai/client.py` (`set_exported`, `confirm`) | [TimesheetController.php:551-566](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L551-L566) (`exportAction`) | yes | read in the source |

How the app avoids toggling the wrong way (`set_exported`): it reads the entry first and sends the toggle only when
the mark differs from the wanted state. It then checks that Kimai's answer shows the wanted state. If it does not,
someone toggled in between and Kimai's toggle undid theirs; the client raises `export_conflict` instead of toggling
again, since a second blind toggle could flip it back once more.

How the app avoids locking an entry it does not hold: the mark locks an entry in Kimai and takes it out of the open
set, so no later fetch reads it again. Between the read of the open set and the mark of an entry, or between a run
that left a mark pending and the run that catches it up, a person may edit the entry in Kimai. So the read that
precedes the toggle is held against the Timesheet (`same_entry` in `stempelwerk/kimai/export_rules.py`): the begin,
the duration computed from begin, end and break and the one Kimai reports, the ids of user, project and activity,
the description by its digest, and that the entry is finished and billable. The toggle is sent only when all of
them are what the Timesheet was stored from. Otherwise the entry stays unmarked and the pending flag of its
Timesheet is cleared, with the time of an earlier mark: the entry is in the open set, where the next read brings a
draft up to date and marks it then, sets the Stale Reason "Changed" on a submitted Timesheet, and removes a draft
whose entry left the open set with the edit. An answer that cannot be read, and a Timesheet that is not the one
row the app wrote, confirm nothing and are treated the same way. An entry that already carries the mark needs no
toggle and is settled as before. What remains is the moment between this read and the toggle, which Kimai offers
no way to close (`stempelwerk/tests/test_export_changed.py`).

The app asks for one of two states. A fetch asks for "exported" for every entry whose Timesheet it stored
(`stempelwerk/kimai/export.py`, `settle`). Deleting such a Timesheet asks for "not exported" before the Timesheet
goes (`release_for_delete`, called by the `on_trash` hook in `stempelwerk/timesheet_events.py`): the same read and
the same toggle, which Kimai allows on an exported entry only with `edit_exported_timesheet`
([TimesheetController.php:557](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L557)).
The entry is then back in the open set (`exported=0`), and the next fetch imports it again. When the mark cannot be
taken back, because Kimai does not answer, refuses with 403 or answers the wrong state, the delete is refused with
the reason and the Timesheet stays: an entry that stayed marked without a Timesheet would never be fetched again. An
entry that no longer exists in Kimai (404 with Kimai's error body, see "Deleted entries") has no mark left, so its
Timesheet is deleted. Kimai is asked whenever the Timesheet carries the time of the mark or a mark that is still
pending, as Kimai may hold a pending mark; a Timesheet with neither, and one without a Kimai id, is deleted without
a request.

## Fields of an entry

`records.py` reads these fields of an entry of `GET /api/timesheets?full=true` and ignores every other one, because
Kimai documents that the attribute set of its API is not stable (module docstring of `stempelwerk/kimai/records.py`).
The shape follows the serialised fields of [src/Entity/Timesheet.php](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Timesheet.php)
and of `User.php`, `Customer.php`, `Project.php` and `Activity.php` in `src/Entity/`; empty values arrive as `null`
rather than missing because of
[config/packages/fos_rest.yaml:9](https://github.com/kimai/kimai/blob/2.77.0/config/packages/fos_rest.yaml#L9)
(`serialize_null`; line checked: yes). The entity lines the fake cites (`Timesheet.php:45-255` at 2.74.0) were not checked.

| Field | Read as | Refused when |
|---|---|---|
| `id` | positive whole number | missing, not a whole number, below 1, or twice in one page (every copy is refused) |
| `user.id`, `user.username`, `user.alias` | id, text, text or null | `user` is no object, or a field has the wrong type |
| `project.id`, `project.name`, `project.number` | id, text, text or null | `project` is no object (an id arrives without `full=true`) |
| `project.customer.id`, `.name`, `.number` | id, text, text or null | `customer` is no object |
| `activity.id`, `activity.name`, `activity.number` | id, text, text or null | `activity` is no object |
| `activity.project` | null for a global activity, else an object with `id` | its id differs from the entry's project |
| `begin`, `end` | date-time with offset; `end` may be null while running | another format, or `end` before `begin` |
| `break`, `duration` | whole seconds or null | negative, a fraction, or a break longer than end less begin |
| `description` | text or null | another type |
| `exported`, `billable` | boolean | not a boolean |
| `tags` | array of texts | not an array, or an element that is no text |

Kimai's rates are not read; ERPNext prices the hours when it bills a Timesheet. An entry that is refused is never completed by a
guess: it is counted and named in the fetch log with its id and the path of the field, never with the value
(`stempelwerk/kimai/fetch_rules.py`, `unreadable`).

## Deleted entries

| Assumption | Relied on in | Source in Kimai 2.77.0 | Line checked | Status |
|---|---|---|---|---|
| A missing entity is answered with 404 and exactly `{"code": 404, "message": "Not Found"}`. The client reads such a 404 on one entry as `entry_gone`; a 404 without that body is the wrong address (`not_found`). | `stempelwerk/kimai/client.py` (`_is_kimai_not_found`, `_entry_flag`) | [tests/API/APIControllerBaseTestCase.php:217-224](https://github.com/kimai/kimai/blob/2.77.0/tests/API/APIControllerBaseTestCase.php#L217-L224) (`assertEntityNotFound`) | yes | read in the source |
| An entry deleted in Kimai simply no longer appears in the list. After a complete read, the draft Timesheet of an entry that left the open set is deleted. | `stempelwerk/kimai/fetch_rules.py` (`vanished`) | follows from the filters above | not applicable | read in the source |

An entry that is gone when its export mark should be set is final: nothing is left to mark, so the Timesheet is no
longer pending, and the case is reported (`stempelwerk/kimai/export_rules.py`).

The reverse does not hold: an entry missing from the list is not always gone. An entry the app marked as exported
after its import leaves the open set by the app's own doing. So the fetch expects an entry in the open set only
while its Timesheet carries neither the time of the mark ("Exported to Kimai") nor a mark that is still pending
("Kimai Export Pending"): Kimai may have taken a pending mark while the site could not write that down. Only such an
unmarked entry that is missing after a complete read counts as gone; its draft is deleted, and a submitted Timesheet
gets the stale reason "Gone from Kimai" (`marked` in `stempelwerk/kimai/fetch_rules.py`, `remove_vanished` in
`stempelwerk/kimai/fetch.py`). The fetch decides this from the Timesheet alone.

## Permissions of the token's user

| Permission | Needed for | Source in Kimai 2.77.0 | Line checked | Status |
|---|---|---|---|---|
| `api_access` | any call with a token | [src/Voter/ApiVoter.php:76-77](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/ApiVoter.php#L76-L77) | yes | read in the source |
| `view_own_timesheet` or `view_other_timesheet` | opening the list at all | [TimesheetController.php:111](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L111) | yes | read in the source |
| `view_other_timesheet` | entries of every user with `user=all`; without it only the API user's own entries come back, without an error | [TimesheetController.php:141-166](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L141-L166) | yes | read in the source |
| `view_own_timesheet`, `view_other_timesheet` | reading one entry before toggling (voter attribute `view`) | [src/Voter/TimesheetVoter.php:142-163](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/TimesheetVoter.php#L142-L163) | yes | read in the source |
| `edit_export_own_timesheet`, `edit_export_other_timesheet` | setting the export mark (voter attribute `edit_export`) | [TimesheetVoter.php:146](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/TimesheetVoter.php#L146), [:155-163](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/TimesheetVoter.php#L155-L163), [TimesheetController.php:551](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L551) | yes | read in the source |
| `edit_exported_timesheet` | taking the export mark back, since an exported entry is locked | [TimesheetController.php:557](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L557) | yes | read in the source |

What follows for the role of the API token's user, by what the app is set to do:

| The app does | Switch in the Kimai Connection | Permissions it needs |
|---|---|---|
| fetch the open entries of every user | always | `api_access`, `view_own_timesheet`, `view_other_timesheet` |
| mark an entry as exported after its import | "Mark entries as exported after import", ticked as shipped | the above, and `edit_export_own_timesheet` and `edit_export_other_timesheet`: the toggle is guarded by the voter attribute `edit_export`, which the voter turns into the permission of the entry's owner ([TimesheetVoter.php:155-163](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/TimesheetVoter.php#L155-L163)) |
| take the mark back when a Timesheet is deleted | "Release the mark when a Timesheet is deleted", ticked as shipped | the above, and `edit_exported_timesheet`: the controller refuses the toggle on an exported entry without it ([TimesheetController.php:557-559](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L557-L559)) |

With "Mark entries as exported after import" unticked the app sends no request that changes an entry, so a token
that may only read is enough: the first row. A token without the permission of the second row leaves every mark
pending: the Timesheets are stored all the same, and each fetch reports the marks it could not set. It does not
ask Kimai about every entry for that. A 401 is the same for every entry and ends the round at once. A 403 is not:
the voter decides per entry, by its owner, so a token that holds only `edit_export_own_timesheet` is refused the
entries of others and may mark its own. One 403 therefore ends nothing; three in a row, with no mark taken in
between, end the round, and the next catch-up starts behind the entry that one stopped at, so the entries behind
a run of refused ones still get their turn (`REFUSED_CODES`, `PERMISSION_REFUSALS`, `refusals_in_a_row` and
`resume_after` in `stempelwerk/kimai/export_rules.py`). Three is a choice of the app, not a value of Kimai: small
enough that a role without the permission costs six requests per round, large enough that single entries of
others between a token's own do not stop it. A token without
the permission of the third row can import and mark, but every delete of a marked Timesheet is refused with a
sentence that names `edit_exported_timesheet`, until the permission is granted or the release is switched off
(`test_a_token_that_may_not_take_the_mark_back_refuses_the_delete_naming_the_permission` in
`stempelwerk/tests/test_timesheet_delete.py`).

For an entry of another user the voter also checks team access
([TimesheetVoter.php:159](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/TimesheetVoter.php#L159); line
checked: yes). The fake Kimai does not model it: there the API user sees every team. A real API user must be able
to access every team whose entries are imported.

### What "Check Connection" can tell about these permissions

Kimai 2.77.0 has no API route that reports a permission. What it offers, and what the app builds on it
(`KimaiClient.access` in `stempelwerk/kimai/client.py`, the sentences in `stempelwerk/kimai/messages.py`):

| Finding | Used for | Source in Kimai 2.77.0 | Line checked | Status |
|---|---|---|---|---|
| `GET /api/users/me` needs nothing beyond `API` and answers the token user with its `id` and its role names. | `KimaiClient.me`, the id the lists are compared with | [src/API/UserController.php:41](https://github.com/kimai/kimai/blob/2.77.0/src/API/UserController.php#L41), [:149-156](https://github.com/kimai/kimai/blob/2.77.0/src/API/UserController.php#L149-L156), groups [:45](https://github.com/kimai/kimai/blob/2.77.0/src/API/UserController.php#L45), `roles` in group `User_Entity` [src/Entity/User.php:242-247](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/User.php#L242-L247) | yes | read in the source |
| The role names do not tell the permissions: the mapping from role to permission is read from the database and only three permissions are fixed, for `ROLE_SUPER_ADMIN` alone (`view_all_data`, `role_permissions`, `view_user`). No API route exposes the mapping. | why the roles are not used | [src/Security/RolePermissionManager.php:29-33](https://github.com/kimai/kimai/blob/2.77.0/src/Security/RolePermissionManager.php#L29-L33), [:49-71](https://github.com/kimai/kimai/blob/2.77.0/src/Security/RolePermissionManager.php#L49-L71), [src/Voter/RolePermissionVoter.php](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/RolePermissionVoter.php) | yes | read in the source |
| With `view_other_timesheet`, `user=all` lists everyone and `user=<id>` lists only that user, or 403 when the voter denies `access_user` to them; without it both list the token user's own entries, without an error. An id no user has adds nobody, so the list falls back to the token user's own entries too. | "yes" for an entry of another user in the newest 50 of `user=all`; "no" for the token user's own entries in the answer for a colleague's id; "yes" for an empty answer or a 403 there, as the own entries just listed would otherwise have come back | [TimesheetController.php:141-166](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L141-L166) | yes | read in the source |
| A list refused outright lacks both `view_own_timesheet` and `view_other_timesheet`. | "no" | [TimesheetController.php:111](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L111) | yes | read in the source |
| `GET /api/users` needs `view_user`; without it no colleague's id is known. | "cannot be told" when every entry is the token user's own | [UserController.php:84](https://github.com/kimai/kimai/blob/2.77.0/src/API/UserController.php#L84) | yes | read in the source |
| `edit_export_*_timesheet` is checked only by the toggle itself, which changes the entry; the timesheet actions of `GET /api/actions/timesheet/{id}/...` list no export action. | "cannot be told" for the export mark, always | [TimesheetController.php:551-557](https://github.com/kimai/kimai/blob/2.77.0/src/API/TimesheetController.php#L551-L557), [src/API/ActionsController.php:73-82](https://github.com/kimai/kimai/blob/2.77.0/src/API/ActionsController.php#L73-L82), [src/EventSubscriber/Actions/AbstractTimesheetSubscriber.php](https://github.com/kimai/kimai/blob/2.77.0/src/EventSubscriber/Actions/AbstractTimesheetSubscriber.php) | yes | read in the source |

Every request of the check is a GET. A 403 names the permission of the refused call (`Call` and
`PERMISSION_MESSAGES` in `client.py`): `api_access` for the version and `users/me`, `view_own_timesheet` and
`view_other_timesheet` for the list and for one entry, `edit_export_own_timesheet` and `edit_export_other_timesheet`
for setting the export mark, `edit_exported_timesheet` for taking it back, `api_access` for the lists of
customers, projects and activities, `create_customer`, `create_project` and `create_activity` for a create, and
`edit_customer`, `edit_project` and `edit_activity` for a change. The code stays `permission_missing`.

### What the fetch notices about these permissions

"Check Connection" answers "cannot be told" in exactly the risky case: a token whose role may not list users
(`view_user`) and sees only its own entries. The fetch would then read one person's work and report success. So
every run counts the distinct Kimai users of the entries it read (`users`, field Kimai Users of the fetch log), and
when a clean read (no entry refused) of at least `OWN_ONLY_MINIMUM` = 5 entries names exactly one user, it asks
`GET /api/users/me` once (`fetch_rules.sole_user`, `_own_only` in `stempelwerk/kimai/fetch.py`). Below five entries,
one name is ordinary for a quiet week of a small team; with two users the token demonstrably sees others' entries, and
no request is made. When the one user is the token's own, the run adds one detail with the reason "Own entries only"
and the sentence of `messages.own_entries_text`, which names `view_other_timesheet`, and counts its entries under
`own_only` (field Own Entries Only).

It is a warning only, on the source above (TimesheetController.php:141-166): the same answer comes from a team of one
whose only Kimai user is the token's. It changes neither which entries are saved nor the outcome, which stays Success
when nothing else went wrong, and a failed `users/me` leaves the guard silent and the run as it was. A team of one gets
the warning on every run; that is the price of not having a setting for it.

### What the master data sync needs

The master data sync ([sync.md](sync.md)) reads the lists of customers, projects and activities and creates and
changes single records. Each call checks one permission; the rows of the source are in the table of
[the next section](#customers-projects-and-activities). All of it is read in the source and none of it was tried
with a role of a running Kimai.

| The sync does | Switch in the Kimai Connection | Call | Permission of the role of the token's user |
|---|---|---|---|
| read the list of a kind: before a create, to find a record of the same name; for the plan of the reconciliation; to confirm that a record answered with 404 is gone | a kind that is switched on | `GET /api/customers`, `/api/projects`, `/api/activities` | `api_access`, and no other |
| see every record in those lists | the same | the same | `view_all_data`, unless no customer, project or activity of that Kimai belongs to a team the user is not in ([see below](#teams)) |
| create a record | "Create in Kimai" | `POST /api/customers`, `/api/projects`, `/api/activities` | `create_customer`, `create_project`, `create_activity`, each for its kind |
| change the name of a record, or the customer of a project | "Change in Kimai" | `PATCH /api/<kind>/{id}` naming `name`, and `customer` for a project | `edit_customer`, `edit_project`, `edit_activity`, each for its kind |
| hide a record or show it again | "Hide and show in Kimai" | `PATCH /api/<kind>/{id}` naming `visible` | the same three `edit_` permissions: Kimai has no permission of its own for the visibility |
| delete a record | never | none; the client has no such call | none. `delete_customer`, `delete_project` and `delete_activity` are not needed and should not be granted |

A kind that is switched off needs none of its permissions, and neither does an action that is switched off. Only the
permissions of the kinds that are switched on are asked for: a site that sends customers and projects and no
activity types needs nothing for activities. The reconciliation needs the first two rows and, for what it creates,
the third; it changes no record Kimai holds.

Kimai also grants `edit` on a record through `edit_team_<kind>` and `edit_teamlead_<kind>` for a record of a team
of the user ([CustomerVoter.php:84-102](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/CustomerVoter.php#L84-L102),
[ProjectVoter.php:83-123](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/ProjectVoter.php#L83-L123), [ActivityVoter.php:81-136](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/ActivityVoter.php#L81-L136); line checked:
yes). The sentences of the app name the plain permission, which covers every record.

A 403 of any of these calls is `permission_missing` with a sentence that names the permission of the refused call
(`Call` and `PERMISSION_MESSAGES` in `stempelwerk/kimai/client.py`, `permission_text` in
`stempelwerk/kimai/messages.py`). The record stays noted and every run tries it again; three refusals of one call
in a row make a run send that call no more, and no other (`PERMISSION_REFUSALS` in `stempelwerk/sync/rules.py`,
`stempelwerk/tests/test_sync_permissions.py`). "Check
Connection" does not ask for these permissions: Kimai has no call that reports one, and the check changes nothing
in Kimai.

#### Teams

A user who may not see all data gets, in each of the three lists, only the records without a team and those of the
user's own teams ([CustomerRepository.php:95-123](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/CustomerRepository.php#L95-L123),
[ProjectRepository.php:101-113](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/ProjectRepository.php#L101-L113), [ActivityRepository.php:95-107](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/ActivityRepository.php#L95-L107);
line checked: yes). "May see all data" is the permission `view_all_data`, or the role of the super administrator
([User.php:839-842](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/User.php#L839-L842),
[UserEnvironmentSubscriber.php:76](https://github.com/kimai/kimai/blob/2.77.0/src/EventSubscriber/UserEnvironmentSubscriber.php#L76); line checked: yes).
The sync relies on seeing every record: a customer the token's user does not see is not found by its name, so the
sync would create a second one of the same name, and the reconciliation would not list it. The form of a project
offers the same narrowed choice of customers ([CustomerType.php:72-86](https://github.com/kimai/kimai/blob/2.77.0/src/Form/Type/CustomerType.php#L72-L86), [CustomerRepository.php:169-173](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/CustomerRepository.php#L169-L173); that the form of an API call is given the token's user was not traced), so a project under
a customer the user does not see would be answered with 400. The app cannot tell a narrowed list from a whole one.
The fake Kimai does not model teams. This follows from the source and was not verified against a running Kimai.

## Customers, projects and activities

With a kind switched on in a Kimai Connection, the master data sync creates customers, projects and global activities
in Kimai, changes their names and the customer of a project, and hides and shows them ([sync.md](sync.md)). The
client reads the lists, creates and changes (`KimaiClient.customers`, `create_customer`, `update_customer`,
`set_customer_visible`, `rename_customer` and their counterparts for projects and activities, tested in
`stempelwerk/tests/test_kimai_master_client.py`); this section holds what was read in Kimai's source for those
calls, and the fake Kimai answers the routes accordingly (`stempelwerk/tests/fake_kimai.py`, proven in
`stempelwerk/tests/test_fake_kimai.py`). The three controllers are built alike, so one row covers all three kinds
unless it says otherwise.

**Every row of this section is derived from the source of Kimai 2.77.0, and none was verified against a running
Kimai.** "Read in the source" in the last column means exactly that. Where a row says more than the cited lines
show, because it was concluded from them, the last column says so as well.

### What the client sends and reads, call by call

| Call of the client | Request | What it reads of the answer |
|---|---|---|
| `customers` | `GET /api/customers?visible=3&orderBy=id&order=ASC` | a JSON array; of each row `id`, `name`, `visible` |
| `projects` | `GET /api/projects?ignoreDates=1&visible=3&orderBy=id&order=ASC` | a JSON array; of each row `id`, `name`, `visible` and `customer` as an id |
| `activities` | `GET /api/activities?globals=1&visible=3&orderBy=id&order=ASC` | a JSON array; of each row `id`, `name`, `visible` and `project`, an id or `null` |
| `create_customer`, `create_activity` | `POST /api/customers`, `/api/activities` with `{"name", "visible"}` | the record: `id`, `name`, `visible`; for an activity `project`, which must be `null` |
| `create_project` | `POST /api/projects` with `{"name", "visible", "customer"}` | the record; its `customer` must be the one sent |
| `update_customer`, `update_activity` | `PATCH /api/<kind>/{id}` with `{"name", "visible"}` | the record; its `id` must be the one asked for |
| `update_project` | `PATCH /api/projects/{id}` with `{"name", "visible", "customer"}` | the record; its `id` and its `customer` must be the ones sent |
| `rename_customer`, `rename_activity` | `PATCH /api/<kind>/{id}` with `{"name"}` | as for `update_` |
| `rename_project` | `PATCH /api/projects/{id}` with `{"name", "customer"}` | as for `update_project` |
| `set_customer_visible`, `set_project_visible`, `set_activity_visible` | `PATCH /api/<kind>/{id}` with `{"visible"}` | the record; its `id` must be the one asked for |

No list is asked for with `page` or `size`. `visible` is always a JSON boolean and `customer` a positive whole
number; a name that is no text or blank, a `visible` that is no boolean and an id that is no positive whole number
are refused by the client before any request (`_master_body`, `_check_record_id`). Every other field of an answer
is ignored. A list with a paging header raises `paging_inconsistent`; a list that is no array, a row or a record
that cannot be read (no positive id, no name, a `visible` that is no boolean, an id twice in a list, a project
without the id of its customer, an activity without the field `project`), or an answer about another record than
the one asked for, raises `not_kimai` (`stempelwerk/kimai/records.py`, `_whole_list`, `_record` and `_project` in
`client.py`). Any 2xx counts as success.

### What Kimai does

| What Kimai does | Source in Kimai 2.77.0 | Line checked | Status |
|---|---|---|---|
| `GET /api/customers`, `/api/projects`, `/api/activities` need the API permission and no other; which records a user sees beyond that follows from teams | [CustomerController.php:39-40](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L39-L40), [CustomerController.php:82](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L82); [ProjectController.php:41-42](https://github.com/kimai/kimai/blob/2.77.0/src/API/ProjectController.php#L41-L42), [ProjectController.php:100](https://github.com/kimai/kimai/blob/2.77.0/src/API/ProjectController.php#L100); [ActivityController.php:38-39](https://github.com/kimai/kimai/blob/2.77.0/src/API/ActivityController.php#L38-L39), [ActivityController.php:80](https://github.com/kimai/kimai/blob/2.77.0/src/API/ActivityController.php#L80) | yes | read in the source |
| `visible` chooses the list: 1 the visible records, the default, 2 the hidden ones, 3 both | [CustomerController.php:83](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L83), [CustomerController.php:96-99](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L96-L99); [ProjectController.php:103](https://github.com/kimai/kimai/blob/2.77.0/src/API/ProjectController.php#L103); [ActivityController.php:83](https://github.com/kimai/kimai/blob/2.77.0/src/API/ActivityController.php#L83); [VisibilityInterface.php:14-16](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/Query/VisibilityInterface.php#L14-L16) | yes | read in the source |
| a project is listed as visible or as hidden only while its customer is visible; an activity of a project only while its project and that project's customer are; `visible=3` lists everything | [ProjectRepository.php:244-257](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/ProjectRepository.php#L244-L257), [ActivityRepository.php:284-305](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/ActivityRepository.php#L284-L305) | yes | read in the source |
| the list of projects leaves out a project outside its start and end dates unless `ignoreDates=1` is sent | [ProjectController.php:106](https://github.com/kimai/kimai/blob/2.77.0/src/API/ProjectController.php#L106), [ProjectController.php:143-166](https://github.com/kimai/kimai/blob/2.77.0/src/API/ProjectController.php#L143-L166) | yes | read in the source |
| without `page` and `size` a list holds every record and no paging headers; with one of them it is paged like the time entries (default 50, at most 500) | [CustomerController.php:88-89](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L88-L89), [CustomerController.php:106-110](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L106-L110), [ProjectController.php:111-112](https://github.com/kimai/kimai/blob/2.77.0/src/API/ProjectController.php#L111-L112), [ProjectController.php:173-177](https://github.com/kimai/kimai/blob/2.77.0/src/API/ProjectController.php#L173-L177), [ActivityController.php:88-89](https://github.com/kimai/kimai/blob/2.77.0/src/API/ActivityController.php#L88-L89), [ActivityController.php:125-129](https://github.com/kimai/kimai/blob/2.77.0/src/API/ActivityController.php#L125-L129), [BaseApiController.php:76-95](https://github.com/kimai/kimai/blob/2.77.0/src/API/BaseApiController.php#L76-L95), [:117-122](https://github.com/kimai/kimai/blob/2.77.0/src/API/BaseApiController.php#L117-L122) | yes | read in the source |
| a user who may not see all data (`view_all_data`) is listed only the records without a team and those of the user's own teams | see ["Teams"](#teams) | yes | read in the source; the fake does not model it |
| a list is ordered by name, ascending, unless `orderBy` and `order` (`ASC`, `DESC`) say otherwise; `orderBy` takes `id` and `name` for every kind, and `customer` for projects and `project` for activities as well | [CustomerController.php:84-85](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L84-L85), [ProjectController.php:108-109](https://github.com/kimai/kimai/blob/2.77.0/src/API/ProjectController.php#L108-L109), [ActivityController.php:85-86](https://github.com/kimai/kimai/blob/2.77.0/src/API/ActivityController.php#L85-L86), [CustomerQuery.php:48-49](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/Query/CustomerQuery.php#L48-L49) | yes | read in the source; that the order by `id` is the same from one read to the next is concluded from the id being unique |
| `POST` needs `create_customer`, `create_project` or `create_activity` | [CustomerController.php:136-141](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L136-L141), [ProjectController.php:198-203](https://github.com/kimai/kimai/blob/2.77.0/src/API/ProjectController.php#L198-L203), [ActivityController.php:151-156](https://github.com/kimai/kimai/blob/2.77.0/src/API/ActivityController.php#L151-L156) | yes | read in the source |
| `PATCH /api/<kind>/{id}` needs the voter attribute `edit` on the record: `edit_customer`, `edit_project` or `edit_activity`, or the team variants of each | [CustomerController.php:164-168](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L164-L168), [ProjectController.php:228-232](https://github.com/kimai/kimai/blob/2.77.0/src/API/ProjectController.php#L228-L232), [ActivityController.php:179-183](https://github.com/kimai/kimai/blob/2.77.0/src/API/ActivityController.php#L179-L183); [CustomerVoter.php:75-102](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/CustomerVoter.php#L75-L102), [ProjectVoter.php:74-123](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/ProjectVoter.php#L74-L123), [ActivityVoter.php:72-136](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/ActivityVoter.php#L72-L136) | yes | read in the source |
| `POST` and `PATCH` submit the body to the edit form without clearing the fields it does not name, so a `PATCH` changes only what it sends; an invalid form is answered with 400 and its errors, a valid one with 200 and the record | [CustomerController.php:150-158](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L150-L158), [CustomerController.php:179-187](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L179-L187); the API forms take the edit forms as their parent, [CustomerApiEditForm.php:18-21](https://github.com/kimai/kimai/blob/2.77.0/src/Form/API/CustomerApiEditForm.php#L18-L21) | yes | read in the source |
| `PATCH` and `DELETE` take the record by the `{id}` of the path, digits only, as an argument of the action; an id Kimai has no record for is answered with 404 | [CustomerController.php:168-169](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L168-L169), [ProjectController.php:232-233](https://github.com/kimai/kimai/blob/2.77.0/src/API/ProjectController.php#L232-L233), [ActivityController.php:183-184](https://github.com/kimai/kimai/blob/2.77.0/src/API/ActivityController.php#L183-L184) | yes | the route and the argument were read; that Symfony answers a missing entity with 404, and that it does so before the permission is asked, is its documented behaviour and was not read in its source |
| a name has 2 to 150 characters and none of `<`, `>`, `"`, `=` | [Customer.php:49-51](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Customer.php#L49-L51), [Project.php:66-68](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Project.php#L66-L68), [Activity.php:63-65](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Activity.php#L63-L65), [NoSpecialCharacters.php:24-29](https://github.com/kimai/kimai/blob/2.77.0/src/Validator/Constraints/NoSpecialCharacters.php#L24-L29) | yes | read in the source |
| a project needs a customer; an activity without a project is a global one | [Project.php:55-61](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Project.php#L55-L61), [Activity.php:53-58](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Activity.php#L53-L58); the form fields in [ProjectEditForm.php:113-116](https://github.com/kimai/kimai/blob/2.77.0/src/Form/ProjectEditForm.php#L113-L116) and [ActivityEditForm.php:74-88](https://github.com/kimai/kimai/blob/2.77.0/src/Form/ActivityEditForm.php#L74-L88), which also leave the project field out of the form of an existing global activity | yes | read in the source |
| `visible` is a yes/no field of every form: `null`, `0`, `false`, `"false"`, `""` and `"0"` hide the record, anything else shows it | [EntityFormTrait.php:59-63](https://github.com/kimai/kimai/blob/2.77.0/src/Form/EntityFormTrait.php#L59-L63), [YesNoType.php:24-27](https://github.com/kimai/kimai/blob/2.77.0/src/Form/Type/YesNoType.php#L24-L27) | yes | read in the source |
| the name of a customer need not be unique: the validator of a customer looks for another one with the same number and never at the name, and the table has no unique index on either. The number is checked as long as the setting `customer.rules.allow_duplicate_number` is off, its default, and only when it is set. Two customers of one name are therefore told apart by their id alone | [src/Validator/Constraints/CustomerValidator.php:41-53](https://github.com/kimai/kimai/blob/2.77.0/src/Validator/Constraints/CustomerValidator.php#L41-L53), [src/Entity/Customer.php:25-32](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Customer.php#L25-L32), [:48-62](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Customer.php#L48-L62), [src/DependencyInjection/Configuration.php:601-608](https://github.com/kimai/kimai/blob/2.77.0/src/DependencyInjection/Configuration.php#L601-L608) | yes | read in the source |
| Kimai fills in the number, country, language, currency and time zone of a new customer itself | [CustomerService.php:55-62](https://github.com/kimai/kimai/blob/2.77.0/src/Customer/CustomerService.php#L55-L62) | yes | read in the source |
| a customer is created from its name alone: Kimai builds the new customer with its own defaults before it reads the request, and its own test creates one with nothing but the name | [CustomerController.php:143-150](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L143-L150), [CustomerControllerTest.php:490-510](https://github.com/kimai/kimai/blob/2.77.0/tests/API/CustomerControllerTest.php#L490-L510) | yes | read in the source |
| the id, the name and `visible` of a customer are in every answer that holds one (group `Default`) | [Customer.php:41-55](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Customer.php#L41-L55), [Customer.php:68-73](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Customer.php#L68-L73) | yes | read in the source |
| `globals=1` or `globals=true` on `GET /api/activities` lists the activities without a project alone, with `visible=3` the hidden ones among them | [ActivityController.php:84](https://github.com/kimai/kimai/blob/2.77.0/src/API/ActivityController.php#L84), [ActivityController.php:96-99](https://github.com/kimai/kimai/blob/2.77.0/src/API/ActivityController.php#L96-L99), [ActivityRepository.php:284-308](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/ActivityRepository.php#L284-L308) | yes | read in the source |
| an activity is created global when the request names no project: the field is not required, and Kimai gives the new activity its number itself | [ActivityController.php:158-165](https://github.com/kimai/kimai/blob/2.77.0/src/API/ActivityController.php#L158-L165), [ActivityEditForm.php:74-88](https://github.com/kimai/kimai/blob/2.77.0/src/Form/ActivityEditForm.php#L74-L88), [ActivityService.php:50-53](https://github.com/kimai/kimai/blob/2.77.0/src/Activity/ActivityService.php#L50-L53) | yes | read in the source |
| the id, the name and `visible` of an activity are in every answer that holds one (group `Default`), and its project as an id, `null` for a global activity, since null values are written out | [Activity.php:46-52](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Activity.php#L46-L52), [Activity.php:62-69](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Activity.php#L62-L69), [Activity.php:81-86](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Activity.php#L81-L86), [Activity.php:33](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Activity.php#L33), [ActivityController.php:43-44](https://github.com/kimai/kimai/blob/2.77.0/src/API/ActivityController.php#L43-L44), [fos_rest.yaml:8-9](https://github.com/kimai/kimai/blob/2.77.0/config/packages/fos_rest.yaml#L8-L9) | yes | read in the source |
| `DELETE /api/<kind>/{id}` needs the voter attribute `delete`, which only `delete_customer`, `delete_project` or `delete_activity` grant, and answers 204 without a body | [CustomerController.php:197-208](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L197-L208), [ProjectController.php:263-271](https://github.com/kimai/kimai/blob/2.77.0/src/API/ProjectController.php#L263-L271), [ActivityController.php:212-220](https://github.com/kimai/kimai/blob/2.77.0/src/API/ActivityController.php#L212-L220); [CustomerVoter.php:75-82](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/CustomerVoter.php#L75-L82), [ProjectVoter.php:74-81](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/ProjectVoter.php#L74-L81), [ActivityVoter.php:72-79](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/ActivityVoter.php#L72-L79) | yes | read in the source |
| a deleted customer takes its projects along, a deleted project its activities, and both and a deleted activity the time entries booked on them | [CustomerController.php:190-194](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L190-L194); [Project.php:55-56](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Project.php#L55-L56), [Activity.php:53-54](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Activity.php#L53-L54), [Timesheet.php:150-158](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Timesheet.php#L150-L158) | yes | read in the source |

### What the app sends for a customer

The name and `visible` on a create, and nothing else. A change names the name, `visible` or both, by what changed
and by which actions are switched on in the connection (`_change` in `stempelwerk/sync/run.py`): `update_customer`
sends both, `rename_customer` the name alone and `set_customer_visible` `visible` alone. A create always sends
`visible: true`: a record out of use is not created. Kimai fills in the number, the country, the language, the
currency and the time zone of a new customer from its own configuration (the rows above), so the app has no need
to make them up from values of ERPNext, and a change never names them, so what a person keeps in Kimai stays. Every body is sent as JSON with the content type `application/json`; that Kimai reads a body
without that type as an empty form is assumed, not verified.

The client reads the list of customers in one request, with `visible=3`, `orderBy=id` and neither `page` nor
`size`: Kimai then answers every customer at once, so no customer can slip between two pages while the sync looks
for one of the same name. An answer with a paging header is refused as a part of the list, and one row that cannot
be read (no positive id, no name, a `visible` that is no boolean, an id twice) refuses the whole list.

### Showing and hiding

| What | Source at 2.77.0 | Line checked | How verified |
| --- | --- | --- | --- |
| `visible` is a yes/no field of the form of a customer, a project and an activity alike | [EntityFormTrait.php:60-63](https://github.com/kimai/kimai/blob/2.77.0/src/Form/EntityFormTrait.php#L60-L63) | yes | read in the source |
| hiding a customer asks for nothing about its projects: the form of a customer and the validator of a customer do not read the projects | [CustomerEditForm.php:49-66](https://github.com/kimai/kimai/blob/2.77.0/src/Form/CustomerEditForm.php#L49-L66), [CustomerValidator.php](https://github.com/kimai/kimai/blob/2.77.0/src/Validator/Constraints/CustomerValidator.php) | yes | read in the source; not verified against a running Kimai |
| a project is listed, as visible or as hidden, only while its customer is visible, unless `visible=3` asks for both | [ProjectRepository.php:244-257](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/ProjectRepository.php#L244-L257) | yes | read in the source |
| a new project is not taken under a hidden customer; a project that has a hidden customer already keeps it through a change | [ProjectEditForm.php:41-48](https://github.com/kimai/kimai/blob/2.77.0/src/Form/ProjectEditForm.php#L41-L48), [CustomerRepository.php:147-156](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/CustomerRepository.php#L147-L156) | yes | read in the source |

Kimai shows a record while it is in use in ERPNext, and the sync hides it once it is not, with a `PATCH` that
names `visible` alone, or `visible` together with the name when both changed: a disabled customer or activity type, and a project that is not active, completed or
cancelled ([sync.md](sync.md#hiding-and-showing) names the fields). Taking the record into use
again shows it again. The sync hides a customer without touching its projects; Kimai stops listing them by itself.
A record that is out of use before Kimai ever held it is not created there
(`stempelwerk/tests/test_sync_visibility.py`).

A record deleted in ERPNext is hidden in Kimai by a `PATCH` whose body is `visible` alone (`set_customer_visible`,
`set_project_visible` and `set_activity_visible` of the client): Kimai changes only the fields a request names (the
rows above), so the record keeps the name it has there (`stempelwerk/tests/test_sync_delete.py`).

### What the app sends for a project

| What | Source at 2.77.0 | Line checked | How verified |
| --- | --- | --- | --- |
| the id, the name and `visible` of a project are in every answer that holds one (group `Default`), and its customer as an id (group `Project`, which the list and the single answer both carry) | [Project.php:45-51](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Project.php#L45-L51), [Project.php:65-72](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Project.php#L65-L72), [Project.php:137-142](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Project.php#L137-L142), [Project.php:32](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Project.php#L32), [ProjectController.php:47-48](https://github.com/kimai/kimai/blob/2.77.0/src/API/ProjectController.php#L47-L48) | yes | read in the source |
| Kimai gives a new project its number itself, and a new project uses the global activities | [ProjectService.php:51-54](https://github.com/kimai/kimai/blob/2.77.0/src/Project/ProjectService.php#L51-L54), [Project.php:183](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Project.php#L183) | yes | read in the source |
| a `PATCH` changes only the fields the request names | [ProjectController.php:245](https://github.com/kimai/kimai/blob/2.77.0/src/API/ProjectController.php#L245) | yes | read in the source |
| the customers a project may choose from are the visible ones; a hidden customer is a choice only for the project that has it already | [ProjectEditForm.php:41-48](https://github.com/kimai/kimai/blob/2.77.0/src/Form/ProjectEditForm.php#L41-L48), [ProjectEditForm.php:113-116](https://github.com/kimai/kimai/blob/2.77.0/src/Form/ProjectEditForm.php#L113-L116), [CustomerRepository.php:147-156](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/CustomerRepository.php#L147-L156) | yes | read in the source; that the API answers such a request with 400 is assumed from the form, not verified against a running Kimai |
| a project may be moved to another customer with a `PATCH`: `customer` is a field of the form of an existing project too, and no validator of a project looks at a changed customer | [ProjectEditForm.php:113-116](https://github.com/kimai/kimai/blob/2.77.0/src/Form/ProjectEditForm.php#L113-L116), [ProjectValidator.php:38-76](https://github.com/kimai/kimai/blob/2.77.0/src/Validator/Constraints/ProjectValidator.php#L38-L76) | yes | read in the source; not verified against a running Kimai |
| a time entry names its project and its activity and no customer, so the entries of a project that moves belong to the new customer from then on | [Timesheet.php:150-163](https://github.com/kimai/kimai/blob/2.77.0/src/Entity/Timesheet.php#L150-L163) | yes | read in the source |

A project of Kimai belongs to a customer, so the app sends the name, `visible` and the Kimai id of the customer, and
nothing else, on a create. A change names all three (`update_project`), the name and the customer without
`visible` (`rename_project`) or `visible` alone (`set_project_visible`), as for a customer. The client reads the list of projects with `ignoreDates=1`,
`visible=3`, `orderBy=id` and neither `page` nor `size`, so it holds every project: the hidden ones, those of a
hidden customer and those outside their dates. Each row must name its customer by a positive id; a row that does
not refuses the whole list. An answer to a create or a change that names another customer than the one sent is
refused.

The sync sends a project under the Kimai customer its customer in ERPNext is mapped to. Before it creates a project
it looks among the projects of that customer in Kimai for one of the same name that no mapping names yet; a project
of the same name under another customer is another project and is never taken over. A customer that is not in Kimai
yet is sent first.

A project whose customer changes in ERPNext moves in Kimai to the Kimai customer of the new one, with the same
`PATCH` that carries its name; its time entries stay on the project and so follow it. Kimai takes the move only to
a customer it shows: a move under a hidden customer is answered with 400, and the sync reports the project as
refused and leaves it where it was (`stempelwerk/tests/test_sync_update.py`).

### What the app sends for an activity

An Activity Type of ERPNext belongs to no project, so it becomes a global activity of Kimai: the app sends the name
and `visible` and never a project, on a create; a change names the name, `visible` or both, as for a customer. The client reads the list of activities with
`globals=1`, `visible=3`, `orderBy=id` and neither `page` nor `size`, so it holds every global activity and no
activity of a project. Each row must say which project it belongs to, `null` for a global one; a row without the
field refuses the whole list. Before the sync creates an activity it looks in that list for one of the same name
that no mapping names yet, and passes over a row that names a project even if an answer should hold one: an activity
of a project serves that project alone and is never tied to an Activity Type. An answer to a create that names a
project is refused as well.

### The app never deletes in Kimai

Kimai's API can delete a customer, a project and an activity, and the delete cascades: the controller itself warns
that deleting a customer deletes all its projects, their activities and their time entries, and points to
`PATCH` with `visible: false` instead
([CustomerController.php:190-194](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L190-L194); line checked: yes). The app therefore has
no such call. `stempelwerk/kimai/client.py` sends `GET`, `POST` and `PATCH` and nothing else, and no module of the
app names the method; the fake Kimai counts every request by method and route, whatever it answered, so a test can
ask how many deletes arrived (`FakeKimai.counts`). `stempelwerk/tests/test_sync_never_deletes.py` holds all of it,
and shows first that the fake would delete, with everything that hangs on the record, if it were asked by a token
that may. A record that is deleted or disabled in ERPNext is to be hidden in Kimai, never removed. The role of the
API token's user needs none of the three delete permissions and should not hold them.

### What the fake does not model of these routes

- Teams: the voters also grant `edit` and `view` through a team of the record or of its parents
  ([CustomerVoter.php:84-102](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/CustomerVoter.php#L84-L102), [ProjectVoter.php:83-123](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/ProjectVoter.php#L83-L123), [ActivityVoter.php:81-136](https://github.com/kimai/kimai/blob/2.77.0/src/Voter/ActivityVoter.php#L81-L136)),
  and the lists show a user who may not see all data only the records without a team and those of the user's own
  teams ([CustomerRepository.php:95-123](https://github.com/kimai/kimai/blob/2.77.0/src/Repository/CustomerRepository.php#L95-L123);
  line checked: yes). In the fake no record has a team and the API user sees every record.
- Every query parameter of the lists but `visible`, `order`, `orderBy` (`id`, `name`), `page`, `size`, `full` on
  customers, `ignoreDates` on projects and `globals` on activities, and every form field but the name, the parent, `visible` and the few
  neighbours it ignores (`number`, `comment`, `color`, `billable`). A request that uses another one makes the fake
  raise an error instead of answering with something Kimai might not.
- Start and end dates of a project: a project of the fake has none, so `ignoreDates` changes nothing there.
- Whether the API answers a project created for, or moved to, a hidden customer with 400: read from the form
  (the table above), and the fake answers so, with a message whose wording is not verified.

## Error answers

Every failure ends as one `KimaiError` with a stable code (`stempelwerk/kimai/client.py`, `ErrorCode`); the Frappe
layer turns each code into a translated sentence (`stempelwerk/kimai/messages.py`).

| What happens | Code | Source in Kimai 2.77.0 | Line checked | Status |
|---|---|---|---|---|
| any 3xx (redirects are not followed) | `redirected` | app decision | not applicable | not applicable |
| 401 | `token_refused` | [config/packages/fos_rest.yaml:24](https://github.com/kimai/kimai/blob/2.77.0/config/packages/fos_rest.yaml#L24), firewall `api` | yes | read in the source |
| 403 | `permission_missing`; the sentence names the permission of the refused call (see "Permissions of the token's user"), and on one entry the detail names the refused action as well | [fos_rest.yaml:25](https://github.com/kimai/kimai/blob/2.77.0/config/packages/fos_rest.yaml#L25), body `{"code": 403, "message": "Forbidden"}` in [APIControllerBaseTestCase.php:190-196](https://github.com/kimai/kimai/blob/2.77.0/tests/API/APIControllerBaseTestCase.php#L190-L196) | yes | read in the source |
| 404 on the first page or the version call | `not_found` | [fos_rest.yaml:26-28](https://github.com/kimai/kimai/blob/2.77.0/config/packages/fos_rest.yaml#L26-L28) | yes | read in the source |
| 404 on a page after the first | `paging_inconsistent`: the page was promised, the set shrank | see "Paging" | see above | read in the source |
| 404 with Kimai's error body on one entry | `entry_gone` | see "Deleted entries" | yes | read in the source |
| any other 5xx | `server_error` | app decision | not applicable | not applicable |
| 400 on a call that creates or changes one customer, project or activity | `record_refused`: Kimai found the form invalid. The detail holds the reasons of the answer, `errors.errors` of the form and `errors.children.<field>.errors` of each field, as Kimai worded them, with the token cut out and at most 300 characters | [CustomerController.php:150-154](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L150-L154), [CustomerController.php:179-183](https://github.com/kimai/kimai/blob/2.77.0/src/API/CustomerController.php#L179-L183); the shape of the body in [APIControllerBaseTestCase.php:329-348](https://github.com/kimai/kimai/blob/2.77.0/tests/API/APIControllerBaseTestCase.php#L329-L348) | yes | read in the source; the wording of the reasons is Symfony's and Kimai's and was not read |
| 404 on a create or a change of a customer, project or activity | `not_found`. The body is not read. The sync takes the record for gone only when the list of its kind can be read and does not hold the id (`_gone` in `stempelwerk/sync/run.py`), and reports it then as `kimai_record_gone`; otherwise the note stays pending | see the row about `{id}` under "What Kimai does" | yes | read in the source; not verified against a running Kimai |
| a list of customers, projects or activities that carries a paging header | `paging_inconsistent`: the whole list was asked for, and the answer is a part of it | [BaseApiController.php:117-122](https://github.com/kimai/kimai/blob/2.77.0/src/API/BaseApiController.php#L117-L122) | yes | read in the source |
| any other status, 400 among them | `unexpected_status` | [fos_rest.yaml:22-23](https://github.com/kimai/kimai/blob/2.77.0/config/packages/fos_rest.yaml#L22-L23) (400) | yes | read in the source |
| an answer that is not JSON, or not of the expected shape | `not_kimai` | app decision | not applicable | not applicable |
| paging headers that do not add up, or a total that shrinks | `paging_inconsistent` | see "Paging" | see above | read in the source |
| more than 200 pages | `too_many_pages` | app decision | not applicable | not applicable |
| a toggle answered with the wrong state | `export_conflict` | see "The export toggle" | yes | read in the source |
| no answer: timeout, TLS failure, no connection, plain http to another host | `timeout`, `tls`, `unreachable`, `insecure_address`; saving the settings refuses such an address already, by the same rule (`client.is_secure_address`) | app decision | not applicable | not applicable |
| an address or token the client refuses before any request | `invalid_address`, `invalid_token` | app decision | not applicable | not applicable |

The token never appears in a code, a message or a detail: the client cuts it out of every detail and keeps it out
of every `repr`. Tests assert this for the client, the export calls, the messages, the fetch result, the fetch log
and "Check Connection" (for example `test_no_description_carries_the_token` in
`stempelwerk/tests/test_kimai_messages.py` and `test_the_token_never_appears_in_an_error_of_the_toggle` in
`stempelwerk/tests/test_kimai_export.py`).

## Not verified in the fake either

`stempelwerk/tests/fake_kimai.py` marks what it could not check with "not verified" or "is assumed": that page 0 is
answered with 404, the body of a 400, the body of a 405, and that the database sorts a null end first in ascending
order.
For the routes of customers, projects and activities: that an unknown id is answered with 404 before the
permission is asked, the wording of the messages of a refused form, that a text field trims its value and reads an
empty one as none (Symfony's defaults, whose source was not read), what Kimai makes of a name that is no text or of
a body that is no JSON object, and that the lists compare names without regard to case with the id as the second
key.
