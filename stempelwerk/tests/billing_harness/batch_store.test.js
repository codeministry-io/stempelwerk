import { describe, expect, test } from "bun:test";
import { reactive } from "vue";
import { create_store } from "../../public/js/billing/store.js";

// The store's block of the billing run. The API is a stand-in that answers at once; `answers` replaces single
// methods.
const OVERVIEW = {
	customers: [
		{ customer: "Beispiel AG", status: "ready", amount: "1250.00" },
		{ customer: "Probe KG", status: "ready", amount: "80.50" },
		{ customer: "Musterbau GmbH", status: "blocked", counts: { unmapped: 3 } },
	],
	unassigned: { entries: 0 },
	totals: { customers: { ready: 2, blocked: 1, nothing_open: 0 } },
};

function run_status(state, extra = {}) {
	return {
		run: { name: "BR-0007", state },
		totals: { customers: 2, drafts: 2, skipped: 0, failed: 0 },
		customers: [],
		undo: { allowed: true, reason: null, invoice: null },
		retry: { allowed: false, reason: "nothing_failed" },
		currency: null,
		...extra,
	};
}

function setup(answers = {}) {
	const calls = [];
	const base = {
		overview: () => ({ ok: true, value: OVERVIEW }),
		fetch_status: () => ({ ok: true, value: { last_run: null } }),
		setup_status: () => ({ ok: true, value: null }),
		entries: () => ({ ok: true, value: { entries: [], left_out: [] } }),
		preview: () => ({ ok: true, value: null }),
		create_batch: () => ({ ok: true, value: { run: "BR-0007" } }),
		batch_status: () => ({ ok: true, value: run_status("Running") }),
		batch_runs: () => ({ ok: true, value: { runs: [{ name: "BR-0007", state: "Finished" }] } }),
		retry_batch: () => ({ ok: true, value: { run: "BR-0007" } }),
		undo_batch: () => ({ ok: true, value: { run: "BR-0007", undone: true, deleted: ["ACC-SINV-2026-00001", "ACC-SINV-2026-00002"], blocked: null } }),
		...answers,
	};
	const api = {};
	for (const [name, answer] of Object.entries(base)) {
		api[name] = (values) => {
			calls.push([name, values]);
			return Promise.resolve(answer(values));
		};
	}
	const store = create_store({
		reactive,
		api,
		settings: { load: () => Promise.resolve({ rule: "15", grouping: "project" }), save: () => Promise.resolve(true) },
	});
	return { store, calls, names: () => calls.map(([name]) => name) };
}

// The reactive state as plain values, so a partial match compares values, not proxies.
const plain = (value) => JSON.parse(JSON.stringify(value));

async function opened(answers) {
	const context = setup(answers);
	await context.store.start("period=2026-11");
	context.calls.length = 0;
	return context;
}

// Answers the status of the run in the order given, the last one from then on.
function statuses(...states) {
	let count = 0;
	return () => {
		count += 1;
		return { ok: true, value: run_status(states[Math.min(count, states.length) - 1]) };
	};
}

describe("the state of the billing run", () => {
	test("starts closed with nothing shown", () => {
		const { store } = setup();
		expect(plain(store.state)).toMatchObject({
			batch: null,
			batch_open: false,
			batch_view: "confirm",
			batch_run: null,
			batch_status: null,
			batch_progress: null,
			batch_planned: [],
			batch_runs: null,
			batch_busy: null,
			batch_error: null,
			batch_confirm_undo: false,
			batch_watching: false,
			batch_seen: null,
		});
	});

	test("opens on the confirmation, clears an old error, and closes without touching the run", async () => {
		const { store, calls } = await opened();
		store.state.batch_error = "Old.";
		store.open_batch();
		expect(plain(store.state)).toMatchObject({ batch_open: true, batch_view: "confirm", batch_error: null });
		store.close_batch();
		expect(store.state.batch_open).toBe(false);
		expect(calls).toEqual([]);
	});
});

describe("starting a run", () => {
	test("sends the page's period, rounding and grouping, then shows the run and watches it", async () => {
		const { store, calls } = await opened();
		store.open_batch();
		expect(await store.start_batch()).toBe(true);
		expect(calls[0]).toEqual(["create_batch", { period: { month: "2026-11" }, rule: "15", grouping: "project" }]);
		expect(calls[1]).toEqual(["batch_status", { run: "BR-0007" }]);
		expect(plain(store.state)).toMatchObject({
			batch_run: "BR-0007",
			batch_view: "run",
			batch_busy: null,
			batch_planned: ["Beispiel AG", "Probe KG"],
			batch_progress: { done: 0, total: 2, customer: null, outcome: null, finished: false },
			batch_watching: true,
			batch_seen: "Running",
		});
		expect(store.state.announcement).toBe("The billing run has started.");
	});

	test("a refused start keeps the confirmation open with the server's sentence", async () => {
		const { store } = await opened({ create_batch: () => ({ ok: false, error: { message: "A run is already going." } }) });
		store.open_batch();
		expect(await store.start_batch()).toBe(false);
		expect(plain(store.state)).toMatchObject({ batch_view: "confirm", batch_error: "A run is already going.", batch_run: null, batch_busy: null });
		expect(store.state.announcement).toBe("A run is already going.");
	});

	test("one start at a time", async () => {
		const { store, calls } = await opened();
		store.state.batch_busy = "starting";
		expect(await store.start_batch()).toBe(false);
		expect(calls).toEqual([]);
	});

	test("reopening while a run goes shows the run, not a new confirmation", async () => {
		const { store } = await opened();
		await store.start_batch();
		store.close_batch();
		store.open_batch();
		expect(store.state.batch_view).toBe("run");
	});
});

