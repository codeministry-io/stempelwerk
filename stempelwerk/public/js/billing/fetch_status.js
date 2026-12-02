// What the fetch status says in each state, from the store's `fetch` (the fetch_status answer's last_run:
// stempelwerk.kimai.fetch.last_run), `fetching` and `fetch_error`. FetchStatus.vue only binds the line to its
// markup. The indicator colour always comes with a text, never alone, so no state is told by colour only.

// The list of fetch runs in the desk, where "Details" leads.
export const FETCH_LOG_ROUTE = "/app/kimai-fetch-log";

function count(counts, name) {
	return (counts && counts[name]) || 0;
}

// The line for the current state. `relative` turns the site's wall-clock time of the server into words such as
// "12 minutes ago"; the component passes the desk's, the tests their own.
export function fetch_line({ fetch, fetching, fetch_error }, relative) {
	if (fetching) {
		return { state: "running", indicator: "blue", text: __("Fetching from Kimai…"), details: false, retry: false };
	}
	if (fetch_error) return { state: "failed", indicator: "red", text: fetch_error, details: false, retry: true };
	if (fetch === undefined) {
		return {
			state: "unknown",
			indicator: "gray",
			text: __("The state of the fetch is not known yet."),
			details: false,
			retry: false,
		};
	}
	if (fetch === null) {
		return {
			state: "never",
			indicator: "gray",
			text: __("Nothing has been fetched from Kimai yet."),
			details: false,
			retry: false,
		};
	}
	if (!fetch.finished) {
		return {
			state: "running",
			indicator: "blue",
			text: __("A fetch from Kimai is running, started {0}.", [relative(fetch.started)]),
			details: true,
			retry: false,
		};
	}
	// A status the page does not know is shown as a failure: it never looks fine by accident.
	if (fetch.status !== "success" && fetch.status !== "partial") {
		const message = fetch.error && fetch.error.message;
		return {
			state: "failed",
			indicator: "red",
			text: message ? __("The last fetch failed: {0}", [message]) : __("The last fetch failed."),
			details: true,
			retry: true,
		};
	}
	const unmapped = count(fetch.counts, "unmapped");
	const not_saved = count(fetch.counts, "refused") + count(fetch.counts, "not_saved");
	const parts = [__("Fetched {0}", [relative(fetch.finished)]), __("{0} read", [count(fetch.counts, "read")])];
	if (unmapped) parts.push(__("{0} unmapped", [unmapped]));
	if (not_saved) parts.push(__("{0} not saved", [not_saved]));
	// Every entry read belonged to the API token's own Kimai user (fetch_rules.sole_user): its role may lack
	// view_other_timesheet, and the work of everyone else would never be billed. The run itself succeeded, so this
	// is the mildest signal that is still seen: orange with its words, like unmapped entries, not a failed run.
	const own_only = count(fetch.counts, "own_only");
	if (own_only) parts.push(__("only the API token's own entries"));
	return {
		state: "done",
		indicator: unmapped || not_saved || own_only || fetch.status === "partial" ? "orange" : "green",
		text: parts.join(" · "),
		details: true,
		retry: false,
	};
}
