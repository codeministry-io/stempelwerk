import { describe, expect, test } from "bun:test";
import {
	FIGURES,
	IMPORT_ROUTE,
	dashboard_periods,
	dashboard_view,
	first_steps,
	import_href,
	load_notice,
	month_name,
	status_block,
	tiles,
	today_of,
} from "../../public/js/dashboard/dashboard.js";
import { fetch_state, next_order } from "../../public/js/import/connections.js";
import { FETCH_LOG_ROUTE } from "../../public/js/import/fetch_status.js";
import { NEW_CONNECTION_ROUTE, SETTINGS_ROUTE } from "../../public/js/import/states.js";
import { MAX_PERIOD_DAYS, parse_query, period_text } from "../../public/js/import/route.js";
import { MONTH, PERIODS, PREVIOUS, TODAY, YEAR } from "./dashboard_fixtures.js";
import { COMPANIES, COMPANY, FETCH_STATUS, FETCH_THREE, LAST_RUN, SETUP_MISSING, SETUP_NONE, SETUP_READY, SETUP_THREE, setup_connection, setup_of } from "./fixtures.js";

const NUMBERS = { decimal: ",", group: "." };
const SHOWN = { numbers: NUMBERS, locale: "de" };
const relative = () => "12 minutes ago";
const BUSY = { message: "The database is busy.", type: "ValidationError" };

function figure(value = null, error = null) {
	return { value, error };
}

// The state with one connection, whose last run and export mark a test names (`fetch` undefined and `fetch_mark` null
// before they are read), or with the `connections` it gives.
function state_of(overrides = {}) {
	const { figures, company = null, fetch = { ...LAST_RUN, status: "success" }, fetch_mark = true, unread = false, ...rest } = overrides;
	const connections = unread || fetch_mark === null ? null : [{ ...FETCH_STATUS, last_run: fetch, export_mark: fetch_mark }];
	const state = {
		...fetch_state(),
		route: { company },
		connections,
		asked: rest.fetching ? [null] : [],
		known: true,
		refreshing: false,
		setup: SETUP_READY,
		setup_error: null,
		can_read_fetch_log: true,
		can_read_mapping: true,
		can_create: true,
		periods: PERIODS,
		figures: { month: figure(MONTH), previous: figure(PREVIOUS), year: figure(YEAR), ...figures },
		...rest,
	};
	return { ...state, order: next_order(state) };
}

function totals(overview, changed) {
	return { ...overview, totals: { ...overview.totals, ...changed } };
}

describe("the three periods", () => {
	test("the running month, the month before and the twelve months up to today", () => {
		expect(dashboard_periods(TODAY)).toEqual(PERIODS);
		expect(Object.keys(PERIODS)).toEqual(FIGURES);
	});

	test("in January the month before is in the year before", () => {
		expect(dashboard_periods("2027-01-01")).toEqual({
			month: { month: "2027-01" },
			previous: { month: "2026-12" },
			year: { first: "2026-01-02", last: "2027-01-01" },
		});
	});

	test("the twelve months stay within what the contract takes, also across a leap day", () => {
		for (const today of ["2028-02-29", "2028-12-31", "2029-01-15"]) {
			const { first, last } = dashboard_periods(today).year;
			const days = (Date.parse(last) - Date.parse(first)) / 86400000 + 1;
			expect(days).toBe(365);
			expect(days).toBeLessThanOrEqual(MAX_PERIOD_DAYS);
		}
	});

	test("today is the day of the site, and that of the browser where the desk does not tell", () => {
		expect(today_of({ datetime: { system_datetime: () => "2026-12-02 08:12:00" } })).toBe(TODAY);
		expect(today_of({}, new Date(2027, 0, 5, 23, 59))).toBe("2027-01-05");
	});

	test("a month is named in the user's language, without its year", () => {
		expect(month_name({ month: "2026-12" }, "de")).toBe("Dezember");
		expect(month_name({ month: "2026-03" }, "en")).toBe("March");
		// A language the browser does not know is no reason for a page without a name.
		expect(month_name({ month: "2026-03" }, "not a language")).toBe("March");
	});
});

describe("the links into the import overview", () => {
	test("carry the period and the state, in the order the overview writes them", () => {
		expect(import_href({ period: PERIODS.month })).toBe("/desk/stempelwerk-import?period=2026-12");
		expect(import_href({ period: PERIODS.year, state: "unmapped" })).toBe("/desk/stempelwerk-import?period=2025-12-03..2026-12-02&state=unmapped");
		expect(import_href({ state: "unmapped" })).toBe("/desk/stempelwerk-import?state=unmapped");
		expect(import_href()).toBe(IMPORT_ROUTE);
	});
});

