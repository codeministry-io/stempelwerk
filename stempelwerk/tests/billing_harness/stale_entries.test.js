import { describe, expect, test } from "bun:test";
import { reactive } from "vue";
import {
	entry_view,
	extend_range,
	header_state,
	prune,
	selection_summary,
	stale_text,
	toggle,
	toggle_all,
} from "../../public/js/billing/entry_list.js";
import { selection_key, selection_line } from "../../public/js/billing/selection_total.js";
import { create_store } from "../../public/js/billing/store.js";
import { create_server, SCENARIOS } from "./fixtures.js";
import fixtures from "./fixtures.json";

// A stale entry, a freed Timesheet the fetch found no longer matching Kimai, is a left-out row with a sentence of
// its own per reason, saying that it is not billed and what clears it.
describe("stale entries", () => {
	const left_out = (stale, reference) => ({
		reference,
		begin: `2026-11-2${reference.slice(-1)}T09:00:00+01:00`,
		date: `2026-11-2${reference.slice(-1)}`,
		reason: "stale",
		stale,
		duration: null,
	});

	test("each reason has its own sentence, and an unknown one still says it is not billed", () => {
		expect(stale_text("gone")).toContain("Not in Kimai any more");
		expect(stale_text("changed")).toContain("Changed in Kimai after it was freed");
		expect(stale_text("other")).toContain("not billed");
	});

	test("a stale entry is a left-out row with its reason's sentence, never an excluded one", () => {
		const view = entry_view({ entries: [], left_out: [left_out("gone", "TS-1"), left_out("changed", "TS-2")] });
		expect(view.rows.map((row) => [row.key, row.state])).toEqual([
			["TS-1", "stale"],
			["TS-2", "stale"],
		]);
		expect(view.rows[0].notice).toBe(stale_text("gone"));
		expect(view.rows[1].notice).toBe(stale_text("changed"));
		expect(view.excluded).toEqual([]);
		expect(view.unmapped).toBe(0);
	});

	test("the invented data holds one stale entry of each reason", () => {
		const text = JSON.stringify(fixtures);
		expect(text).toContain('"stale":"gone"');
		expect(text).toContain('"stale":"changed"');
	});

	test("a scenario opens the customer with those entries, so the screenshots show the rows", () => {
		const customer = SCENARIOS.stale_entries.customer;
		const answer = create_server("stale_entries").answer("preview", { customer, rule: "15", grouping: "project" }).message;
		const view = entry_view(answer);
		expect(view.rows.filter((row) => row.state === "stale").map((row) => row.notice)).toEqual([stale_text("gone"), stale_text("changed")]);
		expect(answer.counts.stale).toBe(2);
		const row = fixtures.overview.base["15"].customers.find((each) => each.customer === customer);
		expect(row).toMatchObject({ status: "ready", counts: { stale: 2 } });
	});

	// A stale row has nothing the list can do with it: it is not billed, it clears itself once Kimai and ERPNext agree,
	// and the server refuses to add it up (selection_total). An excluded row stays selectable only because "Take back
	// in" acts on it.
	test("a stale row is shown but never selectable: not in select all, ranges, the action bar or the sum", () => {
		const view = entry_view({
			entries: [{ reference: "TS-0", begin: "2026-11-20T09:00:00+01:00", date: "2026-11-20" }],
			left_out: [left_out("gone", "TS-1"), { ...left_out(null, "TS-3"), reason: "excluded", stale: null }],
		});
		expect(view.keys).toEqual(["TS-0", "TS-1", "TS-3"]);
		expect(view.selectable).toEqual(["TS-0", "TS-3"]);
		expect(view.rows.map((row) => [row.key, row.selectable])).toEqual([
			["TS-0", true],
			["TS-1", false],
		]);
		expect(view.excluded[0].selectable).toBe(true);

		expect(toggle_all({ selection: [], anchor: null }, view.selectable).selection).toEqual(["TS-0", "TS-3"]);
		expect(header_state(["TS-0", "TS-3"], view.selectable)).toBe("all");
		const clicked = { selection: ["TS-0"], anchor: "TS-0" };
		// Even a key that reaches toggle (Space on the focused stale row) never lands in the selection.
		expect(toggle(clicked, "TS-1", view.selectable).selection).toEqual(["TS-0"]);
		expect(toggle(clicked, "TS-3", view.selectable, true).selection).toEqual(["TS-0", "TS-3"]);
		expect(prune({ selection: ["TS-0", "TS-1"], anchor: "TS-1" }, view.selectable)).toEqual({ selection: ["TS-0"], anchor: null });
		expect(selection_summary(["TS-0"], view)).toMatchObject({ count: 1, exclude: ["TS-0"], include: [] });
	});

	test("an entry of another company is a left-out row with its sentence, selectable like an unmapped one", () => {
		const view = entry_view({
			entries: [],
			left_out: [
				{ ...left_out(null, "TS-2"), reason: "other_company", stale: null },
				{ ...left_out(null, "TS-1"), reason: "other_company", stale: null },
			],
		});
		expect(view.rows.map((row) => [row.key, row.state, row.selectable])).toEqual([
			["TS-1", "other_company", true],
			["TS-2", "other_company", true],
		]);
		expect(view.rows[0].notice).toBe("Belongs to another company than the invoice — not billed.");
		expect(view.first_other_company).toBe("TS-1");
		expect(entry_view({ entries: [], left_out: [] }).first_other_company).toBe(null);
	});
});

