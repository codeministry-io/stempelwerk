// Which of the three layouts of the import overview fits: below 768 pixels, from 768 and from 1200. Each is one
// column; they differ in how the same regions are shown.
// The width is that of the page's own element, not of the window, because the desk's sidebar
// takes part of the window and can be opened and closed at any time.

export const BREAKPOINTS = Object.freeze({ tablet: 768, desktop: 1200 });
export const LAYOUTS = ["mobile", "tablet", "desktop"];

// How each layout shows the regions (Import.vue hands every layout the same slots): whether the totals have a
// tile for all entries, whether the list is cut into days, what holds the customer filter and the period picker,
// and whether the page scrolls or the card of the list scrolls for itself.
const TRAITS = Object.freeze({
	mobile: Object.freeze({ columns: 1, all_tile: false, day_groups: true, container: "sheet", scrolls: "page" }),
	tablet: Object.freeze({ columns: 1, all_tile: true, day_groups: false, container: "popover", scrolls: "page" }),
	desktop: Object.freeze({ columns: 1, all_tile: true, day_groups: false, container: "popover", scrolls: "card" }),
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
	return layout ? `stempelwerk-import--${layout}` : "";
}

function watch_side(side, element, on_size, Observer) {
	on_size(element.getBoundingClientRect()[side]);
	if (!Observer) return () => {};
	const observer = new Observer((entries) => {
		for (const entry of entries) on_size(entry.contentRect[side]);
	});
	observer.observe(element);
	return () => observer.disconnect();
}

// Calls `on_width` with the width of `element` now and on every change of its size; returns the function that
// stops watching. Without a ResizeObserver the width is measured once.
export function watch_width(element, on_width, Observer = globalThis.ResizeObserver) {
	return watch_side("width", element, on_width, Observer);
}

// The same for the height, for what sticks below an element whose height is not fixed.
export function watch_height(element, on_height, Observer = globalThis.ResizeObserver) {
	return watch_side("height", element, on_height, Observer);
}

// From 1200 pixels the card of the list scrolls for itself: it reaches from its top to 30 pixels above the bottom
// of the window, the margin of the page below it, and is at least 560 pixels high. `top` is the distance of the card from the top of the window.
export const CARD = Object.freeze({ gap: 30, least: 560 });

export function card_height(viewport, top) {
	const measured = Number.isFinite(viewport) && Number.isFinite(top) && viewport > 0 && top >= 0;
	return measured ? Math.max(CARD.least, viewport - top - CARD.gap) : CARD.least;
}

// How far below the top of its scroller a sticking part of the page starts so that it clears the head of the
// desk: the height of that head and its own offset while the head sticks or is fixed itself, nothing while it
// scrolls away. `style` is the computed style of the head, `height` its measured height.
export function sticky_offset(style, height) {
	if (!style || !Number.isFinite(height)) return 0;
	if (style.position !== "sticky" && style.position !== "fixed") return 0;
	return Math.round(height + (Number.parseFloat(style.top) || 0));
}
