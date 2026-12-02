import { describe, expect, test } from "bun:test";
import CustomerList from "../../public/js/billing/components/CustomerList.vue";
import InvoicePreview from "../../public/js/billing/components/InvoicePreview.vue";
import OptionsBar from "../../public/js/billing/components/OptionsBar.vue";
import SummaryBar from "../../public/js/billing/components/SummaryBar.vue";
import { UNASSIGNED } from "../../public/js/billing/route.js";
import { fake_store, render } from "./render.js";

// The components on the extended server contract, rendered with invented data: the reasons a customer is blocked,
// the unreadable Timesheets, the answer's currency and the selection of the entries without a customer.
const OVERVIEW = {
	customers: [
		{
			customer: "Muster GmbH",
			status: "blocked",
			amount: "1250.5",
			duration: { billed_hours_display: "10.0" },
			counts: { entries: 4, unmapped: 1 },
			blocks: { conflict: 2, unreadable: 1 },
		},
	],
	unassigned: { entries: 3, recorded_hours_display: "2.5", recorded_text: "2:30" },
	unassigned_counts: { unmapped: 2, conflict: 1, excluded: 0, unreadable: 0 },
	unreadable: [{ timesheet: "TS-2026-0042", customer: "Muster GmbH", reason: "several_time_logs" }],
	totals: { unreadable: 2 },
	currency: { code: "CHF", symbol: "Fr.", symbol_on_right: false, precision: 2, number_format: "#,###.##" },
};

const UNASSIGNED_ROUTE = { period: { month: "2026-11" }, customer: UNASSIGNED, tab: "entries", filter: "all", rule: "none", grouping: "project" };

describe("CustomerList on the extended overview", () => {
	test("every reason of a block as text, the pinned entry's reasons, the amount in the overview's currency", async () => {
		const html = await render(CustomerList, { store: fake_store({ overview: OVERVIEW }), props: { layout: "desktop" } });
		expect(html).toContain("Blocked: 1 unmapped · 2 on a project of another customer · 1 unreadable");
		expect(html).toContain("2 without a customer mapping · 1 on a project of another customer");
		expect(html).toContain("Fr. 1,250.50");
	});

	test("the unreadable Timesheets as a notice with links to their forms", async () => {
		const html = await render(CustomerList, { store: fake_store({ overview: OVERVIEW }) });
		expect(html).toContain('role="note"');
		expect(html).toContain("2 Timesheets cannot be read and are not billed.");
		expect(html).toContain('<a href="/app/timesheet/TS-2026-0042">TS-2026-0042</a>');
		expect(html).toContain("The Timesheet has more than one time log.");
		expect(html).toContain("1 more are not listed.");
	});

	test("the pinned entry is the selected option while its entries are open", async () => {
		const html = await render(CustomerList, { store: fake_store({ overview: OVERVIEW, route: UNASSIGNED_ROUTE }) });
		expect(html).toMatch(/role="option" aria-selected="true"[^>]*stempelwerk-billing__customer-row--pinned/);
	});
});

describe("the entries without a customer have no options, preview or draft", () => {
	const state = { route: UNASSIGNED_ROUTE, entries: { customer: null, entries: [], left_out: [] }, preview: null, draft: null, selection: [] };

	test.each([
		["OptionsBar", OptionsBar],
		["InvoicePreview", InvoicePreview],
		["SummaryBar", SummaryBar],
	])("%s renders nothing", async (name, component) => {
		const html = await render(component, { store: fake_store(state), props: { layout: "tablet" } });
		expect(html).toMatch(/^<!--(v-if)?-->$/);
	});
});
