import { describe, expect, test } from "bun:test";
import { existsSync } from "node:fs";
import path from "node:path";
import contract from "./contract.json";
import { SCENARIOS } from "./fixtures.js";
import manifest from "./package.json";
import { FILES } from "./fetch_desk_css.mjs";
import { serve } from "./serve.mjs";

const APP = path.resolve(import.meta.dir, "../..");
const read = (file) => Bun.file(file).text();

const answer = Object.fromEntries(contract.methods.map((method) => [method.name, method.answer]));
const ACTIONS = ["map", "map_refused", "filter", "shortcuts"];

describe("the scenarios of the browser run", () => {
	test("cover the states of the page, the filters, the fetch and what opens over the page", () => {
		expect(Object.keys(SCENARIOS)).toEqual([
			"ready",
			"no_mark",
			"unmapped",
			"mark_pending",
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
			"shortcuts",
		]);
	});

	test.each(Object.entries(SCENARIOS))("%p answers in the shapes of the contract", (_name, scenario) => {
		expect(Object.keys(scenario.overview)).toEqual(answer.overview);
		expect(Object.keys(scenario.setup)).toEqual(answer.setup_status);
		expect(Object.keys(scenario.fetch)).toEqual(answer.fetch_status);
		if (scenario.fetch.last_run) {
			expect(Object.keys(scenario.fetch.last_run)).toEqual(contract.keys.last_run);
			expect(contract.run_states).toContain(scenario.fetch.last_run.status);
			if (scenario.fetch.last_run.error) expect(Object.keys(scenario.fetch.last_run.error)).toEqual(["code", "message"]);
		}
		expect(scenario.fetch.export_mark).toBe(scenario.overview.export_mark);
		expect(typeof scenario.entries).toBe("boolean");
		expect(typeof scenario.text).toBe("string");
	});

	test("a route names only the keys and values of the page", () => {
		for (const scenario of Object.values(SCENARIOS)) {
			const route = new URLSearchParams(scenario.route || "");
			for (const [key, value] of route) {
				expect(["period", "customer", "state"]).toContain(key);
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

describe("the tools of the browser run", () => {
	test("the browser is driven by a pinned playwright-core, and the scripts of the run are there", () => {
		expect(manifest.devDependencies["playwright-core"]).toMatch(/^\d+\.\d+\.\d+$/);
		for (const file of ["shoot.mjs", "fetch_desk_css.mjs", "serve.mjs", "desk.js", "index.html", "stand_in.css"]) {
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

	test("the faces of the desk's font the page draws with are fetched with the stylesheet, the italic ones included", () => {
		const names = FILES.map((file) => path.basename(file.to));
		expect(names).toEqual(["desk.bundle.css", "InterVariable.woff2", "InterVariable-Italic.woff2", "Inter-Medium.woff2", "Inter-MediumItalic.woff2"]);
		for (const file of FILES) {
			expect(file.from.endsWith(path.basename(file.to).replace("desk.bundle.css", "desk.bundle.*.css"))).toBe(true);
			expect(file.to.startsWith("assets/frappe/")).toBe(true);
		}
	});

	test("the stylesheet of the desk and the shots stay out of the repository", async () => {
		const ignored = (await Bun.file(path.join(import.meta.dir, ".gitignore")).text()).split("\n");
		for (const entry of [".cache/", "shots/", "dist/"]) expect(ignored).toContain(entry);
	});
});
