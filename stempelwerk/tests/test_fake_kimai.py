"""The fake Kimai every later test relies on, proven against the real client and the real parser.

No bench and no socket: the fake is plugged into `KimaiClient` as its transport. Each test here checks one answer of
Kimai 2.74.0 the fake claims to give; the Kimai source lines behind each one are named in fake_kimai.py.
"""

import dataclasses
import json
import urllib.parse
from datetime import UTC, date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from stempelwerk.kimai.client import (
	ErrorCode,
	KimaiClient,
	KimaiError,
	Request,
	TimesheetQuery,
	TransportError,
)
from stempelwerk.kimai.records import parse_entry, parse_page
from stempelwerk.tests.fake_kimai import (
	BASE_URL,
	DEFAULT_PERMISSIONS,
	NAME_MAX,
	SYNC_PERMISSIONS,
	TOKEN,
	FakeKimai,
	FakeKimaiNetwork,
	LoggedRequest,
	NetworkRequest,
)

PLUS_ONE = timezone(timedelta(hours=1))
PLUS_TWO = timezone(timedelta(hours=2))


def call(
	fake: FakeKimai,
	method: str,
	path: str,
	query: dict | None = None,
	*,
	token: str | None = TOKEN,
	payload: object = None,
	raw: bytes | None = None,
):
	"""One raw request to the fake, for routes the client does not cover yet and for the exact answer bytes."""
	url = f"{BASE_URL}/api/{path}"
	if query:
		url += "?" + urllib.parse.urlencode(query)
	headers = {"Accept": "application/json"}
	if token is not None:
		headers["Authorization"] = f"Bearer {token}"
	if payload is not None:
		raw = json.dumps(payload).encode()
	if raw is not None:
		headers["Content-Type"] = "application/json"
	return fake.transport()(Request(method=method, url=url, headers=headers, body=raw))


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


# --- customers, projects and activities ------------------------------------------------------------------------------

KINDS = {"customers": "customer", "projects": "project", "activities": "activity"}


def syncing() -> FakeKimai:
	"""A fake whose API user may create and change master data, as the sync needs it."""
	return FakeKimai(permissions=DEFAULT_PERMISSIONS | SYNC_PERMISSIONS)


def names(response) -> list[str]:
	return [row["name"] for row in body(response)]


def failed_fields(response) -> dict[str, list[str]]:
	"""The fields a refused form names with their messages."""
	assert response.status == 400
	answer = body(response)
	assert (answer["code"], answer["message"]) == (400, "Validation Failed")
	return {name: field["errors"] for name, field in answer["errors"]["children"].items() if field}


def test_the_sync_permissions_are_create_and_edit_per_kind_and_no_delete():
	assert {f"{verb}_{kind}" for verb in ("create", "edit") for kind in KINDS.values()} == SYNC_PERMISSIONS
	assert not SYNC_PERMISSIONS & DEFAULT_PERMISSIONS
	assert [
		permission for permission in SYNC_PERMISSIONS | DEFAULT_PERMISSIONS if "delete" in permission
	] == []


@pytest.mark.parametrize("path", KINDS)
def test_a_list_needs_the_api_and_nothing_else(path):
	fake = FakeKimai()
	assert (call(fake, "GET", path).status, body(call(fake, "GET", path))) == (200, [])
	fake.revoke("api_access")
	assert call(fake, "GET", path).status == 403
	assert call(FakeKimai(), "GET", path, token=None).status == 401


def test_a_list_holds_every_visible_record_by_name_without_paging_headers():
	fake = FakeKimai()
	second = fake.add_customer("beta Example Ltd")
	first = fake.add_customer("Alpha Example Ltd")
	fake.add_customer("Hidden Example Ltd", visible=False)

	response = call(fake, "GET", "customers")

	assert [row["id"] for row in body(response)] == [first, second]
	assert not {"x-page", "x-total-count", "x-total-pages", "x-per-page"} & set(response.headers)
	assert body(response)[0] == {
		"id": first,
		"name": "Alpha Example Ltd",
		"number": None,
		"comment": None,
		"visible": True,
		"billable": True,
		"color": None,
		"metaFields": [],
		"teams": [],
	}


def test_visible_chooses_the_visible_the_hidden_or_both():
	fake = FakeKimai()
	fake.add_activity("Shown Activity")
	fake.add_activity("Hidden Activity", visible=False)

	assert names(call(fake, "GET", "activities", {"visible": 1})) == ["Shown Activity"]
	assert names(call(fake, "GET", "activities", {"visible": 2})) == ["Hidden Activity"]
	assert names(call(fake, "GET", "activities", {"visible": 3})) == ["Hidden Activity", "Shown Activity"]
	assert call(fake, "GET", "activities", {"visible": 0}).status == 400
	assert call(fake, "GET", "activities", {"visible": "all"}).status == 400


def test_a_project_is_listed_only_while_its_customer_is_visible_unless_both_are_asked_for():
	fake = FakeKimai()
	hidden_customer = fake.add_customer("Hidden Example Ltd", visible=False)
	fake.add_project("Project Of A Hidden Customer", customer=hidden_customer)
	fake.add_project("Hidden Project Of A Hidden Customer", customer=hidden_customer, visible=False)
	shown = fake.add_project("Shown Project")
	fake.add_project("Hidden Project", visible=False)

	assert names(call(fake, "GET", "projects")) == ["Shown Project"]
	assert names(call(fake, "GET", "projects", {"visible": 2})) == ["Hidden Project"]
	assert len(body(call(fake, "GET", "projects", {"visible": 3, "ignoreDates": 1}))) == 4
	row = body(call(fake, "GET", "projects"))[0]
	assert (row["id"], row["customer"], row["parentTitle"]) == (
		shown,
		fake.project(shown).customer,
		"Example Customer Ltd",
	)
	assert row["globalActivities"] is True


def test_an_activity_of_a_project_is_listed_only_while_project_and_customer_are_visible():
	fake = FakeKimai()
	hidden_project = fake.add_project("Hidden Project", visible=False)
	hidden_customer = fake.add_customer("Hidden Example Ltd", visible=False)
	orphaned = fake.add_project("Project Of A Hidden Customer", customer=hidden_customer)
	shown_project = fake.add_project("Shown Project")
	fake.add_activity("In A Hidden Project", project=hidden_project)
	fake.add_activity("Under A Hidden Customer", project=orphaned)
	bound = fake.add_activity("In A Shown Project", project=shown_project)
	free = fake.add_activity("Global Activity")

	rows = body(call(fake, "GET", "activities"))

	assert [(row["id"], row["project"], row["parentTitle"]) for row in rows] == [
		(free, None, None),
		(bound, shown_project, "Shown Project"),
	]
	assert len(body(call(fake, "GET", "activities", {"visible": 3}))) == 4


