// The state of the dashboard and what changes it, after the pattern of the import overview's store: everything from
// outside is handed in (Vue's `reactive`, the API modules, the day of the site, the rights of the user, the clocks),
// so the store imports neither Vue nor the desk and stempelwerk/tests/page_harness tests it as it is. What is shown
// from it is decided in dashboard.js.

import { follow_fetches } from "../import/connection_fetches.js";
import { chooses_company, fetch_state } from "../import/connections.js";
import { results_announcement } from "../import/fetch_status.js";
import { parse_query, period_text, serialise, set_company } from "../import/route.js";
import { FIGURES, dashboard_periods, has_fetched, load_notice, seen_run } from "./dashboard.js";

export { FETCH_POLL_EVERY, FETCH_POLL_FAILURES } from "../import/connection_fetches.js";

// The keys the bundle provides the store and the desk's page object under.
export const STORE_KEY = "stempelwerk.dashboard.store";
export const PAGE_KEY = "stempelwerk.dashboard.page";

// The DocTypes whose rights decide what the page offers.
const FETCH_LOG_DOCTYPE = "Kimai Fetch Log";
const MAPPING_DOCTYPE = "Kimai Mapping";
const TIMESHEET_DOCTYPE = "Timesheet";

// How long a sentence stays in the live region, in milliseconds.
export const ANNOUNCED_FOR = 10000;

// The API modules of the dashboard: one for the states and the fetch, and one for each overview. api.js counts its
// requests per method and takes the older of two reads for overtaken, so three overviews through one module would
// drop two of their answers.
export function create_apis(make) {
	return { state: make(), ...Object.fromEntries(FIGURES.map((name) => [name, make()])) };
}

function blank_figures() {
	return Object.fromEntries(FIGURES.map((name) => [name, { value: null, error: null }]));
}

export function create_store({
	reactive,
	apis,
	today,
	// Writes the query string of the address, "push" or "replace".
	write_route = () => {},
	// Whether the user may read or create a DocType, as the desk knows it; without the desk nobody may.
	can_read = () => false,
	can_create = () => false,
	later = setTimeout,
	every = setInterval,
	stop_every = clearInterval,
}) {
	const state = reactive({
		// What the address holds: the chosen company, null for all the user may see.
		route: { company: null },
		// Whether the state of the fetch and of the settings have answered, whatever they said.
		known: false,
		// Everything is being read, the first time or again.
		refreshing: false,
		// The setup_status answer, or the failure ({ message, type }) that kept it from being read.
		setup: null,
		setup_error: null,
		// The connections and their fetches (connections.js).
		...fetch_state(),
		can_read_fetch_log: can_read(FETCH_LOG_DOCTYPE) === true,
		can_read_mapping: can_read(MAPPING_DOCTYPE) === true,
		can_create: can_create(TIMESHEET_DOCTYPE) === true,
		// The three periods of the figures, and per figure the overview or the failure that kept it from being read.
		periods: null,
		figures: blank_figures(),
		announcement: "",
	});

	// Counts the readings of everything, so one a newer one has overtaken ends nothing.
	let readings = 0;
	// The company the figures shown belong to.
	let company_of_figures = null;
	// Counts what was said, so the timer of an earlier sentence clears nothing a later one put there.
	let said = 0;

	function announce(text) {
		const mine = (said += 1);
		state.announcement = text;
		later(() => {
			if (said === mine) state.announcement = "";
		}, ANNOUNCED_FOR);
	}

	// Says what could not be loaded, if anything; answers whether there was something to say.
	function announce_notice() {
		const notice = load_notice(state);
		if (notice) announce(`${notice.heading} ${notice.text}`);
		return Boolean(notice);
	}

	async function load_setup() {
		const answer = await apis.state.setup_status();
		if (answer.stale) return;
		state.setup = answer.ok ? answer.value : null;
		state.setup_error = answer.ok ? null : answer.error;
		// What a connection lacks decides on the place of its row.
		fetches.settle();
	}

	// Reads the three overviews side by side. A number that cannot be read again is taken back, so nothing old stands
	// there as if it were new; on another day, or for another company, the numbers of before go at once.
	async function load_figures() {
		const periods = dashboard_periods(today());
		const { company } = state.route;
		if (!state.periods || period_text(state.periods.year) !== period_text(periods.year) || company !== company_of_figures) {
			company_of_figures = company;
			state.periods = periods;
			state.figures = blank_figures();
		}
		await Promise.all(
			FIGURES.map(async (name) => {
				const answer = await apis[name].overview({ period: periods[name], company });
				if (answer.stale) return;
				state.figures[name] = answer.ok ? { value: answer.value, error: null } : { value: null, error: answer.error };
			})
		);
	}

	// Reads everything: both states first, then the figures, and no figure while no fetch has ever run. Answers
	// whether this reading was the last one.
	async function refresh() {
		const mine = (readings += 1);
		state.refreshing = true;
		await Promise.all([load_setup(), fetches.read()]);
		if (readings !== mine) return false;
		state.known = true;
		if (has_fetched(state)) await load_figures();
		if (readings !== mine) return false;
		state.refreshing = false;
		return true;
	}

	// The fetches that ended (fetch_status items): the figures follow them, the numbers shown staying until the new ones
	// are there.
	async function take_result(items) {
		if (has_fetched(state)) await load_figures();
		const seen = items.map((item) => ({ ...item, last_run: seen_run(item.last_run, state.can_read_fetch_log) }));
		if (!announce_notice()) announce(results_announcement(seen, chooses_company(state)));
	}

	const fetches = follow_fetches({ state, api: apis.state, every, stop_every, announce, on_result: take_result, on_lost: announce_notice });

	// Takes the company of an address; answers whether it is another one.
	function take_query(search) {
		const { company } = parse_query(search);
		if (company === state.route.company) return false;
		state.route = { company };
		fetches.settle();
		return true;
	}

	function show_company() {
		return has_fetched(state) ? load_figures() : Promise.resolve();
	}

	async function read_quietly() {
		if (await refresh()) announce_notice();
	}

	return {
		state,
		announce,
		// The page is made, or shown again: everything is read, and only a failure is announced.
		start(search) {
			take_query(search);
			return read_quietly();
		},
		resume(search) {
			take_query(search);
			return read_quietly();
		},
		// The address changed without the page changing it (back, forward): it is the truth.
		apply_query: (search) => (take_query(search) ? show_company() : Promise.resolve()),

		// Shows one company, or all of them (null): the address says so, and the figures are read for it.
		set_company(name) {
			const { company } = set_company(state.route, name);
			if (company === state.route.company) return Promise.resolve();
			state.route = { company };
			fetches.settle();
			write_route(serialise({ period: null, customer: null, state: "all", company }), "replace");
			return show_company();
		},
		// A person asks for it, with "Try again" or "Reload": the end is announced either way.
		async reload() {
			if ((await refresh()) && !announce_notice()) announce(__("The dashboard was updated."));
		},

		// Asks for a fetch from Kimai: of what is chosen, or of the company of a row that failed. Its result follows as
		// the realtime event (connection_fetches.js).
		fetch_now: (company) => (state.can_create ? fetches.fetch_now(company) : Promise.resolve(false)),

		// The realtime event of a fetch that ended: the state of its connection.
		on_fetch: fetches.take_event,

		// The page goes: nothing of the store keeps running.
		stop: fetches.stop,
	};
}
