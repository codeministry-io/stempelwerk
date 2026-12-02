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
	is_unassigned,
	parse_query,
	period_of_answer,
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
import { draft_block, error_text } from "./refusals.js";
import { default_customer } from "./customer_list.js";
import { selection_key } from "./selection_total.js";

export const STORE_KEY = "stempelwerk.billing.store";

// The status of the overview: loading before the first one, ready with customers, empty when the period has
// nothing open, error when the first overview failed. A failure after data was shown keeps the data and the status
// and sets `error`. Whether billing is set up is the server's setup_status (`setup`), and which state the page
// shows from all of them is decided in states.js.
export const STATUSES = ["loading", "ready", "empty", "error"];

// The status an overview gives. Empty means nothing is open, not that no customer is listed: the overview lists
// every customer of the period, those with nothing open too, so only a ready or blocked customer (or any status the
// page does not know, which fails closed) or an entry without its customer makes the workspace worth showing.
// Entries the user may not see are open work too, of a customer or without one: the server counts them, and the list
// shows their count, so the page never claims the period is done while work it cannot show is open.
export function page_status(overview) {
	const customers = (overview && overview.customers) || [];
	const unassigned = (overview && overview.unassigned && overview.unassigned.entries) || 0;
	const unassigned_hidden = (overview && overview.unassigned_counts && overview.unassigned_counts.hidden) || 0;
	const open = customers.some((row) => row.status !== "nothing_open" || (row.counts && row.counts.hidden));
	return open || unassigned || unassigned_hidden ? "ready" : "empty";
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

// The parts of the route each read depends on. A read notes them before it asks and drops its answer when the route
// has moved on meanwhile: api.js tells staleness per method only, so without this a late entries answer of one
// customer could land under the next one, and X would then exclude the first customer's Timesheets.
const OVERVIEW_PARTS = ["period", "rule", "grouping"];
const PREVIEW_PARTS = [...OVERVIEW_PARTS, "customer"];
const CUSTOMER_PARTS = [...PREVIEW_PARTS, "tab"];

function route_key(route, parts) {
	return parts.map((part) => (part === "period" ? period_text(route.period) : route[part])).join("|");
}

function bare(search) {
	return typeof search === "string" ? search.replace(/^\?/, "") : "";
}

export function create_store({ reactive, api, settings, write_route = () => {} }) {
	const state = reactive({
		route: parse_query(""),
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

		// --- the extended server contract -----------------------------------------------------------------------
		// The kind of the overview's failure (the server's exc_type, "PermissionError" for no access), and the
		// setup_status answer ({ enabled, complete, ready, problems, can_open_settings }) read once at the start, or
		// the failure ({ message, type }) that kept it from being read.
		error_type: null,
		setup: null,
		setup_error: null,

		// --- the server's sum of the selection: { key, value } with value null while unknown (selection_total.js) ---
		selection_total: null,
	});

	// --- the first ready customer is opened once on the desktop, when the page has loaded ------------------------
	let defaulted = false;

	function options() {
		return { period: state.route.period, rule: state.route.rule, grouping: state.route.grouping };
	}

	function announce(text) {
		state.announcement = text;
	}

	// Loads the overview and, unless the caller already has it, the status of the last fetch.
	async function load({ with_fetch = true } = {}) {
		state.loading = true;
		const asked = route_key(state.route, OVERVIEW_PARTS);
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
		if (overview.stale || route_key(state.route, OVERVIEW_PARTS) !== asked) return;
		state.loading = false;
		if (!overview.ok) {
			state.error = overview.error.message;
			state.error_type = overview.error.type || null;
			if (!state.overview) state.status = "error";
			return;
		}
		// --- a route without a period takes the period the server chose (the site's previous month) ----------
		if (!state.route.period) {
			const period = period_of_answer(overview.value.period);
			if (!period) {
				state.error = __("The server did not say which period it chose. Try again.");
				state.error_type = null;
				state.status = "error";
				return;
			}
			state.route = { ...state.route, period };
			write_route(serialise(state.route), "replace");
		}
		state.overview = overview.value;
		state.error = null;
		state.error_type = null;
		state.status = page_status(overview.value);
	}

	// --- the setup status, read once when the page starts ------------------------------------------------------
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

	async function load_customer() {
		const { customer, tab, period, rule } = state.route;
		if (!customer) {
			state.entries = null;
			state.preview = null;
			state.customer_error = null;
			return;
		}
		// The entries need a period; without one the overview is still to say which.
		if (!period) return;
		// The entries without a customer are asked without one; they have no preview (route.js keeps their tab).
		const unassigned = is_unassigned(state.route);
		const asked = route_key(state.route, CUSTOMER_PARTS);
		const answer =
			tab === "preview"
				? await api.preview({ customer, ...options() })
				: await api.entries(unassigned ? { period, rule } : { customer, period, rule });
		if (answer.stale || route_key(state.route, CUSTOMER_PARTS) !== asked) return;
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
		if (!customer || !state.route.period || is_unassigned(state.route)) return;
		const asked = route_key(state.route, PREVIEW_PARTS);
		const answer = await api.preview({ customer, ...options() });
		if (answer.stale || route_key(state.route, PREVIEW_PARTS) !== asked) return;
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

	// Without a period the overview goes first, since its answer names the period the customer is then asked for.
	async function refresh() {
		if (!state.route.period) {
			await load();
			return Promise.all([load_customer(), preview_beside()]);
		}
		return Promise.all([load(), load_customer(), preview_beside()]);
	}

	// The one path for "the data on the server changed", whether this page changed it or a fetch or a billing run
	// did: the overview (the customers' status), the open customer and the preview beside its entries, so the list,
	// the total and the draft created from them never show different states.
	function after_change() {
		return Promise.all([load({ with_fetch: false }), load_customer(), preview_beside()]);
	}

	function reset_work() {
		state.selection = [];
		state.anchor = null;
		state.form = null;
		state.change_error = null;
		state.draft = null;
		// The sum belonged to the selection just cleared; an answer still on its way then finds no key to land on.
		state.selection_total = null;
	}

	// Sends a change (exclude, include, map) once at a time; answers the server's value or null after saying why not.
	async function change(send) {
		if (state.changing) return null;
		state.changing = true;
		const answer = await send();
		state.changing = false;
		if (!answer.ok) {
			// The refusal's code chooses the text, the server's sentence stands in (refusals.js).
			state.change_error = error_text(answer.error);
			announce(state.change_error);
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

		// Opens the exclude form for the entries given, by default those of `pool` (the selection, or what the
		// keyboard acts on: keyboard.js, acting_on) that are not excluded yet.
		open_exclude(references, pool = state.selection) {
			const chosen = references || current_view().rows.filter((row) => pool.includes(row.key)).map((row) => row.key);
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

		// Takes the entries given back in, by default the excluded ones of `pool` (the selection by default).
		async include(references, pool = state.selection) {
			const chosen = references || current_view().excluded.filter((row) => pool.includes(row.key)).map((row) => row.key);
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
		// `pool` is the selection by default, or what the keyboard acts on (keyboard.js, acting_on).
		open_mapping(reference, kind, pool = state.selection) {
			const unmapped = current_view().rows.filter((row) => row.state === "unmapped");
			const row = reference
				? unmapped.find((each) => each.key === reference)
				: unmapped.find((each) => pool.includes(each.key)) || unmapped[0];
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
			if (!customer || is_unassigned(state.route) || (state.draft && state.draft.state === "busy")) return false;
			const block = draft_block(state.preview);
			if (block) {
				announce(block.text);
				return false;
			}
			state.draft = { state: "busy", customer };
			const answer = await api.create_draft({ customer, ...options() });
			if (!answer.ok) {
				const { refusal = null } = answer.error;
				const message = error_text(answer.error);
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

		// --- the server's sum of the selection ---------------------------------------------------------------------
		// Asks selection_total for the current selection unless its answer is known or on its way. Only the answer for
		// the selection still current is kept; nothing is kept while the selection is empty or above the limit.
		async load_selection_total() {
			const key = selection_key(state.selection, state.route.rule);
			if (!key) {
				state.selection_total = null;
				return null;
			}
			if (state.selection_total && state.selection_total.key === key) return state.selection_total;
			state.selection_total = { key, value: null };
			const answer = await api.selection_total({ timesheets: [...state.selection], rule: state.route.rule });
			if (answer.stale || !state.selection_total || state.selection_total.key !== key) return null;
			// A refusal is marked, so the action bar can tell it from an answer still on its way (selection_line).
			state.selection_total = answer.ok ? { key, value: answer.value } : { key, value: null, failed: true };
			return state.selection_total;
		},

		// --- the first ready customer on the desktop ----------------------------------------------------------------
		// Once the page has loaded with a known layout and the route names no customer, the desktop opens the first
		// ready one (customer_list.js, default_customer) without a new history entry. Decided once per page.
		async open_default_customer(layout) {
			if (defaulted || !layout || state.status !== "ready") return false;
			defaulted = true;
			const name = default_customer(state.overview, state.route, layout);
			if (!name) return false;
			const before = state.route;
			const next = select_customer(before, name);
			state.route = next;
			write_route(serialise(next), "replace");
			await reload(before, next);
			return true;
		},

		// Reads the URL the page was opened with, fills rounding and grouping from the user's settings, puts the
		// complete route back into the URL without a new history entry, loads, and reads the setup status once.
		// A URL without a period is written back by load, once the server has said which period it chose.
		async start(search) {
			state.route = fill_options(parse_query(search), await settings.load());
			const query = serialise(state.route);
			if (state.route.period && query !== bare(search)) write_route(query, "replace");
			await Promise.all([refresh(), load_setup()]);
		},

		// Applies a URL the browser moved to (back, forward, a link, the page shown again). What the URL does not
		// name of rounding and grouping keeps the page's current choice; a URL without a period asks the server for
		// its default period, as the start does.
		apply_query(search) {
			const before = state.route;
			const next = fill_options(parse_query(search), { rule: before.rule, grouping: before.grouping });
			const query = serialise(next);
			if (next.period && query !== bare(search)) write_route(query, "replace");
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
			// New entries change the data like any other change; the event carries the fetch status, which is not asked.
			return after_change();
		},

		// The billing run and its event (BATCH_EVENT): the block at the end of this file.
		...batch_actions({ state, api, announce, after_change, options }),
	};
}

// --- the billing run (BatchDialog.vue) -----------------------------------------------------------------------------
// The run of drafts for all ready customers: the dialog's state and the calls that change it. The decisions (which
// step, what an event does, when the page reloads) are batch_dialog.js's; this block only sends and keeps answers.
//
//   batch               the last BATCH_EVENT as it came, of whatever run
//   batch_open          whether the dialog is open; closing it never stops the run
//   batch_view          "confirm", "run" or "runs" (the list of last runs)
//   batch_run           the name of the run shown, or of the one going that the page took up
//   batch_status        the batch_status answer of that run, the truth the dialog shows
//   batch_progress      { done, total, customer, outcome, finished } of the run's events, a hint between reads
//   batch_planned       the ready customers when this page started the run, shown waiting until reported
//   batch_runs          the batch_runs answer's runs, newest first
//   batch_busy          "starting", "retrying" or "undoing" while that call is on its way
//   batch_error         the sentence of a call that failed or of an undo the server blocked
//   batch_confirm_undo  whether the question of the undo is open
//   batch_watching      whether the page reloads its overview once the run settles
//   batch_seen          the state of the run as last read, so a settling is noticed once
import {
	batch_event,
	finish_announcement,
	is_settled,
	needs_reload,
	pick_up,
	planned_customers,
	undo_reason,
} from "./batch_dialog.js";

const BATCH_STATE = {
	batch: null,
	batch_open: false,
	batch_view: "confirm",
	batch_run: null,
	batch_status: null,
	batch_progress: null,
	batch_planned: [],
	batch_runs: null,
	batch_busy: null,
	batch_error: null,
	batch_confirm_undo: false,
	batch_watching: false,
	batch_seen: null,
};

function batch_actions({ state, api, announce, after_change, options }) {
	// Vue's reactive tracks properties added later, so the block keeps its fields out of the state above.
	Object.assign(state, BATCH_STATE, { batch_planned: [] });

	function fail(message) {
		state.batch_error = message;
		announce(message);
		return false;
	}

	// Reads the run again; the answer is the truth the dialog shows. A run seen working is watched, and once a
	// watched run settles the page says the result and reloads its overview.
	async function load_batch_status(run = state.batch_run) {
		if (!run) return null;
		const answer = await api.batch_status({ run });
		if (answer.stale || state.batch_run !== run) return null;
		if (!answer.ok) {
			state.batch_error = answer.error.message;
			return null;
		}
		const before = state.batch_seen;
		const after = answer.value.run && answer.value.run.state;
		state.batch_status = answer.value;
		state.batch_error = null;
		state.batch_seen = after;
		if (!is_settled(after)) state.batch_watching = true;
		if (needs_reload(before, after, state.batch_watching)) {
			state.batch_watching = false;
			announce(finish_announcement(answer.value));
			await after_change();
		}
		return answer.value;
	}

	// Shows a run from scratch: no answer, no progress and no planned customers of another run linger.
	function show(run, { watching }) {
		Object.assign(state, {
			batch_run: run,
			batch_view: "run",
			batch_status: null,
			batch_progress: null,
			batch_planned: [],
			batch_error: null,
			batch_confirm_undo: false,
			batch_watching: watching,
			batch_seen: null,
		});
	}

	return {
		load_batch_status,

		// The batch event: { run, done, total, finished }, and after each customer also customer and outcome.
		on_batch(payload) {
			state.batch = payload;
			const effect = batch_event(state, payload);
			if (!effect) return Promise.resolve(null);
			state.batch_progress = effect.progress;
			return effect.reload ? load_batch_status() : Promise.resolve(null);
		},

		// Opens the dialog: on the run of this page while it still goes, else on the confirmation of a new run.
		open_batch() {
			state.batch_open = true;
			state.batch_confirm_undo = false;
			if (state.batch_run && !is_settled(state.batch_seen)) {
				state.batch_view = "run";
				return;
			}
			state.batch_view = "confirm";
			state.batch_error = null;
		},

		close_batch() {
			state.batch_open = false;
			state.batch_confirm_undo = false;
		},

		async start_batch() {
			if (state.batch_busy) return false;
			state.batch_busy = "starting";
			state.batch_error = null;
			const answer = await api.create_batch(options());
			state.batch_busy = null;
			if (!answer.ok) return fail(answer.error.message);
			const ready = state.overview && state.overview.totals && state.overview.totals.customers;
			show(answer.value.run, { watching: true });
			state.batch_planned = planned_customers(state.overview);
			state.batch_progress = { done: 0, total: ready ? ready.ready : null, customer: null, outcome: null, finished: false };
			announce(__("The billing run has started."));
			await load_batch_status();
			return true;
		},

		async retry_batch() {
			const run = state.batch_run;
			if (!run || state.batch_busy) return false;
			state.batch_busy = "retrying";
			state.batch_error = null;
			const answer = await api.retry_batch({ run });
			state.batch_busy = null;
			if (!answer.ok) return fail(answer.error.message);
			// The run works again, so the state it settles in next is news even when it is the one it had.
			state.batch_progress = null;
			state.batch_watching = true;
			state.batch_seen = "Running";
			announce(__("The failed customers are being tried again."));
			await load_batch_status();
			return true;
		},

		ask_undo() {
			state.batch_confirm_undo = true;
		},

		cancel_undo() {
			state.batch_confirm_undo = false;
		},

		async undo_batch() {
			const run = state.batch_run;
			if (!run || state.batch_busy) return false;
			state.batch_busy = "undoing";
			state.batch_confirm_undo = false;
			state.batch_error = null;
			const answer = await api.undo_batch({ run });
			state.batch_busy = null;
			if (!answer.ok) return fail(answer.error.message);
			const { blocked, deleted } = answer.value;
			if (blocked) {
				// The run is read first, so its answer does not clear the reason the server just gave.
				await load_batch_status();
				return fail(undo_reason(blocked.reason, blocked.invoice));
			}
			// Said here with the number deleted; the read below then finds the run undone and says nothing more.
			state.batch_watching = false;
			state.batch_seen = "Undone";
			announce(
				deleted.length === 1
					? __("The billing run has been undone; 1 draft was deleted.")
					: __("The billing run has been undone; {0} drafts were deleted.", [deleted.length])
			);
			await Promise.all([load_batch_status(), after_change()]);
			return true;
		},

		// The last runs, reachable after the dialog was closed or the page reloaded.
		async show_runs() {
			Object.assign(state, { batch_open: true, batch_view: "runs", batch_confirm_undo: false, batch_error: null });
			const answer = await api.batch_runs();
			if (answer.stale) return;
			if (!answer.ok) {
				state.batch_error = answer.error.message;
				return;
			}
			state.batch_runs = answer.value.runs || [];
		},

		show_run(run) {
			show(run, { watching: false });
			return load_batch_status();
		},

		// A page opened while a run goes takes it up, so its button shows the progress and its end reloads the page.
		async pick_up_batch() {
			if (state.batch_run) return null;
			const answer = await api.batch_runs();
			if (answer.stale || !answer.ok) return null;
			state.batch_runs = answer.value.runs || [];
			const run = pick_up(state.batch_runs);
			if (!run || state.batch_run) return null;
			show(run.name, { watching: true });
			return load_batch_status();
		},
	};
}
