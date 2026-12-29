"""The calls of the client for customers, projects and global activities, without a bench: it reads the whole list of
each, the hidden ones included, creates a record and changes one, and refuses every answer that is not what Kimai
2.74.0 sends.

Every request goes to the fake Kimai (stempelwerk/tests/fake_kimai.py), which answers the routes as Kimai's source
says; a recorder in front of it keeps the requests as the client built them, body and headers included. All data is
invented."""

import json

import pytest

from stempelwerk.kimai.client import (
	MAX_REFUSAL_DETAIL,
	PERMISSION_MESSAGES,
	Call,
	ErrorCode,
	KimaiClient,
	KimaiError,
	Request,
	Response,
)
from stempelwerk.kimai.records import KimaiActivityRecord, KimaiCustomerRecord, KimaiProjectRecord
from stempelwerk.tests.fake_kimai import BASE_URL, DEFAULT_PERMISSIONS, SYNC_PERMISSIONS, TOKEN, FakeKimai

# What every row of a project carries beside its name, its customer and `visible` (src/Entity/Project.php:76-114 and
# 184-190 at Kimai 2.78.0), so that a row below is refused for what its test is about.
EMPTY_FIELDS = dict.fromkeys(("start", "end", "orderDate", "number", "orderNumber"))


class Recorder:
	"""A transport that keeps every request as the client built it and hands it on to the fake Kimai."""

	def __init__(self, kimai: FakeKimai):
		self.inner = kimai.transport()
		self.sent: list[Request] = []

	def __call__(self, request: Request) -> Response:
		self.sent.append(request)
		return self.inner(request)


def setup(**options) -> tuple[FakeKimai, KimaiClient, Recorder]:
	kimai = FakeKimai(permissions=DEFAULT_PERMISSIONS | SYNC_PERMISSIONS, **options)
	recorder = Recorder(kimai)
	return kimai, KimaiClient(BASE_URL, TOKEN, transport=recorder), recorder


def refused(do) -> KimaiError:
	with pytest.raises(KimaiError) as caught:
		do()
	error = caught.value
	for text in (str(error), repr(error), error.message, error.detail):
		assert TOKEN not in text
	return error


# --- the list -----------------------------------------------------------------------------------------------------


def test_the_list_holds_every_customer_the_hidden_ones_included_in_the_order_of_their_ids():
	kimai, client, _ = setup()
	second = kimai.add_customer("Invented Beta Ltd")
	hidden = kimai.add_customer("Invented Hidden Ltd", visible=False)
	first_by_name = kimai.add_customer("Invented Alpha Ltd")

	customers = client.customers()

	assert customers == (
		KimaiCustomerRecord(id=second, name="Invented Beta Ltd", visible=True),
		KimaiCustomerRecord(id=hidden, name="Invented Hidden Ltd", visible=False),
		KimaiCustomerRecord(id=first_by_name, name="Invented Alpha Ltd", visible=True),
	)


def test_the_list_is_complete_beyond_the_size_of_a_page_of_kimai():
	"""Kimai pages a list at 50 records once a page or a size is named, and answers the whole list without either
	(src/API/BaseApiController.php:117-122 at 2.74.0). The client reads all of them, whatever their number."""
	kimai, client, recorder = setup()
	ids = [kimai.add_customer(f"Invented Customer {number:03}") for number in range(620)]

	customers = client.customers()

	assert [customer.id for customer in customers] == ids
	assert {request.method for request in recorder.sent} == {"GET"}
	assert {request.route for request in kimai.requests} == {"/api/customers"}


def test_the_list_asks_for_visible_and_hidden_customers_alike():
	kimai, client, _ = setup()

	assert client.customers() == ()

	for request in kimai.requests:
		assert request.params["visible"] == "3"


def test_the_list_of_a_kimai_without_customers_is_empty():
	_, client, _ = setup()

	assert client.customers() == ()


def test_a_refused_list_names_the_api_permission():
	kimai, client, _ = setup()
	kimai.revoke("api_access")

	error = refused(client.customers)

	assert (error.code, error.status, error.call) == (ErrorCode.PERMISSION_MISSING, 403, Call.CUSTOMERS)
	assert error.message == PERMISSION_MESSAGES[Call.CUSTOMERS]
	assert "api_access" in error.message


@pytest.mark.parametrize(
	"answer",
	[
		{"id": 100, "name": "Invented Alone Ltd", "visible": True},
		"customers",
		None,
		[["id", 100]],
		[{"name": "Invented Without Id Ltd", "visible": True}],
		[{"id": "100", "name": "Invented Text Id Ltd", "visible": True}],
		[{"id": True, "name": "Invented Boolean Id Ltd", "visible": True}],
		[{"id": 0, "name": "Invented Zero Id Ltd", "visible": True}],
		[{"id": 100, "visible": True}],
		[{"id": 100, "name": None, "visible": True}],
		[{"id": 100, "name": 7, "visible": True}],
		[{"id": 100, "name": "   ", "visible": True}],
		[{"id": 100, "name": "Invented Without Visible Ltd"}],
		[{"id": 100, "name": "Invented Numbered Visible Ltd", "visible": 1}],
		[{"id": 100, "name": "Invented Null Visible Ltd", "visible": None}],
		[
			{"id": 100, "name": "Invented Twin Ltd", "visible": True},
			{"id": 100, "name": "Invented Other Twin Ltd", "visible": True},
		],
	],
)
def test_a_list_of_a_foreign_shape_is_refused_as_a_whole(answer):
	"""One row that cannot be read spoils the list: the sync looks in it for a customer of the same name before it
	creates one, and a row it skipped could be exactly that customer."""
	kimai, client, _ = setup()
	kimai.add_customer("Invented Readable Ltd")
	kimai.answer_next(200, answer)

	error = refused(client.customers)

	assert (error.code, error.status) == (ErrorCode.NOT_KIMAI, 200)


def test_a_list_that_is_not_json_is_refused():
	client = KimaiClient(BASE_URL, TOKEN, transport=lambda request: Response(200, {}, b"<html>"))

	error = refused(client.customers)

	assert error.code is ErrorCode.NOT_KIMAI


