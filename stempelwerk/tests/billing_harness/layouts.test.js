import { describe, expect, test } from "bun:test";
import { defineComponent, h } from "vue";
import DesktopLayout from "../../public/js/billing/layouts/DesktopLayout.vue";
import MobileLayout from "../../public/js/billing/layouts/MobileLayout.vue";
import TabletLayout from "../../public/js/billing/layouts/TabletLayout.vue";
import { fake_store, render } from "./render.js";

// The three layouts take the same regions as named slots; each region here is a marker, so a test sees which
// regions a layout shows in a state and where, without the components themselves.
const REGIONS = ["toolbar", "states", "customers", "options", "entries", "preview", "summary"];

function arranged(Layout, props) {
	const slots = Object.fromEntries(REGIONS.map((name) => [name, () => h("i", `[${name}]`)]));
	return defineComponent({ render: () => h(Layout, props, slots) });
}

const OVERVIEW = {
	customers: [{ customer: "Musterbau GmbH", status: "ready", counts: { entries: 18 } }],
	totals: {
		duration: { billed_hours_display: "42.5" },
		amount: "3825.00",
		customers: { ready: 7, blocked: 2, nothing_open: 5 },
		unmapped: 3,
	},
};

function store_with(route = {}, state = {}) {
	const base = { period: { month: "2026-11" }, customer: null, tab: "entries", filter: "all", rule: "none", grouping: "project" };
	return fake_store({ route: { ...base, ...route }, overview: OVERVIEW, ...state });
}

function show(Layout, { route, ready = true, state } = {}) {
	return render(arranged(Layout, { layout: Layout === MobileLayout ? "mobile" : "x", ready }), {
		store: store_with(route, state),
	});
}

const count = (html, pattern) => (html.match(pattern) || []).length;

describe("MobileLayout", () => {
	test("level one: the customers with the toolbar and the place of the batch, no customer's work", async () => {
		const html = await show(MobileLayout);
		expect(html).toContain('data-level="customers"');
		expect(html).toContain("[toolbar]");
		expect(html).toContain("[customers]");
		expect(html).toContain('data-component="BatchDialog"');
		expect(html).not.toContain("[entries]");
		expect(html).not.toContain("[summary]");
		expect(html).not.toContain("Back to the customers");
	});

	test("level two: back with a label, the customer as heading, the tabs and the summary", async () => {
		const html = await show(MobileLayout, { route: { customer: "Musterbau GmbH" } });
		expect(html).toContain('data-level="customer"');
		expect(html).not.toContain("[customers]");
		expect(html).toMatch(/<button[^>]*aria-label="Back to the customers"[^>]*>[\s\S]*?Customers[\s\S]*?<\/button>/);
		expect(html).toMatch(/<h2[^>]*tabindex="-1"[^>]*>Musterbau GmbH<\/h2>/);
		expect(html).toContain('role="tablist"');
		expect(html).toMatch(/role="tab"[^>]*aria-selected="true"[^>]*>\s*Entries \(18\)/);
		expect(html).toMatch(/role="tabpanel"[^>]*aria-labelledby="stempelwerk-billing-tab-entries"/);
		expect(html).toContain("[options]");
		expect(html).toContain("[entries]");
		expect(html).not.toContain("[preview]");
		expect(html).toContain("[summary]");
	});

	test("the preview tab shows the preview instead of the entries", async () => {
		const html = await show(MobileLayout, { route: { customer: "Musterbau GmbH", tab: "preview" } });
		expect(html).toContain("[preview]");
		expect(html).not.toContain("[entries]");
	});

	test("a state of the whole page takes the place of the customers", async () => {
		const html = await show(MobileLayout, { ready: false });
		expect(html).toContain("[toolbar]");
		expect(html).toContain("[states]");
		expect(html).not.toContain("[customers]");
	});
});

