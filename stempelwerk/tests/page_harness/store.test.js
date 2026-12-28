import { describe, expect, test } from "bun:test";
import { reactive } from "vue";
import {
	ANNOUNCED_FOR,
	FETCH_POLL_EVERY,
	FETCH_POLL_FAILURES,
	FRESH_FOR,
	STATUSES,
	STORE_KEY,
	create_store,
	merge_days,
	page_status,
} from "../../public/js/import/store.js";

const TODAY = { month: "2026-12" };
const NORTH = "Muster Nord GmbH";
const SOUTH = "Muster Süd GmbH";
const NOW = new Date(2026, 11, 2, 8, 12);

function total(entries, hours) {
	return { entries, hours };
}

function overview(overrides = {}) {
	return {
		period: { value: "2026-12", first: "2026-12-01", last: "2026-12-31" },
		customer: null,
		company: null,
		export_mark: true,
		totals: {
			all: total(3, 4.5),
			mapped: total(2, 3),
			unmapped: total(1, 1.5),
			stale: total(0, 0),
			mark_set: total(2, 3),
			mark_pending: total(1, 1.5),
		},
		missing: { Customer: 0, Project: 1, Activity: 0, User: 0 },
		customers: [{ customer: "CUST-0001", label: "Muster GmbH", entries: 3, hours: 4.5, unmapped: 1 }],
		without_customer: total(0, 0),
		...overrides,
	};
}

const NOTHING = overview({
	totals: {
		all: total(0, 0),
		mapped: total(0, 0),
		unmapped: total(0, 0),
		stale: total(0, 0),
		mark_set: total(0, 0),
		mark_pending: total(0, 0),
	},
	customers: [],
});

function entry(number, date = "2026-12-01", overrides = {}) {
	return { timesheet: `TS-${number}`, kimai_id: number, date, company: NORTH, hours: 1.5, state: "mapped", missing: [], ...overrides };
}

function page(number, entries, { total: all = entries.length, days } = {}) {
	const remaining = Math.max(0, all - number * 100);
	return {
		page: number,
		page_size: 100,
		total: all,
		remaining,
		more: remaining > 0,
		entries,
		days: days || [...new Set(entries.map((each) => each.date))].map((date) => ({ date, entries: 1, hours: 1.5 })),
	};
}

const ok = (value) => ({ ok: true, value });
const failed = (message, extra = {}) => ({ ok: false, error: { message, type: null, refusal: null, refused: null, ...extra } });
const STALE = { ok: false, stale: true };

// The state of one connection as the server says it, from the facts a test names; that of the only connection where it
// names no company.
function connection(facts) {
	return { company: NORTH, enabled: true, last_run: null, running: false, queued: false, export_mark: true, ...facts };
}

// The answer of fetch_status with one connection in the facts a test names; one with `connections` stays as it is.
function told(answer) {
	return answer.ok && !(answer.value && answer.value.connections) ? ok({ connections: [connection(answer.value)] }) : answer;
}

const only = (state) => (state.connections ? state.connections[0] : undefined);
const last_run = (state) => (only(state) ? only(state).last_run : undefined);

// A stand-in for the API module: every call is noted, and answered by the function the test sets for its method.
function fake_api(answers = {}) {
	const calls = [];
	const api = { calls, answers };
	const defaults = {
		overview: () => ok(overview()),
		entries: (values) => ok(page(values.page, [entry(values.page)])),
		setup_status: () => ok({ connections: [{ company: NORTH, enabled: true, complete: true, ready: true, problems: [], can_open_settings: true }], can_create: true }),
		fetch_status: () => ok({ last_run: { name: "FETCH-1", status: "success" }, running: false, queued: false, export_mark: true }),
		fetch_now: ({ company }) => ok({ connections: [{ company: company || NORTH, queued: true, job: "job-1" }] }),
		map: () => ok({ mapping: "Project-21", mapped: 0, unmapped: 0, not_saved: 0, affected: [], affected_total: 0, affected_more: false }),
	};
	for (const name of Object.keys(defaults)) {
		api[name] = async (values) => {
			calls.push([name, values]);
			const answer = await (answers[name] || defaults[name])(values || {});
			return name === "fetch_status" ? told(answer) : answer;
		};
	}
	return api;
}

function make(answers, { search = "", options = {} } = {}) {
	const api = fake_api(answers);
	const written = [];
	const store = create_store({
		reactive: (value) => value,
		api,
		default_period: () => TODAY,
		write_route: (query, mode) => written.push([query, mode]),
		now: () => NOW,
		// No test waits for a real interval: the ones about the reading of a fetch under way bring their own clock.
		every: () => 1,
		stop_every: () => {},
		...options,
	});
	const on_fetch = store.on_fetch;
	// The event of the only connection, unless a test names another; an event without a word stays one.
	store.on_fetch = (payload) => on_fetch(payload && { company: NORTH, ...payload });
	return { api, store, written, state: store.state, start: () => store.start(search) };
}

function sent(api, name) {
	return api.calls.filter(([method]) => method === name).map(([, values]) => values);
}

// A promise the test settles when it chooses, to hold an answer back.
function deferred() {
	let resolve;
	const promise = new Promise((done) => {
		resolve = done;
	});
	return { promise, resolve };
}

describe("the status of the page", () => {
	test("the store is found under one key and knows four statuses", () => {
		expect(STORE_KEY).toBe("stempelwerk.import.store");
		expect(STATUSES).toEqual(["loading", "ready", "empty", "error"]);
	});

	test("a period with an entry is ready, whatever the filter shows", () => {
		expect(page_status(overview())).toBe("ready");
		expect(page_status({ ...NOTHING, customers: overview().customers })).toBe("ready");
		expect(page_status({ ...NOTHING, without_customer: total(2, 1) })).toBe("ready");
	});

	test("a period without any entry is empty, and so is an answer that names nothing", () => {
		expect(page_status(NOTHING)).toBe("empty");
		expect(page_status({})).toBe("empty");
		expect(page_status(null)).toBe("empty");
	});
});

describe("starting", () => {
	test("before the first answer the page is loading and shows nothing", () => {
		const { state } = make();
		expect(state).toMatchObject({
			route: { period: null, customer: null, state: "all", company: null },
			status: "loading",
			loading: false,
			overview: null,
			list: null,
			setup: null,
			connections: null,
			fetching: false,
			form: null,
			announcement: "",
			loaded_at: null,
		});
	});

	test("an address without a period opens the running month and says so in the address", async () => {
		const { api, state, written, start } = make();
		await start();
		expect(state.route).toEqual({ period: TODAY, customer: null, state: "all", company: null });
		expect(written).toEqual([["period=2026-12", "replace"]]);
		expect(sent(api, "overview")).toEqual([{ period: TODAY, customer: null, company: null }]);
		expect(sent(api, "entries")).toEqual([{ period: TODAY, customer: null, company: null, state: "all", page: 1 }]);
		expect(sent(api, "setup_status")).toHaveLength(1);
		expect(sent(api, "fetch_status")).toHaveLength(1);
	});

	test("an address with a period, a customer and a state is taken as it is", async () => {
		const { api, state, written, start } = make({}, { search: "?period=2026-11&customer=CUST-0001&state=unmapped" });
		await start();
		expect(written).toEqual([]);
		expect(sent(api, "entries")).toEqual([
			{ period: { month: "2026-11" }, customer: "CUST-0001", company: null, state: "unmapped", page: 1 },
		]);
		expect(state.status).toBe("ready");
	});

	test("the answers land in the state, with the moment they arrived", async () => {
		const { state, start } = make();
		await start();
		expect(state.overview).toEqual(overview());
		expect(state.list).toEqual({ ...page(1, [entry(1)]), page_size: undefined });
		expect(state.setup.connections[0].ready).toBe(true);
		expect(last_run(state)).toEqual({ name: "FETCH-1", status: "success" });
		expect(state).toMatchObject({ status: "ready", loading: false, list_loading: false, error: null, loaded_at: NOW });
	});

	test("a period without entries is empty", async () => {
		const { state, start } = make({ overview: () => ok(NOTHING), entries: () => ok(page(1, [])) });
		await start();
		expect(state.status).toBe("empty");
		expect(state.list.entries).toEqual([]);
	});

	test("the first run of the fetch may be missing", async () => {
		const { state, start } = make({ fetch_status: () => ok({ last_run: null }) });
		await start();
		expect(last_run(state)).toBeNull();
		const other = make({ fetch_status: () => ok({}) });
		await other.start();
		expect(last_run(other.state)).toBeNull();
	});
});

