import { describe, expect, test } from "bun:test";
import { dashboard_view, load_notice, tiles } from "../../public/js/dashboard/dashboard.js";
import { ANNOUNCED_FOR, FETCH_POLL_EVERY, FETCH_POLL_FAILURES, create_apis, create_store } from "../../public/js/dashboard/store.js";
import { create_api } from "../../public/js/import/api.js";
import { DASHBOARD_SCENARIOS, MONTH, PERIODS, PREVIOUS, TODAY, YEAR, figure_of } from "./dashboard_fixtures.js";
import { COMPANIES, COMPANY, FETCH_STATUS as ONE, FETCH_THREE, LAST_RUN, SETUP_MISSING, SETUP_READY, SETUP_THREE, fetch_of } from "./fixtures.js";

const BUSY = { message: "The database is busy.", type: "ValidationError" };
// The event of a run carries one connection (ONE), the answer of fetch_status all of them.
const FETCH_STATUS = fetch_of(ONE);
const NEVER_ONE = { ...ONE, last_run: null };
const NEVER = fetch_of(NEVER_ONE);
const last_run = (state) => (state.connections ? state.connections[0].last_run : undefined);
const OVERVIEWS = { month: MONTH, previous: PREVIOUS, year: YEAR };

// Every promise under way settles.
async function settled() {
	for (let turn = 0; turn < 20; turn += 1) await Promise.resolve();
}

// A store on stand-in API modules: `answers` holds what each method answers, a value, { fail } or a function of the
// values it is asked with; `calls` keeps what was asked, in order.
function setup_store(answers = {}, options = {}) {
	const calls = [];
	// The company each fetch and each overview was asked with.
	const asked = [];
	const companies = [];
	const written = [];
	const given = { setup_status: SETUP_READY, fetch_status: FETCH_STATUS, fetch_now: { connections: [{ company: COMPANY, queued: true, job: "job-1" }] }, overview: (name) => OVERVIEWS[name], ...answers };
	const answer = (name, values) => {
		const own = typeof given[name] === "function" ? given[name](values) : given[name];
		if (own && (own.fail || own.stale)) return Promise.resolve(own.stale ? { ok: false, stale: true } : { ok: false, error: own.fail });
		return Promise.resolve(own).then((value) => ({ ok: true, value }));
	};
	const make = () => ({
		setup_status: () => (calls.push("setup_status"), answer("setup_status")),
		fetch_status: () => (calls.push("fetch_status"), answer("fetch_status")),
		fetch_now: (values) => (calls.push("fetch_now"), asked.push(values.company), answer("fetch_now")),
		overview: ({ period, company, ...rest }) => {
			expect(rest).toEqual({});
			companies.push(company);
			const name = period.first ? "year" : period.month === PERIODS.month.month ? "month" : "previous";
			calls.push(name);
			return answer(name in given ? name : "overview", name);
		},
	});
	const timers = [];
	const ticks = [];
	const store = create_store({
		reactive: (value) => value,
		apis: create_apis(make),
		today: () => TODAY,
		write_route: (query, mode) => written.push([query, mode]),
		can_read: () => true,
		can_create: () => true,
		later: (run, after) => timers.push({ run, after }),
		every: (run, after) => ticks.push({ run, after, live: true }),
		stop_every: (number) => (ticks[number - 1].live = false),
		...options,
	});
	return { store, state: store.state, calls, given, timers, ticks, asked, companies, written };
}

