import { describe, expect, test } from "bun:test";
import {
	SHORTCUTS,
	bind_keyboard,
	command_for,
	desk_listing,
	focus_where,
	help_rows,
	neighbour_customer,
	acting_on,
	region_index,
	run_command,
} from "../../public/js/billing/keyboard.js";
import { UNASSIGNED } from "../../public/js/billing/route.js";

const key = (value, modifiers = {}) => ({ key: value, code: "", defaultPrevented: false, ...modifiers });
const PAGE = { editable: false, dialog: false };

describe("which command a key is", () => {
	test("the table of shortcuts, outside fields and dialogs", () => {
		const cases = [
			[key("F6"), "next_region"],
			[key("F6", { shiftKey: true }), "previous_region"],
			[key("x"), "exclude"],
			[key("X"), "exclude"],
			[key("u"), "include"],
			[key("m"), "map"],
			[key("v"), "toggle_tab"],
			[key("["), "previous_customer"],
			[key("]"), "next_customer"],
			[key("/"), "filter"],
			[key("ArrowLeft", { altKey: true }), "previous_period"],
			[key("ArrowRight", { altKey: true }), "next_period"],
			[key("Enter", { ctrlKey: true }), "create_draft"],
			[key("Enter", { metaKey: true }), "create_draft"],
			[key("®", { altKey: true, code: "KeyR" }), "fetch"],
		];
		for (const [event, command] of cases) expect([event.key, command_for(event, PAGE)]).toEqual([event.key, command]);
	});

	test("brackets and the slash typed with Option, AltGr or Shift on other keyboard layouts still count", () => {
		expect(command_for(key("[", { altKey: true }), PAGE)).toBe("previous_customer");
		expect(command_for(key("]", { altKey: true, ctrlKey: true }), PAGE)).toBe("next_customer");
		expect(command_for(key("/", { shiftKey: true }), PAGE)).toBe("filter");
		expect(command_for(key("/", { ctrlKey: true }), PAGE)).toBe(null);
		expect(command_for(key("[", { metaKey: true }), PAGE)).toBe(null);
	});

	test("never a desk shortcut or a key the browser or a list keeps", () => {
		for (const event of [
			key("?", { shiftKey: true }),
			key("s", { ctrlKey: true }),
			key("k", { ctrlKey: true }),
			key("g", { ctrlKey: true }),
			key("x", { ctrlKey: true }),
			key("X", { shiftKey: true }),
			key("t", { shiftKey: true }),
			key("ArrowDown", { ctrlKey: true }),
			key("ArrowDown"),
			key("Home"),
			key("Enter"),
			key(" "),
			key("a", { ctrlKey: true }),
			key("Escape"),
			key("Enter", { ctrlKey: true, shiftKey: true }),
			key("ArrowLeft", { altKey: true, shiftKey: true }),
			key("q"),
			key(undefined),
		]) {
			expect([event.key, command_for(event, PAGE)]).toEqual([event.key, null]);
		}
	});

	test("in a field only the region keys act, in a dialog none, and a handled key never twice", () => {
		const field = { editable: true, dialog: false };
		expect(command_for(key("x"), field)).toBe(null);
		expect(command_for(key("Enter", { ctrlKey: true }), field)).toBe(null);
		expect(command_for(key("ArrowLeft", { altKey: true }), field)).toBe(null);
		expect(command_for(key("F6"), field)).toBe("next_region");
		expect(command_for(key("F6"), { editable: false, dialog: true })).toBe(null);
		expect(command_for(key("x"), { editable: false, dialog: true })).toBe(null);
		expect(command_for(key("x", { defaultPrevented: true }), PAGE)).toBe(null);
		expect(command_for(key("x", { isComposing: true }), PAGE)).toBe(null);
		expect(command_for(null, PAGE)).toBe(null);
		expect(command_for(key("x"))).toBe("exclude");
	});
});