def test_the_list_of_activities_holds_the_global_ones_alone_when_globals_asks_for_them():
	"""`globals` leaves the activities without a project (src/API/ActivityController.php:84 and 96-99,
	src/Repository/ActivityRepository.php:307-308 at 2.74.0); only "1" and "true" switch it on."""
	fake = FakeKimai()
	project = fake.add_project("Shown Project")
	fake.add_activity("In A Shown Project", project=project)
	free = fake.add_activity("Global Activity")
	hidden = fake.add_activity("Hidden Global Activity", visible=False)

	def ids(**query) -> list[int]:
		return [row["id"] for row in body(call(fake, "GET", "activities", {"orderBy": "id", **query}))]

	assert ids(globals=1) == ids(globals="true") == [free]
	assert ids(globals=1, visible=3) == [free, hidden]
	assert ids(globals=1, visible=2) == [hidden]
	assert len(ids(globals=0)) == len(ids(globals="false")) == len(ids()) == 2
	assert call(fake, "GET", "activities", {"globals": "yes"}).status == 400
	with pytest.raises(NotImplementedError, match="'globals' of GET /api/customers"):
		call(fake, "GET", "customers", {"globals": 1})


def test_a_project_takes_only_a_visible_customer_unless_it_has_the_hidden_one_already():
	"""The customers a project may choose from are the visible ones; a hidden one is a choice only for the project
	that has it already (src/Form/ProjectEditForm.php:41-48 and 113-116,
	src/Repository/CustomerRepository.php:147-156 at 2.74.0)."""
	fake = syncing()
	shown = fake.add_customer("Shown Example Ltd")
	hidden = fake.add_customer("Hidden Example Ltd", visible=False)
	own = fake.add_project("Project Of The Hidden Customer", customer=hidden)
	other = fake.add_project("Project Of The Shown Customer", customer=shown)

	created = call(fake, "POST", "projects", payload={"name": "New Example Project", "customer": hidden})
	moved = call(fake, "PATCH", f"projects/{other}", payload={"customer": hidden})
	kept = call(
		fake, "PATCH", f"projects/{own}", payload={"name": "Renamed Example Project", "customer": hidden}
	)

	assert failed_fields(created) == {"customer": ["The selected choice is invalid."]}
	assert failed_fields(moved) == {"customer": ["The selected choice is invalid."]}
	assert (kept.status, fake.project(own).name) == (200, "Renamed Example Project")
	assert (len(fake.projects), fake.project(other).customer) == (2, shown)


def test_a_list_orders_by_name_or_id_in_either_direction():
	fake = FakeKimai()
	late = fake.add_customer("Alpha Example Ltd")
	early = fake.add_customer("Beta Example Ltd")
	assert late < early

	def ids(**query) -> list[int]:
		return [row["id"] for row in body(call(fake, "GET", "customers", query))]

	assert ids() == ids(orderBy="name", order="ASC") == [late, early]
	assert ids(order="DESC") == [early, late]
	assert ids(orderBy="id", order="DESC") == [early, late]
	assert call(fake, "GET", "customers", {"orderBy": "number"}).status == 400
	assert call(fake, "GET", "customers", {"order": "down"}).status == 400


def test_a_list_is_paged_once_page_or_size_is_named():
	fake = FakeKimai()
	for number in range(5):
		fake.add_customer(f"Example Customer {number}")

	first = call(fake, "GET", "customers", {"size": 2})
	last = call(fake, "GET", "customers", {"page": 3, "size": 2})

	assert names(first) == ["Example Customer 0", "Example Customer 1"]
	assert names(last) == ["Example Customer 4"]
	assert {
		name: first.headers[name] for name in ("x-page", "x-total-count", "x-total-pages", "x-per-page")
	} == {
		"x-page": "1",
		"x-total-count": "5",
		"x-total-pages": "3",
		"x-per-page": "2",
	}
	assert call(fake, "GET", "customers", {"page": 4, "size": 2}).status == 404
	assert call(fake, "GET", "customers", {"page": 0}).status == 404
	assert call(fake, "GET", "customers", {"page": 1}).headers["x-per-page"] == "50"
	assert call(fake, "GET", "customers", {"size": 0}).headers["x-per-page"] == "50"
	assert call(fake, "GET", "customers", {"size": 9999}).headers["x-per-page"] == "500"
	assert call(fake, "GET", "customers", {"size": "many"}).status == 400


def test_a_list_parameter_the_fake_does_not_model_fails_loudly():
	fake = FakeKimai()
	with pytest.raises(NotImplementedError, match="'term' of GET /api/customers"):
		call(fake, "GET", "customers", {"term": "Example"})
	with pytest.raises(NotImplementedError, match="'full' of GET /api/projects"):
		call(fake, "GET", "projects", {"full": 1})
	assert call(fake, "GET", "customers", {"full": 1}).status == 200
	assert call(fake, "GET", "customers", {"full": 2}).status == 400


@pytest.mark.parametrize(("path", "kind"), KINDS.items())
def test_creating_needs_the_create_permission_of_the_kind(path, kind):
	fake = syncing()
	parent = fake.add_customer("Example Parent Ltd")
	payload = {"name": "Created Example", **({"customer": parent} if kind == "project" else {})}
	fake.revoke(f"create_{kind}")

	assert call(fake, "POST", path, payload=payload).status == 403
	fake.grant(f"create_{kind}")
	created = call(fake, "POST", path, payload=payload)

	assert created.status == 200
	assert (body(created)["name"], body(created)["visible"]) == ("Created Example", True)
	assert "Created Example" in names(call(fake, "GET", path))


def test_a_created_record_gets_the_next_id_and_can_be_created_hidden():
	fake = syncing()
	existing = fake.add_customer("Existing Example Ltd")

	created = body(
		call(fake, "POST", "customers", payload={"name": " Created Example Ltd ", "visible": False})
	)

	assert created["id"] == existing + 1
	assert fake.customer(created["id"]).name == "Created Example Ltd"
	assert fake.customer(created["id"]).visible is False


