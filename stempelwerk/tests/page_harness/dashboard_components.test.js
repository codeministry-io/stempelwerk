import { describe, expect, test } from "bun:test";
import path from "node:path";
import Dashboard from "../../public/js/dashboard/Dashboard.vue";
import { STORE_KEY, create_apis, create_store } from "../../public/js/dashboard/store.js";
import { DASHBOARD_SCENARIOS, TODAY, figure_of } from "./dashboard_fixtures.js";
import { period_text } from "../../public/js/import/route.js";
import { count_of, render, text_of } from "./render.js";

const SOURCE = path.resolve(import.meta.dir, "../../public/js/dashboard");
const never = () => new Promise(() => {});

// The dashboard as a scenario of the browser run shows it, drawn from the real store.
async function page(name, { layout = "desktop", change = () => {}, ...overrides } = {}) {
	const scenario = { ...DASHBOARD_SCENARIOS[name], ...overrides };
	const answer = (key, value) => {
		const failure = scenario.fail && scenario.fail[key];
		return Promise.resolve(failure ? { ok: false, error: failure } : { ok: true, value });
	};
	const make = () => ({
		setup_status: () => answer("setup_status", scenario.setup),
		fetch_status: () => answer("fetch_status", scenario.fetch),
		overview: ({ period }) => answer(figure_of(period_text(period)), scenario.overviews[figure_of(period_text(period))]),
	});
	const store = create_store({
		reactive: (value) => value,
		apis: scenario.hang ? { state: { setup_status: never, fetch_status: never } } : create_apis(make),
		today: () => TODAY,
		can_read: (doctype) => (doctype === "Kimai Mapping" ? scenario.can_read_mapping : scenario.can_read_fetch_log) !== false,
		can_create: () => scenario.can_create !== false,
		later: () => {},
		every: () => 1,
		stop_every: () => {},
	});
	const started = store.start();
	if (!scenario.hang) await started;
	change(store.state);
	return render(Dashboard, { provide: { [STORE_KEY]: store }, props: { initial_layout: layout } });
}

const links = (html) => [...html.matchAll(/<a [^>]*href="([^"]*)"/g)].map((match) => match[1].replace(/&amp;/g, "&"));
const TILE = "stempelwerk-dashboard__tile ";

describe("the dashboard", () => {
	test("shows the status and four tiles, each a link with its name, in one column of headings", async () => {
		const html = await page("dashboard_ready");
		expect(count_of(html, `<a class="${TILE}`)).toBe(4);
		expect(links(html).filter((href) => href.startsWith("/desk/stempelwerk-import"))).toEqual([
			"/desk/stempelwerk-import?period=2026-12",
			"/desk/stempelwerk-import?period=2026-12",
			"/desk/stempelwerk-import?period=2025-12-03..2026-12-02&state=unmapped",
			"/desk/stempelwerk-import?period=2025-12-03..2026-12-02&state=mark_pending",
		]);
		expect(html).toContain('aria-label="Unmapped: 7 entries. 12.50 h · last 12 months. Opens the import overview."');
		const text = text_of(html);
		expect(text).toContain("Fetched 2026-12-02 08:00 48 read · 2 unmapped Fetch log Fetch now");
		expect(text).toContain("Hours in December 1,034.50 h Previous month: 1,012.00 h");
		expect(text).toContain("Entries in December 640 4 customers");
		expect(html).toMatch(/<h2[^>]*>Status of the import<\/h2>/);
		expect(count_of(html, 'role="status"')).toBe(1);
		expect(html).not.toContain('role="alert"');
	});

	test("with the export mark off the fourth tile is the outdated entries", async () => {
		const html = await page("dashboard_no_mark");
		expect(links(html).at(-1)).toBe("/desk/stempelwerk-import?period=2025-12-03..2026-12-02&state=stale");
		expect(text_of(html)).toContain("Outdated 1 Submitted Timesheets that no longer match Kimai");
		expect(text_of(html)).not.toContain("Mark pending");
	});

	test("before its width is measured it draws nothing but the live region", async () => {
		const html = await page("dashboard_ready", { layout: null });
		expect(html).toContain('aria-live="polite"');
		expect(html).not.toContain("<a ");
	});

	test("while it loads the tiles are shapes without a number or a link, and the page is busy", async () => {
		const html = await page("dashboard_loading");
		expect(html).toMatch(/class="stempelwerk-dashboard[^"]*"[^>]*aria-busy="true"/);
		expect(count_of(html, TILE)).toBe(4);
		expect(links(html)).toEqual([]);
		expect(text_of(html)).not.toMatch(/\d/);
	});
});

