"""The fake Kimai every later test relies on, proven against the real client and the real parser.

No bench and no socket: the fake is plugged into `KimaiClient` as its transport. Each test here checks one answer of
Kimai 2.74.0 the fake claims to give; the Kimai source lines behind each one are named in fake_kimai.py.
"""

import json
import urllib.parse
from datetime import UTC, datetime, timedelta, timezone

import pytest

from stempelwerk.kimai.client import ErrorCode, KimaiClient, KimaiError, Request, TimesheetQuery
from stempelwerk.kimai.records import parse_entry, parse_page
from stempelwerk.tests.fake_kimai import BASE_URL, DEFAULT_PERMISSIONS, TOKEN, FakeKimai, LoggedRequest

PLUS_ONE = timezone(timedelta(hours=1))
PLUS_TWO = timezone(timedelta(hours=2))


def call(
	fake: FakeKimai,
	method: str,
	path: str,
	query: dict | None = None,
	*,
	token: str | None = TOKEN,
):
	"""One raw request to the fake, for routes the client does not cover yet and for the exact answer bytes."""
	url = f"{BASE_URL}/api/{path}"
	if query:
		url += "?" + urllib.parse.urlencode(query)
	headers = {"Accept": "application/json"}
	if token is not None:
		headers["Authorization"] = f"Bearer {token}"
	return fake.transport()(Request(method=method, url=url, headers=headers))


def body(response):
	return json.loads(response.body)


def fetch_all(fake: FakeKimai, query: TimesheetQuery | None = None):
	"""Every entry the real client reads page by page, parsed by the real parser."""
	entries, refused = [], []
	for page in fake.client().timesheet_pages(query):
		parsed = parse_page(page.entries)
		entries.extend(parsed.entries)
		refused.extend(parsed.refused)
	assert refused == []
	return entries


def listed_ids(fake: FakeKimai, query: dict) -> list[int]:
	"""The ids of one raw page of GET /api/timesheets, in the order Kimai sent them."""
	return [item["id"] for item in body(call(fake, "GET", "timesheets", query))]


def failure(action) -> KimaiError:
	with pytest.raises(KimaiError) as caught:
		action()
	return caught.value


# --- builders --------------------------------------------------------------------------------------------------------


def test_one_line_makes_a_valid_billable_finished_entry():
	fake = FakeKimai()
	entry_id = fake.add_entry()
	entry = parse_entry(body(call(fake, "GET", "timesheets", {"user": "all", "full": "true"}))[0])
	assert entry.id == entry_id
	assert entry.billable and not entry.exported and not entry.running
	assert entry.duration == entry.reported_duration == 3600
	assert entry.activity.project_id is None


def test_builders_return_ids_and_link_what_they_build():
	fake = FakeKimai()
	user = fake.add_user("jane.doe", alias="Jane Doe")
	customer = fake.add_customer("Example Bakery Ltd", number="C-17")
	project = fake.add_project("Shop relaunch", customer=customer, number="P-4")
	activity = fake.add_activity("Design", project=project, number="A-9")
	entry_id = fake.add_entry(
		user=user,
		project=project,
		activity=activity,
		begin=datetime(2026, 11, 3, 9, 0),
		minutes=90,
		description="Invented wireframes",
		tags=("onsite", "draft"),
	)
	(entry,) = fetch_all(fake)
	assert entry.id == entry_id
	assert (entry.user.id, entry.user.username, entry.user.display_name) == (user, "jane.doe", "Jane Doe")
	assert (entry.project.id, entry.project.name, entry.project.number) == (project, "Shop relaunch", "P-4")
	assert (entry.project.customer.id, entry.project.customer.name) == (customer, "Example Bakery Ltd")
	assert (entry.activity.id, entry.activity.project_id, entry.activity.number) == (activity, project, "A-9")
	assert entry.begin == datetime(2026, 11, 3, 9, 0, tzinfo=PLUS_ONE)
	assert entry.duration == 5400
	assert entry.description == "Invented wireframes"
	assert entry.tags == ("onsite", "draft")


def test_ids_of_different_kinds_never_coincide():
	# Distinct ranges make a project id passed where an activity id belongs fail loudly in a test.
	fake = FakeKimai()
	ids = [fake.add_user("u"), fake.add_customer("c"), fake.add_activity("a"), fake.add_entry()]
	assert len(set(ids)) == len(ids)


def test_an_activity_of_another_project_is_refused_by_the_builder():
	fake = FakeKimai()
	other = fake.add_project("Other project")
	activity = fake.add_activity("Bound", project=other)
	with pytest.raises(ValueError, match="project"):
		fake.add_entry(project=fake.add_project("Mine"), activity=activity)


