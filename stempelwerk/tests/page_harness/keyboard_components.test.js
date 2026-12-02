import { describe, expect, test } from "bun:test";
import Import from "../../public/js/import/Import.vue";
import EntryList from "../../public/js/import/components/EntryList.vue";
import ShortcutHelp from "../../public/js/import/components/ShortcutHelp.vue";
import { SHORTCUTS } from "../../public/js/import/keyboard.js";
import { LIST, OVERVIEW, SETUP_READY } from "./fixtures.js";
import { count_of, fake_store, render, text_of } from "./render.js";

const LAYOUTS = ["mobile", "tablet", "desktop"];

describe("ShortcutHelp", () => {
	test("from 768 pixels it is a button in the toolbar that opens a dialog", async () => {
		for (const layout of ["tablet", "desktop"]) {
			const html = await render(ShortcutHelp, { props: { layout } });
			expect(html).toMatch(/<button[^>]*aria-haspopup="dialog"[^>]*aria-expanded="false"/);
			expect(html).toContain('aria-label="Keyboard shortcuts"');
			expect(html).toContain('data-shortcut="help"');
			expect(html).not.toContain('role="dialog"');
		}
	});

	test("below 768 pixels it shows no button: it is an item in the menu of the page's head", async () => {
		const html = await render(ShortcutHelp, { props: { layout: "mobile" } });
		expect(html).not.toContain("<button");
		expect(html).not.toContain('role="dialog"');
	});

	test.each(LAYOUTS.map((layout) => [layout]))("at the %p width the open help lists every row of the one table", async (layout) => {
		const html = await render(ShortcutHelp, { props: { layout, initially_open: true } });
		expect(html).toContain('role="dialog"');
		expect(html).toContain('aria-labelledby="stempelwerk-import-shortcuts-title"');
		expect(count_of(html, "<tr")).toBe(SHORTCUTS.length);
		expect(count_of(html, "<kbd")).toBe(SHORTCUTS.flatMap((row) => row.keys).length);
		const text = text_of(html);
		expect(text).toContain("Keyboard shortcuts");
		expect(text).toContain("Previous or next unmapped entry");
		expect(text).toContain("Close");
		expect(html.includes('aria-modal="true"')).toBe(layout === "mobile");
	});
});

describe("the keyboard on the page", () => {
	test.each(LAYOUTS.map((layout) => [layout]))("at the %p width exactly one entry is a stop of the Tab key: the first, until another takes the focus", async (layout) => {
		const html = await render(EntryList, { store: fake_store({ overview: OVERVIEW, list: LIST }), props: { layout } });
		expect(count_of(html, "data-key=")).toBe(4);
		expect(html).toMatch(/data-key="TS-2026-00048"[^>]*tabindex="0"/);
		expect(count_of(html, 'tabindex="0"')).toBe(1);
		expect(count_of(html, 'tabindex="-1"')).toBe(3);
	});

	test.each(LAYOUTS.map((layout) => [layout]))("at the %p width the regions F6 moves between are the toolbar, the totals and the list", async (layout) => {
		const store = fake_store({ overview: OVERVIEW, list: LIST, setup: SETUP_READY });
		const html = await render(Import, { store, props: { initial_layout: layout } });
		expect([...html.matchAll(/data-region="(\w+)"/g)].map((match) => match[1])).toEqual(["toolbar", "totals", "list"]);
	});

	test("the shell holds the help from 768 pixels in the toolbar, and no button for it below", async () => {
		const store = () => fake_store({ overview: OVERVIEW, list: LIST, setup: SETUP_READY });
		expect(await render(Import, { store: store(), props: { initial_layout: "tablet" } })).toContain('data-shortcut="help"');
		expect(await render(Import, { store: store(), props: { initial_layout: "desktop" } })).toContain('data-shortcut="help"');
		expect(await render(Import, { store: store(), props: { initial_layout: "mobile" } })).not.toContain('data-shortcut="help"');
	});
});
