import { describe, expect, test } from "bun:test";
import contract from "./contract.json";
import { DASHBOARD_SCENARIOS, MONTH, PERIODS, PREVIOUS, YEAR, figure_of } from "./dashboard_fixtures.js";
import { SCENARIOS } from "./fixtures.js";
import { period_text } from "../../public/js/import/route.js";

const keys = contract.keys;
const answer = Object.fromEntries(contract.methods.map((method) => [method.name, method.answer]));

describe("the example answers of the dashboard", () => {
	test.each([
		["month", MONTH],
		["previous", PREVIOUS],
		["year", YEAR],
	])("the overview of the %s has the keys of the contract and the period it is asked for", (name, overview) => {
		expect(Object.keys(overview)).toEqual(answer.overview);
		expect(Object.keys(overview.totals)).toEqual(keys.totals);
		for (const customer of overview.customers) expect(Object.keys(customer)).toEqual(keys.customer);
		expect(overview.period.value).toBe(period_text(PERIODS[name]));
		expect(figure_of(overview.period.value)).toBe(name);
	});

	test("the customers of the month add up to its total, as the server's would", () => {
		const sum = (key) => MONTH.customers.reduce((all, row) => all + row[key], 0);
		expect([sum("entries"), sum("hours")]).toEqual([MONTH.totals.all.entries, MONTH.totals.all.hours]);
	});

	test.each(Object.entries(DASHBOARD_SCENARIOS))("%p answers in the shapes of the contract", (name, scenario) => {
		expect(name.startsWith("dashboard_")).toBe(true);
		expect(SCENARIOS).not.toHaveProperty(name);
		expect(Object.keys(scenario.setup)).toEqual(answer.setup_status);
		for (const connection of scenario.setup.connections) {
			expect(Object.keys(connection)).toEqual(keys.setup);
			for (const problem of connection.problems) expect(contract.setup_problems).toContain(problem);
		}
		expect(Object.keys(scenario.fetch)).toEqual(answer.fetch_status);
		expect(scenario.fetch.connections.map((one) => one.company)).toEqual(scenario.setup.connections.map((one) => one.company));
		for (const connection of scenario.fetch.connections) {
			expect(Object.keys(connection)).toEqual(keys.fetch_status);
			if (connection.last_run) {
				expect(Object.keys(connection.last_run)).toEqual(keys.last_run);
				expect(contract.run_states).toContain(connection.last_run.status);
			}
			for (const overview of Object.values(scenario.overviews)) expect(overview.export_mark).toBe(connection.export_mark);
		}
		for (const failing of Object.keys(scenario.fail || {})) expect(Object.keys(PERIODS)).toContain(failing);
	});
});
