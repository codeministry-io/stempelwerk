"""The period, the hours and the numbers of a project as the client reads and changes them, without a bench.

Every request goes to the fake Kimai (stempelwerk/tests/fake_kimai.py), which answers as the source of Kimai 2.78.0
says (docs/kimai.md); a recorder in front of it keeps the requests as the client built them. All data is invented."""

import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from stempelwerk.kimai.client import (
	PERMISSION_MESSAGES,
	Call,
	ErrorCode,
	KimaiClient,
	KimaiError,
	Request,
	Response,
)
from stempelwerk.kimai.records import KimaiMasterDataError, KimaiProjectRecord, parse_project_record
from stempelwerk.tests.fake_kimai import BASE_URL, DEFAULT_PERMISSIONS, SYNC_PERMISSIONS, TOKEN, FakeKimai

HOURS = "time_project"
# A row as Kimai 2.74.0 to 2.78.0 answers it to a token without the permission for the hours.
ROW = {
	"id": 200,
	"name": "Invented Project",
	"visible": True,
	"customer": 100,
	"start": None,
	"end": None,
	"orderDate": None,
	"number": None,
	"orderNumber": None,
}


class Recorder:
	"""A transport that keeps every request as the client built it and hands it on to the fake Kimai."""

	def __init__(self, kimai: FakeKimai):
		self.inner = kimai.transport()
		self.sent: list[Request] = []

	def __call__(self, request: Request) -> Response:
		self.sent.append(request)
		return self.inner(request)


def setup(**options) -> tuple[FakeKimai, KimaiClient, Recorder]:
	kimai = FakeKimai(permissions=DEFAULT_PERMISSIONS | SYNC_PERMISSIONS | {HOURS}, **options)
	recorder = Recorder(kimai)
	return kimai, KimaiClient(BASE_URL, TOKEN, transport=recorder), recorder


def refused(do) -> KimaiError:
	with pytest.raises(KimaiError) as caught:
		do()
	assert TOKEN not in repr(caught.value) + caught.value.detail + str(caught.value)
	return caught.value


# --- reading ------------------------------------------------------------------------------------------------------


def test_the_list_carries_the_period_the_hours_and_the_numbers_of_each_project():
	kimai, client, _ = setup()
	customer = kimai.add_customer("Invented Customer Ltd")
	full = kimai.add_project(
		"Invented Full Project",
		customer=customer,
		number="P-1",
		start=date(2026, 3, 1),
		end=date(2026, 9, 30),
		order_number="PO 4711",
		order_date=date(2026, 2, 14),
		time_budget=45000,
		budget_type="month",
	)
	bare = kimai.add_project("Invented Bare Project", customer=customer)

	assert client.projects() == (
		KimaiProjectRecord(
			id=full,
			name="Invented Full Project",
			visible=True,
			customer=customer,
			start=date(2026, 3, 1),
			end=date(2026, 9, 30),
			order_date=date(2026, 2, 14),
			number="P-1",
			order_number="PO 4711",
			time_budget=45000,
			budget_type="month",
		),
		KimaiProjectRecord(
			id=bare, name="Invented Bare Project", visible=True, customer=customer, time_budget=0
		),
	)


def test_hours_kimai_leaves_out_are_kept_apart_from_no_hours():
	kimai, client, _ = setup()
	kimai.add_project("Invented Project")

	(seen,) = client.projects()
	kimai.revoke(HOURS)
	(unseen,) = client.projects()

	assert (seen.budget_named, seen.time_budget, seen.budget_type) == (True, 0, None)
	assert (unseen.budget_named, unseen.time_budget, unseen.budget_type) == (False, None, None)


def test_the_type_of_a_budget_of_money_alone_does_not_name_the_hours():
	"""A user who may see the money and not the hours gets the type without the hours."""
	record = parse_project_record({**ROW, "budget": 500.0, "budgetType": "month"})

	assert (record.budget_named, record.time_budget, record.budget_type) == (False, None, None)


def test_the_answers_to_a_create_and_a_change_carry_the_fields_as_well():
	kimai, client, _ = setup()
	kimai.counts_projects = True
	customer = kimai.add_customer("Invented Customer Ltd")

	created = client.create_project("Invented New Project", True, customer)
	assert (created.number, created.start, created.time_budget) == ("0001", None, 0)

	kimai.project(created.id).order_number = "PO 1"
	assert client.update_project(created.id, "Invented Name", True, customer).order_number == "PO 1"


