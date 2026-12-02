"""Reading time entries from Kimai page by page, without a bench.

The fake answers like `GET /api/timesheets` of Kimai 2.74.0: the query parameters of src/API/TimesheetController.php
(cgetAction), the page size cap of src/API/BaseApiController.php (MAX_PAGE_SIZE, prepareQuery), the paging headers
of src/API/ViewHandler.php and the 404 for a page past the end (src/Utils/Pagination.php leaves out-of-range pages
unnormalised for API calls). Every entry is invented and reduced to its id; parsing is the job of records.py.
"""

import dataclasses
import math
import urllib.parse
from datetime import UTC, datetime, timedelta, timezone

import pytest

from stempelwerk.kimai.client import (
	MAX_PAGES,
	PAGE_SIZE,
	ErrorCode,
	KimaiClient,
	KimaiError,
	Request,
	Response,
	TimesheetPage,
	TimesheetQuery,
)
from stempelwerk.tests.test_kimai_client import BASE, TOKEN, FakeTransport, json_response

# --- a fake Kimai that pages like Kimai 2.74.0 --------------------------------------------------------------------


def entries(first: int, last: int) -> list[dict]:
	return [{"id": number} for number in range(first, last + 1)]


def page_headers(page: int, total: int, size: int = PAGE_SIZE) -> dict[str, str]:
	# Pagerfanta reports at least one page, also for an empty result.
	return {
		"x-page": str(page),
		"x-total-count": str(total),
		"x-total-pages": str(max(1, math.ceil(total / size))),
		"x-per-page": str(size),
	}


class PagingKimai:
	"""Serves a list of entries the way Kimai pages it, ordered by id, and remembers each query it was asked."""

	def __init__(self, records: list[dict]):
		self.records = records
		self.queries: list[dict[str, str]] = []
		self.requests: list[Request] = []

	def __call__(self, request: Request) -> Response:
		self.requests.append(request)
		query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(request.url).query, strict_parsing=True))
		self.queries.append(query)
		page = int(query["page"])
		size = min(int(query["size"]), 500)
		total = len(self.records)
		if page > max(1, math.ceil(total / size)):
			return json_response({"code": 404, "message": "Not Found"}, status=404)
		chunk = self.records[(page - 1) * size : page * size]
		return json_response(chunk, headers=page_headers(page, total, size))


class ScriptedKimai:
	"""Answers request n with the n-th prepared response, for answers that do not add up."""

	def __init__(self, *answers: Response):
		self.answers = list(answers)
		self.requests: list[Request] = []

	def __call__(self, request: Request) -> Response:
		self.requests.append(request)
		return self.answers[len(self.requests) - 1]


def read_all(transport, query: TimesheetQuery | None = None, **options) -> list[TimesheetPage]:
	kimai = KimaiClient(BASE, TOKEN, transport=transport)
	if query is None:
		return list(kimai.timesheet_pages(**options))
	return list(kimai.timesheet_pages(query, **options))


def refusal(transport, query: TimesheetQuery | None = None, **options) -> KimaiError:
	with pytest.raises(KimaiError) as caught:
		read_all(transport, query, **options)
	assert TOKEN not in str(caught.value)
	assert TOKEN not in repr(caught.value)
	assert TOKEN not in caught.value.detail
	return caught.value


# --- the query string of _send ------------------------------------------------------------------------------------


def test_send_appends_the_query_percent_encoded():
	transport = FakeTransport(json_response([]))
	kimai = KimaiClient(BASE, TOKEN, transport=transport)
	kimai._send("GET", "timesheets", query={"term": "a&b=c d/ä+?#", "begin": "2026-11-01T00:00:00"})
	assert transport.requests[0].url == (
		f"{BASE}/api/timesheets?term=a%26b%3Dc%20d%2F%C3%A4%2B%3F%23&begin=2026-11-01T00%3A00%3A00"
	)


def test_send_keeps_the_order_of_the_query():
	transport = FakeTransport(json_response([]))
	kimai = KimaiClient(BASE, TOKEN, transport=transport)
	kimai._send("GET", "timesheets", query=[("z", "1"), ("a", "2")])
	assert transport.requests[0].url.endswith("/api/timesheets?z=1&a=2")


@pytest.mark.parametrize("query", [None, {}, []])
def test_send_without_a_query_adds_no_question_mark(query):
	transport = FakeTransport(json_response([]))
	kimai = KimaiClient(BASE, TOKEN, transport=transport)
	kimai._send("GET", "timesheets", query=query)
	assert transport.requests[0].url == f"{BASE}/api/timesheets"


