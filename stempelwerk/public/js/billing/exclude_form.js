// The decisions of the exclude form: the quick choices of design.md ("Ausschlussgründe"), the reason text they
// make and when it may be confirmed. The server keeps the reason in a Data field of the Timesheet and refuses a
// blank or longer one (stempelwerk/api_contract.py, MAX_REASON); the form says so before it sends.

export const MAX_REASON = 140;

const REASONS = [
	{ value: "goodwill", label: () => __("Goodwill") },
	{ value: "internal", label: () => __("Internal") },
	{ value: "later", label: () => __("Later period") },
	{ value: "other", label: () => __("Other") },
];

export function reasons() {
	return REASONS.map((reason) => ({ value: reason.value, label: reason.label() }));
}

// The reason sent for a choice and its note, or why it cannot be confirmed yet: a quick choice is its label with
// the note after it, "other" is the note alone and needs one.
export function exclusion(choice, note = "") {
	const reason = REASONS.find((each) => each.value === choice);
	if (!reason) return { ok: false, error: __("Choose a reason.") };
	const text = (note || "").trim();
	if (choice === "other" && !text) return { ok: false, error: __("Describe the reason.") };
	const value = choice === "other" ? text : text ? `${reason.label()}: ${text}` : reason.label();
	if (value.length > MAX_REASON) return { ok: false, error: __("The reason can be at most {0} characters long.", [MAX_REASON]) };
	return { ok: true, reason: value };
}

export function exclude_title(count) {
	return count === 1 ? __("Exclude 1 entry") : __("Exclude {0} entries", [count]);
}