@pytest.mark.parametrize("path", KINDS)
@pytest.mark.parametrize(
	("name", "message"),
	[
		(None, "This value should not be blank."),
		("", "This value should not be blank."),
		("   ", "This value should not be blank."),
		(12, "This value should not be blank."),
		("A", "This value is too short. It should have 2 characters or more."),
		(" A ", "This value is too short. It should have 2 characters or more."),
		("A" * (NAME_MAX + 1), "This value is too long. It should have 150 characters or less."),
		("Example <b>", 'These characters are not allowed: < > " ='),
		('Example "Ltd"', 'These characters are not allowed: < > " ='),
		("=Example", 'These characters are not allowed: < > " ='),
	],
)
def test_a_name_outside_the_rules_is_refused_and_nothing_is_created(path, name, message):
	fake = syncing()
	parent = fake.add_customer("Example Parent Ltd")
	payload = {"name": name, "customer": parent} if path == "projects" else {"name": name}

	refused = call(fake, "POST", path, payload=payload)

	assert failed_fields(refused) == {"name": [message]}
	assert "errors" not in body(refused)["errors"]
	assert len(fake.customers) == 1 and not fake.projects and not fake.activities


@pytest.mark.parametrize("path", KINDS)
@pytest.mark.parametrize("name", ["Ab", "A" * NAME_MAX, "Müller & Söhne GmbH", "Example's (West) / 2026"])
def test_a_name_of_two_to_150_characters_is_accepted(path, name):
	fake = syncing()
	parent = fake.add_customer("Example Parent Ltd")
	payload = {"name": name, "customer": parent} if path == "projects" else {"name": name}

	assert body(call(fake, "POST", path, payload=payload))["name"] == name


def test_a_request_without_a_name_is_refused_as_blank():
	fake = syncing()
	assert failed_fields(call(fake, "POST", "customers", payload={})) == {
		"name": ["This value should not be blank."]
	}
	assert failed_fields(call(fake, "POST", "customers")) == {"name": ["This value should not be blank."]}


@pytest.mark.parametrize("raw", [b"not json", b"[]", b'"name"', b"12"])
def test_a_body_that_is_no_json_object_is_refused(raw):
	fake = syncing()
	assert call(fake, "POST", "customers", raw=raw).status == 400
	assert not fake.customers


def test_a_project_needs_a_customer_that_exists():
	fake = syncing()
	customer = fake.add_customer("Example Parent Ltd")

	assert failed_fields(call(fake, "POST", "projects", payload={"name": "Example Project"})) == {
		"customer": ["This value should not be null."]
	}
	for missing in (None, ""):
		refused = call(fake, "POST", "projects", payload={"name": "Example Project", "customer": missing})
		assert failed_fields(refused) == {"customer": ["This value should not be null."]}
	for unknown in (987654, "987654", "abc", 1.5, True, [customer]):
		refused = call(fake, "POST", "projects", payload={"name": "Example Project", "customer": unknown})
		assert failed_fields(refused) == {"customer": ["The selected choice is invalid."]}
	assert failed_fields(call(fake, "POST", "projects", payload={"customer": 987654})) == {
		"name": ["This value should not be blank."],
		"customer": ["The selected choice is invalid."],
	}
	assert not fake.projects

	for known in (customer, str(customer)):
		created = body(
			call(fake, "POST", "projects", payload={"name": f"Example {known!r}", "customer": known})
		)
		assert (created["customer"], created["parentTitle"]) == (customer, "Example Parent Ltd")


def test_an_activity_is_global_without_a_project_and_bound_with_one():
	fake = syncing()
	project = fake.add_project("Example Project")

	free = body(call(fake, "POST", "activities", payload={"name": "Global Example"}))
	also_free = body(
		call(fake, "POST", "activities", payload={"name": "Global Example Two", "project": None})
	)
	bound = body(call(fake, "POST", "activities", payload={"name": "Bound Example", "project": project}))
	refused = call(fake, "POST", "activities", payload={"name": "Lost Example", "project": 987654})

	assert (free["project"], also_free["project"], bound["project"]) == (None, None, project)
	assert bound["parentTitle"] == "Example Project"
	assert failed_fields(refused) == {"project": ["The selected choice is invalid."]}
	assert len(fake.activities) == 3


@pytest.mark.parametrize(("path", "kind"), KINDS.items())
def test_changing_needs_the_edit_permission_of_the_kind_and_an_existing_record(path, kind):
	fake = syncing()
	record = {
		"customer": fake.add_customer,
		"project": fake.add_project,
		"activity": fake.add_activity,
	}[kind]("Example Before")
	fake.revoke(f"edit_{kind}")

	assert call(fake, "PATCH", f"{path}/{record}", payload={"name": "Example After"}).status == 403
	assert call(fake, "PATCH", f"{path}/987654", payload={"name": "Example After"}).status == 404
	fake.grant(f"edit_{kind}")
	changed = call(fake, "PATCH", f"{path}/{record}", payload={"name": "Example After"})

	assert (changed.status, body(changed)["id"], body(changed)["name"]) == (200, record, "Example After")
	assert call(fake, "PATCH", f"{path}/987654", payload={"name": "Example After"}).status == 404
	assert call(fake, "PUT", f"{path}/{record}", payload={"name": "Example After"}).status == 405
	assert call(fake, "PATCH", path, payload={"name": "Example After"}).status == 405


def test_a_change_touches_only_the_fields_it_names():
	fake = syncing()
	customer = fake.add_customer("Example Parent Ltd")
	other = fake.add_customer("Example Other Ltd")
	project = fake.add_project("Example Project", customer=customer)

	hidden = body(call(fake, "PATCH", f"projects/{project}", payload={"visible": False}))
	assert (hidden["name"], hidden["visible"], hidden["customer"]) == ("Example Project", False, customer)
	renamed = body(call(fake, "PATCH", f"projects/{project}", payload={"name": "Example Renamed"}))
	assert (renamed["name"], renamed["visible"], renamed["customer"]) == ("Example Renamed", False, customer)
	moved = body(call(fake, "PATCH", f"projects/{project}", payload={"customer": other, "visible": True}))
	assert (moved["name"], moved["visible"], moved["customer"]) == ("Example Renamed", True, other)
	assert body(call(fake, "PATCH", f"projects/{project}", payload={}))["name"] == "Example Renamed"
	assert body(call(fake, "PATCH", f"projects/{project}", payload={"comment": "ignored"}))["comment"] is None


