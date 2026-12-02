import { describe, expect, test } from "bun:test";
import {
	day_text,
	entry_source,
	entry_view,
	excluded_heading,
	focus_after,
	header_state,
	key_command,
	missing_text,
	move_focus,
	part_kind,
	prune,
	selection_summary,
	tab_stops,
	toggle,
	toggle_all,
} from "../../public/js/billing/entry_list.js";

// Durations as the server sends them (stempelwerk.billing.preview._duration_json), with the texts it computes.
function duration(recorded_text, billed_text, difference, difference_text) {
	return { recorded: 1, billed: 1, difference, recorded_text, billed_text, difference_text };
}

const READY = {
	reference: "TS-0002",
	begin: "2026-11-04T09:00:00+01:00",
	date: "2026-11-04",
	person: "M. Keller",
	project: "Website",
	activity: "Design",
	item: "Consulting",
	description: "Start page",
	rate: "100.00",
	amount: "125.00",
	duration: duration("1:08", "1:15", 420, "+0:07"),
};
const EVEN = { ...READY, reference: "TS-0004", begin: "2026-11-06T09:00:00+01:00", date: "2026-11-06", duration: duration("2:00", "2:00", 0, "+0:00") };
const UNMAPPED = {
	...READY,
	reference: "TS-0001",
	begin: "2026-11-03T08:00:00+01:00",
	date: "2026-11-03",
	project: "",
	state: "Unmapped",
	reason: "unmapped",
	missing: ["Project", "Activity"],
	exclusion_reason: "",
};
const NO_RATE = { ...UNMAPPED, reference: "TS-0003", begin: "2026-11-04T09:00:00+01:00", project: "Website", state: "Ready", reason: "no_rate", missing: [] };
const ZERO = { ...NO_RATE, reference: "TS-0005", begin: "2026-11-07T09:00:00+01:00", reason: "zero_duration" };
const EXCLUDED = { ...NO_RATE, reference: "TS-0006", state: "Excluded", reason: "excluded", exclusion_reason: "Goodwill" };
const ANSWER = { entries: [EVEN, READY], left_out: [UNMAPPED, NO_RATE, ZERO, EXCLUDED] };

describe("the rows of the entry list", () => {
	test("billed and left-out entries in the order of their begin, the excluded ones in a group of their own", () => {
		const view = entry_view(ANSWER);
		expect(view.rows.map((row) => row.key)).toEqual(["TS-0001", "TS-0002", "TS-0003", "TS-0004", "TS-0005"]);
		expect(view.rows.map((row) => row.state)).toEqual(["unmapped", "ready", "no_rate", "ready", "zero_duration"]);
		expect(view.excluded.map((row) => row.key)).toEqual(["TS-0006"]);
		expect(view.excluded[0].exclusion_reason).toBe("Goodwill");
		expect(view.keys).toEqual(["TS-0001", "TS-0002", "TS-0003", "TS-0004", "TS-0005", "TS-0006"]);
	});

	test("a row shows the billed and the recorded duration with the difference, as the server wrote them", () => {
		const [unmapped, ready, , even] = entry_view(ANSWER).rows;
		expect(ready).toMatchObject({ billed: "1:15", recorded: "1:08", difference: "+0:07", day: "Wed 04.11." });
		expect(ready.context).toBe("Website · Design");
		expect(even.difference).toBe("");
		expect(unmapped.context).toBe("Design");
	});

	test("what is missing or wrong is said as text", () => {
		const rows = entry_view(ANSWER).rows;
		expect(rows[0].notice).toBe("Project missing · Activity missing");
		expect(rows[0].missing).toEqual(["Project", "Activity"]);
		expect(rows[1].notice).toBe("");
		expect(rows[2].notice).toBe("No rate in ERPNext");
		expect(rows[4].notice).toBe("No time recorded");
	});

	test("the banner counts the unmapped entries and names the missing parts once", () => {
		const view = entry_view(ANSWER);
		expect(view.unmapped).toBe(1);
		expect(view.first_unmapped).toBe("TS-0001");
		expect(view.banner).toBe("1 entry unmapped – Project missing · Activity missing");
		const two = entry_view({ left_out: [UNMAPPED, { ...UNMAPPED, reference: "TS-0009", missing: ["Project"] }] });
		expect(two.banner).toBe("2 entries unmapped – Project missing · Activity missing");
		expect(entry_view(null)).toMatchObject({ rows: [], excluded: [], unmapped: 0, first_unmapped: null, banner: "" });
		expect(entry_view({}).keys).toEqual([]);
	});

	test("a row without durations, missing parts or a reason still renders", () => {
		const bare = { reference: "TS-0010", begin: "2026-11-08", date: "2026-11-08" };
		const view = entry_view({ entries: [bare], left_out: [{ ...bare, reference: "TS-0011", reason: "unmapped" }, { ...bare, reference: "TS-0012", reason: "excluded" }] });
		expect(view.rows[0]).toMatchObject({ billed: "", recorded: "", difference: "", context: "", description: "", person: "" });
		expect(view.rows[1].missing).toEqual([]);
		expect(view.excluded[0].exclusion_reason).toBe("");
	});

	test("rows with the same begin keep the order of their references", () => {
		const view = entry_view({ entries: [{ ...READY, reference: "TS-B" }, { ...READY, reference: "TS-A" }, { ...READY, reference: "TS-A" }] });
		expect(view.rows.map((row) => row.key)).toEqual(["TS-A", "TS-A", "TS-B"]);
	});
});

