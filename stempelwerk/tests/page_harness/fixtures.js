// Invented example answers of the server in the shapes of contract.json, for the tests of the harness.
// fixtures.test.js holds every key and every code here to the contract, so no test is built on a field the server
// does not send. The people, customers and projects are made up.

function total(entries, hours) {
	return { entries, hours };
}

function part(value, label, id, name) {
	return { value, label, kimai: { id, name } };
}

const MUSTER = part("CUST-0001", "Muster GmbH", 11, "Muster");
const BEISPIEL = part("CUST-0002", "Beispiel AG", 12, "Beispiel");
const KELLER = part("HR-EMP-0001", "M. Keller", 31, "mkeller");
const BRANDT = part("HR-EMP-0002", "J. Brandt", 32, "jbrandt");

// The companies of the examples: the one with the connection of most scenarios, and two more for a site with three.
export const COMPANY = "Muster Nord GmbH";
export const COMPANIES = [COMPANY, "Muster Süd GmbH", "Muster West KG"];

export const PERIOD = { value: "2026-12", first: "2026-12-01", last: "2026-12-31" };

export const ENTRIES = [
	{
		timesheet: "TS-2026-00048",
		kimai_id: 4711,
		date: "2026-12-02",
		company: COMPANY,
		hours: 1.25,
		description: "Concept for the start page",
		customer: MUSTER,
		project: { value: null, label: null, kimai: { id: 21, name: "Website Relaunch" } },
		activity: part("Konzeption", "Konzeption", 41, "Konzeption"),
		user: KELLER,
		state: "unmapped",
		missing: ["Project"],
		stale: null,
		mark: "set",
		marked_at: "2026-12-02 08:00:12",
	},
	{
		timesheet: "TS-2026-00047",
		kimai_id: 4710,
		date: "2026-12-02",
		company: COMPANY,
		hours: 2,
		description: "",
		customer: BEISPIEL,
		project: part("PROJ-0002", "Shop", 22, "Shop"),
		activity: part("Entwicklung", "Entwicklung", 42, "Development"),
		user: BRANDT,
		state: "mapped",
		missing: [],
		stale: null,
		mark: "pending",
		marked_at: null,
	},
	{
		timesheet: "TS-2026-00046",
		kimai_id: 4709,
		date: "2026-12-01",
		company: COMPANY,
		hours: 1.7833333333,
		description: "Weekly call <b>with</b> the team",
		customer: MUSTER,
		project: part("PROJ-0001", "Relaunch", 21, "Website Relaunch"),
		activity: part("Konzeption", "Konzeption", 41, "Konzeption"),
		user: KELLER,
		state: "mapped",
		missing: [],
		stale: "changed",
		mark: "none",
		marked_at: null,
	},
	{
		timesheet: "TS-2026-00045",
		kimai_id: 4708,
		date: "2026-12-01",
		company: COMPANY,
		hours: 0.5,
		description: "",
		customer: { value: null, label: null, kimai: { id: 13, name: "Neukunde" } },
		project: { value: null, label: null, kimai: null },
		activity: { value: null, label: null, kimai: { id: 43, name: "Support" } },
		user: { value: null, label: null, kimai: { id: 33, name: "extern" } },
		state: "unmapped",
		missing: ["Customer", "Project", "Activity", "User"],
		stale: null,
		mark: "set",
		marked_at: "2026-12-01 18:30:00",
	},
];

export const OVERVIEW = {
	period: PERIOD,
	customer: null,
	company: null,
	export_mark: true,
	totals: {
		all: total(48, 41.5),
		mapped: total(45, 39.25),
		unmapped: total(3, 2.25),
		stale: total(1, 1.75),
		mark_set: total(46, 40),
		mark_pending: total(2, 1.5),
	},
	missing: { Customer: 1, Project: 3, Activity: 1, User: 1 },
	customers: [
		{ customer: "CUST-0002", label: "Beispiel AG", entries: 12, hours: 9.5, unmapped: 0 },
		{ customer: "CUST-0001", label: "Muster GmbH", entries: 33, hours: 30.75, unmapped: 2 },
		{ customer: "CUST-0003", label: "Zeta & Söhne KG", entries: 1, hours: 1, unmapped: 0 },
	],
	without_customer: total(3, 1.25),
};

// The same period with the export mark switched off: the totals of the mark are still sent, the page hides them.
export const OVERVIEW_WITHOUT_MARK = { ...OVERVIEW, export_mark: false };