describe("the events of a run", () => {
	test("move the progress and read the run again; once it settles the page reloads and says the result", async () => {
		const { store, names } = await opened({ batch_status: statuses("Running", "Running", "Finished") });
		await store.start_batch();
		await store.on_batch({ run: "BR-0007", done: 1, total: 2, finished: false, customer: "Beispiel AG", outcome: "Draft created" });
		expect(store.state.batch).toEqual({ run: "BR-0007", done: 1, total: 2, finished: false, customer: "Beispiel AG", outcome: "Draft created" });
		expect(store.state.batch_progress).toMatchObject({ done: 1, customer: "Beispiel AG" });
		expect(names()).not.toContain("overview");
		await store.on_batch({ run: "BR-0007", done: 2, total: 2, finished: true });
		expect(names().filter((name) => name === "overview")).toHaveLength(1);
		expect(plain(store.state)).toMatchObject({ batch_watching: false, batch_seen: "Finished" });
		expect(store.state.announcement).toBe("Billing run finished: 2 drafts created, 0 skipped, 0 failed.");
	});

	test("an event of another run is kept as the last event and otherwise ignored", async () => {
		const { store, calls } = await opened();
		await store.on_batch({ run: "BR-0001", done: 1, total: 2 });
		expect(store.state.batch).toEqual({ run: "BR-0001", done: 1, total: 2 });
		expect(store.state.batch_progress).toBeNull();
		expect(calls).toEqual([]);
	});

	test("a late event changes nothing and asks nothing", async () => {
		const { store, calls } = await opened();
		await store.start_batch();
		await store.on_batch({ run: "BR-0007", done: 2, total: 2, finished: false });
		calls.length = 0;
		await store.on_batch({ run: "BR-0007", done: 1, total: 2, finished: false });
		expect(store.state.batch_progress.done).toBe(2);
		expect(calls).toEqual([]);
	});

	test("a status read that failed is said in the dialog; one overtaken or for another run is dropped", async () => {
		const { store } = await opened({ batch_status: () => ({ ok: false, error: { message: "Server away." } }) });
		await store.start_batch();
		expect(store.state.batch_error).toBe("Server away.");
		const stale = await opened({ batch_status: () => ({ ok: false, stale: true }) });
		await stale.store.start_batch();
		expect(stale.store.state).toMatchObject({ batch_status: null, batch_error: null });
		expect(await stale.store.load_batch_status(null)).toBeNull();
	});

	test("an answer for a run no longer shown is dropped", async () => {
		const context = await opened();
		context.store.state.batch_run = "BR-0009";
		expect(await context.store.load_batch_status("BR-0007")).toBeNull();
		expect(context.store.state.batch_status).toBeNull();
	});
});

