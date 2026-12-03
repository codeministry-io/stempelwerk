// The items of the page in the menu of the desk's page head, the one place that names them: the shortcuts, the log
// of the fetches and the settings. An item a user cannot open is not offered: the fetch log only with the right to
// read the DocType Kimai Fetch Log, as the desk knows it (the store's `can_read_fetch_log`), the settings only when
// the setup status of the server says so (`can_open_settings`), and so not before it has answered. Import.vue adds
// each item once, as it comes into this list.

import { FETCH_LOG_ROUTE } from "./fetch_status.js";
import { SETTINGS_ROUTE } from "./states.js";

// An item is { key, label, href }: `href` is the path in the desk it leads to, null for the shortcuts, which the
// page shows itself.
export function menu_items({ can_read_fetch_log, setup }) {
	const items = [{ key: "shortcuts", label: __("Keyboard shortcuts"), href: null }];
	if (can_read_fetch_log === true) items.push({ key: "fetch_log", label: __("Fetch log"), href: FETCH_LOG_ROUTE });
	if (setup && setup.can_open_settings === true) {
		items.push({ key: "settings", label: __("Stempelwerk Settings"), href: SETTINGS_ROUTE });
	}
	return items;
}
