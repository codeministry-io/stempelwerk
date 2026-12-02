import { expect, test } from "bun:test";
import { DEFAULT_NUMBERS } from "../../public/js/billing/format.js";
import { kpi_figures, kpi_filter } from "../../public/js/billing/kpi.js";

const GERMAN = { ...DEFAULT_NUMBERS, decimal: ",", group: ".", symbol: "€", symbol_on_right: true };

const OVERVIEW = {
	totals: {
		duration: { billed: 153000, billed_hours_display: "42.5" },
		amount: "3825.00",
		customers: { ready: 7, blocked: 2, nothing_open: 1205 },
		unmapped: 3,
		unreadable: 0,
	},
};

test("the figures are the server's totals, formatted, each with the filter it sets", () => {
	expect(kpi_figures(OVERVIEW, "all", GERMAN)).toEqual([
		{ key: "hours", label: "Open hours", value: "42,50 h", filter: null, active: false },
		{ key: "amount", label: "Net amount", value: "3.825,00 €", filter: null, active: false },
		{ key: "ready", label: "Ready", value: "7", filter: "ready", active: false },
		{ key: "blocked", label: "Blocked", value: "2", filter: "blocked", active: false },
		{ key: "nothing_open", label: "Nothing open", value: "1.205", filter: "nothing_open", active: false },
		{ key: "unmapped", label: "Unmapped", value: "3", filter: "unassigned", active: false },
	]);
});

test("the figure of the route's filter is the pressed one", () => {
	const pressed = kpi_figures(OVERVIEW, "blocked", GERMAN).filter((figure) => figure.active);
	expect(pressed.map((figure) => figure.key)).toEqual(["blocked"]);
});

test("a figure the answer lacks is shown as missing, never as zero", () => {
	const figures = kpi_figures({ totals: { customers: {} } }, "all", DEFAULT_NUMBERS);
	expect(figures.map((figure) => figure.value)).toEqual(["", "", "", "", "", ""]);
	expect(kpi_figures({ totals: { duration: null, amount: "1", customers: null } }, "all", DEFAULT_NUMBERS)[0].value).toBe("");
});

test("without an overview there are no figures", () => {
	expect(kpi_figures(null, "all", DEFAULT_NUMBERS)).toEqual([]);
	expect(kpi_figures({}, "all", DEFAULT_NUMBERS)).toEqual([]);
});

test("the two sums set no filter, so they are never pressed, not even while all customers are shown", () => {
	const plain = kpi_figures(OVERVIEW, "all", GERMAN).filter((figure) => !figure.filter);
	expect(plain.map((figure) => figure.key)).toEqual(["hours", "amount"]);
	expect(kpi_figures(OVERVIEW, "all", GERMAN).some((figure) => figure.active)).toBe(false);
});

test("a status figure toggles its filter; a sum leaves the filter as it is", () => {
	expect(kpi_filter("all", { filter: "ready" })).toBe("ready");
	expect(kpi_filter("ready", { filter: "ready" })).toBe("all");
	expect(kpi_filter("blocked", { filter: null })).toBe("blocked");
});