def test_break_rounded_duration_zone_and_running_are_served_as_kimai_does():
	fake = FakeKimai()
	with_break = fake.add_entry(minutes=120, break_minutes=30, begin=datetime(2026, 11, 2, 8, 0))
	rounded = fake.add_entry(minutes=50, reported_duration=3600, begin=datetime(2026, 11, 3, 8, 0))
	summer = fake.add_entry(begin=datetime(2026, 6, 1, 8, 0, tzinfo=PLUS_TWO))
	running = fake.add_entry(running=True, begin=datetime(2026, 11, 4, 8, 0))
	raw = {
		item["id"]: item for item in body(call(fake, "GET", "timesheets", {"user": "all", "full": "true"}))
	}
	assert raw[with_break]["break"] == 1800
	# `minutes` is the working time; the break comes on top: 08:00 to 10:30 less 30 minutes is two hours.
	assert raw[with_break]["duration"] == 7200
	assert raw[with_break]["end"] == "2026-11-02T10:30:00+0100"
	assert parse_entry(raw[with_break]).duration == 7200
	assert parse_entry(raw[rounded]).duration_mismatch
	assert raw[summer]["begin"] == "2026-06-01T08:00:00+0200"
	assert raw[running]["end"] is None
	assert parse_entry(raw[running]).running


def test_invented_data_only():
	fake = FakeKimai()
	fake.add_entry()
	text = json.dumps(body(call(fake, "GET", "timesheets", {"user": "all", "full": "true"})))
	assert "@" not in text or "example.com" in text


# --- authentication and permissions ---------------------------------------------------------------------------------


def test_a_wrong_token_gets_an_empty_401_with_the_reason_in_www_authenticate():
	response = call(FakeKimai(), "GET", "version", token="not-the-token")
	assert response.status == 401
	assert response.body == b""
	assert 'error="invalid_token"' in response.headers["www-authenticate"]


def test_no_token_gets_a_401_as_json():
	response = call(FakeKimai(), "GET", "version", token=None)
	assert (response.status, body(response)) == (401, {"message": "Unauthorized", "code": 401})


def test_without_api_access_every_route_is_forbidden():
	fake = FakeKimai()
	fake.revoke("api_access")
	for path in ("version", "ping", "timesheets"):
		response = call(fake, "GET", path)
		assert (response.status, body(response)) == (403, {"code": 403, "message": "Forbidden"})
	assert failure(fake.client().version).code is ErrorCode.PERMISSION_MISSING


def test_the_client_names_a_wrong_token():
	fake = FakeKimai()
	client = KimaiClient(BASE_URL, "invented-wrong-token", transport=fake.transport())
	assert failure(client.version).code is ErrorCode.TOKEN_REFUSED


def test_default_permissions_read_everything_and_move_the_export_mark_both_ways():
	assert {
		"api_access",
		"view_own_timesheet",
		"view_other_timesheet",
		"edit_export_own_timesheet",
		"edit_export_other_timesheet",
		"edit_exported_timesheet",
	} <= DEFAULT_PERMISSIONS
	assert FakeKimai().permissions == set(DEFAULT_PERMISSIONS)


def test_revoking_an_unknown_permission_is_a_mistake_in_the_test():
	with pytest.raises(KeyError):
		FakeKimai().revoke("no_such_permission")


# --- status routes ---------------------------------------------------------------------------------------------------


def test_version_through_the_client():
	version = FakeKimai().client().version()
	assert (version.version, version.version_id) == ("2.74.0", 27400)
	assert "2.74.0" in version.copyright


def test_ping_answers_pong():
	response = call(FakeKimai(), "GET", "ping")
	assert (response.status, body(response)) == (200, {"message": "pong"})


def test_an_unknown_route_is_404_and_a_wrong_method_405():
	fake = FakeKimai()
	assert call(fake, "GET", "nothing-here").status == 404
	assert call(fake, "GET", "timesheets/abc").status == 404
	assert call(fake, "DELETE", "version").status == 405


def test_a_request_to_another_address_never_reaches_the_fake():
	fake = FakeKimai()
	client = KimaiClient("https://elsewhere.example.com", TOKEN, transport=fake.transport())
	assert failure(client.version).code is ErrorCode.UNREACHABLE


# --- the list of time entries ----------------------------------------------------------------------------------------


