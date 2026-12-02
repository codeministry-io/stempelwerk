import { describe, expect, test } from "bun:test";
import { reactive } from "vue";
import { STORE_KEY, create_store, page_status } from "../../public/js/billing/store.js";

const OVERVIEW = {
	period: { first: "2026-11-01", last: "2026-11-30", month: { year: 2026, number: 11 } },
	customers: [{ customer: "Muster GmbH", status: "ready" }],
	unassigned: { entries: 0 },
};
const EMPTY = { ...OVERVIEW, customers: [] };

// A stand-in for the API module: every call is recorded and answered by the test, or at once by `answers`.
function fake_api(answers = {}) {
	const calls = [];
	const pending = [];
	const handler = {
		get(target, name) {
			if (name === "calls") return calls;
			if (name === "pending") return pending;
			return (values) => {
				calls.push([name, values]);
				if (typeof answers[name] === "function") return Promise.resolve(answers[name](values));
				return new Promise((resolve) => pending.push({ name, values, resolve }));
			};
		},
	};
	return new Proxy({}, handler);
}

function setup({ answers = {}, saved = {} } = {}) {
	const api = fake_api({
		overview: () => ({ ok: true, value: OVERVIEW }),
		fetch_status: () => ({ ok: true, value: { last_run: { name: "FL-1", status: "Success" } } }),
		entries: () => ({ ok: true, value: { entries: [] } }),
		setup_status: () => ({ ok: true, value: { enabled: true, complete: true, ready: true, problems: [], can_open_settings: true } }),
		preview: () => ({ ok: true, value: { lines: [] } }),
		...answers,
	});
	const saves = [];
	const settings = {
		load: () => Promise.resolve(saved),
		save: (name, value) => {
			saves.push([name, value]);
			return Promise.resolve(true);
		},
	};
	const routes = [];
	const store = create_store({
		reactive,
		api,
		settings,
		write_route: (query, mode) => routes.push([query, mode]),
	});
	return { store, api, saves, routes };
}

describe("the page's status", () => {
	test("is told from the overview and the last fetch", () => {
		expect(page_status(OVERVIEW, null)).toBe("ready");
		expect(page_status({ ...EMPTY, unassigned: { entries: 2 } }, null)).toBe("ready");
		expect(page_status(EMPTY, { name: "FL-1" })).toBe("empty");
		expect(page_status(EMPTY, undefined)).toBe("empty");
		expect(page_status(EMPTY, null)).toBe("empty");
		expect(page_status({}, null)).toBe("empty");
		expect(page_status(null)).toBe("empty");
	});

	test("is empty when no customer has anything open, however many customers the period lists", () => {
		// design.md, "Zustände": empty means no customer is ready or blocked and no entry lacks its customer; the
		// customers with nothing open are counted, not shown as a list to choose from.
		const quiet = { ...EMPTY, customers: [{ customer: "A", status: "nothing_open" }, { customer: "B", status: "nothing_open" }] };
		expect(page_status(quiet)).toBe("empty");
		expect(page_status({ ...quiet, customers: [...quiet.customers, { customer: "C", status: "blocked" }] })).toBe("ready");
		expect(page_status({ ...quiet, customers: [...quiet.customers, { customer: "C", status: "ready" }] })).toBe("ready");
		expect(page_status({ ...quiet, unassigned: { entries: 1 } })).toBe("ready");
		// A status the page does not know fails closed: it is shown, never hidden behind "nothing open".
		expect(page_status({ ...quiet, customers: [{ customer: "D", status: "drafted" }] })).toBe("ready");
	});
});