describe("where the focus is", () => {
	const element = ({ tag = "div", editable = false, dialog = false } = {}) => ({
		matches: (selector) => selector.includes(tag) && tag !== "div",
		isContentEditable: editable,
		closest: (selector) => (dialog && selector.includes("dialog") ? {} : null),
	});

	test("an input, select, textarea or contenteditable is a field; inside role=dialog or an open desk dialog is a dialog", () => {
		expect(focus_where(element({ tag: "input" }), false)).toEqual({ editable: true, dialog: false });
		expect(focus_where(element({ tag: "select" }), false).editable).toBe(true);
		expect(focus_where(element({ tag: "textarea" }), false).editable).toBe(true);
		expect(focus_where(element({ editable: true }), false).editable).toBe(true);
		expect(focus_where(element({ dialog: true }), false)).toEqual({ editable: false, dialog: true });
		expect(focus_where(element(), true)).toEqual({ editable: false, dialog: true });
		expect(focus_where(element(), false)).toEqual({ editable: false, dialog: false });
		expect(focus_where(null, false)).toEqual({ editable: false, dialog: false });
		expect(focus_where({}, false)).toEqual({ editable: false, dialog: false });
	});
});

describe("the shortcut help and the desk's dialog come from the one table", () => {
	test("every command of the table has a row, and the rows follow the design's order", () => {
		const rows = help_rows(false);
		expect(rows.length).toBe(SHORTCUTS.length);
		expect(rows[0]).toEqual({ keys: ["F6", "Shift+F6"], text: "Move to the next or previous region" });
		expect(rows.find((row) => row.text === "Create the draft").keys).toEqual(["Ctrl+Enter"]);
		expect(rows.at(-1)).toEqual({ keys: ["?"], text: "Show the keyboard shortcuts" });
	});

	test("on a Mac the modifiers are said as the Mac says them", () => {
		const rows = help_rows(true);
		expect(rows.find((row) => row.text === "Create the draft").keys).toEqual(["⌘+Enter"]);
		expect(rows.find((row) => row.text === "Fetch now").keys).toEqual(["⌥+R"]);
		expect(rows[0].keys).toEqual(["F6", "⇧+F6"]);
	});

	test("the desk lists the page's own shortcuts and never the keys it owns itself", () => {
		const listing = desk_listing();
		const names = listing.map((entry) => entry.shortcut);
		expect(names).toContain("ctrl+enter");
		expect(names).toContain("alt+r");
		expect(names).not.toContain("shift+/");
		expect(names).not.toContain("up");
		for (const entry of listing) expect(entry.description).toBeTruthy();
	});

	test("binding lists the shortcuts in the desk inertly, listens on the target and lets go of both", () => {
		const added = [];
		const removed = [];
		const keys = { add_shortcut: (options) => added.push(options), off: (shortcut, page) => removed.push([shortcut, page]) };
		const listeners = [];
		const target = {
			addEventListener: (type, handler) => listeners.push([type, handler]),
			removeEventListener: (type, handler) => listeners.splice(listeners.findIndex((each) => each[1] === handler), 1),
		};
		const page = { name: "billing" };
		const on_key = () => {};
		const stop = bind_keyboard({ keys, page, target, on_key });
		expect(added.length).toBe(desk_listing().length);
		expect(added[0].page).toBe(page);
		expect(added[0].action()).toBe(false);
		expect(listeners).toEqual([["keydown", on_key]]);
		stop();
		expect(listeners).toEqual([]);
		expect(removed.length).toBe(added.length);
		expect(removed[0][1]).toBe(page);

		// Outside the desk nothing is listed, the keys still work.
		const bare = bind_keyboard({ keys: null, page: null, target, on_key });
		expect(listeners.length).toBe(1);
		bare();
		expect(listeners.length).toBe(0);
	});
});

