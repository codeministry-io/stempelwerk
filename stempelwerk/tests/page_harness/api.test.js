import { describe, expect, test } from "bun:test";
import { EVENTS, METHODS, PATH, arguments_for, create_api, error_of } from "../../public/js/import/api.js";
import contract from "./contract.json";

// A stand-in for frappe.call that keeps every request until the test answers it.
function fake_frappe() {
	const calls = [];
	const realtime = { on: [], off: [] };
	const frappe = {
		call(options) {
			calls.push(options);
			// frappe.call's own promise rejects on an error; the module must catch it.
			return { catch: (handler) => handler(new Error("rejected")) };
		},
		realtime: {
			on: (event, handler) => realtime.on.push([event, handler]),
			off: (event, handler) => realtime.off.push([event, handler]),
		},
	};
	return { frappe, calls, realtime };
}

const PERIOD = { month: "2026-12" };
const UNREACHABLE = "The server could not be reached. Try again.";
const NO_PERMISSION = "You do not have permission to do this.";

// The methods of the page: every method of the contract but those of the master data sync and of the project fields,
// which the form of the connection calls for the System Manager, and those of the release, which the forms and lists
// of the master data call.
const RELEASE_METHODS = ["release", "withdraw", "releases"];
const PAGE_METHODS = contract.methods.filter((method) => ![...contract.sync_methods, ...contract.project_fields_methods, ...RELEASE_METHODS].includes(method.name));

describe("the contract", () => {
	test("the table names exactly the methods of the page, each with its verb and its arguments in order", () => {
		const expected = {};
		for (const method of PAGE_METHODS) expected[method.name] = { verb: method.verb, args: method.arguments };
		expect(PAGE_METHODS.length).toBe(contract.methods.length - 9);
		expect(METHODS).toEqual(expected);
		expect(PATH).toBe("stempelwerk.api.");
	});

	test("every method is a function of the module", () => {
		const api = create_api(fake_frappe().frappe);
		expect(Object.keys(api).sort()).toEqual([...PAGE_METHODS.map((method) => method.name), "subscribe"].sort());
	});

	test("the page listens to the event the server publishes after a fetch", () => {
		expect(EVENTS).toEqual({ fetch: contract.fetch_event });
	});
});

describe("the dialogs of the desk", () => {
	// Without `silent` the desk shows the server's message in a dialog, also over another page while the one that asked
	// is hidden (frappe.request.cleanup in frappe/public/js/frappe/request.js at v16.61.0).
	test("a reading asks for none, as the page says itself what it could not read; an action keeps them", () => {
		const { frappe, calls } = fake_frappe();
		const api = create_api(frappe);
		for (const method of PAGE_METHODS) {
			api[method.name]({ period: PERIOD });
			expect([method.name, calls.at(-1).silent]).toEqual([method.name, method.verb === "GET"]);
		}
	});
});

describe("arguments", () => {
	test("each method is sent exactly the contract's argument names that have a value", () => {
		expect(arguments_for("overview", { period: PERIOD, customer: "Muster GmbH", state: "mapped", page: 2 })).toEqual({
			period: "2026-12",
			customer: "Muster GmbH",
		});
		expect(
			arguments_for("entries", {
				period: { first: "2026-12-01", last: "2026-12-14" },
				customer: contract.no_customer,
				state: "mark_pending",
				page: 3,
			})
		).toEqual({ period: "2026-12-01..2026-12-14", customer: "<none>", state: "mark_pending", page: 3 });
		expect(arguments_for("overview", { period: PERIOD, company: "Muster Nord GmbH" })).toEqual({ period: "2026-12", company: "Muster Nord GmbH" });
		expect(arguments_for("fetch_status", { period: PERIOD })).toEqual({});
		expect(arguments_for("fetch_now", { company: "Muster Nord GmbH" })).toEqual({ company: "Muster Nord GmbH" });
		expect(arguments_for("map", { company: "Muster Nord GmbH", kind: "Project", kimai_id: 7, target: "PROJ-0001" })).toEqual({
			company: "Muster Nord GmbH",
			kind: "Project",
			kimai_id: 7,
			target: "PROJ-0001",
		});
	});

	test("a missing period or empty values are left out for the server to refuse", () => {
		expect(arguments_for("entries", { customer: null, period: null, state: undefined, page: "" })).toEqual({});
		expect(arguments_for("overview")).toEqual({});
	});

	test("an unknown method has no arguments", () => {
		expect(() => arguments_for("submit", {})).toThrow("submit");
	});
});

