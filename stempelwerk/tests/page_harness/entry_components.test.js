import { describe, expect, test } from "bun:test";
import { h } from "vue";
import EntryList from "../../public/js/import/components/EntryList.vue";
import EntryRow from "../../public/js/import/components/EntryRow.vue";
import { entry_row } from "../../public/js/import/entry_list.js";
import { COMPANY, ENTRIES, LIST, OVERVIEW, OVERVIEW_WITHOUT_MARK } from "./fixtures.js";
import { count_of, fake_store, render, text_of } from "./render.js";

const LAYOUTS = ["mobile", "tablet", "desktop"];
const ROUTE = { period: { month: "2026-12" }, customer: null, state: "all", company: null };
const [UNMAPPED, PENDING, STALE] = ENTRIES;
// The totals of the list: they count the entries it counts.
const TOTALS = { ...OVERVIEW, totals: { ...OVERVIEW.totals, all: { ...OVERVIEW.totals.all, entries: LIST.total } } };

function one(entry, layout, export_mark = true, name_company = false) {
	const row = entry_row(entry, { export_mark, locale: "de", name_company });
	return render(EntryRow, { props: { row, layout, export_mark } });
}

describe("EntryRow", () => {
	test.each(LAYOUTS.map((layout) => [layout]))("at the %p width it links to its Timesheet", async (layout) => {
		const html = await one(PENDING, layout);
		expect(html).toContain('href="/desk/timesheet/TS-2026-00047"');
		expect(html).toContain('data-key="TS-2026-00047"');
		expect(html).toContain('data-state="mapped"');
	});

	test.each(LAYOUTS.map((layout) => [layout]))(
		"at the %p width it shows person, customer, project, activity, duration and both states",
		async (layout) => {
			const text = text_of(await one(PENDING, layout));
			for (const piece of ["J. Brandt", "Beispiel AG", "Shop", "Entwicklung", "2:00", "Mapped"]) expect(text).toContain(piece);
			expect(text).toContain(layout === "desktop" ? "Pending with the next fetch" : "Mark pending");
		}
	);

	test("below 768 pixels: person and customer with the duration, project and activity, the state as text", async () => {
		const html = await one(PENDING, "mobile");
		expect(html.startsWith("<li")).toBe(true);
		expect(text_of(html)).toBe("J. Brandt · Beispiel AG 2:00 › Shop · Entwicklung Mapped · Mark pending");
		expect(html).not.toContain("<button");
	});

	test("among several companies it names its own: in the second line, and small below the customer from 1200 pixels", async () => {
		expect(text_of(await one(PENDING, "mobile", true, true))).toContain(`Shop · Entwicklung · ${COMPANY} Mapped`);
		expect(text_of(await one(PENDING, "tablet", true, true))).toContain(`Entwicklung · J. Brandt · ${COMPANY} 2:00`);
		const html = await one(PENDING, "desktop", true, true);
		expect(text_of(html)).toContain(`Beispiel AG ${COMPANY} Shop`);
		expect(count_of(html, 'role="gridcell"')).toBe(10);
	});

	test("below 768 pixels an unmapped row names what is missing, the Kimai value in italics, and offers to map", async () => {
		const html = await one(UNMAPPED, "mobile");
		expect(html).toContain("stempelwerk-import__entry--unmapped");
		expect(text_of(html)).toBe("M. Keller · Muster GmbH 1:15 › Website Relaunch (Kimai) · Konzeption Project missing · Mark set Map");
		expect(html).toContain("<i");
		expect(count_of(html, "<button")).toBe(1);
	});

	test("from 768 pixels a row of a grid with five cells: date, entry, duration, state, Timesheet", async () => {
		const html = await one(PENDING, "tablet");
		expect(html).toContain('role="row"');
		expect(count_of(html, 'role="gridcell"')).toBe(5);
		expect(text_of(html)).toBe("Mi 02.12. Beispiel AG · Shop Entwicklung · J. Brandt 2:00 Mapped Mark pending");
		expect(html).toContain('aria-label="Open Timesheet TS-2026-00047"');
	});

	test("from 768 pixels an unmapped row gets a third line with the Kimai value and the button", async () => {
		const html = await one(UNMAPPED, "tablet");
		expect(text_of(html)).toContain("Project missing · Kimai: “Website Relaunch” Map");
		expect(count_of(html, "<button")).toBe(1);
	});

	test("from 1200 pixels ten cells, the Timesheet by name with its Kimai entry", async () => {
		const html = await one(UNMAPPED, "desktop");
		expect(count_of(html, 'role="gridcell"')).toBe(10);
		expect(text_of(html)).toBe(
			"Mi 02.12. M. Keller Muster GmbH Website Relaunch Kimai Concept for the start page Konzeption 1:15 Unmapped Project missing Set TS-2026-00048 Kimai 4711 Map"
		);
	});

	test.each(LAYOUTS.map((layout) => [layout]))("at the %p width no text of the mark while the export mark is off", async (layout) => {
		const html = await one(PENDING, layout, false);
		const text = text_of(html);
		expect(text).not.toContain("Mark");
		expect(text).not.toContain("Pending");
		expect(text).not.toContain("next fetch");
		if (layout === "desktop") expect(count_of(html, 'role="gridcell"')).toBe(9);
	});

	// A line of a row is one line and ends in an ellipsis when its cell is too narrow; a pill at its end would be
	// the first thing cut. So from 768 pixels the pill stands below the line, as wide as its word.
	test.each([["tablet"], ["desktop"]])("at the %p width the pill of an outdated Timesheet stands on a line of its own", async (layout) => {
		const html = (await one(STALE, layout)).replace(/<!--[\s\S]*?-->/g, "");
		const pill = entry_row(STALE, { export_mark: true, locale: "de" }).stale_text;
		expect(html).toContain(`</span><span class="indicator-pill gray">${pill}</span></span>`);
		expect(count_of(html, pill)).toBe(1);
	});

	test("from 768 pixels a line that may be cut says itself whole in a title", async () => {
		const row = entry_row(UNMAPPED, { export_mark: true, locale: "de" });
		const tablet = await one(UNMAPPED, "tablet");
		expect(tablet).toContain(`<span class="stempelwerk-import__line" title="${[row.missing_text, row.kimai_value].filter(Boolean).join(" · ").replace(/"/g, "&quot;")}">`);
		const pending = entry_row(PENDING, { export_mark: true, locale: "de" });
		const desktop = await one(PENDING, "desktop");
		expect(pending.mark_hint).toBeTruthy();
		expect(desktop).toContain(`title="${pending.mark_hint}">${pending.mark_hint}</span>`);
	});

	test.each(LAYOUTS.map((layout) => [layout]))("at the %p width an outdated Timesheet carries the gray pill", async (layout) => {
		const html = await one(STALE, layout);
		expect(html).toContain("indicator-pill gray");
		expect(text_of(html)).toContain("Outdated");
		expect(await one(PENDING, layout)).not.toContain("indicator-pill gray");
	});

	test("a description is text, never markup", async () => {
		const html = await one(STALE, "desktop");
		expect(html).not.toContain("<b>with</b>");
		expect(html).toContain("&lt;b&gt;with&lt;/b&gt;");
	});

	test("the row has no checkbox and no menu", async () => {
		for (const layout of LAYOUTS) {
			const html = await one(UNMAPPED, layout);
			expect(html).not.toContain("checkbox");
			expect(html).not.toContain("aria-haspopup");
		}
	});
});