describe("retry and undo", () => {
	test("retry works the failed customers again and watches the run until it settles anew", async () => {
		const { store, calls, names } = await opened({ batch_status: statuses("Finished with errors", "Finished with errors") });
		await store.show_run("BR-0007");
		calls.length = 0;
		expect(await store.retry_batch()).toBe(true);
		expect(calls[0]).toEqual(["retry_batch", { run: "BR-0007" }]);
		expect(store.state.announcement).toBe("Billing run finished: 2 drafts created, 0 skipped, 0 failed.");
		expect(names()).toContain("overview");
		expect(store.state.batch_progress).toBeNull();
	});

	test("a refused retry says why; nothing is retried without a run or while busy", async () => {
		const { store, calls } = await opened({ retry_batch: () => ({ ok: false, error: { message: "Not now." } }) });
		expect(await store.retry_batch()).toBe(false);
		store.state.batch_run = "BR-0007";
		store.state.batch_busy = "undoing";
		expect(await store.retry_batch()).toBe(false);
		expect(calls).toEqual([]);
		store.state.batch_busy = null;
		expect(await store.retry_batch()).toBe(false);
		expect(plain(store.state)).toMatchObject({ batch_error: "Not now.", announcement: "Not now.", batch_busy: null });
	});

	test("undo asks first, then deletes the drafts, says how many, and reloads the page", async () => {
		const { store, calls, names } = await opened({ batch_status: statuses("Finished", "Undone") });
		await store.show_run("BR-0007");
		store.ask_undo();
		expect(store.state.batch_confirm_undo).toBe(true);
		store.cancel_undo();
		expect(store.state.batch_confirm_undo).toBe(false);
		store.ask_undo();
		calls.length = 0;
		expect(await store.undo_batch()).toBe(true);
		expect(calls[0]).toEqual(["undo_batch", { run: "BR-0007" }]);
		expect(plain(store.state)).toMatchObject({ batch_confirm_undo: false, batch_busy: null, batch_seen: "Undone" });
		expect(store.state.announcement).toBe("The billing run has been undone; 2 drafts were deleted.");
		expect(names().filter((name) => name === "overview")).toHaveLength(1);
	});

	test("an undo of one draft says so in the singular", async () => {
		const { store } = await opened({
			batch_status: statuses("Finished"),
			undo_batch: () => ({ ok: true, value: { run: "BR-0007", undone: true, deleted: ["ACC-SINV-2026-00001"], blocked: null } }),
		});
		await store.show_run("BR-0007");
		await store.undo_batch();
		expect(store.state.announcement).toBe("The billing run has been undone; 1 draft was deleted.");
	});

	test("an undo the server blocks says the reason and reads the run again", async () => {
		const { store, names } = await opened({
			batch_status: statuses("Finished"),
			undo_batch: () => ({ ok: true, value: { run: "BR-0007", undone: false, deleted: [], blocked: { reason: "submitted", invoice: "ACC-SINV-2026-00001" } } }),
		});
		await store.show_run("BR-0007");
		expect(await store.undo_batch()).toBe(false);
		const text = "Invoice ACC-SINV-2026-00001 of this run has been submitted, so the run can no longer be undone.";
		expect(plain(store.state)).toMatchObject({ batch_error: text, announcement: text });
		expect(names().filter((name) => name === "batch_status")).toHaveLength(2);
	});

	test("a failed undo says why; nothing is undone without a run or while busy", async () => {
		const { store, calls } = await opened({ undo_batch: () => ({ ok: false, error: { message: "No right." } }) });
		expect(await store.undo_batch()).toBe(false);
		store.state.batch_run = "BR-0007";
		store.state.batch_busy = "retrying";
		expect(await store.undo_batch()).toBe(false);
		expect(calls).toEqual([]);
		store.state.batch_busy = null;
		expect(await store.undo_batch()).toBe(false);
		expect(plain(store.state)).toMatchObject({ batch_error: "No right.", announcement: "No right." });
	});
});

describe("the last runs", () => {
	test("are listed in the dialog, and a run of them is shown with its result", async () => {
		const { store, calls } = await opened({ batch_status: statuses("Finished") });
		await store.show_runs();
		expect(plain(store.state)).toMatchObject({ batch_open: true, batch_view: "runs", batch_runs: [{ name: "BR-0007", state: "Finished" }] });
		await store.show_run("BR-0007");
		expect(plain(store.state)).toMatchObject({ batch_view: "run", batch_run: "BR-0007", batch_watching: false, batch_seen: "Finished" });
		expect(calls.map(([name]) => name)).toEqual(["batch_runs", "batch_status"]);
	});

	test("a list that failed says why; an overtaken one is dropped; an answer without runs is an empty list", async () => {
		const failed = await opened({ batch_runs: () => ({ ok: false, error: { message: "Away." } }) });
		await failed.store.show_runs();
		expect(failed.store.state.batch_error).toBe("Away.");
		const stale = await opened({ batch_runs: () => ({ ok: false, stale: true }) });
		await stale.store.show_runs();
		expect(stale.store.state.batch_runs).toBeNull();
		const empty = await opened({ batch_runs: () => ({ ok: true, value: {} }) });
		await empty.store.show_runs();
		expect(empty.store.state.batch_runs).toEqual([]);
	});

	test("a run shown from the list that still goes is watched", async () => {
		const { store } = await opened({ batch_status: statuses("Running") });
		await store.show_run("BR-0007");
		expect(store.state.batch_watching).toBe(true);
	});

	test("opened while a run goes, the page picks up the newest run without opening the dialog", async () => {
		const { store } = await opened({ batch_runs: () => ({ ok: true, value: { runs: [{ name: "BR-0007", state: "Running" }] } }) });
		await store.pick_up_batch();
		expect(plain(store.state)).toMatchObject({ batch_run: "BR-0007", batch_open: false, batch_watching: true, batch_seen: "Running" });
	});

	test("nothing is picked up when the newest run settled, the list failed, or a run is shown already", async () => {
		const settled = await opened();
		expect(await settled.store.pick_up_batch()).toBeNull();
		expect(settled.store.state.batch_run).toBeNull();
		const failed = await opened({ batch_runs: () => ({ ok: false, error: { message: "Away." } }) });
		expect(await failed.store.pick_up_batch()).toBeNull();
		const shown = await opened();
		shown.store.state.batch_run = "BR-0001";
		expect(await shown.store.pick_up_batch()).toBeNull();
		expect(shown.calls).toEqual([]);
	});

	test("a run started while the list was on its way is not replaced", async () => {
		let context;
		context = await opened({
			batch_runs: () => {
				context.store.state.batch_run = "BR-0009";
				return { ok: true, value: { runs: [{ name: "BR-0007", state: "Running" }] } };
			},
		});
		expect(await context.store.pick_up_batch()).toBeNull();
		expect(context.store.state.batch_run).toBe("BR-0009");
	});
});
