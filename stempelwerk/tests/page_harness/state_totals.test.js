import { describe, expect, test } from "bun:test";
import { state_tiles, tile_columns, tile_label } from "../../public/js/import/state_totals.js";
import { STATES } from "../../public/js/import/route.js";
import contract from "./contract.json";
import { OVERVIEW, OVERVIEW_EMPTY, OVERVIEW_WITHOUT_MARK } from "./fixtures.js";

const GERMAN = { decimal: ",", group: "." };
const ROUTE = { period: { month: "2026-12" }, customer: null, state: "all" };

function tiles(overview = OVERVIEW, route = ROUTE, all_tile = true) {
	return state_tiles(overview, route, { all_tile, numbers: GERMAN });
}

describe("the tiles", () => {
	test("from 768 pixels six tiles: all, the mapping, the export mark, the outdated entries", () => {
		expect(tiles().map((tile) => [tile.key, tile.group, tile.label])).toEqual([
			["all", "all", "All"],
			["mapped", "mapping", "Mapped"],
			["unmapped", "mapping", "Unmapped"],
			["mark_set", "mark", "Mark set"],
			["mark_pending", "mark", "Mark pending"],
			["stale", "stale", "Outdated"],
		]);
	});

	test("every tile is a state filter of the contract and a key of its totals", () => {
		const keys = tiles().map((tile) => tile.key);
		expect(keys).toEqual(STATES);
		expect(keys.filter((key) => !contract.keys.totals.includes(key))).toEqual([]);
	});

	test("below 768 pixels five tiles, without the one for all", () => {
		expect(tiles(OVERVIEW, ROUTE, false).map((tile) => tile.key)).toEqual(["mapped", "unmapped", "mark_set", "mark_pending", "stale"]);
	});

	test("with the export mark switched off the tiles of the mark are gone in every width", () => {
		expect(tiles(OVERVIEW_WITHOUT_MARK).map((tile) => tile.key)).toEqual(["all", "mapped", "unmapped", "stale"]);
		expect(tiles(OVERVIEW_WITHOUT_MARK, ROUTE, false).map((tile) => tile.key)).toEqual(["mapped", "unmapped", "stale"]);
	});

	test("each tile shows the server's own total of entries and hours", () => {
		expect(tiles().map((tile) => [tile.count, tile.entries, tile.hours])).toEqual([
			["48", "48 entries", "41,50 h"],
			["45", "45 entries", "39,25 h"],
			["3", "3 entries", "2,25 h"],
			["46", "46 entries", "40,00 h"],
			["2", "2 entries", "1,50 h"],
			["1", "1 entry", "1,75 h"],
		]);
	});

	test("a tile is read as one sentence", () => {
		expect(tiles()[2].title).toBe("Unmapped: 3 entries, 2,25 h");
	});

	test("the first tile of each group but the first is set apart", () => {
		expect(tiles().map((tile) => tile.starts_group)).toEqual([false, true, false, true, false, true]);
		expect(tiles(OVERVIEW, ROUTE, false).map((tile) => tile.starts_group)).toEqual([false, false, true, false, true]);
	});
});

describe("colours and weight", () => {
	test("the rule is quiet, the deviation stands out: always a text with its colour", () => {
		expect(tiles().map((tile) => [tile.key, tile.tone, tile.strong])).toEqual([
			["all", null, false],
			["mapped", "green", false],
			["unmapped", "orange", true],
			["mark_set", "gray", false],
			["mark_pending", "orange", true],
			["stale", "gray", true],
		]);
	});

	test("a deviation that counts nothing is as quiet as the rest, and zeros are muted", () => {
		const empty = tiles(OVERVIEW_EMPTY);
		expect(empty.map((tile) => tile.strong)).toEqual([false, false, false, false, false, false]);
		expect(empty.map((tile) => tile.quiet)).toEqual([true, true, true, true, true, true]);
		expect(empty.map((tile) => tile.count)).toEqual(["0", "0", "0", "0", "0", "0"]);
		expect(tiles().map((tile) => tile.quiet)).toEqual([false, false, false, false, false, false]);
	});
});

describe("the filter", () => {
	test("the tile of the state the list is filtered by is pressed, one at a time", () => {
		expect(tiles().map((tile) => tile.pressed)).toEqual([true, false, false, false, false, false]);
		expect(tiles(OVERVIEW, { ...ROUTE, state: "unmapped" }).map((tile) => tile.pressed)).toEqual([
			false,
			false,
			true,
			false,
			false,
			false,
		]);
		expect(tiles(OVERVIEW, { ...ROUTE, state: "stale" }).filter((tile) => tile.pressed).map((tile) => tile.key)).toEqual(["stale"]);
	});

	test("the totals do not follow the state: the same numbers under every filter", () => {
		const counts = (state) => tiles(OVERVIEW, { ...ROUTE, state }).map((tile) => tile.count);
		expect(counts("unmapped")).toEqual(counts("all"));
	});
});

describe("the rows", () => {
	test("two tiles a row below 768 pixels, three from there once there are more than four, one row from 1200", () => {
		expect(["mobile", "tablet", "desktop"].map((layout) => tile_columns(layout, 6))).toEqual([2, 3, 6]);
		expect(["mobile", "tablet", "desktop"].map((layout) => tile_columns(layout, 4))).toEqual([2, 4, 4]);
	});
});

describe("before the answer", () => {
	test("the tiles stand with their names and without numbers, so nothing jumps", () => {
		const waiting = tiles(null);
		expect(waiting.map((tile) => tile.key)).toEqual(STATES);
		expect(waiting.map((tile) => [tile.count, tile.entries, tile.hours, tile.quiet, tile.strong])).toEqual(
			STATES.map(() => ["", "", "", true, false])
		);
		expect(waiting[1].title).toBe("Mapped");
	});

	test("a total the answer lacks stays empty, never zero", () => {
		const partial = { ...OVERVIEW, totals: { all: OVERVIEW.totals.all } };
		expect(tiles(partial).map((tile) => tile.count)).toEqual(["48", "", "", "", "", ""]);
	});
});

describe("the names of the states", () => {
	test.each(STATES.map((state) => [state]))("%p has a name", (state) => {
		expect(tile_label(state)).not.toBe("");
	});

	test("an unknown state has none", () => {
		expect(tile_label("ready")).toBe("");
	});
});
