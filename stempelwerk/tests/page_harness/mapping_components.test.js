import { describe, expect, test } from "bun:test";
import { h } from "vue";
import Import from "../../public/js/import/Import.vue";
import EntryList from "../../public/js/import/components/EntryList.vue";
import MappingForm from "../../public/js/import/components/MappingForm.vue";
import { COMPANY, ENTRIES, FETCH_THREE, LIST, OVERVIEW, SETUP_READY, SETUP_THREE } from "./fixtures.js";
import { count_of, fake_store, render, text_of } from "./render.js";

const [MISSES_PROJECT, , , MISSES_ALL] = ENTRIES;
const LAYOUTS = ["mobile", "tablet", "desktop"];

function form(layout, { entry = MISSES_PROJECT, kind = "Project", state = {} } = {}) {
	const store = fake_store({ overview: OVERVIEW, list: LIST, form: { timesheet: entry.timesheet, kind }, ...state });
	return render(MappingForm, { store, props: { entry, kind, layout } });
}

describe("MappingForm", () => {
	test.each(LAYOUTS.map((layout) => [layout]))("at the %p width it is the same form: the Kimai value, its reach and two buttons", async (layout) => {
		const html = await form(layout);
		const text = text_of(html);
		expect(html).toContain('role="dialog"');
		expect(text).toContain("Map the Kimai project “Website Relaunch”");
		expect(text).toContain("Applies to all entries of the Kimai project “Website Relaunch” and to future fetches.");
		expect(text).toContain("Cancel");
		expect(text).toContain("Save mapping");
		expect(html).toContain('type="submit"');
		expect(html).toContain("aria-describedby");
	});

	test("below 768 pixels it is a modal bottom sheet with a grip", async () => {
		const html = await form("mobile");
		expect(html).toContain('aria-modal="true"');
		expect(html).toContain("stempelwerk-import__sheet");
		expect(html).toContain("stempelwerk-import__sheet-grip");
		expect(html).toContain("stempelwerk-import__sheet-backdrop");
	});

	test("from 768 pixels it is a part of the list, not a modal", async () => {
		for (const layout of ["tablet", "desktop"]) {
			const html = await form(layout);
			expect(html).not.toContain("aria-modal");
			expect(html).not.toContain("stempelwerk-import__sheet");
		}
	});

	test("an entry that misses one kind has no switch", async () => {
		expect(await form("tablet")).not.toContain('aria-label="Missing parts"');
	});

	test("an entry that misses several kinds switches between them, the open one pressed", async () => {
		const html = await form("tablet", { entry: MISSES_ALL, kind: "Activity" });
		expect(html).toContain('aria-label="Missing parts"');
		expect(count_of(html, "aria-pressed=")).toBe(4);
		expect(count_of(html, 'aria-pressed="true"')).toBe(1);
		expect(text_of(html)).toContain("Customer Project Activity Person");
		expect(text_of(html)).toContain("Map the Kimai activity “Support”");
	});

	test("a Kimai value the server could not name cannot be saved, and the form says why", async () => {
		const html = await form("desktop", { entry: MISSES_ALL, kind: "Project" });
		expect(html).toMatch(/<button[^>]*type="submit"[^>]*disabled/);
		expect(text_of(html)).toContain("Map it in the Kimai Mapping list.");
	});

	test("without a chosen document the button waits and says what is missing", async () => {
		const html = await form("desktop");
		expect(html).toMatch(/<button[^>]*type="submit"[^>]*disabled/);
		expect(text_of(html)).toContain("Choose a value for Project.");
	});

	test("a failure stands in the form as an alert", async () => {
		const failure = { message: "Project PROJ-9 not found.", type: "ValidationError", refusal: "bad_target" };
		const html = await form("tablet", { state: { form_error: failure } });
		expect(html).toContain('role="alert"');
		expect(text_of(html)).toContain("Project PROJ-9 not found.");
	});

	test("a user who may not create a mapping reads that instead of a silent failure", async () => {
		const failure = { message: "Not permitted", type: "PermissionError", refusal: "not_permitted" };
		const html = await form("mobile", { state: { form_error: failure } });
		expect(html).toContain('role="alert"');
		expect(text_of(html)).toContain("You may not create Kimai Mappings, so you cannot map this value here. Ask a person who may.");
		expect(html).toMatch(/<button[^>]*type="submit"[^>]*disabled/);
	});

	test("while a mapping is on its way the button is busy", async () => {
		const html = await form("tablet", { state: { saving: true } });
		expect(html).toMatch(/<button[^>]*type="submit"[^>]*aria-busy="true"/);
	});

	test("among several companies the form names the one whose connection the mapping belongs to", async () => {
		const several = { setup: SETUP_THREE, connections: FETCH_THREE.connections };
		expect(text_of(await form("tablet", { state: several }))).toContain(`Company: ${COMPANY}`);
		expect(text_of(await form("tablet", { state: { setup: SETUP_READY } }))).not.toContain(COMPANY);
	});

	test("names of Kimai are text, never markup", async () => {
		const entry = { ...MISSES_PROJECT, project: { value: null, label: null, kimai: { id: 21, name: "<img src=x>" } } };
		const html = await form("tablet", { entry });
		expect(html).not.toContain("<img");
	});
});

describe("the form in the list", () => {
	const OPEN = { form: { timesheet: MISSES_PROJECT.timesheet, kind: "Project" } };
	const slots = { mapping: ({ entry, kind }) => h("i", `[form ${entry.timesheet} ${kind}]`) };

	test("the rows can take the focus by script, so it can come back to them", async () => {
		for (const layout of LAYOUTS) {
			const html = await render(EntryList, { store: fake_store({ overview: OVERVIEW, list: LIST }), props: { layout } });
			expect(count_of(html, "tabindex=")).toBe(4);
		}
	});

	test("the shell hands the list the form of the open entry, once", async () => {
		for (const layout of LAYOUTS) {
			const store = fake_store({ overview: OVERVIEW, list: LIST, setup: SETUP_READY, ...OPEN });
			const html = await render(Import, { store, props: { initial_layout: layout } });
			expect(count_of(html, "Map the Kimai project “Website Relaunch”")).toBe(1);
		}
	});

	test("the shell shows no form while none is open", async () => {
		const store = fake_store({ overview: OVERVIEW, list: LIST, setup: SETUP_READY });
		expect(await render(Import, { store, props: { initial_layout: "tablet" } })).not.toContain("Save mapping");
	});

	test("from 768 pixels the form is the row below its entry", async () => {
		const html = await render(EntryList, { store: fake_store({ overview: OVERVIEW, list: LIST, ...OPEN }), props: { layout: "desktop" }, slots });
		expect(html.indexOf("[form TS-2026-00048 Project]")).toBeGreaterThan(html.indexOf('data-key="TS-2026-00048"'));
		expect(html.indexOf("[form TS-2026-00048 Project]")).toBeLessThan(html.indexOf('data-key="TS-2026-00047"'));
	});
});
