import { describe, expect, test } from "bun:test";
import { customer_options, filter_label, move_focus, selected_index } from "../../public/js/import/customer_filter.js";
import { NO_CUSTOMER } from "../../public/js/import/route.js";
import { OVERVIEW, OVERVIEW_EMPTY } from "./fixtures.js";

const GERMAN = { decimal: ",", group: "." };
const ROUTE = { period: { month: "2026-12" }, customer: null, state: "all" };

function options(overview = OVERVIEW, route = ROUTE, search = "") {
	return customer_options(overview, route, search, GERMAN);
}

describe("the options", () => {
	test("all customers first, the entries without a customer pinned, then the customers of the period", () => {
		expect(options().map((option) => [option.value, option.label, option.detail])).toEqual([
			[null, "All customers", ""],
			[NO_CUSTOMER, "Without customer (3)", "3 entries · 1,25 h"],
			["CUST-0002", "Beispiel AG", "12 entries · 9,50 h"],
			["CUST-0001", "Muster GmbH", "33 entries · 30,75 h"],
			["CUST-0003", "Zeta & Söhne KG", "1 entry · 1,00 h"],
		]);
	});

	test("the pinned option is orange, and a customer with unmapped entries says how many are open", () => {
		expect(options().map((option) => [option.kind, option.tone, option.open])).toEqual([
			["all", null, ""],
			["none", "orange", ""],
			["customer", null, ""],
			["customer", "orange", "2 open"],
			["customer", null, ""],
		]);
	});

	test("without entries without a customer nothing is pinned", () => {
		const overview = { ...OVERVIEW, without_customer: { entries: 0, hours: 0 } };
		expect(options(overview).map((option) => option.kind)).toEqual(["all", "customer", "customer", "customer"]);
	});

	test("the option of the route is the selected one", () => {
		expect(options().map((option) => option.selected)).toEqual([true, false, false, false, false]);
		expect(options(OVERVIEW, { ...ROUTE, customer: "CUST-0001" }).map((option) => option.selected)).toEqual([
			false,
			false,
			false,
			true,
			false,
		]);
		expect(selected_index(options(OVERVIEW, { ...ROUTE, customer: NO_CUSTOMER }))).toBe(1);
		expect(selected_index([])).toBe(-1);
	});

	test("a chosen customer or a chosen 'without customer' with nothing in the period stays in the list", () => {
		const chosen = options(OVERVIEW_EMPTY, { ...ROUTE, customer: "CUST-0009" });
		expect(chosen.map((option) => [option.value, option.label, option.detail, option.selected])).toEqual([
			[null, "All customers", "", false],
			["CUST-0009", "CUST-0009", "0 entries · 0,00 h", true],
		]);
		const none = options(OVERVIEW_EMPTY, { ...ROUTE, customer: NO_CUSTOMER });
		expect(none.map((option) => [option.value, option.label, option.selected])).toEqual([
			[null, "All customers", false],
			[NO_CUSTOMER, "Without customer (0)", true],
		]);
	});

	test("before the answer the list offers all customers only", () => {
		expect(options(null).map((option) => option.label)).toEqual(["All customers"]);
	});
});

describe("searching", () => {
	test("the search narrows the customers by name or label, whatever the case, and keeps the two fixed options", () => {
		expect(options(OVERVIEW, ROUTE, " muster ").map((option) => option.label)).toEqual([
			"All customers",
			"Without customer (3)",
			"Muster GmbH",
		]);
		expect(options(OVERVIEW, ROUTE, "cust-0003").map((option) => option.kind)).toEqual(["all", "none", "customer"]);
		expect(options(OVERVIEW, ROUTE, "SÖHNE").map((option) => option.label).at(-1)).toBe("Zeta & Söhne KG");
		expect(options(OVERVIEW, ROUTE, "nobody").map((option) => option.kind)).toEqual(["all", "none"]);
		expect(options(OVERVIEW, ROUTE, null)).toHaveLength(5);
	});
});

describe("the button", () => {
	test("below 768 pixels a chip with the customer alone", () => {
		expect(filter_label(OVERVIEW, ROUTE, "mobile")).toEqual({ text: "All customers", active: false });
		expect(filter_label(OVERVIEW, { ...ROUTE, customer: "CUST-0001" }, "mobile")).toEqual({
			text: "Muster GmbH",
			active: true,
		});
		expect(filter_label(OVERVIEW, { ...ROUTE, customer: NO_CUSTOMER }, "mobile")).toEqual({
			text: "Without customer",
			active: true,
		});
	});

	test("from 768 pixels it says what it filters", () => {
		expect(filter_label(OVERVIEW, ROUTE, "tablet")).toEqual({ text: "Customer: All", active: false });
		expect(filter_label(OVERVIEW, { ...ROUTE, customer: "CUST-0002" }, "desktop")).toEqual({
			text: "Customer: Beispiel AG",
			active: true,
		});
	});

	test("a customer the answer does not list, or no answer yet, is named by its name", () => {
		expect(filter_label(null, { ...ROUTE, customer: "CUST-0009" }, "mobile").text).toBe("CUST-0009");
		expect(filter_label(OVERVIEW, { ...ROUTE, customer: "CUST-0009" }, "tablet").text).toBe("Customer: CUST-0009");
	});
});

describe("keys in the list", () => {
	test.each([
		["ArrowDown", 0, 1],
		["ArrowDown", 4, 4],
		["ArrowDown", -1, 0],
		["ArrowUp", 2, 1],
		["ArrowUp", 0, 0],
		["ArrowUp", -1, 4],
		["Home", 3, 0],
		["End", 1, 4],
	])("%p from %p goes to %p", (key, index, target) => {
		expect(move_focus(key, index, 5)).toBe(target);
	});

	test("another key, or an empty list, moves nothing", () => {
		expect(move_focus("Enter", 1, 5)).toBeNull();
		expect(move_focus("ArrowDown", 0, 0)).toBeNull();
	});
});
