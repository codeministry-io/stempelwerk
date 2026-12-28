// What the fetch status says in each state, for one connection (fetch_line) and for those that are chosen: the one line
// of the import overview (selection_line), the row of each connection (connection_rows) and how many of the rows stand
// open (visible_rows). Both pages take their sentences from here.
//
// A line comes from `fetch` (the last run of a connection in the fetch_status answer), `fetching` (a fetch is under way: asked for here, running or queued), `fetch_error` (a fetch the server refused
// to start), `fetch_read_error` (the state of the fetch could not be read) and whether the export mark is switched
// on. FetchStatus.vue only binds the line to its markup. The colour always comes with a text: green
// only when nothing is open, orange for what is open, red for a failure, blue during a run, gray before any.

import { choice_under_way, problems_of, run_failed, selected, state_of, was_refused } from "./connections.js";
import { problem_text } from "./states.js";

// The list of fetch runs in the desk, where "Details" leads: the path the desk's router makes for the DocType
// Kimai Fetch Log and a document of it (frappe/public/js/frappe/router.js at v16.61.0).
export const FETCH_LOG_ROUTE = "/desk/kimai-fetch-log";

export function details_href(fetch) {
	return fetch && fetch.name ? `${FETCH_LOG_ROUTE}/${encodeURIComponent(fetch.name)}` : FETCH_LOG_ROUTE;
}

function count(counts, name) {
	return (counts && counts[name]) || 0;
}

// The counts of a finished run worth a word (COUNT_KEYS of the contract), and whether any of them is open work.
// The counters of the export mark are left out while the mark is switched off, whatever the run counted.
function counted(fetch, export_mark) {
	return worded(fetch.counts, export_mark);
}

function worded(counts, export_mark) {
	const parts = [__("{0} read", [count(counts, "read")])];
	const unmapped = count(counts, "unmapped");
	if (unmapped) parts.push(__("{0} unmapped", [unmapped]));
	const not_saved = count(counts, "refused") + count(counts, "not_saved");
	if (not_saved) parts.push(__("{0} not saved", [not_saved]));
	const pending = export_mark ? count(counts, "export_pending") : 0;
	if (pending) parts.push(pending === 1 ? __("1 mark pending") : __("{0} marks pending", [pending]));
	// Every entry read belonged to the API token's own Kimai user: its role may lack the right to see the entries of
	// others. The run itself succeeded, so this is the mildest signal that is still seen.
	const own_only = count(counts, "own_only");
	if (own_only) parts.push(__("only the API token's own entries"));
	return { parts, open: Boolean(unmapped || not_saved || pending || own_only) };
}

function failure_text(fetch) {
	const message = fetch.error && fetch.error.message;
	return message ? __("The last fetch failed: {0}", [message]) : __("The last fetch failed.");
}

function shown(state, indicator, headline, extra = {}) {
	const counts = extra.counts || [];
	return {
		state,
		indicator,
		headline,
		counts,
		text: [headline, ...counts].join(" · "),
		details: extra.details || null,
		retry: Boolean(extra.retry),
		// What "Retry" does: read the state of the fetch again instead of fetching.
		reread: Boolean(extra.reread),
		busy: state === "running",
	};
}

