import { describe, expect, test } from "bun:test";
import { FETCH_LOG_ROUTE } from "../../public/js/import/fetch_status.js";
import { menu_items } from "../../public/js/import/menu.js";
import { SETTINGS_ROUTE } from "../../public/js/import/states.js";
import { COMPANIES, COMPANY, setup_connection, setup_of } from "./fixtures.js";

const MAY = setup_of([setup_connection(COMPANY, [], false), setup_connection(COMPANIES[1])], false);
const MAY_NOT = setup_of([setup_connection(COMPANY, [], false)], false);

function keys(state) {
	return menu_items(state).map((item) => item.key);
}

describe("the items of the page in the menu of the desk's page head", () => {
	test("the shortcuts, the mappings, the fetch log and the settings, in this order, for whoever may open all of them", () => {
		expect(menu_items({ can_read_mappings: true, can_read_fetch_log: true, setup: MAY })).toEqual([
			{ key: "shortcuts", label: "Keyboard shortcuts", href: null },
			{ key: "mappings", label: "Mappings", href: "/desk/kimai-mapping" },
			{ key: "fetch_log", label: "Fetch log", href: FETCH_LOG_ROUTE },
			{ key: "settings", label: "Settings", href: SETTINGS_ROUTE },
		]);
	});

	test("no mappings for a user who cannot read them", () => {
		expect(keys({ can_read_mappings: false, can_read_fetch_log: true, setup: MAY })).toEqual(["shortcuts", "fetch_log", "settings"]);
		expect(keys({ can_read_mappings: true, setup: null })).toEqual(["shortcuts", "mappings"]);
	});

	test("no fetch log for a user who cannot read it", () => {
		expect(keys({ can_read_fetch_log: false, setup: MAY })).toEqual(["shortcuts", "settings"]);
	});

	test("no settings for a user who may not open them, and none before the server has said so", () => {
		expect(keys({ can_read_fetch_log: true, setup: MAY_NOT })).toEqual(["shortcuts", "fetch_log"]);
		expect(keys({ can_read_fetch_log: true, setup: null })).toEqual(["shortcuts", "fetch_log"]);
	});

	test("the settings for whoever may make the first connection", () => {
		expect(keys({ setup: setup_of([], true) })).toEqual(["shortcuts", "settings"]);
	});

	test("the shortcuts alone for a user who may open none of the others", () => {
		expect(keys({ can_read_fetch_log: false, setup: MAY_NOT })).toEqual(["shortcuts"]);
		expect(keys({ setup: null })).toEqual(["shortcuts"]);
	});

	test("every item has a key of its own", () => {
		const all = keys({ can_read_mappings: true, can_read_fetch_log: true, setup: MAY });
		expect(new Set(all).size).toBe(all.length);
	});
});
