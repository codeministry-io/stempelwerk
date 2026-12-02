import { describe, expect, test } from "bun:test";
import {
	INVOICE_ROUTE,
	RUNS_ROUTE,
	batch_button,
	batch_event,
	batch_progress,
	batch_step,
	confirm_facts,
	finish_announcement,
	invoice_href,
	is_settled,
	needs_reload,
	outcome_label,
	pick_up,
	planned_customers,
	reason_text,
	result_rows,
	retry_action,
	run_href,
	run_rows,
	state_label,
	undo_action,
	undo_question,
	undo_reason,
} from "../../public/js/billing/batch_dialog.js";
import { DEFAULT_NUMBERS } from "../../public/js/billing/format.js";

// Invented customers and runs; the numbers are the plain format of DEFAULT_NUMBERS with a euro symbol.
const NUMBERS = { ...DEFAULT_NUMBERS, symbol: "€", symbol_on_right: true };
const OVERVIEW = {
	customers: [
		{ customer: "Musterbau GmbH", status: "blocked", amount: "300.00", counts: { unmapped: 3 }, blocks: {} },
		{ customer: "Beispiel AG", status: "ready", amount: "1250.00", counts: {} },
		{ customer: "Probe KG", status: "ready", amount: "80.50", counts: {} },
		{ customer: "Leerlauf OHG", status: "nothing_open", amount: "0.00", counts: {} },
		{ customer: "Ohne Grund GmbH", status: "blocked", amount: "10.00" },
	],
	totals: { customers: { ready: 2, blocked: 2, nothing_open: 1 } },
};
const ROUTE = { period: { month: "2026-11" }, rule: "15", grouping: "project_activity" };

function status(state, extra = {}) {
	return {
		run: { name: "BR-0007", state, period: { first: "2026-11-01", last: "2026-11-30", month: { year: 2026, number: 11 } } },
		totals: { customers: 3, drafts: 1, skipped: 1, failed: 1, amount: "1250.00", hours: "12.5", entries: 14 },
		customers: [
			{ customer: "Beispiel AG", outcome: "Draft created", invoice: "ACC-SINV-2026-00042", reason_code: null, reason_text: null, amount: "1250.00", hours: "12.5", entries: 14 },
			{ customer: "Musterbau GmbH", outcome: "Skipped: blocked", invoice: null, reason_code: "blocked", reason_text: "Server text", amount: "300.00", hours: "3", entries: 4 },
			{ customer: "Probe KG", outcome: "Failed", invoice: null, reason_code: "no_fiscal_year", reason_text: "Server text", amount: "80.50", hours: "1", entries: 2 },
		],
		undo: { allowed: true, reason: null, invoice: null },
		retry: { allowed: true, reason: null },
		currency: { code: "EUR", symbol: "€", symbol_on_right: true, precision: 2, number_format: "#,###.##" },
		...extra,
	};
}

describe("the step of the dialog", () => {
	test("closed until it is opened, whatever else the state holds", () => {
		expect(batch_step(undefined)).toBe("closed");
		expect(batch_step({ batch_open: false, batch_view: "run" })).toBe("closed");
	});

	test("the confirmation, its start and a start that failed", () => {
		expect(batch_step({ batch_open: true, batch_view: "confirm" })).toBe("confirm");
		expect(batch_step({ batch_open: true, batch_view: "confirm", batch_busy: "starting" })).toBe("starting");
		expect(batch_step({ batch_open: true, batch_view: "confirm", batch_error: "No." })).toBe("start_failed");
	});

	test("the list of runs", () => {
		expect(batch_step({ batch_open: true, batch_view: "runs" })).toBe("runs");
	});

	test("a run by the state the server answered; before an answer and for a state unknown it is running", () => {
		const step = (value) => batch_step({ batch_open: true, batch_view: "run", batch_status: value });
		expect(step(null)).toBe("running");
		expect(step(status("Queued"))).toBe("running");
		expect(step(status("Running"))).toBe("running");
		expect(step(status("Finished"))).toBe("finished");
		expect(step(status("Finished with errors"))).toBe("finished_with_errors");
		expect(step(status("Undone"))).toBe("undone");
		expect(step(status("Lost"))).toBe("running");
	});

	test("settled states are the three the run never leaves by itself", () => {
		expect(["Queued", "Running", "Finished", "Finished with errors", "Undone", undefined].map(is_settled)).toEqual([
			false,
			false,
			true,
			true,
			true,
			false,
		]);
	});
});

