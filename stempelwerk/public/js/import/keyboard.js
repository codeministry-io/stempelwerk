// The keyboard of the import overview, the same keys in every width: one table of the shortcuts, the command a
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
// The desk's own shortcuts checked at v16.61.0 and left alone: ctrl+s, ctrl+k, ctrl+g, shift+/ (the desk's shortcut
// dialog, which lists the rows of this table under the page), escape/esc, enter (a confirm dialog), ctrl+down,
// ctrl+up, shift+ctrl+r, shift+t (keyboard.js:226-305, :371-385), and Alt with a key of key_map for the menu and
// sidebar (alt_keyboard_shortcuts.js:38-58), which holds no letter, so Alt+R is free; the arrows are not taken
// there either, as nothing there underlines them.

// The rows of the shortcut help in its order. `keys` are what the help shows and `desk` the names add_shortcut
// lists them under; the keys of the list have no name the desk could list.
export const SHORTCUTS = Object.freeze([
	{ keys: ["F6", "Shift+F6"], desk: ["f6", "shift+f6"], text: () => __("Move to the next or previous region") },
	{ keys: ["↑", "↓", "Home", "End"], desk: [], text: () => __("Move in the list") },
	{ keys: ["←", "→"], desk: [], text: () => __("Move into the controls of the entry and back") },
	{ keys: ["Enter"], desk: [], text: () => __("Open the Timesheet of the entry") },
	{ keys: ["M"], desk: ["m"], text: () => __("Map the entry") },
	{ keys: ["[", "]"], desk: ["[", "]"], text: () => __("Previous or next unmapped entry") },
	{ keys: ["/"], desk: ["/"], text: () => __("Filter by customer") },
	{ keys: ["Alt+←", "Alt+→"], desk: ["alt+left", "alt+right"], text: () => __("Previous or next period") },
	{ keys: ["Alt+R"], desk: ["alt+r"], text: () => __("Fetch now") },
	{ keys: ["?"], desk: [], text: () => __("Show the keyboard shortcuts") },
]);

// The key the bundle provides the desk's page object under ({ set_title, add_menu_item, … }), for the menu of the
// page's head and so the shortcuts are listed for this page; null outside the desk.
export const PAGE_KEY = "stempelwerk.import.page";

const SYMBOLS = { "[": "previous_unmapped", "]": "next_unmapped", "/": "filter", "?": "help" };
const IN_LIST = {
	ArrowUp: "row_previous",
	ArrowDown: "row_next",
	Home: "row_first",
	End: "row_last",
	ArrowLeft: "control_previous",
	ArrowRight: "control_next",
};

// The command of a key event, or null. `where` says where the focus is ({ editable, dialog, row, control },
// focus_where): a dialog keeps every key for itself; a field keeps every key but F6, which has no meaning in text
// and is the way out; the keys of the list count on a row and on the controls inside it.
export function command_for(event, where = {}) {
	if (!event || event.defaultPrevented || event.isComposing || where.dialog) return null;
	const key = String(event.key || "");
	const ctrl = Boolean(event.ctrlKey || event.metaKey);
	const alt = Boolean(event.altKey);
	const shift = Boolean(event.shiftKey);
	if (key === "F6" && !ctrl && !alt) return shift ? "previous_region" : "next_region";
	if (where.editable) return null;
	if (alt && !ctrl && !shift) {
		if (key === "ArrowLeft") return "previous_period";
		if (key === "ArrowRight") return "next_period";
		if (event.code === "KeyR") return "fetch";
	}
	// A bracket, a slash or a question mark is typed with Option, AltGr (Ctrl+Alt) or Shift on many layouts; only
	// Cmd or a bare Ctrl make it another shortcut.
	if (SYMBOLS[key]) return event.metaKey || (event.ctrlKey && !alt) ? null : SYMBOLS[key];
	if (ctrl || alt || shift) return null;
	if (where.row) {
		if (IN_LIST[key]) return IN_LIST[key];
		// On a link or a button of the row, Enter is that control's own key.
		if (key === "Enter" && !where.control) return "open";
	}
	return key.toLowerCase() === "m" ? "map" : null;
}

const FIELDS = 'input, select, textarea, [contenteditable=""], [contenteditable="true"]';
const DIALOGS = '[role="dialog"], [role="alertdialog"], .modal';
const ROW = "[data-key]";

