import { expect, test } from "bun:test";
import {
	BREAKPOINTS,
	LAYOUTS,
	card_height,
	layout_class,
	layout_for,
	layout_traits,
	watch_height,
	watch_width,
} from "../../public/js/import/layout.js";

test("each layout is one column and differs in how it shows the same regions", () => {
	expect(LAYOUTS).toEqual(["mobile", "tablet", "desktop"]);
	expect(layout_traits("mobile")).toEqual({ columns: 1, all_tile: false, day_groups: true, container: "sheet", scrolls: "page" });
	expect(layout_traits("tablet")).toEqual({ columns: 1, all_tile: true, day_groups: false, container: "popover", scrolls: "page" });
	expect(layout_traits("desktop")).toEqual({ columns: 1, all_tile: true, day_groups: false, container: "popover", scrolls: "card" });
	expect(layout_traits(null)).toBeNull();
	expect(layout_traits("watch")).toBeNull();
	expect(Object.isFrozen(layout_traits("mobile"))).toBe(true);
});

test("the breakpoints are those of the design", () => {
	expect(BREAKPOINTS).toEqual({ tablet: 768, desktop: 1200 });
});

test.each([
	[1, "mobile"],
	[390, "mobile"],
	[767.5, "mobile"],
	[768, "tablet"],
	[788, "tablet"],
	[820, "tablet"],
	[1199, "tablet"],
	[1200, "desktop"],
	[1440, "desktop"],
])("%p pixels are the %p layout", (width, layout) => {
	expect(layout_for(width)).toBe(layout);
});

test.each([[0], [-10], [Number.NaN], [Number.POSITIVE_INFINITY], [undefined], ["900"]])(
	"a width that was not measured (%p) gives no layout",
	(width) => {
		expect(layout_for(width)).toBeNull();
	}
);

test("the class of the root names the layout", () => {
	expect(layout_class("tablet")).toBe("stempelwerk-import--tablet");
	expect(layout_class(null)).toBe("");
});

function element(width) {
	return { getBoundingClientRect: () => ({ width }) };
}

test("the width is measured at once and again on every resize of the element", () => {
	const widths = [];
	let observer;
	class FakeObserver {
		constructor(callback) {
			this.callback = callback;
			this.observed = [];
			this.connected = true;
			observer = this;
		}
		observe(target) {
			this.observed.push(target);
		}
		disconnect() {
			this.connected = false;
		}
	}
	const target = element(820);
	const stop = watch_width(target, (width) => widths.push(width), FakeObserver);
	expect(observer.observed).toEqual([target]);
	observer.callback([{ contentRect: { width: 1440 } }, { contentRect: { width: 390 } }]);
	expect(widths).toEqual([820, 1440, 390]);
	stop();
	expect(observer.connected).toBe(false);
});

test("without a ResizeObserver the width is measured once", () => {
	const widths = [];
	const stop = watch_width(element(390), (width) => widths.push(width), undefined);
	stop();
	expect(widths).toEqual([390]);
});

test("the height of an element is measured at once and again on every resize", () => {
	const heights = [];
	let observer;
	class FakeObserver {
		constructor(callback) {
			this.callback = callback;
			observer = this;
		}
		observe() {}
		disconnect() {
			this.connected = false;
		}
	}
	const target = { getBoundingClientRect: () => ({ height: 52 }) };
	const stop = watch_height(target, (height) => heights.push(height), FakeObserver);
	observer.callback([{ contentRect: { height: 96 } }]);
	stop();
	expect(heights).toEqual([52, 96]);
	expect(observer.connected).toBe(false);
	watch_height(target, (height) => heights.push(height), undefined)();
	expect(heights).toEqual([52, 96, 52]);
});

test("from 1200 pixels the card of the list reaches to 24 pixels above the bottom of the window, at least 560 high", () => {
	expect(card_height(900, 180)).toBe(696);
	expect(card_height(700, 180)).toBe(560);
	expect(card_height(1200, 0)).toBe(1176);
});

test.each([[Number.NaN, 180], [900, undefined], [0, 0], [900, -1]])(
	"a window or a place that was not measured (%p, %p) gives the least height",
	(viewport, top) => {
		expect(card_height(viewport, top)).toBe(560);
	}
);