// Shift+Arrow walks every row, so a stale row's text can be read, while a selection holds only selectable rows: a
// range runs over the selectable rows between its anchor and the focus, and never anchors on a stale row.
describe("a range across a stale row", () => {
	const keys = ["TS-A", "TS-S", "TS-B", "TS-C"];
	const selectable = ["TS-A", "TS-B", "TS-C"];

	test("extending down over a stale row keeps the anchor and the range", () => {
		const first = extend_range({ selection: ["TS-A"], anchor: "TS-A" }, "TS-A", 1, keys, selectable);
		expect(first).toEqual({ model: { selection: ["TS-A"], anchor: "TS-A" }, focus: "TS-S" });
		const second = extend_range(first.model, first.focus, 1, keys, selectable);
		expect(second).toEqual({ model: { selection: ["TS-A", "TS-B"], anchor: "TS-A" }, focus: "TS-B" });
		const third = extend_range(second.model, second.focus, 1, keys, selectable);
		expect(third).toEqual({ model: { selection: ["TS-A", "TS-B", "TS-C"], anchor: "TS-A" }, focus: "TS-C" });
	});

	test("extending up over a stale row reaches the selectable row beyond it", () => {
		const first = extend_range({ selection: [], anchor: null }, "TS-B", -1, keys, selectable);
		expect(first).toEqual({ model: { selection: ["TS-B"], anchor: "TS-B" }, focus: "TS-S" });
		const second = extend_range(first.model, first.focus, -1, keys, selectable);
		expect(second).toEqual({ model: { selection: ["TS-A", "TS-B"], anchor: "TS-B" }, focus: "TS-A" });
	});

	test("starting on a stale row anchors on the first selectable row reached", () => {
		const first = extend_range({ selection: [], anchor: null }, "TS-S", 1, keys, selectable);
		expect(first).toEqual({ model: { selection: ["TS-B"], anchor: "TS-B" }, focus: "TS-B" });
		// From a stale row onto a stale row nothing is selected, and the anchor stays empty.
		const stale_only = extend_range({ selection: [], anchor: null }, "TS-X", 1, ["TS-X", "TS-Y"], []);
		expect(stale_only).toEqual({ model: { selection: [], anchor: null }, focus: "TS-Y" });
	});

	test("an anchor that is no longer in the list gives way to the focused row", () => {
		const moved = extend_range({ selection: ["TS-Z"], anchor: "TS-Z" }, "TS-B", 1, keys, selectable);
		expect(moved).toEqual({ model: { selection: ["TS-B", "TS-C"], anchor: "TS-B" }, focus: "TS-C" });
	});

	test("past the first or the last row nothing changes", () => {
		expect(extend_range({ selection: [], anchor: null }, "TS-C", 1, keys, selectable)).toBe(null);
		expect(extend_range({ selection: [], anchor: null }, "TS-A", -1, keys, selectable)).toBe(null);
	});

	test("a click on a stale row leaves the anchor where it was", () => {
		expect(toggle({ selection: ["TS-A"], anchor: "TS-A" }, "TS-S", selectable)).toEqual({ selection: ["TS-A"], anchor: "TS-A" });
	});
});

