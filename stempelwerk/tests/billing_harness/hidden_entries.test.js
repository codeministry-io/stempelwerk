import { describe, expect, test } from "bun:test";
import { reactive } from "vue";
import { batch_event, batch_progress, reason_text, retry_action, undo_action } from "../../public/js/billing/batch_dialog.js";
import { customer_view, status_badge } from "../../public/js/billing/customer_list.js";
import { entry_view } from "../../public/js/billing/entry_list.js";
import { DEFAULT_NUMBERS } from "../../public/js/billing/format.js";
import { draft_block, refusal_text } from "../../public/js/billing/refusals.js";
import { create_store, page_status } from "../../public/js/billing/store.js";
import { first_blocking, summary_state } from "../../public/js/billing/summary_bar.js";

// Timesheets the calling user may not read are counted by the server, never shown: counts.hidden per customer and in
// the entries and preview answers, totals.hidden and unassigned_counts.hidden in the overview. Older answers carry
// none of these keys, so an absent count is zero.
describe("entries the user may not see", () => {
	const blocked = (counts) => ({ customer: "Beispiel AG", status: "blocked", counts, blocks: {} });

	test("a blocked customer names them in a bookkeeper's words, singular and plural", () => {
		expect(status_badge(blocked({ hidden: 1 })).reasons).toEqual([
			"1 entry you may not see; only someone who may see all of them can bill this customer",
		]);
		expect(status_badge(blocked({ hidden: 3, unmapped: 2 })).reasons).toEqual([
			"2 unmapped",
			"3 entries you may not see; only someone who may see all of them can bill this customer",
		]);
	});

	test("an absent or zero count adds no reason", () => {
		expect(status_badge(blocked({ unmapped: 2 })).reasons).toEqual(["2 unmapped"]);
		expect(status_badge(blocked({ unmapped: 2, hidden: 0 })).reasons).toEqual(["2 unmapped"]);
	});

	test("the pinned entry without a customer names them when the overview counts some", () => {
		const overview = (counts) => ({ customers: [], unassigned: { entries: 4 }, unassigned_counts: counts });
		expect(customer_view(overview({ unmapped: 3, hidden: 1 })).pinned.reasons).toBe(
			"3 without a customer mapping · 1 entry you may not see"
		);
		expect(customer_view(overview({ unmapped: 3, hidden: 2 })).pinned.reasons).toBe(
			"3 without a customer mapping · 2 entries you may not see"
		);
		expect(customer_view(overview({ unmapped: 3 })).pinned.reasons).toBe("3 without a customer mapping");
		expect(customer_view(overview({ unmapped: 3, hidden: 0 })).pinned.reasons).toBe("3 without a customer mapping");
		// Only entries the user may not see still keep the pinned entry; with neither there is none.
		const only_hidden = { customers: [], unassigned: { entries: 0 }, unassigned_counts: { hidden: 2 } };
		expect(customer_view(only_hidden).pinned).toMatchObject({ entries: 0, reasons: "2 entries you may not see" });
		expect(customer_view({ customers: [], unassigned: { entries: 0 } }).pinned).toBe(null);
	});

	test("the entry list says how many further entries are not visible, above the rows", () => {
		const one = entry_view({ entries: [], left_out: [], counts: { hidden: 1 } });
		expect(one.hidden).toBe(1);
		expect(one.hidden_text).toBe(
			"1 further entry of this customer is not visible to you; the customer is billed by someone who may see all of them."
		);
		const many = entry_view({ entries: [], left_out: [], counts: { hidden: 4 } });
		expect(many.hidden_text).toBe(
			"4 further entries of this customer are not visible to you; the customer is billed by someone who may see all of them."
		);
	});

	test("an answer without the count, or without counts at all, has nothing hidden", () => {
		for (const answer of [{ entries: [], left_out: [] }, { entries: [], left_out: [], counts: {} }, null]) {
			const view = entry_view(answer);
			expect(view.hidden).toBe(0);
			expect(view.hidden_text).toBe("");
		}
	});

	test("the summary bar blocks the draft with its reason and offers no entry to go to", () => {
		const preview = { status: "blocked", counts: { billed: 2, hidden: 2 } };
		expect(draft_block(preview)).toEqual({
			code: "hidden_entries",
			count: 2,
			text: "2 entries of this customer are not visible to you. Only someone who may see all of its open entries can create the draft.",
		});
		expect(draft_block({ status: "blocked", counts: { billed: 2, hidden: 1 } }).text).toBe(
			"1 entry of this customer is not visible to you. Only someone who may see all of its open entries can create the draft."
		);
		const summary = summary_state({ customer: "Beispiel AG", preview }, DEFAULT_NUMBERS);
		expect(summary).toMatchObject({ state: "blocked", code: "hidden_entries" });
		expect(first_blocking(summary.code, { first_unmapped: "TS-1", first_other_company: "TS-2" })).toBe(null);
	});

	test("entries the user may not see block before another company, as the server refuses", () => {
		const both = { status: "blocked", counts: { billed: 2, other_company: 1, hidden: 2 } };
		expect(draft_block(both).code).toBe("hidden_entries");
		// So the summary bar offers no "Go to the first" to an entry of another company the server never names.
		const summary = summary_state({ customer: "Beispiel AG", preview: both }, DEFAULT_NUMBERS);
		expect(first_blocking(summary.code, { first_unmapped: null, first_other_company: "TS-2" })).toBe(null);
	});

	test("open work the user may not see keeps the page out of its empty state", () => {
		const quiet = { customer: "Beispiel AG", status: "nothing_open", counts: {} };
		const only_unassigned_hidden = { customers: [quiet], unassigned: { entries: 0 }, unassigned_counts: { hidden: 2 } };
		expect(page_status(only_unassigned_hidden)).toBe("ready");
		const customer_hidden = { customers: [{ ...quiet, counts: { hidden: 1 } }], unassigned: { entries: 0 } };
		expect(page_status(customer_hidden)).toBe("ready");
		expect(page_status({ customers: [quiet], unassigned: { entries: 0 }, unassigned_counts: { hidden: 0 } })).toBe(
			"empty"
		);
		expect(page_status({ customers: [{ ...quiet, counts: { hidden: 0 } }] })).toBe("empty");
		expect(page_status({ customers: [{ ...quiet, counts: null }] })).toBe("empty");
	});

	test("the pinned entry names entries without a customer that are not visible as such, not as none", () => {
		const pinned = (entries, hidden) =>
			customer_view({ customers: [], unassigned: { entries }, unassigned_counts: { hidden } }).pinned.label;
		expect(pinned(0, 1)).toBe("1 entry without a customer that you may not see");
		expect(pinned(0, 3)).toBe("3 entries without a customer that you may not see");
		expect(pinned(1, 2)).toBe("1 entry without a customer");
		expect(pinned(4, 0)).toBe("4 entries without a customer");
	});

	test("the entry list of entries without a customer words its notice for them, not for a customer", () => {
		const answer = (hidden) => ({ entries: [], left_out: [], counts: { hidden } });
		expect(entry_view(answer(1), { unassigned: true }).hidden_text).toBe(
			"1 further entry without a customer is not visible to you."
		);
		expect(entry_view(answer(5), { unassigned: true }).hidden_text).toBe(
			"5 further entries without a customer are not visible to you."
		);
		expect(entry_view(answer(0), { unassigned: true }).hidden_text).toBe("");
		expect(entry_view(answer(1), { unassigned: false }).hidden_text).toContain("of this customer");
	});

	test("without the count the preview blocks as before", () => {
		expect(draft_block({ status: "ready", counts: { billed: 2 } })).toBe(null);
		expect(draft_block({ status: "ready", counts: { billed: 2, hidden: 0 } })).toBe(null);
		expect(draft_block({ status: "blocked", counts: { unmapped: 1 } }).code).toBe("blocked");
	});

	test("create_draft's refusal and a billing run's row each have their sentence", () => {
		expect(refusal_text("hidden_entries")).toBe(
			"Some open entries of this customer are not visible to you. Only someone who may see all of them can create the draft."
		);
		expect(reason_text("hidden_entries", "Server text")).toBe(
			"The person who started the run may not see every open entry of this customer, so it was skipped."
		);
		expect(reason_text("hidden_entries", null)).not.toBe("No reason was recorded.");
	});
});

