import { describe, expect, test } from "bun:test";
import {
	chooses_company,
	companies_of,
	company_label,
	company_options,
	fetch_state,
	is_under_way,
	names_company,
	next_order,
	selected,
	selected_mark,
	selected_setups,
	state_of,
} from "../../public/js/import/connections.js";
import { connection_rows, failed_headline, selection_line, visible_rows } from "../../public/js/import/fetch_status.js";
import {
	COMPANIES,
	FAILED_RUN,
	FETCH_STATUS,
	FETCH_THREE,
	LAST_RUN,
	SETUP_NONE,
	SETUP_READY,
	SETUP_THREE,
	setup_connection,
	setup_of,
} from "./fixtures.js";

const [NORTH, SOUTH, WEST] = COMPANIES;
const FINE = { ...LAST_RUN, status: "success", counts: { read: 48 } };
const relative = () => "3 minutes ago";

function item(company, extra = {}) {
	return { ...FETCH_STATUS, company, last_run: FINE, ...extra };
}

function state(extra = {}) {
	const { company = null, ...rest } = extra;
	const all = { ...fetch_state(), route: { company }, setup: SETUP_THREE, connections: FETCH_THREE.connections, can_read_fetch_log: true, list: null, ...rest };
	return { ...all, order: rest.order || next_order(all) };
}

describe("the choice of the company", () => {
	test("offers the companies of the setup, by the server's order, with all of them first", () => {
		expect(companies_of(state())).toEqual(COMPANIES);
		expect(company_options(state({ company: SOUTH }))).toEqual([
			{ value: null, label: "All permitted companies", selected: false },
			{ value: NORTH, label: NORTH, selected: false },
			{ value: SOUTH, label: SOUTH, selected: true },
			{ value: WEST, label: WEST, selected: false },
		]);
	});

	test("takes them from the state of the fetch where the setup could not be read, and knows none before either", () => {
		expect(companies_of(state({ setup: null }))).toEqual(COMPANIES);
		expect(companies_of(state({ setup: null, connections: null }))).toEqual([]);
	});

	test("is hidden for a user who sees one company or none", () => {
		expect(chooses_company(state())).toBe(true);
		expect(chooses_company(state({ setup: SETUP_READY }))).toBe(false);
		expect(chooses_company(state({ setup: SETUP_READY, company: NORTH }))).toBe(false);
		expect(chooses_company(state({ setup: SETUP_NONE }))).toBe(false);
	});

	test("a company of the address without a connection is listed, so there is a way back from it", () => {
		const elsewhere = state({ setup: SETUP_READY, company: "Fremd AG" });
		expect(chooses_company(elsewhere)).toBe(true);
		expect(company_options(elsewhere).at(-1)).toEqual({ value: "Fremd AG", label: "Fremd AG", selected: true });
	});

	test("its button says what it filters, and a narrow one a chosen company alone", () => {
		expect(company_label(null, false)).toBe("Company: All");
		expect(company_label(null, true)).toBe("Company: All");
		expect(company_label(SOUTH, false)).toBe(`Company: ${SOUTH}`);
		expect(company_label(SOUTH, true)).toBe(SOUTH);
	});
});

describe("what the chosen company leaves", () => {
	test("every connection, or the one of the company", () => {
		expect(selected(state()).map((one) => one.company)).toEqual(COMPANIES);
		expect(selected(state({ company: SOUTH })).map((one) => one.company)).toEqual([SOUTH]);
		expect(selected(state({ connections: null }))).toEqual([]);
		expect(selected_setups(state({ company: WEST })).map((one) => one.company)).toEqual([WEST]);
		expect(selected_setups(state({ setup: null }))).toBeNull();
	});

	test("the export mark is on while one of them has it on, and not known before", () => {
		const connections = [item(NORTH, { export_mark: false }), item(SOUTH)];
		expect(selected_mark(state({ connections }))).toBe(true);
		expect(selected_mark(state({ connections, company: NORTH }))).toBe(false);
		expect(selected_mark(state({ connections: null }))).toBeNull();
		expect(selected_mark(state({ connections: [] }))).toBeNull();
	});

	test("an entry names its company only where the list may hold more than one", () => {
		expect(names_company(state())).toBe(true);
		expect(names_company(state({ company: NORTH }))).toBe(false);
		const one = { setup: SETUP_READY, connections: [item(NORTH)] };
		expect(names_company(state(one))).toBe(false);
		// The entries of a company whose connection was deleted stay readable.
		expect(names_company(state({ ...one, list: { entries: [{ company: NORTH }, { company: SOUTH }] } }))).toBe(true);
	});
});

