import { describe, expect, test } from "bun:test";
import {
	MAX_NAME,
	MAX_PERIOD_DAYS,
	NO_CUSTOMER,
	QUERY_KEYS,
	STATES,
	change_period,
	default_period,
	forget_route_options,
	has_filters,
	history_mode,
	is_no_customer,
	parse_company,
	parse_customer,
	parse_period,
	parse_query,
	period_text,
	reset_filters,
	same_route,
	serialise,
	set_company,
	set_customer,
	set_state,
	shift_period,
	site_today,
	toggle_state,
} from "../../public/js/import/route.js";
import contract from "./contract.json";

function route(overrides = {}) {
	return { period: { month: "2026-12" }, customer: null, state: "all", company: null, ...overrides };
}

describe("the contract", () => {
	test("the values of the address are those the server reads", () => {
		expect(STATES).toEqual(contract.state_filters);
		expect(NO_CUSTOMER).toBe(contract.no_customer);
		expect(MAX_NAME).toBe(contract.max_name);
		expect(MAX_PERIOD_DAYS).toBe(contract.max_period_days);
		expect(QUERY_KEYS).toEqual(["period", "customer", "state", "company"]);
		expect(contract.methods.find((method) => method.name === "entries").arguments).toEqual(["period", "customer", "state", "page", "company"]);
		expect(contract.period_forms).toEqual(["YYYY-MM", "YYYY-MM-DD..YYYY-MM-DD"]);
	});
});

describe("periods", () => {
	test("a month and a range are read in the two forms the contract takes", () => {
		expect(parse_period("2026-12")).toEqual({ month: "2026-12" });
		expect(parse_period("2026-12-01..2026-12-14")).toEqual({ first: "2026-12-01", last: "2026-12-14" });
		expect(parse_period("2026-02-28..2026-02-28")).toEqual({ first: "2026-02-28", last: "2026-02-28" });
		expect(parse_period("2028-02-29..2028-03-01")).toEqual({ first: "2028-02-29", last: "2028-03-01" });
	});

	test.each([
		[""],
		[null],
		[undefined],
		[202612],
		["2026-13"],
		["2026-00"],
		["0999-11"],
		["2026-1"],
		[" 2026-11"],
		["2026-11-01"],
		["20261101..20261130"],
		["2026-02-30..2026-03-01"],
		["2026-11-20..2026-11-03"],
		["2026-11-03..2026-11-20..2026-11-21"],
		["2026-01-01..2027-01-02"],
		["2026-11-03.."],
		["2027-02-29..2027-03-01"],
		["0999-01-01..0999-01-02"],
	])("%p is no period", (text) => {
		expect(parse_period(text)).toBeNull();
	});

	test("a range spans at most 366 days, both included", () => {
		expect(parse_period("2028-01-01..2028-12-31")).toEqual({ first: "2028-01-01", last: "2028-12-31" });
		expect(parse_period("2027-01-01..2028-01-01")).toEqual({ first: "2027-01-01", last: "2028-01-01" });
		expect(parse_period("2027-01-01..2028-01-02")).toBeNull();
	});

	test("a period is written the way it is read", () => {
		expect(period_text({ month: "2026-12" })).toBe("2026-12");
		expect(period_text({ first: "2026-12-01", last: "2026-12-14" })).toBe("2026-12-01..2026-12-14");
		expect(period_text(null)).toBe("");
	});

	test("a month steps by months, a range by its own length", () => {
		expect(shift_period({ month: "2026-12" }, 1)).toEqual({ month: "2027-01" });
		expect(shift_period({ month: "2026-01" }, -1)).toEqual({ month: "2025-12" });
		expect(shift_period({ month: "2026-12" }, -14)).toEqual({ month: "2025-10" });
		expect(shift_period({ first: "2026-12-01", last: "2026-12-14" }, 1)).toEqual({
			first: "2026-12-15",
			last: "2026-12-28",
		});
		expect(shift_period({ first: "2026-03-01", last: "2026-03-01" }, -1)).toEqual({
			first: "2026-02-28",
			last: "2026-02-28",
		});
	});

	test("a step beyond the years the contract takes, or from no period, changes nothing", () => {
		expect(shift_period({ month: "9999-12" }, 1)).toEqual({ month: "9999-12" });
		expect(shift_period({ month: "1000-01" }, -1)).toEqual({ month: "1000-01" });
		expect(shift_period(null, 1)).toBeNull();
	});
});