describe("the button in the page head", () => {
	test("names how many customers are ready, from the server's total", () => {
		expect(batch_button({ overview: OVERVIEW })).toEqual({ label: "Drafts for all ready (2)", disabled: false, why: "", busy: false });
	});

	test("is disabled with its reason when the overview says nothing is ready", () => {
		const none = batch_button({ overview: { totals: { customers: { ready: 0 } } } });
		expect(none).toMatchObject({ label: "Drafts for all ready (0)", disabled: true, busy: false });
		expect(none.why).toBe("No customer is ready to bill in this period.");
	});

	test("is disabled without a reason or a count while no overview is known (loading or failed)", () => {
		const unknown = { label: "Drafts for all ready", disabled: true, why: "", busy: false };
		expect(batch_button({ overview: null })).toEqual(unknown);
		expect(batch_button({ status: "error", overview: null })).toEqual(unknown);
		expect(batch_button(undefined)).toEqual(unknown);
	});

	test("while a run goes it shows its progress and reopens the dialog", () => {
		const started = batch_button({ overview: OVERVIEW, batch_run: "BR-0007", batch_status: null, batch_progress: null });
		expect(started).toEqual({ label: "Billing run running…", disabled: false, why: "", busy: true });
		const going = batch_button({
			overview: OVERVIEW,
			batch_run: "BR-0007",
			batch_status: status("Running"),
			batch_progress: { done: 1, total: 3 },
		});
		expect(going.label).toBe("Billing run: 1 of 3");
	});

	test("a settled run gives the button back", () => {
		expect(batch_button({ overview: OVERVIEW, batch_run: "BR-0007", batch_status: status("Finished") }).label).toBe(
			"Drafts for all ready (2)"
		);
	});
});

describe("the confirmation", () => {
	test("says what will happen: the ready ones with amounts, the blocked ones with why, period, rounding and grouping", () => {
		const facts = confirm_facts(OVERVIEW, ROUTE, "November 2026", NUMBERS);
		expect(facts.ready).toEqual([
			{ customer: "Beispiel AG", amount: "1,250.00 €" },
			{ customer: "Probe KG", amount: "80.50 €" },
		]);
		expect(facts.blocked).toEqual([
			{ customer: "Musterbau GmbH", reason: "3 unmapped" },
			{ customer: "Ohne Grund GmbH", reason: "Blocked" },
		]);
		expect(facts.summary).toBe("An invoice draft will be created for each of the 2 ready customers.");
		expect(facts.skipped).toBe("2 blocked customers will be skipped.");
		expect(facts.nothing_open).toBe("1 customer with nothing open will be skipped.");
		expect(facts.settings).toEqual([
			{ label: "Period", value: "November 2026" },
			{ label: "Rounding", value: "15 min" },
			{ label: "Grouping", value: "Project and activity" },
		]);
		expect(facts.drafts_only).toBe("Only drafts are created. Nothing is submitted: you check and submit each invoice yourself.");
		expect(facts).toMatchObject({ count: 2, can_start: true, why: "" });
	});

	test("one of each in the singular, none in silence", () => {
		const overview = {
			customers: [
				{ customer: "Beispiel AG", status: "ready", amount: "1.00" },
				{ customer: "Musterbau GmbH", status: "blocked", counts: { no_rate: 1 } },
			],
			totals: { customers: { ready: 1, blocked: 1, nothing_open: 0 } },
		};
		const facts = confirm_facts(overview, ROUTE, "November 2026", NUMBERS);
		expect(facts.summary).toBe("An invoice draft will be created for the 1 ready customer.");
		expect(facts.skipped).toBe("1 blocked customer will be skipped.");
		expect(facts.nothing_open).toBe("");
		const many = confirm_facts(
			{ customers: [], totals: { customers: { ready: 0, blocked: 0, nothing_open: 3 } } },
			ROUTE,
			"November 2026",
			NUMBERS
		);
		expect(many.skipped).toBe("");
		expect(many.nothing_open).toBe("3 customers with nothing open will be skipped.");
	});

	test("nothing ready cannot start, and says why; without totals the rows are the count", () => {
		const facts = confirm_facts({ customers: [{ customer: "Beispiel AG", status: "ready", amount: "1.00" }] }, {}, "", NUMBERS);
		expect(facts.count).toBe(1);
		expect(facts.settings).toEqual([
			{ label: "Period", value: "" },
			{ label: "Rounding", value: "" },
			{ label: "Grouping", value: "" },
		]);
		const empty = confirm_facts(null, ROUTE, "November 2026", NUMBERS);
		expect(empty).toMatchObject({ count: 0, can_start: false, why: "No customer is ready to bill in this period." });
		expect(empty.ready).toEqual([]);
	});

	test("the customers the run is expected to handle are the ready ones", () => {
		expect(planned_customers(OVERVIEW)).toEqual(["Beispiel AG", "Probe KG"]);
		expect(planned_customers(null)).toEqual([]);
	});
});

