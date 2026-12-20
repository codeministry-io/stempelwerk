// What the dashboard shows, decided from the store's state (store.js) without the desk or Vue, so that
// stempelwerk/tests/page_harness tests it as it is: the periods it asks for, which of its faces it shows, the four
// tiles with their links, the status of the import, the first steps and the one notice for what could not be loaded.
// The components only bind it. Every number is the server's, written as the import overview writes it; the route of
// a link is written by the import overview's own route.js, so a tile opens exactly the entries its number counts.

import { FETCH_LOG_ROUTE, fetch_line } from "../import/fetch_status.js";
import { count_text, entries_text, hours_text } from "../import/format.js";
import { default_period, serialise, shift_period, site_today } from "../import/route.js";
import { SETTINGS_ROUTE, problem_text } from "../import/states.js";

// The import overview in the desk, where every tile leads.
export const IMPORT_ROUTE = "/desk/stempelwerk-import";
// The three overviews the figures come from, each for a period of its own.
export const FIGURES = ["month", "previous", "year"];
// How many days before today the twelve months begin: 365 days with today, within the 366 the contract takes.
const DAYS_BEFORE = 364;

// --- the periods ---------------------------------------------------------------------------------------------------

// Today on the site, "YYYY-MM-DD"; outside a desk that tells it, the day of the browser's clock.
export function today_of(frappe, now = new Date()) {
	const day = String(now.getDate()).padStart(2, "0");
	return site_today(frappe) || `${default_period(frappe, now).month}-${day}`;
}

// The running month, the month before and the twelve months up to today, as route.js writes a period.
export function dashboard_periods(today) {
	const month = { month: today.slice(0, 7) };
	const day = { first: today, last: today };
	return { month, previous: shift_period(month, -1), year: { first: shift_period(day, -DAYS_BEFORE).first, last: today } };
}

// The name of a month in the user's language, without its year: a tile speaks of the running month.
export function month_name(period, locale) {
	const options = { month: "long", timeZone: "UTC" };
	const date = new Date(`${period.month}-01T00:00:00Z`);
	try {
		return new Intl.DateTimeFormat(locale, options).format(date);
	} catch {
		return new Intl.DateTimeFormat("en", options).format(date);
	}
}

// --- the links -----------------------------------------------------------------------------------------------------

// The import overview at a period and a state, each left out where it is not given.
export function import_href({ period = null, state = "all" } = {}) {
	const query = serialise({ period, customer: null, state });
	return query ? `${IMPORT_ROUTE}?${query}` : IMPORT_ROUTE;
}

// --- the faces of the page -----------------------------------------------------------------------------------------

// Loading until the state of the fetch and of the settings have answered; the first steps while no fetch has ever
// run; the figures from the first run on, one that failed included, which the status then says above them. A state of the fetch that cannot be
// read is no site without a fetch: the figures stay.
export function dashboard_view(state) {
	if (!state.known) return "loading";
	return state.fetch === null ? "first_steps" : "figures";
}

// --- the tiles -----------------------------------------------------------------------------------------------------

// Whether the export mark is on: as the state of the fetch says, else as the overview says, else as if it were on.
function marks(state) {
	if (state.fetch_mark !== null) return state.fetch_mark;
	const year = state.figures.year.value;
	return !year || Boolean(year.export_mark);
}

function hours_tile({ value, error }, previous, numbers) {
	const before = previous.error ? __("Not available") : previous.value && hours_text(previous.value.totals.all.hours, numbers);
	const text = value ? hours_text(value.totals.all.hours, numbers) : "";
	const cut = text.lastIndexOf(" ");
	return {
		value: text.slice(0, cut),
		unit: text.slice(cut + 1),
		said: text,
		sub: before && !error ? __("Previous month: {0}", [before]) : "",
	};
}

function entries_tile({ value }, numbers) {
	const customers = value.customers.length;
	return {
		value: count_text(value.totals.all.entries, numbers),
		said: entries_text(value.totals.all.entries, numbers),
		sub: customers === 1 ? __("1 customer") : __("{0} customers", [count_text(customers, numbers)]),
	};
}

// Nothing unmapped is good news, but only where something was imported.
function unmapped_tile({ value }, numbers) {
	const { all, unmapped } = value.totals;
	const mapped = !unmapped.entries && all.entries > 0;
	return {
		value: count_text(unmapped.entries, numbers),
		said: entries_text(unmapped.entries, numbers),
		sub: mapped ? __("Everything is mapped") : __("{0} · last 12 months", [hours_text(unmapped.hours, numbers)]),
		tone: unmapped.entries ? "orange" : mapped ? "green" : "",
	};
}

function pending_tile({ value }, numbers) {
	const { entries } = value.totals.mark_pending;
	return {
		value: count_text(entries, numbers),
		said: entries_text(entries, numbers),
		sub: entries ? __("Retried with the next fetch") : __("Last 12 months"),
	};
}

function stale_tile({ value }, numbers) {
	const { entries } = value.totals.stale;
	return {
		value: count_text(entries, numbers),
		said: entries_text(entries, numbers),
		sub: __("Submitted Timesheets that no longer match Kimai"),
	};
}

// A tile in the state of its figure: waiting, failed or with its number. A failed one says that its number is not
// available, never a zero; why stands once in the notice (load_notice). Its link holds in every state.
function tile(key, label, href, figure, content) {
	const blank = { key, label, href, value: "", unit: "", sub: "", tone: "", name: label };
	if (!figure.value && !figure.error) return { ...blank, status: "loading" };
	const failed = { value: __("Not available"), said: __("Not available"), status: "failed" };
	const shown = { ...blank, ...(figure.value ? { status: "ready", ...content() } : failed) };
	const { said, ...rest } = shown;
	const below = rest.sub ? `${rest.sub}. ` : "";
	return { ...rest, name: `${label}: ${said}. ${below}${__("Opens the import overview.")}` };
}