def test_a_list_cut_into_pages_is_refused():
	"""The client asks for the whole list. An answer with the headers of a page holds a part of it only, whoever
	cut it."""
	kimai, client, _ = setup()
	kimai.add_customer("Invented First Ltd")
	kimai.answer_next(
		200,
		[{"id": 100, "name": "Invented First Ltd", "visible": True}],
		{"x-page": "1", "x-total-count": "2", "x-total-pages": "2", "x-per-page": "1"},
	)

	error = refused(client.customers)

	assert error.code is ErrorCode.PAGING_INCONSISTENT


@pytest.mark.parametrize(
	("status", "code"),
	[(401, ErrorCode.TOKEN_REFUSED), (500, ErrorCode.SERVER_ERROR), (404, ErrorCode.NOT_FOUND)],
)
def test_a_list_kimai_does_not_answer_with_success_raises_the_code_of_its_status(status, code):
	kimai, client, _ = setup()
	kimai.answer_next(status)

	assert refused(client.customers).code is code


def test_a_list_without_an_answer_raises_the_code_of_the_transport():
	kimai, client, _ = setup()
	kimai.fail_next(ErrorCode.TIMEOUT)

	assert refused(client.customers).code is ErrorCode.TIMEOUT


# --- creating -----------------------------------------------------------------------------------------------------


def test_a_customer_is_created_with_its_name_and_visible_and_nothing_else():
	kimai, client, recorder = setup()

	created = client.create_customer("Invented New Ltd", True)

	assert created == KimaiCustomerRecord(id=created.id, name="Invented New Ltd", visible=True)
	assert kimai.customer(created.id).name == "Invented New Ltd"
	(request,) = recorder.sent
	assert (request.method, request.url) == ("POST", f"{BASE_URL}/api/customers")
	assert json.loads(request.body) == {"name": "Invented New Ltd", "visible": True}
	# Kimai reads the body as JSON only when the request says it is.
	assert request.headers["Content-Type"] == "application/json"
	assert request.headers["Authorization"] == f"Bearer {TOKEN}"


def test_a_customer_can_be_created_hidden():
	kimai, client, recorder = setup()

	created = client.create_customer("Invented Hidden New Ltd", False)

	assert created.visible is False
	assert kimai.customer(created.id).visible is False
	assert json.loads(recorder.sent[0].body)["visible"] is False


def test_a_name_with_letters_beyond_ascii_arrives_as_it_was_sent():
	kimai, client, _ = setup()

	created = client.create_customer("Erfundene Bäckerei Müßig & Söhne", True)

	assert kimai.customer(created.id).name == "Erfundene Bäckerei Müßig & Söhne"
	assert created.name == "Erfundene Bäckerei Müßig & Söhne"


def test_creating_without_the_permission_names_create_customer():
	kimai, client, _ = setup()
	kimai.revoke("create_customer")

	error = refused(lambda: client.create_customer("Invented Refused Ltd", True))

	assert (error.code, error.status, error.call) == (
		ErrorCode.PERMISSION_MISSING,
		403,
		Call.CREATE_CUSTOMER,
	)
	assert error.message == PERMISSION_MESSAGES[Call.CREATE_CUSTOMER]
	assert "create_customer" in error.message
	assert kimai.customers == {}


def test_a_name_kimai_refuses_raises_and_creates_nothing():
	kimai, client, _ = setup()

	error = refused(lambda: client.create_customer("X", True))

	assert (error.code, error.status, error.call) == (ErrorCode.RECORD_REFUSED, 400, Call.CREATE_CUSTOMER)
	assert error.detail == "name: This value is too short. It should have 2 characters or more."
	assert kimai.customers == {}


def test_a_change_kimai_refuses_raises_with_the_reason_and_changes_nothing():
	kimai, client, _ = setup()
	customer = kimai.add_customer("Invented Kept Ltd")
	project = kimai.add_project("Invented Kept Project", customer=customer)
	activity = kimai.add_activity("Invented Kept Work")

	for change, call in (
		(lambda: client.update_customer(customer, "X", True), Call.UPDATE_CUSTOMER),
		(lambda: client.update_project(project, "X", True, customer), Call.UPDATE_PROJECT),
		(lambda: client.update_activity(activity, "X", True), Call.UPDATE_ACTIVITY),
	):
		error = refused(change)
		assert (error.code, error.status, error.call) == (ErrorCode.RECORD_REFUSED, 400, call)
		assert error.detail.startswith("name: This value is too short.")

	assert kimai.customer(customer).name == "Invented Kept Ltd"
	assert kimai.project(project).name == "Invented Kept Project"
	assert kimai.activity(activity).name == "Invented Kept Work"


def test_the_reason_of_a_refusal_names_every_field_kimai_refused_and_the_errors_of_the_form():
	kimai, client, _ = setup()
	kimai.answer_next(
		400,
		{
			"code": 400,
			"message": "Validation Failed",
			"errors": {
				"errors": ["This form should not contain extra fields."],
				"children": {
					"name": {"errors": ["This value is too short.", "These characters are not allowed."]},
					"visible": {},
					"comment": {"errors": []},
					"number": {"errors": ["This value is already used."]},
				},
			},
		},
	)

	error = refused(lambda: client.create_customer("Invented Refused Twice Ltd", True))

	assert error.code is ErrorCode.RECORD_REFUSED
	assert error.detail == (
		"This form should not contain extra fields. "
		"name: This value is too short. "
		"name: These characters are not allowed. "
		"number: This value is already used."
	)


@pytest.mark.parametrize(
	"body",
	[
		b"",
		b"<html>Bad Request</html>",
		b"[]",
		b'"refused"',
		b'{"code": 400, "message": "Bad Request"}',
		b'{"code": 400, "errors": "many"}',
		b'{"code": 400, "errors": {"children": ["name"], "errors": "one"}}',
		b'{"code": 400, "errors": {"children": {"name": "short", "visible": {"errors": "no"}}}}',
		b'{"code": 400, "errors": {"children": {"name": {"errors": [1, null, {"a": 2}]}}, "errors": [3]}}',
	],
)
def test_a_refusal_without_the_errors_of_a_form_has_no_reason(body):
	_, client, recorder = setup()
	recorder.inner = lambda request: Response(status=400, headers={}, body=body)

	error = refused(lambda: client.create_customer("Invented Refused Ltd", True))

	assert (error.code, error.status, error.detail) == (ErrorCode.RECORD_REFUSED, 400, "")


