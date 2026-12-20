import { describe, expect, test } from "bun:test";
import CustomerFilter from "../../public/js/import/components/CustomerFilter.vue";
import StateTotals from "../../public/js/import/components/StateTotals.vue";
import { OVERVIEW, OVERVIEW_EMPTY, OVERVIEW_WITHOUT_MARK } from "./fixtures.js";
import { count_of, fake_store, render, text_of } from "./render.js";

const LAYOUTS = ["mobile", "tablet", "desktop"];

function totals(layout, state = {}) {
	return render(StateTotals, { store: fake_store({ overview: OVERVIEW, ...state }), props: { layout } });
}

describe("StateTotals", () => {
	test("is one group of buttons, each a filter that says whether it is pressed", async () => {
		const html = await totals("desktop");
		expect(html).toContain('role="group"');
		expect(html).toContain('aria-label="Entries by state"');
		expect(count_of(html, "<button")).toBe(6);
		expect(count_of(html, 'aria-pressed="true"')).toBe(1);
		expect(count_of(html, 'aria-pressed="false"')).toBe(5);
		expect(html).toMatch(/data-state="all"[^>]*aria-pressed="true"|aria-pressed="true"[^>]*data-state="all"/);
	});

	test("below 768 pixels five tiles, from there six with the one for all", async () => {
		expect(count_of(await totals("mobile"), "<button")).toBe(5);
		expect(await totals("mobile")).not.toContain('data-state="all"');
		expect(count_of(await totals("tablet"), "<button")).toBe(6);
	});

	test.each(LAYOUTS.map((layout) => [layout]))("at the %p width no tile of the mark while the export mark is off", async (layout) => {
		const html = await totals(layout, { overview: OVERVIEW_WITHOUT_MARK });
		expect(html).not.toContain("mark_set");
		expect(html).not.toContain("mark_pending");
		expect(text_of(html)).not.toContain("Mark");
		expect(count_of(html, "<button")).toBe(layout === "mobile" ? 3 : 4);
	});

	test("the tiles stand in as many columns as their width has room for", async () => {
		expect(await totals("mobile")).toContain("--stempelwerk-import-tiles:2");
		expect(await totals("tablet")).toContain("--stempelwerk-import-tiles:3");
		expect(await totals("tablet", { overview: OVERVIEW_WITHOUT_MARK })).toContain("--stempelwerk-import-tiles:4");
		expect(await totals("desktop")).toContain("--stempelwerk-import-tiles:6");
	});

	test("the state of the route is the pressed tile", async () => {
		const html = await totals("tablet", { route: { period: { month: "2026-12" }, customer: null, state: "mark_pending" } });
		expect(html).toMatch(/<button[^>]*data-state="mark_pending"[^>]*aria-pressed="true"/);
	});

	test("every tile names its state as text beside its colour, with entries and hours", async () => {
		const text = text_of(await totals("tablet"));
		expect(text).toContain("Unmapped 3 entries · 2.25 h");
		expect(text).toContain("Mark pending 2 entries · 1.50 h");
		const html = await totals("desktop");
		expect(html).toContain("indicator orange");
		expect(html).toContain("indicator green");
		expect(html).toContain("indicator gray");
		expect(html).toContain('title="Mapped: 45 entries, 39.25 h"');
		expect(text_of(html)).toContain("Mapped 45 39.25 h");
	});

	test("an empty period keeps every tile with muted zeros", async () => {
		const html = await totals("desktop", { overview: OVERVIEW_EMPTY, status: "empty" });
		expect(count_of(html, "<button")).toBe(6);
		expect(count_of(html, "stempelwerk-import__tile--quiet")).toBe(6);
		expect(html).not.toContain("stempelwerk-import__tile--strong");
	});

	test("before the answer the tiles stand without numbers", async () => {
		const html = await totals("mobile", { overview: null, status: "loading" });
		expect(count_of(html, "<button")).toBe(5);
		expect(text_of(html)).toBe("Mapped Unmapped Mark set Mark pending Outdated");
	});
});

function filter(layout, state = {}) {
	return render(CustomerFilter, { store: fake_store({ overview: OVERVIEW, ...state }), props: { layout } });
}

const CHOSEN = { route: { period: { month: "2026-12" }, customer: "CUST-0001", state: "all" } };

describe("CustomerFilter", () => {
	test("is a button that opens a dialog, closed at first", async () => {
		const html = await filter("tablet");
		expect(html).toContain('aria-haspopup="dialog"');
		expect(html).toContain('aria-expanded="false"');
		expect(html).toContain(">Customer: All<");
		expect(html).toMatch(/role="dialog"[^>]*style="display:none;"|style="display:none;"[^>]*role="dialog"/);
	});

	test("below 768 pixels the dialog is a modal bottom sheet, from there a popover", async () => {
		const mobile = await filter("mobile");
		expect(mobile).toContain("stempelwerk-import__filter-sheet");
		expect(mobile).toContain('aria-modal="true"');
		expect(mobile).toContain(">All customers<");
		for (const layout of ["tablet", "desktop"]) {
			const html = await filter(layout);
			expect(html).toContain("stempelwerk-import__filter-popover");
			expect(html).not.toContain("aria-modal");
		}
	});

	test("holds a search field and a listbox with one selected option", async () => {
		const html = await filter("desktop");
		expect(html).toContain('type="search"');
		expect(html).toContain('aria-label="Search customers"');
		expect(html).toContain('role="listbox"');
		expect(count_of(html, 'role="option"')).toBe(5);
		expect(count_of(html, 'aria-selected="true"')).toBe(1);
		const text = text_of(html);
		expect(text).toContain("All customers Without customer (3) 3 entries · 1.25 h Beispiel AG 12 entries · 9.50 h");
		expect(text).toContain("Muster GmbH 33 entries · 30.75 h 2 open");
	});

	test("a chosen customer marks the button and, on the desktop, gets a button of its own to clear it", async () => {
		const desktop = await filter("desktop", CHOSEN);
		expect(desktop).toContain("stempelwerk-import__filter-trigger--active");
		expect(desktop).toContain(">Customer: Muster GmbH<");
		expect(desktop).toContain('aria-label="Clear the customer filter"');
		expect(await filter("tablet", CHOSEN)).not.toContain("Clear the customer filter");
		expect(await filter("mobile", CHOSEN)).not.toContain("Clear the customer filter");
		expect(await filter("desktop")).not.toContain("Clear the customer filter");
	});

	test("a name is text, never markup", async () => {
		const overview = { ...OVERVIEW, customers: [{ customer: "C", label: "<img src=x>", entries: 1, hours: 1, unmapped: 0 }] };
		const html = await filter("tablet", { overview });
		expect(html).not.toContain("<img");
		expect(html).toContain("&lt;img src=x&gt;");
	});
});
