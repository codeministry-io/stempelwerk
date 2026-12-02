// The pieces built apart and wired into the page: the Kimai values of the mapping form, the refusal codes of a
// failed call, the server's sum of a selection, the first ready customer on the desktop and the "Unmapped" figure
// that agrees with the list it filters.
import { describe, expect, test } from "bun:test";
import { reactive } from "vue";
import { METHODS, create_api, error_of } from "../../public/js/billing/api.js";
import { customer_view, default_customer } from "../../public/js/billing/customer_list.js";
import { entry_view } from "../../public/js/billing/entry_list.js";
import { kpi_figures } from "../../public/js/billing/kpi.js";
import { applies_to, mapping_part, mapping_request } from "../../public/js/billing/mapping_form.js";
import { error_text, refused_text } from "../../public/js/billing/refusals.js";
import { MAX_SELECTION, selection_key, selection_line } from "../../public/js/billing/selection_total.js";
import { create_store } from "../../public/js/billing/store.js";
import { DEFAULT_NUMBERS } from "../../public/js/billing/format.js";

const WEBSITE = { kind: "Project", kimai_id: 7, kimai_name: "Website" };
const LEFT_OUT = {
	reference: "TS-0001",
	begin: "2026-11-03T08:00",
	date: "2026-11-03",
	reason: "unmapped",
	missing: ["Project", "Activity"],
	missing_parts: [WEBSITE],
};
const ANSWER = {
	entries: [],
	left_out: [LEFT_OUT],
	missing_values: [{ ...WEBSITE, entries: 6 }],
};

describe("the mapping form names the Kimai value it maps", () => {
	test("a row keeps the parts the answer names by their Kimai id", () => {
		const [row] = entry_view(ANSWER).rows;
		expect(row.missing_parts).toEqual([WEBSITE]);
		expect(entry_view({ entries: [{ reference: "TS-0002", begin: "x" }] }).rows[0].missing_parts).toEqual([]);
		expect(entry_view({ left_out: [{ ...LEFT_OUT, missing_parts: undefined }] }).rows[0].missing_parts).toEqual([]);
	});

	test("the part takes its id and name from missing_parts and its count from missing_values", () => {
		const [row] = entry_view(ANSWER).rows;
		const part = mapping_part(row, "Project", ANSWER.missing_values);
		expect(part).toEqual({ kind: "Project", doctype: "Project", kimai_id: 7, kimai_name: "Website", entries: 6 });
		expect(mapping_request(part, "PROJ-0001")).toEqual({ ok: true, value: { kind: "Project", kimai_id: 7, target: "PROJ-0001" } });
		expect(applies_to(part)).toBe("Applies to Kimai project “Website”, 6 entries and future fetches.");
		expect(applies_to({ ...part, entries: 1 })).toBe("Applies to Kimai project “Website”, 1 entry and future fetches.");
	});

	test("a part missing_parts does not name stays closed: no id, nothing sent", () => {
		const [row] = entry_view(ANSWER).rows;
		const part = mapping_part(row, "Activity", ANSWER.missing_values);
		expect(part).toEqual({ kind: "Activity", doctype: "Activity Type", kimai_id: null, kimai_name: "", entries: 0 });
		expect(mapping_request(part, "Design").ok).toBe(false);
		expect(applies_to(part)).toBe("Applies to all entries of this Kimai activity and to future fetches.");
		// Without the count the sentence names the value without one.
		expect(mapping_part(row, "Project").entries).toBe(0);
		expect(applies_to(mapping_part(row, "Project"))).toBe("Applies to all entries of the Kimai project “Website” and to future fetches.");
	});
});