describe("loading the dashboard", () => {
	test("asks for both states first and for the three overviews after them", async () => {
		const { store, state, calls } = setup_store();
		expect(dashboard_view(state)).toBe("loading");
		await store.start();
		expect(calls).toEqual(["setup_status", "fetch_status", "month", "previous", "year"]);
		expect(dashboard_view(state)).toBe("figures");
		expect(state.periods).toEqual(PERIODS);
		expect(Object.fromEntries(Object.entries(state.figures).map(([name, figure]) => [name, figure.value]))).toEqual(OVERVIEWS);
		expect([last_run(state), state.connections[0].export_mark, state.fetching, state.refreshing]).toEqual([LAST_RUN, true, false, false]);
	});

	test("asks for no overview while no fetch has ever run", async () => {
		const { store, state, calls } = setup_store({ fetch_status: NEVER, setup_status: SETUP_MISSING });
		await store.start();
		expect(calls).toEqual(["setup_status", "fetch_status"]);
		expect(dashboard_view(state)).toBe("first_steps");
	});

	test("the page is loading until both states have answered", async () => {
		let answer;
		const { store, state } = setup_store({ setup_status: () => new Promise((resolve) => (answer = resolve)) });
		const started = store.start();
		await settled();
		expect([last_run(state), dashboard_view(state)]).toEqual([LAST_RUN, "loading"]);
		answer(SETUP_READY);
		await started;
		expect(dashboard_view(state)).toBe("figures");
	});

	test("knows the rights of the user from the desk", () => {
		const asked = [];
		const { state } = setup_store({}, {
			can_read: (doctype) => (asked.push(["read", doctype]), doctype === "Kimai Mapping"),
			can_create: (doctype) => (asked.push(["create", doctype]), undefined),
		});
		expect(asked).toEqual([["read", "Kimai Fetch Log"], ["read", "Kimai Mapping"], ["create", "Timesheet"]]);
		expect([state.can_read_fetch_log, state.can_read_mapping, state.can_create]).toEqual([false, true, false]);
	});

	test("without a desk that tells its rights nobody has any", () => {
		const { state } = setup_store({}, { can_read: undefined, can_create: undefined });
		expect([state.can_read_fetch_log, state.can_read_mapping, state.can_create]).toEqual([false, false, false]);
	});
});

// api.js takes the older of two reads of one method for overtaken, so each period has an API module of its own.
describe("three overviews at once", () => {
	test("each answer reaches its own figure, in whatever order they arrive", async () => {
		const open = [];
		const frappe = { call: (options) => void open.push(options) };
		const { store, state } = setup_store({}, { apis: create_apis(() => create_api(frappe)) });
		const started = store.start();
		const answer = (options, message) => options.callback({ message });
		for (const options of open.splice(0)) answer(options, options.method.endsWith("setup_status") ? SETUP_READY : FETCH_STATUS);
		await settled();
		expect(open.map((options) => options.args)).toEqual([
			{ period: "2026-12" },
			{ period: "2026-11" },
			{ period: "2025-12-03..2026-12-02" },
		]);
		for (const options of open.reverse()) {
			answer(options, OVERVIEWS[figure_of(options.args.period)]);
			await settled();
		}
		await started;
		expect(Object.values(state.figures).map((figure) => figure.value)).toEqual([MONTH, PREVIOUS, YEAR]);
	});
});

describe("what fails", () => {
	test.each(["month", "previous", "year"])("the overview of the %s leaves the other blocks and says so once", async (name) => {
		const { store, state } = setup_store({ [name]: { fail: BUSY } });
		await store.start();
		expect(state.figures[name]).toEqual({ value: null, error: BUSY });
		for (const other of Object.keys(OVERVIEWS).filter((key) => key !== name)) expect(state.figures[other].value).toBe(OVERVIEWS[other]);
		expect(load_notice(state).text).toBe(BUSY.message);
		expect(state.announcement).toBe("Some figures could not be loaded. The database is busy.");
		for (const tile of tiles(state, { numbers: { decimal: ".", group: "," }, locale: "en" })) expect(tile.value).not.toBe("0");
	});

	test("the state of the fetch leaves the figures", async () => {
		const { store, state, calls } = setup_store({ fetch_status: { fail: BUSY } });
		await store.start();
		expect(calls.slice(2)).toEqual(["month", "previous", "year"]);
		expect([state.fetch_read_error, dashboard_view(state)]).toEqual([BUSY.message, "figures"]);
	});

	test("the state of the settings leaves everything else", async () => {
		const { store, state } = setup_store({ setup_status: { fail: BUSY } });
		await store.start();
		expect([state.setup, state.setup_error, dashboard_view(state)]).toEqual([null, BUSY, "figures"]);
	});

	test("a number that cannot be read again is taken back, not left standing as if it were new", async () => {
		const { store, state, given } = setup_store();
		await store.start();
		given.overview = { fail: BUSY };
		await store.reload();
		expect(Object.values(state.figures).map((figure) => figure.value)).toEqual([null, null, null]);
		expect(load_notice(state)).not.toBeNull();
	});

	test("trying again reads everything, keeps the notice until the answers are there and says that it worked", async () => {
		const { store, state, given, calls } = setup_store({ year: { fail: BUSY }, setup_status: { fail: BUSY }, fetch_status: { fail: BUSY } });
		await store.start();
		Object.assign(given, { year: YEAR, setup_status: SETUP_READY, fetch_status: FETCH_STATUS });
		calls.length = 0;
		const again = store.reload();
		expect([state.refreshing, load_notice(state) !== null]).toEqual([true, true]);
		await again;
		expect(calls).toEqual(["setup_status", "fetch_status", "month", "previous", "year"]);
		expect([state.refreshing, load_notice(state), state.announcement]).toEqual([false, null, "The dashboard was updated."]);
		expect([state.setup_error, state.fetch_read_error, state.figures.year.value]).toEqual([null, null, YEAR]);
	});
});

