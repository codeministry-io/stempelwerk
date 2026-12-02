// The choices of the options bar: rounding as a segmented control (the stored values of
// stempelwerk.billing.rounding: "none", "6", "15") and grouping as a select (stempelwerk.billing.grouping). The
// store saves the choice in the user's settings and asks the server again; the page never rounds itself.

const RULES = [
	{ value: "none", label: () => __("None") },
	{ value: "6", label: () => __("6 min") },
	{ value: "15", label: () => __("15 min") },
];

const GROUPINGS = [
	{ value: "project", label: () => __("Project") },
	{ value: "activity", label: () => __("Activity") },
	{ value: "project_activity", label: () => __("Project and activity") },
	{ value: "entry", label: () => __("Entry") },
];

export function rule_options(current) {
	return RULES.map((rule) => ({ value: rule.value, label: rule.label(), pressed: rule.value === current }));
}

export function grouping_options(current) {
	return GROUPINGS.map((grouping) => ({ value: grouping.value, label: grouping.label(), selected: grouping.value === current }));
}

// The segment an arrow key, Home or End moves to, wrapping at the ends as a radio group does; null for other keys.
export function segment_target(key, index, count) {
	const target = {
		ArrowRight: (index + 1) % count,
		ArrowDown: (index + 1) % count,
		ArrowLeft: (index + count - 1) % count,
		ArrowUp: (index + count - 1) % count,
		Home: 0,
		End: count - 1,
	}[key];
	return target === undefined ? null : target;
}