describe("moving between customers and regions", () => {
	const overview = {
		customers: [
			{ customer: "Alpha AG", status: "ready" },
			{ customer: "Beta GmbH", status: "blocked" },
			{ customer: "Gamma KG", status: "nothing_open" },
		],
		unassigned: { entries: 2 },
	};

	test("[ and ] follow the list as it is shown, the pinned entry first", () => {
		const route = { customer: "Alpha AG", filter: "all" };
		expect(neighbour_customer(overview, route, -1)).toBe("Beta GmbH");
		expect(neighbour_customer(overview, route, 1)).toBe(null);
		expect(neighbour_customer(overview, { ...route, customer: "Beta GmbH" }, -1)).toBe(UNASSIGNED);
		expect(neighbour_customer(overview, { ...route, customer: null }, 1)).toBe(UNASSIGNED);
		expect(neighbour_customer(overview, { ...route, customer: null }, -1)).toBe("Alpha AG");
		expect(neighbour_customer(overview, { customer: "Alpha AG", filter: "nothing_open" }, 1)).toBe("Gamma KG");
		expect(neighbour_customer(null, route, 1)).toBe(null);
	});

	test("F6 wraps around the regions", () => {
		expect(region_index(-1, 3, 1)).toBe(0);
		expect(region_index(-1, 3, -1)).toBe(2);
		expect(region_index(2, 3, 1)).toBe(0);
		expect(region_index(0, 3, -1)).toBe(2);
		expect(region_index(0, 0, 1)).toBe(null);
	});
});