describe("showing the page again", () => {
	test("reads everything again without a word, the numbers staying until the new ones are there", async () => {
		const { store, state, calls } = setup_store();
		await store.start();
		calls.length = 0;
		const again = store.resume();
		await settled();
		expect(state.figures.month.value).toBe(MONTH);
		await again;
		expect(calls).toEqual(["setup_status", "fetch_status", "month", "previous", "year"]);
		expect(state.announcement).toBe("");
	});

	test("on another day the numbers of the old periods go at once", async () => {
		let today = TODAY;
		const { store, state, given } = setup_store({}, { today: () => today });
		await store.start();
		today = "2027-01-01";
		given.overview = () => new Promise(() => {});
		store.resume();
		await settled();
		expect(state.periods.month).toEqual({ month: "2027-01" });
		expect(Object.values(state.figures)).toEqual(Array(3).fill({ value: null, error: null }));
	});

	test("a reading overtaken by a newer one changes nothing and ends nothing", async () => {
		const waiting = [];
		const { store, state, calls } = setup_store({ setup_status: () => new Promise((resolve) => waiting.push(resolve)) });
		const first = store.start();
		const second = store.resume();
		waiting[0](SETUP_READY);
		await first;
		expect([state.known, state.refreshing, calls.includes("month")]).toEqual([false, true, false]);
		waiting[1](SETUP_READY);
		await second;
		expect([state.known, state.refreshing]).toEqual([true, false]);
	});

	test("answers api.js calls overtaken are dropped", async () => {
		const { store, state } = setup_store({ setup_status: { stale: true }, fetch_status: { stale: true }, month: { stale: true } });
		await store.start();
		expect([state.setup, state.setup_error, state.connections, state.fetch_read_error]).toEqual([null, null, null, null]);
		expect(state.figures.month).toEqual({ value: null, error: null });
	});
});