describe("the progress", () => {
	test("done of total from the event of the run, with the customer just handled", () => {
		const value = batch_progress({
			batch_status: status("Running"),
			batch_progress: { done: 2, total: 7, customer: "Probe KG", outcome: "Failed" },
		});
		expect(value).toEqual({ done: 2, total: 7, percent: 29, text: "2 of 7 customers", current: "Last: Probe KG – Failed" });
	});

	test("without an event: the rows the server has, the total unknown", () => {
		expect(batch_progress({ batch_status: status("Running"), batch_progress: null })).toEqual({
			done: 3,
			total: null,
			percent: null,
			text: "3 customers handled",
			current: "",
		});
		expect(batch_progress({}).text).toBe("0 customers handled");
	});

	test("a settled run is complete with the server's totals; done never passes total", () => {
		const value = batch_progress({ batch_status: status("Finished"), batch_progress: { done: 1, total: 7 } });
		expect(value).toMatchObject({ done: 3, total: 3, percent: 100, text: "3 of 3 customers" });
		expect(batch_progress({ batch_progress: { done: 9, total: 7 } })).toMatchObject({ done: 7, percent: 100 });
		expect(batch_progress({ batch_progress: { done: 0, total: 0 } })).toMatchObject({ total: null, percent: null });
	});
});

describe("the result list", () => {
	test("each customer with its outcome, its link, its amount, and the page's reason before the server's", () => {
		const rows = result_rows(status("Finished with errors"), NUMBERS);
		expect(rows).toEqual([
			{
				customer: "Beispiel AG",
				kind: "draft",
				label: "Draft created",
				indicator: "green",
				reason: "",
				invoice: "ACC-SINV-2026-00042",
				href: "/app/sales-invoice/ACC-SINV-2026-00042",
				amount: "1,250.00 €",
				hours: "12.50 h",
			},
			{
				customer: "Musterbau GmbH",
				kind: "skipped",
				label: "Skipped: blocked",
				indicator: "orange",
				reason: "Some entries of this customer are not mapped yet.",
				invoice: null,
				href: null,
				amount: "300.00 €",
				hours: "3.00 h",
			},
			{
				customer: "Probe KG",
				kind: "failed",
				label: "Failed",
				indicator: "red",
				reason: "There is no fiscal year for today.",
				invoice: null,
				href: null,
				amount: "80.50 €",
				hours: "1.00 h",
			},
		]);
	});

	test("the other skips are grey; an outcome the page does not know counts as failed and keeps its name", () => {
		const rows = result_rows(
			{
				run: { state: "Finished" },
				customers: [
					{ customer: "A", outcome: "Skipped: nothing open", reason_code: "nothing_open" },
					{ customer: "B", outcome: "Skipped: missing rate", reason_code: "no_rate" },
					{ customer: "C", outcome: "Lost", reason_code: "odd", reason_text: "Server says so." },
				],
			},
			NUMBERS
		);
		expect(rows.map((row) => [row.kind, row.indicator, row.label, row.reason])).toEqual([
			["skipped", "gray", "Skipped: nothing open", "Nothing billable is open for this customer in the period."],
			["skipped", "gray", "Skipped: missing rate", "An entry of this customer has no rate."],
			["failed", "red", "Lost", "Server says so."],
		]);
	});

	test("while running, the planned customers not handled yet wait", () => {
		const running = status("Running", { customers: status("Running").customers.slice(0, 1) });
		const rows = result_rows(running, NUMBERS, ["Beispiel AG", "Probe KG"]);
		expect(rows.map((row) => [row.customer, row.kind, row.label, row.indicator])).toEqual([
			["Beispiel AG", "draft", "Draft created", "green"],
			["Probe KG", "waiting", "Waiting", "blue"],
		]);
		expect(result_rows(status("Finished"), NUMBERS, ["Someone Else"]).map((row) => row.customer)).not.toContain("Someone Else");
		expect(result_rows(null, NUMBERS, ["Probe KG"]).map((row) => row.kind)).toEqual(["waiting"]);
	});

	test("every reason code of the server has the page's sentence; else the server's text, else a plain one", () => {
		const codes = [
			"blocked",
			"nothing_open",
			"no_rate",
			"settings_incomplete",
			"already_billed",
			"timesheet_not_submittable",
			"no_fiscal_year",
			"no_price_list",
			"price_list_currency",
			"invoice_refused",
			"draft_differs",
			"report_differs",
			"other_company",
			"no_report",
			"not_permitted",
		];
		for (const code of codes) expect(reason_text(code, "Server text")).not.toBe("Server text");
		expect(reason_text("brand_new", "Server text")).toBe("Server text");
		expect(reason_text("other_company", "Server text")).toBe("Some entries belong to another company than the invoice.");
		expect(reason_text(null, null)).toBe("No reason was recorded.");
	});

	test("the labels of outcomes and states, and the links to the desk", () => {
		expect(outcome_label("Skipped: nothing open")).toBe("Skipped: nothing open");
		expect(outcome_label(undefined)).toBe("");
		expect(["Queued", "Running", "Finished", "Finished with errors", "Undone", "Odd"].map(state_label)).toEqual([
			"Queued",
			"Running",
			"Finished",
			"Finished with errors",
			"Undone",
			"Odd",
		]);
		expect(invoice_href("ACC SINV/1")).toBe(`${INVOICE_ROUTE}ACC%20SINV%2F1`);
		expect(run_href("BR-0007")).toBe(`${RUNS_ROUTE}/BR-0007`);
	});
});

