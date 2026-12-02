import { describe, expect, test } from "bun:test";
import { CHANGE_REFUSALS, DRAFT_BLOCK_ORDER, DRAFT_REFUSALS, draft_block, error_text, refusal_text } from "../../public/js/billing/refusals.js";

describe("the refusal codes", () => {
	test("every code of create_draft and of exclude and include has a text of its own", () => {
		expect(DRAFT_REFUSALS).toEqual([
			"blocked",
			"nothing_billable",
			"no_rate",
			"settings_incomplete",
			"already_billed",
			"timesheet_not_submittable",
			"no_fiscal_year",
			"no_price_list",
			"price_list_currency",
			"invoice_refused",
			"draft_differs",
			"other_company",
			"not_permitted",
			"hidden_entries",
		]);
		expect(CHANGE_REFUSALS).toEqual([
			"no_reason",
			"reason_too_long",
			"not_found",
			"not_from_kimai",
			"cancelled",
			"on_invoice",
			"unknown_state",
			"unreadable",
			"targets_fixed",
			"not_saved",
		]);
		const texts = [...DRAFT_REFUSALS, ...CHANGE_REFUSALS].map(refusal_text);
		expect(texts.every(Boolean)).toBe(true);
		expect(new Set(texts).size).toBe(texts.length);
		expect(refusal_text("unheard_of")).toBe("");
	});

	test("an error is said by its code, else by the server's sentence, else in general words", () => {
		expect(error_text({ message: "The customer Muster GmbH has nothing to bill.", refusal: "nothing_billable" })).toBe(
			"Nothing in this period can be billed."
		);
		expect(error_text({ message: "The customer Muster GmbH has nothing to bill." })).toBe("The customer Muster GmbH has nothing to bill.");
		expect(error_text({ message: "", refusal: "on_invoice" })).toBe("An entry is on an invoice already.");
		expect(error_text({ message: "" })).toBe("Something went wrong. Try again.");
		expect(error_text(null)).toBe("");
	});
});

describe("an entry of another company and a missing right", () => {
	test("each has its own words, for a draft and for every Timesheet that exclude or include refused", () => {
		expect(refusal_text("other_company")).toBe("Some entries belong to another company than the one Stempelwerk bills.");
		expect(error_text({ message: "Server", refusal: "not_permitted" })).toBe("ERPNext does not permit you to change these Timesheets.");
		expect(error_text({ message: "Server", refusal: "not_permitted", refused: { "TS-1": "not_permitted" } })).toBe(
			"ERPNext does not permit you to change these Timesheets. TS-1: ERPNext does not permit you to change these Timesheets."
		);
	});

	test("another company blocks before the unmapped entries, as the server refuses", () => {
		expect(draft_block({ status: "blocked", counts: { billed: 3, unmapped: 2, other_company: 1 } })).toEqual({
			code: "other_company",
			count: 1,
			text: "1 entry belongs to another company than the invoice.",
		});
	});

	test("the reasons block a draft in exactly the order the server refuses it", () => {
		// stempelwerk/billing/draft_plan.py refusal(): hidden entries, another company, blocked, no rate, nothing billable.
		const order = ["hidden_entries", "other_company", "blocked", "no_rate", "nothing_billable"];
		expect(DRAFT_BLOCK_ORDER).toEqual(order);
		const reason = {
			hidden_entries: { hidden: 1 },
			other_company: { other_company: 1 },
			blocked: { unmapped: 1 },
			no_rate: { no_rate: 1 },
			nothing_billable: { billed: 0 },
		};
		// Every reason from one onwards at once: the first of them is the one named.
		order.forEach((code, index) => {
			const present = order.slice(index);
			const counts = Object.assign({}, ...present.map((each) => reason[each]));
			const status = present.includes("blocked") ? "blocked" : "ready";
			expect(draft_block({ status, counts }).code).toBe(code);
		});
	});

	test("stale entries never block a preview", () => {
		expect(draft_block({ status: "ready", counts: { billed: 2, stale: 3 } })).toBe(null);
	});
});

describe("why a preview cannot become a draft", () => {
	test("blocked first, with the count of unmapped entries", () => {
		expect(draft_block({ status: "blocked", counts: { billed: 3, unmapped: 2, no_rate: 1 } })).toEqual({
			code: "blocked",
			count: 2,
			text: "2 entries are not mapped yet.",
		});
		expect(draft_block({ status: "ready", counts: { billed: 3, unmapped: 1 } }).text).toBe("1 entry is not mapped yet.");
		expect(draft_block({ status: "blocked", counts: {} }).text).toBe(
			"Entries of this customer are not mapped yet. Map them before creating a draft."
		);
	});

	test("then entries without a rate, then nothing to bill", () => {
		expect(draft_block({ status: "ready", counts: { billed: 0, no_rate: 1 } })).toEqual({
			code: "no_rate",
			count: 1,
			text: "1 entry has no rate in ERPNext.",
		});
		expect(draft_block({ status: "ready", counts: { billed: 2, no_rate: 3 } }).text).toBe("3 entries have no rate in ERPNext.");
		expect(draft_block({ status: "nothing_open", counts: { billed: 0 } })).toEqual({
			code: "nothing_billable",
			count: 0,
			text: "Nothing in this period can be billed.",
		});
		expect(draft_block({ status: "nothing_open" }).code).toBe("nothing_billable");
	});

	test("nothing stands in the way of a ready preview, and without a preview the server decides", () => {
		expect(draft_block({ status: "ready", counts: { billed: 2 } })).toBe(null);
		expect(draft_block(null)).toBe(null);
	});
});
