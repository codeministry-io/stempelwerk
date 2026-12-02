// Which of the three layouts of the billing page fits: two levels with push navigation below 768 pixels, the
// customer list beside a detail area with tabs from 768, three columns from 1200 (design.md, "Across
// viewports"). The width is that of the page's own element, not of the window, because the desk's sidebar
// takes part of the window and can be opened and closed at any time.

export const BREAKPOINTS = Object.freeze({ tablet: 768, desktop: 1200 });
export const LAYOUTS = ["mobile", "tablet", "desktop"];

// How each layout arranges the same regions (Billing.vue hands every layout the same slots): how many columns,
// whether the customer is a level of its own (push navigation), whether entries and preview share one place as
// tabs, whether the columns have splitters and whether the key figures stand above them.
const TRAITS = Object.freeze({
	mobile: Object.freeze({ columns: 1, levels: true, tabs: true, splitters: false, kpi: false }),
	tablet: Object.freeze({ columns: 2, levels: false, tabs: true, splitters: false, kpi: false }),
	desktop: Object.freeze({ columns: 3, levels: false, tabs: false, splitters: true, kpi: true }),
});

export function layout_traits(layout) {
	return LAYOUTS.includes(layout) ? TRAITS[layout] : null;
}

// The layout for a width in pixels, or null for a width that was not measured, such as that of a page that is
// hidden: the caller keeps the layout it has.
export function layout_for(width) {
	if (typeof width !== "number" || !Number.isFinite(width) || width <= 0) return null;
	if (width >= BREAKPOINTS.desktop) return "desktop";
	return width >= BREAKPOINTS.tablet ? "tablet" : "mobile";
}

export function layout_class(layout) {
	return layout ? `stempelwerk-billing--${layout}` : "";
}

// Calls `on_width` with the width of `element` now and on every change of its size; returns the function that
// stops watching. Without a ResizeObserver the width is measured once.
export function watch_width(element, on_width, Observer = globalThis.ResizeObserver) {
	on_width(element.getBoundingClientRect().width);
	if (!Observer) return () => {};
	const observer = new Observer((entries) => {
		for (const entry of entries) on_width(entry.contentRect.width);
	});
	observer.observe(element);
	return () => observer.disconnect();
}