def test_the_reason_of_a_refusal_never_holds_the_token_and_is_cut_to_a_length_a_person_reads():
	kimai, client, _ = setup()
	kimai.answer_next(
		400,
		{
			"code": 400,
			"errors": {
				"errors": [f"Authorization: Bearer {TOKEN}"],
				"children": {"name": {"errors": [f"{TOKEN} " * 40]}, TOKEN: {"errors": ["refused"]}},
			},
		},
	)

	error = refused(lambda: client.create_customer("Invented Refused Ltd", True))

	assert error.detail.startswith("Authorization: Bearer ***")
	assert len(error.detail) <= 300


def test_no_cut_of_the_reason_leaves_a_part_of_the_token_behind():
	"""The token is cut out before the reason is shortened: wherever the limit falls, it never falls inside a
	token that is still there."""
	for padding in range(MAX_REFUSAL_DETAIL - len(TOKEN) - 8, MAX_REFUSAL_DETAIL + 2):
		kimai, client, _ = setup()
		kimai.answer_next(
			400, {"code": 400, "errors": {"errors": ["x" * padding + " " + TOKEN + " refused"]}}
		)

		error = refused(lambda client=client: client.create_customer("Invented Refused Ltd", True))

		assert len(error.detail) <= MAX_REFUSAL_DETAIL
		assert TOKEN[:8] not in error.detail


def test_a_400_of_a_list_is_no_refusal_of_a_record():
	kimai, client, _ = setup()
	kimai.answer_next(400)

	error = refused(client.customers)

	assert (error.code, error.status) == (ErrorCode.UNEXPECTED_STATUS, 400)


@pytest.mark.parametrize(
	"answer",
	[
		[],
		"created",
		{"name": "Invented New Ltd", "visible": True},
		{"id": "100", "name": "Invented New Ltd", "visible": True},
		{"id": -4, "name": "Invented New Ltd", "visible": True},
		{"id": 100, "visible": True},
		{"id": 100, "name": "", "visible": True},
		{"id": 100, "name": "Invented New Ltd"},
		{"id": 100, "name": "Invented New Ltd", "visible": "yes"},
	],
)
def test_an_answer_of_a_foreign_shape_to_a_create_is_refused(answer):
	kimai, client, _ = setup()
	kimai.answer_next(200, answer)

	error = refused(lambda: client.create_customer("Invented New Ltd", True))

	assert (error.code, error.status) == (ErrorCode.NOT_KIMAI, 200)


@pytest.mark.parametrize("name", [None, 7, b"Invented Bytes Ltd", ["Invented List Ltd"], "", "   "])
def test_a_name_that_is_no_text_or_blank_is_refused_before_any_request(name):
	kimai, client, _ = setup()

	with pytest.raises(ValueError):
		client.create_customer(name, True)
	with pytest.raises(ValueError):
		client.update_customer(kimai.add_customer("Invented Kept Ltd"), name, True)

	assert kimai.requests == []


@pytest.mark.parametrize("visible", [None, 1, 0, "true", "0"])
def test_a_visible_that_is_no_boolean_is_refused_before_any_request(visible):
	kimai, client, _ = setup()

	with pytest.raises(ValueError):
		client.create_customer("Invented New Ltd", visible)
	with pytest.raises(ValueError):
		client.update_customer(kimai.add_customer("Invented Kept Ltd"), "Invented New Ltd", visible)

	assert kimai.requests == []


# --- changing -----------------------------------------------------------------------------------------------------


def test_a_customer_is_changed_in_its_name_and_visible_and_nothing_else():
	kimai, client, recorder = setup()
	customer = kimai.add_customer("Invented Old Name Ltd", number="C-0042")

	changed = client.update_customer(customer, "Invented New Name Ltd", False)

	assert changed == KimaiCustomerRecord(id=customer, name="Invented New Name Ltd", visible=False)
	stored = kimai.customer(customer)
	assert (stored.name, stored.visible, stored.number) == ("Invented New Name Ltd", False, "C-0042")
	(request,) = recorder.sent
	assert (request.method, request.url) == ("PATCH", f"{BASE_URL}/api/customers/{customer}")
	assert json.loads(request.body) == {"name": "Invented New Name Ltd", "visible": False}
	assert request.headers["Content-Type"] == "application/json"


def test_changing_without_the_permission_names_edit_customer():
	kimai, client, _ = setup()
	customer = kimai.add_customer("Invented Kept Ltd")
	kimai.revoke("edit_customer")

	error = refused(lambda: client.update_customer(customer, "Invented Renamed Ltd", True))

	assert (error.code, error.status, error.call) == (
		ErrorCode.PERMISSION_MISSING,
		403,
		Call.UPDATE_CUSTOMER,
	)
	assert error.message == PERMISSION_MESSAGES[Call.UPDATE_CUSTOMER]
	assert "edit_customer" in error.message
	assert kimai.customer(customer).name == "Invented Kept Ltd"


def test_changing_a_customer_kimai_does_not_know_raises_with_its_status():
	_, client, _ = setup()

	error = refused(lambda: client.update_customer(987654, "Invented Gone Ltd", True))

	assert error.status == 404


@pytest.mark.parametrize("customer_id", [0, -1, True, "100", 1.0, None])
def test_an_id_that_is_no_positive_whole_number_is_refused_before_any_request(customer_id):
	kimai, client, _ = setup()

	with pytest.raises(ValueError):
		client.update_customer(customer_id, "Invented Named Ltd", True)

	assert kimai.requests == []


def test_an_answer_about_another_customer_to_a_change_is_refused():
	kimai, client, _ = setup()
	customer = kimai.add_customer("Invented Asked Ltd")
	other = kimai.add_customer("Invented Other Ltd")
	kimai.answer_next(200, {"id": other, "name": "Invented Other Ltd", "visible": True})

	error = refused(lambda: client.update_customer(customer, "Invented Renamed Ltd", True))

	assert (error.code, error.status) == (ErrorCode.NOT_KIMAI, 200)


