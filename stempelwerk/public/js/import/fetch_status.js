// What the fetch status says in each state, from the store's `fetch` (the last run of the fetch_status answer),
// `fetching` (a fetch is under way: asked for here, running or queued), `fetch_error` (a fetch the server refused
// to start), `fetch_read_error` (the state of the fetch could not be read) and whether the export mark is switched
// on. FetchStatus.vue only binds the line to its markup. The colour always comes with a text: green
// only when nothing is open, orange for what is open, red for a failure, blue during a run, gray before any.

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
	const counts = fetch.counts;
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
	// A status the page does not know is shown as a failure: it never looks fine by accident.
	if (fetch.status !== "success" && fetch.status !== "partial") {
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
	if (fetch.status !== "success" && fetch.status !== "partial") return failure_text(fetch);
	const { parts } = counted(fetch, payload.export_mark !== false);
	return __("The fetch has finished: {0}. The overview was updated.", [parts.join(", ")]);
}
