// The decisions of the customer list that need no page: the status vocabulary with its indicator colour, the
// grouping and filtering of the overview's rows, the filter chips and the roving focus. CustomerList.vue only
// binds them to its markup. The server orders the rows; the list groups them by status and filters them, it
// never sorts them anew, so a customer stays where the server put it within its group.

import { UNASSIGNED } from "./route.js";

// The key of the pinned entry for entries whose customer is not known yet: the route's own reserved value, so the
// pinned entry opens them as a selection of its own (route.js, UNASSIGNED).
export const UNASSIGNED_KEY = UNASSIGNED;

// The Timesheet form in the desk, where an unreadable Timesheet can be looked at and corrected.
export const TIMESHEET_ROUTE = "/app/timesheet/";

// Why a Timesheet cannot be read (stempelwerk.billing.open_entries.UnreadableReason), said as what is wrong.
const UNREADABLE = {
	several_time_logs: () => __("The Timesheet has more than one time log."),
	state: () => __("The state of the entry is not known."),
	references: () => __("The Kimai references of the entry are incomplete."),
	begin: () => __("The start of the entry cannot be read."),
	rate: () => __("The rate of the entry cannot be read."),
	customer: () => __("The customer of the entry cannot be read."),
	record: () => __("The Timesheet cannot be read."),
};
export const UNREADABLE_REASONS = Object.freeze(Object.keys(UNREADABLE));

const STATUSES = {
	ready: { indicator: "green", label: () => __("Ready") },
	blocked: { indicator: "orange", label: () => __("Blocked") },
	nothing_open: { indicator: "gray", label: () => __("Nothing open") },
};
// The groups of the list in the order of urgency: what needs work, what can be billed, then what is done.
const ORDER = ["blocked", "ready"];

// What holds a blocked customer up, each reason with its count: its own unmapped entries and those without a
// rate and those of another company than the invoice (counts), and what blocks it without being one of its entries
// (blocks): entries booked on a project of another customer and Timesheets that cannot be read
// (stempelwerk.billing.preview.overview_as_json); and the entries the user may not see, which only someone who may
// see all of them can bill.
function blocked_reasons(row) {
	const counts = row.counts || {};
	const blocks = row.blocks || {};
	const reasons = [];
	if (counts.unmapped) reasons.push(__("{0} unmapped", [counts.unmapped]));
	if (counts.no_rate) reasons.push(__("{0} without a rate", [counts.no_rate]));
	if (counts.other_company) {
		reasons.push(
			counts.other_company === 1
				? __("1 entry of another company")
				: __("{0} entries of another company", [counts.other_company])
		);
	}
	if (blocks.conflict) reasons.push(__("{0} on a project of another customer", [blocks.conflict]));
	if (blocks.unreadable) reasons.push(__("{0} unreadable", [blocks.unreadable]));
	// Timesheets the user may not read are counted, never shown; an older overview has no count, which means none.
	if (counts.hidden) {
		reasons.push(
			counts.hidden === 1
				? __("1 entry you may not see; only someone who may see all of them can bill this customer")
				: __("{0} entries you may not see; only someone who may see all of them can bill this customer", [counts.hidden])
		);
	}
	return reasons;
}

function hidden_reason(count) {
	return count === 1 ? __("1 entry you may not see") : __("{0} entries you may not see", [count]);
}

// The indicator and the text of a row's status; a blocked row says why, as text and never by its colour alone. A
// status the page does not know is grey and named as it came. Stale entries are named after the status but are no
// reason: they never block, so a ready customer stays ready, and the billing run's list of reasons leaves them out.
export function status_badge(row) {
	const known = STATUSES[row.status];
	if (!known) return { indicator: "gray", label: row.status, text: row.status, reasons: [] };
	const label = known.label();
	const reasons = row.status === "blocked" ? blocked_reasons(row) : [];
	const status = reasons.length ? __("Blocked: {0}", [reasons.join(" · ")]) : label;
	const stale = row.counts && row.counts.stale;
	const text = stale ? [status, __("{0} not billed: no longer matching Kimai", [stale])].join(" · ") : status;
	return { indicator: known.indicator, label, text, reasons };
}