@pytest.mark.parametrize("answer", [[], {"id": 100}, {"id": 100, "name": "Invented Ltd", "visible": 0}])
def test_an_answer_of_a_foreign_shape_to_a_change_is_refused(answer):
	kimai, client, _ = setup()
	customer = kimai.add_customer("Invented Asked Ltd")
	kimai.answer_next(200, answer)

	error = refused(lambda: client.update_customer(customer, "Invented Renamed Ltd", True))

	assert (error.code, error.status) == (ErrorCode.NOT_KIMAI, 200)


# --- what the calls are -------------------------------------------------------------------------------------------


def test_the_three_calls_have_their_own_sentences():
	sentences = {
		PERMISSION_MESSAGES[call] for call in (Call.CUSTOMERS, Call.CREATE_CUSTOMER, Call.UPDATE_CUSTOMER)
	}

	assert len(sentences) == 3
	assert (Call.CUSTOMERS.value, Call.CREATE_CUSTOMER.value, Call.UPDATE_CUSTOMER.value) == (
		"customers",
		"create_customer",
		"update_customer",
	)


def test_no_request_for_a_customer_is_anything_but_get_post_and_patch():
	kimai, client, _ = setup()
	customer = client.create_customer("Invented Round Trip Ltd", True)
	client.update_customer(customer.id, "Invented Round Trip Renamed Ltd", False)
	client.customers()

	assert sorted(kimai.counts()) == [
		("GET", "/api/customers"),
		("PATCH", "/api/customers/{id}"),
		("POST", "/api/customers"),
	]


# --- activities ---------------------------------------------------------------------------------------------------


def test_the_list_of_activities_holds_the_global_ones_alone_the_hidden_ones_included():
	kimai, client, _ = setup()
	project = kimai.add_project("Invented Project With Activities")
	second = kimai.add_activity("Invented Beta Work")
	kimai.add_activity("Invented Work Of A Project", project=project)
	hidden = kimai.add_activity("Invented Hidden Work", visible=False)
	first_by_name = kimai.add_activity("Invented Alpha Work")

	activities = client.activities()

	assert activities == (
		KimaiActivityRecord(id=second, name="Invented Beta Work", visible=True, project=None),
		KimaiActivityRecord(id=hidden, name="Invented Hidden Work", visible=False, project=None),
		KimaiActivityRecord(id=first_by_name, name="Invented Alpha Work", visible=True, project=None),
	)
	(request,) = kimai.requests
	assert (request.method, request.route) == ("GET", "/api/activities")
	assert request.params == {"globals": "1", "visible": "3", "orderBy": "id", "order": "ASC"}


def test_the_list_of_activities_is_complete_beyond_the_size_of_a_page_of_kimai():
	kimai, client, _ = setup()
	ids = [kimai.add_activity(f"Invented Work {number:03}") for number in range(620)]

	assert [activity.id for activity in client.activities()] == ids
	assert len(kimai.requests) == 1


def test_an_activity_of_a_project_that_an_answer_holds_all_the_same_is_handed_on_with_its_project():
	kimai, client, _ = setup()
	kimai.answer_next(200, [{"id": 300, "name": "Invented Bound Work", "visible": True, "project": 200}])

	assert client.activities() == (
		KimaiActivityRecord(id=300, name="Invented Bound Work", visible=True, project=200),
	)


def test_a_refused_list_of_activities_names_the_api_permission():
	kimai, client, _ = setup()
	kimai.revoke("api_access")

	error = refused(client.activities)

	assert (error.code, error.status, error.call) == (ErrorCode.PERMISSION_MISSING, 403, Call.ACTIVITIES)
	assert error.message == PERMISSION_MESSAGES[Call.ACTIVITIES]
	assert "api_access" in error.message


@pytest.mark.parametrize(
	"answer",
	[
		{"id": 300, "name": "Invented Alone Work", "visible": True, "project": None},
		"activities",
		[["id", 300]],
		[{"name": "Invented Work Without Id", "visible": True, "project": None}],
		[{"id": 300, "visible": True, "project": None}],
		[{"id": 300, "name": "  ", "visible": True, "project": None}],
		[{"id": 300, "name": "Invented Work", "visible": 1, "project": None}],
		[{"id": 300, "name": "Invented Work Without Project", "visible": True}],
		[{"id": 300, "name": "Invented Work", "visible": True, "project": "200"}],
		[{"id": 300, "name": "Invented Work", "visible": True, "project": True}],
		[{"id": 300, "name": "Invented Work", "visible": True, "project": 0}],
		[{"id": 300, "name": "Invented Work", "visible": True, "project": {"id": 200}}],
		[
			{"id": 300, "name": "Invented Twin Work", "visible": True, "project": None},
			{"id": 300, "name": "Invented Other Twin Work", "visible": True, "project": None},
		],
	],
)
def test_a_list_of_activities_of_a_foreign_shape_is_refused_as_a_whole(answer):
	"""A row that does not say whether its activity belongs to a project spoils the list like any other row that
	cannot be read: taken for a global one, it could be tied to an Activity Type it does not stand for."""
	kimai, client, _ = setup()
	kimai.add_activity("Invented Readable Work")
	kimai.answer_next(200, answer)

	error = refused(client.activities)

	assert (error.code, error.status) == (ErrorCode.NOT_KIMAI, 200)
	assert "activity" in error.detail
	assert "customer" not in error.detail


def test_a_list_of_activities_cut_into_pages_is_refused():
	kimai, client, _ = setup()
	kimai.answer_next(
		200,
		[{"id": 300, "name": "Invented First Work", "visible": True, "project": None}],
		{"x-page": "1", "x-total-count": "2", "x-total-pages": "2", "x-per-page": "1"},
	)

	error = refused(client.activities)

	assert error.code is ErrorCode.PAGING_INCONSISTENT
	assert "/api/activities" in error.detail


def test_an_activity_is_created_global_with_its_name_and_visible_and_nothing_else():
	kimai, client, recorder = setup()

	created = client.create_activity("Invented New Work", True)

	assert created == KimaiActivityRecord(id=created.id, name="Invented New Work", visible=True, project=None)
	stored = kimai.activity(created.id)
	assert (stored.name, stored.project, stored.visible) == ("Invented New Work", None, True)
	(request,) = recorder.sent
	assert (request.method, request.url) == ("POST", f"{BASE_URL}/api/activities")
	assert json.loads(request.body) == {"name": "Invented New Work", "visible": True}
	assert request.headers["Content-Type"] == "application/json"