describe("which of its faces the dashboard shows", () => {
	test("loading until both states are known, the first steps before the first fetch, the figures after", () => {
		expect(dashboard_view(state_of({ known: false, unread: true }))).toBe("loading");
		expect(dashboard_view(state_of({ fetch: null }))).toBe("first_steps");
		expect(dashboard_view(state_of({ connections: [], setup: SETUP_NONE }))).toBe("first_steps");
		expect(dashboard_view(state_of())).toBe("figures");
	});

	test("a second connection that was never fetched brings the first steps not back, chosen or not", () => {
		const connections = [FETCH_THREE.connections[0], { ...FETCH_STATUS, company: COMPANIES[1], last_run: null }];
		expect(dashboard_view(state_of({ connections, setup: SETUP_THREE }))).toBe("figures");
		expect(dashboard_view(state_of({ connections, setup: SETUP_THREE, company: COMPANIES[1] }))).toBe("figures");
	});

	test("a state of the fetch that cannot be read leaves the figures, which the server still answers", () => {
		expect(dashboard_view(state_of({ unread: true, fetch_read_error: "No." }))).toBe("figures");
	});
});

describe("the four tiles", () => {
	test("show the server's numbers with the line below each", () => {
		const shown = tiles(state_of(), SHOWN);
		expect(shown.map(({ key, label, value, unit, sub, tone, status }) => [key, label, value, unit, sub, tone, status])).toEqual([
			["hours", "Hours in Dezember", "1.034,50", "h", "Previous month: 1.012,00 h", "", "ready"],
			["entries", "Entries in Dezember", "640", "", "4 customers", "", "ready"],
			["unmapped", "Unmapped", "7", "", "12,50 h · last 12 months", "orange", "ready"],
			["mark_pending", "Mark pending", "2", "", "Retried with the next fetch", "", "ready"],
		]);
	});

	test("each leads to the entries its number counts: its period and its state, and no other filter", () => {
		const shown = tiles(state_of(), SHOWN);
		const year = "2025-12-03..2026-12-02";
		expect(shown.map((tile) => tile.href.split("?")[1])).toEqual([
			"period=2026-12",
			"period=2026-12",
			`period=${year}&state=unmapped`,
			`period=${year}&state=mark_pending`,
		]);
		for (const tile of shown) {
			const route = parse_query(tile.href.slice(tile.href.indexOf("?")));
			const asked = ["hours", "entries"].includes(tile.key) ? MONTH : YEAR;
			expect([route.customer, period_text(route.period)]).toEqual([null, asked.period.value]);
			expect(route.state).toBe({ unmapped: "unmapped", mark_pending: "mark_pending" }[tile.key] || "all");
		}
	});

	test("each carries the chosen company", () => {
		for (const tile of tiles(state_of({ company: COMPANIES[1], connections: FETCH_THREE.connections }), SHOWN)) {
			expect(parse_query(tile.href.slice(tile.href.indexOf("?"))).company).toBe(COMPANIES[1]);
		}
		expect(import_href({ company: "A & B KG" })).toBe("/desk/stempelwerk-import?company=A+%26+B+KG");
	});

	test("with the export mark off the fourth is the outdated entries, with their own filter", () => {
		const fourth = tiles(state_of({ fetch_mark: false }), SHOWN)[3];
		expect(fourth).toMatchObject({
			key: "stale",
			label: "Outdated",
			value: "1",
			sub: "Submitted Timesheets that no longer match Kimai",
			href: "/desk/stempelwerk-import?period=2025-12-03..2026-12-02&state=stale",
		});
	});

	test("the overview tells about the mark where the state of the fetch does not, and before both it counts as on", () => {
		const off = { ...YEAR, export_mark: false };
		expect(tiles(state_of({ fetch_mark: null, figures: { year: figure(off) } }), SHOWN)[3].key).toBe("stale");
		expect(tiles(state_of({ fetch_mark: null, figures: { year: figure() } }), SHOWN)[3].key).toBe("mark_pending");
	});

	test("nothing unmapped is good news and says so, one customer is one, no pending mark promises nothing", () => {
		const year = totals(YEAR, { unmapped: { entries: 0, hours: 0 }, mark_pending: { entries: 0, hours: 0 } });
		const month = { ...MONTH, customers: MONTH.customers.slice(0, 1) };
		const [, entries, unmapped, pending] = tiles(state_of({ figures: { month: figure(month), year: figure(year) } }), SHOWN);
		expect(entries.sub).toBe("1 customer");
		expect([unmapped.value, unmapped.tone, unmapped.sub]).toEqual(["0", "green", "Everything is mapped"]);
		expect([pending.value, pending.sub]).toEqual(["0", "Last 12 months"]);
	});

	test("where nothing was imported at all, nothing is praised as mapped", () => {
		const none = { entries: 0, hours: 0 };
		const [, , unmapped] = tiles(state_of({ figures: { year: figure(totals(YEAR, { all: none, unmapped: none })) } }), SHOWN);
		expect([unmapped.value, unmapped.tone, unmapped.sub]).toEqual(["0", "", "0,00 h · last 12 months"]);
	});

	test("a screen reader hears the number with its word and where the link leads", () => {
		expect(tiles(state_of(), SHOWN).map((tile) => tile.name)).toEqual([
			"Hours in Dezember: 1.034,50 h. Previous month: 1.012,00 h. Opens the import overview.",
			"Entries in Dezember: 640 entries. 4 customers. Opens the import overview.",
			"Unmapped: 7 entries. 12,50 h · last 12 months. Opens the import overview.",
			"Mark pending: 2 entries. Retried with the next fetch. Opens the import overview.",
		]);
	});

	test("a figure that failed is not available and never a zero; its link still leads to the entries", () => {
		const failed = figure(null, BUSY);
		const shown = tiles(state_of({ figures: { month: failed, previous: failed, year: failed } }), SHOWN);
		expect(shown.map((tile) => [tile.value, tile.unit, tile.sub, tile.tone, tile.status])).toEqual(
			Array(4).fill(["Not available", "", "", "", "failed"])
		);
		expect(shown.map((tile) => tile.href)).toEqual(tiles(state_of(), SHOWN).map((tile) => tile.href));
		expect(shown[2].name).toBe("Unmapped: Not available. Opens the import overview.");
		expect(shown.some((tile) => /\d/.test(`${tile.value}${tile.sub}`))).toBe(false);
	});

	test("the month stands alone while the month before is on its way, and says so when that failed", () => {
		expect(tiles(state_of({ figures: { previous: figure() } }), SHOWN)[0]).toMatchObject({ value: "1.034,50", sub: "" });
		expect(tiles(state_of({ figures: { previous: figure(null, BUSY) } }), SHOWN)[0].sub).toBe("Previous month: Not available");
	});

	test("before the answers every tile waits, also before the periods are known", () => {
		const blank = { month: figure(), previous: figure(), year: figure() };
		for (const periods of [PERIODS, null]) {
			const shown = tiles(state_of({ periods, figures: blank }), SHOWN);
			expect(shown.map((tile) => [tile.value, tile.status])).toEqual(Array(4).fill(["", "loading"]));
		}
	});
});

