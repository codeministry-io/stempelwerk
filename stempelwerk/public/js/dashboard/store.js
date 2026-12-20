// The state of the dashboard and what changes it, after the pattern of the import overview's store: everything from
// outside is handed in (Vue's `reactive`, the API modules, the day of the site, the rights of the user, the clocks),
// so the store imports neither Vue nor the desk and stempelwerk/tests/page_harness tests it as it is. What is shown
// from it is decided in dashboard.js.

import { fetch_announcement } from "../import/fetch_status.js";
import { period_text } from "../import/route.js";
import { FIGURES, dashboard_periods, load_notice, seen_run } from "./dashboard.js";

// The keys the bundle provides the store and the desk's page object under.
export const STORE_KEY = "stempelwerk.dashboard.store";
export const PAGE_KEY = "stempelwerk.dashboard.page";

// The DocTypes whose rights decide what the page offers.
const FETCH_LOG_DOCTYPE = "Kimai Fetch Log";
const MAPPING_DOCTYPE = "Kimai Mapping";
const TIMESHEET_DOCTYPE = "Timesheet";

// The pace of the import overview (its store.js): the state of a fetch under way is read again every
// FETCH_POLL_EVERY milliseconds, since its realtime event may never arrive, until FETCH_POLL_FAILURES reads failed in
// a row; and a sentence stays ANNOUNCED_FOR milliseconds in the live region.
export const FETCH_POLL_EVERY = 5000;
export const FETCH_POLL_FAILURES = 12;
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
	// Whether the user may read or create a DocType, as the desk knows it; without the desk nobody may.
	can_read = () => false,
	can_create = () => false,
	later = setTimeout,
	every = setInterval,
	stop_every = clearInterval,
}) {
	const state = reactive({
		// Whether the state of the fetch and of the settings have answered, whatever they said.
		known: false,
		// Everything is being read, the first time or again.
		refreshing: false,
		// The setup_status answer, or the failure ({ message, type }) that kept it from being read.
		setup: null,
		setup_error: null,
		// The last run of the fetch log: undefined before it was read, null before the first run.
		fetch: undefined,
		// Why the last fetch asked for here did not start, and why the state of the fetch could not be read.
		fetch_error: null,
		fetch_read_error: null,
		// A fetch is under way: asked for here, or running or queued as the server says.
		fetching: false,
		// Whether the export mark is switched on; null before the state of the fetch was read.
		fetch_mark: null,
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
	// The interval that reads the state of a fetch under way again, whether one of its reads is on its way, and how
	// many of them failed in a row.
	let poll = null;
	let polling = false;
	let poll_failures = 0;
	// Counts the fetches asked for here. An answer about the state of the fetch that was asked for before the latest of
	// them knows nothing of it and is let go.
	let fetches = 0;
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
	}

	// What an answer says about the last run and the export mark. A key it lacks leaves what is known.
	function take_facts(status) {
		if ("last_run" in status) state.fetch = status.last_run || null;
		if ("export_mark" in status) state.fetch_mark = Boolean(status.export_mark);
	}

	// Takes the fetch_status answer, which the realtime event carries as well. A key it lacks leaves what is known.
	function take_fetch(status) {
		take_facts(status);
		state.fetching = Boolean(status.running || status.queued);
		state.fetch_error = null;
		state.fetch_read_error = null;
		follow_fetch();
	}

	async function load_fetch() {
		const before = fetches;
		const known = state.fetch;
		const answer = await apis.state.fetch_status();
		if (answer.stale) return;
		// Asked for before the latest click: it says nothing about that fetch, but still names the last run, unless an
		// event has named one since.
		if (fetches !== before) {
			if (answer.ok && state.fetch === known) take_facts(answer.value);
			return;
		}
		if (answer.ok) take_fetch(answer.value);
		else state.fetch_read_error = answer.error.message;
	}

	// Reads the three overviews side by side. A number that cannot be read again is taken back, so nothing old stands
	// there as if it were new; on another day the numbers of the old periods go at once.
	async function load_figures() {
		const periods = dashboard_periods(today());
		if (!state.periods || period_text(state.periods.year) !== period_text(periods.year)) {
			state.periods = periods;
			state.figures = blank_figures();
		}
		await Promise.all(
			FIGURES.map(async (name) => {
				const answer = await apis[name].overview({ period: periods[name] });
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
		await Promise.all([load_setup(), load_fetch()]);
		if (readings !== mine) return false;
		state.known = true;
		if (state.fetch !== null) await load_figures();
		if (readings !== mine) return false;
		state.refreshing = false;
		return true;
	}

	// Keeps the interval in step with `fetching`: one while a fetch is under way, none otherwise.
	function follow_fetch() {
		if (state.fetching && poll === null) {
			poll_failures = 0;
			poll = every(check_fetch, FETCH_POLL_EVERY);
		} else if (!state.fetching && poll !== null) {
			stop_every(poll);
			poll = null;
		}
	}

	// The result of a fetch, from the realtime event or from reading its state again: the figures follow it, the
	// numbers shown staying until the new ones are there.
	async function take_result(payload) {
		const status = payload || {};
		take_fetch(status);
		if (state.fetch) await load_figures();
		if (!announce_notice()) announce(fetch_announcement({ ...status, last_run: seen_run(status.last_run, state.can_read_fetch_log) }));
	}

	// One tick of the interval. A fetch that still runs or waits is left alone; one that is over is taken as its event
	// would be. An answer the event has overtaken changes nothing.
	async function check_fetch() {
		if (polling || !state.fetching) return;
		polling = true;
		const before = fetches;
		const answer = await apis.state.fetch_status();
		polling = false;
		if (!state.fetching || answer.stale || fetches !== before) return;
		if (!answer.ok) {
			poll_failures += 1;
			if (poll_failures < FETCH_POLL_FAILURES) return;
			state.fetching = false;
			state.fetch_read_error = answer.error.message;
			follow_fetch();
			announce_notice();
			return;
		}
		poll_failures = 0;
		if (!answer.value.running && !answer.value.queued) await take_result(answer.value);
	}

	async function read_quietly() {
		if (await refresh()) announce_notice();
	}

	return {
		state,
		announce,
		// The page is made, or shown again: everything is read, and only a failure is announced.
		start: read_quietly,
		resume: read_quietly,
		// A person asks for it, with "Try again" or "Reload": the end is announced either way.
		async reload() {
			if ((await refresh()) && !announce_notice()) announce(__("The dashboard was updated."));
		},

		// Asks for a fetch from Kimai. Its result follows as the realtime event (on_fetch); until then the fetch counts
		// as running, and its state is read again at a fixed pace in case the event never comes.
		async fetch_now() {
			if (state.fetching || !state.can_create) return false;
			const mine = (fetches += 1);
			state.fetching = true;
			state.fetch_error = null;
			announce(__("Fetching from Kimai…"));
			const answer = await apis.state.fetch_now();
			if (answer.ok) {
				// The result of an earlier fetch may have arrived meanwhile; this one is still to come.
				if (fetches === mine) state.fetching = true;
				follow_fetch();
				return true;
			}
			state.fetching = false;
			state.fetch_error = answer.error.message;
			announce(answer.error.message);
			return false;
		},

		// The realtime event of a finished fetch, which carries the fetch_status answer of the run.
		on_fetch: take_result,

		// The page goes: nothing of the store keeps running.
		stop() {
			fetches += 1;
			state.fetching = false;
			follow_fetch();
		},
	};
}