# --- the query value ----------------------------------------------------------------------------------------------


def test_the_default_query_asks_for_what_the_import_needs_in_a_stable_order():
	kimai = PagingKimai([])
	read_all(kimai)
	assert kimai.queries == [
		{
			"user": "all",
			"active": "0",
			"exported": "0",
			"billable": "1",
			"full": "true",
			"orderBy": "id",
			"order": "ASC",
			"size": "500",
			"page": "1",
		}
	]
	assert kimai.requests[0].method == "GET"
	assert urllib.parse.urlsplit(kimai.requests[0].url).path == "/api/timesheets"
	assert kimai.requests[0].headers["Authorization"] == f"Bearer {TOKEN}"


def test_the_page_size_is_the_kimai_maximum():
	assert PAGE_SIZE == 500
	assert TimesheetQuery().size == 500


def test_begin_and_end_go_out_as_local_wall_clock_and_modified_after_as_utc():
	query = TimesheetQuery(
		begin=datetime(2026, 11, 1, 0, 0, 0),
		end=datetime(2026, 11, 30, 23, 59, 59),
		modified_after=datetime(2026, 11, 15, 9, 30, 5, tzinfo=timezone(timedelta(hours=1))),
	)
	kimai = PagingKimai([])
	read_all(kimai, query)
	sent = kimai.queries[0]
	assert sent["begin"] == "2026-11-01T00:00:00"
	assert sent["end"] == "2026-11-30T23:59:59"
	# 09:30:05 at UTC+1 is 08:30:05 UTC, the zone Kimai stores modifiedAt in.
	assert sent["modified_after"] == "2026-11-15T08:30:05"


def test_a_utc_modified_after_goes_out_unchanged():
	query = TimesheetQuery(modified_after=datetime(2026, 11, 15, 8, 30, 5, tzinfo=UTC))
	kimai = PagingKimai([])
	read_all(kimai, query)
	assert kimai.queries[0]["modified_after"] == "2026-11-15T08:30:05"


def test_the_flags_and_the_user_can_be_set():
	query = TimesheetQuery(user=7, active=True, exported=True, billable=False, full=False, size=20)
	kimai = PagingKimai([])
	read_all(kimai, query)
	sent = kimai.queries[0]
	assert (sent["user"], sent["active"], sent["exported"], sent["billable"], sent["full"], sent["size"]) == (
		"7",
		"1",
		"1",
		"0",
		"false",
		"20",
	)
	assert "begin" not in sent and "end" not in sent and "modified_after" not in sent


def test_the_query_is_immutable():
	query = TimesheetQuery()
	with pytest.raises(dataclasses.FrozenInstanceError):
		query.size = 10  # type: ignore[misc]


@pytest.mark.parametrize("field", ["begin", "end"])
def test_begin_and_end_refuse_an_aware_datetime(field):
	# The API reads them in the time zone of the API user; turning an aware value into that zone would be a guess.
	with pytest.raises(ValueError, match=field):
		TimesheetQuery(**{field: datetime(2026, 11, 1, tzinfo=UTC)})


def test_modified_after_refuses_a_naive_datetime():
	# A naive value has no zone to convert to UTC from; taking it as UTC or as local time would be a guess.
	with pytest.raises(ValueError, match="modified_after"):
		TimesheetQuery(modified_after=datetime(2026, 11, 1))


@pytest.mark.parametrize("field", ["begin", "end", "modified_after"])
@pytest.mark.parametrize("value", ["2026-11-01T00:00:00", 1764547200, datetime(2026, 11, 1).date()])
def test_a_time_that_is_no_datetime_is_refused(field, value):
	with pytest.raises(ValueError, match=field):
		TimesheetQuery(**{field: value})


@pytest.mark.parametrize(
	("field", "value"),
	[
		("begin", datetime(2026, 11, 1, 0, 0, 0, 1)),
		("end", datetime(2026, 11, 30, 23, 59, 59, 500000)),
		("modified_after", datetime(2026, 11, 1, 0, 0, 0, 1, tzinfo=UTC)),
	],
)
def test_a_fraction_of_a_second_is_refused(field, value):
	# Kimai's format has whole seconds; cutting the fraction off would move the bound.
	with pytest.raises(ValueError, match=field):
		TimesheetQuery(**{field: value})


def test_begin_after_end_is_refused():
	with pytest.raises(ValueError, match="begin"):
		TimesheetQuery(begin=datetime(2026, 12, 1), end=datetime(2026, 11, 1))


