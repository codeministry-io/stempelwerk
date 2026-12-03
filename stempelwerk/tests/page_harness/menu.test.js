import { describe, expect, test } from "bun:test";
import { FETCH_LOG_ROUTE } from "../../public/js/import/fetch_status.js";
import { menu_items } from "../../public/js/import/menu.js";
import { SETTINGS_ROUTE } from "../../public/js/import/states.js";

const MAY = { enabled: true, complete: true, ready: true, problems: [], can_open_settings: true };
const MAY_NOT = { ...MAY, can_open_settings: false };

function keys(state) {
	return menu_items(state).map((item) => item.key);
}

describe("the items of the page in the menu of the desk's page head", () => {
	test("the shortcuts, the fetch log and the settings, in this order, for whoever may open all of them", () => {
		expect(menu_items({ can_read_fetch_log: true, setup: MAY })).toEqual([
			{ key: "shortcuts", label: "Keyboard shortcuts", href: null },
			{ key: "fetch_log", label: "Fetch log", href: FETCH_LOG_ROUTE },
			{ key: "settings", label: "Stempelwerk Settings", href: SETTINGS_ROUTE },
		]);
	});

	test("no fetch log for a user who cannot read it", () => {
		expect(keys({ can_read_fetch_log: false, setup: MAY })).toEqual(["shortcuts", "settings"]);
	});

	test("no settings for a user who may not open them, and none before the server has said so", () => {
		expect(keys({ can_read_fetch_log: true, setup: MAY_NOT })).toEqual(["shortcuts", "fetch_log"]);
		expect(keys({ can_read_fetch_log: true, setup: null })).toEqual(["shortcuts", "fetch_log"]);
	});

	test("the shortcuts alone for a user who may open neither", () => {
		expect(keys({ can_read_fetch_log: false, setup: MAY_NOT })).toEqual(["shortcuts"]);
		expect(keys({ setup: null })).toEqual(["shortcuts"]);
	});

	test("every item has a key of its own", () => {
		const all = keys({ can_read_fetch_log: true, setup: MAY });
		expect(new Set(all).size).toBe(all.length);
	});
});
