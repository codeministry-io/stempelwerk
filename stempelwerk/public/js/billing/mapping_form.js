// The decisions of the mapping form: which DocType the Link control asks for (the target DocType per kind of
// stempelwerk.mapping.rules.TARGET_DOCTYPES), how the Kimai value is named, the sentence about what the mapping
// applies to, and the request of the contract's `map` method. A part the page cannot name by its Kimai id is not
// sent: the mapping would land on a guess, and the server would refuse it anyway.

import { part_kind } from "./entry_list.js";

export const TARGET_DOCTYPES = Object.freeze({
	Customer: "Customer",
	Project: "Project",
	Activity: "Activity Type",
	User: "Employee",
});

const DOCTYPE_LABELS = {
	Customer: () => __("Customer"),
	Project: () => __("Project"),
	"Activity Type": () => __("Activity Type"),
	Employee: () => __("Employee"),
};

// Per kind: the Kimai value without and with its name, and what a mapping of it applies to.
const KINDS = {
	Customer: {
		label: () => __("Kimai customer"),
		named: (name) => __("Kimai customer “{0}”", [name]),
		applies: () => __("Applies to all entries of this Kimai customer and to future fetches."),
		applies_named: (name) => __("Applies to all entries of the Kimai customer “{0}” and to future fetches.", [name]),
	},
	Project: {
		label: () => __("Kimai project"),
		named: (name) => __("Kimai project “{0}”", [name]),
		applies: () => __("Applies to all entries of this Kimai project and to future fetches."),
		applies_named: (name) => __("Applies to all entries of the Kimai project “{0}” and to future fetches.", [name]),
	},
	Activity: {
		label: () => __("Kimai activity"),
		named: (name) => __("Kimai activity “{0}”", [name]),
		applies: () => __("Applies to all entries of this Kimai activity and to future fetches."),
		applies_named: (name) => __("Applies to all entries of the Kimai activity “{0}” and to future fetches.", [name]),
	},
	User: {
		label: () => __("Kimai user"),
		named: (name) => __("Kimai user “{0}”", [name]),
		applies: () => __("Applies to all entries of this Kimai user and to future fetches."),
		applies_named: (name) => __("Applies to all entries of the Kimai user “{0}” and to future fetches.", [name]),
	},
};

export function doctype_label(doctype) {
	return DOCTYPE_LABELS[doctype]();
}

// The missing part of a kind of an entry row: { kind, doctype, kimai_id, kimai_name, entries }, or null when the
// row does not miss it. The answer names the missing kinds under `missing` and the Kimai value of each under
// `missing_parts` ({ kind, kimai_id, kimai_name }); `missing_values` (the answer's top level) counts the entries that
// miss each value. A kind whose value the server could not read has no entry in missing_parts and stays without an
// id, so the form fails closed for it.
export function mapping_part(row, kind, missing_values = []) {
	const part = ((row && row.missing) || []).find((each) => part_kind(each) === kind);
	if (!part || !TARGET_DOCTYPES[kind]) return null;
	const named = ((row && row.missing_parts) || []).find((each) => each && each.kind === kind);
	const details = named || (typeof part === "string" ? {} : part);
	const kimai_id = details.kimai_id || null;
	const value = kimai_id ? (missing_values || []).find((each) => each.kind === kind && each.kimai_id === kimai_id) : null;
	return {
		kind,
		doctype: TARGET_DOCTYPES[kind],
		kimai_id,
		kimai_name: details.kimai_name || "",
		entries: (value && value.entries) || 0,
	};
}

export function kimai_label(part) {
	const kind = KINDS[part.kind];
	return part.kimai_name ? kind.named(part.kimai_name) : kind.label();
}

// What a mapping applies to: with the server's count, "Kimai project “Website”, 6 entries and future fetches"
// (design.md, "Einträge"); without it, every entry of the value.
export function applies_to(part) {
	const kind = KINDS[part.kind];
	if (part.kimai_name && part.entries) {
		const entries = part.entries === 1 ? __("1 entry") : __("{0} entries", [part.entries]);
		return __("Applies to {0}, {1} and future fetches.", [kind.named(part.kimai_name), entries]);
	}
	return part.kimai_name ? kind.applies_named(part.kimai_name) : kind.applies();
}

// The arguments of `map` for the part and the chosen document, or why it cannot be sent.
export function mapping_request(part, target) {
	if (!part.kimai_id) {
		return {
			ok: false,
			error: __("The server did not say which Kimai record this is, so it cannot be mapped here. Map it in the Kimai Mapping list."),
		};
	}
	const name = (target || "").trim();
	if (!name) return { ok: false, error: __("Choose a value for {0}.", [doctype_label(part.doctype)]) };
	return { ok: true, value: { kind: part.kind, kimai_id: part.kimai_id, target: name } };
}
