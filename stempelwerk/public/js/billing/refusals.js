// The texts for the stable refusal codes of create_draft (stempelwerk.billing.draft_plan.DraftRefusal) and of
// exclude and include (ChangeRefusal), and the reason a draft cannot be created that the page sees in the preview
// before it asks. The server's own sentence names the customer or the Timesheets and is shown first; a code's text
// stands in when an error carries a code without a sentence.

const DRAFT = {
	blocked: () => __("Entries of this customer are not mapped yet. Map them before creating a draft."),
	nothing_billable: () => __("Nothing in this period can be billed."),
	no_rate: () => __("Some entries have no rate in ERPNext."),
	settings_incomplete: () => __("The Stempelwerk Settings are incomplete."),
	already_billed: () => __("Some entries are on an invoice already."),
	timesheet_not_submittable: () => __("A Timesheet of these entries cannot be submitted."),
	no_fiscal_year: () => __("There is no fiscal year for the date of the invoice."),
	no_price_list: () => __("No selling price list is set."),
	price_list_currency: () => __("The currency of the price list differs from that of the customer."),
	invoice_refused: () => __("ERPNext refused the invoice."),
	draft_differs: () => __("ERPNext stored the invoice otherwise than the preview showed it, so it was not kept."),
};

const CHANGE = {
	no_reason: () => __("Give a reason for the exclusion."),
	reason_too_long: () => __("The reason is too long."),
	not_found: () => __("An entry no longer exists."),
	not_from_kimai: () => __("An entry was not fetched from Kimai."),
	cancelled: () => __("An entry has been cancelled."),
	on_invoice: () => __("An entry is on an invoice already."),
	unknown_state: () => __("An entry has a state the page does not know."),
	unreadable: () => __("An entry cannot be read."),
	targets_fixed: () => __("The mapping of an entry can no longer change."),
	not_saved: () => __("An entry could not be saved."),
};

export const DRAFT_REFUSALS = Object.freeze(Object.keys(DRAFT));
export const CHANGE_REFUSALS = Object.freeze(Object.keys(CHANGE));

export function refusal_text(code) {
	const text = DRAFT[code] || CHANGE[code];
	return text ? text() : "";
}

// The sentence of a failed request: the server's, else the text of its code, else a general one.
export function error_text(error) {
	if (!error) return "";
	return error.message || refusal_text(error.refusal) || __("Something went wrong. Try again.");
}

function unmapped_text(count) {
	if (!count) return refusal_text("blocked");
	return count === 1 ? __("1 entry is not mapped yet.") : __("{0} entries are not mapped yet.", [count]);
}

function no_rate_text(count) {
	return count === 1 ? __("1 entry has no rate in ERPNext.") : __("{0} entries have no rate in ERPNext.", [count]);
}

// Why the preview cannot become a draft, in the order the server refuses: { code, count, text }, or null when
// nothing in the preview stands in the way. Without a preview the page does not know and lets the server decide.
export function draft_block(preview) {
	if (!preview) return null;
	const counts = preview.counts || {};
	if (preview.status === "blocked" || counts.unmapped) {
		return { code: "blocked", count: counts.unmapped || 0, text: unmapped_text(counts.unmapped) };
	}
	if (counts.no_rate) return { code: "no_rate", count: counts.no_rate, text: no_rate_text(counts.no_rate) };
	return counts.billed ? null : { code: "nothing_billable", count: 0, text: refusal_text("nothing_billable") };
}
