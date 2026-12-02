// The texts for the stable refusal codes of create_draft (stempelwerk.billing.draft_plan.DraftRefusal) and of
// exclude and include (ChangeRefusal), and the reason a draft cannot be created that the page sees in the preview
// before it asks. A code the page knows is said in its own words; the server's sentence stands in for a code it does
// not know yet, and each refused Timesheet is named with its code's text.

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
	other_company: () => __("Some entries belong to another company than the one Stempelwerk bills."),
	// The same code as exclude's and include's not_permitted, so one sentence fits a draft and each refused Timesheet.
	not_permitted: () => __("ERPNext does not permit you to change these Timesheets."),
	// The customer has open Timesheets the user may not read; a draft without them would bill the customer short.
	hidden_entries: () => __("Some open entries of this customer are not visible to you. Only someone who may see all of them can create the draft."),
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

// Each refused Timesheet with what is wrong with it: the text of its code, else the code as it came.
export function refused_text(refused) {
	return Object.entries(refused || {})
		.map(([timesheet, code]) => `${timesheet}: ${refusal_text(code) || code}`)
		.join(" ");
}

// The sentence of a failed request: the text of its code, which the page words for the bookkeeper, else the server's
// sentence for a code the page does not know yet, else a general one; then each refused Timesheet.
export function error_text(error) {
	if (!error) return "";
	const sentence = refusal_text(error.refusal) || error.message || __("Something went wrong. Try again.");
	return [sentence, refused_text(error.refused)].filter(Boolean).join(" ");
}

function unmapped_text(count) {
	if (!count) return refusal_text("blocked");
	return count === 1 ? __("1 entry is not mapped yet.") : __("{0} entries are not mapped yet.", [count]);
}

function other_company_text(count) {
	return count === 1
		? __("1 entry belongs to another company than the invoice.")
		: __("{0} entries belong to another company than the invoice.", [count]);
}

function no_rate_text(count) {
	return count === 1 ? __("1 entry has no rate in ERPNext.") : __("{0} entries have no rate in ERPNext.", [count]);
}

function hidden_text(count) {
	return count === 1
		? __("1 entry of this customer is not visible to you. Only someone who may see all of its open entries can create the draft.")
		: __("{0} entries of this customer are not visible to you. Only someone who may see all of its open entries can create the draft.", [count]);
}

// The order in which the server refuses a draft: refusal() in stempelwerk/billing/draft_plan.py checks entries the
// user may not see first, then another company, a blocked customer, a missing rate and nothing billable. The page
// names the reason the server would answer with, so the summary bar never sends the user to clear one that is not it.
export const DRAFT_BLOCK_ORDER = Object.freeze([
	"hidden_entries",
	"other_company",
	"blocked",
	"no_rate",
	"nothing_billable",
]);

// Why the preview cannot become a draft, in DRAFT_BLOCK_ORDER: { code, count, text }, or null when nothing in the
// preview stands in the way. Without a preview the page does not know and lets the server decide. An answer without
// the count of hidden entries has none. Stale entries never block.
export function draft_block(preview) {
	if (!preview) return null;
	const counts = preview.counts || {};
	if (counts.hidden) return { code: "hidden_entries", count: counts.hidden, text: hidden_text(counts.hidden) };
	if (counts.other_company) {
		return { code: "other_company", count: counts.other_company, text: other_company_text(counts.other_company) };
	}
	if (preview.status === "blocked" || counts.unmapped) {
		return { code: "blocked", count: counts.unmapped || 0, text: unmapped_text(counts.unmapped) };
	}
	if (counts.no_rate) return { code: "no_rate", count: counts.no_rate, text: no_rate_text(counts.no_rate) };
	return counts.billed ? null : { code: "nothing_billable", count: 0, text: refusal_text("nothing_billable") };
}