describe("the order of the connections", () => {
	const all = [
		item("H off", { enabled: false, last_run: FAILED_RUN }),
		item("G never", { last_run: null }),
		item("F fine"),
		item("E runs", { running: true }),
		item("D incomplete"),
		item("C partial", { last_run: { ...FINE, status: "partial" } }),
		item("B failed", { last_run: FAILED_RUN }),
		item("A fine"),
	];
	const setup = setup_of([setup_connection("D incomplete", ["token_missing"])]);

	test("failed, partial, incomplete, running, fetched, never, off", () => {
		const own = state({ connections: all, setup });
		expect(all.map((one) => state_of(own, one)).toReversed()).toEqual(["done", "failed", "partial", "incomplete", "running", "done", "never", "off"]);
	});

	test("and by name within the same", () => {
		const still = all.filter((one) => !one.running);
		const order = next_order(state({ connections: still, setup })).map((row) => row.company);
		expect(order).toEqual(["B failed", "C partial", "D incomplete", "A fine", "F fine", "G never", "H off"]);
	});

	test("a fetch the server refused for a company counts as failed", () => {
		const own = state({ connections: [item(NORTH)], fetch_error: "Not now.", fetch_error_company: NORTH });
		expect(state_of(own, own.connections[0])).toBe("failed");
	});

	test("a run the log shows as not finished is running", () => {
		expect(state_of(state(), item(NORTH, { last_run: { ...FINE, finished: null } }))).toBe("running");
	});

	test("stays as it is while a fetch is under way, and only a new connection joins at the end", () => {
		const before = state();
		expect(before.order.map((row) => row.company)).toEqual([SOUTH, NORTH, WEST]);
		const during = { ...before, asked: [SOUTH], connections: [...before.connections, item("Aachen AG")] };
		expect(next_order(during).map((row) => [row.company, row.state])).toEqual([
			[SOUTH, "failed"],
			[NORTH, "done"],
			[WEST, "off"],
			["Aachen AG", "done"],
		]);
		const gone = { ...before, asked: [SOUTH], connections: before.connections.slice(1) };
		expect(next_order(gone).map((row) => row.company)).toEqual([SOUTH, WEST]);
	});

	test("a fetch of all that has not been answered counts for every connection", () => {
		expect(is_under_way(state({ asked: [null] }), WEST)).toBe(true);
		expect(is_under_way(state({ asked: [NORTH] }), WEST)).toBe(false);
		expect(is_under_way(state({ connections: null }), WEST)).toBe(false);
	});
});

describe("one row per connection", () => {
	const rows = (extra) => connection_rows(state(extra), relative);

	test("names the company, says its state in words and offers to try again where it failed", () => {
		expect(rows()).toEqual([
			{ company: SOUTH, indicator: "red", text: "", detail: "Failed: Kimai did not answer.", retry: true, busy: false, loud: true },
			{ company: NORTH, indicator: "green", text: "Fetched 3 minutes ago", detail: "48 read", retry: false, busy: false, loud: false },
			{ company: WEST, indicator: "gray", text: "Fetching is off", detail: "", retry: false, busy: false, loud: false },
		]);
	});

	test("a connection that was never fetched, one that is incomplete and one with open entries say so", () => {
		const setup = setup_of([setup_connection(NORTH, ["disabled", "address_missing", "token_missing"]), setup_connection(SOUTH), setup_connection(WEST)]);
		const connections = [item(NORTH), item(SOUTH, { last_run: LAST_RUN }), item(WEST, { last_run: null })];
		const shown = Object.fromEntries(rows({ setup, connections }).map((row) => [row.company, row]));
		expect(shown[NORTH]).toMatchObject({ indicator: "orange", detail: "The address of the Kimai server is missing. The API token for Kimai is missing.", loud: true });
		expect(shown[SOUTH]).toMatchObject({ indicator: "orange", detail: "214 read · 3 unmapped · 2 marks pending", loud: true });
		expect(shown[WEST]).toMatchObject({ indicator: "gray", text: "Not fetched yet", detail: "", loud: false });
	});

	test("while its fetch runs a failed row keeps its place and its button, which is busy", () => {
		const before = state();
		const [south] = connection_rows({ ...before, asked: [SOUTH] }, relative);
		expect(south).toMatchObject({ company: SOUTH, indicator: "blue", text: "Fetching from Kimai…", detail: "", retry: true, busy: true, loud: true });
	});

	test("a refused fetch says why, and a failure says nothing more to a user who may not read the log", () => {
		expect(rows({ fetch_error: "Not now.", fetch_error_company: NORTH }).find((row) => row.company === NORTH)).toMatchObject({ indicator: "red", detail: "Not now.", retry: true });
		expect(rows({ can_read_fetch_log: false })[0].detail).toBe("Failed");
	});

	test("the counter of the mark follows the connection, not the others", () => {
		const connections = [item(NORTH, { last_run: LAST_RUN, export_mark: false }), item(SOUTH, { last_run: LAST_RUN })];
		expect(rows({ connections }).map((row) => row.detail)).toEqual(["214 read · 3 unmapped", "214 read · 3 unmapped · 2 marks pending"]);
	});

	test("only the rows of the chosen company", () => {
		expect(rows({ company: NORTH }).map((row) => row.company)).toEqual([NORTH]);
	});
});

describe("the head of the rows", () => {
	test("counts the connections that failed, among several", () => {
		expect(failed_headline(state())).toBe("1 of 3 connections failed");
		expect(failed_headline(state({ company: SOUTH }))).toBe("");
		expect(failed_headline(state({ connections: [item(NORTH), item(SOUTH)] }))).toBe("");
	});
});

