import { describe, expect, test } from "bun:test";
import States from "../../public/js/billing/components/States.vue";
import {
	SETTINGS_ROUTE,
	SETUP_PROBLEMS,
	page_state,
	problem_text,
	replaces_workspace,
} from "../../public/js/billing/states.js";
import { fake_store, render } from "./render.js";

// The states of the whole page (design.md, "Zustände"): one decision from the store's state, its precedence, and
// what each state keeps usable. The data is invented.
const READY_SETUP = Object.freeze({ enabled: true, complete: true, ready: true, problems: [], can_open_settings: true });
const INCOMPLETE = Object.freeze({
	enabled: true,
	complete: false,
	ready: false,
	problems: ["address_missing", "token_missing"],
	can_open_settings: true,
});

function state(extra = {}) {
	return {
		route: { period: { month: "2026-11" }, customer: null, tab: "entries", filter: "all" },
		status: "ready",
		error: null,
		error_type: null,
		loading: false,
		setup: READY_SETUP,
		setup_error: null,
		fetching: false,
		...extra,
	};
}

describe("the decision", () => {
	test("loading shows skeletons, keeps the period picker and the fetch status, and offers nothing to do", () => {
		const shown = page_state(state({ status: "loading", loading: true }));
		expect(shown).toMatchObject({ kind: "loading", replaces: true, keeps: ["period", "fetch"], action: null, notices: [] });
		expect(shown.heading).toBe("Loading the billing page…");
		expect(shown.text).toBeTruthy();
		expect(shown.announcement).toBe("Loading the billing page…");
	});

	test("an incomplete setup names every problem and links to the settings for whoever may open them", () => {
		const shown = page_state(state({ status: "empty", setup: INCOMPLETE }));
		expect(shown).toMatchObject({ kind: "not_set_up", replaces: true, keeps: ["period", "fetch"], hint: "" });
		expect(shown.problems).toEqual([
			{ code: "address_missing", text: problem_text("address_missing") },
			{ code: "token_missing", text: problem_text("token_missing") },
		]);
		expect(shown.action).toEqual({ kind: "settings", label: "Open the Stempelwerk Settings", href: SETTINGS_ROUTE });
		expect(SETTINGS_ROUTE).toBe("/app/stempelwerk-settings");
		expect(shown.announcement).toContain(shown.heading);
	});

	test("without the right to open the settings it asks for an administrator instead of a link", () => {
		const shown = page_state(state({ status: "empty", setup: { ...INCOMPLETE, can_open_settings: false } }));
		expect(shown.kind).toBe("not_set_up");
		expect(shown.action).toBeNull();
		expect(shown.hint).toBe("Ask an administrator to complete the Stempelwerk Settings.");
	});

	test("switched-off fetching with nothing to show is not set up either", () => {
		const off = { enabled: false, complete: true, ready: false, problems: ["disabled"], can_open_settings: true };
		expect(page_state(state({ status: "empty", setup: off })).kind).toBe("not_set_up");
	});

	test("every problem code has its own sentence, an unknown one is named as it came", () => {
		expect(SETUP_PROBLEMS).toEqual([
			"disabled",
			"address_missing",
			"token_missing",
			"start_date_missing",
			"company_missing",
			"default_item_missing",
			"price_list_missing",
			"price_list_currency",
			"fiscal_year_missing",
		]);
		const texts = SETUP_PROBLEMS.map(problem_text);
		expect(new Set(texts).size).toBe(SETUP_PROBLEMS.length);
		expect(texts.every(Boolean)).toBe(true);
		expect(problem_text("cosmic_rays")).toBe("Unknown problem: cosmic_rays");
	});

	test("an error without data gives the server's sentence and a retry", () => {
		const shown = page_state(state({ status: "error", error: "Kimai is down for maintenance." }));
		expect(shown).toMatchObject({ kind: "error", replaces: true, keeps: ["period", "fetch"] });
		expect(shown.heading).toBe("The billing page could not be loaded.");
		expect(shown.text).toBe("Kimai is down for maintenance.");
		expect(shown.action).toEqual({ kind: "retry", label: "Try again" });
	});

	test.each([[null], [""], ["Traceback (most recent call last):\n  File \"api.py\", line 1"]])(
		"an error never shows a raw trace or nothing (%#)",
		(error) => {
			expect(page_state(state({ status: "error", error })).text).toBe("Something went wrong. Try again.");
		}
	);

	test("a status the page does not know is shown as an error, never as fine", () => {
		expect(page_state(state({ status: "sideways" })).kind).toBe("error");
	});

	test("an empty period is named, with fetching as the primary and another period as the second way", () => {
		const shown = page_state(state({ status: "empty" }), "November 2026");
		expect(shown).toMatchObject({ kind: "empty", replaces: true, keeps: ["period", "fetch"], notices: [] });
		expect(shown.heading).toBe("No open hours in November 2026");
		expect(shown.action).toEqual({ kind: "fetch", label: "Fetch now", disabled: false });
		expect(shown.secondary).toEqual({ kind: "previous_period", label: "Previous period" });
		expect(page_state(state({ status: "empty", fetching: true })).action.disabled).toBe(true);
		expect(page_state(state({ status: "empty" })).heading).toBe("No open hours in this period");
	});

	test("without permission nothing else counts, and nothing is offered", () => {
		for (const extra of [
			{ status: "error", error: "Not permitted", error_type: "PermissionError" },
			{ status: "loading", setup: null, setup_error: { message: "Not permitted", type: "PermissionError" } },
		]) {
			const shown = page_state(state({ ...extra, setup: extra.setup === undefined ? INCOMPLETE : extra.setup }));
			expect(shown).toMatchObject({ kind: "forbidden", replaces: true, keeps: [], action: null, secondary: null });
			expect(shown.heading).toBe("You have no access to billing.");
			expect(shown.text).toBe("Ask an administrator for access to billing.");
		}
	});

	test("the precedence: no permission, loading, not set up, error, empty, ready", () => {
		expect(page_state(state({ status: "loading", setup: INCOMPLETE })).kind).toBe("loading");
		expect(page_state(state({ status: "error", setup: INCOMPLETE })).kind).toBe("not_set_up");
		// With data on the page an incomplete setup does not hide it; it is said above the data.
		const ready = page_state(state({ status: "ready", setup: INCOMPLETE }));
		expect(ready).toMatchObject({ kind: "ready", replaces: false, keeps: ["period", "fetch"], action: null });
		expect(ready.notices.map((notice) => notice.kind)).toEqual(["setup"]);
		// Without a known setup the page cannot say it is incomplete and shows what the overview gives.
		expect(page_state(state({ status: "empty", setup: null })).kind).toBe("empty");
	});

	test("ready shows nothing of its own, a failure after data and a setup that is not ready are said above it", () => {
		expect(page_state(state())).toMatchObject({ kind: "ready", replaces: false, notices: [], announcement: "" });
		const stale = page_state(state({ error: "The server could not be reached. Try again." }));
		expect(stale.notices).toEqual([
			{
				kind: "stale",
				heading: "The page could not be updated.",
				text: "The server could not be reached. Try again.",
				problems: [],
				hint: "",
				action: { kind: "retry", label: "Try again" },
			},
		]);
		expect(stale.announcement).toBe("The page could not be updated. The server could not be reached. Try again.");
		const not_ready = { ...READY_SETUP, ready: false, problems: ["fiscal_year_missing"], can_open_settings: false };
		const notice = page_state(state({ status: "empty", setup: not_ready })).notices[0];
		expect(notice).toMatchObject({ kind: "setup", heading: "Drafts cannot be created yet.", action: null });
		expect(notice.problems).toEqual([{ code: "fiscal_year_missing", text: problem_text("fiscal_year_missing") }]);
		expect(notice.hint).toBe("Ask an administrator to complete the Stempelwerk Settings.");
	});

	test("the workspace is replaced in every state but ready", () => {
		expect(replaces_workspace(state())).toBe(false);
		for (const status of ["loading", "error", "empty"]) expect(replaces_workspace(state({ status }))).toBe(true);
		expect(replaces_workspace(state({ status: "empty", setup: INCOMPLETE }))).toBe(true);
	});
});

