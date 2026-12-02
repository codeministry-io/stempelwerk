// The state of the billing page and what changes it. Everything the store needs from outside is handed in:
// Vue's `reactive`, the API module, the user's settings, the site's date and a function that writes the route to
// the URL. So the store imports neither Vue nor the desk, and stempelwerk/tests/billing_harness tests it as it is;
// billing.bundle.js passes the real ones.
//
// Components get the store with `inject(STORE_KEY)` (the bundle provides it on the app) and read `store.state`;
// they change it only through the store's functions, which keep the URL and the server's answers in step.

import {
	change_period,
	fill_options,
	history_mode,
	parse_query,
	period_text,
	select_customer,
	serialise,
	set_filter,
	set_grouping,
	set_rule,
	shift_period,
	switch_tab,
	toggle_tab,
} from "./route.js";
import { entry_source, entry_view, part_kind } from "./entry_list.js";
import { draft_block } from "./refusals.js";

export const STORE_KEY = "stempelwerk.billing.store";

// The state of the whole page (design.md, "Zustände"): loading before the first overview, ready with
// customers, empty when the period has nothing open, not_set_up when nothing was ever fetched, error when the
// first overview failed. A failure after data was shown keeps the data and the status and sets `error`.
export const STATUSES = ["loading", "ready", "empty", "not_set_up", "error"];

// The status an overview gives. `last_run` is the last fetch run (null before the first one, undefined when the
// fetch status could not be read). The server has no flag for an incomplete setup yet; a site that never
// fetched and has nothing open is the closest sign of one, and the hint it gets leads to the settings.
export function page_status(overview, last_run) {
	const customers = (overview && overview.customers) || [];
	const unassigned = (overview && overview.unassigned && overview.unassigned.entries) || 0;
	if (customers.length || unassigned) return "ready";
	return last_run === null ? "not_set_up" : "empty";
}

// What a change of the route needs from the server: everything for another period, rounding or grouping, the
// open customer for another customer or tab, nothing for a filter, which the list applies itself.
function needs(before, after) {
	if (
		period_text(before.period) !== period_text(after.period) ||
		before.rule !== after.rule ||
		before.grouping !== after.grouping
	) {
		return "all";
	}
	return before.customer !== after.customer || before.tab !== after.tab ? "customer" : null;
}

function bare(search) {
	return typeof search === "string" ? search.replace(/^\?/, "") : "";
}

