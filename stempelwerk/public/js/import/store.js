// The state of the import overview and what changes it. Everything the store needs from outside is handed in:
// Vue's `reactive`, the API module, the running month, the clock, a function that writes the route to the URL and
// one that says whether the user may read a DocType.
// So the store imports neither Vue nor the desk, and stempelwerk/tests/page_harness tests it as it is;
// import.bundle.js passes the real ones.
//
// Components get the store with `inject(STORE_KEY)` (the bundle provides it on the app) and read `store.state`;
// they change it only through the store's functions, which keep the URL and the server's answers in step.

import { fetch_announcement } from "./fetch_status.js";
import { patch_entries, saved_text } from "./mapping_form.js";
import {
	change_period,
	history_mode,
	parse_query,
	period_text,
	reset_filters,
	serialise,
	set_customer,
	set_state,
	shift_period,
	toggle_state,
} from "./route.js";

export const STORE_KEY = "stempelwerk.import.store";

// The DocType behind the log of the fetches, where the menu of the page and "Details" of the fetch status lead.
export const FETCH_LOG_DOCTYPE = "Kimai Fetch Log";

// The DocType of the mappings, where the menu of the page leads.
export const MAPPING_DOCTYPE = "Kimai Mapping";

// The status of the overview: loading before the first one, ready with entries, empty when the period holds none,
// error when the first overview failed. A failure after data was shown keeps the data and the status and sets
// `error`. Which state the page shows from all of it is decided in states.js.
export const STATUSES = ["loading", "ready", "empty", "error"];

// The status an overview gives. Empty means the period holds no entry at all: `customers` and `without_customer`
// follow the period alone, so a customer or a state that matches nothing leaves the page ready and the list says
// that its filter is empty.
export function page_status(overview) {
	const answer = overview || {};
	const all = (answer.totals && answer.totals.all && answer.totals.all.entries) || 0;
	const without = (answer.without_customer && answer.without_customer.entries) || 0;
	return all || without || (answer.customers || []).length ? "ready" : "empty";
}

// The days of the pages shown, each once: a day cut by the end of a page comes with both pages and with the same
// total, that of all its matching entries.
export function merge_days(before, added) {
	const days = new Map(before.map((day) => [day.date, day]));
	for (const day of added) days.set(day.date, day);
	return [...days.values()];
}

// The parts of the route each read depends on. A read notes them before it asks and drops its answer when the route
// has moved on meanwhile: api.js tells staleness per method only, and the list is asked page by page.
const OVERVIEW_PARTS = ["period", "customer"];
const LIST_PARTS = [...OVERVIEW_PARTS, "state"];

function route_key(route, parts) {
	return parts.map((part) => (part === "period" ? period_text(route.period) : route[part])).join("|");
}

// The result of a fetch comes as a realtime event, which may never arrive: the socket is down, or the browser let
// the tab sleep through it. So while a fetch is under way its state is read again every FETCH_POLL_EVERY
// milliseconds, one request at a time, until the server says that none runs or waits. A read that fails is tried
// again with the next tick; after FETCH_POLL_FAILURES failures in a row the reading ends and the failure is shown,
// as a state that could not be read (`fetch_read_error`).
export const FETCH_POLL_EVERY = 5000;
export const FETCH_POLL_FAILURES = 12;

// How long a sentence stays in the live region, in milliseconds. A screen reader reads it when it changes; left
// standing it would be found there long after it stopped being true. It also leaves at once when what it spoke of
// is over: the route changes, or a new fetch is asked for.
export const ANNOUNCED_FOR = 10000;

// How long a row a fetch brought counts as new, in milliseconds.
export const FRESH_FOR = 600;

// The keys of the entries that are in the list after a reload and were not before.
export function fresh_keys(before, after) {
	if (!before || !after) return [];
	const known = new Set(before.entries.map((entry) => entry.timesheet));
	return after.entries.map((entry) => entry.timesheet).filter((key) => !known.has(key));
}

