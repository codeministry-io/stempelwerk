import { describe, expect, test } from "bun:test";
import path from "node:path";
import { defineComponent, h } from "vue";
import Import from "../../public/js/import/Import.vue";
import States from "../../public/js/import/components/States.vue";
import DesktopLayout from "../../public/js/import/layouts/DesktopLayout.vue";
import MobileLayout from "../../public/js/import/layouts/MobileLayout.vue";
import TabletLayout from "../../public/js/import/layouts/TabletLayout.vue";
import { COMPANIES, FETCH_THREE, LIST, OVERVIEW, OVERVIEW_EMPTY, OVERVIEW_WITHOUT_MARK, SETUP_MISSING, SETUP_NONE, SETUP_READY, SETUP_THREE } from "./fixtures.js";
import { count_of, fake_store, render, text_of } from "./render.js";

const ROUTE = { period: { month: "2026-12" }, customer: null, state: "all", company: null };
const LAYOUTS = { mobile: MobileLayout, tablet: TabletLayout, desktop: DesktopLayout };
const EVERYTHING = ["period", "company", "filter", "fetch", "totals"];

// The three layouts take the same regions as named slots; each region here is a marker, so a test sees which
// regions a layout shows in a state and in which order, without the components themselves.
const REGIONS = ["period", "company", "filter", "fetch", "help", "totals", "states", "entries"];

function arranged(name, props = {}, state = {}) {
	const slots = Object.fromEntries(REGIONS.map((region) => [region, () => h("i", `[${region}]`)]));
	const component = defineComponent({ render: () => h(LAYOUTS[name], { layout: name, ready: true, keeps: EVERYTHING, ...props }, slots) });
	return render(component, { store: fake_store(state) });
}

function order(html) {
	return [...html.matchAll(/\[(\w+)\]/g)].map((match) => match[1]);
}

describe("the three layouts", () => {
	test.each(Object.keys(LAYOUTS).map((name) => [name]))("%p is one column with every region once", async (name) => {
		const html = await arranged(name);
		expect(order(html).sort()).toEqual([...REGIONS].sort());
		expect(html).toContain(`stempelwerk-import__${name}`);
		expect(html).toContain('aria-label="Period, customer and fetch"');
		expect(html).not.toContain("<nav");
		expect(html).not.toContain('role="tablist"');
	});

	test("below 768 pixels: the toolbar with period and customer sticks, the fetch scrolls, then totals, states, list", async () => {
		const html = await arranged("mobile");
		expect(order(html)).toEqual(["period", "company", "filter", "fetch", "help", "totals", "states", "entries"]);
		expect(html).toContain("stempelwerk-import__toolbar--sticky");
		expect(html.indexOf("[fetch]")).toBeGreaterThan(html.indexOf("</section>"));
	});

	test("from 768 pixels: period and customer, the fetch in the middle, the help at the right, in one toolbar", async () => {
		for (const name of ["tablet", "desktop"]) {
			const html = await arranged(name);
			expect(order(html)).toEqual(["period", "company", "filter", "fetch", "help", "totals", "states", "entries"]);
			expect(html).not.toContain("stempelwerk-import__toolbar--sticky");
			expect(html.indexOf("[help]")).toBeLessThan(html.indexOf("</section>"));
		}
	});

	test("from 768 to 1200 pixels the toolbar lifts the filters while one is set", async () => {
		const filtered = { route: { ...ROUTE, customer: "CUST-0001" } };
		expect(text_of(await arranged("tablet", {}, filtered))).toContain("Reset filters");
		expect(text_of(await arranged("tablet"))).not.toContain("Reset filters");
		expect(text_of(await arranged("desktop", {}, filtered))).not.toContain("Reset filters");
		expect(text_of(await arranged("mobile", {}, filtered))).not.toContain("Reset filters");
	});

	test.each(Object.keys(LAYOUTS).map((name) => [name]))("%p shows only the regions a state keeps", async (name) => {
		expect(order(await arranged(name, { ready: false, keeps: ["period", "fetch"] }))).toEqual(["period", "fetch", "help", "states"]);
		expect(order(await arranged(name, { ready: false, keeps: [] }))).toEqual(["states"]);
		expect(order(await arranged(name, { ready: false, keeps: EVERYTHING }))).toEqual([
			"period",
			"company",
			"filter",
			"fetch",
			"help",
			"totals",
			"states",
		]);
	});
});

function states(state = {}) {
	return render(States, { store: fake_store({ overview: OVERVIEW, setup: SETUP_READY, ...state }) });
}

