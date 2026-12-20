import { describe, expect, test } from "bun:test";
import { MAPPING_ROUTE, dashboard_menu_items } from "../../public/js/dashboard/menu.js";
import { FETCH_LOG_ROUTE } from "../../public/js/import/fetch_status.js";
import { SETTINGS_ROUTE } from "../../public/js/import/states.js";
import { SETUP_READY } from "./fixtures.js";

const ALL = { can_read_mapping: true, can_read_fetch_log: true, setup: SETUP_READY };
const keys = (state) => dashboard_menu_items({ ...ALL, ...state }).map((item) => item.key);

describe("the items of the dashboard in the menu of the desk's page head", () => {
	test("the mappings, the fetch log, the settings and the reload for whoever may open all of them", () => {
		expect(dashboard_menu_items(ALL)).toEqual([
			{ key: "mappings", label: "Mappings", href: MAPPING_ROUTE },
			{ key: "fetch_log", label: "Fetch log", href: FETCH_LOG_ROUTE },
			{ key: "settings", label: "Settings", href: SETTINGS_ROUTE },
			{ key: "reload", label: "Reload", href: null },
		]);
	});

	test("each item only with its own right, and the settings not before the server has said so", () => {
		expect(keys({ can_read_mapping: false })).toEqual(["fetch_log", "settings", "reload"]);
		expect(keys({ can_read_fetch_log: false })).toEqual(["mappings", "settings", "reload"]);
		expect(keys({ setup: { ...SETUP_READY, can_open_settings: false } })).toEqual(["mappings", "fetch_log", "reload"]);
		expect(keys({ setup: null })).toEqual(["mappings", "fetch_log", "reload"]);
	});

	test("without any right the reload stays", () => {
		expect(keys({ can_read_mapping: undefined, can_read_fetch_log: undefined, setup: null })).toEqual(["reload"]);
	});
});