def test_an_activity_can_be_created_hidden():
	kimai, client, _ = setup()

	created = client.create_activity("Invented Hidden New Work", False)

	assert created.visible is False
	assert kimai.activity(created.id).visible is False


def test_creating_an_activity_without_the_permission_names_create_activity():
	kimai, client, _ = setup()
	kimai.revoke("create_activity")

	error = refused(lambda: client.create_activity("Invented Refused Work", True))

	assert (error.code, error.status, error.call) == (ErrorCode.PERMISSION_MISSING, 403, Call.CREATE_ACTIVITY)
	assert error.message == PERMISSION_MESSAGES[Call.CREATE_ACTIVITY]
	assert "create_activity" in error.message
	assert kimai.activities == {}


def test_a_name_of_an_activity_kimai_refuses_raises_and_creates_nothing():
	kimai, client, _ = setup()

	error = refused(lambda: client.create_activity("X", True))

	assert (error.code, error.status, error.call) == (ErrorCode.RECORD_REFUSED, 400, Call.CREATE_ACTIVITY)
	assert error.detail.startswith("name: This value is too short.")
	assert kimai.activities == {}


@pytest.mark.parametrize(
	"answer",
	[
		[],
		{"name": "Invented New Work", "visible": True, "project": None},
		{"id": 300, "name": "Invented New Work", "visible": True},
		{"id": 300, "name": "Invented New Work", "visible": True, "project": -2},
		# An activity Kimai tied to a project is not the global one that was asked for.
		{"id": 300, "name": "Invented New Work", "visible": True, "project": 200},
	],
)
def test_an_answer_of_a_foreign_shape_to_the_create_of_an_activity_is_refused(answer):
	kimai, client, _ = setup()
	kimai.answer_next(200, answer)

	error = refused(lambda: client.create_activity("Invented New Work", True))

	assert (error.code, error.status) == (ErrorCode.NOT_KIMAI, 200)


@pytest.mark.parametrize(("name", "visible"), [(None, True), ("  ", True), ("Invented Work", 1)])
def test_a_name_or_a_visible_of_an_activity_that_cannot_be_sent_is_refused_before_any_request(name, visible):
	kimai, client, _ = setup()

	with pytest.raises(ValueError):
		client.create_activity(name, visible)
	with pytest.raises(ValueError):
		client.update_activity(kimai.add_activity("Invented Kept Work"), name, visible)

	assert kimai.requests == []


def test_an_activity_is_changed_in_its_name_and_visible_and_nothing_else():
	kimai, client, recorder = setup()
	project = kimai.add_project("Invented Project Of A Changed Activity")
	activity = kimai.add_activity("Invented Old Work", project=project, number="A-0042")

	changed = client.update_activity(activity, "Invented New Work", False)

	assert changed == KimaiActivityRecord(
		id=activity, name="Invented New Work", visible=False, project=project
	)
	stored = kimai.activity(activity)
	assert (stored.name, stored.visible, stored.number, stored.project) == (
		"Invented New Work",
		False,
		"A-0042",
		project,
	)
	(request,) = recorder.sent
	assert (request.method, request.url) == ("PATCH", f"{BASE_URL}/api/activities/{activity}")
	assert json.loads(request.body) == {"name": "Invented New Work", "visible": False}


def test_changing_an_activity_without_the_permission_names_edit_activity():
	kimai, client, _ = setup()
	activity = kimai.add_activity("Invented Kept Work")
	kimai.revoke("edit_activity")

	error = refused(lambda: client.update_activity(activity, "Invented Renamed Work", True))

	assert (error.code, error.status, error.call) == (ErrorCode.PERMISSION_MISSING, 403, Call.UPDATE_ACTIVITY)
	assert error.message == PERMISSION_MESSAGES[Call.UPDATE_ACTIVITY]
	assert "edit_activity" in error.message
	assert kimai.activity(activity).name == "Invented Kept Work"


def test_changing_an_activity_kimai_does_not_know_raises_with_its_status():
	_, client, _ = setup()

	assert refused(lambda: client.update_activity(987654, "Invented Gone Work", True)).status == 404


@pytest.mark.parametrize("activity_id", [0, -1, True, "300", 1.0, None])
def test_an_id_of_an_activity_that_is_no_positive_whole_number_is_refused_before_any_request(activity_id):
	kimai, client, _ = setup()

	with pytest.raises(ValueError, match="activity_id"):
		client.update_activity(activity_id, "Invented Named Work", True)

	assert kimai.requests == []


def test_an_answer_about_another_activity_to_a_change_is_refused():
	kimai, client, _ = setup()
	activity = kimai.add_activity("Invented Asked Work")
	other = kimai.add_activity("Invented Other Work")
	kimai.answer_next(200, {"id": other, "name": "Invented Other Work", "visible": True, "project": None})

	error = refused(lambda: client.update_activity(activity, "Invented Renamed Work", True))

	assert (error.code, error.status) == (ErrorCode.NOT_KIMAI, 200)


def test_the_calls_for_activities_have_their_own_sentences():
	calls = (Call.ACTIVITIES, Call.CREATE_ACTIVITY, Call.UPDATE_ACTIVITY)

	assert len({PERMISSION_MESSAGES[call] for call in calls}) == 3
	assert tuple(call.value for call in calls) == ("activities", "create_activity", "update_activity")


def test_no_request_for_an_activity_is_anything_but_get_post_and_patch():
	kimai, client, _ = setup()
	activity = client.create_activity("Invented Round Trip Work", True)
	client.update_activity(activity.id, "Invented Round Trip Renamed Work", False)
	client.activities()

	assert sorted(kimai.counts()) == [
		("GET", "/api/activities"),
		("PATCH", "/api/activities/{id}"),
		("POST", "/api/activities"),
	]


# --- projects -----------------------------------------------------------------------------------------------------