@pytest.mark.parametrize("value", [False, 0, "0", "false", "", None])
def test_visible_reads_these_values_as_hidden(value):
	fake = syncing()
	customer = fake.add_customer("Example Ltd")
	assert body(call(fake, "PATCH", f"customers/{customer}", payload={"visible": value}))["visible"] is False


@pytest.mark.parametrize("value", [True, 1, "1", "true", "yes"])
def test_visible_reads_any_other_value_as_shown(value):
	fake = syncing()
	customer = fake.add_customer("Example Ltd", visible=False)
	assert body(call(fake, "PATCH", f"customers/{customer}", payload={"visible": value}))["visible"] is True


def test_a_refused_change_leaves_the_record_as_it_was():
	fake = syncing()
	customer = fake.add_customer("Example Ltd")
	project = fake.add_project("Example Project", customer=customer)

	assert failed_fields(
		call(fake, "PATCH", f"customers/{customer}", payload={"name": "A", "visible": False})
	) == {"name": ["This value is too short. It should have 2 characters or more."]}
	assert failed_fields(call(fake, "PATCH", f"projects/{project}", payload={"customer": None})) == {
		"customer": ["This value should not be null."]
	}
	assert (fake.customer(customer).name, fake.customer(customer).visible) == ("Example Ltd", True)
	assert fake.project(project).customer == customer


def test_a_field_of_another_form_is_refused_as_an_extra_field():
	fake = syncing()
	customer = fake.add_customer("Example Ltd")
	project = fake.add_project("Example Project", customer=customer)
	free = fake.add_activity("Global Example")
	bound = fake.add_activity("Bound Example", project=project)

	for path, payload in (
		(f"customers/{customer}", {"customer": customer}),
		(f"customers/{customer}", {"project": project}),
		(f"projects/{project}", {"project": project}),
		(f"activities/{bound}", {"customer": customer}),
		# An existing global activity has no project field any more.
		(f"activities/{free}", {"project": project}),
	):
		refused = call(fake, "PATCH", path, payload=payload)
		assert refused.status == 400, path
		assert body(refused)["errors"]["errors"] == ["This form should not contain extra fields."]
		assert failed_fields(refused) == {}
	assert fake.activity(free).project is None
	assert body(call(fake, "PATCH", f"activities/{bound}", payload={"project": None}))["project"] is None


def test_a_field_the_fake_does_not_model_fails_loudly():
	fake = syncing()
	with pytest.raises(NotImplementedError, match="'country' of a customer"):
		call(fake, "POST", "customers", payload={"name": "Example Ltd", "country": "DE"})


@pytest.mark.parametrize(("path", "kind"), KINDS.items())
def test_one_record_is_read_with_the_view_permission_of_the_kind(path, kind):
	fake = FakeKimai()
	record = {
		"customer": fake.add_customer,
		"project": fake.add_project,
		"activity": fake.add_activity,
	}[kind]("Example Record")

	assert call(fake, "GET", f"{path}/{record}").status == 403
	fake.grant(f"view_{kind}")
	assert body(call(fake, "GET", f"{path}/{record}"))["name"] == "Example Record"
	assert call(fake, "GET", f"{path}/987654").status == 404


@pytest.mark.parametrize(("path", "kind"), KINDS.items())
def test_a_delete_needs_the_delete_permission_which_the_sync_does_not_hold(path, kind):
	fake = syncing()
	record = {
		"customer": fake.add_customer,
		"project": fake.add_project,
		"activity": fake.add_activity,
	}[kind]("Example Record")

	assert call(fake, "DELETE", f"{path}/{record}").status == 403
	assert call(fake, "DELETE", f"{path}/987654").status == 404
	assert call(fake, "DELETE", path).status == 405
	assert record in getattr(fake, path)
	fake.grant(f"delete_{kind}")
	deleted = call(fake, "DELETE", f"{path}/{record}")

	assert (deleted.status, deleted.body, dict(deleted.headers)) == (204, b"", {})
	assert record not in getattr(fake, path)
	assert call(fake, "DELETE", f"{path}/{record}").status == 404


def test_a_deleted_customer_takes_its_projects_their_activities_and_their_entries_along():
	fake = FakeKimai(
		permissions=DEFAULT_PERMISSIONS | {"delete_customer", "delete_project", "delete_activity"}
	)
	customer = fake.add_customer("Doomed Example Ltd")
	project = fake.add_project("Doomed Project", customer=customer)
	bound = fake.add_activity("Doomed Activity", project=project)
	free = fake.add_activity("Global Activity")
	kept_project = fake.add_project("Kept Project")
	doomed = [fake.add_entry(project=project, activity=bound), fake.add_entry(project=project, activity=free)]
	kept = fake.add_entry(project=kept_project, activity=free)

	assert call(fake, "DELETE", f"customers/{customer}").status == 204

	assert (customer in fake.customers, project in fake.projects, bound in fake.activities) == (False,) * 3
	assert list(fake.entries) == [kept]
	assert doomed[0] not in fake.entries
	assert call(fake, "DELETE", f"activities/{free}").status == 204
	assert not fake.entries and kept_project in fake.projects
	second = fake.add_entry(project=kept_project, activity=fake.add_activity("Another Global Activity"))
	assert call(fake, "DELETE", f"projects/{kept_project}").status == 204
	assert second not in fake.entries


def test_every_request_is_counted_by_method_and_route_whatever_its_answer():
	fake = syncing()
	customer = fake.add_customer("Example Ltd")
	entry = fake.add_entry()

	call(fake, "GET", "customers")
	call(fake, "GET", "customers", {"visible": 3})
	call(fake, "PATCH", f"customers/{customer}", payload={"visible": False})
	call(fake, "PATCH", "customers/987654", payload={"visible": False})
	call(fake, "DELETE", f"customers/{customer}")
	call(fake, "DELETE", "customers")
	call(fake, "GET", f"timesheets/{entry}")
	call(fake, "PATCH", f"timesheets/{entry}/export")
	call(fake, "GET", "nothing-here")
	call(fake, "GET", "customers", token="another-invented-token")

	assert fake.counts() == {
		("GET", "/api/customers"): 3,
		("PATCH", "/api/customers/{id}"): 2,
		("DELETE", "/api/customers/{id}"): 1,
		("DELETE", "/api/customers"): 1,
		("GET", "/api/timesheets/{id}"): 1,
		("PATCH", "/api/timesheets/{id}/export"): 1,
		("GET", "/api/nothing-here"): 1,
	}
	assert fake.counts()[("DELETE", "/api/projects/{id}")] == 0
	assert LoggedRequest("GET", "/api/customers/12/rates/3").route == "/api/customers/{id}/rates/{id}"


