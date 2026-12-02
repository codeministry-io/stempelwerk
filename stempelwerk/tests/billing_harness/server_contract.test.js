import { describe, expect, test } from "bun:test";
import { reactive } from "vue";
import { create_api } from "../../public/js/billing/api.js";
import {
	TIMESHEET_ROUTE,
	UNASSIGNED_KEY,
	UNREADABLE_REASONS,
	customer_view,
	selection_title,
	status_badge,
	unreadable_notice,
	unreadable_text,
} from "../../public/js/billing/customer_list.js";
import { DEFAULT_NUMBERS, currency_numbers, currency_text } from "../../public/js/billing/format.js";
import {
	UNASSIGNED,
	history_mode,
	is_unassigned,
	parse_query,
	period_of_answer,
	select_customer,
	serialise,
	shift_period,
	switch_tab,
} from "../../public/js/billing/route.js";
import { create_store } from "../../public/js/billing/store.js";

// The page on the extended server contract: the period the server chooses, the answer's currency, what blocks a
// customer, the unreadable Timesheets, the entries without a customer and the setup status. Invented data.

const EURO = Object.freeze({ code: "EUR", symbol: "€", symbol_on_right: true, precision: 2, number_format: "#.###,##" });
const ANSWER_PERIOD = { first: "2026-10-01", last: "2026-10-31", month: { year: 2026, number: 10 } };

describe("the route", () => {
	test("names no period when the URL names none: the server chooses it", () => {
		expect(parse_query("").period).toBeNull();
		expect(parse_query("customer=Muster+GmbH").period).toBeNull();
		expect(serialise(parse_query("rule=6"))).toBe("rule=6");
	});

	test("the entries without a customer live under a reserved value no customer name can have", () => {
		expect(UNASSIGNED_KEY).toBe(UNASSIGNED);
		const route = parse_query("period=2026-11&customer=+unassigned&tab=preview");
		expect(route.customer).toBe(UNASSIGNED);
		expect(route.tab).toBe("entries");
		expect(is_unassigned(route)).toBe(true);
		expect(serialise(route)).toBe("period=2026-11&customer=+unassigned");
		// A customer that is really called so stays a customer.
		expect(parse_query("customer=unassigned").customer).toBe("unassigned");
		expect(is_unassigned(parse_query("customer=unassigned"))).toBe(false);
	});

	test("selecting it opens the entries tab, and it has no preview tab", () => {
		const on_preview = { ...parse_query("period=2026-11&customer=Muster+GmbH&tab=preview") };
		const route = select_customer(on_preview, UNASSIGNED);
		expect(route).toMatchObject({ customer: UNASSIGNED, tab: "entries" });
		expect(switch_tab(route, "preview")).toBe(route);
	});

	test("the period of an answer becomes the route's period", () => {
		expect(period_of_answer(ANSWER_PERIOD)).toEqual({ month: "2026-10" });
		expect(period_of_answer({ first: "2026-11-03", last: "2026-11-20", month: null })).toEqual({
			first: "2026-11-03",
			last: "2026-11-20",
		});
		expect(period_of_answer({ first: "2026-11-20", last: "2026-11-03", month: null })).toBeNull();
		expect(period_of_answer({ month: { year: 2026, number: 13 } })).toBeNull();
		expect(period_of_answer(null)).toBeNull();
	});

	test("without a period the steps do nothing, and getting one is a step back can undo", () => {
		expect(shift_period(null, -1)).toBeNull();
		const before = parse_query("");
		expect(history_mode(before, { ...before, period: { month: "2026-10" } })).toBe("push");
	});
});

describe("money in the answer's currency", () => {
	const desk = { get_number_format_info: (format) => ({ decimal_str: format.at(-3), group_sep: format[1] }) };

	test("separators from the currency's number format, symbol, side and places from the answer", () => {
		const numbers = currency_numbers(EURO, desk);
		expect(numbers).toEqual({
			decimal: ",",
			group: ".",
			indian: false,
			precision: 2,
			currency: "EUR",
			symbol: "€",
			symbol_on_right: true,
		});
		expect(currency_text("1234567.505", numbers)).toBe("1.234.567,51 €");
		expect(currency_text("12.5", currency_numbers({ ...EURO, precision: 0, symbol_on_right: false }, desk))).toBe("€ 13");
	});

	test("the Indian format groups in pairs; without the desk the plain separators are used", () => {
		const rupee = { code: "INR", symbol: "₹", symbol_on_right: false, precision: 2, number_format: "#,##,###.##" };
		expect(currency_numbers(rupee, desk).indian).toBe(true);
		expect(currency_numbers(EURO, {})).toMatchObject({ decimal: ".", group: ",", symbol: "€", precision: 2 });
		expect(currency_numbers({ ...EURO, symbol: "" }, {}).symbol).toBe("EUR");
	});

	test("an answer without a currency falls back to the site's numbers", () => {
		expect(currency_numbers(null, {})).toBe(DEFAULT_NUMBERS);
		expect(currency_numbers(undefined, {})).toBe(DEFAULT_NUMBERS);
	});
});

