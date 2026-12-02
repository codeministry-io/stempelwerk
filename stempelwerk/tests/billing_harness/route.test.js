import { describe, expect, test } from "bun:test";
import {
	DEFAULT_OPTIONS,
	MAX_NAME,
	QUERY_KEYS,
	change_period,
	fill_options,
	history_mode,
	parse_customer,
	parse_period,
	parse_query,
	period_args,
	period_text,
	same_route,
	select_customer,
	serialise,
	set_filter,
	set_grouping,
	set_rule,
	shift_period,
	site_today,
	switch_tab,
	toggle_tab,
	UNASSIGNED,
} from "../../public/js/billing/route.js";

function route(overrides = {}) {
	return {
		period: { month: "2026-11" },
		customer: null,
		tab: "entries",
		filter: "all",
		rule: "15",
		grouping: "project",
		...overrides,
	};
}

describe("periods", () => {
	test("a month and a range are read in the one form the contract takes", () => {
		expect(parse_period("2026-11")).toEqual({ month: "2026-11" });
		expect(parse_period("2026-11-03..2026-11-20")).toEqual({ first: "2026-11-03", last: "2026-11-20" });
		expect(parse_period("2026-02-28..2026-02-28")).toEqual({ first: "2026-02-28", last: "2026-02-28" });
		expect(parse_period("2028-02-29..2028-03-01")).toEqual({ first: "2028-02-29", last: "2028-03-01" });
	});

	test.each([
		[""],
		[null],
		[undefined],
		[202611],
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
	])("%p is no period", (text) => {
		expect(parse_period(text)).toBeNull();
	});

	test("a range spans at most 366 days, both included", () => {
		expect(parse_period("2028-01-01..2028-12-31")).toEqual({ first: "2028-01-01", last: "2028-12-31" });
		expect(parse_period("2027-01-01..2028-01-01")).toEqual({ first: "2027-01-01", last: "2028-01-01" });
		expect(parse_period("2027-01-01..2028-01-02")).toBeNull();
	});

	test("a period is written and sent the way it is read", () => {
		expect(period_text({ month: "2026-11" })).toBe("2026-11");
		expect(period_text({ first: "2026-11-03", last: "2026-11-20" })).toBe("2026-11-03..2026-11-20");
		expect(period_args({ month: "2026-11" })).toEqual({ month: "2026-11" });
		expect(period_args({ first: "2026-11-03", last: "2026-11-20" })).toEqual({
			first: "2026-11-03",
			last: "2026-11-20",
		});
	});

	test("the site's today comes from the desk's clock in the system time zone", () => {
		const frappe = { datetime: { system_datetime: () => "2026-12-02 00:15:00" } };
		expect(site_today(frappe)).toBe("2026-12-02");
	});

	test.each([
		[undefined],
		[{}],
		[{ datetime: {} }],
		[{ datetime: { system_datetime: () => "02-12-2026 00:15" } }],
		[{ datetime: { system_datetime: () => undefined } }],
		[
			{
				datetime: {
					system_datetime: () => {
						throw new Error("no boot");
					},
				},
			},
		],
	])("an unknown today is null, never the browser's clock (%#)", (frappe) => {
		expect(site_today(frappe)).toBeNull();
	});

	test("a month steps by months, a range by its own length", () => {
		expect(shift_period({ month: "2026-11" }, -1)).toEqual({ month: "2026-10" });
		expect(shift_period({ month: "2026-12" }, 1)).toEqual({ month: "2027-01" });
		expect(shift_period({ month: "2026-01" }, -1)).toEqual({ month: "2025-12" });
		expect(shift_period({ first: "2026-11-01", last: "2026-11-10" }, 1)).toEqual({
			first: "2026-11-11",
			last: "2026-11-20",
		});
		expect(shift_period({ first: "2026-11-01", last: "2026-11-10" }, -1)).toEqual({
			first: "2026-10-22",
			last: "2026-10-31",
		});
	});

	test("a step that would leave the years the contract takes keeps the period", () => {
		expect(shift_period({ month: "1000-01" }, -1)).toEqual({ month: "1000-01" });
		expect(shift_period({ month: "9999-12" }, 1)).toEqual({ month: "9999-12" });
		expect(shift_period({ first: "9999-12-20", last: "9999-12-31" }, 1)).toEqual({
			first: "9999-12-20",
			last: "9999-12-31",
		});
	});
});

