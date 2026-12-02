import { describe, expect, test } from "bun:test";
import {
	PAGE_KEY,
	SHORTCUTS,
	bind_keyboard,
	command_for,
	control_index,
	desk_listing,
	focus_where,
	help_rows,
	neighbour_unmapped,
	region_index,
	row_index,
	run_command,
} from "../../public/js/import/keyboard.js";
import { sticky_offset } from "../../public/js/import/layout.js";
import { ENTRIES } from "./fixtures.js";

function key(name, extra = {}) {
	return { key: name, code: "", ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, defaultPrevented: false, isComposing: false, ...extra };
}

const ANYWHERE = { editable: false, dialog: false, row: false, control: false };
const ON_ROW = { ...ANYWHERE, row: true };
const IN_ROW = { ...ANYWHERE, row: true, control: true };

describe("the one table of the shortcuts", () => {
	test("lists the keys of the page in the order of the help, and none of the removed ones", () => {
		expect(SHORTCUTS.map((row) => row.keys)).toEqual([
			["F6", "Shift+F6"],
			["↑", "↓", "Home", "End"],
			["←", "→"],
			["Enter"],
			["M"],
			["[", "]"],
			["/"],
			["Alt+←", "Alt+→"],
			["Alt+R"],
			["?"],
		]);
		const all = SHORTCUTS.flatMap((row) => row.keys);
		for (const gone of ["X", "U", "V", "Space", "Shift+↑", "Shift+↓", "Ctrl+A", "Ctrl+Enter"]) expect(all).not.toContain(gone);
	});

	test("every row says what it does", () => {
		expect(help_rows(false).map((row) => row.text)).toEqual([
			"Move to the next or previous region",
			"Move in the list",
			"Move into the controls of the entry and back",
			"Open the Timesheet of the entry",
			"Map the entry",
			"Previous or next unmapped entry",
			"Filter by customer",
			"Previous or next period",
			"Fetch now",
			"Show the keyboard shortcuts",
		]);
	});

	test("the modifiers are named as the system names them", () => {
		expect(help_rows(false)[7].keys).toEqual(["Alt+←", "Alt+→"]);
		expect(help_rows(true)[7].keys).toEqual(["⌥+←", "⌥+→"]);
		expect(help_rows(true)[0].keys).toEqual(["F6", "⇧+F6"]);
	});

	test("the desk lists what it can name, each with its description", () => {
		expect(desk_listing().map((row) => row.shortcut)).toEqual(["f6", "shift+f6", "m", "[", "]", "/", "alt+left", "alt+right", "alt+r"]);
		expect(desk_listing()[2].description).toBe("Map the entry");
		expect(PAGE_KEY).toBe("stempelwerk.import.page");
	});
});