describe("the texts of the list", () => {
	test("each missing part by kind, an unknown kind by its name", () => {
		expect(missing_text(["Customer", "User"])).toBe("Customer missing · Person missing");
		expect(missing_text([{ kind: "Project", kimai_id: 7 }])).toBe("Project missing");
		expect(missing_text(["Team"])).toBe("Team missing");
		expect(missing_text(undefined)).toBe("");
		expect(part_kind({ kind: "Activity" })).toBe("Activity");
		expect(part_kind("User")).toBe("User");
		expect(part_kind(null)).toBe(null);
	});

	test("the day with its weekday, nothing for a date that is none", () => {
		expect(day_text("2026-11-03")).toBe("Tue 03.11.");
		expect(day_text("2026-11-01")).toBe("Sun 01.11.");
		expect(day_text("2026-11-02")).toBe("Mon 02.11.");
		expect(day_text("2026-11-05")).toBe("Thu 05.11.");
		expect(day_text("2026-11-06")).toBe("Fri 06.11.");
		expect(day_text("2026-11-07")).toBe("Sat 07.11.");
		expect(day_text("03.11.2026")).toBe("");
		expect(day_text(undefined)).toBe("");
	});

	test("the heading of the excluded group", () => {
		expect(excluded_heading(3)).toBe("Excluded (3)");
	});
});

describe("which answer the list shows", () => {
	test("the entries answer on its tab, the preview's entries otherwise", () => {
		const entries = { entries: [] };
		const preview = { lines: [] };
		expect(entry_source({ route: { tab: "entries" }, entries, preview })).toBe(entries);
		expect(entry_source({ route: { tab: "entries" }, entries: null, preview })).toBe(preview);
		expect(entry_source({ route: { tab: "preview" }, entries, preview })).toBe(preview);
		expect(entry_source({ route: { tab: "preview" }, entries })).toBe(null);
		expect(entry_source({ entries: null })).toBe(null);
		expect(entry_source(null)).toBe(null);
	});
});