def test_the_list_of_projects_holds_every_project_the_hidden_ones_and_those_of_a_hidden_customer_included():
	kimai, client, _ = setup()
	shown = kimai.add_customer("Invented Shown Ltd")
	hidden_customer = kimai.add_customer("Invented Hidden Ltd", visible=False)
	second = kimai.add_project("Invented Beta Project", customer=shown)
	hidden = kimai.add_project("Invented Hidden Project", customer=shown, visible=False)
	orphaned = kimai.add_project("Invented Alpha Project", customer=hidden_customer)

	projects = client.projects()

	assert projects == (
		KimaiProjectRecord(id=second, name="Invented Beta Project", visible=True, customer=shown),
		KimaiProjectRecord(id=hidden, name="Invented Hidden Project", visible=False, customer=shown),
		KimaiProjectRecord(
			id=orphaned, name="Invented Alpha Project", visible=True, customer=hidden_customer
		),
	)
	(request,) = kimai.requests
	assert (request.method, request.route) == ("GET", "/api/projects")
	assert request.params == {"ignoreDates": "1", "visible": "3", "orderBy": "id", "order": "ASC"}


def test_the_list_of_projects_is_complete_beyond_the_size_of_a_page_of_kimai():
	kimai, client, _ = setup()
	ids = [kimai.add_project(f"Invented Project {number:03}") for number in range(620)]

	assert [project.id for project in client.projects()] == ids
	assert len(kimai.requests) == 1


def test_a_refused_list_of_projects_names_the_api_permission():
	kimai, client, _ = setup()
	kimai.revoke("api_access")

	error = refused(client.projects)

	assert (error.code, error.status, error.call) == (ErrorCode.PERMISSION_MISSING, 403, Call.PROJECTS)
	assert error.message == PERMISSION_MESSAGES[Call.PROJECTS]
	assert "api_access" in error.message


@pytest.mark.parametrize(
	"answer",
	[
		{**EMPTY_FIELDS, "id": 200, "name": "Invented Alone Project", "visible": True, "customer": 100},
		"projects",
		[["id", 200]],
		[{**EMPTY_FIELDS, "name": "Invented Project Without Id", "visible": True, "customer": 100}],
		[{**EMPTY_FIELDS, "id": 200, "visible": True, "customer": 100}],
		[{**EMPTY_FIELDS, "id": 200, "name": "Invented Project", "visible": "1", "customer": 100}],
		[{**EMPTY_FIELDS, "id": 200, "name": "Invented Project Without Customer", "visible": True}],
		[{**EMPTY_FIELDS, "id": 200, "name": "Invented Project", "visible": True, "customer": None}],
		[{**EMPTY_FIELDS, "id": 200, "name": "Invented Project", "visible": True, "customer": "100"}],
		[{**EMPTY_FIELDS, "id": 200, "name": "Invented Project", "visible": True, "customer": 0}],
		[{**EMPTY_FIELDS, "id": 200, "name": "Invented Project", "visible": True, "customer": {"id": 100}}],
		[
			{**EMPTY_FIELDS, "id": 200, "name": "Invented Twin Project", "visible": True, "customer": 100},
			{
				**EMPTY_FIELDS,
				"id": 200,
				"name": "Invented Other Twin Project",
				"visible": True,
				"customer": 100,
			},
		],
	],
)
def test_a_list_of_projects_of_a_foreign_shape_is_refused_as_a_whole(answer):
	"""A row that does not name its customer spoils the list like any other row that cannot be read: a project is
	taken over only under its customer."""
	kimai, client, _ = setup()
	kimai.add_project("Invented Readable Project")
	kimai.answer_next(200, answer)

	error = refused(client.projects)

	assert (error.code, error.status) == (ErrorCode.NOT_KIMAI, 200)
	assert "project" in error.detail


def test_a_list_of_projects_cut_into_pages_is_refused():
	kimai, client, _ = setup()
	kimai.answer_next(
		200,
		[{**EMPTY_FIELDS, "id": 200, "name": "Invented First Project", "visible": True, "customer": 100}],
		{"x-page": "1", "x-total-count": "2", "x-total-pages": "2", "x-per-page": "1"},
	)

	error = refused(client.projects)

	assert error.code is ErrorCode.PAGING_INCONSISTENT
	assert "/api/projects" in error.detail


def test_a_project_is_created_under_its_customer_with_its_name_and_visible_and_nothing_else():
	kimai, client, recorder = setup()
	customer = kimai.add_customer("Invented Customer Of A New Project Ltd")

	created = client.create_project("Invented New Project", True, customer)

	assert created == KimaiProjectRecord(
		id=created.id, name="Invented New Project", visible=True, customer=customer
	)
	stored = kimai.project(created.id)
	assert (stored.name, stored.customer, stored.visible) == ("Invented New Project", customer, True)
	(request,) = recorder.sent
	assert (request.method, request.url) == ("POST", f"{BASE_URL}/api/projects")
	assert json.loads(request.body) == {"name": "Invented New Project", "visible": True, "customer": customer}
	assert request.headers["Content-Type"] == "application/json"


def test_a_project_can_be_created_hidden():
	kimai, client, _ = setup()
	customer = kimai.add_customer("Invented Customer Of A Hidden Project Ltd")

	created = client.create_project("Invented Hidden New Project", False, customer)

	assert created.visible is False
	assert kimai.project(created.id).visible is False


def test_creating_a_project_without_the_permission_names_create_project():
	kimai, client, _ = setup()
	customer = kimai.add_customer("Invented Customer Of A Refused Project Ltd")
	kimai.revoke("create_project")

	error = refused(lambda: client.create_project("Invented Refused Project", True, customer))

	assert (error.code, error.status, error.call) == (ErrorCode.PERMISSION_MISSING, 403, Call.CREATE_PROJECT)
	assert error.message == PERMISSION_MESSAGES[Call.CREATE_PROJECT]
	assert "create_project" in error.message
	assert kimai.projects == {}


