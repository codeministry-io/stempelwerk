// The decisions of the list of imported entries that need no page: what a row shows, how the entries are cut into
// days, which columns each width has and what stands above and below the list. EntryList.vue and EntryRow.vue
// only bind them to their markup.
//
// Every value comes from the answers of `entries` and `overview` (stempelwerk/api_contract.py, Entry, Day and
// Overview). The order is the server's, latest day and start first; the page sorts nothing and adds nothing up.

import { clock, count_text, day_text, entries_text, hours_text } from "./format.js";
import { NO_CUSTOMER, has_filters } from "./route.js";
import { tile_label } from "./state_totals.js";

// The kinds of a mapping in the order of MappingKind, each with the sentence for an entry that misses it.
const MISSING = {
	Customer: () => __("Customer missing"),
	Project: () => __("Project missing"),
	Activity: () => __("Activity missing"),
	User: () => __("Person missing"),
};
const KINDS = Object.keys(MISSING);

// The form of a Timesheet in the desk: "/desk/<doctype in lower case with dashes>/<name>", the path the desk's
// router makes for a document (frappe.router.slug and make_url in frappe/public/js/frappe/router.js at v16.61.0).
// A click on such a link inside the desk is routed without loading the page anew.
export function timesheet_href(name) {
	return `/desk/timesheet/${encodeURIComponent(name)}`;
}

// One part of an entry (customer, project, activity, user) as the row shows it: the ERPNext document it is mapped
// to, or the value of Kimai, told apart by `from_kimai`, while it has no mapping.
export function part_view(part) {
	const own = part || {};
	if (own.value) return { text: own.label || own.value, from_kimai: false };
	if (own.kimai && own.kimai.name) return { text: own.kimai.name, from_kimai: true };
	return { text: __("Unknown"), from_kimai: false };
}

const MARKS = {
	set: () => ({ mark_text: __("Mark set"), mark_short: __("Set"), mark_hint: "", mark_tone: "gray" }),
	pending: () => ({
		mark_text: __("Mark pending"),
		mark_short: __("Pending"),
		mark_hint: __("with the next fetch"),
		mark_tone: "orange",
	}),
};
const NO_MARK = { mark_text: "", mark_short: "", mark_hint: "", mark_tone: null };

// What a row shows of an entry, in every width. With the export mark switched off the row says nothing of the
// mark. The status is always a text; the colour only goes with it. `name_company` says that the list may hold the
// entries of several companies, so each names its own.
export function entry_row(entry, { export_mark, locale, name_company = false }) {
	const unmapped = entry.state === "unmapped";
	const missing = entry.missing.filter((kind) => MISSING[kind]);
	// The value of Kimai the first missing kind waits for, as the line under an unmapped entry names it.
	const waiting = missing.length ? entry[missing[0].toLowerCase()] : null;
	const kimai_name = waiting && waiting.kimai ? waiting.kimai.name : "";
	const mark = export_mark ? entry.mark : null;
	return {
		key: entry.timesheet,
		timesheet: entry.timesheet,
		href: timesheet_href(entry.timesheet),
		open_label: __("Open Timesheet {0}", [entry.timesheet]),
		// Kimai is a name and the number is the entry's: nothing here to translate.
		kimai: `Kimai ${entry.kimai_id}`,
		company: name_company ? entry.company || "" : "",
		date: entry.date,
		day: day_text(entry.date, locale),
		duration: clock(entry.hours),
		description: entry.description || "",
		user: part_view(entry.user),
		customer: part_view(entry.customer),
		project: part_view(entry.project),
		activity: part_view(entry.activity),
		state: entry.state,
		state_text: unmapped ? __("Unmapped") : __("Mapped"),
		state_tone: unmapped ? "orange" : "green",
		missing,
		missing_text: missing.map((kind) => MISSING[kind]()).join(" · "),
		kimai_value: kimai_name ? __("Kimai: “{0}”", [kimai_name]) : "",
		can_map: unmapped && missing.length > 0,
		mark,
		...(MARKS[mark] ? MARKS[mark]() : NO_MARK),
		stale: entry.stale,
		stale_text: entry.stale ? __("Outdated") : "",
	};
}

// The entries of the list under their days, in the order they come, each day with the server's total of all its
// matching entries, those on a later page included.
export function day_groups(list, { export_mark, locale, numbers, name_company }) {
	if (!list) return [];
	const totals = new Map(list.days.map((day) => [day.date, day]));
	const groups = new Map();
	for (const entry of list.entries) {
		if (!groups.has(entry.date)) {
			const total = totals.get(entry.date);
			groups.set(entry.date, {
				date: entry.date,
				label: day_text(entry.date, locale),
				total: total ? hours_text(total.hours, numbers) : "",
				rows: [],
			});
		}
		groups.get(entry.date).rows.push(entry_row(entry, { export_mark, locale, name_company }));
	}
	return [...groups.values()];
}

