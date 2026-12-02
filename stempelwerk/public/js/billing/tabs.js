// The tabs "Entries | Preview" below 1200 pixels, where the preview has no column of its own: which tab is shown
// comes from the route (route.js keeps it in the URL), and the keys move between the tabs as in the WAI-ARIA tabs
// pattern, with automatic activation. MobileLayout.vue and TabletLayout.vue bind the same list.

import { TABS } from "./route.js";

export const PANEL_ID = "stempelwerk-billing-tabpanel";

export function tab_id(name) {
	return `stempelwerk-billing-tab-${name}`;
}

// The tabs with their labels; the entries tab names the server's count of the customer's entries when it is known.
export function tab_list(route, count) {
	const labels = {
		entries: Number.isInteger(count) ? __("Entries ({0})", [count]) : __("Entries"),
		preview: __("Preview"),
	};
	return TABS.map((name) => ({ name, id: tab_id(name), label: labels[name], selected: route.tab === name }));
}

// The tab a key moves to, wrapping at either end, or null for a key the tablist does not handle.
export function tab_for_key(key, current) {
	const index = TABS.indexOf(current);
	const target = {
		ArrowRight: (index + 1) % TABS.length,
		ArrowLeft: (index + TABS.length - 1) % TABS.length,
		Home: 0,
		End: TABS.length - 1,
	}[key];
	return target === undefined ? null : TABS[target];
}

// The number of the customer's entries as the overview counts them, or null when the overview does not say.
export function entries_count(overview, customer) {
	const rows = (overview && overview.customers) || [];
	const row = rows.find((each) => each.customer === customer);
	const entries = row && row.counts && row.counts.entries;
	return Number.isInteger(entries) ? entries : null;
}
