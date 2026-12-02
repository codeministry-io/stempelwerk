// The keyboard of the billing page (design.md, "Tastatur, überall gleich"): one table of the shortcuts, the command a
// key event is, where the focus is, and what each command does through the store. The shell binds it once; the
// shortcut help and the desk's own shortcut dialog are both built from the same table, so neither can drift.
//
// Why the page listens itself and lists its shortcuts in the desk only inertly: the desk names a key by its keyCode
// (frappe.ui.keys.get_key, frappe/public/js/frappe/ui/keyboard.js:187-211 at v16.61.0), and its key_map (:308-330)
// has no F6, so F6 (keyCode 117) arrives as "u", and "[" or "]" arrive as "û" or "ý", or as "alt+5" or "alt+ctrl+8" on
// a German keyboard. The command here is read from KeyboardEvent.key (and .code for Alt+R, since Option+R types "®"
// on a Mac), which holds on every layout. add_shortcut (:35-81) still lists each shortcut in the desk's "Keyboard
// Shortcuts" dialog under the page, with an action that does nothing and keeps the browser's default.
//
// The desk's own shortcuts checked at v16.61.0 and left alone: ctrl+s, ctrl+k, ctrl+g, shift+/ (the shortcut dialog,
// so "?" stays the desk's), escape/esc, enter (a confirm dialog), ctrl+down, ctrl+up, shift+ctrl+r, shift+t
// (keyboard.js:226-305, :371-385), and Alt with a key of key_map for the menu and sidebar
// (alt_keyboard_shortcuts.js:38-58), which holds no letter, so Alt+R is free; the arrows are not taken there either,
// as nothing there underlines them.

import { UNASSIGNED_KEY, customer_view, selection_title } from "./customer_list.js";
import { is_unassigned } from "./route.js";

// The rows of design.md in its order. `keys` are what the help shows, `desk` the names add_shortcut lists them
// under, `command` what the shell runs; a row without a command is handled where the focus is (the lists and their
// roving tabindex) or by the desk ("?"), and is listed so the help is complete.
export const SHORTCUTS = Object.freeze([
	{ keys: ["F6", "Shift+F6"], desk: ["f6", "shift+f6"], command: "region", text: () => __("Move to the next or previous region") },
	{ keys: ["↑", "↓", "Home", "End"], desk: [], command: null, text: () => __("Move in the list") },
	{ keys: ["Enter"], desk: [], command: null, text: () => __("Open the customer and move to its entries") },
	{ keys: ["Space", "Shift+↑", "Shift+↓", "Ctrl+A"], desk: [], command: null, text: () => __("Select entries") },
	{ keys: ["X"], desk: ["x"], command: "exclude", text: () => __("Exclude the selected entries") },
	{ keys: ["U"], desk: ["u"], command: "include", text: () => __("Take the selected entries back in") },
	{ keys: ["M"], desk: ["m"], command: "map", text: () => __("Map an unmapped entry") },
	{ keys: ["[", "]"], desk: ["[", "]"], command: "customer", text: () => __("Previous or next customer") },
	{ keys: ["V"], desk: ["v"], command: "toggle_tab", text: () => __("Switch between entries and preview") },
	{ keys: ["/"], desk: ["/"], command: "filter", text: () => __("Filter the customer list") },
	{ keys: ["Alt+←", "Alt+→"], desk: ["alt+left", "alt+right"], command: "period", text: () => __("Previous or next period") },
	{ keys: ["Ctrl+Enter"], desk: ["ctrl+enter"], command: "create_draft", text: () => __("Create the draft") },
	{ keys: ["Alt+R"], desk: ["alt+r"], command: "fetch", text: () => __("Fetch now") },
	{ keys: ["?"], desk: [], command: null, text: () => __("Show the keyboard shortcuts") },
]);

// The key the bundle provides the desk's page object under, so the shortcuts are listed for this page.
export const PAGE_KEY = "stempelwerk.billing.page";