describe("failures", () => {
	test("a first overview that fails is the error of the page, with its type and its code", async () => {
		const { state, start } = make({
			overview: () => failed("The period is not valid.", { type: "ValidationError", refusal: "bad_period" }),
		});
		await start();
		expect(state).toMatchObject({
			status: "error",
			error: "The period is not valid.",
			error_type: "ValidationError",
			error_refusal: "bad_period",
			loading: false,
			overview: null,
		});
	});

	test("a failure after data was shown keeps the data, the status and the moment of the data", async () => {
		const { api, store, state, start } = make();
		await start();
		api.answers.overview = () => failed("Offline.");
		await store.refresh();
		expect(state).toMatchObject({ status: "ready", error: "Offline.", error_type: null, loaded_at: NOW });
		expect(state.overview).toEqual(overview());
		api.answers.overview = undefined;
		await store.refresh();
		expect(state.error).toBeNull();
	});

	test("a list that fails says why and keeps what it showed", async () => {
		const { api, store, state, start } = make();
		await start();
		api.answers.entries = () => failed("No list.", { refusal: "bad_page" });
		await store.refresh();
		expect(state.list_error).toBe("No list.");
		expect(state.list.entries).toEqual([entry(1)]);
		expect(state.list_loading).toBe(false);
	});

	test("the setup and the fetch status that cannot be read are kept as failures", async () => {
		const { state, start } = make({
			setup_status: () => failed("Not permitted.", { type: "PermissionError" }),
			fetch_status: () => failed("No status."),
		});
		await start();
		expect(state.setup).toBeNull();
		expect(state.setup_error).toEqual({ message: "Not permitted.", type: "PermissionError" });
		expect(state.fetch_read_error).toBe("No status.");
		expect(last_run(state)).toBeUndefined();
	});

	test("an answer a newer request has overtaken changes nothing", async () => {
		const { state, start } = make({
			overview: () => STALE,
			entries: () => STALE,
			setup_status: () => STALE,
			fetch_status: () => STALE,
		});
		await start();
		expect(state).toMatchObject({ status: "loading", overview: null, list: null, setup: null, setup_error: null });
		expect(last_run(state)).toBeUndefined();
	});
});

describe("moving", () => {
	test("another period asks for everything again and is a step in the history", async () => {
		const { api, store, state, written, start } = make();
		await start();
		api.calls.length = 0;
		await store.change_period({ month: "2026-11" });
		expect(state.route.period).toEqual({ month: "2026-11" });
		expect(written.at(-1)).toEqual(["period=2026-11", "push"]);
		expect(api.calls.map(([name]) => name).sort()).toEqual(["entries", "overview"]);
		await store.shift_period(1);
		expect(state.route.period).toEqual(TODAY);
	});

	test("a customer asks for totals and entries again, in the same view", async () => {
		const { api, store, written, start } = make();
		await start();
		api.calls.length = 0;
		await store.set_customer("CUST-0001");
		expect(written.at(-1)).toEqual(["period=2026-12&customer=CUST-0001", "replace"]);
		expect(sent(api, "overview")).toEqual([{ period: TODAY, customer: "CUST-0001", company: null }]);
		expect(sent(api, "entries")).toEqual([{ period: TODAY, customer: "CUST-0001", company: null, state: "all", page: 1 }]);
	});

	test("a state asks for the entries only: the totals never follow it", async () => {
		const { api, store, state, written, start } = make();
		await start();
		api.calls.length = 0;
		await store.toggle_state("unmapped");
		expect(written.at(-1)).toEqual(["period=2026-12&state=unmapped", "replace"]);
		expect(api.calls).toEqual([["entries", { period: TODAY, customer: null, company: null, state: "unmapped", page: 1 }]]);
		await store.toggle_state("unmapped");
		expect(state.route.state).toBe("all");
		await store.set_state("mark_set");
		expect(state.route.state).toBe("mark_set");
	});

	test("resetting lifts the customer and the state at once", async () => {
		const { store, state, start } = make({}, { search: "?period=2026-12&customer=CUST-0001&state=mapped" });
		await start();
		await store.reset_filters();
		expect(state.route).toEqual({ period: TODAY, customer: null, state: "all", company: null });
	});

	test("a change that changes nothing asks nothing and writes nothing", async () => {
		const { api, store, written, start } = make();
		await start();
		api.calls.length = 0;
		written.length = 0;
		await store.change_period({ month: "2026-13" });
		await store.set_state("all");
		await store.set_customer(null);
		expect(api.calls).toEqual([]);
		expect(written).toEqual([]);
	});

	test("while the next list is on its way the old rows are gone and an open form is closed", async () => {
		const hold = deferred();
		const { api, store, state, start } = make();
		await start();
		store.open_mapping("TS-9");
		api.answers.entries = () => hold.promise;
		const moving = store.set_state("mapped");
		expect(state.list).toBeNull();
		expect(state.list_loading).toBe(true);
		hold.resolve(ok(page(1, [entry(2)])));
		await moving;
		expect(state.list.entries).toEqual([entry(2)]);
		expect(state.list_loading).toBe(false);
	});

	test("the address read again, on back and forward, is the truth and is not written back", async () => {
		const { api, store, state, written, start } = make();
		await start();
		api.calls.length = 0;
		written.length = 0;
		await store.apply_query("?period=2026-11&state=mapped");
		expect(state.route).toEqual({ period: { month: "2026-11" }, customer: null, state: "mapped", company: null });
		expect(written).toEqual([]);
		expect(api.calls.map(([name]) => name).sort()).toEqual(["entries", "overview"]);
		api.calls.length = 0;
		await store.apply_query("?period=2026-11&state=mapped");
		expect(api.calls).toEqual([]);
	});

	test("an address read again without a period opens the running month", async () => {
		const { store, state, written, start } = make({}, { search: "?period=2026-11" });
		await start();
		await store.apply_query("");
		expect(state.route.period).toEqual(TODAY);
		expect(written).toEqual([["period=2026-12", "replace"]]);
	});

	test("a late answer for the place the page has left is dropped", async () => {
		const first = { overview: deferred(), entries: deferred() };
		const { api, store, state, start } = make({ overview: () => first.overview.promise, entries: () => first.entries.promise });
		const starting = start();
		api.answers.overview = () => ok(overview({ customer: "CUST-0001" }));
		api.answers.entries = () => ok(page(1, [entry(7)]));
		await store.set_customer("CUST-0001");
		first.overview.resolve(ok(NOTHING));
		first.entries.resolve(ok(page(1, [entry(1)])));
		await starting;
		expect(state.overview.customer).toBe("CUST-0001");
		expect(state.list.entries).toEqual([entry(7)]);
		expect(state.status).toBe("ready");
	});
});