describe("running a command", () => {
	function fake(state = {}, results = {}) {
		const calls = [];
		const store = {
			state: {
				route: { customer: "Alpha AG", tab: "entries", filter: "all", period: { month: "2026-11" } },
				overview: { customers: [{ customer: "Alpha AG", status: "ready" }, { customer: "Beta GmbH", status: "ready" }] },
				selection: [],
				change_error: null,
				announcement: "",
				...state,
			},
			announce(text) {
				store.state.announcement = text;
			},
		};
		for (const name of ["open_exclude", "include", "request_focus", "open_mapping", "create_draft", "select_customer", "toggle_tab", "shift_period", "fetch_now"]) {
			store[name] = (...args) => {
				calls.push([name, ...args]);
				if (name === "toggle_tab") store.state.route = { ...store.state.route, tab: store.state.route.tab === "preview" ? "entries" : "preview" };
				return name in results ? results[name] : Promise.resolve(true);
			};
		}
		const helpers = {
			focus_region: (step) => calls.push(["focus_region", step]),
			focus_filter: () => calls.push(["focus_filter"]),
			period_label: () => "December 2026",
		};
		return { store, calls, helpers };
	}

	test("X, U and M act on the selection when there is one, else on the focused entry row", () => {
		expect(acting_on(["a", "b"], "c")).toEqual(["a", "b"]);
		expect(acting_on([], "c")).toEqual(["c"]);
		expect(acting_on([], null)).toEqual([]);
		expect(acting_on(undefined, undefined)).toEqual([]);
		// A copy: the store's selection is never handed out to be changed.
		const selection = ["a"];
		expect(acting_on(selection, null)).not.toBe(selection);
	});

	test("X opens the exclusion for the focused row without a selection and says for how many", async () => {
		let { store, calls, helpers } = fake({}, { open_exclude: true });
		helpers.focused_entry = () => "TS-1";
		await run_command("exclude", store, helpers);
		expect(calls).toEqual([["open_exclude", undefined, ["TS-1"]]]);
		expect(store.state.announcement).toBe("Exclude 1 entry: choose a reason.");

		({ store, calls, helpers } = fake({ selection: ["TS-1", "TS-2"] }, { open_exclude: true }));
		helpers.focused_entry = () => "TS-3";
		await run_command("exclude", store, helpers);
		expect(calls).toEqual([["open_exclude", undefined, ["TS-1", "TS-2"]]]);
		expect(store.state.announcement).toBe("Exclude 2 entries: choose a reason.");

		// What the form holds counts, not the pool: an excluded entry in the selection is not excluded again.
		({ store, calls, helpers } = fake({ selection: ["TS-1", "TS-2"], form: { kind: "exclude", references: ["TS-2"] } }, { open_exclude: true }));
		await run_command("exclude", store, helpers);
		expect(store.state.announcement).toBe("Exclude 1 entry: choose a reason.");
	});

	test("U and M pass the focused row on as what they act on", async () => {
		const { store, calls, helpers } = fake({}, { include: Promise.resolve(true), open_mapping: true });
		helpers.focused_entry = () => "TS-9";
		await run_command("include", store, helpers);
		await run_command("map", store, helpers);
		// The row taken back leaves the excluded group for the list, a new element: the focus is asked to follow it.
		expect(calls).toEqual([
			["include", undefined, ["TS-9"]],
			["request_focus", "TS-9"],
			["open_mapping", undefined, undefined, ["TS-9"]],
		]);
	});

	test("X, U and M run the store's function and say why nothing happened", async () => {
		// Without a focused row (the helper absent) the selection alone counts.
		let { store, calls, helpers } = fake({ selection: ["TS-1"] }, { open_exclude: true });
		await run_command("exclude", store, helpers);
		expect(calls).toEqual([["open_exclude", undefined, ["TS-1"]]]);
		expect(store.state.announcement).toBe("Exclude 1 entry: choose a reason.");

		({ store, helpers } = fake({}, { open_exclude: false, include: Promise.resolve(false), open_mapping: false }));
		await run_command("exclude", store, helpers);
		expect(store.state.announcement).toBe("Select the entries to exclude first.");
		await run_command("include", store, helpers);
		expect(store.state.announcement).toBe("Select excluded entries to take back in first.");
		await run_command("map", store, helpers);
		expect(store.state.announcement).toBe("No entry of this customer needs a mapping.");

		// A refused change was said by the store already; it is not said over.
		({ store, helpers } = fake({ change_error: "Refused." }, { include: Promise.resolve(false) }));
		store.state.announcement = "Refused.";
		await run_command("include", store, helpers);
		expect(store.state.announcement).toBe("Refused.");
		({ store, helpers } = fake({}, { open_mapping: true }));
		await run_command("map", store, helpers);
		expect(store.state.announcement).toBe("");
	});

	test("Ctrl+Enter creates the draft of the open customer, and says when there is none to create", async () => {
		let { store, calls, helpers } = fake();
		await run_command("create_draft", store, helpers);
		expect(calls).toEqual([["create_draft"]]);
		({ store, calls, helpers } = fake({ route: { customer: null } }));
		await run_command("create_draft", store, helpers);
		expect(calls).toEqual([]);
		expect(store.state.announcement).toBe("Choose a customer first.");
		({ store, calls, helpers } = fake({ route: { customer: UNASSIGNED } }));
		await run_command("create_draft", store, helpers);
		expect(store.state.announcement).toBe("Entries without a customer cannot be billed. Map them first.");
	});

	test("[ ] open the neighbour and say its name; V says the tab; Alt+arrows say the period", async () => {
		let { store, calls, helpers } = fake();
		await run_command("previous_customer", store, helpers);
		expect(store.state.announcement).toBe("There is no previous customer.");
		await run_command("next_customer", store, helpers);
		expect(calls).toEqual([["select_customer", "Beta GmbH"]]);
		expect(store.state.announcement).toBe("Beta GmbH opened.");
		store.state.route = { ...store.state.route, customer: "Beta GmbH" };
		await run_command("next_customer", store, helpers);
		expect(store.state.announcement).toBe("There is no next customer.");

		await run_command("toggle_tab", store, helpers);
		expect(store.state.announcement).toBe("Preview shown.");
		await run_command("toggle_tab", store, helpers);
		expect(store.state.announcement).toBe("Entries shown.");
		({ store, calls, helpers } = fake({ route: { customer: null } }));
		await run_command("toggle_tab", store, helpers);
		expect(calls).toEqual([]);

		await run_command("previous_period", store, helpers);
		await run_command("next_period", store, helpers);
		expect(calls).toEqual([["shift_period", -1], ["shift_period", 1]]);
		expect(store.state.announcement).toBe("Period: December 2026");
	});

	test("the rest goes to the store or to the shell's helpers; an unknown command does nothing", async () => {
		const { store, calls, helpers } = fake();
		await run_command("fetch", store, helpers);
		await run_command("filter", store, helpers);
		await run_command("next_region", store, helpers);
		await run_command("previous_region", store, helpers);
		expect(await run_command("nothing", store, helpers)).toBe(false);
		expect(calls).toEqual([["fetch_now"], ["focus_filter"], ["focus_region", 1], ["focus_region", -1]]);
	});
});