export function create_store({ reactive, api, settings, today, write_route = () => {} }) {
	const state = reactive({
		route: parse_query("", today),
		status: "loading",
		error: null,
		loading: false,
		overview: null,
		fetch: undefined,
		fetch_error: null,
		fetching: false,
		entries: null,
		preview: null,
		customer_error: null,
		batch: null,
		announcement: "",
		// The work on the open customer: the selected entries and the anchor of a shift range (entry_list.js), the
		// open form ({ kind: "exclude", references } or { kind: "map", reference, part }), whether a change is on
		// its way and the server's sentence if it was refused, the draft ({ state: "busy" | "done" | "error", … })
		// and the entry the list should move the focus to.
		selection: [],
		anchor: null,
		form: null,
		changing: false,
		change_error: null,
		draft: null,
		focus_request: null,
	});

	function options() {
		return { period: state.route.period, rule: state.route.rule, grouping: state.route.grouping };
	}

	function announce(text) {
		state.announcement = text;
	}

	// Loads the overview and, unless the caller already has it, the status of the last fetch.
	async function load({ with_fetch = true } = {}) {
		state.loading = true;
		const [overview, fetch] = await Promise.all([
			api.overview(options()),
			with_fetch ? api.fetch_status() : { ok: true, value: { last_run: state.fetch } },
		]);
		if (fetch.ok) {
			state.fetch = fetch.value ? fetch.value.last_run : null;
			state.fetch_error = null;
		} else if (!fetch.stale) {
			state.fetch_error = fetch.error.message;
		}
		if (overview.stale) return;
		state.loading = false;
		if (!overview.ok) {
			state.error = overview.error.message;
			if (!state.overview) state.status = "error";
			return;
		}
		state.overview = overview.value;
		state.error = null;
		state.status = page_status(overview.value, fetch.ok ? state.fetch : undefined);
	}

	async function load_customer() {
		const { customer, tab } = state.route;
		if (!customer) {
			state.entries = null;
			state.preview = null;
			state.customer_error = null;
			return;
		}
		const answer =
			tab === "preview"
				? await api.preview({ customer, ...options() })
				: await api.entries({ customer, period: state.route.period, rule: state.route.rule });
		if (answer.stale) return;
		if (!answer.ok) {
			state.customer_error = answer.error.message;
			return;
		}
		state.customer_error = null;
		state[tab] = answer.value;
	}

	// The preview of the open customer whatever the tab: the desktop shows it beside the entries and the summary bar
	// needs its sums on both tabs.
	async function load_preview() {
		const { customer } = state.route;
		if (!customer) return;
		const answer = await api.preview({ customer, ...options() });
		if (answer.stale || state.route.customer !== customer) return;
		if (!answer.ok) {
			state.customer_error = answer.error.message;
			return;
		}
		state.preview = answer.value;
	}

	// A preview shown beside the entries tab is asked again with it, so the two never show different states.
	function preview_beside() {
		return state.route.tab !== "preview" && state.preview ? load_preview() : null;
	}

	function refresh() {
		return Promise.all([load(), load_customer(), preview_beside()]);
	}

	// After a change on the server: the overview (the customer's status), the open customer and its preview.
	function after_change() {
		return Promise.all([load({ with_fetch: false }), load_customer(), preview_beside()]);
	}

	function reset_work() {
		state.selection = [];
		state.anchor = null;
		state.form = null;
		state.change_error = null;
		state.draft = null;
	}

	// Sends a change (exclude, include, map) once at a time; answers the server's value or null after saying why not.
	async function change(send) {
		if (state.changing) return null;
		state.changing = true;
		const answer = await send();
		state.changing = false;
		if (!answer.ok) {
			state.change_error = answer.error.message;
			announce(answer.error.message);
			return null;
		}
		state.change_error = null;
		state.form = null;
		return answer.value || {};
	}

	function deselect(references) {
		const gone = new Set(references);
		state.selection = state.selection.filter((key) => !gone.has(key));
		if (gone.has(state.anchor)) state.anchor = null;
	}

	function current_view() {
		return entry_view(entry_source(state));
	}

	function reload(before, after) {
		if (before.customer !== after.customer) {
			state.entries = null;
			state.preview = null;
		}
		const need = needs(before, after);
		if (before.customer !== after.customer || need === "all") reset_work();
		if (need === "all") return refresh();
		return need === "customer" ? load_customer() : Promise.resolve();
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

	return {
		state,
		announce,
		load,
		load_customer,
		load_preview,
		refresh,

		// --- the work on the open customer; the keyboard shortcuts X, U, M and Ctrl/Cmd+Enter call these ----------
		select({ selection, anchor }) {
			state.selection = selection;
			state.anchor = anchor;
		},
		clear_selection() {
			state.selection = [];
			state.anchor = null;
		},
		request_focus(reference) {
			state.focus_request = reference;
		},
		close_form() {
			state.form = null;
			state.change_error = null;
		},

		// Opens the exclude form for the entries given, by default the selected ones that are not excluded yet.
		open_exclude(references) {
			const chosen = references || current_view().rows.filter((row) => state.selection.includes(row.key)).map((row) => row.key);
			if (!chosen.length) return false;
			state.change_error = null;
			state.form = { kind: "exclude", references: chosen };
			return true;
		},

		async exclude(references, reason) {
			if (!references || !references.length) return false;
			const value = await change(() => api.exclude({ timesheets: references, reason }));
			if (!value) return false;
			deselect(references);
			announce(references.length === 1 ? __("1 entry excluded.") : __("{0} entries excluded.", [references.length]));
			await after_change();
			return true;
		},

		// Takes the entries given back in, by default the selected excluded ones.
		async include(references) {
			const chosen = references || current_view().excluded.filter((row) => state.selection.includes(row.key)).map((row) => row.key);
			if (!chosen.length) return false;
			const value = await change(() => api.include({ timesheets: chosen }));
			if (!value) return false;
			deselect(chosen);
			announce(chosen.length === 1 ? __("1 entry taken back in.") : __("{0} entries taken back in.", [chosen.length]));
			await after_change();
			return true;
		},

		// Opens the mapping of a missing part of an unmapped entry: the entry given, else the first selected
		// unmapped one, else the first unmapped one; the part given, else the entry's first missing part.
		open_mapping(reference, kind) {
			const unmapped = current_view().rows.filter((row) => row.state === "unmapped");
			const row = reference
				? unmapped.find((each) => each.key === reference)
				: unmapped.find((each) => state.selection.includes(each.key)) || unmapped[0];
			if (!row) return false;
			const kinds = row.missing.map(part_kind);
			const part = kind || kinds[0];
			if (!kinds.includes(part)) return false;
			state.change_error = null;
			state.form = { kind: "map", reference: row.key, part };
			return true;
		},

		// Saves a mapping ({ kind, kimai_id, target }, mapping_form.js builds it) and loads what it changed.
		async map_part(request) {
			const value = await change(() => api.map(request));
			if (!value) return false;
			announce(__("Mapping saved. {0} entries are mapped now.", [value.mapped]));
			await after_change();
			return true;
		},

		// Creates the draft of the open customer, unless the preview already shows why the server would refuse it.
		async create_draft() {
			const { customer } = state.route;
			if (!customer || (state.draft && state.draft.state === "busy")) return false;
			const block = draft_block(state.preview);
			if (block) {
				announce(block.text);
				return false;
			}
			state.draft = { state: "busy", customer };
			const answer = await api.create_draft({ customer, ...options() });
			if (!answer.ok) {
				const { message, refusal = null } = answer.error;
				state.draft = { state: "error", customer, message, refusal };
				announce(message);
				return false;
			}
			const { invoice, report } = answer.value;
			state.draft = { state: "done", customer, invoice, report };
			announce(__("Draft {0} created.", [invoice]));
			await after_change();
			return true;
		},

		// Reads the URL the page was opened with, fills rounding and grouping from the user's settings, puts the
		// complete route back into the URL without a new history entry, and loads.
		async start(search) {
			const parsed = parse_query(search, today);
			state.route = parsed;
			if (!parsed.period) {
				state.status = "error";
				state.error = __("The date of the site is unknown, so the page cannot choose a period. Reload the page.");
				return;
			}
			state.route = fill_options(parsed, await settings.load());
			const query = serialise(state.route);
			if (query !== bare(search)) write_route(query, "replace");
			await refresh();
		},

		// Applies a URL the browser moved to (back, forward, a link, the page shown again). What the URL does not
		// name of rounding and grouping keeps the page's current choice.
		apply_query(search) {
			const before = state.route;
			const next = fill_options(parse_query(search, today), { rule: before.rule, grouping: before.grouping });
			if (!next.period) return Promise.resolve();
			const query = serialise(next);
			if (query !== bare(search)) write_route(query, "replace");
			if (query === serialise(before)) return Promise.resolve();
			state.route = next;
			return reload(before, next);
		},

		select_customer: (name) => navigate(select_customer(state.route, name)),
		change_period: (period) => navigate(change_period(state.route, period)),
		shift_period: (step) => navigate(change_period(state.route, shift_period(state.route.period, step))),
		switch_tab: (tab) => navigate(switch_tab(state.route, tab)),
		toggle_tab: () => navigate(toggle_tab(state.route)),
		set_filter: (filter) => navigate(set_filter(state.route, filter)),
		set_rule(rule) {
			const next = set_rule(state.route, rule);
			if (next !== state.route) settings.save("rule", rule);
			return navigate(next);
		},
		set_grouping(grouping) {
			const next = set_grouping(state.route, grouping);
			if (next !== state.route) settings.save("grouping", grouping);
			return navigate(next);
		},

		async fetch_now() {
			const answer = await api.fetch_now();
			if (!answer.ok) {
				state.fetching = false;
				state.fetch_error = answer.error.message;
				announce(answer.error.message);
				return;
			}
			state.fetching = true;
			state.fetch_error = null;
			announce(
				answer.value && answer.value.queued
					? __("Fetching from Kimai…")
					: __("A fetch from Kimai is already running.")
			);
		},

		// The fetch event: the fetch_status answer of the run that ended.
		on_fetch(payload) {
			state.fetching = false;
			state.fetch = payload && payload.last_run !== undefined ? payload.last_run : null;
			announce(__("The fetch from Kimai has finished."));
			// The event carries the fetch status, so only the overview and the open customer are asked again.
			return Promise.all([load({ with_fetch: false }), load_customer()]);
		},

		// The batch event: { run, done, total, finished }, kept for the batch dialog of a later step.
		on_batch(payload) {
			state.batch = payload;
		},
	};
}