describe("today", () => {
	function desk(now) {
		return { datetime: { system_datetime: () => now } };
	}

	test("today is the day of the site, whatever the user's date format", () => {
		expect(site_today(desk("2026-12-02 08:12:00"))).toBe("2026-12-02");
	});

	test.each([[desk("02.12.2026 08:12")], [desk(null)], [desk(20261202)], [{}], [undefined]])(
		"a desk that does not tell the day (%p) gives none",
		(frappe) => {
			expect(site_today(frappe)).toBeNull();
		}
	);

	test("the page opens on the running month of the site", () => {
		expect(default_period(desk("2026-12-02 08:12:00"), new Date(2020, 0, 15))).toEqual({ month: "2026-12" });
	});

	test("without a desk that tells the day, the running month of the browser stands in", () => {
		expect(default_period(undefined, new Date(2026, 10, 30, 23, 59))).toEqual({ month: "2026-11" });
		expect(default_period({}, new Date(2027, 0, 1))).toEqual({ month: "2027-01" });
	});
});

describe("the customer", () => {
	test("a name is text, trimmed, not blank and at most 140 characters", () => {
		expect(parse_customer(" Muster GmbH ")).toBe("Muster GmbH");
		expect(parse_customer("x".repeat(140))).toBe("x".repeat(140));
		expect(parse_customer("x".repeat(141))).toBeNull();
		expect(parse_customer("   ")).toBeNull();
		expect(parse_customer(null)).toBeNull();
		expect(parse_customer(7)).toBeNull();
	});

	test("the entries without a customer have a value no customer can be named", () => {
		expect(parse_customer(NO_CUSTOMER)).toBe("<none>");
		expect(is_no_customer(route({ customer: NO_CUSTOMER }))).toBe(true);
		expect(is_no_customer(route({ customer: "Muster GmbH" }))).toBe(false);
		expect(is_no_customer(route())).toBe(false);
	});
});

describe("the address", () => {
	test("an empty address is every customer and every state, the period still to be named", () => {
		expect(parse_query("")).toEqual({ period: null, customer: null, state: "all", company: null });
		expect(parse_query(undefined)).toEqual({ period: null, customer: null, state: "all", company: null });
	});

	test("period, customer and state are read with or without the question mark", () => {
		const expected = { period: { month: "2026-12" }, customer: "Muster GmbH", state: "unmapped", company: null };
		expect(parse_query("?period=2026-12&customer=Muster+GmbH&state=unmapped")).toEqual(expected);
		expect(parse_query("period=2026-12&customer=Muster%20GmbH&state=unmapped")).toEqual(expected);
		expect(parse_query("?customer=%3Cnone%3E&state=mark_pending")).toEqual({
			period: null,
			customer: "<none>",
			state: "mark_pending",
			company: null,
		});
	});

	test("a value that is none of the accepted forms falls back to its default", () => {
		expect(parse_query("?period=december&customer=+&state=ready")).toEqual({ period: null, customer: null, state: "all", company: null });
		expect(parse_query("?state=Mapped")).toEqual({ period: null, customer: null, state: "all", company: null });
	});

	test("a key given twice is ambiguous and counts as missing", () => {
		expect(parse_query("?period=2026-11&period=2026-12&state=mapped&state=unmapped&customer=A&customer=B&company=C&company=D")).toEqual({
			period: null,
			customer: null,
			state: "all",
			company: null,
		});
	});

	test("the keys the removed page knew are not read", () => {
		expect(parse_query("?tab=entries&filter=ready&rule=15&period=2026-12")).toEqual(route());
	});

	test("the same state always gives the same address, the defaults left out", () => {
		expect(serialise(route())).toBe("period=2026-12");
		expect(serialise(route({ customer: "Muster GmbH", state: "mark_set" }))).toBe(
			"period=2026-12&customer=Muster+GmbH&state=mark_set"
		);
		expect(serialise(route({ period: null, customer: NO_CUSTOMER }))).toBe("customer=%3Cnone%3E");
		expect(serialise(route({ period: { first: "2026-12-01", last: "2026-12-14" } }))).toBe(
			"period=2026-12-01..2026-12-14"
		);
	});

	test("the company is a key of its own, left out for all of them, and changes the same view", () => {
		expect(serialise(route({ company: "A & B KG", state: "mapped" }))).toBe("period=2026-12&state=mapped&company=A+%26+B+KG");
		expect(parse_query("?period=2026-12&state=mapped&company=A+%26+B+KG")).toEqual(route({ company: "A & B KG", state: "mapped" }));
		expect(parse_query("?period=2026-12&company=+")).toEqual(route());
		expect(parse_company("x".repeat(141))).toBeNull();
		// The value that stands for no customer names no company.
		expect(parse_company(NO_CUSTOMER)).toBeNull();
		expect(history_mode(route(), route({ company: "B" }))).toBe("replace");
	});

	test("what is written is read back unchanged", () => {
		const routes = [route(), route({ customer: "A & B = C", state: "mapped" }), route({ customer: NO_CUSTOMER })];
		for (const each of routes) expect(parse_query(serialise(each))).toEqual(each);
		expect(same_route(route(), route())).toBe(true);
		expect(same_route(route(), route({ state: "mapped" }))).toBe(false);
	});

	test("another period is a step the back button undoes, a filter changes the same view", () => {
		expect(history_mode(route(), route())).toBeNull();
		expect(history_mode(route(), route({ period: { month: "2026-11" } }))).toBe("push");
		expect(history_mode(route(), route({ customer: "A" }))).toBe("replace");
		expect(history_mode(route(), route({ state: "unmapped" }))).toBe("replace");
		expect(history_mode(route({ period: null }), route())).toBe("push");
	});
});