describe("the first steps", () => {
	test("take the place of every tile while no fetch has ever run", async () => {
		const html = await page("dashboard_first_steps");
		expect(html).not.toContain(TILE);
		expect(html).not.toContain("Status of the import");
		expect(html).toMatch(/<h2[^>]*>Get started with Stempelwerk<\/h2>/);
		expect(count_of(html, 'class="stempelwerk-dashboard__step ')).toBe(3);
		expect(text_of(html)).toContain("The address of the Kimai server is missing.");
		expect(html).toMatch(/<a[^>]*btn-primary[^>]*href="\/desk\/stempelwerk-settings"[^>]*>Open the Stempelwerk Settings<\/a>/);
		expect(html).toMatch(/<button[^>]*disabled[^>]*>\s*Fetch now\s*<\/button>/);
		expect(links(html)).toEqual(["/desk/stempelwerk-settings", "/desk/stempelwerk-import?state=unmapped"]);
	});

	test("the first is done once the import is set up, and the fetch is the next one", async () => {
		const html = await page("dashboard_first_fetch");
		expect(count_of(html, 'aria-current="step"')).toBe(1);
		expect(text_of(html)).toContain("Set up the connection to Kimai Done");
		expect(html).toMatch(/<button(?![^>]*disabled)[^>]*btn-primary[^>]*>\s*Fetch now\s*<\/button>/);
		expect(html).not.toContain("/desk/stempelwerk-settings");
	});

	test("a fetch that did not start says why in its step", async () => {
		expect(text_of(await page("dashboard_first_fetch", { change: (state) => (state.fetch_error = "Not now.") }))).toContain("Not now.");
	});

	test("without the right to the settings or to new Timesheets there is a sentence instead of a button", async () => {
		const setup = { ...DASHBOARD_SCENARIOS.dashboard_first_steps.setup, can_open_settings: false };
		const html = await page("dashboard_first_steps", { setup, can_create: false });
		expect(links(html)).toEqual(["/desk/stempelwerk-import?state=unmapped"]);
		expect(html).not.toContain("<button");
		expect(text_of(html)).toContain("Ask an administrator to complete the Stempelwerk Settings.");
		expect(text_of(html)).toContain("You may not create Timesheets");
	});
});

describe("what a user may not do or see", () => {
	test("without the rights there is no way to the log or the settings, no fetch and no reason of a failure", async () => {
		const failed = DASHBOARD_SCENARIOS.dashboard_limited.fetch;
		const told = { ...failed, last_run: { ...failed.last_run, error: { code: "unreachable", message: "Kimai did not answer." } } };
		for (const fetch of [failed, told]) {
			const html = await page("dashboard_limited", { fetch });
			expect(links(html).filter((href) => !href.startsWith("/desk/stempelwerk-import?"))).toEqual([]);
			expect(html).not.toContain("<button");
			expect(text_of(html)).toContain("The last fetch failed.");
			expect(html).not.toContain("Kimai did not answer");
		}
		expect(text_of(await page("dashboard_ready", { fetch: told }))).toContain("The last fetch failed: Kimai did not answer.");
	});

	test("switched off, the way to the settings takes the place of the fetch", async () => {
		const html = await page("dashboard_off");
		expect(text_of(html)).toContain("Fetching from Kimai is switched off.");
		expect(html).toMatch(/<a[^>]*href="\/desk\/stempelwerk-settings"[^>]*>Open the Stempelwerk Settings<\/a>/);
		expect(html).not.toContain("<button");
		const asked = await page("dashboard_off", { setup: { ...DASHBOARD_SCENARIOS.dashboard_off.setup, can_open_settings: false } });
		expect(asked).not.toContain("/desk/stempelwerk-settings");
		expect(text_of(asked)).toContain("Ask an administrator to complete the Stempelwerk Settings.");
	});
});

describe("what could not be loaded", () => {
	test("stands once at the top with one way to try again, and no tile shows a zero for it", async () => {
		const html = await page("dashboard_partial");
		const text = text_of(html);
		expect(count_of(html, 'data-retry="all"')).toBe(1);
		expect(count_of(html, "Try again")).toBe(1);
		expect(html.indexOf("The database is busy.")).toBeLessThan(html.indexOf("Status of the import"));
		// Once as text, beside the sentence of the live region.
		expect(count_of(html, "The database is busy.")).toBe(2);
		expect(text).toContain("Hours in December 1,034.50 h Previous month: Not available");
		expect(text).toContain("Unmapped Not available");
		expect(count_of(html, `<a class="${TILE}`)).toBe(4);
		expect(html).not.toMatch(/tile-value[^>]*>\s*<span[^>]*>0</);
	});

	test("the server's sentence is text, never markup", async () => {
		const html = await page("dashboard_partial", { fail: { month: { message: "<img src=x onerror=alert(1)>", type: null } } });
		expect(html).not.toContain("<img");
	});
});

describe("the look", () => {
	const styles = async () => {
		const files = [...new Bun.Glob("**/*.vue").scanSync(SOURCE)].sort();
		expect(files).toEqual(["Dashboard.vue", "FigureTile.vue", "FirstSteps.vue", "StatusBlock.vue"]);
		const all = await Promise.all(files.map((name) => Bun.file(path.join(SOURCE, name)).text()));
		return all.map((text) => text.slice(text.lastIndexOf("<style>"))).join("\n").replace(/\/\*[\s\S]*?\*\//g, "");
	};

	test("takes every colour from the desk, reaches only its own page and forces nothing", async () => {
		const css = await styles();
		expect(css).not.toMatch(/#[0-9a-f]{3,8}\b|\brgba?\(|\bhsla?\(|!important|--gray-/i);
		const selectors = [...css.matchAll(/([^{}]+)\{/g)].map((match) => match[1].trim()).filter((text) => !/^(@|to$|<style>$)/.test(text));
		expect(selectors.length).toBeGreaterThan(20);
		for (const selector of selectors) expect(selector).toContain("stempelwerk-dashboard");
		expect(css).not.toContain(".stempelwerk-import");
	});

	test("keeps the distance from the edge the desk does not give, and the dots their contrast in the dark", async () => {
		const css = await styles();
		expect(css).toContain("padding: var(--padding-md) var(--padding-lg) var(--padding-xl);");
		expect(css).toContain("padding: var(--padding-sm) var(--padding-md) var(--padding-lg);");
		for (const colour of ["green", "orange", "gray", "red", "blue"]) {
			expect(css).toContain(`html .stempelwerk-dashboard .indicator.${colour}::before {\n\tbackground: var(--text-on-${colour});\n}`);
		}
	});
});