describe("starting", () => {
	test("the route is read, filled from the user's settings, written back and the overview loaded", async () => {
		const { store, api, routes } = setup({ saved: { rule: "6", grouping: "entry" } });
		expect(store.state.status).toBe("loading");
		await store.start("?period=2026-10&filter=bogus");
		expect(store.state.route).toEqual({
			period: { month: "2026-10" },
			customer: null,
			tab: "entries",
			filter: "all",
			rule: "6",
			grouping: "entry",
		});
		expect(routes).toEqual([["period=2026-10&rule=6&grouping=entry", "replace"]]);
		expect(api.calls).toEqual([
			["overview", { period: { month: "2026-10" }, rule: "6", grouping: "entry" }],
			["fetch_status", undefined],
			["setup_status", undefined],
		]);
		expect(store.state.status).toBe("ready");
		expect(store.state.overview).toEqual(OVERVIEW);
		expect(store.state.fetch).toEqual({ name: "FL-1", status: "Success" });
		expect(STORE_KEY).toBe("stempelwerk.billing.store");
	});

	test("a canonical route is not written again, and an open customer loads its tab", async () => {
		const { store, api, routes } = setup();
		await store.start("period=2026-11&customer=Muster+GmbH&tab=preview&rule=15&grouping=project");
		expect(routes).toEqual([]);
		expect(api.calls.find(([name]) => name === "preview")).toEqual([
			"preview",
			{ customer: "Muster GmbH", period: { month: "2026-11" }, rule: "15", grouping: "project" },
		]);
		expect(store.state.preview).toEqual({ lines: [] });
	});

	test("an empty period is empty whether or not the site ever fetched: the setup status says what is missing", async () => {
		for (const last_run of [{ name: "FL-1" }, null]) {
			const { store } = setup({
				answers: {
					overview: () => ({ ok: true, value: EMPTY }),
					fetch_status: () => ({ ok: true, value: { last_run } }),
				},
			});
			await store.start("");
			expect(store.state.status).toBe("empty");
		}
	});
});

describe("errors", () => {
	const failure = () => ({ ok: false, error: { message: "Boom.", type: "ValidationError" } });

	test("an error without data is the page's error state", async () => {
		const { store } = setup({ answers: { overview: failure } });
		await store.start("");
		expect(store.state.status).toBe("error");
		expect(store.state.error).toBe("Boom.");
	});

	test("an error with data keeps the data and says what failed", async () => {
		let fail = false;
		const { store } = setup({ answers: { overview: () => (fail ? failure() : { ok: true, value: OVERVIEW }) } });
		await store.start("");
		fail = true;
		await store.load();
		expect(store.state.status).toBe("ready");
		expect(store.state.overview).toEqual(OVERVIEW);
		expect(store.state.error).toBe("Boom.");
		fail = false;
		await store.load();
		expect(store.state.error).toBeNull();
	});

	test("a failed fetch status and a failed customer are shown on their own", async () => {
		const { store } = setup({ answers: { fetch_status: failure, entries: failure } });
		await store.start("customer=A");
		expect(store.state.status).toBe("ready");
		expect(store.state.fetch_error).toBe("Boom.");
		expect(store.state.customer_error).toBe("Boom.");
	});
});

describe("navigation", () => {
	test("choosing a customer pushes the route and loads its entries", async () => {
		const { store, api, routes } = setup();
		await store.start("");
		await store.select_customer("Muster GmbH");
		expect(routes.at(-1)).toEqual(["period=2026-11&customer=Muster+GmbH&rule=none&grouping=project", "push"]);
		expect(api.calls.at(-1)).toEqual([
			"entries",
			{ customer: "Muster GmbH", period: { month: "2026-11" }, rule: "none" },
		]);
		await store.toggle_tab();
		expect(store.state.route.tab).toBe("preview");
		await store.switch_tab("entries");
		expect(store.state.route.tab).toBe("entries");
		await store.select_customer(null);
		expect(store.state.entries).toBeNull();
		expect(store.state.preview).toBeNull();
	});

	test("a new period reloads everything and keeps the customer", async () => {
		const { store, api } = setup();
		await store.start("customer=A");
		api.calls.length = 0;
		await store.shift_period(-1);
		expect(store.state.route.period).toEqual({ month: "2026-10" });
		expect(store.state.route.customer).toBe("A");
		expect(api.calls.map(([name]) => name)).toEqual(["overview", "fetch_status", "entries"]);
		await store.change_period({ first: "2026-11-01", last: "2026-11-15" });
		expect(store.state.route.period).toEqual({ first: "2026-11-01", last: "2026-11-15" });
	});

	test("a filter only replaces the route, rounding and grouping are remembered for the user", async () => {
		const { store, api, saves, routes } = setup();
		await store.start("");
		api.calls.length = 0;
		await store.set_filter("blocked");
		expect(routes.at(-1)[1]).toBe("replace");
		expect(api.calls).toEqual([]);
		await store.set_rule("15");
		await store.set_grouping("activity");
		expect(saves).toEqual([
			["rule", "15"],
			["grouping", "activity"],
		]);
		expect(routes.at(-1)).toEqual(["period=2026-11&filter=blocked&rule=15&grouping=activity", "replace"]);
		await store.set_rule("bogus");
		expect(saves.length).toBe(2);
	});

	test("nothing that changes nothing writes or loads", async () => {
		const { store, api, routes } = setup();
		await store.start("");
		const count = api.calls.length;
		await store.set_filter("all");
		await store.switch_tab("preview");
		await store.apply_query("?period=2026-11&rule=none&grouping=project");
		expect(routes).toEqual([["period=2026-11&rule=none&grouping=project", "replace"]]);
		expect(api.calls.length).toBe(count);
	});

	test("the browser's back and forward apply the route without writing it again", async () => {
		const { store, routes } = setup();
		await store.start("");
		const written = routes.length;
		await store.apply_query("?period=2026-09&customer=B&rule=none&grouping=project");
		expect(store.state.route.period).toEqual({ month: "2026-09" });
		expect(store.state.route.customer).toBe("B");
		await store.apply_query("?period=2026-09&rule=none&grouping=project");
		expect(store.state.route.customer).toBeNull();
		expect(routes.length).toBe(written);
	});

	test("a route without rounding keeps the page's rounding and is written out complete", async () => {
		const { store, routes } = setup({ saved: { rule: "6" } });
		await store.start("");
		await store.apply_query("?customer=B");
		expect(store.state.route.rule).toBe("6");
		expect(routes.at(-1)).toEqual(["period=2026-11&customer=B&rule=6&grouping=project", "replace"]);
	});
});