describe("Fetch now", () => {
	test("asks once, counts as running and says so; the result brings the numbers and its sentence", async () => {
		const { store, state, calls, ticks } = setup_store();
		await store.start();
		calls.length = 0;
		expect(await store.fetch_now()).toBe(true);
		expect(await store.fetch_now()).toBe(false);
		expect([calls, state.fetching, state.announcement]).toEqual([["fetch_now"], true, "Fetching from Kimai…"]);
		expect(ticks.map((tick) => [tick.after, tick.live])).toEqual([[FETCH_POLL_EVERY, true]]);

		await store.on_fetch({ ...ONE, last_run: { ...LAST_RUN, name: "FETCH-2026-00013" } });
		expect(calls).toEqual(["fetch_now", "month", "previous", "year"]);
		expect([last_run(state).name, state.fetching, ticks[0].live]).toEqual(["FETCH-2026-00013", false, false]);
		expect(state.announcement).toMatch(/^The fetch has finished: 214 read/);
	});

	test("the first fetch turns the first steps into the figures", async () => {
		const { store, state } = setup_store({ fetch_status: NEVER });
		await store.start();
		await store.fetch_now();
		expect(dashboard_view(state)).toBe("first_steps");
		await store.on_fetch(ONE);
		expect([dashboard_view(state), state.figures.month.value]).toEqual(["figures", MONTH]);
	});

	test("a result without a run asks for no figures", async () => {
		const { store, state, calls } = setup_store({ fetch_status: NEVER });
		await store.start();
		await store.on_fetch(NEVER_ONE);
		await store.on_fetch(undefined);
		expect(calls).toEqual(["setup_status", "fetch_status"]);
		expect(state.announcement).toBe("The fetch has finished. The overview was updated.");
	});

	test("a refused fetch says why and can be asked for again", async () => {
		const { store, state } = setup_store({ fetch_now: { fail: { message: "Not now.", type: "ValidationError" } } });
		await store.start();
		expect(await store.fetch_now()).toBe(false);
		expect([state.fetching, state.fetch_error, state.announcement]).toEqual([false, "Not now.", "Not now."]);
	});

	test("an answer asked for before the click does not end the fetch", async () => {
		const { store, state, given, ticks } = setup_store();
		await store.start();
		let release;
		given.fetch_status = () => new Promise((done) => (release = () => done(FETCH_STATUS)));
		const back = store.resume();
		expect(await store.fetch_now()).toBe(true);
		release();
		await back;
		expect([state.fetching, ticks.at(-1).live]).toEqual([true, true]);
	});

	test("a click the server refuses leaves the first run that an answer on its way names, and its figures", async () => {
		const { store, state, calls, given } = setup_store({ fetch_status: NEVER, fetch_now: { fail: { message: "Not now." } } });
		await store.start();
		expect([last_run(state), calls.includes("month")]).toEqual([null, false]);
		let release;
		given.fetch_status = () => new Promise((done) => (release = () => done(FETCH_STATUS)));
		const back = store.resume();
		expect(await store.fetch_now()).toBe(false);
		release();
		await back;
		expect([last_run(state).name, state.fetching, state.fetch_error]).toEqual([LAST_RUN.name, false, "Not now."]);
		expect(state.figures.month.value).toBeTruthy();
	});

	test("an answer asked for before the click does not replace the run an event named since", async () => {
		const { store, state, given } = setup_store();
		await store.start();
		let release;
		given.fetch_status = () => new Promise((done) => (release = () => done(FETCH_STATUS)));
		const back = store.resume();
		await store.fetch_now();
		await store.on_fetch({ ...ONE, last_run: { ...LAST_RUN, name: "FETCH-2026-00099" } });
		release();
		await back;
		expect(last_run(state).name).toBe("FETCH-2026-00099");
	});

	test("a reading of the fetch before, still on its way, does not end the one asked for after it", async () => {
		const { store, state, given, ticks } = setup_store();
		await store.start();
		await store.fetch_now();
		let release;
		given.fetch_status = () => new Promise((done) => (release = () => done(FETCH_STATUS)));
		const tick = ticks[0].run();
		await store.on_fetch(ONE);
		await store.fetch_now();
		release();
		await tick;
		expect([state.fetching, ticks.at(-1).live]).toEqual([true, true]);
	});

	test("the result of an earlier fetch that arrives before the answer to the click does not end it", async () => {
		const { store, state, given, ticks } = setup_store();
		await store.start();
		let release;
		given.fetch_now = () => new Promise((done) => (release = () => done({ connections: [{ company: COMPANY, queued: true, job: "job-2" }] })));
		const asked = store.fetch_now();
		await store.on_fetch(ONE);
		release();
		expect(await asked).toBe(true);
		expect([state.fetching, ticks.at(-1).live]).toEqual([true, true]);
	});

	test("an answer to the click that arrives once the page is gone starts nothing", async () => {
		const { store, state, given, ticks } = setup_store();
		await store.start();
		let release;
		given.fetch_now = () => new Promise((done) => (release = () => done({ connections: [{ company: COMPANY, queued: true, job: "job-2" }] })));
		const asked = store.fetch_now();
		store.stop();
		release();
		await asked;
		expect([state.fetching, ticks.filter((tick) => tick.live)]).toEqual([false, []]);
	});

	test("is not sent for a user who may not create Timesheets", async () => {
		const { store, calls } = setup_store({}, { can_create: () => false });
		await store.start();
		expect(await store.fetch_now()).toBe(false);
		expect(calls).not.toContain("fetch_now");
	});

	test("a failed fetch is announced without its sentence to a user who may not read the log", async () => {
		const failed = { ...ONE, last_run: { ...LAST_RUN, status: "failed", error: { code: "unreachable", message: "Kimai did not answer." } } };
		const told = setup_store();
		await told.store.on_fetch(failed);
		expect(told.state.announcement).toBe("The last fetch failed: Kimai did not answer.");
		const { store, state } = setup_store({}, { can_read: () => false });
		await store.on_fetch(failed);
		expect(state.announcement).toBe("The last fetch failed.");
	});
});

