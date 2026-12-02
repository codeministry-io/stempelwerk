// The billing page's settings per user: the rounding rule, the grouping and the widths of the columns, which
// design.md keeps in Frappe's User Settings rather than in the browser, so they follow the person to another
// machine.
//
// frappe.model.user_settings (frappe/public/js/frappe/model/user_settings.js at v16.61.0) keys the settings by a
// name, which for a form or list is its DocType: `get(name)` asks the whitelisted
// frappe.model.utils.user_settings.get and resolves to the parsed object, `save(name, key, value)` merges one key
// into what it holds under frappe.model.user_settings[name] and sends the whole object to
// frappe.model.utils.user_settings.save. The page uses its own name as the key, which no DocType has.

import { GROUPINGS, RULES } from "./route.js";

export const SETTINGS_KEY = "stempelwerk-billing";

const CHOICES = { rule: RULES, grouping: GROUPINGS };
// The columns of the three-column layout whose width a person sets with the splitters (splitter.js), saved under
// the one key "widths". Here only their shape is checked, whole pixels up to a bound no screen reaches; whether a
// width fits the columns' limits and the current screen is splitter.js's decision when the page shows it.
const WIDTH_COLUMNS = ["customers", "preview"];
export const MAX_WIDTH = 10000;

function read_widths(widths) {
	const valid = {};
	if (!widths || typeof widths !== "object") return null;
	for (const name of WIDTH_COLUMNS) {
		const value = widths[name];
		if (Number.isInteger(value) && value > 0 && value <= MAX_WIDTH) valid[name] = value;
	}
	return Object.keys(valid).length ? valid : null;
}

// The valid choices of saved settings; anything else, including keys of other features, is left out.
export function read_saved(saved) {
	const valid = {};
	if (!saved || typeof saved !== "object") return valid;
	for (const [name, choices] of Object.entries(CHOICES)) {
		if (choices.includes(saved[name])) valid[name] = saved[name];
	}
	const widths = read_widths(saved.widths);
	if (widths) valid.widths = widths;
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
		// Saves the widths of both columns at once; resolves to whether they were saved. Like a choice, a width that
		// is not saved costs only its being remembered.
		async save_widths(widths) {
			const valid = read_widths(widths);
			if (!valid || Object.keys(valid).length !== WIDTH_COLUMNS.length) return false;
			try {
				await frappe.model.user_settings.save(SETTINGS_KEY, "widths", valid);
				return true;
			} catch {
				return false;
			}
		},
	};
}