describe("selection", () => {
	const order = ["a", "b", "c", "d", "e"];

	test("a click toggles one entry and sets the anchor", () => {
		let model = toggle({ selection: [], anchor: null }, "c", order);
		expect(model).toEqual({ selection: ["c"], anchor: "c" });
		model = toggle(model, "a", order);
		expect(model).toEqual({ selection: ["a", "c"], anchor: "a" });
		expect(toggle(model, "c", order)).toEqual({ selection: ["a"], anchor: "c" });
	});

	test("a shift click selects the range from the anchor, in either direction", () => {
		expect(toggle({ selection: [], anchor: "b" }, "d", order, true)).toEqual({ selection: ["b", "c", "d"], anchor: "b" });
		expect(toggle({ selection: ["e"], anchor: "d" }, "b", order, true)).toEqual({ selection: ["b", "c", "d", "e"], anchor: "d" });
		// Without an anchor in the list the shift click is a plain click.
		expect(toggle({ selection: [], anchor: "x" }, "b", order, true)).toEqual({ selection: ["b"], anchor: "b" });
		// A key outside the order selects nothing and never becomes the anchor, so a later range still has its start.
		expect(toggle({ selection: [], anchor: null }, "z", order, true)).toEqual({ selection: [], anchor: null });
		expect(toggle({ selection: ["b"], anchor: "b" }, "z", order)).toEqual({ selection: ["b"], anchor: "b" });
	});

	test("the header checkbox has three states and selects all or none", () => {
		expect(header_state([], order)).toBe("none");
		expect(header_state(["a"], order)).toBe("some");
		expect(header_state(order, order)).toBe("all");
		expect(header_state(["x"], [])).toBe("none");
		expect(header_state(undefined, order)).toBe("none");
		expect(toggle_all({ selection: ["a"], anchor: "a" }, order)).toEqual({ selection: order, anchor: null });
		expect(toggle_all({ selection: order, anchor: "a" }, order)).toEqual({ selection: [], anchor: null });
	});

	test("entries that left the list leave the selection", () => {
		expect(prune({ selection: ["a", "x", "c"], anchor: "x" }, order)).toEqual({ selection: ["a", "c"], anchor: null });
		expect(prune({ selection: ["c"], anchor: "c" }, order)).toEqual({ selection: ["c"], anchor: "c" });
		expect(prune({}, order)).toEqual({ selection: [], anchor: null });
	});

	test("the action bar knows what the selection can do", () => {
		const view = entry_view(ANSWER);
		expect(selection_summary(["TS-0001", "TS-0002", "TS-0006"], view)).toEqual({
			count: 3,
			text: "3 selected",
			exclude: ["TS-0001", "TS-0002"],
			include: ["TS-0006"],
			map: "TS-0001",
		});
		expect(selection_summary(["TS-0002"], view)).toMatchObject({ count: 1, map: null, include: [] });
		expect(selection_summary(undefined, view)).toMatchObject({ count: 0, exclude: [] });
	});
});

describe("keys of the list", () => {
	test("space toggles, ctrl or cmd and A selects all, shift and an arrow extends, escape clears", () => {
		expect(key_command({ key: " " })).toBe("toggle");
		expect(key_command({ key: "a", ctrlKey: true })).toBe("all");
		expect(key_command({ key: "A", metaKey: true })).toBe("all");
		expect(key_command({ key: "a" })).toBe(null);
		expect(key_command({ key: "ArrowDown", shiftKey: true })).toBe("extend_down");
		expect(key_command({ key: "ArrowUp", shiftKey: true })).toBe("extend_up");
		expect(key_command({ key: "ArrowUp" })).toBe(null);
		expect(key_command({ key: "Escape" })).toBe("clear");
		expect(key_command({ key: "Enter" })).toBe(null);
	});

	test("the roving focus moves as in the customer list", () => {
		expect(move_focus("ArrowDown", 0, 3)).toBe(1);
		expect(move_focus("End", 0, 3)).toBe(2);
	});

	test("after excluding the focus goes to the next entry, else the previous, else nowhere", () => {
		const order = ["a", "b", "c", "d"];
		expect(focus_after(order, ["b"], "b")).toBe("c");
		expect(focus_after(order, ["b", "c"], "b")).toBe("d");
		expect(focus_after(order, ["d"], "d")).toBe("c");
		expect(focus_after(order, ["a"], "c")).toBe("c");
		expect(focus_after(["a"], ["a"], "a")).toBe(null);
		expect(focus_after(order, ["b"], "x")).toBe("a");
		expect(focus_after([], [], null)).toBe(null);
	});
});

describe("the tab stops of the two grids", () => {
	test("each grid is one tab stop: the focused row where it is in that grid, else its first row", () => {
		const rows = ["a", "b", "c"];
		const excluded = ["x", "y"];
		// The focus in the list: the excluded group is still reached by Tab, on its first row.
		expect([...tab_stops(rows, excluded, "b")]).toEqual(["b", "x"]);
		// The focus in the excluded group: the list keeps a tab stop on its first row, Shift+Tab leads back.
		expect([...tab_stops(rows, excluded, "y")]).toEqual(["a", "y"]);
		// A closed group has no rows in the order, and nothing focused yet falls back to the first row.
		expect([...tab_stops(rows, [], null)]).toEqual(["a"]);
		expect([...tab_stops([], [], null)]).toEqual([]);
	});
});