describe("the chosen company", () => {
	const THREE = { setup_status: SETUP_THREE, fetch_status: FETCH_THREE };
	const [NORTH, SOUTH, WEST] = COMPANIES;

	test("is read from the address and goes with every overview", async () => {
		const { store, state, companies, written } = setup_store(THREE);
		await store.start(`?company=${encodeURIComponent(SOUTH)}`);
		expect([state.route, companies, written]).toEqual([{ company: SOUTH }, [SOUTH, SOUTH, SOUTH], []]);
	});

	test("chosen here it is written to the address and brings its own numbers, the old ones going at once", async () => {
		const { store, state, companies, written, calls, given } = setup_store(THREE);
		await store.start("");
		calls.length = 0;
		companies.length = 0;
		given.overview = () => new Promise(() => {});
		store.set_company(SOUTH);
		await settled();
		expect(written).toEqual([[`company=${encodeURIComponent(SOUTH).replace(/%20/g, "+")}`, "replace"]]);
		expect([calls, companies]).toEqual([["month", "previous", "year"], [SOUTH, SOUTH, SOUTH]]);
		expect(Object.values(state.figures)).toEqual(Array(3).fill({ value: null, error: null }));
		calls.length = 0;
		store.set_company(SOUTH);
		expect(calls).toEqual([]);
		store.set_company(null);
		expect([state.route.company, written.at(-1)]).toEqual([null, ["", "replace"]]);
	});

	test("an address that changed on back and forward, or while the page was away, is the truth", async () => {
		const { store, state, companies, written } = setup_store(THREE);
		await store.start("");
		await store.apply_query(`?company=${encodeURIComponent(NORTH)}`);
		expect([state.route.company, companies.slice(-3)]).toEqual([NORTH, [NORTH, NORTH, NORTH]]);
		await store.apply_query(`?company=${encodeURIComponent(NORTH)}`);
		expect(companies).toHaveLength(6);
		await store.resume("");
		expect([state.route.company, companies.slice(-3), written]).toEqual([null, [null, null, null], []]);
	});

	test("a page that writes no address still changes what it shows", async () => {
		const { store, state } = setup_store(THREE, { write_route: undefined });
		await store.start("");
		await store.set_company(SOUTH);
		expect(state.route.company).toBe(SOUTH);
	});

	test("while no fetch has ever run a choice asks for no figures", async () => {
		const { store, calls } = setup_store({ fetch_status: NEVER });
		await store.start("");
		await store.set_company(NORTH);
		expect(calls).toEqual(["setup_status", "fetch_status"]);
	});

	test("one fetch for all of them, one for the chosen one, one for a row that failed", async () => {
		const queued = (company) => ({ company, queued: true, job: "job" });
		const { store, state, asked, given } = setup_store({ ...THREE, fetch_now: { connections: [queued(NORTH), queued(SOUTH)] } });
		await store.start("");
		await store.fetch_now();
		expect([asked, state.asked, state.fetching]).toEqual([[null], [NORTH, SOUTH], true]);
		await store.on_fetch({ ...ONE, company: NORTH });
		expect([state.asked, state.fetching]).toEqual([[SOUTH], true]);
		await store.on_fetch({ ...ONE, company: SOUTH });
		expect([state.asked, state.fetching]).toEqual([[], false]);

		given.fetch_now = { connections: [queued(SOUTH)] };
		await store.fetch_now(SOUTH);
		expect([asked.at(-1), state.asked]).toEqual([SOUTH, [SOUTH]]);
		// Another one can still be fetched meanwhile, the same one not.
		expect(await store.fetch_now(SOUTH)).toBe(false);
		store.set_company(NORTH);
		expect(state.fetching).toBe(false);
		given.fetch_now = { connections: [queued(NORTH)] };
		expect(await store.fetch_now()).toBe(true);
		expect([asked.at(-1), state.asked]).toEqual([NORTH, [SOUTH, NORTH]]);
	});

	test("the rows hold their order while a fetch runs and find a new one after it", async () => {
		const { store, state } = setup_store({ ...THREE, fetch_now: { connections: [{ company: SOUTH, queued: true, job: "job" }] } });
		await store.start("");
		const order = () => state.order.map((row) => row.company);
		expect(order()).toEqual([SOUTH, NORTH, WEST]);
		await store.fetch_now(SOUTH);
		expect(order()).toEqual([SOUTH, NORTH, WEST]);
		await store.on_fetch({ ...FETCH_THREE.connections[0], company: SOUTH });
		expect(order()).toEqual([NORTH, SOUTH, WEST]);
	});

	test("a result names its company among several, and one of another company changes no number of the chosen one", async () => {
		const { store, state, calls } = setup_store(THREE);
		await store.start("");
		await store.on_fetch({ ...FETCH_THREE.connections[0] });
		expect(state.announcement).toBe(`${NORTH}: The fetch has finished: 48 read. The overview was updated.`);
		await store.set_company(SOUTH);
		calls.length = 0;
		store.announce("");
		await store.on_fetch({ ...FETCH_THREE.connections[0], last_run: { ...LAST_RUN, name: "FETCH-2026-00099" } });
		expect([calls, state.announcement]).toEqual([[], ""]);
		expect(state.connections[0].last_run.name).toBe("FETCH-2026-00099");
	});

	test("a refusal belongs to the company it was asked for", async () => {
		const { store, state } = setup_store({ ...THREE, fetch_now: { fail: { message: "Not now." } } });
		await store.start("");
		await store.fetch_now(SOUTH);
		expect([state.fetch_error, state.fetch_error_company, state.asked]).toEqual(["Not now.", SOUTH, []]);
		await store.on_fetch({ ...ONE, company: NORTH });
		expect(state.fetch_error).toBe("Not now.");
		await store.on_fetch({ ...ONE, company: SOUTH });
		expect([state.fetch_error, state.fetch_error_company]).toEqual([null, null]);
	});
});

