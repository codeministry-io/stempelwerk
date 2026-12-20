// The totals per state above the list: how many entries and hours of the period and the customer are mapped,
// unmapped, marked in Kimai, still to be marked or outdated. Every tile is the server's own total from the overview answer
// (stempelwerk/api_contract.py, Totals); the page formats it and adds nothing up. Each tile is also the filter of
// the list for its state, one at a time. The totals follow the period and the customer, never the state, so the
// numbers stay while a tile is pressed.

import { count_text, entries_text, hours_text } from "./format.js";

// The tiles in the order of StateFilter: the one for all, the mapping, the export mark, the entries whose
// submitted Timesheet no longer matches Kimai, in the gray of their pill in the list. The colour never stands
// alone: the name of the state is always beside it. Green and gray are the rule, orange is what needs a look.
const TILES = [
	{ key: "all", group: "all", tone: null, deviation: false },
	{ key: "mapped", group: "mapping", tone: "green", deviation: false },
	{ key: "unmapped", group: "mapping", tone: "orange", deviation: true },
	{ key: "mark_set", group: "mark", tone: "gray", deviation: false },
	{ key: "mark_pending", group: "mark", tone: "orange", deviation: true },
	{ key: "stale", group: "stale", tone: "gray", deviation: true },
];

const LABELS = {
	all: () => __("All"),
	mapped: () => __("Mapped"),
	unmapped: () => __("Unmapped"),
	mark_set: () => __("Mark set"),
	mark_pending: () => __("Mark pending"),
	stale: () => __("Outdated"),
};

// The name of a state filter, or nothing for a state the page does not know.
export function tile_label(state) {
	return LABELS[state] ? LABELS[state]() : "";
}

// How many tiles stand in a row: two below 768 pixels; from there all of them while there are at most four, else
// three, so the count with its word and the hours have room; all of them from 1200.
export function tile_columns(layout, count) {
	if (layout === "mobile") return 2;
	return layout === "tablet" && count > 4 ? 3 : count;
}

// The tiles to show. `all_tile` is false below 768 pixels, where a second tap on a tile lifts the filter instead.
// With the export mark switched off (`export_mark` of the answer) the tiles of the mark are left out in every
// width. Before the answer the tiles stand with their names and without numbers, so nothing jumps when it comes.
export function state_tiles(overview, route, { all_tile = true, numbers }) {
	const totals = (overview && overview.totals) || {};
	const marks = !overview || overview.export_mark;
	const shown = TILES.filter((tile) => (all_tile || tile.group !== "all") && (marks || tile.group !== "mark"));
	return shown.map((tile, index) => {
		const total = totals[tile.key] || {};
		const label = tile_label(tile.key);
		const entries = entries_text(total.entries, numbers);
		const hours = hours_text(total.hours, numbers);
		return {
			key: tile.key,
			group: tile.group,
			label,
			tone: tile.tone,
			count: count_text(total.entries, numbers),
			entries,
			hours,
			title: entries ? `${label}: ${entries}, ${hours}` : label,
			pressed: route.state === tile.key,
			// Zeros and missing numbers are muted; a deviation that counts something is the one thing set in weight.
			quiet: !total.entries,
			strong: tile.deviation && total.entries > 0,
			starts_group: index > 0 && shown[index - 1].group !== tile.group,
		};
	});
}