@pytest.mark.parametrize("field", ["start", "end", "orderDate", "number", "orderNumber"])
def test_a_project_without_a_field_kimai_always_sends_is_refused(field):
	row = {name: value for name, value in ROW.items() if name != field}

	with pytest.raises(KimaiMasterDataError) as caught:
		parse_project_record(row)

	assert (caught.value.record_id, caught.value.field, caught.value.kind) == (200, field, "project")
	assert "is missing" in str(caught.value)


@pytest.mark.parametrize(
	("field", "value"),
	[
		("start", "01.03.2026"),
		("start", "2026-02-30"),
		("start", "2026-3-1"),
		("start", "2026-03-01T00:00:00+0100"),
		("start", "20260301"),
		("start", ""),
		("end", 20260301),
		("orderDate", False),
		("number", 12),
		("orderNumber", ["PO"]),
		("timeBudget", None),
		("timeBudget", "3600"),
		("timeBudget", -1),
		("timeBudget", 3600.0),
		("timeBudget", True),
		("budgetType", 1),
	],
)
def test_a_value_that_cannot_be_read_is_refused_and_not_shown(field, value):
	with pytest.raises(KimaiMasterDataError) as caught:
		parse_project_record({**ROW, "timeBudget": 0, "budgetType": None, field: value})

	assert (caught.value.record_id, caught.value.field) == (200, field)
	if isinstance(value, str) and value:
		assert value not in str(caught.value)


def test_hours_without_the_type_of_the_budget_are_refused():
	"""Who may see the hours is sent the type too, null among it."""
	with pytest.raises(KimaiMasterDataError) as caught:
		parse_project_record({**ROW, "timeBudget": 0})

	assert caught.value.field == "budgetType"


def test_one_unreadable_period_refuses_the_whole_list():
	kimai, client, _ = setup()
	kimai.answer_next(200, [ROW, {**ROW, "id": 201, "end": "soon"}])

	error = refused(client.projects)

	assert error.code is ErrorCode.NOT_KIMAI
	assert "project 201: end" in error.detail


# --- changing -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
	"zone", ["Europe/Berlin", "Pacific/Auckland", "America/Los_Angeles", "Africa/Cairo", "UTC"]
)
def test_a_period_arrives_to_the_day_in_every_time_zone(zone):
	"""The clock of Cairo skips midnight on the first day (docs/kimai.md)."""
	kimai, client, _ = setup(api_user_zone=ZoneInfo(zone))
	project = kimai.add_project("Invented Project")
	first, last = date(2026, 4, 24), date(2026, 10, 30)

	answer = client.change_project_fields(project, {"start": first, "end": last, "orderDate": first})

	assert (answer.start, answer.end, answer.order_date) == (first, last, first)
	(listed,) = client.projects()
	assert (listed.start, listed.end, listed.order_date) == (first, last, first)
	assert kimai.project(project).end == datetime(2026, 10, 30, 23, 59, 59, tzinfo=ZoneInfo(zone))


def test_a_change_names_the_given_fields_and_no_other():
	kimai, client, recorder = setup()
	project = kimai.add_project("Invented Project", number="P-1", order_number="PO 1", budget_type="month")

	client.change_project_fields(project, {"start": date(2026, 3, 1), "timeBudget": 45000})

	(request,) = recorder.sent
	assert (request.method, request.url) == ("PATCH", f"{BASE_URL}/api/projects/{project}")
	assert json.loads(request.body) == {"start": "2026-03-01T12:00:00", "timeBudget": "12:30"}
	stored = kimai.project(project)
	assert (stored.name, stored.number, stored.order_number, stored.budget_type) == (
		"Invented Project",
		"P-1",
		"PO 1",
		"month",
	)


def test_an_empty_value_clears_a_field():
	kimai, client, recorder = setup()
	project = kimai.add_project(
		"Invented Project",
		number="P-1",
		start=date(2026, 3, 1),
		end=date(2026, 9, 30),
		order_number="PO 1",
		order_date=date(2026, 2, 14),
		time_budget=3600,
		budget_type="month",
	)
	empty = dict.fromkeys(("start", "end", "orderDate", "number", "orderNumber", "budgetType"))

	answer = client.change_project_fields(project, {**empty, "timeBudget": 0})

	assert json.loads(recorder.sent[0].body) == {**empty, "timeBudget": "0:00"}
	assert answer == KimaiProjectRecord(
		id=project,
		name="Invented Project",
		visible=True,
		customer=kimai.project(project).customer,
		time_budget=0,
	)


@pytest.mark.parametrize(
	("seconds", "sent"), [(60, "0:01"), (540, "0:09"), (36000, "10:00"), (3599940, "999:59")]
)
def test_hours_are_sent_as_hours_and_minutes_and_stored_to_the_second(seconds, sent):
	kimai, client, recorder = setup()
	project = kimai.add_project("Invented Project")

	answer = client.change_project_fields(project, {"timeBudget": seconds, "budgetType": "month"})

	assert json.loads(recorder.sent[0].body)["timeBudget"] == sent
	assert (answer.time_budget, answer.budget_type) == (seconds, "month")


