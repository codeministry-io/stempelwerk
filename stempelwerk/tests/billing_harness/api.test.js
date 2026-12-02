import { describe, expect, test } from "bun:test";
import { EVENTS, METHODS, PATH, arguments_for, create_api, error_of } from "../../public/js/billing/api.js";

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

const PERIOD = { month: "2026-11" };

describe("arguments", () => {
	test("each method is sent exactly the contract's argument names that have a value", () => {
		expect(arguments_for("overview", { period: PERIOD, rule: "15", grouping: "project" })).toEqual({
			month: "2026-11",
			rule: "15",
			grouping: "project",
		});
		expect(
			arguments_for("entries", {
				customer: "Muster GmbH",
				period: { first: "2026-11-03", last: "2026-11-20" },
				rule: "6",
				grouping: "entry",
				filter: "ready",
			})
		).toEqual({ customer: "Muster GmbH", first: "2026-11-03", last: "2026-11-20", rule: "6" });
		expect(arguments_for("fetch_status", { period: PERIOD })).toEqual({});
		expect(arguments_for("undo_batch", { run: "BR-0001", customer: "" })).toEqual({ run: "BR-0001" });
	});

	test("a list of Timesheets is sent as a JSON array, the form the contract reads", () => {
		expect(arguments_for("include", { timesheets: ["TS-1", "TS-2"] })).toEqual({ timesheets: '["TS-1","TS-2"]' });
	});

	test("a missing period or empty values are left out for the server to refuse", () => {
		expect(arguments_for("preview", { customer: null, period: null, rule: undefined, grouping: "" })).toEqual({});
	});

	test("an unknown method has no arguments", () => {
		expect(() => arguments_for("submit", {})).toThrow("submit");
	});
});

describe("calls", () => {
	test("every method is a function that calls its path with its verb", async () => {
		const { frappe, calls } = fake_frappe();
		const api = create_api(frappe);
		for (const [name, method] of Object.entries(METHODS)) {
			const answer = api[name]({ period: PERIOD, customer: "A", rule: "15", grouping: "project" });
			const sent = calls.at(-1);
			expect(sent.method).toBe(PATH + name);
			expect(sent.type).toBe(method.verb);
			sent.callback({ message: { name } });
			expect(await answer).toEqual({ ok: true, value: { name } });
		}
		expect(PATH).toBe("stempelwerk.api.");
	});

	test("an error of the server is a value with its sentence, never a rejection", async () => {
		const { frappe, calls } = fake_frappe();
		const api = create_api(frappe);
		const answer = api.exclude({ timesheets: ["TS-1"], reason: "Goodwill" });
		calls[0].error({
			exc_type: "PermissionError",
			_server_messages: JSON.stringify([JSON.stringify({ message: "You may <b>not</b> change Timesheets." })]),
		});
		expect(await answer).toEqual({
			ok: false,
			error: { message: "You may not change Timesheets.", type: "PermissionError", refusal: null, refused: null },
		});
	});

	test("a call that throws at once is an error value too", async () => {
		const api = create_api({
			call() {
				throw new Error("offline");
			},
		});
		expect(await api.fetch_now()).toEqual({
			ok: false,
			error: { message: "The server could not be reached. Try again.", type: null },
		});
	});

	test("only the first answer of a request counts", async () => {
		const { frappe, calls } = fake_frappe();
		const answer = create_api(frappe).map({ kind: "Project", kimai_id: 7, target: "PROJ-0001" });
		calls[0].callback({ message: { mapped: 3 } });
		calls[0].error({});
		expect(await answer).toEqual({ ok: true, value: { mapped: 3 } });
		expect(calls[0].args).toEqual({ kind: "Project", kimai_id: 7, target: "PROJ-0001" });
	});

	test("a frappe.call without a promise is fine", async () => {
		const api = create_api({ call: (options) => options.callback({}) });
		expect(await api.fetch_status()).toEqual({ ok: true, value: null });
	});
});

describe("stale answers", () => {
	test("a late answer of an older read is dropped, a newer one counts", async () => {
		const { frappe, calls } = fake_frappe();
		const api = create_api(frappe);
		const november = api.overview({ period: PERIOD, rule: "15", grouping: "project" });
		const october = api.overview({ period: { month: "2026-10" }, rule: "15", grouping: "project" });
		calls[1].callback({ message: { period: "2026-10" } });
		calls[0].callback({ message: { period: "2026-11" } });
		expect(await october).toEqual({ ok: true, value: { period: "2026-10" } });
		expect(await november).toEqual({ ok: false, stale: true });
	});

	test("an older error is dropped as well", async () => {
		const { frappe, calls } = fake_frappe();
		const api = create_api(frappe);
		const first = api.preview({ customer: "A", period: PERIOD, rule: "15", grouping: "project" });
		api.preview({ customer: "B", period: PERIOD, rule: "15", grouping: "project" });
		calls[0].error({});
		expect(await first).toEqual({ ok: false, stale: true });
	});

	test("the counter is kept per resource and writes are never dropped", async () => {
		const { frappe, calls } = fake_frappe();
		const api = create_api(frappe);
		const entries = api.entries({ customer: "A", period: PERIOD, rule: "15" });
		api.preview({ customer: "A", period: PERIOD, rule: "15", grouping: "project" });
		const first = api.include({ timesheets: ["TS-1"] });
		api.include({ timesheets: ["TS-2"] });
		calls[0].callback({ message: { entries: [] } });
		calls[2].callback({ message: { timesheets: [] } });
		expect(await entries).toEqual({ ok: true, value: { entries: [] } });
		expect(await first).toEqual({ ok: true, value: { timesheets: [] } });
	});
});

describe("errors", () => {
	test.each([
		[undefined, "The server could not be reached. Try again."],
		[{}, "The server could not be reached. Try again."],
		[{ _server_messages: "not json" }, "The server could not be reached. Try again."],
		[{ _server_messages: JSON.stringify(["plain text"]) }, "plain text"],
		[{ _server_messages: JSON.stringify([JSON.stringify({ message: "A" }), JSON.stringify({ message: "B" })]) }, "A B"],
		[{ _server_messages: JSON.stringify([JSON.stringify({ title: "no message" })]) }, "The server could not be reached. Try again."],
	])("the sentence of %p", (response, message) => {
		expect(error_of(response).message).toBe(message);
	});
});

describe("realtime", () => {
	test("the page subscribes to the two events and lets go of them again", () => {
		const { frappe, realtime } = fake_frappe();
		const fetch = () => {};
		const batch = () => {};
		const unsubscribe = create_api(frappe).subscribe({ fetch, batch });
		expect(EVENTS).toEqual({ fetch: "stempelwerk_fetch", batch: "stempelwerk_batch" });
		expect(realtime.on).toEqual([
			["stempelwerk_fetch", fetch],
			["stempelwerk_batch", batch],
		]);
		unsubscribe();
		expect(realtime.off).toEqual(realtime.on);
	});

	test("only the events with a handler are subscribed, and nothing without realtime", () => {
		const { frappe, realtime } = fake_frappe();
		const fetch = () => {};
		create_api(frappe).subscribe({ fetch })();
		expect(realtime.on).toEqual([["stempelwerk_fetch", fetch]]);
		expect(() => create_api({ call() {} }).subscribe({ fetch })()).not.toThrow();
	});
});
