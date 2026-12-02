// What the dialog of the billing run shows and allows in each state, from the store's batch_* fields and the
// server's answers (stempelwerk.api_contract: batch_status, batch_runs, BATCH_EVENT). BatchDialog.vue only binds
// these to its markup. The page shows what the server computed and adds nothing up: counts, totals and whether undo
// or retry is allowed all come from the answers; the page only words them.

import { currency_text, hours_text } from "./format.js";
import { status_badge } from "./customer_list.js";
import { grouping_options, rule_options } from "./options_bar.js";
import { period_of_answer } from "./route.js";

// The desk's form of an invoice and the desk's list of billing runs, where the links of the dialog lead.
export const INVOICE_ROUTE = "/app/sales-invoice/";
export const RUNS_ROUTE = "/app/billing-run";

// The states of run_rules.RunState a run never leaves by itself; the others are still working.
const SETTLED = new Set(["Finished", "Finished with errors", "Undone"]);
const STEPS = { Finished: "finished", "Finished with errors": "finished_with_errors", Undone: "undone" };

const STATES = {
	Queued: { indicator: "blue", label: () => __("Queued") },
	Running: { indicator: "blue", label: () => __("Running") },
	Finished: { indicator: "green", label: () => __("Finished") },
	"Finished with errors": { indicator: "red", label: () => __("Finished with errors") },
	Undone: { indicator: "gray", label: () => __("Undone") },
};

// The outcomes of run_rules.Outcome. A blocked skip is orange like a blocked customer, the other skips grey.
const OUTCOMES = {
	"Draft created": { kind: "draft", indicator: "green", label: () => __("Draft created") },
	"Skipped: blocked": { kind: "skipped", indicator: "orange", label: () => __("Skipped: blocked") },
	"Skipped: nothing open": { kind: "skipped", indicator: "gray", label: () => __("Skipped: nothing open") },
	"Skipped: missing rate": { kind: "skipped", indicator: "gray", label: () => __("Skipped: missing rate") },
	Failed: { kind: "failed", indicator: "red", label: () => __("Failed") },
};

// The page's sentence for each reason code a row of a run carries (stempelwerk.billing.batch, _reason). The
// server stores its own text with the row, in the language of whoever started the run; the page says it in the
// reader's, and falls back to the stored text for a code it does not know yet.
const REASONS = {
	blocked: () => __("Some entries of this customer are not mapped yet."),
	nothing_open: () => __("Nothing billable is open for this customer in the period."),
	no_rate: () => __("An entry of this customer has no rate."),
	settings_incomplete: () => __("The Stempelwerk Settings lack what an invoice needs."),
	already_billed: () => __("Some entries are already on another invoice."),
	timesheet_not_submittable: () => __("A Timesheet of this customer cannot be submitted."),
	no_fiscal_year: () => __("There is no fiscal year for today."),
	no_price_list: () => __("No selling price list is set up."),
	price_list_currency: () => __("The selling price list is in another currency than the company."),
	invoice_refused: () => __("ERPNext did not accept the invoice draft."),
	draft_differs: () => __("ERPNext would store the draft otherwise than the preview shows it."),
	report_differs: () => __("The activity report read back from the draft does not match the preview."),
	other_company: () => __("Some entries belong to another company than the invoice."),
	no_report: () => __("The activity report could not be made, so the draft was not kept."),
	not_permitted: () => __("The person who started the run may not change a Timesheet of this customer."),
	hidden_entries: () => __("The person who started the run may not see every open entry of this customer, so it was skipped."),
};

// The run holds drafts or failed customers the reader may not see. The server names no invoice then, so the
// sentence says who can act instead of what locks the run.
const UNDO_REASONS = {
	not_finished: () => __("The run has not finished yet."),
	already_undone: () => __("The run has been undone already."),
	not_all_visible: () => __("This run includes customers you may not see, so only someone who sees all of them can undo it."),
};

