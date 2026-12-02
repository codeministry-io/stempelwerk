// The state of the summary bar: the preview's sums and whether "Create draft" can be pressed: ready, waiting for
// the preview, blocked with a visible reason (an error of the customer, unmapped entries, entries without a rate,
// nothing to bill), busy, refused by the server, or done with the links to the draft and its report.

import { currency_text, hours_text } from "./format.js";
import { signed_hours, stale_note } from "./invoice_preview.js";
import { draft_block, error_text } from "./refusals.js";

function figures_of(preview, numbers) {
	const totals = preview.totals || {};
	return {
		hours: hours_text(totals.billed_hours_display, numbers),
		rounding: totals.difference ? signed_hours(totals.difference_hours_display, numbers) : "",
		amount: currency_text(preview.total, numbers),
		stale: stale_note((preview.counts || {}).stale),
	};
}

export function summary_state(state, numbers) {
	const { customer, preview, customer_error, draft } = state || {};
	const result = {
		state: "ready",
		reason: "",
		code: null,
		figures: preview ? figures_of(preview, numbers) : null,
		invoice: null,
		invoice_url: null,
		report: null,
	};
	// A draft belongs to the customer it was made for; another customer's never shows here.
	const own = draft && draft.customer === customer ? draft : null;
	if (own && own.state === "done") {
		return {
			...result,
			state: "done",
			reason: __("Draft {0} created.", [own.invoice]),
			invoice: own.invoice,
			invoice_url: `/app/sales-invoice/${encodeURIComponent(own.invoice)}`,
			report: own.report || null,
		};
	}
	if (own && own.state === "busy") return { ...result, state: "busy" };
	if (customer_error) return { ...result, state: "blocked", code: "error", reason: customer_error };
	if (own && own.state === "error") return { ...result, state: "error", code: own.refusal, reason: error_text(own) };
	if (!preview) return { ...result, state: "waiting", reason: __("Waiting for the preview…") };
	const block = draft_block(preview);
	return block ? { ...result, state: "blocked", code: block.code, reason: block.text } : result;
}

// The entry "Go to the first" beside a block leads to (entry_list.js entry_view), by the code of the block; null
// for a block no entry of the list stands for, such as entries the user may not see, which the list never holds.
export function first_blocking(code, view) {
	if (code === "blocked") return view.first_unmapped;
	if (code === "other_company") return view.first_other_company;
	return null;
}

export function button_label(state) {
	return state === "busy" ? __("Creating the draft…") : __("Create draft");
}

// The success sentence in pieces around the invoice name. The name ("ACC-SINV-2026-00117") holds hyphens, where a
// browser may break a line; the heading keeps it on one line and lets only the words around it wrap.
export function sentence_parts(text, name) {
	const at = name ? text.indexOf(name) : -1;
	if (at < 0) return [{ text, name: false }];
	const parts = [
		{ text: text.slice(0, at), name: false },
		{ text: name, name: true },
		{ text: text.slice(at + name.length), name: false },
	];
	return parts.filter((part) => part.text);
}