def test_an_entry_shows_whether_its_project_customer_and_activity_are_visible():
	fake = FakeKimai()
	customer = fake.add_customer("Hidden Example Ltd", visible=False)
	project = fake.add_project("Hidden Project", customer=customer, visible=False)
	activity = fake.add_activity("Hidden Activity", visible=False)
	fake.add_entry(project=project, activity=activity)
	fake.add_entry()

	hidden, shown = sorted(
		body(call(fake, "GET", "timesheets", {"user": "all", "full": "true"})), key=lambda e: e["id"]
	)

	assert (
		hidden["project"]["visible"],
		hidden["project"]["customer"]["visible"],
		hidden["activity"]["visible"],
	) == (False, False, False)
	assert (
		shown["project"]["visible"],
		shown["project"]["customer"]["visible"],
		shown["activity"]["visible"],
	) == (True, True, True)


# --- ids a test chooses -------------------------------------------------------------------------------------------


def test_a_builder_takes_the_id_a_test_chooses_and_counts_on_from_it():
	fake = FakeKimai()

	assert (fake.add_user("jane.doe", id=7), fake.add_user("next.user")) == (7, 8)
	assert (fake.add_customer("Example Bakery Ltd", id=7), fake.add_customer("Next Customer")) == (7, 100)
	assert (fake.add_project("Shop", customer=7, id=700), fake.add_project("Next Project")) == (700, 701)
	assert (fake.add_activity("Design", id=700), fake.add_activity("Next Activity")) == (700, 701)
	assert (fake.add_entry(id=7), fake.add_entry(id=2_000_000), fake.add_entry()) == (7, 2_000_000, 2_000_001)
	assert fake.add_customer("Lower again", id=8) == 8


def test_an_id_that_is_taken_or_no_id_is_refused_by_the_builder():
	fake = FakeKimai()
	fake.add_customer("Example Bakery Ltd", id=7)

	with pytest.raises(ValueError, match="customer 7 exists already"):
		fake.add_customer("Another Example Ltd", id=7)
	with pytest.raises(ValueError, match="positive"):
		fake.add_customer("Another Example Ltd", id=0)
	assert fake.customer(7).name == "Example Bakery Ltd"


def test_the_default_begin_follows_the_order_of_creation_whatever_the_ids():
	fake = FakeKimai()
	ids = [fake.add_entry(), fake.add_entry(id=2_000_000), fake.add_entry(id=7)]

	assert [fake.entry(entry).begin for entry in ids] == [
		datetime(2026, 11, 2, hour, 0, tzinfo=PLUS_ONE) for hour in (8, 10, 12)
	]


# --- one address of its own ---------------------------------------------------------------------------------------

NORTH_URL = "https://north.example.com"
SOUTH_URL = "https://south.example.com:8443/kimai"
NORTH_TOKEN = "invented-north-token-51c7"
SOUTH_TOKEN = "invented-south-token-9e02"


def client_at(transport, address: str, token: str) -> KimaiClient:
	"""The real client as a connection builds it: from an address and a token, not from the instance."""
	return KimaiClient(address, token, transport=transport)


@pytest.mark.parametrize(
	"asked",
	[
		"https://other.example.com:8443/kimai",
		"https://south.example.com/kimai",
		"https://south.example.com:8443",
		"https://south.example.com:8443/kimai2",
		"https://south.example.com:8443/Kimai",
		"http://south.example.com:8443/kimai",
	],
)
def test_an_instance_answers_only_under_its_own_host_port_and_prefix(asked):
	fake = FakeKimai(token=SOUTH_TOKEN, base_url=SOUTH_URL)

	assert client_at(fake.transport(), SOUTH_URL, SOUTH_TOKEN).version().version_id == 27400
	error = failure(client_at(fake.transport(), asked, SOUTH_TOKEN).version)

	assert error.code is ErrorCode.UNREACHABLE
	assert fake.requests == [LoggedRequest("GET", "/api/version")]


@pytest.mark.parametrize(
	("own", "asked"),
	[
		("https://north.example.com/", "https://north.example.com"),
		("https://north.example.com/kimai/api/", "https://north.example.com/kimai"),
		("https://north.example.com", "https://NORTH.example.com:443/"),
		("https://North.example.com:443", "https://north.example.com"),
		("http://localhost", "http://localhost:80"),
	],
)
def test_the_same_address_written_differently_reaches_the_same_instance(own, asked):
	fake = FakeKimai(base_url=own)
	network = FakeKimaiNetwork(fake)

	assert client_at(fake.transport(), asked, TOKEN).version().version_id == 27400
	assert client_at(network.transport(), asked, TOKEN).version().version_id == 27400
	assert network.requests == [NetworkRequest(fake.address, "GET", "/api/version", TOKEN)]


# --- several instances behind one transport -----------------------------------------------------------------------


def two_instances() -> tuple[FakeKimai, FakeKimai, FakeKimaiNetwork]:
	north = FakeKimai(token=NORTH_TOKEN, base_url=NORTH_URL)
	south = FakeKimai(token=SOUTH_TOKEN, base_url=SOUTH_URL)
	return north, south, FakeKimaiNetwork(north, south)