// The four tiles. The last is the pending marks, and the outdated entries where the export mark is switched off.
export function tiles(state, { numbers, locale }) {
	const { month, previous, year } = state.figures;
	const periods = state.periods || {};
	const name = periods.month ? month_name(periods.month, locale) : "";
	const of_year = (filter) => import_href({ period: periods.year, state: filter });
	const of_month = import_href({ period: periods.month });
	return [
		tile("hours", __("Hours in {0}", [name]), of_month, month, () => hours_tile(month, previous, numbers)),
		tile("entries", __("Entries in {0}", [name]), of_month, month, () => entries_tile(month, numbers)),
		tile("unmapped", __("Unmapped"), of_year("unmapped"), year, () => unmapped_tile(year, numbers)),
		marks(state)
			? tile("mark_pending", __("Mark pending"), of_year("mark_pending"), year, () => pending_tile(year, numbers))
			: tile("stale", __("Outdated"), of_year("stale"), year, () => stale_tile(year, numbers)),
	];
}

// --- the notice ----------------------------------------------------------------------------------------------------

// What could not be loaded, said once above everything, each reason once; null while everything answers.
export function load_notice(state) {
	const figures = FIGURES.map((name) => state.figures[name].error).filter(Boolean).map((error) => error.message);
	const states = [state.setup_error && state.setup_error.message, state.fetch_read_error].filter(Boolean);
	if (!figures.length && !states.length) return null;
	return {
		heading: figures.length ? __("Some figures could not be loaded.") : __("The state of the import could not be loaded."),
		text: [...new Set([...figures, ...states])].join(" "),
	};
}

// --- the status of the import --------------------------------------------------------------------------------------

// The last run as the user may see it. The server leaves the sentence of a failure out for a user who may not read
// the log of the fetches (FetchStatus.without_log); the page shows none to that user whatever an answer carries.
export function seen_run(fetch, can_read_fetch_log) {
	return fetch && fetch.error && !can_read_fetch_log ? { ...fetch, error: { ...fetch.error, message: null } } : fetch;
}

// The way to the settings for whoever may open them; everybody else is told whom to ask.
function settings_way(setup) {
	return setup.can_open_settings
		? { href: SETTINGS_ROUTE, label: __("Open the Stempelwerk Settings"), hint: "" }
		: { href: null, label: "", hint: __("Ask an administrator to complete the Stempelwerk Settings.") };
}

// The block with the last fetch, in the sentences of the import overview (fetch_status.js): a headline with its
// colour, the lines below it, the way to the log and whether "Fetch now" is offered. An import that is switched off
// or incomplete is said first, the last fetch below it, and the settings take the place of a fetch that could not
// run. A state that could not be read is not known here; why stands in the notice.
export function status_block(state, relative) {
	const { setup } = state;
	const line = fetch_line(
		{
			fetch: state.fetch_read_error ? undefined : seen_run(state.fetch, state.can_read_fetch_log),
			fetching: state.fetching,
			fetch_error: state.fetch_error,
			fetch_read_error: null,
			export_mark: marks(state),
			can_read_fetch_log: false,
		},
		relative
	);
	const ready = !setup || setup.ready;
	const block = {
		indicator: line.indicator,
		headline: line.headline,
		lines: line.counts.length ? [line.counts.join(" · ")] : [],
		log: state.can_read_fetch_log ? FETCH_LOG_ROUTE : null,
		settings: null,
		can_fetch: state.can_create && ready,
		busy: line.busy,
	};
	if (ready || line.busy) return block;
	const off = setup.problems.includes("disabled");
	const missing = setup.problems.filter((code) => code !== "disabled").map(problem_text);
	return {
		...block,
		indicator: "gray",
		headline: off ? problem_text("disabled") : __("The import is not set up completely."),
		lines: [missing.join(" "), line.text].filter(Boolean),
		settings: settings_way(setup),
	};
}

// --- the first steps -----------------------------------------------------------------------------------------------

function connect_step({ setup }, ready) {
	const step = { key: "connect", number: 1, title: __("Set up the connection to Kimai"), text: "", problems: [], settings: null };
	if (ready) return { ...step, state: "done" };
	if (!setup) return { ...step, state: "current", text: __("Not available") };
	return { ...step, state: "current", problems: setup.problems.map(problem_text), settings: settings_way(setup) };
}

function fetch_step(state, ready) {
	const step = { key: "fetch", number: 2, title: __("Start the first fetch"), state: ready ? "current" : "waiting", error: state.fetch_error || "" };
	if (!state.can_create) {
		return { ...step, text: __("You may not create Timesheets, so you cannot fetch time entries from Kimai."), fetch: null };
	}
	return {
		...step,
		text: state.fetching ? __("Fetching from Kimai…") : __("Gets the finished time entries from the start date on and stores them as Timesheets."),
		fetch: { enabled: ready && !state.fetching, busy: state.fetching },
	};
}

// The way in while no fetch has ever run: the connection with what it lacks, the first fetch, the mapping.
export function first_steps(state) {
	const ready = Boolean(state.setup && state.setup.ready);
	return [
		connect_step(state, ready),
		fetch_step(state, ready),
		{
			key: "map",
			number: 3,
			state: "waiting",
			title: __("Map the entries"),
			text: __("Tie the customers, projects, activities and people of Kimai to their counterparts in ERPNext once."),
			href: import_href({ state: "unmapped" }),
		},
	];
}