describe("what blocks a customer", () => {
	test("each reason as text with its count, never by colour alone", () => {
		const badge = status_badge({
			customer: "Muster GmbH",
			status: "blocked",
			counts: { unmapped: 2, no_rate: 1 },
			blocks: { conflict: 1, unreadable: 3 },
		});
		expect(badge.reasons).toEqual(["2 unmapped", "1 without a rate", "1 on a project of another customer", "3 unreadable"]);
		expect(badge.text).toBe("Blocked: 2 unmapped · 1 without a rate · 1 on a project of another customer · 3 unreadable");
		expect(status_badge({ status: "blocked", counts: {}, blocks: { unreadable: 1 } }).text).toBe("Blocked: 1 unreadable");
		expect(status_badge({ status: "blocked" })).toMatchObject({ text: "Blocked", reasons: [] });
	});

	test("the pinned entry says why its entries have no customer", () => {
		const view = customer_view({
			customers: [],
			unassigned: { entries: 3, recorded_hours_display: "2.5", recorded_text: "2:30" },
			unassigned_counts: { unmapped: 2, conflict: 1, excluded: 4, unreadable: 0 },
		});
		expect(view.pinned.reasons).toBe("2 without a customer mapping · 1 on a project of another customer");
		const plain = customer_view({ customers: [], unassigned: { entries: 1 } });
		expect(plain.pinned.reasons).toBe("");
	});

	test("the selection without a customer has its own title", () => {
		expect(selection_title({ customer: UNASSIGNED })).toBe("Unmapped");
		expect(selection_title({ customer: "Muster GmbH" })).toBe("Muster GmbH");
		expect(selection_title({ customer: null })).toBe("");
	});
});

describe("the unreadable Timesheets", () => {
	test("none, no notice", () => {
		expect(unreadable_notice(null)).toBeNull();
		expect(unreadable_notice({ unreadable: [], totals: { unreadable: 0 } })).toBeNull();
	});

	test("each a link to its Timesheet with a sentence for its reason, and how many more there are", () => {
		const notice = unreadable_notice({
			unreadable: [
				{ timesheet: "TS-2026-0009", customer: "Muster GmbH", reason: "rate" },
				{ timesheet: "TS 10/a", customer: null, reason: "solar_flare" },
			],
			totals: { unreadable: 5 },
		});
		expect(notice.heading).toBe("5 Timesheets cannot be read and are not billed.");
		expect(notice.items).toEqual([
			{ timesheet: "TS-2026-0009", href: "/app/timesheet/TS-2026-0009", customer: "Muster GmbH", text: unreadable_text("rate") },
			{ timesheet: "TS 10/a", href: "/app/timesheet/TS%2010%2Fa", customer: null, text: "The Timesheet cannot be read." },
		]);
		expect(notice.more).toBe("3 more are not listed.");
		expect(TIMESHEET_ROUTE).toBe("/app/timesheet/");
		const one = unreadable_notice({ unreadable: [{ timesheet: "TS-1", customer: null, reason: "begin" }] });
		expect(one).toMatchObject({ heading: "1 Timesheet cannot be read and is not billed.", more: "" });
	});

	test("every reason the server names has its own sentence", () => {
		expect(UNREADABLE_REASONS).toEqual(["several_time_logs", "state", "references", "begin", "rate", "customer", "record"]);
		const texts = UNREADABLE_REASONS.map(unreadable_text);
		expect(new Set(texts).size).toBe(UNREADABLE_REASONS.length);
	});
});

describe("the API module", () => {
	test("the batch and setup methods send their own names with their verbs", async () => {
		const sent = [];
		const frappe = {
			call(request) {
				sent.push([request.method, request.type, request.args]);
				request.callback({ message: { ok: 1 } });
			},
		};
		const api = create_api(frappe);
		await api.setup_status();
		await api.batch_status({ run: "BR-0001" });
		await api.batch_runs();
		await api.retry_batch({ run: "BR-0001" });
		expect(sent).toEqual([
			["stempelwerk.api.setup_status", "GET", {}],
			["stempelwerk.api.batch_status", "GET", { run: "BR-0001" }],
			["stempelwerk.api.batch_runs", "GET", {}],
			["stempelwerk.api.retry_batch", "POST", { run: "BR-0001" }],
		]);
	});
});

// The store with an API that answers at once; `answers` replaces single methods.
function setup(answers = {}) {
	const calls = [];
	const routes = [];
	const base = {
		overview: (values) => ({
			ok: true,
			value: { period: values.period ? null : ANSWER_PERIOD, customers: [{ customer: "Muster GmbH", status: "ready" }], unassigned: { entries: 2 } },
		}),
		fetch_status: () => ({ ok: true, value: { last_run: { name: "FL-1" } } }),
		setup_status: () => ({ ok: true, value: { enabled: true, complete: true, ready: true, problems: [], can_open_settings: false } }),
		entries: () => ({ ok: true, value: { customer: null, entries: [], left_out: [{ reference: "TS-1", reason: "unmapped" }] } }),
		preview: () => ({ ok: true, value: { lines: [] } }),
		create_draft: () => ({ ok: true, value: { invoice: "X", report: null } }),
		...answers,
	};
	const api = {};
	for (const [name, answer] of Object.entries(base)) {
		api[name] = (values) => {
			calls.push([name, values]);
			return Promise.resolve(answer(values));
		};
	}
	const store = create_store({
		reactive,
		api,
		settings: { load: () => Promise.resolve({}), save: () => Promise.resolve(true) },
		write_route: (query, mode) => routes.push([query, mode]),
	});
	return { store, calls, routes, names: () => calls.map(([name]) => name) };
}