describe("calls", () => {
	test("every method calls its path with its verb", async () => {
		const { frappe, calls } = fake_frappe();
		const api = create_api(frappe);
		for (const [name, method] of Object.entries(METHODS)) {
			const answer = api[name]({ period: PERIOD, customer: "A" });
			const sent = calls.at(-1);
			expect(sent.method).toBe(PATH + name);
			expect(sent.type).toBe(method.verb);
			sent.callback({ message: { name } });
			expect(await answer).toEqual({ ok: true, value: { name } });
		}
	});

	test("an error of the server is a value with its sentence and its refusal code, never a rejection", async () => {
		const { frappe, calls } = fake_frappe();
		const answer = create_api(frappe).entries({ period: PERIOD, page: 0 });
		calls[0].error({
			exc_type: "ValidationError",
			refusal: "bad_page",
			_server_messages: JSON.stringify([JSON.stringify({ message: "The page is <b>not</b> a number." })]),
		});
		expect(await answer).toEqual({
			ok: false,
			error: { message: "The page is not a number.", type: "ValidationError", refusal: "bad_page", refused: null },
		});
	});

	test("the refused Timesheets of an error response are handed on as they are", () => {
		expect(error_of({ refusal: "x", refused: { "TS-1": "locked" } })).toMatchObject({
			refusal: "x",
			refused: { "TS-1": "locked" },
		});
		expect(error_of({ refusal: "", refused: "TS-1" })).toMatchObject({ refusal: null, refused: null });
	});

	test("a call that throws at once is an error value too", async () => {
		const api = create_api({
			call() {
				throw new Error("offline");
			},
		});
		expect(await api.fetch_now()).toEqual({ ok: false, error: { message: UNREACHABLE, type: null, refusal: null, refused: null } });
	});

	test("only the first answer of a request counts", async () => {
		const { frappe, calls } = fake_frappe();
		const answer = create_api(frappe).map({ kind: "Project", kimai_id: 7, target: "PROJ-0001" });
		calls[0].callback({ message: { mapped: 3 } });
		calls[0].error({});
		expect(await answer).toEqual({ ok: true, value: { mapped: 3 } });
		expect(calls[0].args).toEqual({ kind: "Project", kimai_id: 7, target: "PROJ-0001" });
	});

	test("a frappe.call without a promise or without a message is fine", async () => {
		const api = create_api({ call: (options) => options.callback({}) });
		expect(await api.fetch_status()).toEqual({ ok: true, value: null });
	});
});

describe("stale answers", () => {
	test("a late answer of an older read is dropped, a newer one counts", async () => {
		const { frappe, calls } = fake_frappe();
		const api = create_api(frappe);
		const december = api.overview({ period: PERIOD });
		const november = api.overview({ period: { month: "2026-11" } });
		calls[1].callback({ message: { period: "2026-11" } });
		calls[0].callback({ message: { period: "2026-12" } });
		expect(await november).toEqual({ ok: true, value: { period: "2026-11" } });
		expect(await december).toEqual({ ok: false, stale: true });
	});

	test("an older error is dropped as well", async () => {
		const { frappe, calls } = fake_frappe();
		const api = create_api(frappe);
		const first = api.entries({ period: PERIOD, customer: "A" });
		api.entries({ period: PERIOD, customer: "B" });
		calls[0].error({});
		expect(await first).toEqual({ ok: false, stale: true });
	});

	test("the counter is kept per method and writes are never dropped", async () => {
		const { frappe, calls } = fake_frappe();
		const api = create_api(frappe);
		const entries = api.entries({ period: PERIOD });
		api.overview({ period: PERIOD });
		const first = api.map({ kind: "Project", kimai_id: 7, target: "A" });
		api.map({ kind: "Project", kimai_id: 8, target: "B" });
		calls[0].callback({ message: { entries: [] } });
		calls[2].callback({ message: { mapped: 1 } });
		expect(await entries).toEqual({ ok: true, value: { entries: [] } });
		expect(await first).toEqual({ ok: true, value: { mapped: 1 } });
	});
});