def test_the_network_keeps_identical_ids_of_two_instances_apart():
	north, south, network = two_instances()
	for fake, name in ((north, "North"), (south, "South")):
		user = fake.add_user(f"{name.lower()}.worker", id=7)
		customer = fake.add_customer(f"{name} Example Ltd", id=7)
		project = fake.add_project(f"{name} Project", customer=customer, id=7)
		activity = fake.add_activity(f"{name} Work", id=7)
		fake.add_entry(user=user, project=project, activity=activity, description=f"{name} entry", id=7)

	def read(address, token):
		(page,) = client_at(network.transport(), address, token).timesheet_pages()
		(entry,) = parse_page(page.entries).entries
		assert {entry.id, entry.user.id, entry.project.customer.id, entry.project.id, entry.activity.id} == {
			7
		}
		return (
			entry.user.username,
			entry.project.customer.name,
			entry.project.name,
			entry.activity.name,
			entry.description,
		)

	assert read(NORTH_URL, NORTH_TOKEN) == (
		"north.worker",
		"North Example Ltd",
		"North Project",
		"North Work",
		"North entry",
	)
	assert read(SOUTH_URL, SOUTH_TOKEN) == (
		"south.worker",
		"South Example Ltd",
		"South Project",
		"South Work",
		"South entry",
	)

	client_at(network.transport(), SOUTH_URL, SOUTH_TOKEN).set_exported(7, True)
	assert (north.entry(7).exported, south.entry(7).exported) == (False, True)


def test_instances_count_their_automatic_ids_each_on_their_own():
	north, south, _ = two_instances()
	assert north.add_entry() == south.add_entry()
	assert north.add_customer("North Example Ltd") == south.add_customer("South Example Ltd")


def test_one_host_can_serve_an_instance_at_its_root_and_one_below_a_prefix():
	root = FakeKimai(token=NORTH_TOKEN, base_url="https://www.example.com")
	below = FakeKimai(token=SOUTH_TOKEN, base_url="https://www.example.com/kimai")
	network = FakeKimaiNetwork(root, below)

	client_at(network.transport(), root.base_url, NORTH_TOKEN).version()
	client_at(network.transport(), below.base_url, SOUTH_TOKEN).me()

	assert root.requests == [LoggedRequest("GET", "/api/version")]
	assert below.requests == [LoggedRequest("GET", "/api/users/me")]


def test_the_network_records_every_request_in_order_with_its_address_and_token():
	north, south, network = two_instances()
	entry = south.add_entry()
	transport = network.transport()

	client_at(transport, SOUTH_URL + "/", SOUTH_TOKEN).set_exported(entry, True)
	client_at(transport, NORTH_URL, NORTH_TOKEN).version()
	# The token of the other instance: refused, and recorded as it was sent.
	assert failure(client_at(transport, NORTH_URL, SOUTH_TOKEN).version).code is ErrorCode.TOKEN_REFUSED
	assert (
		failure(client_at(transport, "https://Nowhere.example.com/k/", NORTH_TOKEN).version).code
		is ErrorCode.UNREACHABLE
	)

	assert network.requests == [
		NetworkRequest(SOUTH_URL, "GET", f"/api/timesheets/{entry}", SOUTH_TOKEN),
		NetworkRequest(SOUTH_URL, "PATCH", f"/api/timesheets/{entry}/export", SOUTH_TOKEN),
		NetworkRequest(NORTH_URL, "GET", "/api/version", NORTH_TOKEN),
		NetworkRequest(NORTH_URL, "GET", "/api/version", SOUTH_TOKEN),
		NetworkRequest("https://nowhere.example.com/k", "GET", "/api/version", NORTH_TOKEN),
	]
	assert (len(north.requests), len(south.requests)) == (2, 2)
	with pytest.raises(dataclasses.FrozenInstanceError):
		network.requests[0].token = "changed"


@pytest.mark.parametrize(
	("headers", "token"),
	[
		({}, None),
		({"Authorization": "Basic aW52ZW50ZWQ="}, None),
		({"authorization": f"Bearer {NORTH_TOKEN}"}, NORTH_TOKEN),
	],
)
def test_the_recorded_token_is_the_bearer_token_that_was_sent_or_none(headers, token):
	_, _, network = two_instances()
	network.transport()(Request(method="GET", url=f"{NORTH_URL}/api/ping", headers=headers))
	assert [request.token for request in network.requests] == [token]


def test_an_address_outside_the_api_is_recorded_and_answered_by_nobody():
	_, _, network = two_instances()
	with pytest.raises(TransportError) as caught:
		network.transport()(Request(method="GET", url=f"{NORTH_URL}/login", headers={}))
	assert caught.value.code is ErrorCode.UNREACHABLE
	assert network.requests == [NetworkRequest(NORTH_URL, "GET", "/login", None)]


def test_an_instance_that_is_down_is_unreachable_until_it_is_up_again():
	north, _, network = two_instances()
	# Taken before the outage: a client that exists already sees it as well.
	at_north = client_at(network.transport(), NORTH_URL, NORTH_TOKEN)
	at_south = client_at(network.transport(), SOUTH_URL, SOUTH_TOKEN)

	network.down(north)
	network.down(north)
	assert failure(at_north.version).code is ErrorCode.UNREACHABLE
	assert at_south.version().version_id == 27400
	assert north.requests == []

	network.up(north)
	network.up(north)
	assert at_north.version().version_id == 27400
	assert [(request.base_url, request.token) for request in network.requests] == [
		(NORTH_URL, NORTH_TOKEN),
		(SOUTH_URL, SOUTH_TOKEN),
		(NORTH_URL, NORTH_TOKEN),
	]


def test_an_instance_that_moves_is_found_under_its_new_address_alone():
	north, _, network = two_instances()
	north.base_url = "https://moved.example.com"

	assert client_at(network.transport(), north.base_url, NORTH_TOKEN).version().version_id == 27400
	assert (
		failure(client_at(network.transport(), NORTH_URL, NORTH_TOKEN).version).code is ErrorCode.UNREACHABLE
	)


def test_the_network_refuses_two_instances_at_one_address_and_a_stranger():
	north, _, network = two_instances()
	with pytest.raises(ValueError, match="share the address"):
		FakeKimaiNetwork(north, FakeKimai(base_url="https://NORTH.example.com:443/"))
	for change in (network.down, network.up):
		with pytest.raises(ValueError, match="not in this network"):
			change(FakeKimai(base_url=NORTH_URL))


# --- the period, the hours and the numbers of a project ---------------------------------------------------------------

# The permission that shows and changes the hours of a project (src/Voter/ProjectVoter.php:74 at 2.78.0).
PROJECT_HOURS_PERMISSION = "time_project"
UNREADABLE_DAY = "Please enter a valid date."
EXTRA_FIELDS = ["This form should not contain extra fields."]