describe("the one notice for what could not be loaded", () => {
	test("is not there while everything answers", () => {
		expect(load_notice(state_of())).toBeNull();
	});

	test("says each reason once, however many figures failed for it", () => {
		const failed = figure(null, BUSY);
		expect(load_notice(state_of({ figures: { previous: failed, year: failed } }))).toEqual({
			heading: "Some figures could not be loaded.",
			text: "The database is busy.",
		});
	});

	test("takes in the state of the fetch and of the settings", () => {
		const setup_error = { message: "The settings are locked.", type: "ValidationError" };
		expect(load_notice(state_of({ setup: null, setup_error, fetch_read_error: "Offline." }))).toEqual({
			heading: "The state of the import could not be loaded.",
			text: "The settings are locked. Offline.",
		});
		expect(load_notice(state_of({ fetch_read_error: "Offline.", figures: { month: figure(null, { message: "Offline." }) } }))).toEqual({
			heading: "Some figures could not be loaded.",
			text: "Offline.",
		});
	});
});

describe("the status of the import", () => {
	const block = (overrides) => status_block(state_of(overrides), relative);

	test("after a fetch: when, what it read, the way to the log and the fetch", () => {
		expect(block()).toEqual({
			indicator: "orange",
			headline: "Fetched 12 minutes ago",
			lines: ["214 read · 3 unmapped · 2 marks pending"],
			log: FETCH_LOG_ROUTE,
			settings: null,
			can_fetch: true,
			busy: false,
		});
	});

	test("without the mark its counter is left out", () => {
		expect(block({ fetch_mark: false }).lines).toEqual(["214 read · 3 unmapped"]);
	});

	test("while a fetch runs it is busy", () => {
		expect(block({ fetching: true })).toMatchObject({ indicator: "blue", headline: "Fetching from Kimai…", lines: [], busy: true });
	});

	test("a failed fetch says why to whoever may read the log, and to nobody else", () => {
		const fetch = { ...LAST_RUN, status: "failed", error: { code: "unreachable", message: "Kimai did not answer." } };
		expect(block({ fetch })).toMatchObject({ indicator: "red", headline: "The last fetch failed: Kimai did not answer." });
		// Even if an answer carried the sentence, it would not be shown.
		expect(block({ fetch, can_read_fetch_log: false })).toMatchObject({ indicator: "red", headline: "The last fetch failed.", log: null });
	});

	test("a fetch the server did not start says why", () => {
		expect(block({ fetch_error: "Not now." })).toMatchObject({ indicator: "red", headline: "Not now.", can_fetch: true });
	});

	test("a state that could not be read is not known; its reason stands in the notice alone", () => {
		expect(block({ fetch_read_error: "Offline." })).toMatchObject({ indicator: "gray", headline: "The state of the fetch is not known yet.", lines: [] });
	});

	test("no fetch for a user who may not create Timesheets", () => {
		expect(block({ can_create: false }).can_fetch).toBe(false);
	});

	test("switched off: said first, the last fetch below, the way to the settings instead of a fetch the server refuses", () => {
		const setup = setup_of([setup_connection(COMPANY, ["disabled"])]);
		expect(block({ setup })).toEqual({
			indicator: "gray",
			headline: "Fetching from Kimai is switched off.",
			lines: ["Fetched 12 minutes ago · 214 read · 3 unmapped · 2 marks pending"],
			log: FETCH_LOG_ROUTE,
			settings: { href: SETTINGS_ROUTE, label: "Open the Kimai connections", hint: "" },
			can_fetch: false,
			busy: false,
		});
	});

	test("incomplete: what is missing, and whom to ask for a user who may not open the settings", () => {
		const setup = setup_of([setup_connection(COMPANY, ["token_missing"], false)], false);
		const shown = block({ setup });
		expect(shown.headline).toBe("The import is not set up completely.");
		expect(shown.lines[0]).toBe("The API token for Kimai is missing.");
		expect(shown.settings).toEqual({ href: null, label: "", hint: "Ask an administrator to set up a Kimai connection." });
	});

	test("a fetch under way is said before the settings are", () => {
		const setup = setup_of([setup_connection(COMPANY, ["disabled"])]);
		expect(block({ setup, fetching: true })).toMatchObject({ indicator: "blue", busy: true });
	});
});