// The columns of the grid from 768 pixels; below it the list has none. With the export mark switched off its column
// is left out. From 1200 pixels the least widths, the gaps and the padding of a row (EntryRow.vue) fit a page
// element of 1200 pixels beside a scroll bar of up to 15, so the list never scrolls sideways; with more room the
// columns grow to their full width first ("beim nächsten Abruf" is whole in 144), and the project takes the rest.
export function columns(layout, export_mark) {
	if (layout === "tablet") {
		return [
			{ key: "date", label: __("Date"), width: "72px", numeric: false },
			{ key: "entry", label: __("Entry"), width: "minmax(0, 1fr)", numeric: false },
			{ key: "duration", label: __("Duration"), width: "56px", numeric: true },
			{ key: "state", label: __("State"), width: "160px", numeric: false },
			{ key: "timesheet", label: __("Timesheet"), width: "44px", numeric: false },
		];
	}
	if (layout !== "desktop") return [];
	const all = [
		{ key: "date", label: __("Date"), width: "72px", numeric: false },
		{ key: "user", label: __("Person"), width: "minmax(88px, 112px)", numeric: false },
		{ key: "customer", label: __("Customer"), width: "minmax(120px, 144px)", numeric: false },
		{ key: "project", label: __("Project"), width: "minmax(130px, 1fr)", numeric: false },
		{ key: "activity", label: __("Activity"), width: "minmax(100px, 120px)", numeric: false },
		{ key: "duration", label: __("Duration"), width: "minmax(48px, 56px)", numeric: true },
		{ key: "mapping", label: __("Mapping"), width: "minmax(136px, 144px)", numeric: false },
		{ key: "mark", label: __("Export mark"), width: "minmax(112px, 144px)", numeric: false },
		{ key: "timesheet", label: __("Timesheet"), width: "124px", numeric: false },
		{ key: "action", label: __("Action"), width: "80px", numeric: false },
	];
	return export_mark ? all : all.filter((column) => column.key !== "mark");
}

// The columns as the value of grid-template-columns, shared by the head and every row.
export function grid_template(shown) {
	return shown.map((column) => column.width).join(" ");
}

// The server's total for the state the list is filtered by, or null while the totals at hand count another number of
// entries than the list: they are then those of the period or the customer before, whose overview stays until the new
// one is read.
function total_of(overview, list, route) {
	const total = overview && overview.totals ? overview.totals[route.state] : null;
	return total && total.entries === list.total ? total : null;
}

// The head of the list: how many entries the view holds, their hours, and the state and the customer it is
// filtered by. The count is that of the list; the hours are the server's total for the state, which follows the
// period and the customer as the list does.
export function list_summary(overview, list, route, numbers) {
	if (!list) return "";
	const total = total_of(overview, list, route);
	const listed = ((overview && overview.customers) || []).find((customer) => customer.customer === route.customer);
	const customer = route.customer === NO_CUSTOMER ? __("Without customer") : listed ? listed.label : route.customer;
	return [
		entries_text(list.total, numbers),
		total ? hours_text(total.hours, numbers) : "",
		route.state === "all" ? "" : tile_label(route.state),
		customer || "",
	]
		.filter(Boolean)
		.join(" · ");
}

export function more_label(list, numbers) {
	return __("Load more ({0} left)", [count_text(list.remaining, numbers)]);
}

// The foot of the list: how many of its entries are shown, and the hours of all of them, those not loaded yet
// included. Like those of the head they are the server's total for the state; nothing is summed here.
export function list_footer(overview, list, route, numbers) {
	if (!list || !list.entries.length) return null;
	const total = total_of(overview, list, route);
	return {
		shown: __("{0} of {1} entries shown", [count_text(list.entries.length, numbers), count_text(list.total, numbers)]),
		total: total
			? {
					label: __("Total of all entries · {0}", [count_text(total.entries, numbers)]),
					hours: hours_text(total.hours, numbers),
					clock: clock(total.hours),
				}
			: null,
	};
}

// The notice above the list while entries of the period and the customer are unmapped: how many, and what they
// miss. It is left out where the list shows only those already.
export function unmapped_notice(overview, route) {
	const count = (overview && overview.totals && overview.totals.unmapped && overview.totals.unmapped.entries) || 0;
	if (!count || route.state === "unmapped") return null;
	const reasons = KINDS.filter((kind) => overview.missing && overview.missing[kind] > 0)
		.map((kind) => MISSING[kind]())
		.join(", ");
	return {
		text:
			count === 1
				? __("1 entry is not mapped: {0}", [reasons])
				: __("{0} entries are not mapped: {1}", [count, reasons]),
	};
}

// The line under the filter of the pending marks, which says what happens to them.
export function pending_note(overview, route) {
	if (route.state !== "mark_pending" || !(overview && overview.export_mark)) return "";
	return __("Saved as a Timesheet; the mark in Kimai is retried with the next fetch.");
}

// What a list without entries says: under "unmapped" that is good news; under another filter it offers to lift
// the filters; without one there is nothing to lift.
export function empty_list(route) {
	if (route.state === "unmapped") return { text: __("Everything here is mapped."), positive: true, reset: true };
	if (has_filters(route)) return { text: __("No entry matches the filters."), positive: false, reset: true };
	return { text: __("No entries in this period."), positive: false, reset: false };
}