// The server refuses undo and retry of a run that holds drafts or failed customers the user may not see, without
// naming an invoice of them.
describe("a run the user may not see completely", () => {
	const status = (extra) => ({
		run: { name: "BR-0007", state: "Finished with errors" },
		totals: { drafts: 2, failed: 1 },
		undo: { allowed: true, reason: null, invoice: null },
		retry: { allowed: true, reason: null },
		...extra,
	});

	test("undo says who can undo it, and names no invoice", () => {
		const why = undo_action(status({ undo: { allowed: false, reason: "not_all_visible", invoice: null } }), null).why;
		expect(why).toBe("This run includes customers you may not see, so only someone who sees all of them can undo it.");
		expect(why).not.toContain("null");
	});

	test("retry says who can retry it", () => {
		expect(retry_action(status({ retry: { allowed: false, reason: "not_all_visible" } }), null)).toEqual({
			visible: true,
			enabled: false,
			why: "This run includes customers you may not see, so only someone who sees all of them can retry it.",
		});
	});
});

// A user who did not start the run gets the batch event without the customer and its outcome.
describe("progress without a customer", () => {
	const event = { run: "BR-0007", done: 2, total: 5, finished: false };

	test("moves the numbers and reads the run again, like a full event", () => {
		expect(batch_event({ batch_run: "BR-0007", batch_progress: null }, event)).toEqual({
			progress: { done: 2, total: 5, customer: null, outcome: null, finished: false },
			reload: true,
		});
	});

	test("the line of the customer just handled stays empty rather than saying undefined", () => {
		const progress = batch_progress({ batch_status: null, batch_progress: { done: 2, total: 5, customer: null, outcome: null } });
		expect(progress).toMatchObject({ done: 2, total: 5, text: "2 of 5 customers", current: "" });
		const empty = batch_progress({ batch_status: null, batch_progress: { done: 2, total: 5, customer: "", outcome: undefined } });
		expect(empty.current).toBe("");
		// A customer without its outcome is named alone, without a dangling dash.
		const named = batch_progress({ batch_status: null, batch_progress: { done: 2, total: 5, customer: "Probe KG", outcome: null } });
		expect(named.current).toBe("Last: Probe KG");
	});

	test("the store takes it up and reads batch_status, exactly as for a full event", async () => {
		const calls = [];
		const api = {
			batch_status: (values) => {
				calls.push(values);
				return Promise.resolve({ ok: true, value: { run: { name: "BR-0007", state: "Running" }, totals: {}, customers: [] } });
			},
		};
		const store = create_store({ reactive, api, settings: {} });
		store.state.batch_run = "BR-0007";
		await store.on_batch(event);
		expect(store.state.batch_progress).toEqual({ done: 2, total: 5, customer: null, outcome: null, finished: false });
		expect(calls).toEqual([{ run: "BR-0007" }]);
		const shown = batch_progress(store.state);
		expect(shown.text).toBe("2 of 5 customers");
		expect(shown.current).toBe("");
	});
});