export function create_store({
	reactive,
	api,
	default_period,
	write_route = () => {},
	// Whether the user may read a DocType, as the desk knows it; without the desk nobody may.
	can_read = () => false,
	now = () => new Date(),
	later = setTimeout,
	every = setInterval,
	stop_every = clearInterval,
}) {
	const state = reactive({
		route: parse_query(""),
		status: "loading",
		// The server's sentence of a failed overview, its kind (exc_type, "PermissionError" for no access) and the
		// stable code of its refusal, if it has one.
		error: null,
		error_type: null,
		error_refusal: null,
		loading: false,
		overview: null,
		// When the overview shown arrived, for "as of 08:12" above data a later read could not replace.
		loaded_at: null,
		// The entries of the pages shown: { page, total, remaining, more, entries, days }, null while the first page
		// of a route is on its way.
		list: null,
		list_loading: false,
		list_error: null,
		loading_more: false,
		// The setup_status answer, or the failure ({ message, type }) that kept it from being read.
		setup: null,
		setup_error: null,
		// The last run of the fetch log: undefined before it was read, null before the first run.
		fetch: undefined,
		// Why the last fetch asked for here did not start, as the server said it.
		fetch_error: null,
		// Why the state of the fetch could not be read. Kept apart from `fetch_error`: trying this one again reads
		// the state again (read_fetch) and must not start a fetch, which changes Kimai.
		fetch_read_error: null,
		// A fetch is under way: asked for here, or running or queued as the server says.
		fetching: false,
		// Whether the export mark is switched on, as the state of the fetch says it; null before it was read.
		fetch_mark: null,
		// Whether the user may read the log of the fetches: only then the page offers a way to it.
		can_read_fetch_log: can_read(FETCH_LOG_DOCTYPE) === true,
		// Whether the user may read the mappings, in the same way.
		can_read_mappings: can_read(MAPPING_DOCTYPE) === true,
		// The keys of the rows the last fetch brought, for FRESH_FOR milliseconds.
		fresh: [],
		// The open mapping form: { timesheet, kind }.
		form: null,
		// The failure of the last mapping ({ message, type, refusal }), shown in the form, which stays open.
		form_error: null,
		saving: false,
		// The entry the list should move the focus to ({ key }, a new object for every request).
		focus_request: null,
		// The entry that held the focus last: the one stop of the Tab key in the list, and where the focus goes back
		// when the page is shown again.
		active_entry: null,
		announcement: "",
	});

	// Counts the results of a fetch that brought new rows.
	let results = 0;
	// The interval that reads the state of a fetch under way again, a read of it that is on its way, and how many
	// of them failed in a row.
	let poll = null;
	let polling = false;
	let poll_failures = 0;
	// Counts the fetches asked for here. An answer about the state of the fetch that was asked for before the latest of
	// them knows nothing of it and is let go.
	let fetches = 0;
	// The reading of a fetch under way gave up (check_fetch): how that fetch ended is not known yet, and its result,
	// the new totals and entries, is still to be taken. Any state of the fetch that is taken ends it (take_fetch).
	let lost_fetch = false;

	// Counts the reads of the list, so an overtaken one knows whether a newer one is under way.
	let list_reads = 0;

	// Counts what was said, so the timer of an earlier sentence clears nothing a later one put there.
	let said = 0;

	function announce(text) {
		const mine = (said += 1);
		state.announcement = text;
		if (!text) return;
		later(() => {
			if (said === mine) state.announcement = "";
		}, ANNOUNCED_FOR);
	}

	function filters() {
		return { period: state.route.period, customer: state.route.customer };
	}

	async function load_overview() {
		state.loading = true;
		const asked = route_key(state.route, OVERVIEW_PARTS);
		const answer = await api.overview(filters());
		if (answer.stale || route_key(state.route, OVERVIEW_PARTS) !== asked) return;
		state.loading = false;
		if (!answer.ok) {
			state.error = answer.error.message;
			state.error_type = answer.error.type;
			state.error_refusal = answer.error.refusal;
			if (!state.overview) state.status = "error";
			return;
		}
		state.overview = answer.value;
		state.loaded_at = now();
		state.error = null;
		state.error_type = null;
		state.error_refusal = null;
		state.status = page_status(answer.value);
	}

	function as_list(answer, before) {
		return {
			page: answer.page,
			total: answer.total,
			remaining: answer.remaining,
			more: answer.more,
			entries: before ? [...before.entries, ...answer.entries] : answer.entries,
			days: before ? merge_days(before.days, answer.days) : answer.days,
		};
	}

	// Replaces the list. A next page still on its way belonged to the list before and is dropped when it arrives.
	function show_list(list) {
		state.list = list;
		state.loading_more = false;
	}

	// Loads the list anew, as many pages as `pages` says, so a reload after a fetch keeps what was scrolled to. The
	// rows shown stay until all of them are there; a page that fails leaves them and says why.
	//
	// A read that a newer request has overtaken, or whose route the page has left, shows nothing. The list stays
	// loading for the newer read of the list when there is one; without one, this read was the last and its end is
	// the end of the loading, or the list would count as loading for good.
	async function load_list(pages = 1) {
		const mine = (list_reads += 1);
		state.list_loading = true;
		const asked = route_key(state.route, LIST_PARTS);
		let list = null;
		for (let page = 1; page <= pages; page += 1) {
			const answer = await api.entries({ ...filters(), state: state.route.state, page });
			if (answer.stale || route_key(state.route, LIST_PARTS) !== asked) {
				if (list_reads === mine) state.list_loading = false;
				return;
			}
			if (!answer.ok) {
				state.list_loading = false;
				state.list_error = answer.error.message;
				return;
			}
			list = as_list(answer.value, list);
			if (!list.more) break;
		}
		state.list_loading = false;
		state.list_error = null;
		show_list(list);
	}

	async function load_setup() {
		const answer = await api.setup_status();
		if (answer.stale) return;
		if (answer.ok) {
			state.setup = answer.value;
			state.setup_error = null;
			return;
		}
		state.setup = null;
		state.setup_error = { message: answer.error.message, type: answer.error.type };
	}

	// What an answer says about the last run and the export mark. A key it lacks leaves what is known.
	function take_facts(status) {
		if ("last_run" in status) state.fetch = status.last_run || null;
		if ("export_mark" in status) state.fetch_mark = Boolean(status.export_mark);
	}

	// Takes the fetch_status answer, which the realtime event carries as well: the last run, whether a fetch runs
	// or waits, and whether the export mark is on. A key the answer lacks leaves what the page knows.
	function take_fetch(status) {
		take_facts(status);
		state.fetching = Boolean(status.running || status.queued);
		state.fetch_error = null;
		state.fetch_read_error = null;
		lost_fetch = false;
		follow_fetch();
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

	// The result of a fetch, from the realtime event or from reading the state again: the totals and every page
	// shown are read again with the same filters, without a reload of the page. The rows stay in place until the
	// new ones are there, so focus and scroll hold; rows the run brought count as new for FRESH_FOR milliseconds.
	async function take_result(payload) {
		take_fetch(payload || {});
		const before = state.list;
		await Promise.all([load_overview(), load_list(before ? before.page : 1)]);
		const fresh = state.list === before ? [] : fresh_keys(before, state.list);
		if (fresh.length) {
			// A later result takes over; the timer of an earlier one then clears nothing.
			const mine = (results += 1);
			state.fresh = fresh;
			later(() => {
				if (results === mine) state.fresh = [];
			}, FRESH_FOR);
		}
		announce(fetch_announcement(payload));
	}

	// One tick of the interval. A fetch that still runs or waits is left alone; one that is over is taken as its
	// event would be. An answer the event has overtaken changes nothing.
	async function check_fetch() {
		if (polling || !state.fetching) return;
		polling = true;
		const before = fetches;
		const answer = await api.fetch_status();
		polling = false;
		if (!state.fetching || answer.stale || fetches !== before) return;
		if (!answer.ok) {
			poll_failures += 1;
			if (poll_failures < FETCH_POLL_FAILURES) return;
			state.fetching = false;
			state.fetch_read_error = answer.error.message;
			lost_fetch = true;
			follow_fetch();
			announce(answer.error.message);
			return;
		}
		poll_failures = 0;
		if (answer.value.running || answer.value.queued) return;
		await take_result({ last_run: null, ...answer.value });
	}

	// Reads the state of the fetch. With `result`, the retry of a person, a fetch whose reading gave up and that is
	// over by now is taken as check_fetch would have taken it, so the totals and the list follow the run the line
	// then names. Without it the caller reads those itself, or nothing was followed.
	async function load_fetch({ result = false } = {}) {
		const before = fetches;
		const known = state.fetch;
		const answer = await api.fetch_status();
		if (answer.stale) return;
		// Asked for before the latest click: it says nothing about that fetch, but still names the last run, unless an
		// event has named one since.
		if (fetches !== before) {
			if (answer.ok && state.fetch === known) take_facts({ last_run: null, ...answer.value });
			return;
		}
		if (!answer.ok) {
			state.fetch_read_error = answer.error.message;
			return;
		}
		const status = { last_run: null, ...answer.value };
		// An event that arrived meanwhile has taken the result already (lost_fetch is false again).
		if (result && lost_fetch && !(status.running || status.queued)) await take_result(status);
		else take_fetch(status);
	}

	function request_focus(key) {
		state.focus_request = { key };
	}

	function refresh() {
		return Promise.all([load_overview(), load_list()]);
	}

	// What a change of the route needs from the server: totals and entries for another period or customer, the
	// entries alone for another state, since the totals never follow the state.
	function reload(before, after) {
		// What was said belonged to the route before.
		announce("");
		show_list(null);
		state.form = null;
		state.form_error = null;
		const moved = route_key(before, OVERVIEW_PARTS) !== route_key(after, OVERVIEW_PARTS);
		return moved ? refresh() : load_list();
	}

	// Moves to another route made by the page itself: writes it to the URL and loads what it needs.
	function navigate(next) {
		const before = state.route;
		const mode = history_mode(before, next);
		if (!mode) return Promise.resolve();
		state.route = next;
		write_route(serialise(next), mode);
		return reload(before, next);
	}

	// The route of a query string. The server requires a period, so a URL without one gets the running month, and
	// the URL says so from then on.
	function route_of(search) {
		const route = parse_query(search);
		if (route.period) return route;
		const named = { ...route, period: default_period() };
		write_route(serialise(named), "replace");
		return named;
	}

	return {
		state,
		announce,
		refresh,
		request_focus,
		set_active(key) {
			state.active_entry = key;
		},

		// Reads the URL and loads everything once: the overview, the first page, the setup and the last fetch.
		start(search) {
			state.route = route_of(search);
			return Promise.all([load_setup(), load_fetch(), refresh()]);
		},

		// The page is shown again, from a Timesheet, a link or the history: its URL is the truth, and the entry that
		// held the focus takes it back, which also scrolls it into view. At another address the page loads that one.
		// At the same address what it shows may be old all the same, a Timesheet deleted or submitted elsewhere, a
		// fetch that ran meanwhile: the totals, every page shown and the state of the fetch are read again, the rows
		// staying in place until the new ones are there, as after a fetch.
		resume(search) {
			const key = state.active_entry;
			const before = state.route;
			const moved = this.apply_query(search);
			if (key) request_focus(key);
			if (state.route !== before) return moved;
			return Promise.all([load_overview(), load_list(state.list ? state.list.page : 1), load_fetch()]);
		},

		// The URL changed without the page changing it (back, forward, a link to the page): it is the truth.
		apply_query(search) {
			const before = state.route;
			const next = route_of(search);
			if (!history_mode(before, next)) return Promise.resolve();
			state.route = next;
			return reload(before, next);
		},

		change_period: (period) => navigate(change_period(state.route, period)),
		shift_period: (step) => navigate(change_period(state.route, shift_period(state.route.period, step))),
		set_customer: (name) => navigate(set_customer(state.route, name)),
		set_state: (name) => navigate(set_state(state.route, name)),
		toggle_state: (name) => navigate(toggle_state(state.route, name)),
		reset_filters: () => navigate(reset_filters(state.route)),

		// Adds the next page below the entries shown; answers whether it did. Not while the list is read again: both
		// ask the same method, and api.js would take the read under way for overtaken by this page.
		async load_more() {
			const list = state.list;
			if (!list || !list.more || state.loading_more || state.list_loading) return false;
			state.loading_more = true;
			const answer = await api.entries({ ...filters(), state: state.route.state, page: list.page + 1 });
			// A list replaced meanwhile, by another route or a reload, has let go of this page (show_list).
			if (state.list !== list) return false;
			state.loading_more = false;
			if (answer.stale) return false;
			if (!answer.ok) {
				state.list_error = answer.error.message;
				announce(answer.error.message);
				return false;
			}
			state.list_error = null;
			state.list = as_list(answer.value, list);
			const added = answer.value.entries;
			announce(__("{0} more entries loaded. {1} of {2} shown.", [added.length, state.list.entries.length, state.list.total]));
			if (added.length) request_focus(added[0].timesheet);
			return true;
		},

		// Asks for a fetch from Kimai, the one action of the page. Its result follows as the realtime event
		// (on_fetch); until then the fetch counts as running, whether this call queued it or one ran already, and
		// its state is read again at a fixed pace in case the event never comes (follow_fetch).
		async fetch_now() {
			if (state.fetching) return false;
			const mine = (fetches += 1);
			state.fetching = true;
			// Takes the place of what was said about the fetch before.
			announce(__("Fetching from Kimai…"));
			const answer = await api.fetch_now();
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

		// Reads the state of the fetch again, the retry of a read that failed. It asks Kimai nothing and starts no
		// fetch; a fetch it finds running or waiting is followed like any other, and one that was followed until its
		// reading gave up and has ended since is taken with its result: the totals and the list are read again.
		read_fetch: () => load_fetch({ result: true }),

		// The realtime event of a finished fetch, which carries the fetch_status answer of the run (take_result).
		// `queued` in the event says that another fetch still waits.
		on_fetch: (payload) => take_result(payload),

		// The page goes: nothing of the store keeps running.
		stop() {
			fetches += 1;
			state.fetching = false;
			follow_fetch();
		},

		// Opens the mapping form for an unmapped entry of the list: on the kind given, else on the first kind the
		// entry misses. Answers whether it opened.
		open_mapping(timesheet, kind) {
			const entries = state.list ? state.list.entries : [];
			const entry = entries.find((each) => each.timesheet === timesheet && each.state === "unmapped");
			if (!entry) return false;
			const chosen = kind || entry.missing[0];
			if (!entry.missing.includes(chosen)) return false;
			state.form = { timesheet, kind: chosen };
			state.form_error = null;
			return true;
		},
		close_form() {
			state.form = null;
			state.form_error = null;
		},

		// Saves a mapping ({ kind, kimai_id, target }) for the open form. The answer names every Timesheet of the
		// Kimai value with its state now, and the rows shown switch from it, without a fetch from Kimai. The totals
		// are read again, since only the server adds up. The entries are read again too, for the labels the mapping
		// brings, which the answer does not carry; not so under the filter of the unmapped entries, where the rows
		// stay until the filter or the period changes. An answer cut at MAX_AFFECTED switches nothing and reads the
		// entries again under every filter. A failure stands in the form, which stays open.
		async save_mapping(values) {
			const form = state.form;
			if (!form || state.saving) return false;
			state.saving = true;
			state.form_error = null;
			const asked = route_key(state.route, LIST_PARTS);
			const answer = await api.map(values);
			state.saving = false;
			if (!answer.ok) {
				const { message, type, refusal } = answer.error;
				if (state.form === form) state.form_error = { message, type, refusal };
				return false;
			}
			const result = answer.value || {};
			if (state.form === form) {
				state.form = null;
				request_focus(form.timesheet);
			}
			announce(saved_text(result));
			// The page moved on meanwhile: what it reads for the new place is already the state after the mapping.
			if (route_key(state.route, LIST_PARTS) !== asked) return true;
			const pages = state.list ? state.list.page : 1;
			if (state.list && !result.affected_more) {
				show_list({ ...state.list, entries: patch_entries(state.list.entries, values, result.affected) });
			}
			const reread = result.affected_more || state.route.state !== "unmapped";
			await Promise.all([load_overview(), reread ? load_list(pages) : null]);
			return true;
		},
	};
}