describe("the company", () => {
	const MINE = { customer: "CUST-0001", label: "Muster GmbH", entries: 1, hours: 1, unmapped: 0 };
	// The overview of each company: the first has the customer, the second has not and has nothing without one.
	const by_company = ({ company }) => ok(overview({ company, customers: company === SOUTH ? [{ ...MINE, customer: "CUST-0009", label: "Probe KG" }] : [MINE] }));

	test("goes with every read, keeps period and state, and is a change of the same view", async () => {
		const { api, store, state, written, start } = make({ overview: by_company }, { search: "?period=2026-11&state=mapped" });
		await start();
		api.calls.length = 0;
		await store.set_company(NORTH);
		expect(state.route).toEqual({ period: { month: "2026-11" }, customer: null, state: "mapped", company: NORTH });
		expect(sent(api, "overview")).toEqual([{ period: { month: "2026-11" }, customer: null, company: NORTH }]);
		expect(sent(api, "entries")[0].company).toBe(NORTH);
		expect(written.at(-1)).toEqual(["period=2026-11&state=mapped&company=Muster+Nord+GmbH", "replace"]);
		api.calls.length = 0;
		await store.set_company(NORTH);
		expect(api.calls).toEqual([]);
	});

	test("a customer the new company knows stays", async () => {
		const { store, state, start } = make({ overview: by_company }, { search: "?period=2026-12&customer=CUST-0001" });
		await start();
		await store.set_company(NORTH);
		expect([state.route.customer, state.announcement]).toEqual(["CUST-0001", ""]);
	});

	test("a customer the new company does not know is let go, and that is said", async () => {
		const { api, store, state, written, start } = make({ overview: by_company }, { search: "?period=2026-12&customer=CUST-0001&state=mapped" });
		await start();
		api.calls.length = 0;
		await store.set_company(SOUTH);
		expect(state.route).toEqual({ period: TODAY, customer: null, state: "mapped", company: SOUTH });
		expect(sent(api, "overview").map((values) => values.customer)).toEqual(["CUST-0001", null]);
		expect(written.at(-1)).toEqual(["period=2026-12&state=mapped&company=Muster+S%C3%BCd+GmbH", "replace"]);
		expect(state.announcement).toBe(`Muster GmbH has no entries at ${SOUTH} in this period. The filter by customer was removed.`);
	});

	test("the same on the state as the page holds it, where Vue hands out its own copies", async () => {
		const { store, state, start } = make({ overview: by_company }, { search: "?period=2026-12&customer=CUST-0001", options: { reactive } });
		await start();
		await store.set_company(SOUTH);
		expect([state.route.customer, state.announcement.startsWith("Muster GmbH has no entries")]).toEqual([null, true]);
		await store.fetch_now(SOUTH);
		await store.on_fetch({ company: SOUTH, last_run: null });
		expect(state.connections.map((one) => one.company)).toEqual([NORTH, SOUTH]);
	});

	test("so is the filter of the entries without a customer where there are none", async () => {
		const { store, state, start } = make({ overview: by_company }, { search: "?period=2026-12&customer=%3Cnone%3E" });
		await start();
		await store.set_company(SOUTH);
		expect(state.route.customer).toBeNull();
		expect(state.announcement).toContain("Without customer has no entries at");
		const kept = make({ overview: ({ company }) => ok(overview({ company, without_customer: total(1, 1) })) }, { search: "?period=2026-12&customer=%3Cnone%3E" });
		await kept.start();
		await kept.store.set_company(SOUTH);
		expect(kept.state.route.customer).toBe("<none>");
	});

	test("a customer unknown to the page is named as the address has it", async () => {
		const { store, state, start } = make({ overview: by_company }, { search: "?period=2026-12&customer=CUST-0404" });
		await start();
		await store.set_company(SOUTH);
		expect(state.announcement).toStartWith("CUST-0404 has no entries at");
	});

	test("nothing is let go for all companies, on an answer that failed, or once the page has moved on", async () => {
		const all = make({ overview: by_company }, { search: `?period=2026-12&customer=CUST-0009&company=${NORTH}` });
		await all.start();
		await all.store.set_company(null);
		expect(all.state.route).toMatchObject({ customer: "CUST-0009", company: null });

		const { api, store, state, start } = make({ overview: by_company }, { search: "?period=2026-12&customer=CUST-0001" });
		await start();
		api.answers.overview = () => failed("Lost.");
		await store.set_company(SOUTH);
		expect(state.route.customer).toBe("CUST-0001");
		api.answers.overview = by_company;
		const first = store.set_company(NORTH);
		const second = store.set_state("mapped");
		await Promise.all([first, second]);
		expect(state.route).toMatchObject({ customer: "CUST-0001", company: NORTH, state: "mapped" });
	});

	test("the rows find their place whichever of setup and state of the fetches answers last", async () => {
		const setup = deferred();
		const run = { name: "FETCH-1", finished: "2026-12-02 08:00:14", status: "success" };
		const { state, start } = make({
			setup_status: () => setup.promise,
			fetch_status: () => ok({ connections: [connection({ last_run: run }), connection({ company: SOUTH, last_run: run })] }),
		});
		const started = start();
		for (let turn = 0; turn < 20; turn += 1) await Promise.resolve();
		expect(state.order.map((row) => row.company)).toEqual([NORTH, SOUTH]);
		const one = { enabled: true, can_open_settings: true };
		setup.resolve(ok({ connections: [{ ...one, company: NORTH, ready: true, problems: [] }, { ...one, company: SOUTH, ready: false, problems: ["token_missing"] }], can_create: true }));
		await started;
		expect(state.order.map((row) => row.company)).toEqual([SOUTH, NORTH]);
	});

	test("one fetch for the choice, and one for a row that failed", async () => {
		const { api, store, state, start } = make({ fetch_status: () => ok({ connections: [connection(), connection({ company: SOUTH })] }) });
		await start();
		await store.fetch_now(SOUTH);
		expect([sent(api, "fetch_now"), state.asked, state.fetching]).toEqual([[{ company: SOUTH }], [SOUTH], true]);
		await store.on_fetch({ company: SOUTH, last_run: null, running: false, queued: false });
		await store.set_company(NORTH);
		await store.fetch_now();
		expect(sent(api, "fetch_now").at(-1)).toEqual({ company: NORTH });
	});

	test("several fetches found ended by one reading are said in one sentence", async () => {
		const ticks = [];
		const both = (facts, run) => ok({ connections: [NORTH, SOUTH].map((company) => connection({ company, ...facts, last_run: run(company) })) });
		const { api, store, state, start } = make({ fetch_status: () => both({ running: true }, () => null) }, { options: { every: (run) => ticks.push(run) } });
		await start();
		expect(state.fetching).toBe(true);
		const fine = { name: "FETCH-2", status: "success", counts: { read: 1 } };
		api.answers.fetch_status = () => both({}, (company) => (company === SOUTH ? { ...fine, status: "failed" } : fine));
		await ticks[0]();
		expect(state.announcement).toBe("1 of 2 connections failed. The overview was updated.");
		await store.fetch_now();
		api.answers.fetch_status = () => both({ running: true }, () => fine);
		await store.read_fetch();
		api.answers.fetch_status = () => both({}, () => fine);
		await ticks.at(-1)();
		expect(state.announcement).toBe("The fetch has finished. The overview was updated.");
	});

	test("a reading while a click is on its way ends nothing", async () => {
		const ticks = [];
		const held = deferred();
		const { api, store, state, start } = make(
			{ fetch_status: () => ok({ connections: [connection({ running: true }), connection({ company: SOUTH })] }), fetch_now: () => held.promise },
			{ options: { every: (run) => ticks.push(run) } }
		);
		await start();
		const asked = store.fetch_now(SOUTH);
		api.calls.length = 0;
		await ticks[0]();
		expect(api.calls).toEqual([]);
		held.resolve(ok({ connections: [{ company: SOUTH, queued: true, job: "job-2" }] }));
		await asked;
		expect(state.asked).toEqual([SOUTH]);
	});

	test("an event of a connection the page does not know yet adds it", async () => {
		const { store, state, start } = make();
		await start();
		await store.on_fetch({ company: SOUTH, enabled: true, last_run: null, running: false, queued: false, export_mark: true });
		expect(state.connections.map((one) => one.company)).toEqual([NORTH, SOUTH]);
	});
});

