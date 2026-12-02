import { describe, expect, test } from "bun:test";
import { existsSync } from "node:fs";
import path from "node:path";
import contract from "./contract.json";
import { SCENARIOS } from "./fixtures.js";
import manifest from "./package.json";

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

	test("the stylesheet of the desk and the shots stay out of the repository", async () => {
		const ignored = (await Bun.file(path.join(import.meta.dir, ".gitignore")).text()).split("\n");
		for (const entry of [".cache/", "shots/", "dist/"]) expect(ignored).toContain(entry);
	});
});
