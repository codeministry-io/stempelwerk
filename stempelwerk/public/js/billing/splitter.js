// The splitters of the three columns from 1200 pixels (design.md, "Desktop (1440)"): the customers on the left and
// the preview on the right can be made wider or narrower, the entries between them take the rest and never fall
// below their minimum. DesktopLayout.vue only binds this model to two separators.
//
// A separator's value is the width of the column it belongs to (the WAI-ARIA window splitter pattern), so Home
// gives that column its smallest width and End its largest. The customers' separator stands at their right edge
// and the preview's at its left edge: moving a separator to the right widens the customers and narrows the
// preview.

export const STEP = 16;
export const SPLITTER_WIDTH = 1;
export const ENTRIES_MIN = 520;
// How long the page waits after the last move before it saves the widths, so a drag saves once, not per pixel.
export const SAVE_DELAY = 400;

export const COLUMNS = Object.freeze({
	customers: Object.freeze({ initial: 304, min: 256, max: 400, side: "start" }),
	preview: Object.freeze({ initial: 400, min: 360, max: 520, side: "end" }),
});

// The order in which the columns give way when the space is short: the preview first, because the entries are
// where the work happens and the customer list is what a person navigates by.
const GIVE_WAY = ["preview", "customers"];

function measured(available) {
	return typeof available === "number" && Number.isFinite(available) && available > 0;
}

function other(name) {
	return name === "customers" ? "preview" : "customers";
}

function clamp(value, { min, max }) {
	return Math.min(Math.max(value, min), max);
}

export function initial_widths() {
	return { customers: COLUMNS.customers.initial, preview: COLUMNS.preview.initial };
}

// The smallest and largest width of a column beside the other one in `available` pixels (the width of the
// workspace); without a measured width only the column's own limits count.
export function limits(name, widths, available) {
	const column = COLUMNS[name];
	if (!measured(available)) return { min: column.min, max: column.max };
	const room = Math.floor(available - widths[other(name)] - ENTRIES_MIN - 2 * SPLITTER_WIDTH);
	return { min: column.min, max: Math.max(column.min, Math.min(column.max, room)) };
}

// The widths to show: a saved width counts only when it is a whole number within the column's limits, since it
// comes from the server and may stem from an older version of these limits. Widths saved on a wider screen then
// give way until the entries keep their minimum, each column down to its own minimum at most.
export function fit_widths(saved, available) {
	const widths = initial_widths();
	for (const name of Object.keys(COLUMNS)) {
		const value = saved && saved[name];
		const { min, max } = COLUMNS[name];
		if (Number.isInteger(value) && value >= min && value <= max) widths[name] = value;
	}
	if (!measured(available)) return widths;
	let excess = widths.customers + widths.preview + ENTRIES_MIN + 2 * SPLITTER_WIDTH - available;
	for (const name of GIVE_WAY) {
		const take = Math.max(0, Math.min(excess, widths[name] - COLUMNS[name].min));
		widths[name] -= take;
		excess -= take;
	}
	return widths;
}

// The width a key gives the column, or null for a key the separator does not handle.
export function key_width(name, widths, key, available) {
	const bounds = limits(name, widths, available);
	const towards = COLUMNS[name].side === "start" ? 1 : -1;
	const width = widths[name];
	const target = {
		ArrowRight: width + STEP * towards,
		ArrowLeft: width - STEP * towards,
		Home: bounds.min,
		End: bounds.max,
	}[key];
	return target === undefined ? null : clamp(target, bounds);
}

// The width after the pointer moved `delta` pixels from where the drag started, at `start` pixels.
export function drag_width(name, start, delta, widths, available) {
	const moved = COLUMNS[name].side === "start" ? start + delta : start - delta;
	return clamp(Math.round(moved), limits(name, widths, available));
}

export function reset_width(name) {
	return COLUMNS[name].initial;
}

export function with_width(widths, name, width) {
	return { ...widths, [name]: width };
}

export function grid_template(widths) {
	const line = `${SPLITTER_WIDTH}px`;
	return `${widths.customers}px ${line} minmax(${ENTRIES_MIN}px, 1fr) ${line} ${widths.preview}px`;
}

// The attributes a separator states its value with.
export function separator(name, widths, available) {
	const { min, max } = limits(name, widths, available);
	return {
		"aria-valuenow": widths[name],
		"aria-valuemin": min,
		"aria-valuemax": max,
		"aria-valuetext": __("{0} pixels", [widths[name]]),
	};
}

// Runs `action` once, with the last arguments, `wait` milliseconds after the last call. The timers are handed in
// so the tests drive them; the page uses the global ones.
export function debounce(action, wait, timers = globalThis) {
	let timer = null;
	let pending = null;
	function run() {
		timer = null;
		const args = pending;
		pending = null;
		action(...args);
	}
	return {
		call(...args) {
			if (timer !== null) timers.clearTimeout(timer);
			pending = args;
			timer = timers.setTimeout(run, wait);
		},
		// Saves at once what waits, as when the page is left in the middle of the delay.
		flush() {
			if (timer === null) return;
			timers.clearTimeout(timer);
			run();
		},
		cancel() {
			if (timer !== null) timers.clearTimeout(timer);
			timer = null;
			pending = null;
		},
	};
}
