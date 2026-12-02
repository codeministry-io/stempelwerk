import { describe, expect, test } from "bun:test";
import {
	UNASSIGNED_KEY,
	customer_view,
	initial_focus,
	move_focus,
	next_filter,
	status_badge,
} from "../../public/js/billing/customer_list.js";

function row(customer, status, counts = {}) {
	return { customer, status, amount: "100.00", duration: { billed_hours_display: "1.00" }, counts: { entries: 2, ...counts } };
}

// The server's order: the customers come sorted by name, whatever their status.
const OVERVIEW = {
	customers: [
		row("Alpha AG", "ready"),
		row("Beta GmbH", "nothing_open"),
		row("Gamma KG", "blocked", { unmapped: 3 }),
		row("Delta e.K.", "ready"),
		row("Epsilon SE", "blocked", { no_rate: 1 }),
		row("Zeta OHG", "nothing_open"),
	],
	unassigned: { entries: 4, recorded_text: "2:30", recorded_hours_display: "2.50" },
};

const names = (rows) => rows.map((entry) => entry.customer);

describe("the status vocabulary", () => {
	test("always a text beside the colour", () => {
		expect(status_badge(row("A", "ready"))).toEqual({ indicator: "green", label: "Ready", text: "Ready", reasons: [] });
		expect(status_badge(row("A", "nothing_open"))).toEqual({
			indicator: "gray",
			label: "Nothing open",
			text: "Nothing open",
			reasons: [],
		});
	});

	test("a blocked customer says why", () => {
		expect(status_badge(row("A", "blocked", { unmapped: 3 })).text).toBe("Blocked: 3 unmapped");
		expect(status_badge(row("A", "blocked", { no_rate: 2 })).text).toBe("Blocked: 2 without a rate");
		expect(status_badge({ customer: "A", status: "blocked" })).toEqual({
			indicator: "orange",
			label: "Blocked",
			text: "Blocked",
			reasons: [],
		});
	});

	test("entries of another company block a customer, said with their number", () => {
		expect(status_badge(row("A", "blocked", { other_company: 1 })).reasons).toEqual(["1 entry of another company"]);
		expect(status_badge(row("A", "blocked", { other_company: 3 })).text).toBe("Blocked: 3 entries of another company");
	});

	test("stale entries are named in the status line without turning a ready customer into a blocked one", () => {
		expect(status_badge(row("A", "ready", { stale: 2 }))).toEqual({
			indicator: "green",
			label: "Ready",
			text: "Ready · 2 not billed: no longer matching Kimai",
			reasons: [],
		});
		const blocked = status_badge(row("A", "blocked", { unmapped: 1, stale: 1 }));
		expect(blocked.text).toBe("Blocked: 1 unmapped · 1 not billed: no longer matching Kimai");
		expect(blocked.reasons).toEqual(["1 unmapped"]);
	});

	test("a status the page does not know is grey and named as it came", () => {
		expect(status_badge(row("A", "drafted"))).toEqual({ indicator: "gray", label: "drafted", text: "drafted", reasons: [] });
	});
});

describe("the customer view", () => {
	test("all: the unassigned entry pinned, blocked then ready in the server's order, nothing open apart", () => {
		const view = customer_view(OVERVIEW, { filter: "all", query: "" });
		expect(view.pinned).toEqual({ entries: 4, label: "4 entries without a customer", hours: "2.50", text: "2:30", reasons: "" });
		expect(names(view.rows)).toEqual(["Gamma KG", "Epsilon SE", "Alpha AG", "Delta e.K."]);
		expect(names(view.quiet)).toEqual(["Beta GmbH", "Zeta OHG"]);
		expect(view.quiet_open).toBe(false);
		expect(view.matches).toBe(7);
	});

	test("the chips count the rows they filter", () => {
		const chips = customer_view(OVERVIEW, { filter: "ready", query: "" }).chips;
		expect(chips.map((chip) => [chip.filter, chip.label, chip.count, chip.active])).toEqual([
			["all", "All", 6, false],
			["ready", "Ready", 2, true],
			["blocked", "Blocked", 2, false],
			["nothing_open", "Nothing open", 2, false],
			["unassigned", "Unmapped", 4, false],
		]);
	});

	test("a status filter shows only its rows, nothing open opened", () => {
		expect(names(customer_view(OVERVIEW, { filter: "blocked", query: "" }).rows)).toEqual(["Gamma KG", "Epsilon SE"]);
		const quiet = customer_view(OVERVIEW, { filter: "nothing_open", query: "" });
		expect(quiet.rows).toEqual([]);
		expect(quiet.quiet_open).toBe(true);
		expect(quiet.pinned).toBeNull();
		const unassigned = customer_view(OVERVIEW, { filter: "unassigned", query: "" });
		// Beside the pinned entry, the customers with unmapped entries of their own (the figure counts them too).
		expect(names(unassigned.rows)).toEqual(["Gamma KG"]);
		expect(unassigned.quiet).toEqual([]);
		expect(unassigned.pinned.entries).toBe(4);
		expect(unassigned.matches).toBe(2);
	});

	test("the query matches part of the name, in any case, and hides the pinned entry", () => {
		const view = customer_view(OVERVIEW, { filter: "all", query: "  ta " });
		expect(names(view.rows)).toEqual(["Delta e.K."]);
		expect(names(view.quiet)).toEqual(["Beta GmbH", "Zeta OHG"]);
		expect(view.pinned).toBeNull();
		expect(customer_view(OVERVIEW, { filter: "ready", query: "xyz" }).matches).toBe(0);
	});

	test("without unassigned entries or without an overview there is nothing to pin or show", () => {
		const view = customer_view({ ...OVERVIEW, unassigned: { entries: 0 } }, { filter: "all" });
		expect(view.pinned).toBeNull();
		expect(view.chips.map((chip) => chip.filter)).not.toContain("unassigned");
		const empty = customer_view(null, {});
		expect([empty.rows, empty.quiet, empty.pinned, empty.matches]).toEqual([[], [], null, 0]);
	});
});

describe("filter chips and keyboard", () => {
	test("the active chip pressed again shows all", () => {
		expect(next_filter("ready", "blocked")).toBe("blocked");
		expect(next_filter("ready", "ready")).toBe("all");
	});

	test("arrows, Home and End move inside the list, other keys do nothing", () => {
		expect(move_focus("ArrowDown", 0, 3)).toBe(1);
		expect(move_focus("ArrowDown", 2, 3)).toBe(2);
		expect(move_focus("ArrowUp", 0, 3)).toBe(0);
		expect(move_focus("ArrowUp", 2, 3)).toBe(1);
		expect(move_focus("Home", 2, 3)).toBe(0);
		expect(move_focus("End", 0, 3)).toBe(2);
		expect(move_focus("Enter", 1, 3)).toBeNull();
		expect(move_focus("ArrowDown", 0, 0)).toBeNull();
	});

	test("the focus starts on the selected option, or on the first", () => {
		const keys = [UNASSIGNED_KEY, "Gamma KG", "Alpha AG"];
		expect(initial_focus(keys, "Alpha AG")).toBe(2);
		expect(initial_focus(keys, null)).toBe(0);
		expect(initial_focus(keys, "Nobody")).toBe(0);
	});
});