describe("the refusal code of a failed call", () => {
	const messages = JSON.stringify([JSON.stringify({ message: "<b>TS-0009</b> is on an invoice." })]);

	test("frappe.call's error callback gets the parsed body for a 417 and the code is passed on", () => {
		const body = { exc_type: "ValidationError", _server_messages: messages, refusal: "on_invoice", refused: { "TS-0009": "on_invoice" } };
		expect(error_of(body)).toEqual({
			message: "TS-0009 is on an invoice.",
			type: "ValidationError",
			refusal: "on_invoice",
			refused: { "TS-0009": "on_invoice" },
		});
	});

	test("an unhandled status hands over the xhr, whose body is read from responseJSON or responseText", () => {
		const body = { exc_type: "ValidationError", _server_messages: messages, refusal: "nothing_billable" };
		expect(error_of({ responseJSON: body, status: 409 }).refusal).toBe("nothing_billable");
		expect(error_of({ responseText: JSON.stringify(body), status: 409 }).refusal).toBe("nothing_billable");
		expect(error_of({ responseText: "<html>", status: 502 })).toEqual({
			message: "The server could not be reached. Try again.",
			type: null,
			refusal: null,
			refused: null,
		});
		expect(error_of(undefined).refusal).toBe(null);
		expect(error_of({ refusal: 3, refused: "x" })).toMatchObject({ refusal: null, refused: null });
	});

	test("the text is chosen by the code and falls back to the server's sentence", () => {
		expect(error_text({ message: "The customer has nothing to bill.", refusal: "nothing_billable" })).toBe(
			"Nothing in this period can be billed."
		);
		expect(error_text({ message: "Server sentence.", refusal: "a_new_code" })).toBe("Server sentence.");
		expect(error_text({ message: "", refused: { "TS-0009": "on_invoice", "TS-0010": "gone" } })).toBe(
			"Something went wrong. Try again. TS-0009: An entry is on an invoice already. TS-0010: gone"
		);
		expect(refused_text(null)).toBe("");
	});

	test("the store says a refused change and a refused draft by their code", async () => {
		const refusal = { ok: false, error: { message: "Sentence of the server.", type: "ValidationError", refusal: "no_rate" } };
		const store = create_store({ reactive, api: { create_draft: async () => refusal, preview: async () => ({ ok: true, value: null }) }, settings: {} });
		store.state.route = { ...store.state.route, customer: "Muster GmbH", period: { month: "2026-11" } };
		expect(await store.create_draft()).toBe(false);
		expect(store.state.draft).toMatchObject({ state: "error", refusal: "no_rate", message: "Some entries have no rate in ERPNext." });
		expect(store.state.announcement).toBe("Some entries have no rate in ERPNext.");
	});
});

describe("the sum of a selection", () => {
	test("selection_total is a GET of the contract with the timesheets and the rule", () => {
		expect(METHODS.selection_total).toEqual({ verb: "GET", args: ["timesheets", "rule"] });
		const calls = [];
		const api = create_api({ call: (options) => calls.push(options) });
		api.selection_total({ timesheets: ["TS-1", "TS-2"], rule: "quarter_hour" });
		expect(calls[0]).toMatchObject({
			method: "stempelwerk.api.selection_total",
			type: "GET",
			args: { timesheets: '["TS-1","TS-2"]', rule: "quarter_hour" },
		});
	});

	test("a selection is asked only when it is not empty and within the limit", () => {
		expect(MAX_SELECTION).toBe(200);
		expect(selection_key([], "none")).toBe(null);
		expect(selection_key(null, "none")).toBe(null);
		expect(selection_key(["TS-2", "TS-1"], "none")).toBe(selection_key(["TS-1", "TS-2"], "none"));
		expect(selection_key(["TS-1"], "none")).not.toBe(selection_key(["TS-1"], "quarter_hour"));
		const many = Array.from({ length: 201 }, (_, index) => `TS-${index}`);
		expect(selection_key(many, "none")).toBe(null);
	});

	test("the line shows the server's texts only for the answer of the current selection", () => {
		const key = selection_key(["TS-1", "TS-2"], "none");
		const total = { key, value: { entries: 2, billed_text: "3:45", recorded_text: "3:40" } };
		expect(selection_line(2, total, key)).toBe("2 selected · 3:45");
		expect(selection_line(2, { key, value: null }, key)).toBe("2 selected");
		expect(selection_line(3, total, "other")).toBe("3 selected");
		expect(selection_line(2, null, key)).toBe("2 selected");
	});

	test("the store asks once per selection; an older or failed answer shows nothing", async () => {
		const answers = [];
		const api = {
			selection_total: (values) => new Promise((resolve) => answers.push({ values, resolve })),
		};
		const store = create_store({ reactive, api, settings: {} });
		expect(await store.load_selection_total()).toBe(null);
		expect(store.state.selection_total).toBe(null);

		store.select({ selection: ["TS-1"], anchor: "TS-1" });
		const first = store.load_selection_total();
		expect(store.state.selection_total).toEqual({ key: selection_key(["TS-1"], store.state.route.rule), value: null });
		// The same selection asked again while its answer is on the way sends nothing new.
		store.load_selection_total();
		expect(answers.length).toBe(1);

		store.select({ selection: ["TS-1", "TS-2"], anchor: "TS-1" });
		const second = store.load_selection_total();
		answers[0].resolve({ ok: true, value: { entries: 1, billed_text: "1:00" } });
		await first;
		expect(store.state.selection_total.value).toBe(null);
		answers[1].resolve({ ok: true, value: { entries: 2, billed_text: "2:00" } });
		await second;
		expect(store.state.selection_total.value).toEqual({ entries: 2, billed_text: "2:00" });

		store.select({ selection: ["TS-3"], anchor: "TS-3" });
		const failed = store.load_selection_total();
		answers[2].resolve({ ok: false, error: { message: "No." } });
		await failed;
		expect(store.state.selection_total.value).toBe(null);

		store.select({ selection: ["TS-4"], anchor: "TS-4" });
		const stale = store.load_selection_total();
		answers[3].resolve({ ok: false, stale: true });
		await stale;
		expect(store.state.selection_total.value).toBe(null);
	});
});

