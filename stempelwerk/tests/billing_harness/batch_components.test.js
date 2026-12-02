import { describe, expect, test } from "bun:test";
import BatchDialog from "../../public/js/billing/components/BatchDialog.vue";
import { fake_store, render } from "./render.js";

// The billing run's button and dialog rendered in the states that matter, with invented customers and runs.
const OVERVIEW = {
	customers: [
		{ customer: "Beispiel AG", status: "ready", amount: "1250.00" },
		{ customer: "Musterbau GmbH", status: "blocked", counts: { unmapped: 3 } },
	],
	totals: { customers: { ready: 1, blocked: 1, nothing_open: 0 } },
	currency: { code: "EUR", symbol: "€", symbol_on_right: true, precision: 2, number_format: "#,###.##" },
};
const BATCH = {
	batch_open: true,
	batch_view: "confirm",
	batch_run: null,
	batch_status: null,
	batch_progress: null,
	batch_planned: [],
	batch_runs: null,
	batch_busy: null,
	batch_error: null,
	batch_confirm_undo: false,
	batch_seen: null,
};

function status(state, extra = {}) {
	return {
		run: { name: "BR-0007", state },
		totals: { customers: 2, drafts: 1, skipped: 0, failed: 1, amount: "1250.00", hours: "12.5", entries: 14 },
		customers: [
			{ customer: "Beispiel AG", outcome: "Draft created", invoice: "ACC-SINV-2026-00042", amount: "1250.00", hours: "12.5" },
			{ customer: "Probe KG", outcome: "Failed", invoice: null, reason_code: "no_price_list", reason_text: "x", amount: "80.00", hours: "1" },
		],
		undo: { allowed: true, reason: null, invoice: null },
		retry: { allowed: true, reason: null },
		currency: OVERVIEW.currency,
		...extra,
	};
}

function show(state = {}, props = { part: "dialog", layout: "desktop" }) {
	return render(BatchDialog, { store: fake_store({ overview: OVERVIEW, ...BATCH, ...state }), props });
}

describe("the button of the billing run", () => {
	test("names the ready customers and offers the last runs", async () => {
		const html = await show({ batch_open: false }, { part: "button", layout: "tablet" });
		expect(html).toMatch(/<button type="button" class="btn btn-primary btn-sm stempelwerk-billing__batch-open" aria-haspopup="dialog"[^>]*><!--v-if--> Drafts for all ready \(1\)/);
		expect(html).toContain("Last billing runs");
		expect(html).not.toContain("disabled");
		expect(html).not.toContain('role="dialog"');
	});

	test("nothing ready: disabled with the reason beside it", async () => {
		const html = await show({ batch_open: false, overview: { customers: [], totals: { customers: { ready: 0 } } } }, { part: "button", layout: "mobile" });
		expect(html).toMatch(/disabled aria-describedby="stempelwerk-billing-batch-why"/);
		expect(html).toContain('id="stempelwerk-billing-batch-why" class="stempelwerk-billing__batch-why">No customer is ready to bill in this period.');
	});

	test("while a run goes: its progress with a spinner", async () => {
		const html = await show(
			{ batch_open: false, batch_run: "BR-0007", batch_status: status("Running"), batch_progress: { done: 1, total: 2 } },
			{ part: "button", layout: "desktop" }
		);
		expect(html).toContain("Billing run: 1 of 2");
		expect(html).toContain("stempelwerk-billing__spinner");
	});
});