// An entry both excluded and stale stays in the excluded group, selectable so "Take back in" works, and says both
// facts: why it was excluded, and that it stays unbilled after it is taken back in until Kimai and ERPNext agree.
describe("an excluded entry that is stale too", () => {
	const entry = (stale) => ({
		reference: "TS-7",
		begin: "2026-11-27T09:00:00+01:00",
		date: "2026-11-27",
		reason: "excluded",
		exclusion_reason: "Goodwill",
		stale,
		duration: null,
	});

	test("shows its exclusion with its reason and its stale sentence, and can be taken back in", () => {
		const view = entry_view({ entries: [], left_out: [entry("gone")] });
		const [row] = view.excluded;
		expect(row).toMatchObject({ state: "excluded", selectable: true, exclusion_reason: "Goodwill" });
		expect(row.notice).toBe(stale_text("gone", true));
		expect(row.notice).toContain("Not in Kimai any more");
		expect(row.notice).toContain("even once taken back in");
		expect(view.selectable).toEqual(["TS-7"]);
		expect(selection_summary(["TS-7"], view)).toMatchObject({ include: ["TS-7"] });
	});

	test("each reason has its sentence, an unknown one a general one, and an excluded entry that is not stale none", () => {
		expect(entry_view({ entries: [], left_out: [entry("changed")] }).excluded[0].notice).toContain("Changed in Kimai after it was freed");
		expect(stale_text("other", true)).toContain("even once taken back in");
		expect(entry_view({ entries: [], left_out: [entry(null)] }).excluded[0].notice).toBe("");
	});
});

// The server may refuse to add a selection up; the bar then says so instead of showing the count alone in silence.
describe("a selection without a total", () => {
	test("a refused answer for the current selection is said; one for another selection is not", () => {
		const key = selection_key(["TS-1", "TS-2"], "none");
		const failed = { key, value: null, failed: true };
		expect(selection_line(2, failed, key)).toBe("2 selected · no total available for this selection");
		expect(selection_line(3, failed, "other")).toBe("3 selected");
		expect(selection_line(2, { key, value: null }, key)).toBe("2 selected");
	});

	test("the store marks a refused answer, and neither one on its way nor a stale one", async () => {
		const answers = [];
		const api = { selection_total: () => new Promise((resolve) => answers.push(resolve)) };
		const store = create_store({ reactive, api, settings: {} });
		store.select({ selection: ["TS-1"], anchor: "TS-1" });
		const refused = store.load_selection_total();
		expect(store.state.selection_total.failed).toBeFalsy();
		answers[0]({ ok: false, error: { message: "No." } });
		await refused;
		expect(store.state.selection_total).toEqual({ key: selection_key(["TS-1"], store.state.route.rule), value: null, failed: true });

		store.select({ selection: ["TS-2"], anchor: "TS-2" });
		const stale = store.load_selection_total();
		answers[1]({ ok: false, stale: true });
		await stale;
		expect(store.state.selection_total.failed).toBeFalsy();
	});
});