describe("more entries", () => {
	function paged() {
		return make({
			entries: ({ page: number }) =>
				ok(
					page(number, [entry(number, number === 1 ? "2026-12-02" : "2026-12-01"), entry(number + 10, "2026-12-01")], {
						total: 250,
						days:
							number === 1
								? [
										{ date: "2026-12-02", entries: 1, hours: 1.5 },
										{ date: "2026-12-01", entries: 5, hours: 7.5 },
									]
								: [{ date: "2026-12-01", entries: 5, hours: 7.5 }],
					})
				),
		});
	}

	test("the next page is added below, each day named once", async () => {
		const { api, store, state, start } = paged();
		await start();
		expect(state.list).toMatchObject({ page: 1, total: 250, remaining: 150, more: true });
		expect(await store.load_more()).toBe(true);
		expect(sent(api, "entries").at(-1)).toEqual({ period: TODAY, customer: null, company: null, state: "all", page: 2 });
		expect(state.list).toMatchObject({ page: 2, total: 250, remaining: 50, more: true });
		expect(state.list.entries.map((each) => each.timesheet)).toEqual(["TS-1", "TS-11", "TS-2", "TS-12"]);
		expect(state.list.days.map((day) => day.date)).toEqual(["2026-12-02", "2026-12-01"]);
		expect(state.announcement).toBe("2 more entries loaded. 4 of 250 shown.");
		expect(state.loading_more).toBe(false);
		// The button that asked for them has moved below them: the focus goes on to the first new row.
		expect(state.focus_request).toEqual({ key: "TS-2" });
	});

	test("a page without an entry asks for no focus", async () => {
		const { store, state, start } = make({
			entries: ({ page: number }) => ok(page(number, number === 1 ? [entry(1, "2026-12-02")] : [], { total: 250, days: [] })),
		});
		await start();
		expect(await store.load_more()).toBe(true);
		expect(state.focus_request).toBeNull();
	});

	test("days are merged in the order they come, the later total standing", () => {
		expect(merge_days([{ date: "b", entries: 1 }], [{ date: "b", entries: 2 }, { date: "a", entries: 1 }])).toEqual([
			{ date: "b", entries: 2 },
			{ date: "a", entries: 1 },
		]);
	});

	test("nothing is asked without a list, without more, or while a page is on its way", async () => {
		const { api, store, state, start } = paged();
		expect(await store.load_more()).toBe(false);
		await start();
		const hold = deferred();
		api.answers.entries = () => hold.promise;
		const first = store.load_more();
		expect(state.loading_more).toBe(true);
		expect(await store.load_more()).toBe(false);
		hold.resolve(ok(page(3, [entry(3)], { total: 201 })));
		await first;
		expect(state.list.more).toBe(false);
		api.calls.length = 0;
		expect(await store.load_more()).toBe(false);
		expect(api.calls).toEqual([]);
	});

	test("a page that fails says why, aloud too, and the list stays", async () => {
		const { api, store, state, start } = paged();
		await start();
		api.answers.entries = () => failed("No more.");
		expect(await store.load_more()).toBe(false);
		expect(state.list_error).toBe("No more.");
		expect(state.announcement).toBe("No more.");
		expect(state.list.page).toBe(1);
		expect(state.loading_more).toBe(false);
	});

	test("a page for a list the page has left is dropped", async () => {
		const { api, store, state, start } = paged();
		await start();
		const hold = deferred();
		api.answers.entries = ({ page: number }) => (number === 2 ? hold.promise : ok(page(1, [entry(5)])));
		const more = store.load_more();
		await store.set_state("mapped");
		hold.resolve(ok(page(2, [entry(2)], { total: 250 })));
		expect(await more).toBe(false);
		expect(state.list.entries).toEqual([entry(5)]);
		expect(state.loading_more).toBe(false);
		api.answers.entries = () => STALE;
		state.list.more = true;
		expect(await store.load_more()).toBe(false);
	});
});

describe("the next page and a list that is read again", () => {
	function paged(answers = {}) {
		return make({ entries: ({ page: number }) => ok(page(number, [entry(number)], { total: 250 })), ...answers });
	}

	test("no next page is asked for while the list is read again, and the new list is shown", async () => {
		const { api, store, state, start } = paged();
		await start();
		const hold = deferred();
		api.answers.entries = () => hold.promise;
		const result = store.on_fetch({ last_run: null, running: false, queued: false });
		expect(state.list_loading).toBe(true);
		api.calls.length = 0;
		const more = store.load_more();
		expect(sent(api, "entries")).toEqual([]);
		expect(state.loading_more).toBe(false);
		hold.resolve(ok(page(1, [entry(7)], { total: 250 })));
		expect(await more).toBe(false);
		await result;
		expect(state.list_loading).toBe(false);
		expect(state.list.entries).toEqual([entry(7)]);
	});

	test("a read of the list that comes back overtaken with no newer one under way is over", async () => {
		const { api, store, state, start } = paged();
		await start();
		api.answers.entries = () => STALE;
		await store.refresh();
		expect(state.list_loading).toBe(false);
		expect(state.list.entries).toEqual([entry(1)]);
	});

	test("a read of the list that a newer one has overtaken leaves the list loading for that one", async () => {
		const { api, store, state, start } = paged();
		await start();
		const first = deferred();
		const second = deferred();
		const answers = [first, second];
		api.answers.entries = () => answers.shift().promise;
		const older = store.refresh();
		const newer = store.refresh();
		first.resolve(STALE);
		await older;
		expect(state.list_loading).toBe(true);
		second.resolve(ok(page(1, [entry(9)])));
		await newer;
		expect(state.list_loading).toBe(false);
		expect(state.list.entries).toEqual([entry(9)]);
	});
});

describe("a state of the fetch that cannot be read", () => {
	test("is kept apart from a failed fetch, and reading it again starts no fetch", async () => {
		const { api, store, state, start } = make({ fetch_status: () => failed("No status.") });
		await start();
		expect(state.fetch_read_error).toBe("No status.");
		expect(state.fetch_error).toBeNull();
		expect(last_run(state)).toBeUndefined();
		api.calls.length = 0;
		await store.read_fetch();
		expect(state.fetch_read_error).toBe("No status.");
		api.answers.fetch_status = () => ok({ last_run: { name: "FETCH-3", status: "success" }, running: false, queued: false, export_mark: true });
		await store.read_fetch();
		expect(sent(api, "fetch_status")).toHaveLength(2);
		expect(sent(api, "fetch_now")).toEqual([]);
		expect(state.fetch_read_error).toBeNull();
		expect(last_run(state)).toEqual({ name: "FETCH-3", status: "success" });
		expect(state.fetching).toBe(false);
	});

	test("a fetch the server refuses is the failure of a fetch, not of the reading", async () => {
		const { store, state, start } = make({ fetch_now: () => failed("Switched off.") });
		await start();
		await store.fetch_now();
		expect(state.fetch_error).toBe("Switched off.");
		expect(state.fetch_read_error).toBeNull();
	});
});

