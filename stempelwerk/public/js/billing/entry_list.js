// The decisions of the entry list that need no page: the rows of an entries or preview answer, the group of the
// excluded entries, the texts for what is missing, the selection with its ranges and the keys of the list.
// EntryList.vue and EntryRow.vue only bind them to markup. Durations are the server's texts; the list never adds
// them up or rounds them itself.

import { duration_text } from "./format.js";

export { move_focus } from "./customer_list.js";

// The parts a mapping can lack (stempelwerk.mapping.rules.MappingKind), each said as what is missing.
const MISSING = {
	Customer: () => __("Customer missing"),
	Project: () => __("Project missing"),
	Activity: () => __("Activity missing"),
	User: () => __("Person missing"),
};

const NOTICES = {
	no_rate: () => __("No rate in ERPNext"),
	zero_duration: () => __("No time recorded"),
	other_company: () => __("Belongs to another company than the invoice — not billed."),
};

// How a freed Timesheet went stale (the preview's left_out[].stale), said with what clears it: the entry is never
// billed with hours Kimai no longer has, and it comes back by itself once both sides agree.
const STALE = {
	gone: () => __("Not in Kimai any more — not billed. It is billed again once Kimai and ERPNext agree; otherwise cancel the Timesheet in ERPNext."),
	changed: () => __("Changed in Kimai after it was freed — not billed. It is billed again once Kimai and ERPNext agree; otherwise cancel the Timesheet in ERPNext."),
};

// The same, for an entry that was excluded before it went stale. The server shows the exclusion, so the entry can be
// taken back in, but taking it back in does not bill it: the sentence says so before anyone tries.
const STALE_EXCLUDED = {
	gone: () => __("Not in Kimai any more — not billed, even once taken back in, until Kimai and ERPNext agree; otherwise cancel the Timesheet in ERPNext."),
	changed: () => __("Changed in Kimai after it was freed — not billed, even once taken back in, until Kimai and ERPNext agree; otherwise cancel the Timesheet in ERPNext."),
};

export function stale_text(stale, excluded = false) {
	if (excluded) {
		return STALE_EXCLUDED[stale]
			? STALE_EXCLUDED[stale]()
			: __("No longer matches Kimai — not billed, even once taken back in, until Kimai and ERPNext agree.");
	}
	return STALE[stale] ? STALE[stale]() : __("No longer matches Kimai — not billed.");
}

function notice_of(entry, state, missing) {
	if (state === "unmapped") return missing_text(missing);
	if (state === "stale") return stale_text(entry.stale);
	if (state === "excluded") return entry.stale ? stale_text(entry.stale, true) : "";
	return NOTICES[state] ? NOTICES[state]() : "";
}

// The Timesheets of the customer the user may not read: the server counts them and never sends them, so the list
// can only say how many there are and who bills the customer. Older answers carry no count, which means none. The
// entries without a customer belong to no customer and are billed by no one, so their notice says only how many.
function hidden_text(count, unassigned) {
	if (!count) return "";
	if (unassigned) {
		return count === 1
			? __("1 further entry without a customer is not visible to you.")
			: __("{0} further entries without a customer are not visible to you.", [count]);
	}
	return count === 1
		? __("1 further entry of this customer is not visible to you; the customer is billed by someone who may see all of them.")
		: __("{0} further entries of this customer are not visible to you; the customer is billed by someone who may see all of them.", [count]);
}

const WEEKDAYS = [
	() => __("Sun"),
	() => __("Mon"),
	() => __("Tue"),
	() => __("Wed"),
	() => __("Thu"),
	() => __("Fri"),
	() => __("Sat"),
];

const ISO_DAY = /^(\d{4})-(\d{2})-(\d{2})$/;

// The kind of a missing part: the answer names it by its kind; a part that also carries its Kimai id is an object.
export function part_kind(part) {
	if (typeof part === "string") return part;
	return part ? part.kind : null;
}

export function missing_text(missing) {
	return (missing || [])
		.map(part_kind)
		.map((kind) => (MISSING[kind] ? MISSING[kind]() : __("{0} missing", [kind])))
		.join(" · ");
}

// "Tue 03.11.": the weekday and the day as the list shows them; the server's calendar date, read without a
// time zone so the day never shifts.
export function day_text(date) {
	const match = typeof date === "string" ? ISO_DAY.exec(date) : null;
	if (!match) return "";
	const [, year, month, day] = match;
	const weekday = new Date(Date.UTC(Number(year), Number(month) - 1, Number(day))).getUTCDay();
	return `${WEEKDAYS[weekday]()} ${day}.${month}.`;
}

