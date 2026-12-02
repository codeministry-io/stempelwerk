// Which of the three layouts of the billing page fits: two levels with push navigation below 768 pixels, the
// customer list beside a detail area with tabs from 768, three columns from 1200 (design.md, "Across
// viewports"). The width is that of the page's own element, not of the window, because the desk's sidebar
// takes part of the window and can be opened and closed at any time.

export const BREAKPOINTS = Object.freeze({ tablet: 768, desktop: 1200 });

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