describe("the route", () => {
	test("the reserved value of the entries without a customer survives the URL as the harness and the page write it", () => {
		// URLSearchParams writes the leading space as "+", and reads "+" back as a space.
		const written = new URLSearchParams({ customer: UNASSIGNED }).toString();
		expect(written).toBe("customer=+unassigned");
		expect(parse_query(written).customer).toBe(UNASSIGNED);
		// "+unassigned" set as a value is a literal plus ("%2B"): a customer of that name, not the pinned entry.
		expect(parse_query(new URLSearchParams({ customer: "+unassigned" }).toString()).customer).toBe("+unassigned");
	});

	test("a full query is read", () => {
		const query = "?period=2026-10&customer=Muster+GmbH&tab=preview&filter=blocked&rule=6&grouping=entry";
		expect(parse_query(query)).toEqual({
			period: { month: "2026-10" },
			customer: "Muster GmbH",
			tab: "preview",
			filter: "blocked",
			rule: "6",
			grouping: "entry",
		});
	});

	test("an empty query gives the defaults and leaves rounding and grouping to the user's settings", () => {
		for (const query of ["", "?", undefined, null]) {
			expect(parse_query(query)).toEqual({
				period: null,
				customer: null,
				tab: "entries",
				filter: "all",
				rule: null,
				grouping: null,
			});
		}
	});

	test("every invalid value falls back to its default on its own", () => {
		const query =
			"period=2026-13&customer=%20%20&tab=invoice&filter=done&rule=30&grouping=customer&other=1";
		expect(parse_query(query)).toEqual(parse_query(""));
	});

	test("a key given twice is ambiguous and falls back too", () => {
		const parsed = parse_query("period=2026-10&period=2026-09&customer=A&customer=B&rule=6&rule=15");
		expect(parsed.period).toBeNull();
		expect(parsed.customer).toBeNull();
		expect(parsed.rule).toBeNull();
	});

	test("a tab without a customer is the default tab", () => {
		expect(parse_query("tab=preview").tab).toBe("entries");
	});

	test("a customer name is trimmed and at most as long as a document name", () => {
		expect(parse_customer("  Muster GmbH ")).toBe("Muster GmbH");
		expect(parse_customer("x".repeat(MAX_NAME))).toBe("x".repeat(MAX_NAME));
		expect(parse_customer("x".repeat(MAX_NAME + 1))).toBeNull();
		expect(parse_customer("   ")).toBeNull();
		expect(parse_customer(7)).toBeNull();
	});

	test("a route is written in a stable order, leaving out what is default", () => {
		expect(QUERY_KEYS).toEqual(["period", "customer", "tab", "filter", "rule", "grouping"]);
		expect(serialise(route())).toBe("period=2026-11&rule=15&grouping=project");
		expect(
			serialise(route({ customer: "Muster & Söhne", tab: "preview", filter: "ready", grouping: "entry" }))
		).toBe("period=2026-11&customer=Muster+%26+S%C3%B6hne&tab=preview&filter=ready&rule=15&grouping=entry");
		expect(serialise(route({ rule: null, grouping: null }))).toBe("period=2026-11");
		expect(serialise(route({ period: { first: "2026-11-03", last: "2026-11-20" } }))).toBe(
			"period=2026-11-03..2026-11-20&rule=15&grouping=project"
		);
	});

	test("reading what was written gives the same route back", () => {
		const routes = [
			route(),
			route({ customer: "Muster & Söhne", tab: "preview", filter: "unassigned", rule: "none" }),
			route({ period: { first: "2026-11-03", last: "2026-11-20" }, filter: "nothing_open", grouping: "activity" }),
			route({ customer: "A=B?C#D", grouping: "project_activity" }),
		];
		for (const each of routes) {
			expect(parse_query(serialise(each))).toEqual(each);
			expect(same_route(parse_query(`?${serialise(each)}`), each)).toBe(true);
		}
	});

	test("two routes are the same when every part is", () => {
		expect(same_route(route(), route())).toBe(true);
		expect(same_route(route(), route({ period: { month: "2026-10" } }))).toBe(false);
		expect(same_route(route(), route({ filter: "ready" }))).toBe(false);
	});
});