const OVERVIEW = {
	customers: [
		{ customer: "Alpha AG", status: "blocked", counts: { entries: 2, unmapped: 2 } },
		{ customer: "Beta GmbH", status: "ready", counts: { entries: 1 } },
		{ customer: "Gamma KG", status: "ready", counts: { entries: 3 } },
		{ customer: "Delta e.K.", status: "blocked", counts: { entries: 2, no_rate: 1 } },
	],
	unassigned: { entries: 3 },
	totals: { unmapped: 5, customers: {} },
};

describe("the first ready customer on the desktop", () => {
	test("is chosen only on the desktop and only when the route names none", () => {
		const route = { customer: null, filter: "all" };
		expect(default_customer(OVERVIEW, route, "desktop")).toBe("Beta GmbH");
		expect(default_customer(OVERVIEW, route, "tablet")).toBe(null);
		expect(default_customer(OVERVIEW, route, "mobile")).toBe(null);
		expect(default_customer(OVERVIEW, { ...route, customer: "Gamma KG" }, "desktop")).toBe(null);
		expect(default_customer({ customers: [OVERVIEW.customers[0]] }, route, "desktop")).toBe(null);
		expect(default_customer(OVERVIEW, { ...route, filter: "blocked" }, "desktop")).toBe(null);
	});

	test("the store opens it once, without a new history entry", async () => {
		const routes = [];
		const api = {
			overview: async () => ({ ok: true, value: { ...OVERVIEW, period: { month: "2026-11" } } }),
			fetch_status: async () => ({ ok: true, value: null }),
			setup_status: async () => ({ ok: true, value: null }),
			entries: async () => ({ ok: true, value: ANSWER }),
		};
		const settings = { load: async () => ({}), save: async () => true };
		const store = create_store({ reactive, api, settings, write_route: (query, mode) => routes.push([query, mode]) });
		expect(await store.open_default_customer("desktop")).toBe(false);
		await store.start("period=2026-11");
		expect(await store.open_default_customer(null)).toBe(false);
		expect(await store.open_default_customer("desktop")).toBe(true);
		expect(store.state.route.customer).toBe("Beta GmbH");
		expect(routes.at(-1)[0]).toContain("customer=Beta+GmbH");
		expect(routes.at(-1)[1]).toBe("replace");
		store.state.route = { ...store.state.route, customer: null };
		expect(await store.open_default_customer("desktop")).toBe(false);
	});

	test("on mobile the list stays the first level", async () => {
		const api = {
			overview: async () => ({ ok: true, value: OVERVIEW }),
			fetch_status: async () => ({ ok: true, value: null }),
			setup_status: async () => ({ ok: true, value: null }),
		};
		const store = create_store({ reactive, api, settings: { load: async () => ({}) } });
		await store.start("period=2026-11");
		expect(await store.open_default_customer("mobile")).toBe(false);
		expect(store.state.route.customer).toBe(null);
	});
});

describe("the figure Unmapped agrees with the list it filters", () => {
	test("its filter shows the pinned row and every customer with unmapped entries", () => {
		const figure = kpi_figures(OVERVIEW, "all", DEFAULT_NUMBERS).find((each) => each.key === "unmapped");
		expect(figure).toMatchObject({ value: "5", filter: "unassigned" });
		const view = customer_view(OVERVIEW, { filter: figure.filter });
		expect(view.pinned.entries).toBe(3);
		expect(view.rows.map((row) => row.customer)).toEqual(["Alpha AG"]);
		const shown = view.pinned.entries + view.rows.reduce((sum, row) => sum + row.counts.unmapped, 0);
		expect(shown).toBe(5);
		expect(view.chips.find((chip) => chip.filter === "unassigned").count).toBe(5);
		expect(view.matches).toBe(2);
	});

	test("without unassigned entries the filter still shows the customers that miss a mapping", () => {
		const overview = { ...OVERVIEW, unassigned: { entries: 0 }, totals: { unmapped: 2 } };
		const view = customer_view(overview, { filter: "unassigned" });
		expect(view.pinned).toBe(null);
		expect(view.rows.map((row) => row.customer)).toEqual(["Alpha AG"]);
		expect(view.chips.find((chip) => chip.filter === "unassigned").count).toBe(2);
	});
});