// The line for the current state. `relative` turns the site's wall-clock time of the server into words such as
// "12 minutes ago"; the component passes the desk's, the tests their own.
// "Details" leads to the log of the fetches and is offered only to a user who can read it (`can_read_fetch_log`,
// the rule of the page's menu); the line itself says the same to everybody.
//
// A state that could not be read is no failed fetch: nothing is known about the fetch, and its "Retry" reads the
// state again (`reread`). A fetch started for it would mark entries in Kimai for the sake of a failed read. It
// stands before the last run the page knows, which may be old by now.
export function fetch_line({ fetch, fetching, fetch_error, fetch_read_error, export_mark, can_read_fetch_log }, relative) {
	if (fetching) return shown("running", "blue", __("Fetching from Kimai…"));
	if (fetch_error) return shown("failed", "red", fetch_error, { retry: true });
	if (fetch_read_error) {
		const headline = __("The state of the fetch could not be read: {0}", [fetch_read_error]);
		return shown("unread", "red", headline, { retry: true, reread: true });
	}
	if (fetch === undefined) return shown("unknown", "gray", __("The state of the fetch is not known yet."));
	if (fetch === null) return shown("never", "gray", __("Nothing has been fetched from Kimai yet."));
	const details = can_read_fetch_log === true ? details_href(fetch) : null;
	if (!fetch.finished) return shown("running", "blue", __("Fetching from Kimai…"), { details });
	if (run_failed(fetch)) {
		return shown("failed", "red", failure_text(fetch), { details, retry: true });
	}
	const { parts, open } = counted(fetch, export_mark);
	const indicator = open || fetch.status === "partial" ? "orange" : "green";
	return shown("done", indicator, __("Fetched {0}", [relative(fetch.finished)]), { counts: parts, details });
}

// What the live region says when the realtime event of a finished run arrives (the fetch_status answer).
export function fetch_announcement(payload) {
	const fetch = payload && payload.last_run;
	if (!fetch) return __("The fetch has finished. The overview was updated.");
	if (run_failed(fetch)) return failure_text(fetch);
	const { parts } = counted(fetch, payload.export_mark !== false);
	return __("The fetch has finished: {0}. The overview was updated.", [parts.join(", ")]);
}

// The same for the runs one reading found ended (fetch_status items). Among several connections a single one is named.
export function results_announcement(items, named) {
	if (items.length === 1) return named ? `${items[0].company}: ${fetch_announcement(items[0])}` : fetch_announcement(items[0]);
	const failed = items.filter((item) => item.last_run && run_failed(item.last_run)).length;
	if (!failed) return fetch_announcement(null);
	return __("{0}. The overview was updated.", [failed_text(failed, items.length)]);
}

// --- several connections -------------------------------------------------------------------------------------------

function failed_text(failed, all) {
	return __("{0} of {1} connections failed", [failed, all]);
}

// How many of several chosen connections failed, in words; nothing for one connection or none that failed.
export function failed_headline(state) {
	const connections = selected(state);
	const failed = connections.filter((connection) => state_of(state, connection) === "failed").length;
	return failed && connections.length > 1 ? failed_text(failed, connections.length) : "";
}

const TONES = { failed: "red", partial: "orange", incomplete: "orange", running: "blue", never: "gray", off: "gray" };
// The states that need a look; the rows of the others may give way on a phone.
const LOUD = ["failed", "partial", "incomplete", "running"];

// What a row says below its company: `text` beside the name of one that is fine, `detail` in the line below.
function row_text(state, connection, kind, relative) {
	const { company, last_run, export_mark } = connection;
	if (kind === "failed") {
		if (was_refused(state, company)) return { text: "", detail: state.fetch_error };
		const message = state.can_read_fetch_log === true && last_run.error && last_run.error.message;
		return { text: "", detail: message ? __("Failed: {0}", [message]) : __("Failed") };
	}
	if (kind === "incomplete") return { text: "", detail: problems_of(state, company).map(problem_text).join(" ") };
	if (kind === "running") return { text: __("Fetching from Kimai…"), detail: "" };
	if (kind === "never") return { text: __("Not fetched yet"), detail: "" };
	if (kind === "off") return { text: __("Fetching is off"), detail: "" };
	const { parts, open } = counted(last_run, export_mark);
	return { text: __("Fetched {0}", [relative(last_run.finished)]), detail: parts.join(" · "), open };
}

// One row per chosen connection, in the order the store holds. A row that failed offers to fetch it again, and keeps
// that button while its fetch runs, so the focus stays on it.
export function connection_rows(state, relative) {
	const connections = selected(state);
	const rows = [];
	for (const place of state.order) {
		const connection = connections.find((one) => one.company === place.company);
		if (!connection) continue;
		const kind = state_of(state, connection);
		const busy = kind === "running";
		const { text, detail, open = false } = row_text(state, connection, kind, relative);
		rows.push({
			company: connection.company,
			indicator: TONES[kind] || (open ? "orange" : "green"),
			text,
			detail,
			retry: kind === "failed" || (busy && place.state === "failed"),
			busy,
			loud: LOUD.includes(kind),
		});
	}
	return rows;
}

