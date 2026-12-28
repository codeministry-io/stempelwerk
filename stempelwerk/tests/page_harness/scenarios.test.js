import { describe, expect, test } from "bun:test";
import { existsSync } from "node:fs";
import path from "node:path";
import contract from "./contract.json";
import { SCENARIOS, many_entries } from "./fixtures.js";
import manifest from "./package.json";
import { faces_of, files_for } from "./fetch_desk_css.mjs";
import { serve } from "./serve.mjs";

const APP = path.resolve(import.meta.dir, "../..");
const read = (file) => Bun.file(file).text();

const answer = Object.fromEntries(contract.methods.map((method) => [method.name, method.answer]));
const ACTIONS = ["map", "map_refused", "filter", "period", "shortcuts", "company", "details"];

describe("the scenarios of the browser run", () => {
	test("cover the states of the page, the filters, the fetch and what opens over the page", () => {
		expect(Object.keys(SCENARIOS)).toEqual([
			"ready",
			"no_mark",
			"unmapped",
			"mark_pending",
			"stale",
			"customer",
			"empty",
			"not_set_up",
			"error",
			"forbidden",
			"loading",
			"fetch_failed",
			"fetching",
			"mapping",
			"mapping_refused",
			"filter",
			"period",
			"period_desk",
			"long",
			"shortcuts",
			"no_connection",
			"no_connection_ask",
			"companies",
			"companies_chosen",
			"companies_filter",
			"companies_fetch",
			"companies_refused",
		]);
	});

	test.each(Object.entries(SCENARIOS))("%p answers in the shapes of the contract", (_name, scenario) => {
		expect(Object.keys(scenario.overview)).toEqual(answer.overview);
		expect(Object.keys(scenario.setup)).toEqual(answer.setup_status);
		expect(Object.keys(scenario.fetch)).toEqual(answer.fetch_status);
		for (const connection of scenario.setup.connections) expect(Object.keys(connection)).toEqual(contract.keys.setup);
		// Both answers name the same connections.
		expect(scenario.fetch.connections.map((one) => [one.company, one.enabled])).toEqual(scenario.setup.connections.map((one) => [one.company, scenario.fetch.connections.length === 1 || one.enabled]));
		for (const { last_run, export_mark, ...connection } of scenario.fetch.connections) {
			expect(Object.keys({ last_run, export_mark, ...connection }).sort()).toEqual(contract.keys.fetch_status.toSorted());
			if (last_run) {
				expect(Object.keys(last_run)).toEqual(contract.keys.last_run);
				expect(contract.run_states).toContain(last_run.status);
				if (last_run.error) expect(Object.keys(last_run.error)).toEqual(["code", "message"]);
			}
			expect(export_mark).toBe(scenario.overview.export_mark);
		}
		expect(typeof scenario.entries).toBe("boolean");
		expect(typeof scenario.text).toBe("string");
	});

	test("a route names only the keys and values of the page", () => {
		for (const scenario of Object.values(SCENARIOS)) {
			const route = new URLSearchParams(scenario.route || "");
			for (const [key, value] of route) {
				expect(["period", "customer", "state", "company"]).toContain(key);
				if (key === "state") expect(contract.state_filters).toContain(value);
			}
		}
	});

	test("a failure names a method of the contract and a refusal it knows", () => {
		for (const scenario of Object.values(SCENARIOS)) {
			for (const [method, failure] of Object.entries(scenario.fail || {})) {
				expect(Object.keys(answer)).toContain(method);
				expect(["PermissionError", "ValidationError"]).toContain(failure.type);
				if (failure.refusal) expect(contract.refusals).toContain(failure.refusal);
			}
			if (scenario.action) expect(ACTIONS).toContain(scenario.action);
		}
	});

	test("the mark is switched off in exactly one scenario, and one never answers", () => {
		const all = Object.entries(SCENARIOS);
		expect(all.filter(([, scenario]) => !scenario.overview.export_mark).map(([name]) => name)).toEqual(["no_mark"]);
		expect(all.filter(([, scenario]) => scenario.hang).map(([name]) => name)).toEqual(["loading"]);
	});
});