export function excluded_heading(count) {
	return __("Excluded ({0})", [count]);
}

// The answer the list shows: the entries answer on its own tab, the preview's entries, which have the same shape,
// on the preview tab and while the entries answer has not come yet.
export function entry_source(state) {
	if (!state) return null;
	const tab = state.route ? state.route.tab : "entries";
	if (tab === "preview") return state.preview || null;
	return state.entries || state.preview || null;
}

function row_of(entry, state) {
	const duration = entry.duration || null;
	const missing = state === "unmapped" ? entry.missing || [] : [];
	return {
		key: entry.reference,
		state,
		begin: entry.begin,
		date: entry.date,
		day: day_text(entry.date),
		person: entry.person || "",
		description: entry.description || "",
		context: [entry.project, entry.activity].filter(Boolean).join(" · "),
		billed: duration_text(duration, "billed"),
		recorded: duration_text(duration, "recorded"),
		difference: duration && duration.difference ? duration_text(duration, "difference") : "",
		missing,
		// The Kimai value of each missing kind, which the mapping form needs to save (mapping_form.js).
		missing_parts: state === "unmapped" ? entry.missing_parts || [] : [],
		notice: notice_of(entry, state, missing),
		exclusion_reason: entry.exclusion_reason || "",
		// A stale entry has nothing the list can do with it: it is never billed, it clears itself once Kimai and
		// ERPNext agree, and the server refuses to add it up. An excluded one stays selectable for "Take back in".
		selectable: state !== "stale",
	};
}

function chronological(left, right) {
	if (left.begin !== right.begin) return left.begin < right.begin ? -1 : 1;
	if (left.key === right.key) return 0;
	return left.key < right.key ? -1 : 1;
}

function unmapped_banner(rows) {
	const kinds = [...new Set(rows.flatMap((row) => row.missing.map(part_kind)))];
	const parts = missing_text(kinds);
	return rows.length === 1
		? __("1 entry unmapped – {0}", [parts])
		: __("{0} entries unmapped – {1}", [rows.length, parts]);
}

// What the list shows for an answer:
// - rows: billed entries and those left out for a reason other than an exclusion, in the order of their begin;
// - excluded: the excluded entries, for the collapsed group at the end of the list;
// - keys: every entry in the order shown;
// - selectable: the keys a selection can hold, the order of ranges and of the header checkbox;
// - unmapped, first_unmapped and banner: for the notice above the list and its "Go to the first";
// - first_other_company: where the summary bar's "Go to the first" leads when another company blocks the draft;
// - hidden and hidden_text: the entries the user may not see, for the notice above the rows, worded for the entries
//   without a customer when `unassigned` says the answer is theirs.
export function entry_view(answer, { unassigned = false } = {}) {
	const billed = (answer && answer.entries) || [];
	const left_out = (answer && answer.left_out) || [];
	const hidden = (answer && answer.counts && answer.counts.hidden) || 0;
	const rows = [
		...billed.map((entry) => row_of(entry, "ready")),
		...left_out.filter((entry) => entry.reason !== "excluded").map((entry) => row_of(entry, entry.reason)),
	].sort(chronological);
	const excluded = left_out.filter((entry) => entry.reason === "excluded").map((entry) => row_of(entry, "excluded"));
	const unmapped = rows.filter((row) => row.state === "unmapped");
	const other_company = rows.find((row) => row.state === "other_company");
	const shown = [...rows, ...excluded];
	return {
		rows,
		excluded,
		keys: shown.map((row) => row.key),
		selectable: shown.filter((row) => row.selectable).map((row) => row.key),
		unmapped: unmapped.length,
		first_unmapped: unmapped.length ? unmapped[0].key : null,
		banner: unmapped.length ? unmapped_banner(unmapped) : "",
		first_other_company: other_company ? other_company.key : null,
		hidden,
		hidden_text: hidden_text(hidden, unassigned),
	};
}

// --- selection ---------------------------------------------------------------------------------------------------
// A selection is { selection, anchor }: the selected keys in the order of the list and the key a shift click
// starts its range from. Every function answers a new one.

function ordered(order, chosen) {
	return order.filter((key) => chosen.has(key));
}