@pytest.mark.parametrize(
	"fields",
	[
		{},
		{"name": "Invented Name"},
		{"visible": False},
		{"budget": 100},
		{"start": "2026-03-01"},
		{"start": datetime(2026, 3, 1)},
		{"end": 0},
		{"number": 12},
		{"orderNumber": b"PO"},
		{"timeBudget": None},
		{"timeBudget": -60},
		{"timeBudget": 90},
		{"timeBudget": 60.0},
		{"timeBudget": True},
		{"budgetType": "week"},
	],
)
def test_what_cannot_be_sent_is_refused_before_any_request(fields):
	kimai, client, _ = setup()
	project = kimai.add_project("Invented Project")

	with pytest.raises(ValueError):
		client.change_project_fields(project, fields)
	with pytest.raises(ValueError):
		client.change_project_fields(0, {"start": None})

	assert kimai.requests == []


# --- what Kimai refuses -------------------------------------------------------------------------------------------


def test_a_refused_change_names_the_fields_of_kimais_answer():
	kimai, client, _ = setup()
	kimai.add_project("Invented First Project", number="P-1")
	project = kimai.add_project("Invented Second Project")

	error = refused(
		lambda: client.change_project_fields(
			project, {"number": "P-1", "orderNumber": "X" * 51, "start": date(2026, 3, 1)}
		)
	)

	assert (error.code, error.status, error.call) == (ErrorCode.RECORD_REFUSED, 400, Call.UPDATE_PROJECT)
	assert error.fields == ("number", "orderNumber")
	assert "number: The number P-1 is already used." in error.detail
	assert kimai.project(project).start is None


def test_a_refusal_that_names_no_field_leaves_them_open():
	"""Kimai does not say which field its form lacks when the token's user may not change the hours."""
	kimai, client, _ = setup()
	project = kimai.add_project("Invented Project")
	kimai.revoke(HOURS)

	error = refused(lambda: client.change_project_fields(project, {"timeBudget": 60, "start": None}))

	assert (error.code, error.fields) == (ErrorCode.RECORD_REFUSED, ())
	assert error.detail == "This form should not contain extra fields."


@pytest.mark.parametrize(
	"answer",
	[
		None,
		[],
		{"errors": []},
		{"errors": {"children": []}},
		{
			"errors": {
				"children": {
					"number": [],
					"start": {},
					"end": {"errors": "late"},
					"orderDate": {"errors": []},
				}
			}
		},
	],
)
def test_an_answer_that_names_no_failed_field_gives_none(answer):
	kimai, client, _ = setup()
	project = kimai.add_project("Invented Project")
	kimai.answer_next(400, answer)

	error = refused(lambda: client.change_project_fields(project, {"number": "P-1"}))

	assert (error.code, error.fields) == (ErrorCode.RECORD_REFUSED, ())


def test_a_token_in_the_answer_reaches_neither_the_fields_nor_the_detail():
	kimai, client, _ = setup()
	kimai.answer_next(400, {"errors": {"children": {TOKEN: {"errors": [TOKEN]}}}})

	error = refused(lambda: client.change_project_fields(200, {"number": "P-1"}))

	assert (error.fields, error.detail) == (("***",), "***: ***")


def test_a_refusal_that_is_no_json_gives_no_field():
	client = KimaiClient(
		BASE_URL, TOKEN, transport=lambda request: Response(status=400, headers={}, body=b"<html>")
	)

	error = refused(lambda: client.change_project_fields(200, {"number": "P-1"}))

	assert (error.code, error.fields, error.detail) == (ErrorCode.RECORD_REFUSED, (), "")


def test_an_error_that_is_no_refused_record_names_no_field():
	kimai, client, _ = setup()
	project = kimai.add_project("Invented Project")
	kimai.revoke("edit_project")

	error = refused(lambda: client.change_project_fields(project, {"number": "P-1"}))

	assert (error.code, error.fields) == (ErrorCode.PERMISSION_MISSING, ())
	assert error.message == PERMISSION_MESSAGES[Call.UPDATE_PROJECT]


def test_the_answer_must_be_the_project_that_was_changed():
	kimai, client, _ = setup()
	kimai.answer_next(200, {**ROW, "id": 201})

	assert refused(lambda: client.change_project_fields(200, {"number": None})).code is ErrorCode.NOT_KIMAI
	assert refused(lambda: client.change_project_fields(987654, {"number": None})).status == 404