describe("the actions of a run", () => {
	test("undo is enabled for a settled run with drafts, and names their number", () => {
		expect(undo_action(status("Finished"), null)).toEqual({ enabled: true, why: "", count: 1 });
	});

	test("undo is disabled with its reason before the click", () => {
		const blocked = (reason, invoice = null) => undo_action(status("Finished", { undo: { allowed: false, reason, invoice } }), null);
		expect(blocked("submitted", "ACC-SINV-2026-00042").why).toBe(
			"Invoice ACC-SINV-2026-00042 of this run has been submitted, so the run can no longer be undone."
		);
		expect(blocked("submitted").why).toBe("An invoice of this run has been submitted, so the run can no longer be undone.");
		expect(blocked("not_finished")).toEqual({ enabled: false, why: "The run has not finished yet.", count: 1 });
		expect(blocked("already_undone").why).toBe("The run has been undone already.");
		expect(blocked("novel").why).toBe("The server does not allow undoing this run.");
		expect(undo_reason(undefined)).toBe("The server does not allow undoing this run.");
		// The server may know that a draft was submitted without naming it: no link and no "null" then.
		expect(undo_reason("submitted", null)).toBe("An invoice of this run has been submitted, so the run can no longer be undone.");
		expect(undo_reason("submitted", null)).not.toContain("null");
	});

	test("undo waits for the answer, for a step in progress, and has nothing to do without drafts", () => {
		expect(undo_action(null, null)).toEqual({ enabled: false, why: "The state of the run is not known yet.", count: 0 });
		expect(undo_action(status("Finished"), "retrying").why).toBe("Please wait until the current step has finished.");
		const none = undo_action(status("Finished", { totals: { drafts: 0 } }), null);
		expect(none).toEqual({ enabled: false, why: "The run created no drafts, so there is nothing to undo.", count: 0 });
		expect(undo_action(status("Finished", { totals: null }), null).count).toBe(0);
	});

	test("the question of the undo names the drafts it deletes", () => {
		expect(undo_question(1)).toBe("Undo the billing run? This deletes its 1 invoice draft.");
		expect(undo_question(4)).toBe("Undo the billing run? This deletes its 4 invoice drafts.");
	});

	test("retry is offered when customers failed, enabled when the server allows it", () => {
		expect(retry_action(status("Finished with errors"), null)).toEqual({ visible: true, enabled: true, why: "" });
		const refused = (reason) => retry_action(status("Running", { retry: { allowed: false, reason } }), null);
		expect(refused("not_finished_with_errors").why).toBe("Only a run that finished with errors can be retried.");
		expect(refused("nothing_failed")).toEqual({ visible: true, enabled: false, why: "No customer of this run failed." });
		expect(refused("novel").why).toBe("The server does not allow retrying this run.");
		expect(retry_action(status("Finished with errors"), "undoing")).toMatchObject({ enabled: false, why: "Please wait until the current step has finished." });
		expect(retry_action(status("Finished", { totals: { failed: 0 } }), null).visible).toBe(false);
		expect(retry_action(null, null)).toEqual({ visible: false, enabled: false, why: "" });
	});
});