def test_all_pages_give_back_exactly_the_billable_stopped_unexported_entries():
	fake = FakeKimai()
	wanted = {fake.add_entry() for _ in range(7)}
	fake.add_entry(running=True)
	fake.add_entry(billable=False)
	fake.add_entry(exported=True)
	entries = fetch_all(fake, TimesheetQuery(size=3))
	assert [entry.id for entry in entries] == sorted(wanted)
	assert len(fake.requests) == 3


def test_paging_headers_and_defaults():
	fake = FakeKimai()
	for _ in range(60):
		fake.add_entry()
	response = call(fake, "GET", "timesheets", {"user": "all"})
	assert response.status == 200
	assert response.headers["content-type"] == "application/json"
	assert {
		name: response.headers[name] for name in ("x-page", "x-total-count", "x-total-pages", "x-per-page")
	} == {
		"x-page": "1",
		"x-total-count": "60",
		"x-total-pages": "2",
		"x-per-page": "50",
	}
	assert len(body(response)) == 50


@pytest.mark.parametrize(("size", "per_page"), [("0", "50"), ("501", "500"), ("500", "500"), ("7", "7")])
def test_the_page_size_is_capped(size, per_page):
	fake = FakeKimai()
	fake.add_entry()
	assert call(fake, "GET", "timesheets", {"user": "all", "size": size}).headers["x-per-page"] == per_page


def test_an_empty_result_still_has_one_page():
	response = call(FakeKimai(), "GET", "timesheets", {"user": "all"})
	assert (response.headers["x-total-count"], response.headers["x-total-pages"], body(response)) == (
		"0",
		"1",
		[],
	)


def test_a_page_past_the_end_is_404():
	fake = FakeKimai()
	fake.add_entry()
	response = call(fake, "GET", "timesheets", {"user": "all", "page": "2"})
	assert (response.status, body(response)) == (404, {"code": 404, "message": "Not Found"})


@pytest.mark.parametrize(
	"query",
	[
		{"size": "-1"},
		{"page": "x"},
		{"user": "everyone"},
		{"active": "yes"},
		{"exported": "2"},
		{"billable": "true"},
		{"full": "yes"},
		{"orderBy": "name"},
		{"order": "asc"},
		{"begin": "2026-11-03"},
		{"end": "2026-11-03T09:00:00+01:00"},
		{"modified_after": "2026-11-03 09:00:00"},
	],
)
def test_a_parameter_out_of_its_requirement_is_400(query):
	fake = FakeKimai()
	response = call(fake, "GET", "timesheets", query)
	assert response.status == 400
	assert "x-page" not in response.headers


def test_ids_without_full_and_objects_with_full():
	fake = FakeKimai()
	entry_id = fake.add_entry()
	entry = fake.entry(entry_id)
	(plain,) = body(call(fake, "GET", "timesheets", {"user": "all"}))
	assert (plain["user"], plain["project"], plain["activity"]) == (entry.user, entry.project, entry.activity)
	for flag in ("1", "true"):
		(full,) = body(call(fake, "GET", "timesheets", {"user": "all", "full": flag}))
		assert full["project"]["customer"]["id"] == fake.project(entry.project).customer
	for flag in ("0", "false"):
		(again,) = body(call(fake, "GET", "timesheets", {"user": "all", "full": flag}))
		assert again["project"] == entry.project


def test_without_user_only_the_api_users_own_entries_are_listed():
	fake = FakeKimai()
	own = fake.add_entry(user=fake.api_user)
	other = fake.add_entry()
	assert listed_ids(fake, {}) == [own]
	assert sorted(listed_ids(fake, {"user": "all"})) == [own, other]
	assert listed_ids(fake, {"user": str(fake.entry(other).user)}) == [other]


def test_without_view_other_timesheet_user_all_silently_shows_only_own_entries():
	fake = FakeKimai()
	own = fake.add_entry(user=fake.api_user)
	fake.add_entry()
	fake.revoke("view_other_timesheet")
	assert [entry.id for entry in fetch_all(fake)] == [own]
	fake.revoke("view_own_timesheet")
	assert call(fake, "GET", "timesheets", {"user": "all"}).status == 403


def test_the_filters_active_exported_billable():
	fake = FakeKimai()
	plain = fake.add_entry()
	running = fake.add_entry(running=True)
	exported = fake.add_entry(exported=True)
	free = fake.add_entry(billable=False)

	def ids(**flags):
		query = {"user": "all", **flags}
		return sorted(item["id"] for item in body(call(fake, "GET", "timesheets", query)))

	assert ids() == sorted([plain, running, exported, free])
	assert ids(active="1") == [running]
	assert ids(active="0") == sorted([plain, exported, free])
	assert ids(exported="1") == [exported]
	assert ids(exported="0") == sorted([plain, running, free])
	assert ids(billable="0") == [free]
	assert ids(billable="1") == sorted([plain, running, exported])
	assert ids(active="0", exported="0", billable="1") == [plain]