describe("States", () => {
	test("says nothing while the page is ready or loads its own skeletons", async () => {
		expect(text_of(await states())).toBe("");
		expect(text_of(await states({ status: "loading", overview: null }))).toBe("");
	});

	test("an empty period is a card with a heading, a sentence and its two actions", async () => {
		const html = await states({ status: "empty", overview: OVERVIEW_EMPTY });
		expect(html).toContain('data-state="empty"');
		expect(html).toMatch(/<h2[^>]*tabindex="-1"[^>]*>No entries in December 2026<\/h2>/);
		expect(html).toMatch(/<button[^>]*btn-primary[^>]*>Fetch now<\/button>/);
		expect(html).toMatch(/<button[^>]*btn-default[^>]*>Previous month<\/button>/);
		expect(count_of(html, "btn-primary")).toBe(1);
	});

	test("a running fetch disables the action that would start another", async () => {
		const html = await states({ status: "empty", overview: OVERVIEW_EMPTY, fetching: true });
		expect(html).toMatch(/<button[^>]*disabled[^>]*>Fetch now<\/button>/);
	});

	test("not set up lists the problems and links to the settings", async () => {
		const html = await states({ status: "empty", overview: OVERVIEW_EMPTY, setup: SETUP_MISSING });
		expect(html).toContain('data-state="not_set_up"');
		expect(count_of(html, "<li")).toBe(4);
		expect(html).toMatch(/<a[^>]*href="\/desk\/kimai-connection"[^>]*>Open the Kimai connections<\/a>/);
	});

	test("without a connection the one action leads to a new one", async () => {
		const html = await states({ status: "empty", overview: OVERVIEW_EMPTY, setup: SETUP_NONE });
		expect(html).toMatch(/<a[^>]*btn-primary[^>]*href="\/desk\/kimai-connection\/new"[^>]*>Create a Kimai connection<\/a>/);
		expect(html).not.toContain("<li");
	});

	test("an error is an alert with the server's sentence and a retry", async () => {
		const html = await states({ status: "error", overview: null, error: "The database is busy." });
		expect(html).toContain('role="alert"');
		expect(text_of(html)).toBe("The import overview could not be loaded. The database is busy. Try again");
	});

	test("no access is the card alone", async () => {
		const html = await states({ status: "error", overview: null, error_type: "PermissionError", error: "No." });
		expect(html).toContain('data-state="forbidden"');
		expect(text_of(html)).toBe("You have no access to the import overview. Ask an administrator for a role that may open it.");
		expect(html).not.toContain("<button");
	});

	test("a failure above data that stays is an alert that never takes the primary action", async () => {
		const html = await states({ error: "Offline.", loaded_at: new Date(2026, 11, 2, 8, 12) });
		expect(html).toContain('role="alert"');
		expect(text_of(html)).toBe("The overview could not be updated. Offline. As of 08:12. Try again");
		expect(html).not.toContain("btn-primary");
	});

	test("the server's sentence is text, never markup", async () => {
		const html = await states({ status: "error", overview: null, error: "<img src=x onerror=alert(1)>" });
		expect(html).not.toContain("<img");
	});
});

function page(layout, state = {}) {
	const store = fake_store({ overview: OVERVIEW, list: LIST, setup: SETUP_READY, ...state });
	return render(Import, { store, props: { initial_layout: layout } });
}