describe("fetching", () => {
	test("a fetch is asked for once and stays running until its result arrives", async () => {
		const { api, store, state, start } = make();
		await start();
		expect(await store.fetch_now()).toBe(true);
		expect(state.fetching).toBe(true);
		expect(await store.fetch_now()).toBe(false);
		expect(sent(api, "fetch_now")).toHaveLength(1);
	});

	test("an answer asked for before the click does not end the fetch", async () => {
		const { api, store, state, start } = make();
		await start();
		const held = deferred();
		api.answers.fetch_status = () => held.promise;
		const back = store.resume("");
		expect(await store.fetch_now()).toBe(true);
		held.resolve(ok({ last_run: { name: "FETCH-1", status: "success" }, running: false, queued: false, export_mark: true }));
		await back;
		expect(state.fetching).toBe(true);
	});

	test("the result of an earlier fetch that arrives before the answer to the click does not end it", async () => {
		const held = deferred();
		const { store, state, start } = make({ fetch_now: () => held.promise });
		await start();
		const asked = store.fetch_now();
		await store.on_fetch({ last_run: { name: "FETCH-1", status: "success" }, running: false, queued: false });
		held.resolve(ok({ connections: [{ company: NORTH, queued: true, job: "job-2" }] }));
		expect(await asked).toBe(true);
		expect(state.fetching).toBe(true);
	});

	test("an answer to the click that arrives once the page is gone starts nothing", async () => {
		const held = deferred();
		const { store, state, start } = make({ fetch_now: () => held.promise });
		await start();
		const asked = store.fetch_now();
		store.stop();
		held.resolve(ok({ connections: [{ company: NORTH, queued: true, job: "job-2" }] }));
		await asked;
		expect(state.fetching).toBe(false);
	});

	test("a click the server refuses leaves the last run that an answer on its way names", async () => {
		const held = deferred();
		const { store, state, start } = make({ fetch_status: () => held.promise, fetch_now: () => failed("Switched off.") });
		const started = start();
		expect(await store.fetch_now()).toBe(false);
		held.resolve(ok({ last_run: { name: "FETCH-1", status: "success" }, running: false, queued: false, export_mark: true }));
		await started;
		expect([last_run(state).name, only(state).export_mark, state.fetching, state.fetch_error]).toEqual(["FETCH-1", true, false, "Switched off."]);
	});

	test("an answer asked for before the click does not replace the run an event named since", async () => {
		const held = deferred();
		const { api, store, state, start } = make();
		await start();
		api.answers.fetch_status = () => held.promise;
		const back = store.resume("");
		await store.fetch_now();
		await store.on_fetch({ last_run: { name: "FETCH-2", status: "success" }, running: false, queued: false });
		held.resolve(ok({ last_run: { name: "FETCH-1", status: "success" }, running: false, queued: false, export_mark: true }));
		await back;
		expect(last_run(state).name).toBe("FETCH-2");
	});

	test("a fetch the server refuses says why and is over", async () => {
		const { store, state, start } = make({ fetch_now: () => failed("Switched off.") });
		await start();
		expect(await store.fetch_now()).toBe(false);
		expect(state).toMatchObject({ fetching: false, fetch_error: "Switched off.", announcement: "Switched off." });
	});

	test("the result reloads totals and every page shown, with the same filters, and is said aloud", async () => {
		const { api, store, state, start } = make(
			{ entries: ({ page: number }) => ok(page(number, [entry(number)], { total: 150 })) },
			{ search: "?period=2026-12&state=mapped" }
		);
		await start();
		await store.load_more();
		await store.fetch_now();
		api.calls.length = 0;
		const run = { name: "FETCH-2", status: "partial", counts: { read: 7, unmapped: 1, export_pending: 2 }, error: null };
		await store.on_fetch({ last_run: run, running: false, queued: false, export_mark: true });
		expect(state.fetching).toBe(false);
		expect(state.fetch_error).toBeNull();
		expect(last_run(state)).toEqual(run);
		expect(sent(api, "overview")).toHaveLength(1);
		expect(sent(api, "entries").map((values) => [values.state, values.page])).toEqual([
			["mapped", 1],
			["mapped", 2],
		]);
		expect(state.list).toMatchObject({ page: 2, total: 150, more: false });
		expect(state.list.entries.map((each) => each.timesheet)).toEqual(["TS-1", "TS-2"]);
		expect(state.announcement).toBe("The fetch has finished: 7 read, 1 unmapped, 2 marks pending. The overview was updated.");
	});

	test("a fetch that runs or waits when the page opens is under way without a click", async () => {
		for (const status of [{ running: true, queued: false }, { running: false, queued: true }]) {
			const { store, state, start } = make({ fetch_status: () => ok({ last_run: null, export_mark: true, ...status }) });
			await start();
			expect(state.fetching).toBe(true);
			expect(await store.fetch_now()).toBe(false);
		}
		const idle = make();
		await idle.start();
		expect(idle.state.fetching).toBe(false);
	});

	test("the state of the fetch says whether the export mark is on, before and after a run", async () => {
		const { store, state, start } = make({ fetch_status: () => ok({ last_run: null, running: false, queued: false, export_mark: false }) });
		expect(state.connections).toBeNull();
		await start();
		expect(only(state).export_mark).toBe(false);
		await store.on_fetch({ last_run: null, running: false, queued: false, export_mark: true });
		expect(only(state).export_mark).toBe(true);
		await store.on_fetch({ last_run: null });
		expect(only(state).export_mark).toBe(true);
	});

	test("a run that ended while another fetch still waits leaves the fetch under way", async () => {
		const { store, state, start } = make();
		await start();
		await store.fetch_now();
		await store.on_fetch({ last_run: null, running: false, queued: true, export_mark: true });
		expect(state.fetching).toBe(true);
		await store.on_fetch({ last_run: null, running: false, queued: false, export_mark: true });
		expect(state.fetching).toBe(false);
	});

	test("rows the result brings are new for 600 ms; the rows before it are not", async () => {
		const timers = [];
		const { api, store, state, start } = make({}, { options: { later: (run, after) => after === FRESH_FOR && timers.push([run, after]) } });
		await start();
		expect(state.fresh).toEqual([]);
		api.answers.entries = () => ok(page(1, [entry(8), entry(1), entry(9)]));
		await store.on_fetch({ last_run: null });
		expect(state.fresh).toEqual(["TS-8", "TS-9"]);
		expect(timers.map(([, after]) => after)).toEqual([600]);
		// A later result takes over; the timer of the earlier one does not clear its rows.
		api.answers.entries = () => ok(page(1, [entry(7), entry(8), entry(1), entry(9)]));
		await store.on_fetch({ last_run: null });
		expect(state.fresh).toEqual(["TS-7"]);
		timers[0][0]();
		expect(state.fresh).toEqual(["TS-7"]);
		timers[1][0]();
		expect(state.fresh).toEqual([]);
	});

	test("a result that brings no row, fails to load, or arrives before a list marks nothing new", async () => {
		const timers = [];
		const { api, store, state, start } = make({}, { options: { later: (run, after) => after === FRESH_FOR && timers.push(run) } });
		await store.on_fetch({ last_run: null });
		expect(state.fresh).toEqual([]);
		await start();
		await store.on_fetch({ last_run: null });
		api.answers.entries = () => failed("Lost.");
		await store.on_fetch({ last_run: null });
		expect(state.fresh).toEqual([]);
		expect(timers).toEqual([]);
	});

	test("a result without a run keeps the run the page knows", async () => {
		const { store, state, start } = make();
		await start();
		await store.on_fetch(undefined);
		expect(last_run(state)).toEqual({ name: "FETCH-1", status: "success" });
		await store.on_fetch({ last_run: null });
		expect(last_run(state)).toBeNull();
	});

	test("reloading several pages stops at the page that fails and keeps the list", async () => {
		const { api, store, state, start } = make({
			entries: ({ page: number }) => ok(page(number, [entry(number)], { total: 250 })),
		});
		await start();
		await store.load_more();
		api.answers.entries = ({ page: number }) => (number === 1 ? ok(page(1, [entry(9)], { total: 250 })) : failed("Page lost."));
		await store.on_fetch({ last_run: null });
		expect(state.list_error).toBe("Page lost.");
		expect(state.list.entries.map((each) => each.timesheet)).toEqual(["TS-1", "TS-2"]);
	});
});

describe("the mapping form and the live region", () => {
	test("an unmapped entry opens the form on its first missing kind, or on the kind asked for", async () => {
		const rows = [entry(1), entry(2, "2026-12-01", { state: "unmapped", missing: ["Project", "Activity"] })];
		const { store, state, start } = make({ entries: () => ok(page(1, rows)) });
		await start();
		expect(store.open_mapping("TS-2")).toBe(true);
		expect(state.form).toEqual({ timesheet: "TS-2", kind: "Project" });
		expect(store.open_mapping("TS-2", "Activity")).toBe(true);
		expect(state.form).toEqual({ timesheet: "TS-2", kind: "Activity" });
		store.close_form();
		expect(state.form).toBeNull();
	});

	test("nothing opens for a mapped entry, an unknown one, a kind that is not missing, or without a list", async () => {
		const rows = [entry(1), entry(2, "2026-12-01", { state: "unmapped", missing: ["Project"] })];
		const { store, state, start } = make({ entries: () => ok(page(1, rows)) });
		expect(store.open_mapping("TS-2")).toBe(false);
		await start();
		expect(store.open_mapping("TS-1")).toBe(false);
		expect(store.open_mapping("TS-404")).toBe(false);
		expect(store.open_mapping("TS-2", "User")).toBe(false);
		expect(state.form).toBeNull();
	});

	test("what is announced is the text of the one live region", () => {
		const { store, state } = make();
		store.announce("Done.");
		expect(state.announcement).toBe("Done.");
	});

	test("the desk is asked once whether the user may read the fetch log and the mappings, and without an answer nobody may", () => {
		const asked = [];
		const allowed = make({}, { options: { can_read: (doctype) => (asked.push(doctype), true) } });
		expect(allowed.state.can_read_fetch_log).toBe(true);
		expect(allowed.state.can_read_mappings).toBe(true);
		expect(asked).toEqual(["Kimai Fetch Log", "Kimai Mapping"]);
		for (const answer of [false, undefined]) expect(make({}, { options: { can_read: () => answer } }).state.can_read_mappings).toBe(false);
		expect(make().state.can_read_mappings).toBe(false);
		expect(make({}, { options: { can_read: () => false } }).state.can_read_fetch_log).toBe(false);
		expect(make({}, { options: { can_read: () => undefined } }).state.can_read_fetch_log).toBe(false);
		expect(make().state.can_read_fetch_log).toBe(false);
	});

	test("the store works with its defaults alone", async () => {
		const api = fake_api();
		const store = create_store({ reactive: (value) => value, api, default_period: () => TODAY });
		await store.start("");
		expect(store.state.loaded_at).toBeInstanceOf(Date);
	});
});