describe("how many rows stand open", () => {
	const row = (company, loud = false) => ({ company, loud });
	const names = (shown) => shown.rows.map((each) => each.company).join("");

	test("from 768 pixels at most five, the rest behind a button", () => {
		const six = [..."ABCDEF"].map((name) => row(name));
		expect(visible_rows(six.slice(0, 5), "desktop", false)).toMatchObject({ more: "" });
		const cut = visible_rows(six, "tablet", false);
		expect([names(cut), cut.more]).toEqual(["ABCDE", "1 more connection"]);
		expect(visible_rows([...six, row("G")], "desktop", false).more).toBe("2 more connections");
		const open = visible_rows(six, "desktop", true);
		expect([names(open), open.more]).toEqual(["ABCDEF", "Show fewer"]);
	});

	test("below 768 pixels the inconspicuous ones give way from four rows on, and one row always stands", () => {
		const three = [row("A", true), row("B"), row("C")];
		expect(names(visible_rows(three, "mobile", false))).toBe("ABC");
		const four = visible_rows([...three, row("D")], "mobile", false);
		expect([names(four), four.more]).toEqual(["A", "3 more connections"]);
		expect(names(visible_rows([..."ABCD"].map((name) => row(name)), "mobile", false))).toBe("A");
		const loud = visible_rows([..."ABCD"].map((name) => row(name, true)), "mobile", false);
		expect([names(loud), loud.more]).toEqual(["ABCD", ""]);
	});
});

describe("the one line of the import overview", () => {
	const line = (extra) => selection_line(state(extra), relative);

	test("with one connection in view it is the line of that connection", () => {
		expect(line({ company: SOUTH })).toMatchObject({ state: "failed", text: "The last fetch failed: Kimai did not answer.", retry: true, several: false });
		expect(line({ company: NORTH })).toMatchObject({ state: "done", details: "/desk/kimai-fetch-log/FETCH-2026-00012", several: false });
	});

	test("with several a failure comes first and counts them", () => {
		expect(line()).toMatchObject({ state: "failed", indicator: "red", text: "1 of 3 connections failed", details: null, retry: false, several: true });
	});

	test("without one, the latest fetch and what is open in all of them", () => {
		const late = { ...LAST_RUN, finished: "2026-12-02 09:00:00" };
		const connections = [item(NORTH, { last_run: late }), item(SOUTH), item(WEST, { enabled: false })];
		const asked = [];
		const shown = selection_line(state({ connections }), (time) => (asked.push(time), "just now"));
		expect(asked).toEqual(["2026-12-02 09:00:00"]);
		expect(shown).toMatchObject({ state: "done", indicator: "orange", text: "Fetched just now · 310 read · 3 unmapped · 2 marks pending", details: null, several: true });
	});

	test("a connection that is incomplete keeps the line from being green", () => {
		const connections = [item(NORTH), item(SOUTH)];
		const setup = setup_of([setup_connection(NORTH), setup_connection(SOUTH, ["token_missing"])]);
		expect(line({ connections, setup })).toMatchObject({ indicator: "orange", text: "Fetched 3 minutes ago · 96 read · 1 connection is not set up completely" });
		const both = setup_of([setup_connection(NORTH, ["token_missing"]), setup_connection(SOUTH, ["token_missing"])]);
		expect(line({ connections, setup: both }).text).toContain("2 connections are not set up completely");
	});

	test("never fetched, all switched off, under way, refused and not readable have their own line", () => {
		const never = [item(NORTH, { last_run: null }), item(SOUTH, { last_run: null })];
		expect(line({ connections: never })).toMatchObject({ state: "never", indicator: "gray", several: true });
		expect(line({ connections: never.map((one) => ({ ...one, enabled: false })) })).toMatchObject({ state: "off", text: "Fetching is off", several: true });
		expect(line({ asked: [NORTH], fetching: true })).toMatchObject({ state: "running", busy: true, several: true });
		expect(line({ fetch_error: "Fetching is switched off in every Kimai connection." })).toMatchObject({ state: "failed", retry: true, several: true });
		expect(line({ fetch_read_error: "Lost." })).toMatchObject({ state: "unread", reread: true });
		expect(line({ connections: null })).toMatchObject({ state: "unknown", several: false });
	});

	test("a refusal for one connection counts among the failed ones", () => {
		expect(line({ fetch_error: "Not now.", fetch_error_company: NORTH }).text).toBe("2 of 3 connections failed");
		expect(line({ company: NORTH, fetch_error: "Not now.", fetch_error_company: NORTH }).text).toBe("Not now.");
		expect(line({ company: NORTH, fetch_error: "Not now.", fetch_error_company: SOUTH }).state).toBe("done");
	});

	test("without a connection it says so and has nothing to fetch", () => {
		expect(line({ connections: [] })).toMatchObject({ state: "none", indicator: "gray", text: "There is no Kimai connection.", retry: false });
		expect(line({ company: "Fremd AG" })).toMatchObject({ state: "none" });
	});
});