def test_begin_equal_to_end_is_accepted():
	moment = datetime(2026, 11, 1, 12, 0, 0)
	assert TimesheetQuery(begin=moment, end=moment).begin == moment


@pytest.mark.parametrize("user", [0, -1, True, "7", "everyone", None, 1.5])
def test_a_user_that_is_neither_all_nor_an_id_is_refused(user):
	with pytest.raises(ValueError, match="user"):
		TimesheetQuery(user=user)


@pytest.mark.parametrize("size", [0, -1, 501, True, "500", 1.0])
def test_a_page_size_outside_what_kimai_serves_is_refused(size):
	# Kimai cuts a larger size down to 500 silently, which would contradict the size the client checks pages against.
	with pytest.raises(ValueError, match="size"):
		TimesheetQuery(size=size)


@pytest.mark.parametrize("flag", ["active", "exported", "billable", "full"])
@pytest.mark.parametrize("value", [None, 0, 1, "1"])
def test_a_flag_must_be_a_bool(flag, value):
	with pytest.raises(ValueError, match=flag):
		TimesheetQuery(**{flag: value})


# --- reading every page -------------------------------------------------------------------------------------------


def test_an_empty_result_is_one_empty_page():
	pages = read_all(PagingKimai([]))
	assert pages == [TimesheetPage(number=1, total_pages=1, total_count=0, per_page=500, entries=[])]


def test_a_single_page_is_read_once():
	kimai = PagingKimai(entries(1, 3))
	pages = read_all(kimai)
	assert [page.entries for page in pages] == [entries(1, 3)]
	assert len(kimai.requests) == 1


def test_every_page_is_read_in_order_and_reading_stops_at_the_last():
	kimai = PagingKimai(entries(1, 7))
	pages = read_all(kimai, TimesheetQuery(size=3))
	assert [page.number for page in pages] == [1, 2, 3]
	assert [page.entries for page in pages] == [entries(1, 3), entries(4, 6), entries(7, 7)]
	assert {(page.total_pages, page.total_count, page.per_page) for page in pages} == {(3, 7, 3)}
	assert [query["page"] for query in kimai.queries] == ["1", "2", "3"]


def test_a_result_that_fills_its_last_page_exactly_asks_for_no_further_page():
	kimai = PagingKimai(entries(1, 6))
	pages = read_all(kimai, TimesheetQuery(size=3))
	assert [page.number for page in pages] == [1, 2]
	assert len(kimai.requests) == 2


def test_the_page_is_handed_back_untouched():
	record = {"id": 1, "description": "invented", "nested": {"keep": [1, 2]}}
	pages = read_all(ScriptedKimai(json_response([record], headers=page_headers(1, 1))))
	assert pages[0].entries == [record]
	assert type(pages[0].entries) is list


def test_the_pages_are_read_lazily():
	kimai = PagingKimai(entries(1, 7))
	pages = KimaiClient(BASE, TOKEN, transport=kimai).timesheet_pages(TimesheetQuery(size=3))
	assert kimai.requests == []
	next(pages)
	assert len(kimai.requests) == 1


def test_the_page_is_immutable():
	page = read_all(PagingKimai([]))[0]
	with pytest.raises(dataclasses.FrozenInstanceError):
		page.number = 2  # type: ignore[misc]


def test_entries_added_at_the_end_while_paging_are_read_too():
	# Ordered by id, an entry created while paging lands behind everything already read and on a later page.
	records = entries(1, 6)
	kimai = PagingKimai(records)
	read = []
	for page in KimaiClient(BASE, TOKEN, transport=kimai).timesheet_pages(TimesheetQuery(size=3)):
		read.extend(page.entries)
		if page.number == 1:
			records.append({"id": 7})
	assert read == entries(1, 7)


def test_a_promised_page_that_answers_404_is_refused():
	# Page 2 is asked for only because the headers of page 1 promised it; a 404 means the set shrank while paging,
	# so the read is not complete and must not count as clean.
	answers = ScriptedKimai(
		json_response(entries(1, 3), headers=page_headers(1, 4, size=3)),
		json_response({"code": 404, "message": "Not Found"}, status=404),
	)
	error = refusal(answers, TimesheetQuery(size=3))
	assert error.code is ErrorCode.PAGING_INCONSISTENT
	assert error.status == 404
	assert "page 2" in error.detail
	assert len(answers.requests) == 2