describe("stale answers", () => {
	test("an overview that is overtaken leaves the newer state alone", async () => {
		const { store, api } = setup({ answers: { overview: undefined } });
		const started = store.start("");
		for (let turn = 0; turn < 20 && !api.pending.length; turn += 1) await Promise.resolve();
		const first = api.pending.find((call) => call.name === "overview");
		first.resolve({ ok: false, stale: true });
		await started;
		expect(store.state.status).toBe("loading");
		expect(store.state.overview).toBeNull();
	});

	test("a stale customer answer is dropped", async () => {
		const { store } = setup({ answers: { entries: () => ({ ok: false, stale: true }) } });
		await store.start("customer=A");
		expect(store.state.entries).toBeNull();
		expect(store.state.customer_error).toBeNull();
	});
});

test("a store without a route writer still navigates", async () => {
	const settings = { load: () => Promise.resolve({}), save: () => Promise.resolve(true) };
	const answer = () => Promise.resolve({ ok: true, value: OVERVIEW });
	const api = { overview: answer, fetch_status: answer, entries: answer, setup_status: answer };
	const store = create_store({ reactive: (value) => value, api, settings });
	await store.start("");
	await store.select_customer("A");
	expect(store.state.route.customer).toBe("A");
});

describe("live updates", () => {
	test("fetching announces itself, and the finished fetch reloads the page", async () => {
		const { store, api } = setup({ answers: { fetch_now: () => ({ ok: true, value: { queued: true, job: "J" } }) } });
		await store.start("");
		await store.fetch_now();
		expect(store.state.fetching).toBe(true);
		expect(store.state.announcement).toBe("Fetching from Kimai…");
		api.calls.length = 0;
		await store.on_fetch({ last_run: { name: "FL-2", status: "Success" } });
		expect(store.state.fetching).toBe(false);
		expect(store.state.fetch).toEqual({ name: "FL-2", status: "Success" });
		expect(store.state.announcement).toBe("The fetch from Kimai has finished.");
		expect(api.calls.map(([name]) => name)).toEqual(["overview"]);
		await store.on_fetch(undefined);
		expect(store.state.fetch).toBeNull();
	});

	test("a fetch already running is said, a refused fetch is shown", async () => {
		let answer = { ok: true, value: { queued: false, job: "J" } };
		const { store } = setup({ answers: { fetch_now: () => answer } });
		await store.start("");
		await store.fetch_now();
		expect(store.state.announcement).toBe("A fetch from Kimai is already running.");
		answer = { ok: false, error: { message: "You may not create Timesheets.", type: "PermissionError" } };
		await store.fetch_now();
		expect(store.state.fetching).toBe(false);
		expect(store.state.fetch_error).toBe("You may not create Timesheets.");
		expect(store.state.announcement).toBe("You may not create Timesheets.");
	});

	test("the progress of a billing run is kept for the dialog", () => {
		const { store } = setup();
		store.on_batch({ run: "BR-1", done: 2, total: 7, finished: false });
		expect(store.state.batch).toEqual({ run: "BR-1", done: 2, total: 7, finished: false });
	});
});
