// The items of the dashboard in the menu of the desk's page head, the one place that names them: the mappings, the
// log of the fetches, the settings and reading everything again. An item a user cannot open is not offered: the two
// lists only with the right to read their DocType, as the desk knows it (store.js), the list of the connections only
// when the setup status of the server says so, and so not before it has answered. Dashboard.vue adds each item once.

import { FETCH_LOG_ROUTE } from "../import/fetch_status.js";
import { may_open_settings } from "../import/menu.js";
import { SETTINGS_ROUTE } from "../import/states.js";

// The list of the DocType Kimai Mapping in the desk.
export const MAPPING_ROUTE = "/desk/kimai-mapping";

// An item is { key, label, href }: `href` is the path in the desk it leads to, null for the reload.
export function dashboard_menu_items({ can_read_mapping, can_read_fetch_log, setup }) {
	const items = [];
	if (can_read_mapping === true) items.push({ key: "mappings", label: __("Mappings"), href: MAPPING_ROUTE });
	if (can_read_fetch_log === true) items.push({ key: "fetch_log", label: __("Fetch log"), href: FETCH_LOG_ROUTE });
	if (may_open_settings(setup)) items.push({ key: "settings", label: __("Settings"), href: SETTINGS_ROUTE });
	items.push({ key: "reload", label: __("Reload"), href: null });
	return items;
}
