import { describe, expect, test } from "bun:test";
import { DEFAULT_NUMBERS } from "../../public/js/billing/format.js";
import { line_label, preview_view, report_text, rounding_text, signed_hours } from "../../public/js/billing/invoice_preview.js";
import { grouping_options, rule_options, segment_target } from "../../public/js/billing/options_bar.js";
import { button_label, sentence_parts, summary_state } from "../../public/js/billing/summary_bar.js";

const GERMAN = { ...DEFAULT_NUMBERS, decimal: ",", group: ".", symbol: "€", symbol_on_right: true };

const TOTALS = { billed_hours_display: "37.50", recorded_hours_display: "36.25", difference_hours_display: "1.25", difference: 4500 };
const PREVIEW = {
	status: "ready",
	grouping: "project",
	lines: [
		{ project: "Website", activity: "", description: "Website", item: "Consulting", date: null, rate: "100.00", quantity_display: "12.50", amount: "1250.00" },
		{ project: "", activity: "", description: "", item: "Support", date: "2026-11-04", rate: "80.00", quantity_display: "25.00", amount: "2000.00" },
	],
	total: "3250.00",
	totals: TOTALS,
	counts: { billed: 42, left_out: 0 },
};

describe("the options bar", () => {
	test("rounding as three segments, the current one pressed", () => {
		expect(rule_options("15")).toEqual([
			{ value: "none", label: "None", pressed: false },
			{ value: "6", label: "6 min", pressed: false },
			{ value: "15", label: "15 min", pressed: true },
		]);
	});

	test("grouping as the four choices of the server", () => {
		expect(grouping_options("entry").map((option) => [option.value, option.label, option.selected])).toEqual([
			["project", "Project", false],
			["activity", "Activity", false],
			["project_activity", "Project and activity", false],
			["entry", "Entry", true],
		]);
	});

	test("arrow keys move through the segments and wrap, Home and End go to the ends", () => {
		expect(segment_target("ArrowRight", 2, 3)).toBe(0);
		expect(segment_target("ArrowDown", 0, 3)).toBe(1);
		expect(segment_target("ArrowLeft", 0, 3)).toBe(2);
		expect(segment_target("ArrowUp", 2, 3)).toBe(1);
		expect(segment_target("Home", 2, 3)).toBe(0);
		expect(segment_target("End", 0, 3)).toBe(2);
		expect(segment_target("Enter", 0, 3)).toBe(null);
	});
});

describe("the invoice preview", () => {
	test("a row per line: position, quantity in hours, rate and amount as the server computed them", () => {
		const view = preview_view(PREVIEW, GERMAN);
		expect(view.rows).toEqual([
			{ key: 0, label: "Website", date: "", quantity: "12,50 h", rate: "100,00 €", amount: "1.250,00 €" },
			{ key: 1, label: "Support", date: "Wed 04.11.", quantity: "25,00 h", rate: "80,00 €", amount: "2.000,00 €" },
		]);
		expect(view.total).toBe("3.250,00 €");
		expect(view.rounding).toBe("Rounding +1,25 h compared with 36,25 h recorded");
		expect(view.report).toBe("The activity report (PDF, 42 entries) is attached.");
		expect(view.empty).toBe(false);
	});

	test("a line is named by its description, else project and activity, else its item", () => {
		expect(line_label({ description: "Start page", project: "Website" })).toBe("Start page");
		expect(line_label({ project: "Website", activity: "Design", item: "Consulting" })).toBe("Website · Design");
		expect(line_label({ item: "Consulting" })).toBe("Consulting");
		expect(line_label({})).toBe("");
	});

	test("the rounding difference with its sign, or that there is none", () => {
		expect(signed_hours("1.25", GERMAN)).toBe("+1,25 h");
		expect(signed_hours("-0.50", GERMAN)).toBe("-0,50 h");
		expect(signed_hours("0.00", GERMAN)).toBe("0,00 h");
		expect(signed_hours(undefined, GERMAN)).toBe("");
		expect(rounding_text({ ...TOTALS, difference_hours_display: "-0.50", difference: -1800 }, GERMAN)).toBe(
			"Rounding -0,50 h compared with 36,25 h recorded"
		);
		expect(rounding_text({ ...TOTALS, difference: 0 }, GERMAN)).toBe("No rounding difference from the 36,25 h recorded");
		expect(rounding_text(null, GERMAN)).toBe("");
	});

	test("the report is attached only when something is billed", () => {
		expect(report_text(1)).toBe("The activity report (PDF, 1 entry) is attached.");
		expect(report_text(0)).toBe("");
		expect(report_text(undefined)).toBe("");
	});

	test("an empty or missing preview has no rows", () => {
		expect(preview_view({ lines: [], total: "0", counts: {} }, GERMAN)).toMatchObject({ rows: [], empty: true, report: "" });
		expect(preview_view(null, GERMAN)).toEqual({ rows: [], total: "", rounding: "", report: "", empty: true });
	});
});

