// The items of the page in the menu of the desk's page head, the one place that names them: the shortcuts, the
// mappings, the log of the fetches and the settings. An item a user cannot open is not offered: the mappings and the
// fetch log only with the right to read the DocTypes Kimai Mapping and Kimai Fetch Log, as the desk knows it (the
// store's `can_read_mappings` and `can_read_fetch_log`), the settings, which are the list of the connections, only when
// the setup status of the server says so (may_open_settings), and so not before it has answered. Import.vue adds each item once, as it comes into this
// list.

import { FETCH_LOG_ROUTE } from "./fetch_status.js";
import { SETTINGS_ROUTE } from "./states.js";

// The list of the mappings in the desk, the path its router makes for the DocType Kimai Mapping.
export const MAPPING_ROUTE = "/desk/kimai-mapping";

// Whether the user may open the list of the connections: to open one of them, or to make the first.
export function may_open_settings(setup) {
	return Boolean(setup) && (setup.can_create === true || setup.connections.some((connection) => connection.can_open_settings === true));
}

// An item is { key, label, href }: `href` is the path in the desk it leads to, null for the shortcuts, which the
// page shows itself.
export function menu_items({ can_read_mappings, can_read_fetch_log, setup }) {
	const items = [{ key: "shortcuts", label: __("Keyboard shortcuts"), href: null }];
	if (can_read_mappings === true) items.push({ key: "mappings", label: __("Mappings"), href: MAPPING_ROUTE });
	if (can_read_fetch_log === true) items.push({ key: "fetch_log", label: __("Fetch log"), href: FETCH_LOG_ROUTE });
	if (may_open_settings(setup)) items.push({ key: "settings", label: __("Settings"), href: SETTINGS_ROUTE });
	return items;
}
