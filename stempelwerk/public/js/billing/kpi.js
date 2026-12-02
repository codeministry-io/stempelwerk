// The key figures above the three columns (design.md, "Seitenkopf und Kennzahlen"): open hours, net amount, ready,
// blocked, nothing open and unmapped, each also a filter of the customer list. Every figure is the server's own
// total from the overview answer (stempelwerk.billing.preview.overview_as_json); the page formats it and adds
// nothing up, so the bar and the invoice can never disagree. A figure the answer lacks stays empty, never zero.

import { currency_text, decimal_text, hours_text } from "./format.js";
import { next_filter } from "./customer_list.js";

function count_text(value, numbers) {
	return Number.isInteger(value) ? decimal_text(String(value), 0, numbers) : "";
}

export function kpi_figures(overview, filter, numbers) {
	const totals = overview && overview.totals;
	if (!totals) return [];
	const customers = totals.customers || {};
	const duration = totals.duration || {};
	const figures = [
		// The two sums narrow nothing down: they are plain figures, never shown pressed (a filter "all" would make
		// them look pressed whenever the list shows all customers, which is most of the time).
		{ key: "hours", label: __("Open hours"), value: hours_text(duration.billed_hours_display, numbers), filter: null },
		{ key: "amount", label: __("Net amount"), value: currency_text(totals.amount, numbers), filter: null },
		{ key: "ready", label: __("Ready"), value: count_text(customers.ready, numbers), filter: "ready" },
		{ key: "blocked", label: __("Blocked"), value: count_text(customers.blocked, numbers), filter: "blocked" },
		{
			key: "nothing_open",
			label: __("Nothing open"),
			value: count_text(customers.nothing_open, numbers),
			filter: "nothing_open",
		},
		{ key: "unmapped", label: __("Unmapped"), value: count_text(totals.unmapped, numbers), filter: "unassigned" },
	];
	return figures.map((figure) => ({ ...figure, active: Boolean(figure.filter) && figure.filter === filter }));
}

// The filter a figure sets: a status figure toggles its own as the chips of the list do; a sum sets none.
export function kpi_filter(current, figure) {
	return figure.filter ? next_filter(current, figure.filter) : current;
}