describe("the status of several connections", () => {
	const block = (overrides) => status_block(state_of({ setup: SETUP_THREE, connections: FETCH_THREE.connections, ...overrides }), relative);

	test("the headline counts the failed ones and the rows say the rest", () => {
		expect(block()).toEqual({
			indicator: "red",
			headline: "1 of 3 connections failed",
			lines: [],
			log: FETCH_LOG_ROUTE,
			settings: null,
			can_fetch: true,
			busy: false,
		});
	});

	test("while nothing failed it says when the latest was fetched", () => {
		const connections = FETCH_THREE.connections.map((one) => ({ ...one, last_run: FETCH_THREE.connections[0].last_run }));
		expect(block({ connections })).toMatchObject({ indicator: "green", headline: "Fetched 12 minutes ago", lines: [], settings: null });
	});

	test("a chosen company has the block of its connection alone", () => {
		expect(block({ company: COMPANIES[1] })).toMatchObject({ indicator: "red", headline: "The last fetch failed: Kimai did not answer.", can_fetch: true });
		expect(block({ company: COMPANIES[2] })).toMatchObject({ headline: "Fetching from Kimai is switched off.", can_fetch: false });
	});

	test("while none can fetch the settings take the place of the fetch, and what each lacks stands in its row", () => {
		const setup = setup_of(COMPANIES.map((company) => setup_connection(company, ["disabled"])));
		const connections = FETCH_THREE.connections.map((one) => ({ ...one, enabled: false }));
		expect(block({ setup, connections })).toMatchObject({
			headline: "Fetching is off",
			lines: [],
			settings: { href: SETTINGS_ROUTE, label: "Open the Kimai connections", hint: "" },
			can_fetch: false,
		});
	});

	test("a company without a connection says so and has nothing to fetch", () => {
		expect(block({ company: "Fremd AG" })).toMatchObject({ indicator: "gray", headline: "There is no Kimai connection.", can_fetch: false });
	});
});

