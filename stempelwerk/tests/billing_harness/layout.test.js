import { expect, test } from "bun:test";
import { BREAKPOINTS, layout_class, layout_for, watch_width } from "../../public/js/billing/layout.js";

test("the breakpoints are those of the design", () => {
	expect(BREAKPOINTS).toEqual({ tablet: 768, desktop: 1200 });
});

test.each([
	[1, "mobile"],
	[390, "mobile"],
	[767.5, "mobile"],
	[768, "tablet"],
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
	expect(layout_class("tablet")).toBe("stempelwerk-billing--tablet");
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
