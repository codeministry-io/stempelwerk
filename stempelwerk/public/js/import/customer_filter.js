// The decisions of the customer filter that need no page: which options its listbox holds, what its button says
// and where the arrow keys move. CustomerFilter.vue only binds them to its markup.
//
// The options come from the overview answer (stempelwerk/api_contract.py, Overview): `customers` and
// `without_customer` follow the period alone, so the list stays whole while one customer is chosen.

import { entries_text, hours_text } from "./format.js";
import { NO_CUSTOMER } from "./route.js";

function detail(total, numbers) {
	return `${entries_text(total.entries, numbers)} · ${hours_text(total.hours, numbers)}`;
}

function matches(customer, needle) {
	return !needle || `${customer.label}\n${customer.customer}`.toLowerCase().includes(needle);
}

// The options of the listbox: all customers, pinned below it the entries without a customer while there are any,
// then the customers of the period as the server orders them, narrowed by the search. The option of the route is
// the selected one; a chosen customer with nothing in the period is listed all the same, so the list never shows
// a filter it does not hold.
export function customer_options(overview, route, search, numbers) {
	const answer = overview || {};
	const customers = answer.customers || [];
	const without = answer.without_customer || { entries: 0, hours: 0 };
	const chosen = route.customer;
	const needle = typeof search === "string" ? search.trim().toLowerCase() : "";
	const options = [{ kind: "all", value: null, label: __("All customers"), detail: "", tone: null, open: "" }];
	if (without.entries > 0 || chosen === NO_CUSTOMER) {
		options.push({
			kind: "none",
			value: NO_CUSTOMER,
			label: __("Without customer ({0})", [without.entries]),
			detail: without.entries > 0 ? detail(without, numbers) : "",
			tone: "orange",
			open: "",
		});
	}
	for (const customer of customers.filter((each) => matches(each, needle))) {
		options.push({
			kind: "customer",
			value: customer.customer,
			label: customer.label,
			detail: detail(customer, numbers),
			tone: customer.unmapped > 0 ? "orange" : null,
			open: customer.unmapped > 0 ? __("{0} open", [customer.unmapped]) : "",
		});
	}
	if (chosen && chosen !== NO_CUSTOMER && !customers.some((customer) => customer.customer === chosen)) {
		options.push({
			kind: "customer",
			value: chosen,
			label: chosen,
			detail: detail({ entries: 0, hours: 0 }, numbers),
			tone: null,
			open: "",
		});
	}
	return options.map((option) => ({ ...option, selected: option.value === chosen }));
}

export function selected_index(options) {
	return options.findIndex((option) => option.selected);
}

// What the button of the filter says and whether a customer is chosen: below 768 pixels a chip with the customer
// alone, wider with what it filters in front.
export function filter_label(overview, route, layout) {
	const chosen = route.customer;
	const listed = ((overview && overview.customers) || []).find((customer) => customer.customer === chosen);
	const name = chosen === NO_CUSTOMER ? __("Without customer") : listed ? listed.label : chosen;
	if (layout === "mobile") return { text: chosen ? name : __("All customers"), active: Boolean(chosen) };
	return { text: __("Customer: {0}", [chosen ? name : __("All")]), active: Boolean(chosen) };
}

// The index ↑, ↓, Home and End move to among `count` items from `index` (-1 for none), or null for another key.
export function move_focus(key, index, count) {
	if (!count) return null;
	if (key === "ArrowDown") return Math.min(index + 1, count - 1);
	if (key === "ArrowUp") return index < 0 ? count - 1 : Math.max(index - 1, 0);
	if (key === "Home") return 0;
	if (key === "End") return count - 1;
	return null;
}