def test_a_set_that_shrinks_below_the_promised_last_page_is_refused():
	records = entries(1, 7)
	kimai = PagingKimai(records)
	pages = KimaiClient(BASE, TOKEN, transport=kimai).timesheet_pages(TimesheetQuery(size=3))
	next(pages)
	next(pages)
	# Two entries leave the set after page 2: page 3 no longer exists and Kimai answers it with 404.
	del records[5:]
	with pytest.raises(KimaiError) as caught:
		next(pages)
	assert caught.value.code is ErrorCode.PAGING_INCONSISTENT
	assert [query["page"] for query in kimai.queries] == ["1", "2", "3"]


def test_no_page_past_the_last_promised_one_is_ever_asked_for():
	# The legitimate end of the list is the last page the headers name, never a 404.
	kimai = PagingKimai(entries(1, 7))
	read_all(kimai, TimesheetQuery(size=3))
	assert [query["page"] for query in kimai.queries] == ["1", "2", "3"]


def test_a_404_on_the_first_page_is_no_kimai_api():
	error = refusal(ScriptedKimai(json_response({"code": 404, "message": "Not Found"}, status=404)))
	assert error.code is ErrorCode.NOT_FOUND


def test_another_failure_after_the_first_page_is_raised():
	answers = ScriptedKimai(
		json_response(entries(1, 3), headers=page_headers(1, 4, size=3)),
		json_response({"code": 500, "message": "invented failure"}, status=500),
	)
	assert refusal(answers, TimesheetQuery(size=3)).code is ErrorCode.SERVER_ERROR


def test_a_page_that_is_not_json_is_not_kimai():
	answers = ScriptedKimai(Response(200, page_headers(1, 0), b"<html>"))
	assert refusal(answers).code is ErrorCode.NOT_KIMAI


@pytest.mark.parametrize("body", [{}, {"id": 1}, "entries", None, 3])
def test_a_page_that_is_no_list_is_not_kimai(body):
	assert refusal(ScriptedKimai(json_response(body, headers=page_headers(1, 1)))).code is ErrorCode.NOT_KIMAI


# --- refusing headers that do not add up --------------------------------------------------------------------------


@pytest.mark.parametrize("missing", ["x-page", "x-total-count", "x-total-pages", "x-per-page"])
def test_a_page_without_a_paging_header_is_refused(missing):
	headers = page_headers(1, 1)
	del headers[missing]
	error = refusal(ScriptedKimai(json_response(entries(1, 1), headers=headers)))
	assert error.code is ErrorCode.PAGING_INCONSISTENT
	assert missing in error.detail.lower()


@pytest.mark.parametrize("value", ["", " 1", "1.0", "-1", "one", "1e3", "²", "0x1"])
@pytest.mark.parametrize("header", ["x-page", "x-total-count", "x-total-pages", "x-per-page"])
def test_a_paging_header_that_is_no_plain_number_is_refused(header, value):
	headers = {**page_headers(1, 1), header: value}
	error = refusal(ScriptedKimai(json_response(entries(1, 1), headers=headers)))
	assert error.code is ErrorCode.PAGING_INCONSISTENT


@pytest.mark.parametrize(
	("headers", "body"),
	[
		# Another page than the one asked for.
		({**page_headers(1, 3, size=3), "x-page": "2"}, entries(1, 3)),
		# Another page size than the one asked for.
		({**page_headers(1, 3, size=3), "x-per-page": "50"}, entries(1, 3)),
		# Page count and entry count disagree.
		({**page_headers(1, 3, size=3), "x-total-pages": "2"}, entries(1, 3)),
		({**page_headers(1, 7, size=3), "x-total-pages": "2"}, entries(1, 3)),
		({**page_headers(1, 0, size=3), "x-total-pages": "0"}, []),
		# A page size of zero would leave the page count undefined.
		({**page_headers(1, 0, size=3), "x-per-page": "0"}, []),
		# A short page before the last one: the missing entries would be lost silently.
		(page_headers(1, 7, size=3), entries(1, 2)),
		# A last page with more or fewer entries than the total leaves for it.
		(page_headers(1, 2, size=3), entries(1, 1)),
		(page_headers(1, 2, size=3), entries(1, 3)),
		(page_headers(1, 0, size=3), entries(1, 1)),
	],
)
def test_a_page_whose_headers_contradict_each_other_or_the_body_is_refused(headers, body):
	error = refusal(ScriptedKimai(json_response(body, headers=headers)), TimesheetQuery(size=3))
	assert error.code is ErrorCode.PAGING_INCONSISTENT
	assert error.status == 200
	assert error.detail


def test_a_later_page_past_the_reported_last_page_is_refused():
	answers = ScriptedKimai(
		json_response(entries(1, 3), headers=page_headers(1, 4, size=3)),
		json_response([], headers={**page_headers(1, 1, size=3), "x-page": "2"}),
	)
	assert refusal(answers, TimesheetQuery(size=3)).code is ErrorCode.PAGING_INCONSISTENT