def test_begin_and_end_bound_the_start_in_the_zone_of_the_api_user():
	fake = FakeKimai(api_user_zone=PLUS_ONE)
	early = fake.add_entry(begin=datetime(2026, 11, 2, 23, 30, tzinfo=PLUS_ONE))
	inside = fake.add_entry(begin=datetime(2026, 11, 3, 0, 30, tzinfo=PLUS_TWO))  # 23:30 +0100 on the 2nd
	late = fake.add_entry(begin=datetime(2026, 11, 3, 9, 0, tzinfo=PLUS_ONE))
	query = TimesheetQuery(begin=datetime(2026, 11, 2, 23, 30), end=datetime(2026, 11, 3, 9, 0))
	assert sorted(entry.id for entry in fetch_all(fake, query)) == sorted([early, inside, late])
	query = TimesheetQuery(begin=datetime(2026, 11, 2, 23, 31), end=datetime(2026, 11, 3, 8, 59, 59))
	assert fetch_all(fake, query) == []


def test_modified_after_compares_in_utc_and_includes_the_moment():
	fake = FakeKimai()
	fake.now = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
	old = fake.add_entry()
	fake.now = datetime(2026, 11, 25, 10, 0, tzinfo=UTC)
	new = fake.add_entry()
	query = TimesheetQuery(modified_after=datetime(2026, 11, 25, 11, 0, tzinfo=PLUS_ONE))
	assert [entry.id for entry in fetch_all(fake, query)] == [new]
	fake.now = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
	fake.update_entry(old, description="Changed later")
	assert sorted(entry.id for entry in fetch_all(fake, query)) == sorted([old, new])


def test_the_default_order_is_begin_descending_and_order_by_id_works():
	fake = FakeKimai()
	later = fake.add_entry(begin=datetime(2026, 11, 5, 9, 0))
	earlier = fake.add_entry(begin=datetime(2026, 11, 4, 9, 0))
	assert listed_ids(fake, {"user": "all"}) == [later, earlier]
	assert listed_ids(fake, {"user": "all", "orderBy": "begin", "order": "ASC"}) == [earlier, later]
	assert listed_ids(fake, {"user": "all", "orderBy": "id", "order": "ASC"}) == [later, earlier]
	assert listed_ids(fake, {"user": "all", "orderBy": "id", "order": "DESC"}) == [earlier, later]


def test_kimai_datetime_format_has_an_offset_without_colon():
	fake = FakeKimai()
	fake.add_entry(begin=datetime(2026, 11, 3, 9, 0), minutes=30)
	(item,) = body(call(fake, "GET", "timesheets", {"user": "all"}))
	assert (item["begin"], item["end"]) == ("2026-11-03T09:00:00+0100", "2026-11-03T09:30:00+0100")


# --- one entry and the export mark -----------------------------------------------------------------------------------


def test_get_one_entry_with_ids():
	fake = FakeKimai()
	entry_id = fake.add_entry()
	response = call(fake, "GET", f"timesheets/{entry_id}")
	assert response.status == 200
	data = body(response)
	assert data["id"] == entry_id
	assert data["project"] == fake.entry(entry_id).project
	assert "x-page" not in response.headers


def test_get_an_unknown_entry_is_404_and_another_users_entry_needs_view_other():
	fake = FakeKimai()
	entry_id = fake.add_entry()
	assert call(fake, "GET", "timesheets/999999").status == 404
	fake.revoke("view_other_timesheet")
	assert call(fake, "GET", f"timesheets/{entry_id}").status == 403
	own = fake.add_entry(user=fake.api_user)
	assert call(fake, "GET", f"timesheets/{own}").status == 200


def test_the_export_route_toggles_the_mark():
	fake = FakeKimai()
	entry_id = fake.add_entry()
	fake.now = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
	first = call(fake, "PATCH", f"timesheets/{entry_id}/export")
	assert (first.status, body(first)["exported"]) == (200, True)
	assert fake.entry(entry_id).exported
	assert fake.entry(entry_id).modified_at == fake.now
	second = call(fake, "PATCH", f"timesheets/{entry_id}/export")
	assert body(second)["exported"] is False
	assert not fake.entry(entry_id).exported