// Why the entries of the pinned entry have no customer (the overview's unassigned_counts): no mapping for their
// Kimai customer yet, or a project that belongs to another customer than the one their Timesheet names.
function unassigned_reasons(counts) {
	const own = counts || {};
	const reasons = [];
	if (own.unmapped) reasons.push(__("{0} without a customer mapping", [own.unmapped]));
	if (own.conflict) reasons.push(__("{0} on a project of another customer", [own.conflict]));
	if (own.hidden) reasons.push(hidden_reason(own.hidden));
	return reasons.join(" · ");
}

// The line of the pinned entry: how many entries without a customer it holds; when the user may see none of them,
// how many there are that they may not see, never "0 entries".
function pinned_label(entries, hidden) {
	if (!entries) {
		return hidden === 1
			? __("1 entry without a customer that you may not see")
			: __("{0} entries without a customer that you may not see", [hidden]);
	}
	return entries === 1 ? __("1 entry without a customer") : __("{0} entries without a customer", [entries]);
}

// The title of the open selection: the customer's name, or what the entries without a customer are called.
export function selection_title(route) {
	return route.customer === UNASSIGNED ? __("Unmapped") : route.customer || "";
}

export function unreadable_text(reason) {
	return UNREADABLE[reason] ? UNREADABLE[reason]() : __("The Timesheet cannot be read.");
}

// The notice of the Timesheets that cannot be read: a heading with how many there are, each listed one as a link to
// its Timesheet with why, and how many more the overview did not list (it names at most a few, totals count all).
// Null when every Timesheet could be read.
export function unreadable_notice(overview) {
	const listed = (overview && overview.unreadable) || [];
	const counted = (overview && overview.totals && overview.totals.unreadable) || 0;
	const total = Math.max(counted, listed.length);
	if (!total) return null;
	const more = total - listed.length;
	return {
		heading:
			total === 1
				? __("1 Timesheet cannot be read and is not billed.")
				: __("{0} Timesheets cannot be read and are not billed.", [total]),
		items: listed.map((value) => ({
			timesheet: value.timesheet,
			href: TIMESHEET_ROUTE + encodeURIComponent(value.timesheet),
			customer: value.customer,
			text: unreadable_text(value.reason),
		})),
		more: more ? __("{0} more are not listed.", [more]) : "",
	};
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

	// The figure "Unmapped" counts the unmapped entries of the customers too (overview totals.unmapped), so its filter
	// shows those customers beside the pinned entry: the figure and the list it filters always agree.
	const missing_mapping = (row) => Boolean(row.counts && row.counts.unmapped);
	const rows = (filter === "unassigned" ? customers.filter(missing_mapping) : ORDER.flatMap(shown)).filter((row) =>
		matches_query(row, needle)
	);
	const quiet = shown("nothing_open").filter((row) => matches_query(row, needle));
	// Entries without a customer that the user may not see keep the pinned entry, so their count is not lost.
	const unassigned_hidden = (overview && overview.unassigned_counts && overview.unassigned_counts.hidden) || 0;
	const pinned =
		(unassigned.entries || unassigned_hidden) && !needle && (filter === "all" || filter === "unassigned")
			? {
					entries: unassigned.entries || 0,
					label: pinned_label(unassigned.entries || 0, unassigned_hidden),
					hours: unassigned.recorded_hours_display,
					text: unassigned.recorded_text,
					reasons: unassigned_reasons(overview.unassigned_counts),
				}
			: null;

	const chips = [
		{ filter: "all", label: __("All"), count: customers.length },
		...["ready", "blocked", "nothing_open"].map((status) => ({
			filter: status,
			label: STATUSES[status].label(),
			count: by_status(status).length,
		})),
	];
	const unmapped = (overview && overview.totals && overview.totals.unmapped) || unassigned.entries || 0;
	if (unmapped) chips.push({ filter: "unassigned", label: __("Unmapped"), count: unmapped });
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

// The customer the desktop opens on load when the route names none (the first ready one is
// chosen), in the order the list shows. Not below 1200 pixels: there the list itself is the first thing to see.
export function default_customer(overview, route, layout) {
	if (layout !== "desktop" || route.customer) return null;
	const ready = customer_view(overview, { filter: route.filter }).rows.find((row) => row.status === "ready");
	return ready ? ready.customer : null;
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
