import { describe, expect, test } from "bun:test";
import { reactive } from "vue";
import { create_store } from "../../public/js/billing/store.js";

// The actions of the open customer: selection, excluding and including, mapping, the preview beside the entries
// and the draft. The API is a stand-in that answers at once; `answers` replaces single methods.
const OVERVIEW = { customers: [{ customer: "Muster GmbH", status: "blocked" }], unassigned: { entries: 0 } };
const UNMAPPED = { reference: "TS-0001", begin: "2026-11-03T08:00", reason: "unmapped", missing: ["Project", "Activity"] };
const EXCLUDED = { reference: "TS-0003", begin: "2026-11-05T08:00", reason: "excluded", exclusion_reason: "Internal" };
const ENTRIES = { entries: [{ reference: "TS-0002", begin: "2026-11-04T08:00" }], left_out: [UNMAPPED, EXCLUDED] };
const READY_PREVIEW = { status: "ready", counts: { billed: 2, left_out: 0 }, lines: [], total: "200.00" };

function setup(answers = {}) {
	const calls = [];
	const base = {
		overview: () => ({ ok: true, value: OVERVIEW }),
		fetch_status: () => ({ ok: true, value: { last_run: { name: "FL-1" } } }),
		setup_status: () => ({ ok: true, value: null }),
		entries: () => ({ ok: true, value: ENTRIES }),
		preview: () => ({ ok: true, value: READY_PREVIEW }),
		exclude: () => ({ ok: true, value: { timesheets: [] } }),
		include: () => ({ ok: true, value: { timesheets: [] } }),
		map: () => ({ ok: true, value: { mapping: "KM-0001", mapped: 4 } }),
		create_draft: () => ({ ok: true, value: { invoice: "ACC-SINV-2026-00001", report: "/files/report.pdf" } }),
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
		settings: { load: () => Promise.resolve({}), save: () => Promise.resolve(true) },
	});
	return { store, calls, names: () => calls.map(([name]) => name) };
}

// The reactive state as plain values, so a partial match compares values, not proxies.
const plain = (value) => JSON.parse(JSON.stringify(value));

async function opened(answers, search = "period=2026-11&customer=Muster%20GmbH") {
	const context = setup(answers);
	await context.store.start(search);
	context.calls.length = 0;
	return context;
}

describe("the state of the open customer's work", () => {
	test("starts empty", () => {
		const { store } = setup();
		expect(plain(store.state)).toMatchObject({
			selection: [],
			anchor: null,
			form: null,
			changing: false,
			change_error: null,
			draft: null,
			focus_request: null,
		});
	});

	test("the selection is set and cleared, a focus requested", async () => {
		const { store } = await opened();
		store.select({ selection: ["TS-0002"], anchor: "TS-0002" });
		expect(store.state.selection).toEqual(["TS-0002"]);
		expect(store.state.anchor).toBe("TS-0002");
		store.clear_selection();
		expect(store.state.selection).toEqual([]);
		expect(store.state.anchor).toBe(null);
		store.request_focus("TS-0001");
		expect(store.state.focus_request).toBe("TS-0001");
	});

	test("another customer clears the selection, the open form and the draft", async () => {
		const { store } = await opened();
		store.select({ selection: ["TS-0002"], anchor: "TS-0002" });
		store.open_exclude();
		store.state.draft = { state: "done", invoice: "ACC-SINV-2026-00001" };
		await store.select_customer("Beispiel AG");
		expect(plain(store.state)).toMatchObject({ selection: [], anchor: null, form: null, draft: null });
	});

	test("another tab keeps them", async () => {
		const { store } = await opened();
		store.select({ selection: ["TS-0002"], anchor: "TS-0002" });
		await store.switch_tab("preview");
		expect(store.state.selection).toEqual(["TS-0002"]);
	});
});

describe("including", () => {
	test("takes the selected excluded entries back in, says so and loads again", async () => {
		const { store, calls, names } = await opened();
		store.select({ selection: ["TS-0002", "TS-0003"], anchor: null });
		expect(await store.include()).toBe(true);
		expect(calls[0]).toEqual(["include", { timesheets: ["TS-0003"] }]);
		expect(names().slice(1).sort()).toEqual(["entries", "overview"]);
		expect(store.state.selection).toEqual(["TS-0002"]);
		expect(store.state.announcement).toBe("1 entry taken back in.");
	});

	test("names the entries it is given and counts them", async () => {
		const { store, calls } = await opened();
		await store.include(["TS-0003", "TS-0004"]);
		expect(calls[0]).toEqual(["include", { timesheets: ["TS-0003", "TS-0004"] }]);
		expect(store.state.announcement).toBe("2 entries taken back in.");
	});

	test("does nothing without an excluded entry", async () => {
		const { store, calls } = await opened();
		expect(await store.include()).toBe(false);
		expect(calls).toEqual([]);
	});

	test("keeps the server's sentence when it refuses", async () => {
		const { store } = await opened({ include: () => ({ ok: false, error: { message: "Nothing was changed.", type: "ValidationError" } }) });
		expect(await store.include(["TS-0003"])).toBe(false);
		expect(store.state.change_error).toBe("Nothing was changed.");
		expect(store.state.announcement).toBe("Nothing was changed.");
		expect(store.state.changing).toBe(false);
	});
});