def test_a_project_kimai_refuses_raises_and_creates_nothing():
	"""A name that does not fit, a customer Kimai does not know and a customer Kimai hides are each answered
	with 400."""
	kimai, client, _ = setup()
	customer = kimai.add_customer("Invented Customer Of Refused Projects Ltd")
	hidden = kimai.add_customer("Invented Hidden Customer Of Refused Projects Ltd", visible=False)

	for name, parent in (("X", customer), ("Invented Project", 987654), ("Invented Project", hidden)):
		error = refused(lambda name=name, parent=parent: client.create_project(name, True, parent))
		assert (error.code, error.status, error.call) == (ErrorCode.RECORD_REFUSED, 400, Call.CREATE_PROJECT)
		assert error.detail.startswith(("name: ", "customer: "))

	assert kimai.projects == {}


@pytest.mark.parametrize(
	"answer",
	[
		[],
		{**EMPTY_FIELDS, "name": "Invented New Project", "visible": True, "customer": 100},
		{**EMPTY_FIELDS, "id": 200, "name": "Invented New Project", "visible": True},
		{**EMPTY_FIELDS, "id": 200, "name": "Invented New Project", "visible": True, "customer": -2},
		# A project Kimai put under another customer is not the one that was asked for.
		{**EMPTY_FIELDS, "id": 200, "name": "Invented New Project", "visible": True, "customer": 199},
	],
)
def test_an_answer_of_a_foreign_shape_to_the_create_of_a_project_is_refused(answer):
	kimai, client, _ = setup()
	kimai.answer_next(200, answer)

	error = refused(lambda: client.create_project("Invented New Project", True, 100))

	assert (error.code, error.status) == (ErrorCode.NOT_KIMAI, 200)


@pytest.mark.parametrize(
	("name", "visible", "customer"),
	[
		(None, True, 100),
		("  ", True, 100),
		("Invented Project", 1, 100),
		("Invented Project", True, None),
		("Invented Project", True, 0),
		("Invented Project", True, True),
		("Invented Project", True, "100"),
	],
)
def test_a_project_that_cannot_be_sent_is_refused_before_any_request(name, visible, customer):
	kimai, client, _ = setup()
	kimai.add_customer("Invented Customer Of Unsent Projects Ltd")

	with pytest.raises(ValueError):
		client.create_project(name, visible, customer)
	with pytest.raises(ValueError):
		client.update_project(kimai.add_project("Invented Kept Project"), name, visible, customer)

	assert kimai.requests == []


def test_a_project_is_changed_in_its_name_its_customer_and_visible_and_nothing_else():
	kimai, client, recorder = setup()
	old = kimai.add_customer("Invented Old Customer Ltd")
	new = kimai.add_customer("Invented New Customer Ltd")
	project = kimai.add_project("Invented Old Project", customer=old, number="P-0042")

	changed = client.update_project(project, "Invented New Project", False, new)

	assert changed == KimaiProjectRecord(
		id=project, name="Invented New Project", visible=False, customer=new, number="P-0042"
	)
	stored = kimai.project(project)
	assert (stored.name, stored.visible, stored.number, stored.customer) == (
		"Invented New Project",
		False,
		"P-0042",
		new,
	)
	(request,) = recorder.sent
	assert (request.method, request.url) == ("PATCH", f"{BASE_URL}/api/projects/{project}")
	assert json.loads(request.body) == {"name": "Invented New Project", "visible": False, "customer": new}


def test_changing_a_project_without_the_permission_names_edit_project():
	kimai, client, _ = setup()
	customer = kimai.add_customer("Invented Customer Of A Kept Project Ltd")
	project = kimai.add_project("Invented Kept Project", customer=customer)
	kimai.revoke("edit_project")

	error = refused(lambda: client.update_project(project, "Invented Renamed Project", True, customer))

	assert (error.code, error.status, error.call) == (ErrorCode.PERMISSION_MISSING, 403, Call.UPDATE_PROJECT)
	assert error.message == PERMISSION_MESSAGES[Call.UPDATE_PROJECT]
	assert "edit_project" in error.message
	assert kimai.project(project).name == "Invented Kept Project"


def test_changing_a_project_kimai_does_not_know_raises_with_its_status():
	_, client, _ = setup()

	assert refused(lambda: client.update_project(987654, "Invented Gone Project", True, 100)).status == 404


@pytest.mark.parametrize("project_id", [0, -1, True, "200", 1.0, None])
def test_an_id_of_a_project_that_is_no_positive_whole_number_is_refused_before_any_request(project_id):
	kimai, client, _ = setup()

	with pytest.raises(ValueError, match="project_id"):
		client.update_project(project_id, "Invented Named Project", True, 100)

	assert kimai.requests == []


def test_an_answer_about_another_project_or_another_customer_to_a_change_is_refused():
	kimai, client, _ = setup()
	customer = kimai.add_customer("Invented Customer Of An Asked Project Ltd")
	project = kimai.add_project("Invented Asked Project", customer=customer)
	other = kimai.add_project("Invented Other Project", customer=customer)

	for answer in (
		{
			**EMPTY_FIELDS,
			"id": other,
			"name": "Invented Other Project",
			"visible": True,
			"customer": customer,
		},
		{
			**EMPTY_FIELDS,
			"id": project,
			"name": "Invented Asked Project",
			"visible": True,
			"customer": customer + 1,
		},
	):
		kimai.answer_next(200, answer)
		error = refused(lambda: client.update_project(project, "Invented Renamed Project", True, customer))
		assert (error.code, error.status) == (ErrorCode.NOT_KIMAI, 200)


def test_the_calls_for_projects_have_their_own_sentences():
	calls = (Call.PROJECTS, Call.CREATE_PROJECT, Call.UPDATE_PROJECT)

	assert len({PERMISSION_MESSAGES[call] for call in calls}) == 3
	assert tuple(call.value for call in calls) == ("projects", "create_project", "update_project")


def test_no_request_for_a_project_is_anything_but_get_post_and_patch():
	kimai, client, _ = setup()
	customer = kimai.add_customer("Invented Customer Of A Round Trip Ltd")
	project = client.create_project("Invented Round Trip Project", True, customer)
	client.update_project(project.id, "Invented Round Trip Renamed Project", False, customer)
	client.projects()

	assert sorted(kimai.counts()) == [
		("GET", "/api/projects"),
		("PATCH", "/api/projects/{id}"),
		("POST", "/api/projects"),
	]


# --- showing and hiding alone -------------------------------------------------------------------------------------

