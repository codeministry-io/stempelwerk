// The sum of the selected entries in the action bar ("4 selected · 3:45", design.md, "Einträge"). The server adds
// the durations up under the page's rounding (selection_total); the page adds nothing itself, so the bar can never
// show another sum than the preview would. While the answer for the current selection is unknown, or the selection is
// above what the server takes, the bar shows the count alone.

// api_contract.MAX_SELECTION: more names the server refuses, so the page does not ask.
export const MAX_SELECTION = 200;

// What identifies an answer: the selected names in any order and the rounding they were summed under. Null when
// there is nothing to ask.
export function selection_key(selection, rule) {
	const names = selection || [];
	if (!names.length || names.length > MAX_SELECTION) return null;
	return `${rule}|${[...names].sort().join("\n")}`;
}

// The text of the action bar: the server's count and billed duration for the current selection, else the count.
export function selection_line(count, total, key) {
	const value = total && total.key === key ? total.value : null;
	if (!value) return __("{0} selected", [count]);
	return __("{0} selected · {1}", [value.entries, value.billed_text]);
}
