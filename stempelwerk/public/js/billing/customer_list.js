// The decisions of the customer list that need no page: the status vocabulary with its indicator colour, the
// grouping and filtering of the overview's rows, the filter chips and the roving focus. CustomerList.vue only
// binds them to its markup. The server orders the rows; the list groups them by status and filters them, it
// never sorts them anew, so a customer stays where the server put it within its group.

// The key of the pinned entry for entries whose customer is not known yet; no Customer can have it as its name,
// because a name has no leading space.
export const UNASSIGNED_KEY = " unassigned";

const STATUSES = {
	ready: { indicator: "green", label: () => __("Ready") },
	blocked: { indicator: "orange", label: () => __("Blocked") },
	nothing_open: { indicator: "gray", label: () => __("Nothing open") },
};
// The groups of the list in the order of design.md: what needs work, what can be billed, then what is done.
const ORDER = ["blocked", "ready"];

// The indicator and the text of a row's status; a blocked row says why, with the count of the entries that hold
// it up. A status the page does not know is grey and named as it came.
export function status_badge(row) {
	const known = STATUSES[row.status];
	if (!known) return { indicator: "gray", label: row.status, text: row.status };
	const label = known.label();
	const counts = row.counts || {};
	let text = label;
	if (row.status === "blocked" && counts.unmapped) text = __("Blocked: {0} unmapped", [counts.unmapped]);
	else if (row.status === "blocked" && counts.no_rate) text = __("Blocked: {0} without a rate", [counts.no_rate]);
	return { indicator: known.indicator, label, text };
}

function matches_query(row, query) {
	return !query || row.customer.toLocaleLowerCase().includes(query);
}

// What the list shows for the overview, the route's status filter and the text of the filter field:
// - pinned: the entry for entries without a customer, or null;
// - rows: blocked, then ready, each in the server's order;
// - quiet: the customers with nothing open, shown as a collapsed group, opened when the filter asks for them;
// - chips: one per filter with the count of the rows it shows;
// - matches: how many entries are shown in all, zero for the empty state.
export function customer_view(overview, { filter = "all", query = "" } = {}) {
	const customers = (overview && overview.customers) || [];
	const unassigned = (overview && overview.unassigned) || {};
	const needle = typeof query === "string" ? query.trim().toLocaleLowerCase() : "";
	const by_status = (status) => customers.filter((row) => row.status === status);
	const shown = (status) => (filter === "all" || filter === status ? by_status(status) : []);

	const rows = ORDER.flatMap(shown).filter((row) => matches_query(row, needle));
	const quiet = shown("nothing_open").filter((row) => matches_query(row, needle));
	const pinned =
		unassigned.entries && !needle && (filter === "all" || filter === "unassigned")
			? { entries: unassigned.entries, hours: unassigned.recorded_hours_display, text: unassigned.recorded_text }
			: null;

	const chips = [
		{ filter: "all", label: __("All"), count: customers.length },
		...["ready", "blocked", "nothing_open"].map((status) => ({
			filter: status,
			label: STATUSES[status].label(),
			count: by_status(status).length,
		})),
	];
	if (unassigned.entries) chips.push({ filter: "unassigned", label: __("Unmapped"), count: unassigned.entries });
	for (const chip of chips) chip.active = chip.filter === filter;

	return {
		pinned,
		rows,
		quiet,
		quiet_open: filter === "nothing_open",
		chips,
		matches: rows.length + quiet.length + (pinned ? 1 : 0),
	};
}

// The filter a chip sets: its own, or all again when it is the active one.
export function next_filter(current, chosen) {
	return current === chosen ? "all" : chosen;
}

// The option the focus moves to for a key of the listbox, or null for a key the list does not handle.
export function move_focus(key, index, count) {
	if (!count) return null;
	const target = { ArrowDown: index + 1, ArrowUp: index - 1, Home: 0, End: count - 1 }[key];
	return target === undefined ? null : Math.min(Math.max(target, 0), count - 1);
}

// Where the roving focus starts: on the selected option, otherwise on the first.
export function initial_focus(keys, selected) {
	const index = keys.indexOf(selected);
	return index < 0 ? 0 : index;
}