VISIBLE_CALLS = [
	("set_customer_visible", "customers", "customer", Call.UPDATE_CUSTOMER),
	("set_project_visible", "projects", "project", Call.UPDATE_PROJECT),
	("set_activity_visible", "activities", "activity", Call.UPDATE_ACTIVITY),
]


def one_of(kimai, kind: str) -> int:
	"""A record of the kind in the fake Kimai, and its id."""
	customer = kimai.add_customer("Invented Shown Ltd")
	if kind == "customer":
		return customer
	if kind == "project":
		return kimai.add_project("Invented Shown Project", customer=customer)
	return kimai.add_activity("Invented Shown Work")


@pytest.mark.parametrize(("call", "path", "kind", "named"), VISIBLE_CALLS)
def test_a_record_is_hidden_and_shown_by_a_change_that_names_visible_alone(call, path, kind, named):
	kimai, client, recorder = setup()
	record = one_of(kimai, kind)
	name = getattr(kimai, kind)(record).name

	hidden = getattr(client, call)(record, False)
	shown = getattr(client, call)(record, True)

	assert (hidden.id, hidden.name, hidden.visible) == (record, name, False)
	assert (shown.id, shown.name, shown.visible) == (record, name, True)
	assert [(request.method, request.url, json.loads(request.body)) for request in recorder.sent] == [
		("PATCH", f"{BASE_URL}/api/{path}/{record}", {"visible": False}),
		("PATCH", f"{BASE_URL}/api/{path}/{record}", {"visible": True}),
	]


@pytest.mark.parametrize(("call", "path", "kind", "named"), VISIBLE_CALLS)
def test_hiding_without_the_permission_names_the_permission_to_edit(call, path, kind, named):
	kimai, client, _ = setup()
	record = one_of(kimai, kind)
	kimai.revoke(f"edit_{kind}")

	error = refused(lambda: getattr(client, call)(record, False))

	assert (error.code, error.status, error.call) == (ErrorCode.PERMISSION_MISSING, 403, named)
	assert f"edit_{kind}" in error.message
	assert getattr(kimai, kind)(record).visible is True


@pytest.mark.parametrize(("call", "path", "kind", "named"), VISIBLE_CALLS)
def test_hiding_a_record_kimai_does_not_know_raises_with_its_status(call, path, kind, named):
	_, client, _ = setup()

	error = refused(lambda: getattr(client, call)(987654, False))

	assert (error.code, error.status) == (ErrorCode.NOT_FOUND, 404)


@pytest.mark.parametrize(("call", "path", "kind", "named"), VISIBLE_CALLS)
@pytest.mark.parametrize(
	("record", "visible"), [(0, False), (True, False), ("100", False), (100, None), (100, 0), (100, "false")]
)
def test_an_id_or_a_visible_that_cannot_be_read_is_refused_before_any_request(
	call, path, kind, named, record, visible
):
	kimai, client, _ = setup()

	with pytest.raises(ValueError):
		getattr(client, call)(record, visible)

	assert kimai.requests == []


# --- the name alone -----------------------------------------------------------------------------------------------

RENAME_CALLS = [
	("rename_customer", "customers", "customer", Call.UPDATE_CUSTOMER),
	("rename_project", "projects", "project", Call.UPDATE_PROJECT),
	("rename_activity", "activities", "activity", Call.UPDATE_ACTIVITY),
]


def rename(client, kimai, call: str, kind: str, record: object, name: object):
	"""Call the rename of a kind; a project is sent with the customer it has."""
	if kind == "project":
		customer = kimai.project(record).customer if record in kimai.projects else 100
		return getattr(client, call)(record, name, customer)
	return getattr(client, call)(record, name)


@pytest.mark.parametrize(("call", "path", "kind", "named"), RENAME_CALLS)
def test_a_record_is_renamed_by_a_change_that_does_not_name_visible(call, path, kind, named):
	kimai, client, recorder = setup()
	record = one_of(kimai, kind)
	getattr(kimai, kind)(record).visible = False

	renamed = rename(client, kimai, call, kind, record, "Invented Renamed Alone")

	assert (renamed.id, renamed.name, renamed.visible) == (record, "Invented Renamed Alone", False)
	(request,) = recorder.sent
	assert (request.method, request.url) == ("PATCH", f"{BASE_URL}/api/{path}/{record}")
	expected = {"name": "Invented Renamed Alone"}
	if kind == "project":
		expected["customer"] = kimai.project(record).customer
	assert json.loads(request.body) == expected


def test_a_project_is_moved_to_another_customer_by_its_rename():
	kimai, client, _ = setup()
	project = one_of(kimai, "project")
	other = kimai.add_customer("Invented Next Ltd")

	moved = client.rename_project(project, "Invented Shown Project", other)

	assert (moved.customer, kimai.project(project).customer, kimai.project(project).visible) == (
		other,
		other,
		True,
	)


@pytest.mark.parametrize(("call", "path", "kind", "named"), RENAME_CALLS)
def test_renaming_without_the_permission_names_the_permission_to_edit(call, path, kind, named):
	kimai, client, _ = setup()
	record = one_of(kimai, kind)
	kimai.revoke(f"edit_{kind}")

	error = refused(lambda: rename(client, kimai, call, kind, record, "Invented Renamed Alone"))

	assert (error.code, error.status, error.call) == (ErrorCode.PERMISSION_MISSING, 403, named)


@pytest.mark.parametrize(("call", "path", "kind", "named"), RENAME_CALLS)
@pytest.mark.parametrize(
	("record", "name"), [(0, "Invented Named"), (True, "Invented Named"), (100, None), (100, "  ")]
)
def test_an_id_or_a_name_that_cannot_be_read_is_refused_before_any_rename(
	call, path, kind, named, record, name
):
	kimai, client, _ = setup()

	with pytest.raises(ValueError):
		rename(client, kimai, call, kind, record, name)

	assert kimai.requests == []


def test_a_project_is_not_renamed_under_a_customer_id_that_cannot_be_read():
	kimai, client, _ = setup()
	project = one_of(kimai, "project")

	with pytest.raises(ValueError):
		client.rename_project(project, "Invented Named", "100")

	assert kimai.requests == []