// A click toggles one entry and makes it the anchor; with shift it selects everything from the anchor to it.
export function toggle(model, key, order, range = false) {
	const chosen = new Set(model.selection);
	const from = order.indexOf(model.anchor);
	const to = order.indexOf(key);
	if (range && from >= 0 && to >= 0) {
		for (const each of order.slice(Math.min(from, to), Math.max(from, to) + 1)) chosen.add(each);
		return { selection: ordered(order, chosen), anchor: model.anchor };
	}
	if (chosen.has(key)) chosen.delete(key);
	else chosen.add(key);
	// A key outside the order (Space on a stale row) selects nothing, so it must not become the anchor either: the
	// next shift click would find no anchor and drop its range.
	return { selection: ordered(order, chosen), anchor: order.includes(key) ? key : model.anchor };
}

// Shift+Arrow: the focus moves one row by `step` over every row in `keys`, stale ones included, so their text can be
// read; the selection grows over the selectable rows between the anchor and the new focus, skipping those that cannot
// be selected. The anchor is only ever a selectable row: the current one or, when that cannot be selected and no anchor
// stands in the list, the first selectable row the focus reaches. Null past the first or the last row.
export function extend_range(model, current, step, keys, selectable) {
	const index = keys.indexOf(current);
	const focus = keys[index + step];
	if (index < 0 || focus === undefined) return null;
	const allowed = new Set(selectable);
	const pick = (key) => (keys.includes(key) && allowed.has(key) ? key : null);
	const anchor = pick(model.anchor) || pick(current) || pick(focus);
	const chosen = new Set(model.selection || []);
	if (anchor) {
		const from = keys.indexOf(anchor);
		const to = keys.indexOf(focus);
		for (const key of keys.slice(Math.min(from, to), Math.max(from, to) + 1)) {
			if (allowed.has(key)) chosen.add(key);
		}
	}
	return { model: { selection: ordered(selectable, chosen), anchor }, focus };
}

// The header checkbox: "none", "some" (shown as mixed) or "all".
export function header_state(selection, order) {
	const chosen = new Set(selection || []);
	const count = order.filter((key) => chosen.has(key)).length;
	if (!count) return "none";
	return count === order.length ? "all" : "some";
}

export function toggle_all(model, order) {
	return header_state(model.selection, order) === "all"
		? { selection: [], anchor: null }
		: { selection: [...order], anchor: null };
}

// Drops what is no longer in the list, after a reload or an exclusion.
export function prune(model, order) {
	const selection = ordered(order, new Set(model.selection || []));
	return { selection, anchor: order.includes(model.anchor) ? model.anchor : null };
}

// What the action bar offers for a selection: excluding the entries that are in the list, taking back in those in
// the excluded group, and mapping the first selected unmapped entry.
export function selection_summary(selection, view) {
	const chosen = new Set(selection || []);
	const listed = view.rows.filter((row) => chosen.has(row.key));
	const unmapped = listed.find((row) => row.state === "unmapped");
	return {
		count: chosen.size,
		text: __("{0} selected", [chosen.size]),
		exclude: listed.map((row) => row.key),
		include: view.excluded.filter((row) => chosen.has(row.key)).map((row) => row.key),
		map: unmapped ? unmapped.key : null,
	};
}

// The selection command of a key in the list, or null for a key that moves or does nothing.
export function key_command(event) {
	if (event.key === " ") return "toggle";
	if ((event.ctrlKey || event.metaKey) && (event.key === "a" || event.key === "A")) return "all";
	if (event.shiftKey && event.key === "ArrowDown") return "extend_down";
	if (event.shiftKey && event.key === "ArrowUp") return "extend_up";
	return event.key === "Escape" ? "clear" : null;
}

// The rows that are a tab stop. The list and the excluded group are two grids, and each is one tab stop (roving
// tabindex): the focused row where it is in that grid, else the grid's first row. With a single stop for both, the
// opened group was reached only by arrowing past the last row, and Tab from its toggle skipped it altogether.
export function tab_stops(keys, excluded, focused) {
	const stop = (group) => (group.includes(focused) ? focused : group[0]);
	return new Set([stop(keys), stop(excluded)].filter(Boolean));
}

// Where the focus goes once `removed` left the list: it stays on `current` if that is still there, else it moves to
// the next entry after it, else to the one before, else nowhere, so the keyboard keeps its place.
export function focus_after(order, removed, current) {
	const gone = new Set(removed);
	if (!gone.has(current) && order.includes(current)) return current;
	const index = order.indexOf(current);
	const after = order.slice(index + 1).find((key) => !gone.has(key));
	if (after !== undefined) return after;
	const before = order.slice(0, Math.max(index, 0)).reverse().find((key) => !gone.has(key));
	return before === undefined ? null : before;
}