def planning(**options) -> FakeKimai:
	"""A fake whose API user may also see and change the hours of a project."""
	return FakeKimai(
		permissions=DEFAULT_PERMISSIONS | SYNC_PERMISSIONS | {PROJECT_HOURS_PERMISSION}, **options
	)


def change(fake: FakeKimai, project: int, **fields):
	return call(fake, "PATCH", f"projects/{project}", payload=fields)


def listed_project(fake: FakeKimai, project: int) -> dict:
	rows = body(call(fake, "GET", "projects", {"visible": 3, "ignoreDates": 1}))
	return next(row for row in rows if row["id"] == project)


def test_a_project_names_its_period_and_its_numbers_and_null_for_the_empty_ones():
	fake = FakeKimai()
	full = fake.add_project(
		"Full Example Project",
		number="P-1",
		start=date(2026, 3, 1),
		end=date(2026, 9, 30),
		order_number="PO 4711",
		order_date=date(2026, 2, 14),
	)
	bare = fake.add_project("Bare Example Project")

	def named(project: int) -> tuple:
		row = listed_project(fake, project)
		return tuple(row[name] for name in ("start", "end", "orderDate", "number", "orderNumber"))

	assert named(full) == ("2026-03-01", "2026-09-30", "2026-02-14", "P-1", "PO 4711")
	assert named(bare) == (None, None, None, None, None)


def test_the_hours_are_answered_only_to_who_may_see_them():
	"""`timeBudget` needs `time` on the project, `budgetType` needs `time` or `budget`; without it the field is left
	out (src/API/Serializer/BudgetExclusionStrategy.php:36-40 at 2.78.0)."""
	fake = syncing()
	project = fake.add_project("Example Project", time_budget=7200, budget_type="month")

	for row in (listed_project(fake, project), body(change(fake, project, visible=True))):
		assert not {"timeBudget", "budgetType", "budget"} & set(row)

	fake.grant("budget_project")
	row = listed_project(fake, project)
	assert (row["budget"], row["budgetType"]) == (0.0, "month")
	assert "timeBudget" not in row

	fake.revoke("budget_project")
	fake.grant(PROJECT_HOURS_PERMISSION)
	row = listed_project(fake, project)
	assert (row["timeBudget"], row["budgetType"]) == (7200, "month")
	assert "budget" not in row


def test_the_hours_named_without_the_permission_refuse_the_whole_request():
	"""The form has no such field then, and one extra field makes it invalid (src/Form/EntityFormTrait.php:28-55)."""
	fake = syncing()
	project = fake.add_project("Example Project")

	refused = change(fake, project, name="Renamed Project", timeBudget="1:00")

	assert failed_fields(refused) == {}
	assert body(refused)["errors"]["errors"] == EXTRA_FIELDS
	assert "timeBudget" not in body(refused)["errors"]["children"]
	assert fake.project(project).name == "Example Project"
	assert change(fake, project, budgetType="month").status == 400
	fake.grant("budget_project")
	assert body(change(fake, project, budgetType="month"))["budgetType"] == "month"
	assert change(fake, project, timeBudget="1:00").status == 400


def test_a_customer_and_an_activity_have_no_period_in_the_fake():
	fake = planning()
	customer = fake.add_customer("Example Customer")
	with pytest.raises(NotImplementedError, match="'start' of a customer"):
		call(fake, "PATCH", f"customers/{customer}", payload={"start": None})


@pytest.mark.parametrize("zone", ["Europe/Berlin", "Pacific/Auckland", "America/Los_Angeles"])
def test_a_day_is_a_day_of_the_zone_of_the_api_user_on_a_create_and_on_a_change(zone):
	fake = planning(api_user_zone=ZoneInfo(zone))
	customer = fake.add_customer("Example Customer")

	created = body(
		call(
			fake,
			"POST",
			"projects",
			payload={
				"name": "Example Project",
				"customer": customer,
				"start": "2026-03-01",
				"end": "2026-03-31",
			},
		)
	)
	assert (created["start"], created["end"]) == ("2026-03-01", "2026-03-31")
	changed = body(
		change(fake, created["id"], start="2026-04-01T12:00:00", end="2026-04-30T00:00:00", orderDate=None)
	)
	assert (changed["start"], changed["end"], changed["orderDate"]) == ("2026-04-01", "2026-04-30", None)
	row = listed_project(fake, created["id"])
	assert (row["start"], row["end"]) == ("2026-04-01", "2026-04-30")
	# From the first second of the first day to the last of the last one (DatePickerType.php:33-57).
	stored = fake.project(created["id"])
	assert (stored.start, stored.end) == (
		datetime(2026, 4, 1, tzinfo=ZoneInfo(zone)),
		datetime(2026, 4, 30, 23, 59, 59, tzinfo=ZoneInfo(zone)),
	)


def test_a_create_takes_the_day_alone_and_a_change_the_day_with_a_time():
	"""src/API/ProjectController.php:209 and 239 at 2.78.0."""
	fake = planning()
	customer = fake.add_customer("Example Customer")
	project = fake.add_project("Example Project", customer=customer)

	created = call(
		fake,
		"POST",
		"projects",
		payload={"name": "New Project", "customer": customer, "start": "2026-03-01T00:00:00"},
	)

	assert failed_fields(created) == {"start": [UNREADABLE_DAY]}
	for value in ("2026-03-01", "2026-02-30T12:00:00", "soon", 20260301):
		refused = change(fake, project, start=value, end=value, orderDate=value)
		assert failed_fields(refused) == {name: [UNREADABLE_DAY] for name in ("start", "end", "orderDate")}


def test_a_time_the_zone_of_the_api_user_skips_is_refused_on_a_change():
	"""The clock of Cairo goes from 23:59:59 to 01:00:00 on 2026-04-24, and the form reads strictly."""
	fake = planning(api_user_zone=ZoneInfo("Africa/Cairo"))
	project = fake.add_project("Example Project")

	assert failed_fields(change(fake, project, start="2026-04-24T00:00:00")) == {"start": [UNREADABLE_DAY]}
	assert body(change(fake, project, start="2026-04-24T12:00:00"))["start"] == "2026-04-24"
	assert listed_project(fake, project)["start"] == "2026-04-24"