describe("excluding", () => {
	test("opens the form for the selected entries that are not excluded yet", async () => {
		const { store } = await opened();
		expect(store.open_exclude()).toBe(false);
		expect(store.state.form).toBe(null);
		store.select({ selection: ["TS-0001", "TS-0003"], anchor: null });
		expect(store.open_exclude()).toBe(true);
		expect(store.state.form).toEqual({ kind: "exclude", references: ["TS-0001"] });
		store.open_exclude(["TS-0002"]);
		expect(store.state.form).toEqual({ kind: "exclude", references: ["TS-0002"] });
		store.close_form();
		expect(store.state.form).toBe(null);
	});

	test("excludes with the reason, closes the form, clears those from the selection and loads again", async () => {
		const { store, calls, names } = await opened();
		store.select({ selection: ["TS-0001", "TS-0002"], anchor: null });
		store.open_exclude();
		expect(await store.exclude(["TS-0001", "TS-0002"], "Goodwill")).toBe(true);
		expect(calls[0]).toEqual(["exclude", { timesheets: ["TS-0001", "TS-0002"], reason: "Goodwill" }]);
		expect(names().slice(1).sort()).toEqual(["entries", "overview"]);
		expect(store.state.form).toBe(null);
		expect(store.state.selection).toEqual([]);
		expect(store.state.announcement).toBe("2 entries excluded.");
		await store.exclude(["TS-0002"], "Internal");
		expect(store.state.announcement).toBe("1 entry excluded.");
	});

	test("excludes nothing without entries, and nothing twice at once", async () => {
		const { store, calls } = await opened();
		expect(await store.exclude([], "Goodwill")).toBe(false);
		expect(await store.exclude(undefined, "Goodwill")).toBe(false);
		store.state.changing = true;
		expect(await store.exclude(["TS-0001"], "Goodwill")).toBe(false);
		expect(calls).toEqual([]);
	});

	test("keeps the form open with the server's sentence when it refuses", async () => {
		const { store } = await opened({ exclude: () => ({ ok: false, error: { message: "Nothing was changed.", type: null } }) });
		store.open_exclude(["TS-0002"]);
		expect(await store.exclude(["TS-0002"], "Goodwill")).toBe(false);
		expect(store.state.form).toEqual({ kind: "exclude", references: ["TS-0002"] });
		expect(store.state.change_error).toBe("Nothing was changed.");
	});
});

describe("mapping", () => {
	test("opens for the entry and its first missing part, or the one asked for", async () => {
		const { store } = await opened();
		expect(store.open_mapping("TS-0001")).toBe(true);
		expect(store.state.form).toEqual({ kind: "map", reference: "TS-0001", part: "Project" });
		store.open_mapping("TS-0001", "Activity");
		expect(store.state.form.part).toBe("Activity");
	});

	test("without a reference it takes the first selected unmapped entry, else the first unmapped", async () => {
		const { store } = await opened();
		store.select({ selection: ["TS-0001"], anchor: null });
		expect(store.open_mapping()).toBe(true);
		expect(store.state.form.reference).toBe("TS-0001");
		store.clear_selection();
		store.close_form();
		expect(store.open_mapping()).toBe(true);
		expect(store.state.form.reference).toBe("TS-0001");
	});

	test("does not open for an entry with nothing missing or without entries", async () => {
		const { store } = await opened();
		expect(store.open_mapping("TS-0002")).toBe(false);
		expect(store.open_mapping("TS-0001", "User")).toBe(false);
		const empty = await opened({ entries: () => ({ ok: true, value: { entries: [], left_out: [] } }) });
		expect(empty.store.open_mapping()).toBe(false);
		const none = setup();
		expect(none.store.open_mapping()).toBe(false);
	});

	test("saves the mapping, says how many entries it mapped and loads again", async () => {
		const { store, calls, names } = await opened();
		store.open_mapping("TS-0001");
		expect(await store.map_part({ kind: "Project", kimai_id: 7, target: "PROJ-0001" })).toBe(true);
		expect(calls[0]).toEqual(["map", { kind: "Project", kimai_id: 7, target: "PROJ-0001" }]);
		expect(names().slice(1).sort()).toEqual(["entries", "overview"]);
		expect(store.state.form).toBe(null);
		expect(store.state.announcement).toBe("Mapping saved. 4 entries are mapped now.");
	});

	test("keeps the form with the server's sentence when it refuses, and maps nothing twice at once", async () => {
		const { store, calls } = await opened({ map: () => ({ ok: false, error: { message: "No such project.", type: null } }) });
		store.open_mapping("TS-0001");
		expect(await store.map_part({ kind: "Project", kimai_id: 7, target: "X" })).toBe(false);
		expect(store.state.change_error).toBe("No such project.");
		expect(store.state.form.kind).toBe("map");
		calls.length = 0;
		store.state.changing = true;
		expect(await store.map_part({ kind: "Project", kimai_id: 7, target: "X" })).toBe(false);
		expect(calls).toEqual([]);
	});
});