// A sentence in the live region is read out when it changes; left standing, it would be found there long after it
// stopped being true. So it leaves after a while, and at once when what it spoke of is over.
describe("the live region lets go of what it said", () => {
	function made(answers) {
		const timers = [];
		const own = make(answers, { options: { later: (run, after) => after === ANNOUNCED_FOR && timers.push(run) } });
		return { timers, ...own };
	}

	test("a sentence leaves after a while", () => {
		const { timers, store, state } = made();
		store.announce("2 more entries loaded.");
		expect(state.announcement).toBe("2 more entries loaded.");
		expect(timers).toHaveLength(1);
		expect(ANNOUNCED_FOR).toBeGreaterThanOrEqual(5000);
		timers[0]();
		expect(state.announcement).toBe("");
	});

	test("a later sentence takes over: the timer of the one before clears nothing", () => {
		const { timers, store, state } = made();
		store.announce("One.");
		store.announce("Two.");
		timers[0]();
		expect(state.announcement).toBe("Two.");
		timers[1]();
		expect(state.announcement).toBe("");
	});

	test("emptying the region sets no timer", () => {
		const { timers, store, state } = made();
		store.announce("One.");
		store.announce("");
		expect(state.announcement).toBe("");
		expect(timers).toHaveLength(1);
		timers[0]();
		expect(state.announcement).toBe("");
	});

	test("the result of a fetch leaves like any other sentence", async () => {
		const { timers, store, state, start } = made();
		await start();
		await store.on_fetch({ last_run: null, running: false, queued: false, export_mark: true });
		expect(state.announcement).toBe("The fetch has finished. The overview was updated.");
		timers.at(-1)();
		expect(state.announcement).toBe("");
	});

	test("another state, customer or period empties the region at once", async () => {
		const { store, state, start } = made();
		await start();
		for (const move of [
			() => store.set_state("unmapped"),
			() => store.set_customer("CUST-1"),
			() => store.shift_period(-1),
			() => store.apply_query("?period=2026-10"),
		]) {
			store.announce("The fetch has finished. The overview was updated.");
			await move();
			expect(state.announcement).toBe("");
		}
	});

	test("a move that changes nothing leaves the region as it is", async () => {
		const { store, state, start } = made();
		await start();
		store.announce("Period: December 2026");
		await store.set_state("all");
		expect(state.announcement).toBe("Period: December 2026");
	});

	test("a fetch asked for replaces what was said about the one before", async () => {
		const { store, state, start } = made();
		await start();
		store.announce("The fetch has finished. The overview was updated.");
		await store.fetch_now();
		expect(state.announcement).toBe("Fetching from Kimai…");
	});
});