describe("the first steps", () => {
	const steps = (overrides) => first_steps(state_of({ fetch: null, ...overrides }));

	test("nothing set up: what is missing under the first step, the fetch waits", () => {
		const [connect, fetch, map] = steps({ setup: SETUP_MISSING });
		expect(connect).toMatchObject({
			key: "connect",
			number: 1,
			state: "current",
			title: "Set up the connection to Kimai",
			settings: { href: SETTINGS_ROUTE, label: "Open the Kimai connections", hint: "" },
		});
		expect(connect.problems.length).toBe(SETUP_MISSING.connections[0].problems.length);
		expect(connect.problems[1]).toBe("The address of the Kimai server is missing.");
		expect(fetch).toMatchObject({ key: "fetch", number: 2, state: "waiting", fetch: { enabled: false, busy: false } });
		expect(map).toMatchObject({ key: "map", number: 3, state: "waiting", href: "/desk/stempelwerk-import?state=unmapped" });
	});

	test("without a connection the first step leads to a new one, or says whom to ask", () => {
		const none = { connections: [], setup: SETUP_NONE };
		const [connect, fetch] = steps(none);
		expect(connect).toMatchObject({
			state: "current",
			text: "Every company has a connection to Kimai of its own.",
			problems: [],
			settings: { href: NEW_CONNECTION_ROUTE, label: "Create a Kimai connection", hint: "" },
		});
		expect(fetch).toMatchObject({ state: "waiting", fetch: { enabled: false } });
		expect(steps({ ...none, setup: setup_of([], false) })[0].settings).toEqual({ href: null, label: "", hint: "Ask an administrator to set up a Kimai connection." });
	});

	test("one connection that is set up is enough; while none is, each names what it lacks", () => {
		const never = FETCH_THREE.connections.map((one) => ({ ...one, last_run: null }));
		expect(steps({ connections: never, setup: SETUP_THREE })[0]).toMatchObject({ state: "done" });
		const setup = setup_of([setup_connection(COMPANIES[0], ["token_missing"]), setup_connection(COMPANIES[1], ["disabled"])]);
		expect(steps({ connections: never.slice(0, 2), setup })[0].problems).toEqual([
			`${COMPANIES[0]}: The API token for Kimai is missing.`,
			`${COMPANIES[1]}: Fetching from Kimai is switched off.`,
		]);
	});

	test("without the right to the settings the first step says whom to ask", () => {
		const [connect] = steps({ setup: setup_of([setup_connection(COMPANY, ["token_missing"], false)], false) });
		expect(connect.settings).toEqual({ href: null, label: "", hint: "Ask an administrator to set up a Kimai connection." });
	});

	test("set up: the first step is done and the fetch is next", () => {
		const [connect, fetch] = steps();
		expect(connect).toMatchObject({ state: "done", problems: [], settings: null });
		expect(fetch).toMatchObject({ state: "current", fetch: { enabled: true, busy: false }, error: "" });
	});

	test("a first fetch under way is busy, and one that did not start says why", () => {
		expect(steps({ fetching: true })[1]).toMatchObject({ fetch: { enabled: false, busy: true }, text: "Fetching from Kimai…" });
		expect(steps({ fetch_error: "Not now." })[1]).toMatchObject({ error: "Not now.", fetch: { enabled: true, busy: false } });
	});

	test("a user who may not create Timesheets gets the reason instead of the fetch", () => {
		expect(steps({ can_create: false })[1]).toMatchObject({
			fetch: null,
			text: "You may not create Timesheets, so you cannot fetch time entries from Kimai.",
		});
	});

	test("settings that could not be read are not taken for complete", () => {
		const [connect, fetch] = steps({ setup: null, setup_error: BUSY });
		expect(connect).toMatchObject({ state: "current", text: "Not available", problems: [], settings: null });
		expect(fetch).toMatchObject({ state: "waiting", fetch: { enabled: false } });
	});
});

test("the state of the fetch the tests start from has the shape of the server's", () => {
	expect(FETCH_STATUS.last_run).toBe(LAST_RUN);
});