describe("TabletLayout", () => {
	test("two columns: the customer list beside the detail with its tabs and the sticky summary", async () => {
		const html = await show(TabletLayout, { route: { customer: "Musterbau GmbH" } });
		expect(html).toMatch(/<nav[^>]*aria-label="Customers"[^>]*>[\s\S]*\[customers\]/);
		expect(html).toMatch(/<section[^>]*aria-label="Musterbau GmbH"/);
		expect(html).toMatch(/<h2[^>]*>Musterbau GmbH<\/h2>/);
		expect(html).toContain('role="tablist"');
		expect(count(html, /role="tab"/g)).toBe(2);
		expect(html).toMatch(/aria-controls="stempelwerk-billing-tabpanel"/);
		expect(html).toContain("[options]");
		expect(html).toContain("[entries]");
		expect(html).toContain("[summary]");
		expect(html).toContain('data-component="BatchDialog"');
	});

	test("without a customer the detail asks for one", async () => {
		const html = await show(TabletLayout);
		expect(html).toContain("[customers]");
		expect(html).toContain("Choose a customer from the list.");
		expect(html).not.toContain('role="tablist"');
		expect(html).not.toContain("[summary]");
	});

	test("the preview tab shows the preview", async () => {
		const html = await show(TabletLayout, { route: { customer: "Musterbau GmbH", tab: "preview" } });
		expect(html).toContain("[preview]");
		expect(html).not.toContain("[entries]");
	});

	test("a state of the whole page takes the place of both columns", async () => {
		const html = await show(TabletLayout, { ready: false });
		expect(html).toContain("[states]");
		expect(html).not.toContain("[customers]");
	});
});

describe("DesktopLayout", () => {
	test("three columns with landmarks, all regions at once, no tabs", async () => {
		const html = await show(DesktopLayout, { route: { customer: "Musterbau GmbH" } });
		expect(html).toMatch(/<nav[^>]*aria-label="Customers"/);
		expect(html).toMatch(/<section[^>]*aria-label="Entries"/);
		expect(html).toMatch(/<aside[^>]*aria-label="Preview"/);
		for (const region of ["toolbar", "customers", "options", "entries", "preview", "summary"]) {
			expect(html).toContain(`[${region}]`);
		}
		expect(html).not.toContain('role="tablist"');
		expect(html).toContain("grid-template-columns:304px 1px minmax(520px, 1fr) 1px 400px");
		expect(html).toContain('data-component="BatchDialog"');
	});

	test("two operable separators with their values", async () => {
		const html = await show(DesktopLayout, { route: { customer: "Musterbau GmbH" } });
		expect(count(html, /role="separator"/g)).toBe(2);
		expect(count(html, /aria-orientation="vertical"/g)).toBe(2);
		expect(html).toMatch(
			/role="separator"[^>]*aria-label="Resize the customer list"[^>]*aria-valuenow="304"[^>]*aria-valuemin="256"[^>]*aria-valuemax="400"/
		);
		expect(html).toMatch(/role="separator"[^>]*aria-label="Resize the preview"[^>]*aria-valuenow="400"/);
		expect(count(html, /role="separator"[^>]*tabindex="0"/g)).toBe(2);
	});

	test("the key figures are filters, the route's one pressed", async () => {
		const html = await show(DesktopLayout, { route: { filter: "blocked" } });
		expect(html).toMatch(/role="group"[^>]*aria-label="Key figures"/);
		expect(count(html, /aria-pressed="true"/g)).toBe(1);
		expect(html).toMatch(/aria-pressed="true"[^>]*>[\s\S]*?Blocked[\s\S]*?2/);
		expect(html).toContain("42.50 h");
		expect(html).toContain("Choose a customer from the list.");
		expect(html).not.toContain("[summary]");
	});

	test("a state of the whole page takes the place of the columns and the figures", async () => {
		const html = await show(DesktopLayout, { ready: false });
		expect(html).toContain("[states]");
		expect(html).not.toContain('role="separator"');
		expect(html).not.toContain("Key figures");
	});
});