describe("States.vue", () => {
	test("loading: skeleton rows, no spinner, announced", async () => {
		const store = fake_store({ status: "loading", loading: true, setup: null });
		const html = await render(States, { store });
		expect(html).toContain('role="status"');
		expect(html).toContain('aria-label="Loading the billing page…"');
		expect((html.match(/stempelwerk-billing__state-skeleton"/g) || []).length).toBe(6);
		expect(html).not.toContain("spinner");
		expect(store.calls).toContainEqual(["announce", "Loading the billing page…"]);
	});

	test("not set up: a heading, the problems as a list, the settings as the one primary action", async () => {
		const html = await render(States, { store: fake_store({ status: "empty", setup: INCOMPLETE }) });
		expect(html).toMatch(/<h2[^>]*>Billing is not set up yet.<\/h2>/);
		expect((html.match(/<li/g) || []).length).toBe(2);
		expect(html).toMatch(/<a[^>]*class="btn btn-primary btn-sm"[^>]*href="\/app\/stempelwerk-settings"/);
		expect((html.match(/btn-primary/g) || []).length).toBe(1);
	});

	test("not set up without the right to the settings: the sentence for an administrator, no link", async () => {
		const setup = { ...INCOMPLETE, can_open_settings: false };
		const html = await render(States, { store: fake_store({ status: "empty", setup }) });
		expect(html).toContain("Ask an administrator to complete the Stempelwerk Settings.");
		expect(html).not.toContain("<a");
	});

	test("error: an alert with the server's sentence and a retry", async () => {
		const html = await render(States, { store: fake_store({ status: "error", error: "Kimai is down." }) });
		expect(html).toContain('role="alert"');
		expect(html).toContain("Kimai is down.");
		expect(html).toMatch(/<button type="button" class="btn btn-primary btn-sm"[^>]*>Try again<\/button>/);
	});

	test("empty: the period named, fetching primary and disabled while a fetch runs, the previous period beside it", async () => {
		const globals = globalThis;
		globals.moment = (month) => ({ format: () => `Month ${month}` });
		try {
			const html = await render(States, { store: fake_store({ status: "empty", fetching: true }) });
			expect(html).toContain("No open hours in Month 2026-11");
			expect(html).toMatch(/class="btn btn-primary btn-sm" disabled[^>]*>Fetch now</);
			expect(html).toMatch(/class="btn btn-default btn-sm"[^>]*>Previous period</);
		} finally {
			delete globals.moment;
		}
	});

	test("a custom range is named by its days", async () => {
		const store = fake_store({ status: "empty", route: { period: { first: "2026-11-03", last: "2026-11-20" } } });
		expect(await render(States, { store })).toContain("No open hours in 2026-11-03 to 2026-11-20");
	});

	test("forbidden: a heading and a sentence, nothing to click", async () => {
		const store = fake_store({ status: "error", error: "No.", error_type: "PermissionError" });
		const html = await render(States, { store });
		expect(html).toContain("You have no access to billing.");
		expect(html).not.toContain("<button");
	});

	test("ready: nothing of its own and nothing announced; a failure after data is an alert above it", async () => {
		const quiet = fake_store();
		const html = await render(States, { store: quiet });
		expect(html).not.toContain("<h2");
		expect(quiet.calls).toEqual([]);
		const stale = fake_store({ error: "Lost the connection." });
		const banner = await render(States, { store: stale });
		expect(banner).toContain('role="alert"');
		expect(banner).toMatch(/<h2[^>]*>The page could not be updated.<\/h2>/);
		expect(banner).toContain(">Try again<");
		expect(stale.calls).toContainEqual(["announce", "The page could not be updated. Lost the connection."]);
	});
});