describe("Import, the shell", () => {
	test("before the width is measured nothing is arranged, only the live region stands", async () => {
		const html = await page(null);
		expect(html).toMatch(/<p[^>]*role="status"[^>]*aria-live="polite"[^>]*aria-atomic="true"/);
		expect(html).not.toContain("stempelwerk-import__toolbar");
		expect(count_of(html, "aria-live=")).toBe(1);
	});

	test.each(["mobile", "tablet", "desktop"].map((name) => [name]))(
		"at the %p width it shows the period, the customer filter, the totals and the list, in this order",
		async (name) => {
			const html = await page(name);
			expect(html).toContain(`stempelwerk-import--${name}`);
			expect(html).toContain(`data-layout="${name}"`);
			const places = ["stempelwerk-import__period", "stempelwerk-import__filter", "stempelwerk-import__totals", "stempelwerk-import__list"].map(
				(piece) => html.indexOf(piece)
			);
			expect(places.every((place) => place > 0)).toBe(true);
			expect([...places].sort((a, b) => a - b)).toEqual(places);
			expect(count_of(html, "data-key=")).toBe(4);
			expect(count_of(html, "aria-live=")).toBe(1);
			expect(html).toContain("--stempelwerk-import-duration-short:120ms");
		}
	);

	test.each(["mobile", "tablet", "desktop"].map((name) => [name]))("at the %p width the company stands between period and customer, for a user who sees several", async (name) => {
		const html = await page(name, { setup: SETUP_THREE, connections: FETCH_THREE.connections });
		const places = ["stempelwerk-import__period", "stempelwerk-company", "stempelwerk-import__filter"].map((piece) => html.indexOf(piece));
		expect(places.every((place) => place > 0)).toBe(true);
		expect([...places].sort((a, b) => a - b)).toEqual(places);
		expect(html).toContain(">Company: All<");
		// Every entry names its company; with one chosen none does.
		expect(count_of(html.slice(html.indexOf("stempelwerk-import__list")), COMPANIES[0])).toBeGreaterThanOrEqual(4);
		expect(await page(name)).not.toContain("stempelwerk-company");
		expect(text_of(await page(name))).not.toContain(COMPANIES[0]);
	});

	test("below 768 pixels company and customer share a row of their own", async () => {
		expect(await page("mobile", { setup: SETUP_THREE, connections: FETCH_THREE.connections })).toContain("stempelwerk-import__choices--row");
		expect(await page("mobile")).not.toContain("stempelwerk-import__choices--row");
	});

	test("the period shown is the period of the route, with a step to either side", async () => {
		const html = await page("desktop");
		expect(html).toContain('aria-label="Previous month"');
		expect(html).toContain('aria-label="Next month"');
		expect(html).toMatch(/aria-haspopup="dialog"[^>]*>December 2026<\/button>/);
	});

	test.each(["mobile", "tablet", "desktop"].map((name) => [name]))(
		"at the %p width nothing of the mark is on the page while the export mark is off",
		async (name) => {
			const text = text_of(await page(name, { overview: OVERVIEW_WITHOUT_MARK }));
			expect(text).not.toContain("Mark");
			expect(text).not.toContain("Pending");
			expect(text).not.toContain("Export mark");
		}
	);

	test("an empty period keeps toolbar and totals and shows the card instead of the list", async () => {
		const html = await page("desktop", { status: "empty", overview: OVERVIEW_EMPTY, list: { ...LIST, entries: [], days: [], total: 0 } });
		expect(html).toContain("stempelwerk-import__totals");
		expect(html).toContain('data-state="empty"');
		expect(html).not.toContain("stempelwerk-import__list");
	});

	test("no access leaves the card alone on the page", async () => {
		const html = await page("tablet", { status: "error", overview: null, list: null, error_type: "PermissionError" });
		expect(html).toContain('data-state="forbidden"');
		for (const piece of ["__period", "__filter", "__totals", "__list"]) expect(html).not.toContain(`stempelwerk-import${piece}`);
	});

	test("while loading the page is busy and its regions stand in their final shape", async () => {
		const html = await page("mobile", { status: "loading", loading: true, overview: null, list: null, list_loading: true });
		expect(html).toMatch(/class="stempelwerk-import[^"]*"[^>]*aria-busy="true"/);
		expect(count_of(html, "stempelwerk-import__tile-label")).toBe(5);
		expect(count_of(html, "stempelwerk-import__skeleton-row")).toBe(6);
	});

	test("what the store announces is the text of the live region", async () => {
		expect(await page("mobile", { announcement: "2 more entries loaded." })).toMatch(/aria-live="polite"[^>]*>\s*2 more entries loaded\.\s*</);
	});
});

// The desk defines --primary once, as the dark ink of its light theme, and keeps it in the dark theme, where a ring
// or a border in it cannot be told from the page. What marks the focus and what is pressed therefore takes an
// accent of the page that follows the theme: the desk's primary in light, the desk's strongest ink in dark.
describe("the accent of the focus ring and of what is pressed", () => {
	const SOURCE = path.resolve(import.meta.dir, "../../public/js/import");
	const read = (name) => Bun.file(path.join(SOURCE, name)).text();

	test("is defined once, per theme, from the desk's own properties", async () => {
		const css = (await read("Import.vue")).replace(/\/\*[\s\S]*?\*\//g, "");
		expect(css).toMatch(/\.stempelwerk-import \{[^}]*--stempelwerk-import-accent: var\(--primary\);/);
		expect(css).toMatch(/\[data-theme="dark"\] \.stempelwerk-import \{\s*--stempelwerk-import-accent: var\(--ink-gray-9, var\(--text-color\)\);\s*\}/);
		expect(css).toContain("outline: 2px solid var(--stempelwerk-import-accent);");
		expect(css).not.toMatch(/#[0-9a-f]{3,8}\b/i);
	});

	test("nothing of the page takes the desk's primary directly", async () => {
		const files = [...new Bun.Glob("**/*.vue").scanSync(SOURCE)].sort();
		expect(files.length).toBeGreaterThan(10);
		for (const name of files) {
			const uses = (await read(name)).split("var(--primary)").length - 1;
			expect([name, uses]).toEqual([name, name === "Import.vue" ? 1 : 0]);
		}
	});
});

// The desk colours the dot of a bare .indicator in dark with the dark background of a pill, which all but vanishes
// on the dark page. Every colour a dot of the page can take keeps the light theme's choice in both themes.
describe("the dots of the page", () => {
	test("every colour the fetch status and the rows can take keeps its contrast in the dark theme", async () => {
		const css = (await Bun.file(path.resolve(import.meta.dir, "../../public/js/import/Import.vue")).text()).replace(/\/\*[\s\S]*?\*\//g, "");
		for (const colour of ["green", "orange", "gray", "red", "blue"]) {
			expect(css).toContain(`html .stempelwerk-import .indicator.${colour}::before {\n\tbackground: var(--text-on-${colour});\n}`);
		}
	});
});