describe("a fetch under way whose event never comes", () => {
	const RUNNING = fetch_of({ ...ONE, running: true });

	test("is read again at a fixed pace until it is over, one read at a time", async () => {
		const { store, state, calls, given, ticks } = setup_store({ fetch_status: RUNNING });
		await store.start();
		expect([state.fetching, ticks.length]).toEqual([true, 1]);
		calls.length = 0;
		await Promise.all([ticks[0].run(), ticks[0].run()]);
		expect([calls, state.fetching]).toEqual([["fetch_status"], true]);
		given.fetch_status = FETCH_STATUS;
		await ticks[0].run();
		expect(calls).toEqual(["fetch_status", "fetch_status", "month", "previous", "year"]);
		expect([state.fetching, ticks[0].live]).toEqual([false, false]);
		await ticks[0].run();
		expect(calls.length).toBe(5);
	});

	test("an answer the event has overtaken changes nothing", async () => {
		const { store, state, given, ticks, calls } = setup_store({ fetch_status: RUNNING });
		await store.start();
		given.fetch_status = { stale: true };
		await ticks[0].run();
		expect(state.fetching).toBe(true);
		let answer;
		given.fetch_status = () => new Promise((resolve) => (answer = resolve));
		const tick = ticks[0].run();
		await store.on_fetch(ONE);
		calls.length = 0;
		answer(RUNNING);
		await tick;
		expect([state.fetching, calls]).toEqual([false, []]);
	});

	test("after too many failures in a row the reading ends and the notice says why", async () => {
		const { store, state, given, ticks } = setup_store({ fetch_status: RUNNING });
		await store.start();
		given.fetch_status = { fail: BUSY };
		for (let turn = 1; turn < FETCH_POLL_FAILURES; turn += 1) await ticks[0].run();
		expect([state.fetching, state.fetch_read_error]).toEqual([true, null]);
		await ticks[0].run();
		expect([state.fetching, state.fetch_read_error, ticks[0].live]).toEqual([false, BUSY.message, false]);
		expect(load_notice(state).heading).toBe("The state of the import could not be loaded.");
		expect(state.announcement).toBe("The state of the import could not be loaded. The database is busy.");
	});

	test("the page that goes stops the reading", async () => {
		const { store, state, ticks } = setup_store({ fetch_status: RUNNING });
		await store.start();
		store.stop();
		expect([state.fetching, ticks[0].live]).toEqual([false, false]);
	});
});

test("a sentence leaves the live region after a while, unless another took its place", async () => {
	const { store, state, timers } = setup_store();
	store.announce("One.");
	store.announce("Two.");
	expect(timers.map((timer) => timer.after)).toEqual([ANNOUNCED_FOR, ANNOUNCED_FOR]);
	timers[0].run();
	expect(state.announcement).toBe("Two.");
	timers[1].run();
	expect(state.announcement).toBe("");
});

test("every scenario of the browser run reaches a face of the page", async () => {
	for (const [name, scenario] of Object.entries(DASHBOARD_SCENARIOS)) {
		const { store, state } = setup_store({ setup_status: scenario.setup, fetch_status: scenario.fetch });
		await store.start();
		expect([name, dashboard_view(state)]).toEqual([name, name.startsWith("dashboard_first") ? "first_steps" : "figures"]);
	}
});