// The realtime event may never arrive: the socket is down, or the tab slept through it. While a fetch is under way
// the store reads its state again at a fixed pace, one request at a time, and lets go when it is over.
describe("a fetch whose result never arrives", () => {
	const IDLE = { last_run: { name: "FETCH-2", status: "success", counts: { read: 4 }, error: null }, running: false, queued: false, export_mark: true };

	// The intervals the store asked for and the ones it gave back; tick() runs what is still set.
	function clock() {
		const set = [];
		const cleared = [];
		return {
			set,
			cleared,
			options: {
				every: (run, pace) => set.push({ run, pace }),
				stop_every: (id) => cleared.push(id),
			},
			running: () => set.map((each, index) => index + 1).filter((id) => !cleared.includes(id)),
			tick: () => Promise.all(set.filter((each, index) => !cleared.includes(index + 1)).map((each) => each.run())),
		};
	}

	function made(answers = {}) {
		const time = clock();
		return { time, ...make(answers, { options: time.options }) };
	}

	test("nothing is read again while no fetch is under way", async () => {
		const { time, api, start } = made();
		await start();
		expect(time.set).toEqual([]);
		expect(sent(api, "fetch_status")).toHaveLength(1);
	});

	test("a fetch asked for here is read again at a fixed pace until the server says it is over", async () => {
		const { time, api, store, state, start } = made();
		await start();
		api.answers.fetch_status = () => ok({ last_run: null, running: false, queued: true, export_mark: true });
		await store.fetch_now();
		expect(time.set.map((each) => each.pace)).toEqual([FETCH_POLL_EVERY]);
		expect(FETCH_POLL_EVERY).toBeGreaterThanOrEqual(3000);
		expect(sent(api, "fetch_status")).toHaveLength(1);

		api.calls.length = 0;
		await time.tick();
		expect(sent(api, "fetch_status")).toHaveLength(1);
		expect(state.fetching).toBe(true);
		expect(sent(api, "overview")).toHaveLength(0);
		api.answers.fetch_status = () => ok({ last_run: null, running: true, queued: false, export_mark: true });
		await time.tick();
		expect(state.fetching).toBe(true);
		expect(time.running()).toEqual([1]);

		api.answers.fetch_status = () => ok(IDLE);
		await time.tick();
		expect(state.fetching).toBe(false);
		expect(last_run(state)).toEqual(IDLE.last_run);
		expect(sent(api, "overview")).toHaveLength(1);
		expect(sent(api, "entries")).toHaveLength(1);
		expect(state.announcement).toBe("The fetch has finished: 4 read. The overview was updated.");
		expect(time.running()).toEqual([]);
		expect(time.set).toHaveLength(1);
	});

	test("a fetch that runs or waits when the page opens is read again too", async () => {
		const { time, state, start } = made({ fetch_status: () => ok({ last_run: null, running: true, queued: false, export_mark: true }) });
		await start();
		expect(state.fetching).toBe(true);
		expect(time.running()).toEqual([1]);
	});

	test("the event that does arrive ends the reading, and a run that left another waiting keeps the one interval", async () => {
		const { time, api, store, start } = made();
		await start();
		await store.fetch_now();
		await store.on_fetch({ last_run: null, running: false, queued: true, export_mark: true });
		expect(time.set).toHaveLength(1);
		expect(time.running()).toEqual([1]);
		await store.on_fetch(IDLE);
		expect(time.running()).toEqual([]);
		// A tick that was already on its way asks for nothing.
		api.calls.length = 0;
		await time.set[0].run();
		expect(api.calls).toEqual([]);
	});

	test("an answer the event has overtaken changes nothing", async () => {
		const { time, api, store, state, start } = made();
		await start();
		await store.fetch_now();
		const held = deferred();
		api.answers.fetch_status = () => held.promise;
		const tick = time.tick();
		await store.on_fetch(IDLE);
		api.calls.length = 0;
		held.resolve(ok({ last_run: { name: "FETCH-OLD", status: "success" }, running: false, queued: false, export_mark: true }));
		await tick;
		expect(last_run(state)).toEqual(IDLE.last_run);
		expect(api.calls).toEqual([]);
	});

	test("one request at a time: a tick while the answer of the one before is on its way asks for nothing", async () => {
		const { time, api, store, state, start } = made();
		await start();
		await store.fetch_now();
		api.calls.length = 0;
		const held = deferred();
		api.answers.fetch_status = () => held.promise;
		const first = time.tick();
		await time.tick();
		expect(sent(api, "fetch_status")).toHaveLength(1);
		held.resolve(ok(IDLE));
		await first;
		expect(state.fetching).toBe(false);
	});

	test("a fetch the server refuses is not read again", async () => {
		const { time, store, start } = made({ fetch_now: () => failed("Switched off.") });
		await start();
		await store.fetch_now();
		expect(time.running()).toEqual([]);
	});

	test("an answer that is stale or fails leaves the fetch under way for the next tick", async () => {
		const { time, api, store, state, start } = made();
		await start();
		await store.fetch_now();
		api.answers.fetch_status = () => STALE;
		await time.tick();
		api.answers.fetch_status = () => failed("Lost.");
		await time.tick();
		expect(state).toMatchObject({ fetching: true, fetch_error: null });
		expect(time.running()).toEqual([1]);
	});

	test("after too many failures in a row the reading ends and the failure is said, with the way to try again", async () => {
		const { time, api, store, state, start } = made();
		await start();
		await store.fetch_now();
		api.answers.fetch_status = () => failed("The server could not be reached. Try again.");
		for (let count = 1; count < FETCH_POLL_FAILURES; count += 1) await time.tick();
		expect(state.fetching).toBe(true);
		// An answer in between starts the count anew.
		api.answers.fetch_status = () => ok({ last_run: null, running: true, queued: false, export_mark: true });
		await time.tick();
		api.answers.fetch_status = () => failed("The server could not be reached. Try again.");
		for (let count = 1; count < FETCH_POLL_FAILURES; count += 1) await time.tick();
		expect(state.fetching).toBe(true);
		expect(time.running()).toEqual([1]);
		await time.tick();
		expect(state).toMatchObject({
			fetching: false,
			fetch_read_error: "The server could not be reached. Try again.",
			fetch_error: null,
			announcement: "The server could not be reached. Try again.",
		});
		expect(time.running()).toEqual([]);
		expect(FETCH_POLL_FAILURES).toBeGreaterThanOrEqual(3);
		// Trying again starts a new reading.
		api.answers.fetch_status = () => ok(IDLE);
		expect(await store.fetch_now()).toBe(true);
		expect(time.running()).toEqual([2]);
	});

	// The reading of a fetch under way has given up after too many failures in a row.
	async function given_up(answers = {}) {
		const all = made(answers);
		await all.start();
		await all.store.fetch_now();
		all.api.answers.fetch_status = () => failed("The server could not be reached. Try again.");
		for (let count = 1; count <= FETCH_POLL_FAILURES; count += 1) await all.time.tick();
		expect(all.state).toMatchObject({ fetching: false, fetch_read_error: "The server could not be reached. Try again." });
		all.api.calls.length = 0;
		return all;
	}

	test("reading the state again after the reading gave up takes the result of a fetch that ended meanwhile: totals and list are read again", async () => {
		const { api, store, state } = await given_up();
		api.answers.fetch_status = () => ok(IDLE);
		api.answers.overview = () => ok(overview({ customer: "after" }));
		api.answers.entries = (values) => ok(page(values.page, [entry(1), entry(7)]));
		await store.read_fetch();
		expect(sent(api, "fetch_status")).toHaveLength(1);
		expect(sent(api, "fetch_now")).toEqual([]);
		expect(sent(api, "overview")).toHaveLength(1);
		expect(sent(api, "entries")).toHaveLength(1);
		expect(last_run(state)).toEqual(IDLE.last_run);
		expect(state.overview.customer).toBe("after");
		expect(state.list.entries).toEqual([entry(1), entry(7)]);
		expect(state.fresh).toEqual(["TS-7"]);
		expect(state).toMatchObject({ fetching: false, fetch_read_error: null, fetch_error: null });
		// The result is taken once: reading the state once more reads the state alone.
		api.calls.length = 0;
		await store.read_fetch();
		expect(api.calls.map(([name]) => name)).toEqual(["fetch_status"]);
	});

	test("reading the state again after the reading gave up follows a fetch that still runs, and its end is taken as ever", async () => {
		const { time, api, store, state } = await given_up();
		api.answers.fetch_status = () => ok({ last_run: null, running: true, queued: false, export_mark: true });
		await store.read_fetch();
		expect(api.calls.map(([name]) => name)).toEqual(["fetch_status"]);
		expect(state).toMatchObject({ fetching: true, fetch_read_error: null });
		expect(time.running()).toEqual([2]);
		api.calls.length = 0;
		api.answers.fetch_status = () => ok(IDLE);
		await time.tick();
		expect(sent(api, "overview")).toHaveLength(1);
		expect(sent(api, "entries")).toHaveLength(1);
		expect(last_run(state)).toEqual(IDLE.last_run);
	});

	test("a result the event brought after the reading gave up is not taken a second time", async () => {
		const { api, store, state } = await given_up();
		await store.on_fetch(IDLE);
		expect(state.fetch_read_error).toBeNull();
		api.calls.length = 0;
		api.answers.fetch_status = () => ok(IDLE);
		await store.read_fetch();
		expect(api.calls.map(([name]) => name)).toEqual(["fetch_status"]);
	});

	test("an event that overtakes the reading after it gave up leaves the answer nothing to take", async () => {
		const { api, store, state } = await given_up();
		const held = deferred();
		api.answers.fetch_status = () => held.promise;
		const reading = store.read_fetch();
		await store.on_fetch(IDLE);
		api.calls.length = 0;
		held.resolve(ok(IDLE));
		await reading;
		expect(api.calls).toEqual([]);
		expect(last_run(state)).toEqual(IDLE.last_run);
	});

	test("a state that could not be read with no fetch followed is read again alone: nothing else is loaded", async () => {
		const { api, store, state, start } = made({ fetch_status: () => failed("No status.") });
		await start();
		api.calls.length = 0;
		api.answers.fetch_status = () => ok(IDLE);
		await store.read_fetch();
		expect(api.calls.map(([name]) => name)).toEqual(["fetch_status"]);
		expect(last_run(state)).toEqual(IDLE.last_run);
	});

	test("the page that goes lets go of the interval, and nothing is set after it", async () => {
		const { time, store, start } = made();
		await start();
		store.stop();
		expect(time.cleared).toEqual([]);
		await store.fetch_now();
		expect(time.running()).toEqual([1]);
		store.stop();
		expect(time.running()).toEqual([]);
		store.stop();
		expect(time.cleared).toEqual([1]);
	});
});