const RETRY_REASONS = {
	not_finished_with_errors: () => __("Only a run that finished with errors can be retried."),
	nothing_failed: () => __("No customer of this run failed."),
	not_all_visible: () => __("This run includes customers you may not see, so only someone who sees all of them can retry it."),
};

function nobody_ready() {
	return __("No customer is ready to bill in this period.");
}

function wait() {
	return __("Please wait until the current step has finished.");
}

function run_state(status) {
	return status && status.run ? status.run.state : undefined;
}

export function is_settled(state) {
	return SETTLED.has(state);
}

export function invoice_href(invoice) {
	return INVOICE_ROUTE + encodeURIComponent(invoice);
}

export function run_href(name) {
	return `${RUNS_ROUTE}/${encodeURIComponent(name)}`;
}

export function state_label(state) {
	return STATES[state] ? STATES[state].label() : state;
}

export function outcome_label(outcome) {
	if (!outcome) return "";
	return OUTCOMES[outcome] ? OUTCOMES[outcome].label() : outcome;
}

export function reason_text(code, stored) {
	if (REASONS[code]) return REASONS[code]();
	return stored || __("No reason was recorded.");
}

// The step of the dialog: closed; the confirmation, its start and a start that failed; the list of runs; or a
// run by the state the server answered. Before the first answer, and for a state the page does not know, a run
// counts as running, so nothing is offered that the server has not allowed.
export function batch_step(state) {
	const own = state || {};
	if (!own.batch_open) return "closed";
	if (own.batch_view === "runs") return "runs";
	if (own.batch_view !== "run") {
		if (own.batch_busy === "starting") return "starting";
		return own.batch_error ? "start_failed" : "confirm";
	}
	return STEPS[run_state(own.batch_status)] || "running";
}

function ready_count(overview) {
	const customers = overview && overview.totals && overview.totals.customers;
	return customers && Number.isInteger(customers.ready) ? customers.ready : null;
}

function rows_of(overview, status) {
	return ((overview && overview.customers) || []).filter((row) => row.status === status);
}

// The primary button in the page head: how many are ready, or the progress of a run still going, which reopens
// the dialog. Nothing ready disables it, with the reason beside it; while no overview is known (loading, or it
// failed) it is disabled without a count or a reason, since nothing is known to be ready or not.
export function batch_button(state) {
	const own = state || {};
	if (own.batch_run && !is_settled(run_state(own.batch_status))) {
		const progress = own.batch_progress;
		const label =
			progress && progress.total ? __("Billing run: {0} of {1}", [progress.done, progress.total]) : __("Billing run running…");
		return { label, disabled: false, why: "", busy: true };
	}
	if (!own.overview) return { label: __("Drafts for all ready"), disabled: true, why: "", busy: false };
	const ready = ready_count(own.overview) || 0;
	return { label: __("Drafts for all ready ({0})", [ready]), disabled: !ready, why: ready ? "" : nobody_ready(), busy: false };
}

// The customers the run is expected to handle, so the progress can show them waiting before the server reports them.
export function planned_customers(overview) {
	return rows_of(overview, "ready").map((row) => row.customer);
}

function option_label(options) {
	const chosen = options.find((option) => option.pressed || option.selected);
	return chosen ? chosen.label : "";
}