// A period that holds no entry.
export const OVERVIEW_EMPTY = {
	...OVERVIEW,
	totals: Object.fromEntries(Object.keys(OVERVIEW.totals).map((key) => [key, total(0, 0)])),
	missing: { Customer: 0, Project: 0, Activity: 0, User: 0 },
	customers: [],
	without_customer: total(0, 0),
};

export const PAGE = {
	period: PERIOD,
	customer: null,
	company: null,
	state: "all",
	page: 1,
	page_size: 100,
	total: 148,
	remaining: 48,
	more: true,
	entries: ENTRIES,
	days: [
		{ date: "2026-12-02", entries: 2, hours: 3.25 },
		{ date: "2026-12-01", entries: 5, hours: 7.75 },
	],
};

// The list as the store keeps it (store.js, as_list).
export const LIST = {
	page: PAGE.page,
	total: PAGE.total,
	remaining: PAGE.remaining,
	more: PAGE.more,
	entries: PAGE.entries,
	days: PAGE.days,
};

// The answer of setup_status for the connections given: one per company, and whether the user may make another.
export function setup_of(connections, can_create = true) {
	return { connections, can_create };
}

// One connection in that answer, set up unless problems are named.
export function setup_connection(company, problems = [], can_open_settings = true) {
	const complete = !problems.some((code) => code !== "disabled");
	return { company, enabled: !problems.includes("disabled"), complete, ready: !problems.length, problems, can_open_settings };
}

export const SETUP_READY = setup_of([setup_connection(COMPANY)]);
export const SETUP_MISSING = setup_of([setup_connection(COMPANY, ["disabled", "address_missing", "token_missing", "start_date_missing"])]);
export const SETUP_NONE = setup_of([]);
export const SETUP_THREE = setup_of([setup_connection(COMPANIES[0]), setup_connection(COMPANIES[1]), setup_connection(COMPANIES[2], ["disabled"])]);

export const LAST_RUN = {
	name: "FETCH-2026-00012",
	started: "2026-12-02 08:00:00",
	finished: "2026-12-02 08:00:14",
	status: "partial",
	counts: {
		read: 214,
		created: 48,
		updated: 3,
		unchanged: 163,
		removed: 0,
		skipped_running: 1,
		refused: 0,
		not_saved: 0,
		unmapped: 3,
		marked: 46,
		export_caught_up: 1,
		export_pending: 2,
		export_changed: 0,
		users: 4,
		own_only: 0,
		undistributed: 0,
	},
	error: null,
};

// One connection in the answer of fetch_status, which is also what the realtime event of a finished run carries.
export const FETCH_STATUS = { company: COMPANY, enabled: true, last_run: LAST_RUN, running: false, queued: false, export_mark: true };

// The answer of fetch_status for the connections given.
export function fetch_of(...connections) {
	return { connections };
}

const CLEAN_RUN = { ...LAST_RUN, status: "success", counts: { ...LAST_RUN.counts, read: 48, unmapped: 0, export_pending: 0 } };
export const FAILED_RUN = { ...LAST_RUN, name: "FETCH-2026-00013", status: "failed", error: { code: "unreachable", message: "Kimai did not answer." } };

// Three connections: the last fetch of the first was fine, that of the second failed, and the third is switched off.
export const FETCH_THREE = fetch_of(
	{ ...FETCH_STATUS, last_run: CLEAN_RUN },
	{ ...FETCH_STATUS, company: COMPANIES[1], last_run: FAILED_RUN },
	{ ...FETCH_STATUS, company: COMPANIES[2], enabled: false, last_run: { ...CLEAN_RUN, name: "FETCH-2026-00011" } }
);

// The answer of a mapping of the Kimai project 21: the draft that waited for it and the submitted Timesheet of
// the same project, which is outdated now.
export const MAP_RESULT = {
	mapping: "Project-21",
	mapped: 1,
	unmapped: 0,
	not_saved: 1,
	affected: [
		{ timesheet: "TS-2026-00046", state: "mapped", missing: [], stale: "changed" },
		{ timesheet: "TS-2026-00048", state: "mapped", missing: [], stale: null },
	],
	affected_total: 2,
	affected_more: false,
};

// So many entries that the list has a second page: those above again and again, a day earlier with each round, all
// but the first round mapped.
export function many_entries(count) {
	return Array.from({ length: count }, (_, index) => {
		const round = Math.floor(index / ENTRIES.length);
		const entry = structuredClone(round ? ENTRIES[1] : ENTRIES[index]);
		if (!round) return entry;
		const day = new Date(Date.UTC(2026, 11, 1 - Math.floor(round / 2))).toISOString().slice(0, 10);
		return { ...entry, timesheet: `TS-2026-${String(10000 - index).padStart(5, "0")}`, kimai_id: 4000 - index, date: day };
	});
}