describe("the command of a key", () => {
	test.each([
		["F6", {}, "next_region"],
		["F6", { shiftKey: true }, "previous_region"],
		["ArrowLeft", { altKey: true }, "previous_period"],
		["ArrowRight", { altKey: true }, "next_period"],
		["®", { altKey: true, code: "KeyR" }, "fetch"],
		["r", { altKey: true, code: "KeyR" }, "fetch"],
		["[", {}, "previous_unmapped"],
		["]", {}, "next_unmapped"],
		["[", { altKey: true }, "previous_unmapped"],
		["]", { altKey: true, ctrlKey: true }, "next_unmapped"],
		["/", {}, "filter"],
		["/", { shiftKey: true }, "filter"],
		["?", { shiftKey: true }, "help"],
		["m", {}, "map"],
		["M", {}, "map"],
	])("%p with %j is %p anywhere on the page", (name, extra, command) => {
		expect(command_for(key(name, extra), ANYWHERE)).toBe(command);
		expect(command_for(key(name, extra))).toBe(command);
	});

	test.each([
		["ArrowUp", "row_previous"],
		["ArrowDown", "row_next"],
		["Home", "row_first"],
		["End", "row_last"],
		["ArrowLeft", "control_previous"],
		["ArrowRight", "control_next"],
	])("%p is %p on a row and on a control of it, and nothing elsewhere", (name, command) => {
		expect(command_for(key(name), ON_ROW)).toBe(command);
		expect(command_for(key(name), IN_ROW)).toBe(command);
		expect(command_for(key(name), ANYWHERE)).toBeNull();
		expect(command_for(key(name, { shiftKey: true }), ON_ROW)).toBeNull();
	});

	test("Enter opens the Timesheet from the row itself; on a control it stays the control's own key", () => {
		expect(command_for(key("Enter"), ON_ROW)).toBe("open");
		expect(command_for(key("Enter"), IN_ROW)).toBeNull();
		expect(command_for(key("Enter"), ANYWHERE)).toBeNull();
		expect(command_for(key("Enter", { ctrlKey: true }), ON_ROW)).toBeNull();
	});

	test("the removed keys do nothing", () => {
		for (const name of ["x", "u", "v", " "]) expect(command_for(key(name), ON_ROW)).toBeNull();
		expect(command_for(key("a", { ctrlKey: true }), ON_ROW)).toBeNull();
		expect(command_for(key("ArrowDown", { shiftKey: true }), ON_ROW)).toBeNull();
	});

	test("a field keeps every key but F6, a dialog keeps them all", () => {
		const field = { ...ANYWHERE, editable: true };
		expect(command_for(key("m"), field)).toBeNull();
		expect(command_for(key("/"), field)).toBeNull();
		expect(command_for(key("ArrowLeft", { altKey: true }), field)).toBeNull();
		expect(command_for(key("F6"), field)).toBe("next_region");
		expect(command_for(key("F6"), { ...ANYWHERE, dialog: true })).toBeNull();
		expect(command_for(key("m"), { ...ANYWHERE, dialog: true })).toBeNull();
	});

	test("another shortcut of the browser or the desk is left alone", () => {
		expect(command_for(key("m", { ctrlKey: true }))).toBeNull();
		expect(command_for(key("m", { metaKey: true }))).toBeNull();
		expect(command_for(key("m", { altKey: true }))).toBeNull();
		expect(command_for(key("M", { shiftKey: true }))).toBeNull();
		expect(command_for(key("[", { metaKey: true }))).toBeNull();
		expect(command_for(key("/", { ctrlKey: true }))).toBeNull();
		expect(command_for(key("?", { ctrlKey: true, shiftKey: true }))).toBeNull();
		expect(command_for(key("F6", { ctrlKey: true }))).toBeNull();
		expect(command_for(key("F6", { altKey: true }))).toBeNull();
		expect(command_for(key("ArrowLeft", { altKey: true, shiftKey: true }))).toBeNull();
		expect(command_for(key("r", { altKey: true, ctrlKey: true, code: "KeyR" }))).toBeNull();
	});

	test("a key already handled, a key of an input method and no event are no command", () => {
		expect(command_for(key("m", { defaultPrevented: true }))).toBeNull();
		expect(command_for(key("m", { isComposing: true }))).toBeNull();
		expect(command_for(null)).toBeNull();
		expect(command_for({})).toBeNull();
	});
});

describe("where the focus is", () => {
	function element({ field = false, dialog = false, row = false, is_row = false, editable = false } = {}) {
		return {
			isContentEditable: editable,
			matches: (selector) => (selector.includes("input") ? field : selector === "[data-key]" ? is_row : false),
			closest: (selector) => (selector.includes("dialog") ? (dialog ? {} : null) : selector === "[data-key]" ? (row ? {} : null) : null),
		};
	}

	test("in a field, in a dialog, on a row or on a control of a row", () => {
		expect(focus_where(element())).toEqual(ANYWHERE);
		expect(focus_where(element({ field: true }))).toEqual({ ...ANYWHERE, editable: true });
		expect(focus_where(element({ editable: true }))).toEqual({ ...ANYWHERE, editable: true });
		expect(focus_where(element({ dialog: true }))).toEqual({ ...ANYWHERE, dialog: true });
		expect(focus_where(element({ row: true, is_row: true }))).toEqual(ON_ROW);
		expect(focus_where(element({ row: true }))).toEqual(IN_ROW);
	});

	test("an open dialog of the desk counts wherever the focus is; no target is nowhere", () => {
		expect(focus_where(element(), true).dialog).toBe(true);
		expect(focus_where(null)).toEqual(ANYWHERE);
		expect(focus_where({})).toEqual(ANYWHERE);
	});
});