describe("transitions", () => {
	test("choosing a customer opens it and keeps the tab", () => {
		expect(select_customer(route({ tab: "entries" }), " Muster GmbH ")).toEqual(route({ customer: "Muster GmbH" }));
		const preview = route({ customer: "A", tab: "preview" });
		expect(select_customer(preview, "B")).toEqual(route({ customer: "B", tab: "preview" }));
	});

	test("choosing no customer goes back to the list and to the entries tab", () => {
		expect(select_customer(route({ customer: "A", tab: "preview" }), null)).toEqual(route());
	});

	test("an invalid customer name changes nothing", () => {
		const before = route({ customer: "A" });
		expect(select_customer(before, "  ")).toBe(before);
	});

	test("a new period keeps the customer, the tab and the filter", () => {
		const before = route({ customer: "A", tab: "preview", filter: "blocked" });
		expect(change_period(before, { month: "2026-10" })).toEqual({ ...before, period: { month: "2026-10" } });
	});

	test("an invalid period changes nothing", () => {
		const before = route();
		expect(change_period(before, { month: "2026-13" })).toBe(before);
		expect(change_period(before, null)).toBe(before);
	});

	test("the tab switches only with a customer open", () => {
		const open = route({ customer: "A" });
		expect(switch_tab(open, "preview").tab).toBe("preview");
		expect(switch_tab(open, "invoice")).toBe(open);
		const closed = route();
		expect(switch_tab(closed, "preview")).toBe(closed);
		expect(toggle_tab(open).tab).toBe("preview");
		expect(toggle_tab(route({ customer: "A", tab: "preview" })).tab).toBe("entries");
	});

	test("filter, rounding and grouping take only their choices", () => {
		const before = route();
		expect(set_filter(before, "unassigned").filter).toBe("unassigned");
		expect(set_filter(before, "done")).toBe(before);
		expect(set_rule(before, "6").rule).toBe("6");
		expect(set_rule(before, 6)).toBe(before);
		expect(set_grouping(before, "activity").grouping).toBe("activity");
		expect(set_grouping(before, "customer")).toBe(before);
	});

	test("rounding and grouping come from the route, then the user's settings, then the defaults", () => {
		const bare = route({ rule: null, grouping: null });
		expect(fill_options(bare, {})).toEqual(route({ ...DEFAULT_OPTIONS }));
		expect(fill_options(bare, { rule: "6", grouping: "entry" })).toEqual(route({ rule: "6", grouping: "entry" }));
		expect(fill_options(bare, { rule: "30", grouping: null })).toEqual(route({ ...DEFAULT_OPTIONS }));
		expect(fill_options(route(), { rule: "6", grouping: "entry" })).toEqual(route());
		expect(fill_options(bare, undefined)).toEqual(route({ ...DEFAULT_OPTIONS }));
	});

	test("navigation adds to the history, a change of view replaces its entry", () => {
		const before = route();
		expect(history_mode(before, before)).toBeNull();
		expect(history_mode(before, { ...before })).toBeNull();
		expect(history_mode(before, route({ period: { month: "2026-10" } }))).toBe("push");
		expect(history_mode(before, route({ customer: "A" }))).toBe("push");
		expect(history_mode(route({ customer: "A" }), route({ customer: "A", tab: "preview" }))).toBe("push");
		expect(history_mode(before, route({ filter: "ready" }))).toBe("replace");
		expect(history_mode(before, route({ rule: "6" }))).toBe("replace");
		expect(history_mode(before, route({ grouping: "entry" }))).toBe("replace");
	});
});