// The facts of the confirmation: who gets a draft and for how much, who is skipped and why, the period, rounding
// and grouping in force, and that only drafts are made. The counts are the server's totals of the overview.
export function confirm_facts(overview, route, period_label, numbers) {
	const ready = rows_of(overview, "ready").map((row) => ({ customer: row.customer, amount: currency_text(row.amount, numbers) }));
	const blocked = rows_of(overview, "blocked").map((row) => {
		const badge = status_badge(row);
		return { customer: row.customer, reason: badge.reasons.length ? badge.reasons.join(" · ") : badge.label };
	});
	const totals = (overview && overview.totals && overview.totals.customers) || {};
	const server = ready_count(overview);
	const count = server === null ? ready.length : server;
	const blocked_count = Number.isInteger(totals.blocked) ? totals.blocked : blocked.length;
	const nothing_open = totals.nothing_open || 0;
	const own = route || {};
	return {
		ready,
		blocked,
		count,
		summary:
			count === 1
				? __("An invoice draft will be created for the 1 ready customer.")
				: __("An invoice draft will be created for each of the {0} ready customers.", [count]),
		skipped: !blocked_count
			? ""
			: blocked_count === 1
				? __("1 blocked customer will be skipped.")
				: __("{0} blocked customers will be skipped.", [blocked_count]),
		nothing_open: !nothing_open
			? ""
			: nothing_open === 1
				? __("1 customer with nothing open will be skipped.")
				: __("{0} customers with nothing open will be skipped.", [nothing_open]),
		settings: [
			{ label: __("Period"), value: period_label || "" },
			{ label: __("Rounding"), value: option_label(rule_options(own.rule)) },
			{ label: __("Grouping"), value: option_label(grouping_options(own.grouping)) },
		],
		drafts_only: __("Only drafts are created. Nothing is submitted: you check and submit each invoice yourself."),
		can_start: count > 0,
		why: count > 0 ? "" : nobody_ready(),
	};
}

// The customer an event just handled, with its outcome when the event named one. A reader who did not start the run
// gets events without either; the line stays empty then rather than naming nobody.
function last_handled(event) {
	if (!event || !event.customer) return "";
	if (!event.outcome) return __("Last: {0}", [event.customer]);
	return __("Last: {0} – {1}", [event.customer, outcome_label(event.outcome)]);
}

// The progress: done of total from the last event of the run, the customer it just handled; without an event the
// rows the server has, with the total unknown; a settled run is complete with the server's totals.
export function batch_progress(state) {
	const status = state.batch_status;
	const event = state.batch_progress;
	const rows = (status && status.customers) || [];
	let done = event ? event.done : rows.length;
	let total = event && event.total ? event.total : null;
	if (is_settled(run_state(status))) {
		total = rows.length;
		done = rows.length;
	}
	if (total !== null) done = Math.min(done, total);
	return {
		done,
		total,
		percent: total ? Math.round((done * 100) / total) : null,
		text: total ? __("{0} of {1} customers", [done, total]) : __("{0} customers handled", [done]),
		current: last_handled(event),
	};
}

// The rows of the result list. An outcome the page does not know is shown as a failure under its own name, so it
// never looks fine by accident. While the run goes, the planned customers it has not reported yet are waiting.
export function result_rows(status, numbers, planned = []) {
	const rows = ((status && status.customers) || []).map((row) => {
		const known = OUTCOMES[row.outcome] || { kind: "failed", indicator: "red" };
		return {
			customer: row.customer,
			kind: known.kind,
			label: outcome_label(row.outcome),
			indicator: known.indicator,
			reason: known.kind === "draft" ? "" : reason_text(row.reason_code, row.reason_text),
			invoice: row.invoice || null,
			href: row.invoice ? invoice_href(row.invoice) : null,
			amount: currency_text(row.amount, numbers),
			hours: hours_text(row.hours, numbers),
		};
	});
	if (is_settled(run_state(status))) return rows;
	const seen = new Set(rows.map((row) => row.customer));
	for (const customer of planned) {
		if (seen.has(customer)) continue;
		rows.push({ customer, kind: "waiting", label: __("Waiting"), indicator: "blue", reason: "", invoice: null, href: null, amount: "", hours: "" });
	}
	return rows;
}

// Why an undo is refused, from a code of api_contract.UNDO_REASONS and the invoice that locks the run.
export function undo_reason(reason, invoice) {
	if (reason === "submitted") {
		return invoice
			? __("Invoice {0} of this run has been submitted, so the run can no longer be undone.", [invoice])
			: __("An invoice of this run has been submitted, so the run can no longer be undone.");
	}
	return UNDO_REASONS[reason] ? UNDO_REASONS[reason]() : __("The server does not allow undoing this run.");
}