describe("the dialog of the billing run", () => {
	test("closed: nothing", async () => {
		expect(await show({ batch_open: false })).toBe("<!--v-if-->");
	});

	test("the confirmation says what will happen, as a modal dialog from 768 pixels", async () => {
		const html = await show();
		expect(html).toContain("stempelwerk-billing__batch-layer--modal");
		expect(html).toMatch(/role="dialog" aria-modal="true" aria-labelledby="stempelwerk-billing-batch-title"/);
		expect(html).toContain("Create drafts for all ready customers");
		expect(html).toContain("An invoice draft will be created for the 1 ready customer.");
		expect(html).toContain("<dt>Rounding</dt><dd>None</dd>");
		expect(html).toContain("<dt>Grouping</dt><dd>Project</dd>");
		expect(html).toContain("Only drafts are created. Nothing is submitted");
		expect(html).toContain("1,250.00 €");
		expect(html).toContain("1 blocked customer will be skipped.");
		expect(html).toContain("3 unmapped");
		expect(html).toMatch(/<button type="button" class="btn btn-primary btn-sm" aria-busy="false"><!--v-if--> Create 1 drafts/);
		expect(html).toContain('aria-label="Close"');
	});

	test("below 768 pixels a full-height sheet; a failed start says why and offers to try again", async () => {
		const html = await show({ batch_error: "A run is already going." }, { part: "dialog", layout: "mobile" });
		expect(html).toContain("stempelwerk-billing__batch-layer--sheet");
		expect(html).toContain('role="alert">A run is already going.');
		expect(html).toContain("Try again");
	});

	test("starting: the button is busy and disabled", async () => {
		const html = await show({ batch_busy: "starting" });
		expect(html).toMatch(/disabled aria-busy="true"/);
	});

	test("running: a progressbar with its values and text, the customers waiting, undo disabled with why", async () => {
		const html = await show({
			batch_view: "run",
			batch_run: "BR-0007",
			batch_status: status("Running", { customers: status("Running").customers.slice(0, 1), undo: { allowed: false, reason: "not_finished" } }),
			batch_progress: { done: 1, total: 2, customer: "Beispiel AG", outcome: "Draft created" },
			batch_planned: ["Beispiel AG", "Probe KG"],
		});
		expect(html).toMatch(/role="progressbar" aria-label="Progress of the billing run" aria-valuemin="0" aria-valuemax="2" aria-valuenow="1" aria-valuetext="1 of 2 customers"/);
		expect(html).toContain("width:50%;");
		expect(html).toContain("Last: Beispiel AG – Draft created");
		expect(html).toContain("You can close this dialog");
		expect(html).toContain("Waiting");
		expect(html).toContain('href="/app/sales-invoice/ACC-SINV-2026-00042"');
		expect(html).toMatch(/stempelwerk-billing__batch-undo" disabled aria-describedby="stempelwerk-billing-batch-undo-why"/);
		expect(html).toContain("The run has not finished yet.");
	});

	test("before the first answer: a progress of unknown total, without made-up values", async () => {
		const html = await show({ batch_view: "run", batch_run: "BR-0007" });
		expect(html).toContain("Billing run running");
		expect(html).not.toContain("aria-valuenow");
		expect(html).toContain("stempelwerk-billing__batch-fill--unknown");
		expect(html).toContain("Starting…");
	});

	test("finished with errors: totals, links, reasons, retry and undo", async () => {
		const html = await show({ batch_view: "run", batch_run: "BR-0007", batch_status: status("Finished with errors"), batch_seen: "Finished with errors" });
		expect(html).toContain("Billing run finished with errors");
		expect(html).toContain("1 drafts created, 0 skipped, 1 failed · net 1,250.00 €");
		expect(html).toContain(">Draft ACC-SINV-2026-00042<");
		expect(html).toContain("No selling price list is set up.");
		expect(html).toContain("Retry the failed ones");
		expect(html).toMatch(/stempelwerk-billing__batch-undo">\s*Undo billing run/);
	});

	test("finished with a submitted draft: undo disabled, naming the invoice", async () => {
		const html = await show({
			batch_view: "run",
			batch_run: "BR-0007",
			batch_status: status("Finished", { totals: { drafts: 1, failed: 0 }, undo: { allowed: false, reason: "submitted", invoice: "ACC-SINV-2026-00042" } }),
		});
		expect(html).toContain("Billing run finished");
		expect(html).not.toContain("Retry the failed ones");
		expect(html).toContain("Invoice ACC-SINV-2026-00042 of this run has been submitted, so the run can no longer be undone.");
	});

	test("the question of the undo names the drafts it deletes", async () => {
		const html = await show({ batch_view: "run", batch_run: "BR-0007", batch_status: status("Finished"), batch_confirm_undo: true });
		expect(html).toContain("Undo the billing run? This deletes its 1 invoice draft.");
		expect(html).toContain("Keep the drafts");
		expect(html).toContain("Delete 1 draft");
		expect(html).not.toContain("<footer");
	});

	test("undone: no undo any more", async () => {
		const html = await show({ batch_view: "run", batch_run: "BR-0007", batch_status: status("Undone", { totals: { drafts: 3 } }), batch_confirm_undo: true });
		expect(html).toContain("Billing run undone");
		expect(html).toContain("Delete 3 drafts");
		const closed = await show({ batch_view: "run", batch_run: "BR-0007", batch_status: status("Undone") });
		expect(closed).not.toContain("Undo billing run");
	});

	test("the last runs: loading, empty, failed and listed with a link to all", async () => {
		expect(await show({ batch_view: "runs" })).toContain("Loading the last billing runs…");
		expect(await show({ batch_view: "runs", batch_runs: [] })).toContain("No billing run has been started yet.");
		expect(await show({ batch_view: "runs", batch_error: "Away." })).toContain('role="alert">Away.');
		const html = await show({
			batch_view: "runs",
			batch_runs: [
				{ name: "BR-0008", state: "Finished", period: { first: "2026-11-01", last: "2026-11-30", month: { year: 2026, number: 11 } }, started_on: "2026-12-02T09:00:00", drafts: 3 },
				{ name: "BR-0007", state: "Undone", period: null },
			],
		});
		expect(html).toContain("2026-11, BR-0008");
		expect(html).toContain("3 drafts · 0 skipped · 0 failed · started 2026-12-02T09:00:00");
		expect(html).toContain('class="indicator green">Finished');
		expect(html).toContain('href="/app/billing-run"');
		expect(html).toContain("New billing run");
	});
});