const NEVER_FETCHED = fetch_of({ ...FETCH_STATUS, last_run: null });
const NOT_PERMITTED = { type: "PermissionError", message: "Not permitted.", refusal: "not_permitted" };

const COMPANY_REFUSED = { type: "PermissionError", message: "There is no Kimai connection of this company that you may use.", refusal: "not_permitted" };
const THREE = { setup: SETUP_THREE, fetch: FETCH_THREE };

function scenario(text, overrides = {}) {
	return { text, overview: OVERVIEW, entries: true, setup: SETUP_READY, fetch: fetch_of(FETCH_STATUS), ...overrides };
}

// The scenarios of the browser run (shoot.mjs) and of the stand-in desk (desk.js, ?scenario=): what the stand-in
// server answers, the route the page opens at, the methods that fail ({ type, message, refusal }), whether no
// call ever answers, what the run opens over the page before it looks (`action`), whether the desk brings its Date
// control (`date_control`) and whether the month is longer than a page of the list (`long`).
export const SCENARIOS = {
	ready: scenario("a month with mapped and unmapped entries, the last fetch with pending marks"),
	no_mark: scenario("the same month with the export mark switched off", {
		overview: OVERVIEW_WITHOUT_MARK,
		fetch: fetch_of({ ...FETCH_STATUS, export_mark: false }),
	}),
	unmapped: scenario("filtered to the unmapped entries", { route: "state=unmapped" }),
	mark_pending: scenario("filtered to the entries whose mark is pending", { route: "state=mark_pending" }),
	stale: scenario("filtered to the outdated entries", { route: "state=stale" }),
	customer: scenario("filtered to one customer", { route: "customer=CUST-0001" }),
	empty: scenario("a month without entries, before the first fetch", { overview: OVERVIEW_EMPTY, entries: false, fetch: NEVER_FETCHED }),
	not_set_up: scenario("the fetch is not set up", { overview: OVERVIEW_EMPTY, entries: false, setup: SETUP_MISSING, fetch: NEVER_FETCHED }),
	error: scenario("the overview cannot be loaded", { fail: { overview: { type: "ValidationError", message: "The database is busy.", refusal: null } } }),
	forbidden: scenario("a user without access", {
		fail: { overview: NOT_PERMITTED, entries: NOT_PERMITTED, setup_status: NOT_PERMITTED, fetch_status: NOT_PERMITTED },
	}),
	loading: scenario("no answer yet", { hang: true }),
	fetch_failed: scenario("the last fetch failed", {
		fetch: fetch_of({ ...FETCH_STATUS, last_run: FAILED_RUN }),
	}),
	fetching: scenario("a fetch is running", { fetch: fetch_of({ ...FETCH_STATUS, running: true }) }),
	mapping: scenario("the mapping form of an unmapped entry", { action: "map" }),
	mapping_refused: scenario("a mapping refused for a user who may not create one", { action: "map_refused", fail: { map: NOT_PERMITTED } }),
	filter: scenario("the customer filter", { action: "filter" }),
	period: scenario("the period picker with the date fields of the browser", { action: "period" }),
	period_desk: scenario("the period picker with the date fields of the desk", { action: "period", date_control: true }),
	long: scenario("a month with more entries than a page of the list", {
		overview: { ...OVERVIEW, totals: { ...OVERVIEW.totals, all: total(148, 287.25) } },
		long: true,
	}),
	shortcuts: scenario("the shortcut help", { action: "shortcuts" }),
	no_connection: scenario("no connection to Kimai yet", { overview: OVERVIEW_EMPTY, entries: false, setup: SETUP_NONE, fetch: fetch_of() }),
	no_connection_ask: scenario("no connection yet, for a user who may not make one", {
		overview: OVERVIEW_EMPTY,
		entries: false,
		setup: setup_of([], false),
		fetch: fetch_of(),
	}),
	companies: scenario("three connections, the last fetch of one failed", { ...THREE }),
	companies_chosen: scenario("three connections, one company and a customer chosen", {
		...THREE,
		route: `customer=CUST-0001&company=${encodeURIComponent(COMPANY)}`,
	}),
	companies_filter: scenario("the choice of the company", { ...THREE, action: "company" }),
	companies_fetch: scenario("the state of every connection", { ...THREE, action: "details" }),
	companies_refused: scenario("a company the user may not see", {
		...THREE,
		route: "company=Fremd+AG",
		fail: { overview: COMPANY_REFUSED, entries: COMPANY_REFUSED },
	}),
};