describe("moving", () => {
	test("in the list: up and down stop at the ends, Home and End jump", () => {
		expect(row_index("row_next", 0, 4)).toBe(1);
		expect(row_index("row_next", 3, 4)).toBe(3);
		expect(row_index("row_previous", 2, 4)).toBe(1);
		expect(row_index("row_previous", 0, 4)).toBe(0);
		expect(row_index("row_first", 3, 4)).toBe(0);
		expect(row_index("row_last", 0, 4)).toBe(3);
		expect(row_index("row_next", -1, 4)).toBe(0);
		expect(row_index("row_previous", -1, 4)).toBe(3);
		expect(row_index("row_next", 0, 0)).toBeNull();
		expect(row_index("other", 0, 4)).toBeNull();
	});

	test("in a row: right goes into its controls, left comes back to the row", () => {
		// -1 is the row itself.
		expect(control_index(-1, 2, 1)).toBe(0);
		expect(control_index(0, 2, 1)).toBe(1);
		expect(control_index(1, 2, 1)).toBe(1);
		expect(control_index(1, 2, -1)).toBe(0);
		expect(control_index(0, 2, -1)).toBe(-1);
		expect(control_index(-1, 2, -1)).toBe(-1);
		expect(control_index(-1, 0, 1)).toBe(-1);
	});

	test("between the regions F6 wraps at either end", () => {
		expect(region_index(0, 3, 1)).toBe(1);
		expect(region_index(2, 3, 1)).toBe(0);
		expect(region_index(0, 3, -1)).toBe(2);
		expect(region_index(-1, 3, 1)).toBe(0);
		expect(region_index(-1, 3, -1)).toBe(2);
		expect(region_index(0, 0, 1)).toBeNull();
	});

	test("to the unmapped entry before or after the one in focus, in the order of the list", () => {
		// The fixtures: unmapped, mapped, mapped, unmapped.
		const [first, mapped, , last] = ENTRIES.map((entry) => entry.timesheet);
		expect(neighbour_unmapped(ENTRIES, first, 1)).toBe(last);
		expect(neighbour_unmapped(ENTRIES, last, -1)).toBe(first);
		expect(neighbour_unmapped(ENTRIES, mapped, 1)).toBe(last);
		expect(neighbour_unmapped(ENTRIES, mapped, -1)).toBe(first);
		expect(neighbour_unmapped(ENTRIES, last, 1)).toBeNull();
		expect(neighbour_unmapped(ENTRIES, first, -1)).toBeNull();
		expect(neighbour_unmapped(ENTRIES, null, 1)).toBe(first);
		expect(neighbour_unmapped(ENTRIES, null, -1)).toBe(last);
		expect(neighbour_unmapped(ENTRIES, "TS-unknown", 1)).toBe(first);
		expect(neighbour_unmapped([], null, 1)).toBeNull();
		expect(neighbour_unmapped(undefined, null, 1)).toBeNull();
	});
});