// Undo, enabled only when the server allows it and the run made drafts; disabled with its sentence otherwise, so
// the reason is there before anyone clicks. `count` is the number of drafts the undo deletes.
export function undo_action(status, busy) {
	if (!status || !status.undo) return { enabled: false, why: __("The state of the run is not known yet."), count: 0 };
	const count = (status.totals && status.totals.drafts) || 0;
	if (busy) return { enabled: false, why: wait(), count };
	if (!status.undo.allowed) return { enabled: false, why: undo_reason(status.undo.reason, status.undo.invoice), count };
	if (!count) return { enabled: false, why: __("The run created no drafts, so there is nothing to undo."), count };
	return { enabled: true, why: "", count };
}

export function undo_question(count) {
	return count === 1
		? __("Undo the billing run? This deletes its 1 invoice draft.")
		: __("Undo the billing run? This deletes its {0} invoice drafts.", [count]);
}

// Retry, offered once customers failed and enabled when the server allows it.
export function retry_action(status, busy) {
	const failed = status && status.totals && status.totals.failed;
	if (!failed || !status.retry) return { visible: false, enabled: false, why: "" };
	if (busy) return { visible: true, enabled: false, why: wait() };
	if (status.retry.allowed) return { visible: true, enabled: true, why: "" };
	const reason = RETRY_REASONS[status.retry.reason];
	return { visible: true, enabled: false, why: reason ? reason() : __("The server does not allow retrying this run.") };
}

// What an event of BATCH_EVENT does: nothing for another run; for the run shown, the progress it carries and a
// read of batch_status, which is the truth, since events may come late or out of order. An event older than the
// progress shown keeps the newer one and asks nothing, except the last one, which always reads the run again. An
// event without a customer and outcome (sent to those who did not start the run) counts and reloads all the same.
export function batch_event(state, payload) {
	if (!payload || !state.batch_run || payload.run !== state.batch_run) return null;
	const before = state.batch_progress;
	const finished = Boolean(payload.finished);
	if (before && payload.done < before.done && !finished) return { progress: before, reload: false };
	return {
		progress: {
			done: payload.done,
			total: payload.total,
			customer: payload.customer || (before && before.customer) || null,
			outcome: payload.outcome || (before && before.outcome) || null,
			finished,
		},
		reload: true,
	};
}

// Whether the page reloads its overview: once, when a run it watches reaches a settled state it was not in.
export function needs_reload(before, after, watching) {
	return Boolean(watching) && is_settled(after) && before !== after;
}

// The run a page opened mid-run takes up: the newest of batch_runs, when it is still working.
export function pick_up(runs) {
	const newest = (runs || [])[0];
	return newest && !is_settled(newest.state) ? newest : null;
}

export function finish_announcement(status) {
	if (run_state(status) === "Undone") return __("The billing run has been undone.");
	const totals = status.totals || {};
	return __("Billing run finished: {0} drafts created, {1} skipped, {2} failed.", [
		totals.drafts || 0,
		totals.skipped || 0,
		totals.failed || 0,
	]);
}

// The rows of the list of last runs. `label` words a period ({ month } or { first, last }), `relative` a time.
export function run_rows(runs, label, relative) {
	return (runs || []).map((run) => {
		const period = period_of_answer(run.period);
		const known = STATES[run.state] || { indicator: "gray" };
		return {
			name: run.name,
			state: state_label(run.state),
			indicator: known.indicator,
			period: period ? label(period) : "",
			started: run.started_on ? relative(run.started_on) : "",
			counts: __("{0} drafts · {1} skipped · {2} failed", [run.drafts || 0, run.skipped || 0, run.failed || 0]),
			href: run_href(run.name),
		};
	});
}