describe("events and the run picked up", () => {
	const shown = { batch_run: "BR-0007", batch_progress: { done: 2, total: 5, customer: "Probe KG", outcome: "Failed" } };

	test("an event of another run, or none, is ignored", () => {
		expect(batch_event(shown, { run: "BR-0001", done: 1, total: 2 })).toBeNull();
		expect(batch_event(shown, null)).toBeNull();
		expect(batch_event({ batch_run: null }, { done: 1 })).toBeNull();
	});

	test("an event of the run moves the progress and asks for the server's state", () => {
		expect(batch_event(shown, { run: "BR-0007", done: 3, total: 5, finished: false, customer: "Beispiel AG", outcome: "Draft created" })).toEqual({
			progress: { done: 3, total: 5, customer: "Beispiel AG", outcome: "Draft created", finished: false },
			reload: true,
		});
		expect(batch_event({ batch_run: "BR-0007" }, { run: "BR-0007", done: 0, total: 5 })).toEqual({
			progress: { done: 0, total: 5, customer: null, outcome: null, finished: false },
			reload: true,
		});
	});

	test("a late event keeps the newer progress and changes nothing; the last one always reloads", () => {
		expect(batch_event(shown, { run: "BR-0007", done: 1, total: 5, finished: false })).toEqual({ progress: shown.batch_progress, reload: false });
		expect(batch_event(shown, { run: "BR-0007", done: 5, total: 5, finished: true })).toEqual({
			progress: { done: 5, total: 5, customer: "Probe KG", outcome: "Failed", finished: true },
			reload: true,
		});
	});

	test("the page reloads its overview once, when a watched run settles", () => {
		expect(needs_reload("Running", "Finished", true)).toBe(true);
		expect(needs_reload(null, "Finished with errors", true)).toBe(true);
		expect(needs_reload("Finished", "Undone", true)).toBe(true);
		expect(needs_reload("Finished", "Finished", true)).toBe(false);
		expect(needs_reload("Queued", "Running", true)).toBe(false);
		expect(needs_reload("Running", "Finished", false)).toBe(false);
	});

	test("the newest run is picked up when it has not settled", () => {
		expect(pick_up([{ name: "BR-0008", state: "Running" }, { name: "BR-0007", state: "Finished" }])).toEqual({ name: "BR-0008", state: "Running" });
		expect(pick_up([{ name: "BR-0008", state: "Finished" }, { name: "BR-0007", state: "Running" }])).toBeNull();
		expect(pick_up([])).toBeNull();
		expect(pick_up(undefined)).toBeNull();
	});

	test("the result is announced in words", () => {
		expect(finish_announcement(status("Finished with errors"))).toBe("Billing run finished: 1 drafts created, 1 skipped, 1 failed.");
		expect(finish_announcement(status("Undone"))).toBe("The billing run has been undone.");
		expect(finish_announcement({ run: { state: "Finished" } })).toBe("Billing run finished: 0 drafts created, 0 skipped, 0 failed.");
	});
});

describe("the list of runs", () => {
	test("each run with its state, period, start and counts, newest first as the server sends them", () => {
		const rows = run_rows(
			[
				{ name: "BR-0008", state: "Running", period: { first: "2026-11-01", last: "2026-11-30", month: { year: 2026, number: 11 } }, started_on: "2026-12-02T09:00:00", drafts: 1, skipped: 0, failed: 0 },
				{ name: "BR-0007", state: "Undone", period: { first: "2026-10-03", last: "2026-10-09", month: null }, started_on: null },
			],
			(period) => `label ${period.month || period.first}`,
			(time) => `at ${time}`
		);
		expect(rows).toEqual([
			{ name: "BR-0008", state: "Running", indicator: "blue", period: "label 2026-11", started: "at 2026-12-02T09:00:00", counts: "1 drafts · 0 skipped · 0 failed", href: "/app/billing-run/BR-0008" },
			{ name: "BR-0007", state: "Undone", indicator: "gray", period: "label 2026-10-03", started: "", counts: "0 drafts · 0 skipped · 0 failed", href: "/app/billing-run/BR-0007" },
		]);
		const settled = run_rows(
			[
				{ name: "A", state: "Finished", period: null },
				{ name: "B", state: "Finished with errors" },
			],
			(period) => period.month,
			(time) => time
		);
		expect(settled.map((row) => [row.indicator, row.period])).toEqual([
			["green", ""],
			["red", ""],
		]);
		expect(run_rows(null)).toEqual([]);
	});
});