describe("changes", () => {
	test("a new period keeps the customer and the state", () => {
		const before = route({ customer: "A", state: "unmapped" });
		expect(change_period(before, { month: "2026-11" })).toEqual({ ...before, period: { month: "2026-11" } });
		expect(change_period(before, { month: "2026-13" })).toBe(before);
		expect(change_period(before, null)).toBe(before);
		expect(change_period(before, { first: "2026-12-14", last: "2026-12-01" })).toBe(before);
	});

	test("a customer is chosen by name, the entries without one by their value, all by null", () => {
		expect(set_customer(route(), " Muster GmbH ")).toEqual(route({ customer: "Muster GmbH" }));
		expect(set_customer(route(), NO_CUSTOMER)).toEqual(route({ customer: "<none>" }));
		expect(set_customer(route({ customer: "A", state: "mapped" }), null)).toEqual(route({ state: "mapped" }));
		const before = route({ customer: "A" });
		expect(set_customer(before, "  ")).toBe(before);
	});

	test("one state at a time, an unknown one changes nothing", () => {
		expect(set_state(route(), "mark_pending")).toEqual(route({ state: "mark_pending" }));
		const before = route({ state: "mapped" });
		expect(set_state(before, "ready")).toBe(before);
	});

	test("the second tap on a state lifts the filter", () => {
		expect(toggle_state(route(), "unmapped")).toEqual(route({ state: "unmapped" }));
		expect(toggle_state(route({ state: "unmapped" }), "unmapped")).toEqual(route());
		expect(toggle_state(route({ state: "unmapped" }), "mapped")).toEqual(route({ state: "mapped" }));
		expect(toggle_state(route({ state: "mapped" }), "all")).toEqual(route());
	});

	test("resetting the filters keeps the period", () => {
		expect(has_filters(route())).toBe(false);
		expect(has_filters(route({ customer: "A" }))).toBe(true);
		expect(has_filters(route({ state: "mapped" }))).toBe(true);
		expect(reset_filters(route({ customer: "A", state: "mapped" }))).toEqual(route());
	});

	test("resetting the filters lifts the company too, which is a filter like the others", () => {
		expect(has_filters(route({ company: "Muster Nord GmbH" }))).toBe(true);
		expect(reset_filters(route({ company: "Muster Nord GmbH", state: "mapped" }))).toEqual(route());
	});

	test("a company is chosen by name, all by null, and period, customer and state stay", () => {
		const before = route({ customer: "A", state: "unmapped" });
		expect(set_company(before, " Muster Nord GmbH ")).toEqual({ ...before, company: "Muster Nord GmbH" });
		expect(set_company(route({ company: "B", state: "mapped" }), null)).toEqual(route({ state: "mapped" }));
		expect(set_company(before, "  ")).toBe(before);
		expect(change_period(route({ company: "B" }), { month: "2026-11" }).company).toBe("B");
	});
});

// The desk's router copies every query parameter of the address into the global frappe.route_options whenever it
// reads a route (frappe/public/js/frappe/router.js:210-217 and 800-817 at v16.61.0, parse and
// set_route_options_from_url; :58-64 for a clicked link), where the next list or new document would take them for
// its filters or defaults.
describe("the desk's route options", () => {
	test("the page's own keys leave them when they hold what the address holds", () => {
		const options = { period: "2026-12", customer: "CUST-0001", state: "unmapped", company: "Muster Nord GmbH" };
		expect(forget_route_options(options, "?period=2026-12&customer=CUST-0001&state=unmapped&company=Muster+Nord+GmbH")).toBe(options);
		expect(options).toEqual({});
	});

	test("a key of another view, and a key of the page with another value, stay", () => {
		const options = { period: "2026-12", customer: "CUST-0002", status: "Open" };
		forget_route_options(options, "?period=2026-12&customer=CUST-0001");
		expect(options).toEqual({ customer: "CUST-0002", status: "Open" });
	});

	test("a key the address does not hold stays, and a key given twice goes by its last value, as the router copies it", () => {
		const options = { customer: "CUST-0001", state: "mapped" };
		forget_route_options(options, "period=2026-12&state=all&state=mapped");
		expect(options).toEqual({ customer: "CUST-0001" });
	});

	test("without route options, or without an address, nothing happens", () => {
		expect(forget_route_options(null, "?period=2026-12")).toBeNull();
		expect(forget_route_options(undefined, "?period=2026-12")).toBeUndefined();
		const options = { period: "2026-12" };
		forget_route_options(options, null);
		expect(options).toEqual({ period: "2026-12" });
	});
});
