// The billing page's settings per user: the rounding rule and the grouping, which design.md keeps in Frappe's
// User Settings rather than in the browser, so they follow the person to another machine.
//
// frappe.model.user_settings (frappe/public/js/frappe/model/user_settings.js at v16.61.0) keys the settings by a
// name, which for a form or list is its DocType: `get(name)` asks the whitelisted
// frappe.model.utils.user_settings.get and resolves to the parsed object, `save(name, key, value)` merges one key
// into what it holds under frappe.model.user_settings[name] and sends the whole object to
// frappe.model.utils.user_settings.save. The page uses its own name as the key, which no DocType has.

import { GROUPINGS, RULES } from "./route.js";

export const SETTINGS_KEY = "stempelwerk-billing";

const CHOICES = { rule: RULES, grouping: GROUPINGS };

// The valid choices of saved settings; anything else, including keys of other features, is left out.
export function read_saved(saved) {
	const valid = {};
	if (!saved || typeof saved !== "object") return valid;
	for (const [name, choices] of Object.entries(CHOICES)) {
		if (choices.includes(saved[name])) valid[name] = saved[name];
	}
	return valid;
}

export function create_settings(frappe) {
	return {
		// The saved choices, or {} when they cannot be read: the page then uses its defaults.
		async load() {
			try {
				const store = frappe.model.user_settings;
				const saved = await store.get(SETTINGS_KEY);
				// save() merges into what the desk holds under the key; without this a save would drop the
				// other setting.
				store[SETTINGS_KEY] = saved;
				return read_saved(saved);
			} catch {
				return {};
			}
		},
		// Saves one choice; resolves to whether it was saved. A failure costs the person only the remembered
		// choice, so it is not shown.
		async save(name, value) {
			if (!(name in CHOICES) || !CHOICES[name].includes(value)) return false;
			try {
				await frappe.model.user_settings.save(SETTINGS_KEY, name, value);
				return true;
			} catch {
				return false;
			}
		},
	};
}