const LETTERS = { x: "exclude", u: "include", m: "map", v: "toggle_tab" };
const SYMBOLS = { "[": "previous_customer", "]": "next_customer", "/": "filter" };

// The command of a key event, or null. `where` says where the focus is ({ editable, dialog }, focus_where): a
// dialog keeps every key for itself, a field keeps every key but F6, which has no meaning in text and is the way out.
export function command_for(event, where = {}) {
	if (!event || event.defaultPrevented || event.isComposing || where.dialog) return null;
	const key = String(event.key || "");
	const ctrl = Boolean(event.ctrlKey || event.metaKey);
	const alt = Boolean(event.altKey);
	const shift = Boolean(event.shiftKey);
	if (key === "F6" && !ctrl && !alt) return shift ? "previous_region" : "next_region";
	if (where.editable) return null;
	if (key === "Enter" && ctrl && !alt && !shift) return "create_draft";
	if (alt && !ctrl && !shift) {
		if (key === "ArrowLeft") return "previous_period";
		if (key === "ArrowRight") return "next_period";
		if (event.code === "KeyR") return "fetch";
	}
	// A bracket or slash is typed with Option, AltGr (Ctrl+Alt) or Shift on many layouts; only Cmd or a bare Ctrl
	// make it another shortcut.
	if (SYMBOLS[key]) return event.metaKey || (event.ctrlKey && !alt) ? null : SYMBOLS[key];
	if (ctrl || alt || shift) return null;
	return LETTERS[key.toLowerCase()] || null;
}

const FIELDS = 'input, select, textarea, [contenteditable=""], [contenteditable="true"]';
const DIALOGS = '[role="dialog"], [role="alertdialog"], .modal';

// Where the focus is: in a field, or in a dialog (the page's own sheets and forms, or an open dialog of the desk).
export function focus_where(target, dialog_open) {
	const element = target || {};
	const matches = typeof element.matches === "function" && element.matches(FIELDS);
	const inside = typeof element.closest === "function" && Boolean(element.closest(DIALOGS));
	return { editable: Boolean(matches || element.isContentEditable), dialog: Boolean(dialog_open || inside) };
}

function key_label(label, mac) {
	return mac ? label.replace("Ctrl+", "⌘+").replace("Alt+", "⌥+").replace("Shift+", "⇧+") : label;
}

// The rows of the shortcut help, in the table's order, with the modifiers named as the system names them.
export function help_rows(mac) {
	return SHORTCUTS.map((row) => ({ keys: row.keys.map((label) => key_label(label, mac)), text: row.text() }));
}

// What the desk's shortcut dialog lists for the page: each name of the table with its description.
export function desk_listing() {
	return SHORTCUTS.flatMap((row) => row.desk.map((shortcut) => ({ shortcut, description: row.text() })));
}

// Lists the shortcuts in the desk (when there is one) and listens for keys on the target; answers the function that
// undoes both.
export function bind_keyboard({ keys, page, target, on_key }) {
	const listing = keys && page ? desk_listing() : [];
	for (const { shortcut, description } of listing) keys.add_shortcut({ shortcut, description, page, action: () => false });
	target.addEventListener("keydown", on_key);
	return () => {
		target.removeEventListener("keydown", on_key);
		for (const { shortcut } of listing) keys.off(shortcut, page);
	};
}

// The customer before or after the open one, in the order the list shows them (the pinned entry first), or null.
// Without an open customer, ] starts at the top and [ at the bottom.
export function neighbour_customer(overview, route, step) {
	const view = customer_view(overview, { filter: route.filter });
	const order = [
		...(view.pinned ? [UNASSIGNED_KEY] : []),
		...view.rows.map((row) => row.customer),
		...(view.quiet_open ? view.quiet.map((row) => row.customer) : []),
	];
	if (!order.length) return null;
	const index = order.indexOf(route.customer);
	if (index < 0) return step > 0 ? order[0] : order[order.length - 1];
	return order[index + step] || null;
}

