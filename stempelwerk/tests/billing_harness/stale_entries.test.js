import { describe, expect, test } from "bun:test";
import { entry_view, stale_text } from "../../public/js/billing/entry_list.js";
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
});