def test_one_date_set_from_another_zone_moves_the_days_the_others_are_shown_as():
	"""A project keeps one zone for its three dates, that of the one set last (src/Entity/Project.php:283-365 at
	2.78.0). The answer to the change still shows the days as they were."""
	fake = planning()
	project = fake.add_project(
		"Example Project", start=date(2026, 3, 1), end=date(2026, 3, 31), zone=ZoneInfo("Asia/Tokyo")
	)

	answer = body(change(fake, project, orderDate="2026-02-14T12:00:00"))

	assert (answer["start"], answer["end"], answer["orderDate"]) == ("2026-03-01", "2026-03-31", "2026-02-14")
	row = listed_project(fake, project)
	assert (row["start"], row["end"], row["orderDate"]) == ("2026-02-28", "2026-03-31", "2026-02-14")


def test_an_empty_value_clears_a_field():
	for empty in (None, ""):
		fake = planning()
		project = fake.add_project(
			"Example Project",
			number="P-1",
			start=date(2026, 3, 1),
			end=date(2026, 9, 30),
			order_number="PO 4711",
			order_date=date(2026, 2, 14),
			time_budget=7200,
			budget_type="month",
		)
		cleared = ("start", "end", "orderDate", "number", "orderNumber", "budgetType")

		answer = body(change(fake, project, timeBudget=empty, **dict.fromkeys(cleared, empty)))

		assert answer["timeBudget"] == 0
		assert [answer[name] for name in cleared] == [None] * 6


def test_a_change_names_only_what_it_changes():
	fake = planning()
	project = fake.add_project(
		"Example Project", number="P-1", start=date(2026, 3, 1), order_number="PO 1", time_budget=3600
	)

	change(fake, project, name="Renamed Project")

	row = listed_project(fake, project)
	assert (row["start"], row["number"], row["orderNumber"], row["timeBudget"]) == (
		"2026-03-01",
		"P-1",
		"PO 1",
		3600,
	)


def test_an_end_before_the_start_is_refused_against_the_stored_value_too():
	fake = planning()
	project = fake.add_project("Example Project", start=date(2026, 3, 1), end=date(2026, 3, 31))
	refusal = {"end": ["End date must not be earlier then start date."]}

	assert failed_fields(change(fake, project, start="2026-04-01T12:00:00")) == refusal
	assert failed_fields(change(fake, project, end="2026-02-28T12:00:00")) == refusal
	assert change(fake, project, start="2026-04-01T12:00:00", end="2026-04-01T12:00:00").status == 200


@pytest.mark.parametrize(
	("sent", "seconds"),
	[("12:30", 45000), ("0:01", 60), ("0:00", 0), ("1:00:30", 3630), ("1.5", 5400), ("0,25", 900), (2, 7200)],
)
def test_the_hours_are_read_as_kimai_reads_a_duration(sent, seconds):
	"""A plain number is hours (src/Utils/Duration.php:66-77 at 2.78.0)."""
	fake = planning()
	project = fake.add_project("Example Project")

	assert body(change(fake, project, timeBudget=sent))["timeBudget"] == seconds


def test_hours_outside_the_range_or_unreadable_and_an_unknown_type_are_refused():
	fake = planning()
	project = fake.add_project("Example Project")

	assert change(fake, project, timeBudget="596000:00").status == 200
	for value in ("596000:01", "-1:00", "many"):
		assert set(failed_fields(change(fake, project, timeBudget=value))) == {"timeBudget"}
	assert failed_fields(change(fake, project, budgetType="week")) == {
		"budgetType": ["The selected choice is invalid."]
	}


def test_the_formats_of_a_duration_the_fake_does_not_read_fail_loudly():
	fake = planning()
	project = fake.add_project("Example Project")
	with pytest.raises(NotImplementedError, match="duration"):
		change(fake, project, timeBudget="2h30m")


def test_the_numbers_have_a_length_and_the_project_number_has_forbidden_characters():
	fake = planning()
	project = fake.add_project("Example Project")

	assert body(change(fake, project, number=" 1234567890 "))["number"] == "1234567890"
	assert failed_fields(change(fake, project, number="12345678901")) == {
		"number": ["This value is too long. It should have 10 characters or less."]
	}
	assert failed_fields(change(fake, project, number="A=1")) == {
		"number": ['These characters are not allowed: < > " =']
	}
	assert body(change(fake, project, orderNumber='<"=">' * 10))["orderNumber"] == '<"=">' * 10
	assert failed_fields(change(fake, project, orderNumber="X" * 51)) == {
		"orderNumber": ["This value is too long. It should have 50 characters or less."]
	}


def test_a_number_another_project_has_is_refused_unless_kimai_allows_it():
	"""src/Validator/Constraints/ProjectValidator.php:56-68 at 2.78.0; the case does not count."""
	fake = planning()
	fake.add_project("First Project", number="PROJ-0001")
	second = fake.add_project("Second Project")

	assert failed_fields(change(fake, second, number="proj-0001")) == {
		"number": ["The number proj-0001 is already used."]
	}
	assert change(fake, second, number="PROJ-0002").status == 200
	assert change(fake, second, number="PROJ-0002").status == 200
	fake.duplicate_numbers = True
	assert change(fake, second, number="PROJ-0001").status == 200


def test_a_new_project_gets_a_number_of_kimai_once_kimai_counts_them():
	"""src/Project/ProjectService.php:51-54 and 147-193 at 2.78.0. Off in the fake unless a test asks for it."""
	fake = planning()
	fake.counts_projects = True
	customer = fake.add_customer("Example Customer")
	fake.add_project("First Project", customer=customer, number="0002")

	created = body(call(fake, "POST", "projects", payload={"name": "Second Project", "customer": customer}))
	named = body(
		call(fake, "POST", "projects", payload={"name": "Third Project", "customer": customer, "number": "X"})
	)

	assert (created["number"], named["number"]) == ("0003", "X")


def test_the_list_leaves_out_a_project_outside_its_period_unless_the_dates_are_ignored():
	"""src/API/ProjectController.php:143-166, src/Repository/ProjectRepository.php:294-332 at 2.78.0."""
	fake = FakeKimai()
	fake.now = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
	fake.add_project("Ended Project", end=date(2026, 11, 29))
	fake.add_project("Future Project", start=date(2026, 12, 1))
	fake.add_project("Running Project", start=date(2026, 11, 30), end=date(2026, 11, 30))

	assert names(call(fake, "GET", "projects")) == ["Running Project"]
	assert len(names(call(fake, "GET", "projects", {"ignoreDates": 1}))) == 3