// The entries X, U and M act on (design.md, "X · U · M"): the selection when there is one, else the entry row that
// holds the focus, else none. A focused, unselected row is what a keyboard user points at; asking them to select it
// first would make the single-entry case two keys long.
export function acting_on(selection, focused) {
	if (selection && selection.length) return [...selection];
	return focused ? [focused] : [];
}

// The region F6 moves to among `count`, wrapping at either end; from outside them, the first or the last.
export function region_index(current, count, step) {
	if (!count) return null;
	if (current < 0) return step > 0 ? 0 : count - 1;
	return (current + step + count) % count;
}

function say(store, text) {
	store.announce(text);
	return false;
}

// What X, U and M act on, from the store's selection and the row the shell reports as focused.
function pool(store, helpers) {
	return acting_on(store.state.selection, helpers.focused_entry ? helpers.focused_entry() : null);
}

// X opens the exclusion and says for how many entries, as the form holds them (an excluded one is not again).
function exclude(store, helpers) {
	const chosen = pool(store, helpers);
	if (!store.open_exclude(undefined, chosen)) return say(store, __("Select the entries to exclude first."));
	const form = store.state.form;
	const count = form && form.references ? form.references.length : chosen.length;
	store.announce(count === 1 ? __("Exclude 1 entry: choose a reason.") : __("Exclude {0} entries: choose a reason.", [count]));
	return true;
}

async function include(store, helpers) {
	const focused = helpers.focused_entry ? helpers.focused_entry() : null;
	if (await store.include(undefined, pool(store, helpers))) {
		// A row taken back leaves the excluded group for the list as a new element; the focus follows it there
		// instead of falling to the body with the old one.
		if (focused) store.request_focus(focused);
		return true;
	}
	// A refusal was said by the store with the server's reason; only "nothing to take back in" is said here.
	return store.state.change_error ? false : say(store, __("Select excluded entries to take back in first."));
}

function create_draft(store) {
	const { route } = store.state;
	if (!route.customer) return say(store, __("Choose a customer first."));
	if (is_unassigned(route)) return say(store, __("Entries without a customer cannot be billed. Map them first."));
	return store.create_draft();
}

async function neighbour(store, step) {
	const name = neighbour_customer(store.state.overview, store.state.route, step);
	if (!name) return say(store, step > 0 ? __("There is no next customer.") : __("There is no previous customer."));
	await store.select_customer(name);
	store.announce(__("{0} opened.", [selection_title({ customer: name })]));
	return true;
}

async function toggle_tab(store) {
	if (!store.state.route.customer) return false;
	await store.toggle_tab();
	store.announce(store.state.route.tab === "preview" ? __("Preview shown.") : __("Entries shown."));
	return true;
}

async function period(store, helpers, step) {
	await store.shift_period(step);
	store.announce(__("Period: {0}", [helpers.period_label()]));
	return true;
}

const RUN = {
	exclude,
	include,
	map: (store, helpers) =>
		store.open_mapping(undefined, undefined, pool(store, helpers)) || say(store, __("No entry of this customer needs a mapping.")),
	create_draft,
	previous_customer: (store) => neighbour(store, -1),
	next_customer: (store) => neighbour(store, 1),
	toggle_tab,
	filter: (store, helpers) => helpers.focus_filter(),
	previous_period: (store, helpers) => period(store, helpers, -1),
	next_period: (store, helpers) => period(store, helpers, 1),
	fetch: (store) => store.fetch_now(),
	next_region: (store, helpers) => helpers.focus_region(1),
	previous_region: (store, helpers) => helpers.focus_region(-1),
};

// Runs a command through the store, and says its result where the store does not (design.md, "Barrierefreiheit").
// `helpers` are the shell's few DOM steps: focus_region(step), focus_filter() and period_label().
export async function run_command(command, store, helpers) {
	const run = RUN[command];
	return run ? run(store, helpers) : false;
}