describe("the preview beside the entries", () => {
	test("is loaded for the open customer", async () => {
		const { store, calls } = await opened();
		await store.load_preview();
		expect(calls[0][0]).toBe("preview");
		expect(calls[0][1]).toMatchObject({ customer: "Muster GmbH", rule: "none", grouping: "project" });
		expect(store.state.preview).toEqual(READY_PREVIEW);
	});

	test("is loaded again after a change while the entries tab is open", async () => {
		const { store, names } = await opened();
		await store.load_preview();
		await store.include(["TS-0003"]);
		expect(names().slice(2).sort()).toEqual(["entries", "overview", "preview"]);
		await store.refresh();
		expect(names().filter((name) => name === "preview").length).toBe(3);
	});

	test("is not loaded without a customer, and a late or failed answer changes nothing", async () => {
		const none = setup();
		await none.store.load_preview();
		expect(none.calls).toEqual([]);
		const stale = await opened({ preview: () => ({ ok: false, stale: true }) });
		await stale.store.load_preview();
		expect(stale.store.state.preview).toBe(null);
		const failed = await opened({ preview: () => ({ ok: false, error: { message: "No settings.", type: null } }) });
		await failed.store.load_preview();
		expect(failed.store.state.customer_error).toBe("No settings.");
	});

	test("an answer for a customer no longer open is dropped", async () => {
		let release;
		const { store } = await opened({ preview: () => new Promise((resolve) => (release = resolve)) });
		const loading = store.load_preview();
		store.state.route = { ...store.state.route, customer: "Beispiel AG" };
		release({ ok: true, value: READY_PREVIEW });
		await loading;
		expect(store.state.preview).toBe(null);
	});
});

describe("creating the draft", () => {
	test("is busy, then holds the invoice and the report, says so and loads again", async () => {
		let release;
		const { store, names } = await opened({ create_draft: () => new Promise((resolve) => (release = resolve)) });
		store.state.preview = READY_PREVIEW;
		const creating = store.create_draft();
		expect(store.state.draft).toEqual({ state: "busy", customer: "Muster GmbH" });
		expect(await store.create_draft()).toBe(false);
		release({ ok: true, value: { invoice: "ACC-SINV-2026-00001", report: null } });
		expect(await creating).toBe(true);
		expect(store.state.draft).toEqual({ state: "done", customer: "Muster GmbH", invoice: "ACC-SINV-2026-00001", report: null });
		expect(store.state.announcement).toBe("Draft ACC-SINV-2026-00001 created.");
		expect(names().slice(1).sort()).toEqual(["entries", "overview", "preview"]);
	});

	test("sends the customer, the period, the rounding and the grouping", async () => {
		const { store, calls } = await opened();
		await store.create_draft();
		expect(calls[0][0]).toBe("create_draft");
		expect(calls[0][1]).toMatchObject({ customer: "Muster GmbH", period: { month: "2026-11" }, rule: "none", grouping: "project" });
	});

	test("says a refusal by its code and keeps the code", async () => {
		const error = { message: "The customer has nothing to bill.", type: "ValidationError", refusal: "nothing_billable" };
		const { store } = await opened({ create_draft: () => ({ ok: false, error }) });
		expect(await store.create_draft()).toBe(false);
		// The code chooses the text; the server's sentence stands in only for a code the page does not know.
		const text = "Nothing in this period can be billed.";
		expect(store.state.draft).toEqual({ state: "error", customer: "Muster GmbH", message: text, refusal: "nothing_billable" });
		expect(store.state.announcement).toBe(text);
		const plain = await opened({ create_draft: () => ({ ok: false, error: { message: "Offline.", type: null } }) });
		await plain.store.create_draft();
		expect(plain.store.state.draft.refusal).toBe(null);
	});

	test("is not sent for a blocked customer or without one, and the reason is said", async () => {
		const { store, calls } = await opened();
		store.state.preview = { status: "blocked", counts: { billed: 1, unmapped: 2 } };
		expect(await store.create_draft()).toBe(false);
		expect(calls).toEqual([]);
		expect(store.state.announcement).toBe("2 entries are not mapped yet.");
		const none = setup();
		expect(await none.store.create_draft()).toBe(false);
	});
});