describe("the summary bar", () => {
	const base = { customer: "Muster GmbH", preview: PREVIEW, customer_error: null, draft: null };

	test("ready: the sums of the preview and an enabled button", () => {
		expect(summary_state(base, GERMAN)).toEqual({
			state: "ready",
			reason: "",
			code: null,
			figures: { hours: "37,50 h", rounding: "+1,25 h", amount: "3.250,00 €" },
			invoice: null,
			invoice_url: null,
			report: null,
		});
		expect(summary_state({ ...base, preview: { ...PREVIEW, totals: { ...TOTALS, difference: 0 } } }, GERMAN).figures.rounding).toBe("");
	});

	test("blocked with the reason of the preview, the customer's error first", () => {
		const blocked = summary_state({ ...base, preview: { ...PREVIEW, status: "blocked", counts: { billed: 1, unmapped: 3 } } }, GERMAN);
		expect(blocked).toMatchObject({ state: "blocked", code: "blocked", reason: "3 entries are not mapped yet." });
		expect(summary_state({ ...base, preview: { ...PREVIEW, counts: { billed: 2, no_rate: 1 } } }, GERMAN).code).toBe("no_rate");
		expect(summary_state({ ...base, preview: { ...PREVIEW, counts: { billed: 0 } } }, GERMAN).code).toBe("nothing_billable");
		expect(summary_state({ ...base, customer_error: "The settings are incomplete." }, GERMAN)).toMatchObject({
			state: "blocked",
			code: "error",
			reason: "The settings are incomplete.",
		});
	});

	test("waiting while there is no preview yet", () => {
		expect(summary_state({ ...base, preview: null }, GERMAN)).toMatchObject({ state: "waiting", reason: "Waiting for the preview…", figures: null });
		expect(summary_state(null, GERMAN).state).toBe("waiting");
	});

	test("busy, refused and done, for the open customer only", () => {
		expect(summary_state({ ...base, draft: { state: "busy", customer: "Muster GmbH" } }, GERMAN).state).toBe("busy");
		const refused = summary_state({ ...base, draft: { state: "error", customer: "Muster GmbH", message: "", refusal: "no_price_list" } }, GERMAN);
		expect(refused).toMatchObject({ state: "error", code: "no_price_list", reason: "No selling price list is set." });
		const done = summary_state(
			{ ...base, draft: { state: "done", customer: "Muster GmbH", invoice: "ACC-SINV-2026-00001", report: "/files/report.pdf" } },
			GERMAN
		);
		expect(done).toMatchObject({
			state: "done",
			reason: "Draft ACC-SINV-2026-00001 created.",
			invoice: "ACC-SINV-2026-00001",
			invoice_url: "/app/sales-invoice/ACC-SINV-2026-00001",
			report: "/files/report.pdf",
		});
		expect(summary_state({ ...base, draft: { state: "done", customer: "Beispiel AG", invoice: "X" } }, GERMAN).state).toBe("ready");
		expect(summary_state({ ...base, draft: { state: "done", customer: "Muster GmbH", invoice: "A/B" } }, GERMAN).invoice_url).toBe("/app/sales-invoice/A%2FB");
	});

	test("the button says what it does", () => {
		expect(button_label("busy")).toBe("Creating the draft…");
		expect(button_label("ready")).toBe("Create draft");
	});
});

describe("the success sentence", () => {
	test("is cut around the invoice name, so the name can be kept on one line", () => {
		expect(sentence_parts("Entwurf ACC-SINV-2026-00117 erstellt.", "ACC-SINV-2026-00117")).toEqual([
			{ text: "Entwurf ", name: false },
			{ text: "ACC-SINV-2026-00117", name: true },
			{ text: " erstellt.", name: false },
		]);
		// A translation that starts or ends with the name leaves no empty piece behind.
		expect(sentence_parts("ACC-1 created.", "ACC-1")).toEqual([
			{ text: "ACC-1", name: true },
			{ text: " created.", name: false },
		]);
		// Without a name, or one the sentence does not hold, the sentence stays whole.
		expect(sentence_parts("Draft created.", null)).toEqual([{ text: "Draft created.", name: false }]);
		expect(sentence_parts("Draft created.", "ACC-9")).toEqual([{ text: "Draft created.", name: false }]);
	});
});