// Where the focus is: in a field, in a dialog (the page's own sheets and forms, or an open dialog of the desk),
// on a row of the list or on a control inside one.
export function focus_where(target, dialog_open) {
	const element = target || {};
	const matches = (selector) => typeof element.matches === "function" && element.matches(selector);
	const inside = (selector) => typeof element.closest === "function" && Boolean(element.closest(selector));
	const row = inside(ROW);
	return {
		editable: Boolean(matches(FIELDS) || element.isContentEditable),
		dialog: Boolean(dialog_open || inside(DIALOGS)),
		row,
		control: row && !matches(ROW),
	};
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

// The row the keys of the list move to from `index` among `count`; -1 is no row. The ends stop, they do not wrap.
export function row_index(command, index, count) {
	if (!count) return null;
	if (command === "row_first") return 0;
	if (command === "row_last") return count - 1;
	if (command === "row_next") return Math.min(index + 1, count - 1);
	if (command === "row_previous") return index < 0 ? count - 1 : Math.max(index - 1, 0);
	return null;
}

// The control of a row the arrows move to from `index` among `count` controls; -1 is the row itself, which the
// left arrow comes back to.
export function control_index(index, count, step) {
	return Math.max(-1, Math.min(index + step, count - 1));
}

// The region F6 moves to among `count`, wrapping at either end; from outside them, the first or the last.
export function region_index(current, count, step) {
	if (!count) return null;
	if (current < 0) return step > 0 ? 0 : count - 1;
	return (current + step + count) % count;
}

// The key of the unmapped entry before or after the one in focus, in the order of the list, or null. Without an
// entry in focus, ] starts at the top and [ at the bottom.
export function neighbour_unmapped(entries, focused, step) {
	const all = entries || [];
	const at = all.findIndex((entry) => entry.timesheet === focused);
	const from = at < 0 ? (step > 0 ? -1 : all.length) : at;
	for (let index = from + step; index >= 0 && index < all.length; index += step) {
		if (all[index].state === "unmapped") return all[index].timesheet;
	}
	return null;
}

function say(store, text) {
	store.announce(text);
	return false;
}

function map(store, helpers) {
	const key = helpers.focused_entry();
	if (!key) return say(store, __("Move to an entry of the list first."));
	return store.open_mapping(key) || say(store, __("This entry needs no mapping."));
}

function unmapped(store, helpers, step) {
	const entries = store.state.list ? store.state.list.entries : [];
	const key = neighbour_unmapped(entries, helpers.focused_entry(), step);
	if (key) return helpers.focus_entry(key);
	return say(store, step > 0 ? __("There is no unmapped entry after this one.") : __("There is no unmapped entry before this one."));
}

async function period(store, helpers, step) {
	await store.shift_period(step);
	store.announce(__("Period: {0}", [helpers.period_label()]));
	return true;
}

const RUN = {
	row_previous: (store, helpers) => helpers.move_row("row_previous"),
	row_next: (store, helpers) => helpers.move_row("row_next"),
	row_first: (store, helpers) => helpers.move_row("row_first"),
	row_last: (store, helpers) => helpers.move_row("row_last"),
	control_previous: (store, helpers) => helpers.move_control(-1),
	control_next: (store, helpers) => helpers.move_control(1),
	open: (store, helpers) => helpers.open_entry(helpers.focused_entry()),
	map,
	previous_unmapped: (store, helpers) => unmapped(store, helpers, -1),
	next_unmapped: (store, helpers) => unmapped(store, helpers, 1),
	filter: (store, helpers) => helpers.show_filter(),
	help: (store, helpers) => helpers.show_help(),
	previous_period: (store, helpers) => period(store, helpers, -1),
	next_period: (store, helpers) => period(store, helpers, 1),
	fetch: (store) => store.fetch_now(),
	next_region: (store, helpers) => helpers.focus_region(1),
	previous_region: (store, helpers) => helpers.focus_region(-1),
};

// Runs a command through the store, and says its result where the store does not, so a screen reader hears it.
// `helpers` are the shell's few steps in the page: focused_entry(), focus_entry(key), move_row(command),
// move_control(step), open_entry(key), focus_region(step), show_filter(), show_help() and period_label().
export async function run_command(command, store, helpers) {
	const run = RUN[command];
	return run ? run(store, helpers) : false;
}