describe("what a command does", () => {
	function setup({ focused = null, opens = true, entries = ENTRIES } = {}) {
		const calls = [];
		const note = (name) => (...args) => {
			calls.push([name, ...args]);
			return true;
		};
		const store = {
			state: { list: entries ? { entries } : null, announcement: "" },
			announce: (text) => (store.state.announcement = text),
			open_mapping: (...args) => (calls.push(["open_mapping", ...args]), opens),
			shift_period: async (step) => calls.push(["shift_period", step]),
			fetch_now: note("fetch_now"),
		};
		const helpers = {
			focused_entry: () => focused,
			focus_entry: note("focus_entry"),
			move_row: note("move_row"),
			move_control: note("move_control"),
			open_entry: note("open_entry"),
			focus_region: note("focus_region"),
			show_filter: note("show_filter"),
			show_help: note("show_help"),
			period_label: () => "November 2026",
		};
		return { calls, store, helpers, run: (command) => run_command(command, store, helpers) };
	}

	test("the keys of the list go to the list", async () => {
		const { calls, run } = setup({ focused: "TS-1" });
		for (const command of ["row_previous", "row_next", "row_first", "row_last"]) await run(command);
		await run("control_previous");
		await run("control_next");
		await run("open");
		expect(calls).toEqual([
			["move_row", "row_previous"],
			["move_row", "row_next"],
			["move_row", "row_first"],
			["move_row", "row_last"],
			["move_control", -1],
			["move_control", 1],
			["open_entry", "TS-1"],
		]);
	});

	test("M opens the mapping of the entry in focus", async () => {
		const { calls, run } = setup({ focused: "TS-2026-00048" });
		expect(await run("map")).toBe(true);
		expect(calls).toEqual([["open_mapping", "TS-2026-00048"]]);
	});

	test("M without an entry in focus, or on a mapped one, says why nothing opens", async () => {
		const nowhere = setup();
		expect(await nowhere.run("map")).toBe(false);
		expect(nowhere.store.state.announcement).toBe("Move to an entry of the list first.");
		expect(nowhere.calls).toEqual([]);
		const mapped = setup({ focused: "TS-2026-00047", opens: false });
		expect(await mapped.run("map")).toBe(false);
		expect(mapped.store.state.announcement).toBe("This entry needs no mapping.");
	});

	test("[ and ] move the focus to the unmapped entry before or after", async () => {
		const { calls, run, store } = setup({ focused: "TS-2026-00048" });
		expect(await run("next_unmapped")).toBe(true);
		expect(calls).toEqual([["focus_entry", "TS-2026-00045"]]);
		expect(await run("previous_unmapped")).toBe(false);
		expect(store.state.announcement).toBe("There is no unmapped entry before this one.");
		const last = setup({ focused: "TS-2026-00045" });
		expect(await last.run("next_unmapped")).toBe(false);
		expect(last.store.state.announcement).toBe("There is no unmapped entry after this one.");
		const empty = setup({ entries: null });
		expect(await empty.run("next_unmapped")).toBe(false);
	});

	test("/ opens the customer filter, ? the shortcuts, F6 moves between the regions", async () => {
		const { calls, run } = setup();
		await run("filter");
		await run("help");
		await run("next_region");
		await run("previous_region");
		expect(calls).toEqual([["show_filter"], ["show_help"], ["focus_region", 1], ["focus_region", -1]]);
	});

	test("Alt with an arrow moves the period and says which one is shown", async () => {
		const { calls, run, store } = setup();
		await run("previous_period");
		await run("next_period");
		expect(calls).toEqual([
			["shift_period", -1],
			["shift_period", 1],
		]);
		expect(store.state.announcement).toBe("Period: November 2026");
	});

	test("Alt+R fetches, and an unknown command does nothing", async () => {
		const { calls, run } = setup();
		expect(await run("fetch")).toBe(true);
		expect(await run("select_all")).toBe(false);
		expect(calls).toEqual([["fetch_now"]]);
	});
});

describe("binding the keyboard", () => {
	function target() {
		const handlers = [];
		return { handlers, addEventListener: (name, handler) => handlers.push([name, handler]), removeEventListener: (name, handler) => handlers.splice(handlers.findIndex((each) => each[1] === handler), 1) };
	}

	test("listens for keys and lists the shortcuts in the desk, inertly, until it is undone", () => {
		const listed = [];
		const off = [];
		const keys = { add_shortcut: (options) => listed.push(options), off: (shortcut, page) => off.push([shortcut, page]) };
		const page = { name: "page" };
		const where = target();
		const on_key = () => {};
		const undo = bind_keyboard({ keys, page, target: where, on_key });
		expect(where.handlers).toEqual([["keydown", on_key]]);
		expect(listed.map((each) => each.shortcut)).toEqual(desk_listing().map((each) => each.shortcut));
		expect(listed.every((each) => each.page === page && each.action() === false)).toBe(true);
		undo();
		expect(where.handlers).toEqual([]);
		expect(off).toEqual(desk_listing().map((each) => [each.shortcut, page]));
	});

	test("outside the desk it only listens", () => {
		const where = target();
		const undo = bind_keyboard({ keys: null, page: null, target: where, on_key: () => {} });
		expect(where.handlers).toHaveLength(1);
		undo();
		expect(where.handlers).toEqual([]);
	});
});

describe("what sticks below the head of the desk", () => {
	test("a sticky head pushes the toolbar down by its height and its own offset", () => {
		expect(sticky_offset({ position: "sticky", top: "0px" }, 48)).toBe(48);
		expect(sticky_offset({ position: "sticky", top: "12px" }, 48.4)).toBe(60);
		expect(sticky_offset({ position: "fixed", top: "auto" }, 48)).toBe(48);
	});

	test("a head that scrolls away, or none, pushes nothing", () => {
		expect(sticky_offset({ position: "static", top: "auto" }, 48)).toBe(0);
		expect(sticky_offset({ position: "relative", top: "0px" }, 48)).toBe(0);
		expect(sticky_offset(null, 48)).toBe(0);
		expect(sticky_offset({ position: "sticky", top: "0px" }, Number.NaN)).toBe(0);
	});
});
