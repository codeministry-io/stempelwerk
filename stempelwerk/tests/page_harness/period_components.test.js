import { afterAll, beforeAll, describe, expect, test } from "bun:test";
import PeriodPicker from "../../public/js/import/components/PeriodPicker.vue";
import { count_of, fake_store, render, text_of } from "./render.js";

// The day of the site and the language of the user, as the desk tells them.
const outside = globalThis.frappe;
beforeAll(() => {
	globalThis.frappe = { boot: { lang: "de" }, datetime: { system_datetime: () => "2026-11-18 08:12:00" } };
});
afterAll(() => {
	if (outside === undefined) delete globalThis.frappe;
	else globalThis.frappe = outside;
});

function picker(layout, period = { month: "2026-10" }) {
	return render(PeriodPicker, { store: fake_store({ route: { period, customer: null, state: "all" } }), props: { layout } });
}

describe("PeriodPicker", () => {
	test("the button names the period whole, the year stands above its months in short names", async () => {
		const html = await picker("desktop");
		expect(html).toMatch(/aria-haspopup="dialog"[^>]*>Oktober 2026<\/button>/);
		expect(html).toMatch(/<h3[^>]*>2026<\/h3>/);
		expect(html).toContain('aria-label="Previous year"');
		expect(html).toMatch(/<button[^>]*aria-label="Next year"[^>]*disabled/);
		expect(text_of(html)).toContain("Jan Feb Mär Apr Mai Jun Jul Aug Sep Okt Nov Dez");
	});

	test("the months are a grid of three rows with one stop of the Tab key, the chosen month", async () => {
		const html = await picker("tablet");
		const grid = html.slice(html.indexOf('role="grid"'), html.indexOf("<fieldset"));
		expect(count_of(grid, 'role="row"')).toBe(3);
		expect(count_of(grid, 'role="gridcell"')).toBe(12);
		expect(count_of(grid, 'tabindex="0"')).toBe(1);
		expect(grid).toMatch(/<button[^>]*tabindex="0"[^>]*aria-label="Oktober 2026"/);
		expect(count_of(grid, 'aria-selected="true"')).toBe(1);
		// The running month says so to everybody, and the one after it cannot be chosen.
		expect(grid).toMatch(/<button[^>]*aria-label="November 2026, current month"/);
		expect(grid).toMatch(/<button[^>]*aria-label="Dezember 2026"[^>]*disabled/);
	});

	test("the quick choice stands in front, the one that is shown pressed", async () => {
		const html = await picker("desktop");
		expect(html.indexOf("This month")).toBeLessThan(html.indexOf("<h3"));
		expect(html).toMatch(/aria-pressed="true"[^>]*>Previous month</);
		expect(count_of(html, 'aria-pressed="true"')).toBe(1);
		expect(count_of(html, 'aria-pressed="false"')).toBe(3);
	});

	test("a range is named by its two days and chooses no month", async () => {
		const html = await picker("desktop", { first: "2026-10-01", last: "2026-12-31" });
		expect(html).toContain(">2026-10-01 to 2026-12-31</button>");
		expect(html).toMatch(/aria-pressed="true"[^>]*>This quarter</);
		expect(html).not.toContain('aria-selected="true"');
	});

	test("a range of its own ends the picker, with a way out and one to take it", async () => {
		const text = text_of(await picker("mobile"));
		expect(text).toContain("Custom range");
		expect(text).toMatch(/Cancel Apply$/);
	});

	test("below 768 pixels it is a modal sheet, from there a popover", async () => {
		expect(await picker("mobile")).toContain('aria-modal="true"');
		expect(await picker("desktop")).not.toContain("aria-modal");
	});
});