describe("saving a mapping", () => {
	const REQUEST = { company: NORTH, kind: "Project", kimai_id: 21, target: "PROJ-0001" };
	const WAITING = { state: "unmapped", missing: ["Project"], project: { value: null, label: null, kimai: { id: 21, name: "Website" } } };
	const rows = () => [entry(1, "2026-12-02", WAITING), entry(2, "2026-12-02", WAITING), entry(3, "2026-12-01")];
	const result = (overrides = {}) => ({
		mapping: "Project-21",
		mapped: 2,
		unmapped: 0,
		not_saved: 0,
		affected: [
			{ timesheet: "TS-1", state: "mapped", missing: [], stale: null },
			{ timesheet: "TS-2", state: "mapped", missing: [], stale: null },
		],
		affected_total: 2,
		affected_more: false,
		...overrides,
	});

	async function opened(answers = {}, search = "") {
		const made = make({ entries: (values) => ok(page(values.page, rows())), map: () => ok(result()), ...answers }, { search });
		await made.start();
		made.store.open_mapping("TS-1");
		made.api.calls.length = 0;
		return made;
	}

	test("sends the request, switches every row of the Kimai value without a fetch and closes the form", async () => {
		const { api, store, state } = await opened({ entries: (values) => ok(page(values.page, rows())), map: () => ok(result()) }, "?state=unmapped");
		expect(await store.save_mapping(REQUEST)).toBe(true);
		expect(sent(api, "map")).toEqual([REQUEST]);
		expect(sent(api, "fetch_now")).toEqual([]);
		expect(state.list.entries.map((each) => each.state)).toEqual(["mapped", "mapped", "mapped"]);
		expect(state.list.entries[1].project.value).toBe("PROJ-0001");
		expect(state.form).toBeNull();
		expect(state.saving).toBe(false);
		expect(state.form_error).toBeNull();
	});

	test("under the filter of the unmapped entries the rows stay where they are: only the totals are read again", async () => {
		const { api, store, state } = await opened({}, "?state=unmapped");
		await store.save_mapping(REQUEST);
		expect(sent(api, "overview")).toHaveLength(1);
		expect(sent(api, "entries")).toEqual([]);
		expect(state.list.entries).toHaveLength(3);
	});

	test("under any other view the pages shown are read again too, for the labels the mapping brings", async () => {
		const { api, store } = await opened();
		await store.save_mapping(REQUEST);
		expect(sent(api, "overview")).toHaveLength(1);
		expect(sent(api, "entries").map((values) => values.page)).toEqual([1]);
	});

	test("an answer cut at the most rows it names patches nothing and reads the entries again, under every filter", async () => {
		const cut = () => ok(result({ affected_more: true, affected_total: 800 }));
		const { api, store, state } = await opened({ map: cut }, "?state=unmapped");
		const before = state.list.entries;
		const asked = deferred();
		api.answers.entries = () => asked.promise;
		const saving = store.save_mapping(REQUEST);
		await Promise.resolve();
		await Promise.resolve();
		expect(state.list.entries).toBe(before);
		asked.resolve(ok(page(1, [entry(9)])));
		await saving;
		expect(state.list.entries.map((each) => each.timesheet)).toEqual(["TS-9"]);
	});

	test("the focus is asked back to the row, and the result is said aloud", async () => {
		const { store, state } = await opened();
		await store.save_mapping(REQUEST);
		expect(state.focus_request.key).toBe("TS-1");
		expect(state.announcement).toBe("Mapping saved. 2 entries are mapped now.");
		const first = state.focus_request;
		store.request_focus("TS-1");
		expect(state.focus_request).not.toBe(first);
	});

	test("a failure stands in the form, which stays open, and nothing changes", async () => {
		const refusal = () => failed("Project PROJ-0001 not found.", { type: "ValidationError", refusal: "bad_target" });
		const { api, store, state } = await opened({ map: refusal });
		expect(await store.save_mapping(REQUEST)).toBe(false);
		expect(state.form).toEqual({ timesheet: "TS-1", kind: "Project" });
		expect(state.form_error).toEqual({ message: "Project PROJ-0001 not found.", type: "ValidationError", refusal: "bad_target" });
		expect(state.list.entries[0].state).toBe("unmapped");
		expect(state.saving).toBe(false);
		expect(sent(api, "overview")).toEqual([]);
		expect(state.focus_request).toBeNull();
	});

	test("a user who may not map is refused with the code the form reads", async () => {
		const { store, state } = await opened({ map: () => failed("Not permitted", { type: "PermissionError", refusal: "not_permitted" }) });
		await store.save_mapping(REQUEST);
		expect(state.form_error.refusal).toBe("not_permitted");
		expect(state.form).not.toBeNull();
	});

	test("opening, switching the kind and closing clear the failure of the form", async () => {
		const { store, state } = await opened({ map: () => failed("No.") });
		await store.save_mapping(REQUEST);
		store.open_mapping("TS-2");
		expect(state.form_error).toBeNull();
		await store.save_mapping(REQUEST);
		store.close_form();
		expect(state.form_error).toBeNull();
	});

	test("nothing is sent without an open form or while a mapping is on its way", async () => {
		const held = deferred();
		const { api, store, state } = await opened({ map: () => held.promise });
		const first = store.save_mapping(REQUEST);
		expect(state.saving).toBe(true);
		expect(await store.save_mapping(REQUEST)).toBe(false);
		held.resolve(ok(result()));
		await first;
		expect(sent(api, "map")).toHaveLength(1);
		expect(await store.save_mapping(REQUEST)).toBe(false);
	});

	test("a mapping saved after the form was closed still switches the rows, without moving the focus", async () => {
		const held = deferred();
		const { store, state } = await opened({ map: () => held.promise }, "?state=unmapped");
		const saving = store.save_mapping(REQUEST);
		store.close_form();
		held.resolve(ok(result()));
		expect(await saving).toBe(true);
		expect(state.list.entries[0].state).toBe("mapped");
		expect(state.focus_request).toBeNull();
	});

	test("a mapping saved after the page moved on leaves the new list alone", async () => {
		const held = deferred();
		const { store, state } = await opened({ map: () => held.promise });
		const saving = store.save_mapping(REQUEST);
		const moved = store.set_state("mapped");
		held.resolve(ok(result()));
		await Promise.all([saving, moved]);
		expect(state.route.state).toBe("mapped");
		expect(state.list.entries).toHaveLength(3);
	});

	test("a next page on its way when the rows switch is let go", async () => {
		const held = deferred();
		const { api, store, state } = await opened({ entries: (values) => ok(page(values.page, rows(), { total: 250 })) }, "?state=unmapped");
		api.answers.entries = () => held.promise;
		const more = store.load_more();
		await store.save_mapping(REQUEST);
		held.resolve(ok(page(2, [entry(7)], { total: 250 })));
		expect(await more).toBe(false);
		expect(state.loading_more).toBe(false);
	});
});

describe("the entry that held the focus", () => {
	test("is kept, and takes the focus back when the page is shown again", async () => {
		const { api, store, state, start } = make({}, { search: "?period=2026-12" });
		await start();
		expect(state.active_entry).toBeNull();
		store.set_active("TS-1");
		expect(state.active_entry).toBe("TS-1");
		await store.resume("?period=2026-12");
		expect(state.focus_request).toEqual({ key: "TS-1" });
	});

	test("a page shown again at the same address reads the totals, every page shown and the state of the fetch again", async () => {
		const { api, store, state, start } = make(
			{ entries: ({ page: number }) => ok(page(number, [entry(number)], { total: 250 })) },
			{ search: "?period=2026-12&state=mapped" }
		);
		await start();
		await store.load_more();
		store.set_active("TS-2");
		const shown = state.list;
		api.calls.length = 0;
		// What changed elsewhere meanwhile: a Timesheet was deleted, and a fetch ran.
		api.answers.entries = ({ page: number }) => ok(page(number, [entry(number + 20)], { total: 250 }));
		api.answers.overview = () => ok(overview({ customers: [] }));
		api.answers.fetch_status = () => ok({ last_run: { name: "FETCH-2", status: "success" }, running: false, queued: false, export_mark: false });
		const hold = deferred();
		const answer = api.answers.overview;
		api.answers.overview = async () => {
			await hold.promise;
			return answer();
		};
		const resumed = store.resume("?period=2026-12&state=mapped");
		// The rows stay until the new ones are there, and the entry that held the focus takes it back at once.
		expect(state.list).toBe(shown);
		expect(state.focus_request).toEqual({ key: "TS-2" });
		hold.resolve();
		await resumed;
		expect(sent(api, "overview")).toEqual([{ period: TODAY, customer: null, company: null }]);
		expect(sent(api, "entries").map((values) => values.page)).toEqual([1, 2]);
		expect(sent(api, "entries")[0]).toEqual({ period: TODAY, customer: null, company: null, state: "mapped", page: 1 });
		expect(sent(api, "fetch_status")).toHaveLength(1);
		expect(sent(api, "setup_status")).toEqual([]);
		expect(state.list.entries.map((each) => each.timesheet)).toEqual(["TS-21", "TS-22"]);
		expect(state.list.page).toBe(2);
		expect(state.overview.customers).toEqual([]);
		expect(last_run(state)).toEqual({ name: "FETCH-2", status: "success" });
		expect(only(state).export_mark).toBe(false);
		expect(state.active_entry).toBe("TS-2");
	});

	test("a page shown again before its first list arrived reads the first page", async () => {
		const { api, store, state, start } = make({}, { search: "?period=2026-12" });
		const hold = deferred();
		api.answers.entries = () => hold.promise;
		const started = start();
		const resumed = store.resume("?period=2026-12");
		hold.resolve(ok(page(1, [entry(4)])));
		await Promise.all([started, resumed]);
		expect(state.list.entries).toEqual([entry(4)]);
		expect(state.list_loading).toBe(false);
	});

	test("a page shown again at another address loads it; without an entry no focus is asked for", async () => {
		const { api, store, state, start } = make({}, { search: "?period=2026-12" });
		await start();
		api.calls.length = 0;
		await store.resume("?period=2026-11");
		expect(state.focus_request).toBeNull();
		expect(sent(api, "overview")).toHaveLength(1);
		expect(state.route.period).toEqual({ month: "2026-11" });
	});
});