describe("the long month", () => {
	test("holds more entries than a page, each with a name of its own, latest day first", () => {
		const { entries, overview } = { entries: many_entries(148), overview: SCENARIOS.long.overview };
		expect(entries).toHaveLength(overview.totals.all.entries);
		expect(new Set(entries.map((entry) => entry.timesheet)).size).toBe(148);
		expect(entries.map((entry) => entry.date)).toEqual(entries.map((entry) => entry.date).toSorted().toReversed());
		expect(Object.keys(entries[147])).toEqual(Object.keys(many_entries(1)[0]));
	});
});

describe("the tools of the browser run", () => {
	test("the browser is driven by a pinned playwright-core, and the scripts of the run are there", () => {
		expect(manifest.devDependencies["playwright-core"]).toMatch(/^\d+\.\d+\.\d+$/);
		for (const file of ["shoot.mjs", "fetch_desk_css.mjs", "frame_checks.mjs", "period_checks.mjs", "serve.mjs", "desk.js", "index.html", "stand_in.css"]) {
			expect(existsSync(path.join(import.meta.dir, file))).toBe(true);
		}
	});

	// The desk draws the brand mark before the title: the page script names the symbol of the app's sprite in
	// Page.set_title, and the style beside it colours and sizes it. The stand-in desk does the same with the same
	// files, so a screenshot shows the head of the page as the desk draws it.
	test("the stand-in desk serves the sprite of the app and the style of the page as they are", async () => {
		const server = serve();
		try {
			const get = async (name) => {
				const response = await fetch(`http://127.0.0.1:${server.port}/${name}`);
				return [response.status, await response.text()];
			};
			expect(await get("assets/stempelwerk/icons/module-icons.svg")).toEqual([200, await read(path.join(APP, "public/icons/module-icons.svg"))]);
			expect(await get("page/stempelwerk_import.css")).toEqual([200, await read(path.join(APP, "stempelwerk/page/stempelwerk_import/stempelwerk_import.css"))]);
			// Nothing else of the app is reachable under these paths.
			expect((await get("assets/stempelwerk/icons/../../hooks.py"))[0]).toBe(404);
			expect((await get("page/stempelwerk_import.js"))[0]).toBe(404);
		} finally {
			server.stop(true);
		}
	});

	test("the stand-in desk draws the mark before the title as the page script does", async () => {
		const script = await read(path.join(APP, "stempelwerk/page/stempelwerk_import/stempelwerk_import.js"));
		const [, mark] = script.match(/set_title\(wrapper\.page\.title, "([\w-]+)"\)/);
		const hooks = await read(path.join(APP, "hooks.py"));
		expect(hooks).toContain('app_include_icons = ["/assets/stempelwerk/icons/module-icons.svg"]');
		expect(await read(path.join(APP, "public/icons/module-icons.svg"))).toContain(`<symbol id="icon-${mark}"`);

		const desk = await read(path.join(import.meta.dir, "desk.js"));
		// The page is shown once it is made, and the showing names the mark, as on_page_show does.
		expect(desk).toContain(`page.set_title(page.title, "${mark}")`);
		expect(desk).toContain('"/assets/stempelwerk/icons/module-icons.svg"');
		// The title is the last crumb of the trail in the title area, the mark the icon before its label.
		expect(desk).toContain('class="es-breadcrumbs__item"');
		expect(desk).toContain('aria-current="page"');
		expect(desk).toContain("es-breadcrumbs__label");

		const page = await read(path.join(import.meta.dir, "index.html"));
		expect(page).toContain('<link rel="stylesheet" href="/page/stempelwerk_import.css" />');
		expect(page).toContain('id="page-stempelwerk-import"');
		expect(page).toMatch(/class="flex title-area ellipsis">\s*<nav class="es-breadcrumbs navbar-breadcrumbs"/);
		expect(page).not.toContain("harness-title");
	});

	// The margin of the page is judged in this frame, so it has to be the desk's: a row or a column of the desk's grid
	// around the page would bring a margin the real desk does not have.
	test("the frame is the one the desk makes for a page of one column, without a margin of its own", async () => {
		const html = (await read(path.join(import.meta.dir, "index.html"))).replace(/<!--[\s\S]*?-->/g, "").replace(/>\s+</g, "><");
		expect(html).toContain(
			'<div class="container page-body"><div class="page-toolbar hide"><div class="container"></div></div>' +
				'<div class="page-wrapper"><div class="page-content"><div class="workflow-button-area btn-group pull-right hide"></div><div class="clearfix"></div>' +
				'<div class="layout-main"><div class="layout-main-section-wrapper"><div class="layout-main-section" id="harness-main"></div>' +
				'<div class="layout-footer hide"></div></div></div></div></div></div>'
		);
		const css = (await read(path.join(import.meta.dir, "stand_in.css"))).replace(/\/\*[\s\S]*?\*\//g, "");
		expect(css).toMatch(/\.page-body \{\s*width: 100%;\s*padding: 0;\s*\}/);
		// The values of the desk (frappe/public/scss/common/css_variables.scss at v16.61.0).
		for (const [name, value] of Object.entries({ xs: 5, sm: 7, md: 15, lg: 20, xl: 30 })) expect(css).toContain(`--padding-${name}: ${value}px;`);
		for (const [name, value] of Object.entries({ xs: 5, sm: 10, md: 15, lg: 20, xl: 30 })) expect(css).toContain(`--margin-${name}: ${value}px;`);
	});

	// A browser asks for the face a text needs: italic for a value of Kimai, semibold for a filter that is set. A
	// list kept by hand misses one sooner or later, and the run then fails on a request without an answer. So every
	// face of its font the stylesheet names is fetched with it.
	test("every face of the desk's font the stylesheet names is fetched with it, each once", () => {
		const css = [
			'@font-face{font-family:InterVariable;src:url(/assets/frappe/css/fonts/inter/InterVariable.woff2) format("woff2")}',
			'@font-face{font-family:Inter;font-style:italic;src:url(/assets/frappe/css/fonts/inter/Inter-MediumItalic.woff2) format("woff2")}',
			'@font-face{font-family:Inter;src:url("/assets/frappe/css/fonts/inter/Inter-SemiBold.woff2") format("woff2")}',
			"@font-face{font-family:Inter;src:url(/assets/frappe/css/fonts/inter/Inter-SemiBold.woff2)}",
			".a{background:url(/assets/frappe/images/default-skin.svg)}",
			".b{src:url(/assets/frappe/css/fonts/inter/../../../hooks.woff2)}",
			".c{src:url(https://example.com/assets/frappe/css/fonts/inter/Other.woff2)}",
		].join("");
		expect(faces_of(css)).toEqual(["Inter-MediumItalic.woff2", "Inter-SemiBold.woff2", "InterVariable.woff2"]);
		expect(faces_of("")).toEqual([]);

		const files = files_for(css);
		expect(files.map((file) => file.to)).toEqual([
			"assets/frappe/css/fonts/inter/Inter-MediumItalic.woff2",
			"assets/frappe/css/fonts/inter/Inter-SemiBold.woff2",
			"assets/frappe/css/fonts/inter/InterVariable.woff2",
		]);
		for (const file of files) expect(file.from.endsWith(`/frappe/public/css/fonts/inter/${path.basename(file.to)}`)).toBe(true);
		// The face that is the same on every platform keeps its checksum as a second guard.
		expect(files.filter((file) => file.sha256).map((file) => path.basename(file.to))).toEqual(["InterVariable.woff2"]);
	});

	test("the stylesheet of the desk and the shots stay out of the repository", async () => {
		const ignored = (await Bun.file(path.join(import.meta.dir, ".gitignore")).text()).split("\n");
		for (const entry of [".cache/", "shots/", "dist/"]) expect(ignored).toContain(entry);
	});
});
