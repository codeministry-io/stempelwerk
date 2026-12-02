import { describe, expect, test } from "bun:test";
import { entry_view, header_state, prune, selection_summary, stale_text, toggle, toggle_all } from "../../public/js/billing/entry_list.js";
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
