import { expect, test } from "bun:test";
import { level_focus, level_motion, mobile_level } from "../../public/js/billing/levels.js";
import { PANEL_ID, entries_count, tab_for_key, tab_id, tab_list } from "../../public/js/billing/tabs.js";

const LIST = { period: { month: "2026-11" }, customer: null, tab: "entries", filter: "all" };
const OPEN = { ...LIST, customer: "Musterbau GmbH" };
const OTHER = { ...LIST, customer: "Beispiel AG" };

test("a selected customer is the second level, none the first", () => {
	expect(mobile_level(LIST)).toBe("customers");
	expect(mobile_level(OPEN)).toBe("customer");
	expect(mobile_level(null)).toBe("customers");
});

test("opening a customer focuses its heading, going back focuses its row in the list", () => {
	expect(level_focus(LIST, OPEN)).toEqual({ target: "heading" });
	expect(level_focus(OPEN, LIST)).toEqual({ target: "customer", key: "Musterbau GmbH" });
	// Another customer from a link or the history: the heading again, it names someone else now.
	expect(level_focus(OPEN, OTHER)).toEqual({ target: "heading" });
	// A change within one level (the tab, the filter) leaves the focus where the person put it.
	expect(level_focus(OPEN, { ...OPEN, tab: "preview" })).toBeNull();
	expect(level_focus(LIST, { ...LIST, filter: "ready" })).toBeNull();
});

test("the level slides in from the side it comes from", () => {
	expect(level_motion(LIST, OPEN)).toBe("forward");
	expect(level_motion(OPEN, LIST)).toBe("back");
	expect(level_motion(OPEN, OTHER)).toBe("forward");
	expect(level_motion(OPEN, OPEN)).toBeNull();
});

test("the tabs are a list with the selected one and the panel each controls", () => {
	expect(tab_id("preview")).toBe("stempelwerk-billing-tab-preview");
	expect(tab_list({ ...OPEN, tab: "preview" }, 18)).toEqual([
		{ name: "entries", id: "stempelwerk-billing-tab-entries", label: "Entries (18)", selected: false },
		{ name: "preview", id: "stempelwerk-billing-tab-preview", label: "Preview", selected: true },
	]);
	expect(tab_list(OPEN, null)[0]).toEqual({
		name: "entries",
		id: "stempelwerk-billing-tab-entries",
		label: "Entries",
		selected: true,
	});
	expect(PANEL_ID).toBe("stempelwerk-billing-tabpanel");
});

test.each([
	["ArrowRight", "entries", "preview"],
	["ArrowRight", "preview", "entries"],
	["ArrowLeft", "entries", "preview"],
	["ArrowLeft", "preview", "entries"],
	["Home", "preview", "entries"],
	["End", "entries", "preview"],
	["Enter", "entries", null],
	["ArrowDown", "entries", null],
])("%p on the %p tab moves to %p", (key, current, target) => {
	expect(tab_for_key(key, current)).toBe(target);
});

test("the count of the entries tab is the server's count of the open customer", () => {
	const overview = {
		customers: [
			{ customer: "Musterbau GmbH", counts: { entries: 18 } },
			{ customer: "Beispiel AG", counts: {} },
		],
	};
	expect(entries_count(overview, "Musterbau GmbH")).toBe(18);
	expect(entries_count(overview, "Beispiel AG")).toBeNull();
	expect(entries_count(overview, "Unbekannt KG")).toBeNull();
	expect(entries_count(null, "Musterbau GmbH")).toBeNull();
});