def test_taking_the_mark_back_needs_edit_exported_timesheet():
	fake = FakeKimai()
	entry_id = fake.add_entry(exported=True)
	fake.revoke("edit_exported_timesheet")
	response = call(fake, "PATCH", f"timesheets/{entry_id}/export")
	assert (response.status, body(response)) == (403, {"code": 403, "message": "Forbidden"})
	assert fake.entry(entry_id).exported
	unmarked = fake.add_entry()
	assert body(call(fake, "PATCH", f"timesheets/{unmarked}/export"))["exported"] is True


def test_setting_the_mark_needs_edit_export_for_the_owner_of_the_entry():
	fake = FakeKimai()
	other = fake.add_entry()
	own = fake.add_entry(user=fake.api_user)
	fake.revoke("edit_export_other_timesheet")
	assert call(fake, "PATCH", f"timesheets/{other}/export").status == 403
	assert call(fake, "PATCH", f"timesheets/{own}/export").status == 200
	fake.revoke("edit_export_own_timesheet")
	assert call(fake, "PATCH", f"timesheets/{own}/export").status == 403


def test_export_of_an_unknown_entry_is_404():
	response = call(FakeKimai(), "PATCH", "timesheets/424242/export")
	assert (response.status, body(response)) == (404, {"code": 404, "message": "Not Found"})


# --- faults ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("code", [ErrorCode.UNREACHABLE, ErrorCode.TIMEOUT, ErrorCode.TLS])
def test_the_next_request_fails_without_an_answer(code):
	fake = FakeKimai()
	fake.fail_next(code)
	assert failure(fake.client().version).code is code
	assert fake.client().version().version == "2.74.0"


@pytest.mark.parametrize(
	("status", "code"),
	[(500, ErrorCode.SERVER_ERROR), (503, ErrorCode.SERVER_ERROR), (418, ErrorCode.UNEXPECTED_STATUS)],
)
def test_the_next_request_gets_a_given_status(status, code):
	fake = FakeKimai()
	fake.add_entry()
	fake.answer_next(status)
	error = failure(lambda: fetch_all(fake))
	assert (error.code, error.status) == (code, status)
	assert len(fetch_all(fake)) == 1


def test_a_page_that_lies_about_its_headers_fails_the_fetch():
	fake = FakeKimai()
	for _ in range(4):
		fake.add_entry()
	fake.lie_on_page(2, {"x-total-count": "3"})
	error = failure(lambda: fetch_all(fake, TimesheetQuery(size=2)))
	assert error.code is ErrorCode.PAGING_INCONSISTENT


def test_an_entry_that_changes_between_two_pages_fails_the_fetch():
	fake = FakeKimai()
	first = fake.add_entry()
	for _ in range(3):
		fake.add_entry()
	fake.change_before_page(2, first, billable=False)
	error = failure(lambda: fetch_all(fake, TimesheetQuery(size=2)))
	assert error.code is ErrorCode.PAGING_INCONSISTENT
	assert not fake.entry(first).billable


def test_someone_else_races_the_toggle():
	fake = FakeKimai()
	entry_id = fake.add_entry()
	fake.race_next_toggle()
	response = call(fake, "PATCH", f"timesheets/{entry_id}/export")
	# Someone set the mark just before; this toggle takes it back again.
	assert body(response)["exported"] is False
	assert not fake.entry(entry_id).exported
	assert body(call(fake, "PATCH", f"timesheets/{entry_id}/export"))["exported"] is True


def test_faults_are_used_once():
	fake = FakeKimai()
	fake.answer_next(500)
	assert call(fake, "GET", "ping").status == 500
	assert call(fake, "GET", "ping").status == 200


# --- the request log -------------------------------------------------------------------------------------------------


def test_the_log_records_method_path_and_query_but_never_the_token():
	fake = FakeKimai()
	fake.add_entry()
	fetch_all(fake)
	call(fake, "GET", "version", token="invented-other-token")
	call(fake, "PATCH", "timesheets/1000/export")
	first = fake.requests[0]
	assert isinstance(first, LoggedRequest)
	assert (first.method, first.path) == ("GET", "/api/timesheets")
	assert first.params["user"] == "all"
	assert first.params["orderBy"] == "id"
	assert [(item.method, item.path) for item in fake.requests[1:]] == [
		("GET", "/api/version"),
		("PATCH", "/api/timesheets/1000/export"),
	]
	logged = repr(fake.requests)
	assert TOKEN not in logged
	assert "invented-other-token" not in logged
	assert "Authorization" not in logged and "Bearer" not in logged


def test_the_fake_does_not_show_its_token_in_repr():
	assert TOKEN not in repr(FakeKimai())