def test_entries_that_vanish_while_paging_are_refused():
	# With offset paging, an entry dropping out of an earlier page pulls a later one onto a page already read.
	records = entries(1, 7)
	kimai = PagingKimai(records)
	pages = KimaiClient(BASE, TOKEN, transport=kimai).timesheet_pages(TimesheetQuery(size=3))
	next(pages)
	del records[0]
	with pytest.raises(KimaiError) as caught:
		next(pages)
	assert caught.value.code is ErrorCode.PAGING_INCONSISTENT


def test_more_pages_than_the_limit_are_refused_before_any_is_handed_back():
	kimai = PagingKimai(entries(1, 7))
	pages = KimaiClient(BASE, TOKEN, transport=kimai).timesheet_pages(TimesheetQuery(size=3), max_pages=2)
	with pytest.raises(KimaiError) as caught:
		next(pages)
	assert caught.value.code is ErrorCode.TOO_MANY_PAGES
	assert len(kimai.requests) == 1


def test_a_result_growing_past_the_limit_while_paging_is_refused():
	records = entries(1, 6)
	kimai = PagingKimai(records)
	pages = KimaiClient(BASE, TOKEN, transport=kimai).timesheet_pages(TimesheetQuery(size=3), max_pages=2)
	next(pages)
	records.append({"id": 7})
	with pytest.raises(KimaiError) as caught:
		next(pages)
	assert caught.value.code is ErrorCode.TOO_MANY_PAGES


def test_exactly_the_limit_is_read():
	pages = read_all(PagingKimai(entries(1, 6)), TimesheetQuery(size=3), max_pages=2)
	assert [page.number for page in pages] == [1, 2]


def test_the_default_limit_bounds_one_fetch():
	assert MAX_PAGES * PAGE_SIZE >= 50_000
	answers = ScriptedKimai(
		json_response(entries(1, 500), headers=page_headers(1, (MAX_PAGES + 1) * PAGE_SIZE))
	)
	assert refusal(answers).code is ErrorCode.TOO_MANY_PAGES


def test_the_new_codes_have_their_own_messages():
	assert ErrorCode.PAGING_INCONSISTENT.value == "paging_inconsistent"
	assert ErrorCode.TOO_MANY_PAGES.value == "too_many_pages"
	assert "period" in KimaiError(ErrorCode.TOO_MANY_PAGES).message
	assert "Nothing" in KimaiError(ErrorCode.PAGING_INCONSISTENT).message


# --- counting without paging --------------------------------------------------------------------------------------


def count(transport, query: TimesheetQuery | None = None) -> int:
	kimai = KimaiClient(BASE, TOKEN, transport=transport)
	return kimai.timesheet_count() if query is None else kimai.timesheet_count(query)


def test_the_count_is_the_total_header_of_one_request():
	# More matching entries than MAX_PAGES pages of one: paging would refuse them, the count reads one page only.
	kimai = PagingKimai(entries(1, MAX_PAGES + 50))
	assert count(kimai, TimesheetQuery(size=1)) == MAX_PAGES + 50
	assert len(kimai.requests) == 1
	assert kimai.queries[0]["page"] == "1"
	assert kimai.queries[0]["size"] == "1"


def test_the_count_of_an_empty_result_is_zero():
	kimai = PagingKimai([])
	assert count(kimai) == 0
	assert kimai.queries[0]["size"] == str(PAGE_SIZE)


def test_the_count_refuses_headers_that_do_not_add_up():
	answers = ScriptedKimai(json_response(entries(1, 2), headers=page_headers(1, 5, size=1)))
	with pytest.raises(KimaiError) as caught:
		count(answers, TimesheetQuery(size=1))
	assert caught.value.code is ErrorCode.PAGING_INCONSISTENT
	assert TOKEN not in str(caught.value)


@pytest.mark.parametrize("body", [{}, None])
def test_the_count_refuses_an_answer_that_is_no_list(body):
	with pytest.raises(KimaiError) as caught:
		count(ScriptedKimai(json_response(body, headers=page_headers(1, 1))))
	assert caught.value.code is ErrorCode.NOT_KIMAI


def test_a_404_on_the_count_is_no_kimai_api():
	with pytest.raises(KimaiError) as caught:
		count(ScriptedKimai(json_response({"code": 404, "message": "Not Found"}, status=404)))
	assert caught.value.code is ErrorCode.NOT_FOUND
