import { expect, test } from "bun:test";
import {
	COLUMNS,
	ENTRIES_MIN,
	SAVE_DELAY,
	SPLITTER_WIDTH,
	STEP,
	debounce,
	drag_width,
	fit_widths,
	grid_template,
	initial_widths,
	key_width,
	limits,
	reset_width,
	separator,
	with_width,
} from "../../public/js/billing/splitter.js";

// The width of the three columns at 1440 pixels: 1392 of usable width inside a card with a border of one pixel.
const WIDE = 1390;

test("the columns, their limits and the step are those the layout promises", () => {
	expect(COLUMNS.customers).toEqual({ initial: 304, min: 256, max: 400, side: "start" });
	expect(COLUMNS.preview).toEqual({ initial: 400, min: 360, max: 520, side: "end" });
	expect(ENTRIES_MIN).toBe(520);
	expect(STEP).toBe(16);
	expect(SPLITTER_WIDTH).toBe(1);
	expect(SAVE_DELAY).toBeGreaterThan(0);
	expect(initial_widths()).toEqual({ customers: 304, preview: 400 });
});

test("the limits of a column leave the entries their minimum beside the other column", () => {
	const widths = initial_widths();
	expect(limits("customers", widths, WIDE)).toEqual({ min: 256, max: 400 });
	expect(limits("preview", widths, WIDE)).toEqual({ min: 360, max: 520 });
	// 1240 pixels: 1240 - 400 - 520 - 2 = 318 for the customers, 1240 - 304 - 520 - 2 = 414 for the preview.
	expect(limits("customers", widths, 1240)).toEqual({ min: 256, max: 318 });
	expect(limits("preview", widths, 1240)).toEqual({ min: 360, max: 414 });
	// Too narrow for any growth: the maximum never falls below the minimum.
	expect(limits("customers", widths, 900)).toEqual({ min: 256, max: 256 });
	// Without a measured width only the column's own limits count.
	expect(limits("preview", widths, null)).toEqual({ min: 360, max: 520 });
	expect(limits("preview", widths, 0)).toEqual({ min: 360, max: 520 });
});

test("saved widths are taken when they lie within the limits, otherwise the column's initial width", () => {
	expect(fit_widths({ customers: 352, preview: 480 }, WIDE)).toEqual({ customers: 352, preview: 480 });
	expect(fit_widths({ customers: 100, preview: 9999 }, WIDE)).toEqual({ customers: 304, preview: 400 });
	expect(fit_widths({ customers: 300.5, preview: "480" }, WIDE)).toEqual({ customers: 304, preview: 400 });
	expect(fit_widths(null, WIDE)).toEqual({ customers: 304, preview: 400 });
	expect(fit_widths({ customers: 400, preview: 520 }, undefined)).toEqual({ customers: 400, preview: 520 });
});

test("widths saved on a wider screen give way, the preview first, then the customers, never below their minimum", () => {
	// 400 + 520 + 520 + 2 is 202 pixels more than 1240: the preview gives up 160 down to 360, the customers 42.
	expect(fit_widths({ customers: 400, preview: 520 }, 1240)).toEqual({ customers: 358, preview: 360 });
	// Narrower than the three minimums: everything at its minimum, the grid's own minmax takes the rest.
	expect(fit_widths({ customers: 400, preview: 520 }, 1000)).toEqual({ customers: 256, preview: 360 });
	expect(fit_widths({ customers: 304, preview: 400 }, WIDE)).toEqual({ customers: 304, preview: 400 });
});

test.each([
	// The customers' separator stands at the column's end: right makes it wider.
	["customers", "ArrowRight", 320],
	["customers", "ArrowLeft", 288],
	["customers", "Home", 256],
	["customers", "End", 400],
	// The preview's separator stands at the column's start: right makes it narrower.
	["preview", "ArrowRight", 384],
	["preview", "ArrowLeft", 416],
	["preview", "Home", 360],
	["preview", "End", 520],
])("the %p separator answers %p with %p pixels", (name, key, width) => {
	expect(key_width(name, initial_widths(), key, WIDE)).toBe(width);
});

test("a key the separator does not handle changes nothing; steps stop at the limits", () => {
	expect(key_width("customers", initial_widths(), "Enter", WIDE)).toBeNull();
	expect(key_width("customers", { customers: 392, preview: 400 }, "ArrowRight", WIDE)).toBe(400);
	expect(key_width("preview", { customers: 304, preview: 368 }, "ArrowRight", WIDE)).toBe(360);
	expect(key_width("customers", initial_widths(), "ArrowRight", 1240)).toBe(318);
});

test("a drag moves the separator with the pointer, within the limits", () => {
	const widths = initial_widths();
	expect(drag_width("customers", 304, 40, widths, WIDE)).toBe(344);
	expect(drag_width("customers", 304, -200, widths, WIDE)).toBe(256);
	expect(drag_width("preview", 400, -40, widths, WIDE)).toBe(440);
	expect(drag_width("preview", 400, 300, widths, WIDE)).toBe(360);
	expect(drag_width("preview", 400, 12.6, widths, WIDE)).toBe(387);
});

test("a double click resets a column to its initial width", () => {
	expect(reset_width("customers")).toBe(304);
	expect(reset_width("preview")).toBe(400);
});

test("a new width replaces one column and keeps the other", () => {
	const widths = initial_widths();
	expect(with_width(widths, "preview", 480)).toEqual({ customers: 304, preview: 480 });
	expect(widths).toEqual({ customers: 304, preview: 400 });
});

test("the grid keeps the entries flexible between the two columns and the two separators", () => {
	expect(grid_template({ customers: 304, preview: 400 })).toBe("304px 1px minmax(520px, 1fr) 1px 400px");
});

test("a separator states its value and limits for assistive technology", () => {
	expect(separator("customers", initial_widths(), 1240)).toEqual({
		"aria-valuenow": 304,
		"aria-valuemin": 256,
		"aria-valuemax": 318,
		"aria-valuetext": "304 pixels",
	});
});

test("a debounced call runs once, with the last arguments, after the delay", () => {
	const pending = [];
	const timers = {
		setTimeout: (callback, wait) => {
			pending.push({ callback, wait, cleared: false });
			return pending.length - 1;
		},
		clearTimeout: (id) => {
			if (pending[id]) pending[id].cleared = true;
		},
	};
	const calls = [];
	const save = debounce((value) => calls.push(value), 400, timers);
	save.call(1);
	save.call(2);
	expect(pending.map((timer) => [timer.wait, timer.cleared])).toEqual([
		[400, true],
		[400, false],
	]);
	pending[1].callback();
	expect(calls).toEqual([2]);
	// flush runs a waiting call at once, and only once; cancel drops it.
	save.call(3);
	save.flush();
	save.flush();
	expect(calls).toEqual([2, 3]);
	save.call(4);
	save.cancel();
	save.flush();
	expect(calls).toEqual([2, 3]);
});

test("a debounce without timers handed in uses the global ones", async () => {
	const calls = [];
	const save = debounce(() => calls.push("saved"), 1);
	save.call();
	await new Promise((resolve) => setTimeout(resolve, 5));
	expect(calls).toEqual(["saved"]);
});