describe("errors", () => {
	test.each([
		[undefined, UNREACHABLE],
		[{}, UNREACHABLE],
		["gone", UNREACHABLE],
		[{ _server_messages: "not json" }, UNREACHABLE],
		[{ _server_messages: JSON.stringify(["plain text"]) }, "plain text"],
		[{ _server_messages: JSON.stringify([JSON.stringify({ message: "A" }), JSON.stringify({ message: "B" })]) }, "A B"],
		[{ _server_messages: JSON.stringify([JSON.stringify({ title: "no message" })]) }, UNREACHABLE],
		[{ responseJSON: { _server_messages: JSON.stringify(["from the body"]) } }, "from the body"],
		[{ responseText: JSON.stringify({ _server_messages: JSON.stringify(["from the text"]) }) }, "from the text"],
		[{ responseText: "<html>" }, UNREACHABLE],
		[{ responseText: "null" }, UNREACHABLE],
	])("the sentence of %p", (response, message) => {
		expect(error_of(response).message).toBe(message);
	});
});

// A frappe.call that fails the way the desk fails a 403 (frappe/public/js/frappe/request.js at v16.61.0): jQuery runs
// `.always` before `.fail`, so `opts.always` gets the parsed body first (:300-322); then statusCode[403] calls the
// error callback with nothing (:125-151); the call returns the jqXHR, whose status is 403 by then.
function forbidding(body, { calls_error = true } = {}) {
	const state = { rejected: null };
	const frappe = {
		call(options) {
			const xhr = {
				status: 403,
				responseJSON: body,
				catch: (handler) => {
					state.rejected = handler;
				},
			};
			queueMicrotask(() => {
				options.always(body);
				if (calls_error) options.error();
			});
			return xhr;
		},
	};
	return { frappe, state };
}

const REFUSED = {
	exc_type: "PermissionError",
	refusal: "not_permitted",
	_server_messages: JSON.stringify([JSON.stringify({ message: "You may not read <i>Timesheets</i>." })]),
};

describe("a refusal for lack of permission", () => {
	test("a 403 the desk hands over as nothing still names its type, its code and the server's sentence", async () => {
		const { frappe } = forbidding(REFUSED);
		expect(await create_api(frappe).overview({ period: PERIOD })).toEqual({
			ok: false,
			error: { message: "You may not read Timesheets.", type: "PermissionError", refusal: "not_permitted", refused: null },
		});
	});

	test("a 403 without a readable body is a permission error by its status alone", async () => {
		const { frappe } = forbidding(null);
		expect(await create_api(frappe).setup_status()).toEqual({
			ok: false,
			error: { message: NO_PERMISSION, type: "PermissionError", refusal: null, refused: null },
		});
	});

	test("a 403 the desk never hands to the error callback settles through the rejected request", async () => {
		// request.js returns early on a 403 whose messages already say "Not permitted" (:141-147).
		const { frappe, state } = forbidding(REFUSED, { calls_error: false });
		const answer = create_api(frappe).fetch_status();
		await Promise.resolve();
		state.rejected({ status: 403, responseJSON: REFUSED });
		expect((await answer).error).toMatchObject({ message: "You may not read Timesheets.", type: "PermissionError" });
	});

	test("a rejection that is no response is left to the error callback", async () => {
		const { frappe, state } = forbidding(REFUSED, { calls_error: false });
		const answer = create_api(frappe).fetch_status();
		state.rejected(new Error("rejected"));
		state.rejected({ status: 403, responseJSON: REFUSED });
		expect((await answer).error.type).toBe("PermissionError");
	});

	test.each([
		[undefined, 403, NO_PERMISSION, "PermissionError"],
		[{ status: 403 }, undefined, NO_PERMISSION, "PermissionError"],
		[{ exc_type: "PermissionError" }, 417, NO_PERMISSION, "PermissionError"],
		[{ exc_type: "ValidationError" }, 403, NO_PERMISSION, "PermissionError"],
		[{ exc_type: "ValidationError" }, 417, UNREACHABLE, "ValidationError"],
		[{ status: 500 }, undefined, UNREACHABLE, null],
	])("the error of %p with status %p", (response, status, message, type) => {
		expect(error_of(response, status)).toMatchObject({ message, type });
	});
});

describe("realtime", () => {
	test("the page subscribes to the event of the fetch and lets go of it again", () => {
		const { frappe, realtime } = fake_frappe();
		const fetch = () => {};
		const unsubscribe = create_api(frappe).subscribe({ fetch });
		expect(realtime.on).toEqual([["stempelwerk_fetch", fetch]]);
		unsubscribe();
		expect(realtime.off).toEqual(realtime.on);
	});

	test("nothing is subscribed without a handler or without realtime", () => {
		const { frappe, realtime } = fake_frappe();
		create_api(frappe).subscribe({})();
		expect(realtime.on).toEqual([]);
		expect(() => create_api({ call() {} }).subscribe({ fetch() {} })()).not.toThrow();
	});
});
