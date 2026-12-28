// Invented example answers for the dashboard, built from those of the import overview (fixtures.js) and in the same
// shapes, and the scenarios of its browser run (dashboard_shoot.mjs) and of the stand-in desk (desk.js).
// dashboard_fixtures.test.js holds them to contract.json.
import {
	COMPANIES,
	COMPANY,
	FAILED_RUN,
	FETCH_STATUS,
	FETCH_THREE,
	LAST_RUN,
	OVERVIEW,
	SETUP_MISSING,
	SETUP_NONE,
	SETUP_READY,
	SETUP_THREE,
	fetch_of,
	setup_connection,
	setup_of,
} from "./fixtures.js";

// The day of the stand-in desk (desk.js, system_datetime), and the three periods the dashboard asks for on it.
export const TODAY = "2026-12-02";
export const PERIODS = {
	month: { month: "2026-12" },
	previous: { month: "2026-11" },
	year: { first: "2025-12-03", last: "2026-12-02" },
};

function total(entries, hours) {
	return { entries, hours };
}

function customer(number, label, entries, hours) {
	return { customer: `CUST-000${number}`, label, entries, hours, unmapped: 0 };
}

const NONE = total(0, 0);

function overview(period, totals, customers = []) {
	const rest = { all: NONE, mapped: NONE, unmapped: NONE, stale: NONE, mark_set: NONE, mark_pending: NONE };
	return { ...OVERVIEW, period, customer: null, totals: { ...rest, ...totals }, customers, without_customer: NONE };
}

export const MONTH = overview(
	{ value: "2026-12", first: "2026-12-01", last: "2026-12-31" },
	{ all: total(640, 1034.5), mapped: total(637, 1030), unmapped: total(3, 4.5), mark_set: total(640, 1034.5) },
	[
		customer(1, "Beispiel AG", 255, 412.25),
		customer(2, "Muster GmbH", 184, 298),
		customer(3, "Probe KG", 117, 189.25),
		customer(4, "Zeta & Söhne KG", 84, 135),
	]
);
export const PREVIOUS = overview({ value: "2026-11", first: "2026-11-01", last: "2026-11-30" }, { all: total(612, 1012) });
export const YEAR = overview(
	{ value: "2025-12-03..2026-12-02", first: "2025-12-03", last: "2026-12-02" },
	{ all: total(1252, 2046.5), mapped: total(1245, 2034), unmapped: total(7, 12.5), stale: total(1, 1.75), mark_set: total(1250, 2043), mark_pending: total(2, 3.5) }
);

const OVERVIEWS = { month: MONTH, previous: PREVIOUS, year: YEAR };
const SUCCESS = { ...LAST_RUN, status: "success", counts: { ...LAST_RUN.counts, read: 48, unmapped: 2, export_pending: 0 } };
const FETCHED = { ...FETCH_STATUS, last_run: SUCCESS };
const NEVER = fetch_of({ ...FETCH_STATUS, last_run: null });
// Six connections, more than a card shows at once: one failed, one brought open entries, one was never fetched.
const SIX = ["Muster Nord GmbH", "Muster Süd GmbH", "Muster West KG", "Probe Alpha AG", "Probe Beta AG", "Probe Gamma AG"];
const SIX_RUNS = [SUCCESS, FAILED_RUN, SUCCESS, LAST_RUN, null, SUCCESS];
const BUSY = { type: "ValidationError", message: "The database is busy.", refusal: null };

function without_mark(overviews) {
	return Object.fromEntries(Object.entries(overviews).map(([name, answer]) => [name, { ...answer, export_mark: false }]));
}

function scenario(text, overrides = {}) {
	return { text, page: "dashboard", overview: YEAR, overviews: OVERVIEWS, entries: false, setup: SETUP_READY, fetch: fetch_of(FETCHED), ...overrides };
}

// What the stand-in server answers and which rights the desk knows. `fail` names a method that fails, or one of the
// three overviews by its period.
export const DASHBOARD_SCENARIOS = {
	dashboard_ready: scenario("a month with entries, the last fetch fine"),
	dashboard_no_mark: scenario("the same with the export mark switched off", {
		overview: { ...YEAR, export_mark: false },
		overviews: without_mark(OVERVIEWS),
		fetch: fetch_of({ ...FETCHED, export_mark: false }),
	}),
	dashboard_first_steps: scenario("no fetch has ever run and nothing is set up", { setup: SETUP_MISSING, fetch: NEVER }),
	dashboard_first_fetch: scenario("no fetch has ever run, the connection is set up", { fetch: NEVER }),
	dashboard_limited: scenario("a project role: no fetch log, no settings, no new Timesheets, and the last fetch failed", {
		setup: setup_of([setup_connection(COMPANY, [], false)], false),
		fetch: fetch_of({ ...FETCHED, last_run: { ...SUCCESS, status: "failed", error: { code: "unreachable", message: null } } }),
		can_read_fetch_log: false,
		can_read_mapping: false,
		can_create: false,
	}),
	dashboard_partial: scenario("two of the three overviews cannot be read", { fail: { previous: BUSY, year: BUSY } }),
	dashboard_off: scenario("fetching is switched off after a first fetch", {
		setup: setup_of([setup_connection(COMPANY, ["disabled"])]),
	}),
	dashboard_loading: scenario("no answer yet", { hang: true }),
	dashboard_first_none: scenario("no connection yet, for a user who may make one", { setup: SETUP_NONE, fetch: fetch_of() }),
	dashboard_first_ask: scenario("no connection yet, for a user who may not make one", { setup: setup_of([], false), fetch: fetch_of() }),
	dashboard_companies: scenario("three connections, the last fetch of one failed", { setup: SETUP_THREE, fetch: FETCH_THREE }),
	dashboard_company: scenario("three connections, one company chosen", {
		setup: SETUP_THREE,
		fetch: FETCH_THREE,
		route: `company=${encodeURIComponent(COMPANIES[1])}`,
	}),
	dashboard_filter: scenario("the choice of the company", { setup: SETUP_THREE, fetch: FETCH_THREE, action: "company" }),
	dashboard_six: scenario("six connections, more than the card shows at once", {
		setup: setup_of(SIX.map((company) => setup_connection(company))),
		fetch: fetch_of(...SIX.map((company, index) => ({ ...FETCH_STATUS, company, last_run: SIX_RUNS[index] }))),
	}),
};

// Which of the three overviews a period asks for: the twelve months are a range, the months are told by their name.
export function figure_of(period) {
	const text = String(period);
	if (text.includes("..")) return "year";
	return text === PERIODS.month.month ? "month" : "previous";
}
