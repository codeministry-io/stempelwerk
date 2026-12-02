// The rows and the footer of the invoice preview from the server's preview answer (preview_as_json): one row per
// invoice line with its position, quantity in hours, rate and amount, then the net total, the rounding
// difference, the note that the activity report is attached and the line on stale entries. Every number is the
// server's, only written in the site's format by format.js.

import { day_text } from "./entry_list.js";
import { currency_text, decimal_text, hours_text } from "./format.js";

export function line_label(line) {
	return line.description || [line.project, line.activity].filter(Boolean).join(" · ") || line.item || "";
}

// Hours with their sign, "+1,25 h" or "-0,50 h"; no sign for nothing.
export function signed_hours(text, numbers) {
	const value = hours_text(text, numbers);
	if (!value || text.startsWith("-") || !/[1-9]/.test(decimal_text(text, 2, numbers))) return value;
	return `+${value}`;
}

export function rounding_text(totals, numbers) {
	if (!totals) return "";
	const recorded = hours_text(totals.recorded_hours_display, numbers);
	if (!totals.difference) return __("No rounding difference from the {0} recorded", [recorded]);
	return __("Rounding {0} compared with {1} recorded", [signed_hours(totals.difference_hours_display, numbers), recorded]);
}

export function report_text(count) {
	if (!count) return "";
	return count === 1
		? __("The activity report (PDF, 1 entry) is attached.")
		: __("The activity report (PDF, {0} entries) is attached.", [count]);
}

// Why the total is lower than the list: the stale entries are listed but never billed (preview counts.stale).
export function stale_note(count) {
	if (!count) return "";
	return count === 1
		? __("1 entry is not billed because it no longer matches Kimai.")
		: __("{0} entries are not billed because they no longer match Kimai.", [count]);
}

export function preview_view(preview, numbers) {
	if (!preview) return { rows: [], total: "", rounding: "", report: "", stale: "", empty: true };
	const lines = preview.lines || [];
	return {
		rows: lines.map((line, index) => ({
			key: index,
			label: line_label(line),
			date: line.date ? day_text(line.date) : "",
			quantity: hours_text(line.quantity_display, numbers),
			rate: currency_text(line.rate, numbers),
			amount: currency_text(line.amount, numbers),
		})),
		total: currency_text(preview.total, numbers),
		rounding: rounding_text(preview.totals, numbers),
		report: report_text((preview.counts || {}).billed),
		stale: stale_note((preview.counts || {}).stale),
		empty: !lines.length,
	};
}