// At most this many rows stand open, and below 768 pixels from this many on only those that need a look.
const MOST_ROWS = 5;
const MANY_ON_A_PHONE = 4;

// The rows that stand open and what the button for the rest says, "" without one.
export function visible_rows(rows, layout, open) {
	let shown = rows;
	if (layout === "mobile" && rows.length >= MANY_ON_A_PHONE) {
		const loud = rows.filter((row) => row.loud);
		shown = loud.length ? loud : rows.slice(0, 1);
	}
	shown = shown.slice(0, MOST_ROWS);
	const rest = rows.length - shown.length;
	if (!rest) return { rows, more: "" };
	if (open) return { rows, more: __("Show fewer") };
	return { rows: shown, more: rest === 1 ? __("1 more connection") : __("{0} more connections", [rest]) };
}

// The counts of several runs as one, each mark counted only where its connection has the mark on.
function summed(connections) {
	const sums = {};
	for (const { last_run, export_mark } of connections) {
		for (const [name, number] of Object.entries((last_run && last_run.counts) || {})) {
			if (name === "export_pending" && !export_mark) continue;
			sums[name] = (sums[name] || 0) + number;
		}
	}
	return sums;
}

// The line of several connections: what is under way or went wrong first, else when the latest was fetched with what
// is open in all of them. Their rows stand behind "Details", so the line itself leads nowhere.
function several_line(state, connections, relative) {
	const kinds = connections.map((connection) => state_of(state, connection));
	if (kinds.includes("running")) return shown("running", "blue", __("Fetching from Kimai…"));
	if (state.fetch_error && !state.fetch_error_company) return shown("failed", "red", state.fetch_error, { retry: true });
	if (state.fetch_read_error) return fetch_line({ fetch_read_error: state.fetch_read_error }, relative);
	const failed = failed_headline(state);
	if (failed) return shown("failed", "red", failed);
	if (kinds.every((kind) => kind === "off")) return shown("off", "gray", __("Fetching is off"));
	const latest = connections.map((connection) => (connection.last_run ? connection.last_run.finished : "")).sort().at(-1);
	const missing = kinds.filter((kind) => kind === "incomplete").length;
	const lacking = missing === 1 ? __("1 connection is not set up completely") : __("{0} connections are not set up completely", [missing]);
	if (!latest) {
		const never = __("Nothing has been fetched from Kimai yet.");
		return missing ? shown("never", "orange", never, { counts: [lacking] }) : shown("never", "gray", never);
	}
	const { parts, open } = worded(summed(connections), true);
	const orange = open || missing || kinds.includes("partial");
	return shown("done", orange ? "orange" : "green", __("Fetched {0}", [relative(latest)]), { counts: missing ? [...parts, lacking] : parts });
}

// The one line for what is chosen. `several` says that it stands for more than one connection, whose rows the page
// then shows.
export function selection_line(state, relative) {
	const connections = selected(state);
	if (connections.length > 1) return { ...several_line(state, connections, relative), several: true };
	const [connection] = connections;
	if (!connection && state.connections && !state.fetch_error && !state.fetch_read_error && !choice_under_way(state)) {
		return { ...shown("none", "gray", __("There is no Kimai connection.")), several: false };
	}
	const refused = !state.fetch_error_company || !connection || was_refused(state, connection.company);
	const line = fetch_line(
		{
			fetch: connection ? connection.last_run : undefined,
			fetching: choice_under_way(state),
			fetch_error: refused ? state.fetch_error : null,
			fetch_read_error: state.fetch_read_error,
			export_mark: !connection || Boolean(connection.export_mark),
			can_read_fetch_log: state.can_read_fetch_log,
		},
		relative
	);
	return { ...line, several: false };
}