describe("the store", () => {
	test("without a period in the URL it asks without one and takes the period from the answer", async () => {
		const { store, calls, routes } = setup();
		await store.start("");
		expect(calls[0]).toEqual(["overview", { period: null, rule: "none", grouping: "project" }]);
		expect(store.state.route.period).toEqual({ month: "2026-10" });
		expect(routes).toEqual([["period=2026-10&rule=none&grouping=project", "replace"]]);
		expect(store.state.status).toBe("ready");
	});

	test("an open customer waits for the period before it loads", async () => {
		const { store, calls } = setup();
		await store.start("customer=Muster+GmbH");
		expect(calls.find(([name]) => name === "entries")).toEqual([
			"entries",
			{ customer: "Muster GmbH", period: { month: "2026-10" }, rule: "none" },
		]);
	});

	test("a failed first overview without a period leaves the period open, and a retry asks again", async () => {
		let fail = true;
		const { store, names } = setup({
			overview: (values) =>
				fail
					? { ok: false, error: { message: "Down.", type: null } }
					: { ok: true, value: { period: values.period ? null : ANSWER_PERIOD, customers: [], unassigned: { entries: 0 } } },
		});
		await store.start("customer=Muster+GmbH");
		expect(store.state).toMatchObject({ status: "error", error: "Down." });
		expect(store.state.route.period).toBeNull();
		expect(names()).not.toContain("entries");
		fail = false;
		await store.refresh();
		expect(store.state.route.period).toEqual({ month: "2026-10" });
		expect(store.state.status).toBe("empty");
	});

	test("an answer whose period cannot be read leaves the page in its error state", async () => {
		const { store } = setup({ overview: () => ({ ok: true, value: { period: { month: { year: 0, number: 0 } } } }) });
		await store.start("");
		expect(store.state.status).toBe("error");
		expect(store.state.error).toBe("The server did not say which period it chose. Try again.");
	});

	test("a URL without a period on a page that has one asks the server for its default", async () => {
		const { store, calls } = setup();
		await store.start("period=2026-11");
		calls.length = 0;
		await store.apply_query("");
		expect(calls[0]).toEqual(["overview", { period: null, rule: "none", grouping: "project" }]);
		expect(store.state.route.period).toEqual({ month: "2026-10" });
	});

	test("the setup status is read once when the page starts", async () => {
		const { store, names } = setup();
		await store.start("period=2026-11");
		await store.refresh();
		expect(names().filter((name) => name === "setup_status")).toHaveLength(1);
		expect(store.state.setup).toMatchObject({ ready: true, can_open_settings: false });
		expect(store.state.setup_error).toBeNull();
	});

	test("a setup status that cannot be read is kept as an error, and the overview still loads", async () => {
		const { store } = setup({ setup_status: () => ({ ok: false, error: { message: "Nope.", type: "PermissionError" } }) });
		await store.start("period=2026-11");
		expect(store.state.setup).toBeNull();
		expect(store.state.setup_error).toEqual({ message: "Nope.", type: "PermissionError" });
		expect(store.state.status).toBe("ready");
		const stale = setup({ setup_status: () => ({ ok: false, stale: true }) });
		await stale.store.start("period=2026-11");
		expect(stale.store.state.setup_error).toBeNull();
	});

	test("the kind of a failure is kept beside its sentence", async () => {
		const { store } = setup({ overview: () => ({ ok: false, error: { message: "No.", type: "PermissionError" } }) });
		await store.start("period=2026-11");
		expect(store.state).toMatchObject({ status: "error", error: "No.", error_type: "PermissionError" });
	});

	test("the entries without a customer: asked without a customer, no preview, no draft", async () => {
		const { store, calls, names } = setup();
		await store.start("period=2026-11&customer=+unassigned");
		expect(calls.find(([name]) => name === "entries")).toEqual(["entries", { period: { month: "2026-11" }, rule: "none" }]);
		expect(store.state.entries.left_out).toHaveLength(1);
		await store.switch_tab("preview");
		await store.load_preview();
		expect(await store.create_draft()).toBe(false);
		expect(names()).not.toContain("preview");
		expect(names()).not.toContain("create_draft");
	});

	test("the pinned entry opens them as a selection of its own", async () => {
		const { store, routes } = setup();
		await store.start("period=2026-11");
		await store.select_customer(UNASSIGNED);
		expect(store.state.route).toMatchObject({ customer: UNASSIGNED, tab: "entries" });
		expect(routes.at(-1)).toEqual(["period=2026-11&customer=+unassigned&rule=none&grouping=project", "push"]);
	});
});