function list(layout, state = {}, slots = undefined) {
	const store = fake_store({ overview: TOTALS, list: LIST, ...state });
	return render(EntryList, { store, props: { layout }, slots });
}

describe("EntryList", () => {
	test.each(LAYOUTS.map((layout) => [layout]))("at the %p width it shows every entry and the head of the view", async (layout) => {
		const html = await list(layout);
		expect(count_of(html, "data-key=")).toBe(4);
		expect(text_of(html)).toContain("148 entries · 41.50 h");
		expect(html).toContain('aria-label="Imported entries"');
	});

	test("below 768 pixels the entries stand under their days with the sum of the day", async () => {
		const html = await list("mobile");
		expect(count_of(html, "<h3")).toBe(2);
		expect(text_of(html)).toContain("Wed 12/02 3.25 h");
		expect(text_of(html)).toContain("Tue 12/01 7.75 h");
		expect(html).not.toContain('role="grid"');
		expect(html.indexOf("Wed 12/02")).toBeLessThan(html.indexOf("Tue 12/01"));
	});

	test("from 768 pixels it is one grid with a head of columns", async () => {
		const tablet = await list("tablet");
		expect(tablet).toContain('role="grid"');
		expect(count_of(tablet, 'role="columnheader"')).toBe(5);
		expect(count_of(tablet, "<h3")).toBe(0);
		const desktop = await list("desktop");
		expect(count_of(desktop, 'role="columnheader"')).toBe(10);
		expect(count_of(await list("desktop", { overview: OVERVIEW_WITHOUT_MARK }), 'role="columnheader"')).toBe(9);
	});

	test("more entries are offered while there are more, and not while a page is on its way", async () => {
		const html = await list("tablet");
		expect(text_of(html)).toContain("Load more (48 left)");
		expect(await list("tablet", { loading_more: true })).toMatch(/<button[^>]*disabled[^>]*>Load more \(48 left\)/);
		// While the list is read again the next page would overtake that read, so it is not offered either.
		expect(await list("tablet", { list_loading: true })).toMatch(/<button[^>]*disabled[^>]*>Load more \(48 left\)/);
		expect(text_of(await list("tablet", { list: { ...LIST, more: false, remaining: 0 } }))).not.toContain("Load more");
	});

	test.each(LAYOUTS.map((layout) => [layout]))("at the %p width the foot says what is shown and the hours of all entries", async (layout) => {
		const text = text_of(await list(layout));
		expect(text).toContain(`Total of all entries · 148 ${layout === "mobile" ? "41.50 h" : "41:30"} 4 of 148 entries shown Load more (48 left)`);
		const all = text_of(await list(layout, { list: { ...LIST, total: 4, more: false, remaining: 0 } }));
		expect(all).toMatch(/4 of 4 entries shown$/);
	});

	test("the total stands in the columns of the grid, its hours under the duration", async () => {
		const html = await list("desktop");
		expect(html).toMatch(/<section[^>]*--stempelwerk-import-columns/);
		expect(html).toContain("--stempelwerk-import-total:5");
		expect(await list("tablet")).toContain("--stempelwerk-import-total:2");
	});

	test("the head says in which order the entries stand", async () => {
		for (const layout of LAYOUTS) expect(text_of(await list(layout))).toContain("148 entries · 41.50 h latest first");
	});

	test("there is no way to the first unmapped entry while none of them is among the rows shown", async () => {
		const mapped = { ...LIST, entries: LIST.entries.filter((entry) => entry.state === "mapped") };
		const text = text_of(await list("desktop", { list: mapped }));
		expect(text).not.toContain("Go to the first");
		expect(text).toContain("Show only these");
	});

	test("unmapped entries are pointed out above the list, with a way to show only them", async () => {
		const mobile = text_of(await list("mobile"));
		expect(mobile).toContain("3 entries are not mapped: Customer missing, Project missing, Activity missing, Person missing Show");
		const desktop = text_of(await list("desktop"));
		expect(desktop).toContain("Go to the first Show only these");
		expect(text_of(await list("desktop", { route: { ...ROUTE, state: "unmapped" } }))).not.toContain("are not mapped");
	});

	test("under the pending marks a line says they are caught up", async () => {
		const html = await list("mobile", { route: { ...ROUTE, state: "mark_pending" } });
		expect(text_of(html)).toContain("Saved as a Timesheet; the mark in Kimai is retried with the next fetch.");
	});

	test("the filters are lifted from the head of the list, except from 768 to 1200 pixels where the toolbar does it", async () => {
		const filtered = { route: { ...ROUTE, state: "mapped" } };
		expect(text_of(await list("mobile", filtered))).toContain("Reset filters");
		expect(text_of(await list("desktop", filtered))).toContain("Reset filters");
		expect(text_of(await list("tablet", filtered))).not.toContain("Reset filters");
		expect(text_of(await list("mobile"))).not.toContain("Reset filters");
	});

	test("before the first page it shows rows in their final shape, hidden from a screen reader, and says it loads", async () => {
		const html = await list("desktop", { list: null, list_loading: true });
		expect(html).toContain('aria-busy="true"');
		expect(html).toContain('aria-label="Loading the entries…"');
		expect(count_of(html, "stempelwerk-import__skeleton-row")).toBe(6);
		expect(count_of(html, "data-key=")).toBe(0);
	});

	test("a filter that matches nothing says so and offers to lift it, even from 768 pixels", async () => {
		const nothing = { ...LIST, total: 0, remaining: 0, more: false, entries: [], days: [] };
		const html = await list("tablet", { list: nothing, route: { ...ROUTE, state: "unmapped" } });
		expect(text_of(html)).toContain("Everything here is mapped. Reset filters");
		expect(html).not.toContain('role="grid"');
	});

	test("a page that could not be loaded says why, as an alert", async () => {
		const html = await list("mobile", { list_error: "The page could not be read." });
		expect(html).toMatch(/role="alert"[^>]*>The page could not be read\./);
	});

	test("the mapping form of the open entry has its place: a row below the entry, or once for the sheet", async () => {
		const slots = { mapping: ({ entry, kind }) => h("form", { "data-form": `${entry.timesheet}:${kind}` }) };
		const form = { timesheet: "TS-2026-00048", kind: "Project" };
		const desktop = await list("desktop", { form }, slots);
		expect(count_of(desktop, 'data-form="TS-2026-00048:Project"')).toBe(1);
		expect(desktop.indexOf('data-key="TS-2026-00048"')).toBeLessThan(desktop.indexOf("data-form="));
		expect(desktop.indexOf("data-form=")).toBeLessThan(desktop.indexOf('data-key="TS-2026-00047"'));
		expect(desktop).toContain("stempelwerk-import__form-row");
		const mobile = await list("mobile", { form }, slots);
		expect(count_of(mobile, 'data-form="TS-2026-00048:Project"')).toBe(1);
		expect(mobile).not.toContain("stempelwerk-import__form-row");
		expect(await list("desktop", {}, slots)).not.toContain("data-form=");
		expect(await list("desktop", { form })).not.toContain("stempelwerk-import__form-row");
	});
});
