// The motion of the billing page in one place (design.md, "Bewegung"): three durations and one easing, shared by
// every component as custom properties on the page's root element. When the person asks the system for reduced
// motion, every duration is zero, so no level slides, no row collapses, no skeleton shimmers and no sum glows;
// the change itself still happens at once.

export const DURATIONS = Object.freeze({ short: 120, medium: 180, long: 240 });
export const EASING = "cubic-bezier(0.2, 0, 0, 1)";
export const REDUCED_MOTION_QUERY = "(prefers-reduced-motion: reduce)";

// The custom properties the components read with var(): set inline on the root, so the reduced values take over
// wherever a component animates, without a media query in each one.
export function motion_properties(reduced) {
	const properties = { "--stempelwerk-billing-ease": EASING };
	for (const [name, value] of Object.entries(DURATIONS)) {
		properties[`--stempelwerk-billing-duration-${name}`] = `${reduced ? 0 : value}ms`;
	}
	return properties;
}

// A duration in milliseconds for motion driven from script, zero when motion is reduced.
export function duration(name, reduced) {
	return reduced ? 0 : DURATIONS[name] || 0;
}

function query(match_media) {
	try {
		return typeof match_media === "function" ? match_media(REDUCED_MOTION_QUERY) : null;
	} catch {
		return null;
	}
}

// Whether motion is reduced. A browser without matchMedia, or a failing one, is taken as not asking for it.
export function reduced_motion(match_media = globalThis.matchMedia) {
	const list = query(match_media);
	return Boolean(list && list.matches);
}

// Calls `on_change` with the current value and on every change; returns the function that stops watching.
export function watch_reduced_motion(on_change, match_media = globalThis.matchMedia) {
	const list = query(match_media);
	on_change(Boolean(list && list.matches));
	if (!list || typeof list.addEventListener !== "function") return () => {};
	const listener = (event) => on_change(Boolean(event.matches));
	list.addEventListener("change", listener);
	return () => list.removeEventListener("change", listener);
}
