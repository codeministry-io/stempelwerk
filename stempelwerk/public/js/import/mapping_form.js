// The decisions of the mapping form: which DocType the Link control asks for (the target DocType per kind of
// stempelwerk.mapping.rules.TARGET_DOCTYPES), how the Kimai value is named, the sentence about what the mapping
// applies to, the request of the contract's `map` method, what a refusal says and how the rows of the list change
// from its answer. A part the page cannot name by its Kimai id is not sent: the mapping would land on a guess.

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

// Per kind: its name in the switch of the form, the Kimai value without and with its name, and what a mapping of
// it applies to.
const KINDS = {
	Customer: {
		name: () => __("Customer"),
		label: () => __("Kimai customer"),
		named: (name) => __("Kimai customer “{0}”", [name]),
		applies: () => __("Applies to all entries of this Kimai customer and to future fetches."),
		applies_named: (name) => __("Applies to all entries of the Kimai customer “{0}” and to future fetches.", [name]),
	},
	Project: {
		name: () => __("Project"),
		label: () => __("Kimai project"),
		named: (name) => __("Kimai project “{0}”", [name]),
		applies: () => __("Applies to all entries of this Kimai project and to future fetches."),
		applies_named: (name) => __("Applies to all entries of the Kimai project “{0}” and to future fetches.", [name]),
	},
	Activity: {
		name: () => __("Activity"),
		label: () => __("Kimai activity"),
		named: (name) => __("Kimai activity “{0}”", [name]),
		applies: () => __("Applies to all entries of this Kimai activity and to future fetches."),
		applies_named: (name) => __("Applies to all entries of the Kimai activity “{0}” and to future fetches.", [name]),
	},
	User: {
		name: () => __("Person"),
		label: () => __("Kimai user"),
		named: (name) => __("Kimai user “{0}”", [name]),
		applies: () => __("Applies to all entries of this Kimai user and to future fetches."),
		applies_named: (name) => __("Applies to all entries of the Kimai user “{0}” and to future fetches.", [name]),
	},
};

export function doctype_label(doctype) {
	return DOCTYPE_LABELS[doctype]();
}

export function kind_label(kind) {
	return KINDS[kind].name();
}

// The missing part of a kind of an entry: { company, kind, doctype, kimai_id, kimai_name }, or null when the
// entry does not miss it. The company is the entry's: the mapping belongs to its connection. The Kimai value stands under the part of the entry (`project.kimai` with id and name); a kind whose
// value the server could not read has none and stays without an id, so the form fails closed for it.
export function mapping_part(entry, kind) {
	if (!entry || !TARGET_DOCTYPES[kind] || !(entry.missing || []).includes(kind)) return null;
	const kimai = (entry[kind.toLowerCase()] || {}).kimai || {};
	return { company: entry.company || null, kind, doctype: TARGET_DOCTYPES[kind], kimai_id: kimai.id || null, kimai_name: kimai.name || "" };
}

export function kimai_label(part) {
	const kind = KINDS[part.kind];
	return part.kimai_name ? kind.named(part.kimai_name) : kind.label();
}

// What a mapping applies to: every entry of the Kimai value, those of later fetches included.
export function applies_to(part) {
	const kind = KINDS[part.kind];
	return part.kimai_name ? kind.applies_named(part.kimai_name) : kind.applies();
}

// The arguments of `map` for the part and the chosen document, or why it cannot be sent.
export function mapping_request(part, target) {
	if (!part.kimai_id || !part.company) {
		return {
			ok: false,
			error: __("The server did not say which Kimai record this is, so it cannot be mapped here. Map it in the Kimai Mapping list."),
		};
	}
	const name = (target || "").trim();
	if (!name) return { ok: false, error: __("Choose a value for {0}.", [doctype_label(part.doctype)]) };
	return { ok: true, value: { company: part.company, kind: part.kind, kimai_id: part.kimai_id, target: name } };
}

// What the form says of a failed mapping ({ message, type, refusal } of api.js), and whether trying again is
// pointless. A user who may read the page but not create a Kimai Mapping is refused with `not_permitted`
// (stempelwerk.api); the desk may hand over no sentence for a 403, so the form has its own.
export function form_error(error) {
	if (!error) return { text: "", blocked: false };
	if (error.refusal === "not_permitted" || error.type === "PermissionError") {
		return {
			text: __("You may not create Kimai Mappings, so you cannot map this value here. Ask a person who may."),
			blocked: true,
		};
	}
	return { text: error.message, blocked: false };
}

// The entries of the list after a mapping, from the `affected` rows of its answer (AFFECTED_KEYS): each named
// Timesheet takes its state, its missing kinds and its stale reason. The answer carries no labels, so the part
// that was mapped shows the chosen document by its name until the list is read again.
export function patch_entries(entries, request, affected) {
	const changed = new Map((affected || []).map((row) => [row.timesheet, row]));
	const part = request.kind.toLowerCase();
	return entries.map((entry) => {
		const row = changed.get(entry.timesheet);
		if (!row) return entry;
		const before = entry[part];
		const waited = before && !before.value && before.kimai && before.kimai.id === request.kimai_id;
		return {
			...entry,
			state: row.state,
			missing: row.missing,
			stale: row.stale,
			...(waited ? { [part]: { ...before, value: request.target, label: request.target } } : {}),
		};
	});
}

// What the live region says after a mapping was saved, from the counts of its answer.
export function saved_text(result) {
	const { mapped = 0, unmapped = 0, not_saved = 0 } = result;
	const parts = [__("Mapping saved.")];
	if (!mapped) parts.push(__("No entry changed."));
	else parts.push(mapped === 1 ? __("1 entry is mapped now.") : __("{0} entries are mapped now.", [mapped]));
	if (unmapped) parts.push(unmapped === 1 ? __("1 still misses another mapping.") : __("{0} still miss another mapping.", [unmapped]));
	if (not_saved) parts.push(__("{0} could not be changed.", [not_saved]));
	return parts.join(" ");
}
