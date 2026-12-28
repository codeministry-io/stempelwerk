import { expect, test } from "bun:test";
import contract from "./contract.json";
import { ENTRIES, FETCH_STATUS, FETCH_THREE, LAST_RUN, LIST, MAP_RESULT, OVERVIEW, OVERVIEW_EMPTY, OVERVIEW_WITHOUT_MARK, PAGE, SETUP_MISSING, SETUP_NONE, SETUP_READY, SETUP_THREE } from "./fixtures.js";

const keys = contract.keys;
const answer = Object.fromEntries(contract.methods.map((method) => [method.name, method.answer]));

test.each([
	["a period with entries", OVERVIEW],
	["the export mark switched off", OVERVIEW_WITHOUT_MARK],
	["an empty period", OVERVIEW_EMPTY],
])("the overview of %s has the keys of the contract", (_name, overview) => {
	expect(Object.keys(overview)).toEqual(answer.overview);
	expect(Object.keys(overview.period)).toEqual(keys.period);
	expect(Object.keys(overview.totals)).toEqual(keys.totals);
	for (const total of [...Object.values(overview.totals), overview.without_customer]) {
		expect(Object.keys(total)).toEqual(keys.total);
	}
	expect(Object.keys(overview.missing)).toEqual(contract.kinds);
	for (const customer of overview.customers) expect(Object.keys(customer)).toEqual(keys.customer);
});

test("a page of entries has the keys of the contract and the size of a page", () => {
	expect(Object.keys(PAGE)).toEqual(answer.entries);
	expect(PAGE.page_size).toBe(contract.page_size);
	expect(contract.state_filters).toContain(PAGE.state);
	for (const day of PAGE.days) expect(Object.keys(day)).toEqual(keys.day);
	expect(Object.keys(LIST)).toEqual(["page", "total", "remaining", "more", "entries", "days"]);
});

test("every entry has the keys, the parts and the codes of the contract", () => {
	const parts = contract.kinds.map((kind) => kind.toLowerCase());
	for (const entry of ENTRIES) {
		expect(Object.keys(entry)).toEqual(keys.entry);
		for (const name of parts) {
			expect(Object.keys(entry[name])).toEqual(keys.part);
			if (entry[name].kimai) expect(Object.keys(entry[name].kimai)).toEqual(keys.kimai);
		}
		expect(contract.entry_states).toContain(entry.state);
		expect(contract.marks).toContain(entry.mark);
		expect([null, ...contract.stale_reasons]).toContain(entry.stale);
		expect(entry.missing.filter((kind) => !contract.kinds.includes(kind))).toEqual([]);
		expect(entry.missing.length > 0).toBe(entry.state === "unmapped");
	}
	expect(new Set(ENTRIES.map((entry) => entry.mark))).toEqual(new Set(contract.marks));
});

test("the setup and the last run have the keys of the contract", () => {
	for (const setup of [SETUP_READY, SETUP_MISSING, SETUP_NONE, SETUP_THREE]) {
		expect(Object.keys(setup)).toEqual(answer.setup_status);
		for (const connection of setup.connections) expect(Object.keys(connection)).toEqual(keys.setup);
	}
	expect(SETUP_MISSING.connections[0].problems).toEqual(contract.setup_problems);
	expect(Object.keys(LAST_RUN)).toEqual(keys.last_run);
});

test("the answer of a mapping has the keys and the codes of the contract", () => {
	expect(Object.keys(MAP_RESULT)).toEqual(answer.map);
	expect(MAP_RESULT.affected.length).toBeLessThanOrEqual(contract.max_affected);
	for (const row of MAP_RESULT.affected) {
		expect(Object.keys(row)).toEqual(keys.affected);
		expect(contract.entry_states).toContain(row.state);
		expect([null, ...contract.stale_reasons]).toContain(row.stale);
		expect(ENTRIES.map((entry) => entry.timesheet)).toContain(row.timesheet);
	}
	expect(MAP_RESULT.affected_total).toBe(MAP_RESULT.affected.length);
});

test("the state of the fetch and the counts of its last run are those of the contract", () => {
	expect(Object.keys(FETCH_THREE)).toEqual(answer.fetch_status);
	for (const status of [FETCH_STATUS, ...FETCH_THREE.connections]) expect(Object.keys(status)).toEqual(keys.fetch_status);
	expect(Object.keys(FETCH_STATUS.last_run.counts)).toEqual(keys.counts);
	expect(contract.run_states).toContain(FETCH_STATUS.last_run.status);
	expect(FETCH_STATUS.last_run.status).toBe("partial");
	expect(FETCH_STATUS.last_run.counts.export_pending).toBeGreaterThan(0);
});
