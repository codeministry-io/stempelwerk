import { afterAll, beforeAll, describe, expect, test } from "bun:test";
import EntryList from "../../public/js/billing/components/EntryList.vue";
import EntryRow from "../../public/js/billing/components/EntryRow.vue";
import ExcludeForm from "../../public/js/billing/components/ExcludeForm.vue";
import InvoicePreview from "../../public/js/billing/components/InvoicePreview.vue";
import MappingForm from "../../public/js/billing/components/MappingForm.vue";
import OptionsBar from "../../public/js/billing/components/OptionsBar.vue";
import SummaryBar from "../../public/js/billing/components/SummaryBar.vue";
import { entry_view } from "../../public/js/billing/entry_list.js";
import { fake_store, render } from "./render.js";

// The entry list, its forms, the options, the preview and the summary bar rendered in the states that matter.
// What a click or a key does is decided in the pure modules and tested there; what only a browser shows (focus,
// the desk's Link control, the sheet's position) is checked in one.
beforeAll(() => {
	globalThis.frappe = { datetime: { system_datetime: () => "2026-12-02 10:15:00" } };
});
afterAll(() => {
	delete globalThis.frappe;
});

const count = (html, pattern) => (html.match(pattern) || []).length;
const duration = (recorded_text, billed_text, difference, difference_text) => ({ difference, recorded_text, billed_text, difference_text });
const READY = {
	reference: "TS-0002",
	begin: "2026-11-04T09:00:00+01:00",
	date: "2026-11-04",
	person: "M. Keller",
	project: "Website",
	activity: "Design",
	description: "Start page",
	duration: duration("1:08", "1:15", 420, "+0:07"),
};
const UNMAPPED = { ...READY, reference: "TS-0001", begin: "2026-11-03T09:00:00+01:00", date: "2026-11-03", project: "", reason: "unmapped", missing: ["Project"] };
const EXCLUDED = { ...READY, reference: "TS-0003", begin: "2026-11-05T09:00:00+01:00", date: "2026-11-05", reason: "excluded", exclusion_reason: "Goodwill" };
const ENTRIES = { entries: [READY], left_out: [UNMAPPED, EXCLUDED] };
const ROUTE = { period: { month: "2026-11" }, customer: "Muster GmbH", tab: "entries", filter: "all", rule: "15", grouping: "project" };
const PREVIEW = {
	status: "ready",
	lines: [{ description: "Website", rate: "100.00", quantity_display: "12.50", amount: "1250.00", date: null }],
	total: "1250.00",
	totals: { billed_hours_display: "12.50", recorded_hours_display: "12.00", difference_hours_display: "0.50", difference: 1800 },
	counts: { billed: 6, left_out: 0 },
};

function store_with(state) {
	return fake_store({ route: ROUTE, entries: ENTRIES, preview: null, customer_error: null, selection: [], anchor: null, form: null, changing: false, change_error: null, draft: null, ...state });
}

describe("EntryRow", () => {
	test("a row shows the day, the person, the durations with the difference and a labelled menu, no hover action", async () => {
		const [, row] = entry_view(ENTRIES).rows;
		const html = await render(EntryRow, { props: { row, selected: true, focusable: true } });
		expect(html).toContain('role="row"');
		expect(html).toContain('aria-selected="true"');
		expect(html).toContain('tabindex="0"');
		expect(html).toContain('role="checkbox"');
		expect(html).toContain('aria-checked="true"');
		expect(html).toContain("Wed 04.11. · M. Keller");
		expect(html).toContain(">1:15<");
		expect(html).toContain("1:08 (+0:07)");
		expect(html).toContain('aria-haspopup="menu"');
		expect(html).toContain('aria-label="More actions for the entry of Wed 04.11. Start page"');
		expect(html).toMatch(/role="menu"[^>]*style="display:none;"/);
		expect(html).toContain("Exclude…");
		expect(html).not.toContain("hover");
	});

	test("an unmapped row has its edge class, the missing part as text and Map", async () => {
		const [row] = entry_view(ENTRIES).rows;
		const html = await render(EntryRow, { props: { row } });
		expect(html).toContain("stempelwerk-billing__entry--unmapped");
		expect(html).toContain("Project missing");
		expect(count(html, />Map</g)).toBe(2);
		expect(html).toContain('tabindex="-1"');
	});

	test("an excluded row shows its reason and Take back in", async () => {
		const [row] = entry_view(ENTRIES).excluded;
		const html = await render(EntryRow, { props: { row } });
		expect(html).toContain("Excluded: Goodwill");
		expect(html).toContain("Take back in");
		expect(html).not.toContain('aria-haspopup="menu"');
	});
});

describe("EntryList", () => {
	test("a grid with the banner, the tri-state header, the rows and the collapsed excluded group", async () => {
		const html = await render(EntryList, { store: store_with({}), props: { layout: "desktop" } });
		expect(html).toContain('role="grid"');
		expect(html).toContain('aria-multiselectable="true"');
		expect(html).toContain("1 entry unmapped – Project missing");
		expect(html).toContain("Go to the first");
		expect(html).toContain('aria-label="Select all entries"');
		expect(html).toContain('aria-checked="false"');
		expect(html).toContain("All (3)");
		expect(count(html, /role="row"/g)).toBe(3);
		expect(html).toContain('aria-expanded="false"');
		expect(html).toContain("Excluded (1)");
		expect(html).toMatch(/id="stempelwerk-billing-excluded"[^>]*style="display:none;"/);
		// Only one row is in the tab order: the roving focus starts on the first.
		expect(count(html, /role="row"[^>]*tabindex="0"/g)).toBe(1);
		expect(html).toMatch(/role="dialog"[^>]*style="display:none;"/);
	});

	test("a selection turns the header into the action bar", async () => {
		const html = await render(EntryList, { store: store_with({ selection: ["TS-0001", "TS-0003"] }) });
		expect(html).toContain('role="toolbar"');
		expect(html).toContain("2 selected");
		expect(html).toContain("Exclude…");
		expect(html).toContain("Take back in");
		expect(html).toContain("Map…");
		expect(html).toContain('aria-label="Clear the selection"');
		expect(html).not.toContain("All (3)");
	});

	test("the header is mixed for a part and checked for all", async () => {
		const some = await render(EntryList, { store: store_with({ selection: ["TS-0002"] }) });
		expect(some).toContain("1 selected");
		const none = await render(EntryList, { store: store_with({ entries: { entries: [READY] }, selection: [] }) });
		expect(none).not.toContain("unmapped");
		expect(none).toContain('aria-checked="false"');
	});

	test("loading, failed and empty", async () => {
		expect(await render(EntryList, { store: store_with({ entries: null }) })).toContain("Loading the entries…");
		const failed = await render(EntryList, { store: store_with({ entries: null, customer_error: "The settings are incomplete." }) });
		expect(failed).toContain('role="alert"');
		expect(failed).toContain("Try again");
		expect(await render(EntryList, { store: store_with({ entries: { entries: [], left_out: [] } }) })).toContain(
			"This customer has no open entries in the period."
		);
	});

	test("entries the user may not see are a notice above the rows, and never read as an empty customer", async () => {
		const notice = "further entries of this customer are not visible to you";
		const only_hidden = await render(EntryList, { store: store_with({ entries: { entries: [], left_out: [], counts: { hidden: 2 } } }) });
		expect(only_hidden).toContain(`2 ${notice}`);
		expect(only_hidden).not.toContain("This customer has no open entries in the period.");
		const with_rows = await render(EntryList, { store: store_with({ entries: { entries: [READY], left_out: [], counts: { hidden: 3 } } }) });
		expect(with_rows).toContain(`3 ${notice}`);
		expect(with_rows.indexOf(notice)).toBeLessThan(with_rows.indexOf('role="grid"'));
		expect(await render(EntryList, { store: store_with({}) })).not.toContain(notice);
	});

	test("the mapping form opens below the row it maps", async () => {
		const html = await render(EntryList, { store: store_with({ form: { kind: "map", reference: "TS-0001", part: "Project" } }) });
		expect(html).toContain("Map the Kimai project");
		expect(html).toContain("Applies to all entries of this Kimai project and to future fetches.");
		expect(html.indexOf("Map the Kimai project")).toBeGreaterThan(html.indexOf("Project missing"));
		expect(html.indexOf("Map the Kimai project")).toBeLessThan(html.indexOf("Wed 04.11."));
	});
});

describe("ExcludeForm", () => {
	test("a dialog with the four reasons, the note and a confirm that waits for a reason", async () => {
		const html = await render(ExcludeForm, { store: store_with({ form: { kind: "exclude", references: ["TS-0001", "TS-0002"] } }), props: { layout: "desktop" } });
		expect(html).toContain('role="dialog"');
		expect(html).not.toContain('aria-modal="true"');
		expect(html).toContain("Exclude 2 entries");
		expect(count(html, /type="radio"/g)).toBe(4);
		for (const label of ["Goodwill", "Internal", "Later period", "Other"]) expect(html).toContain(label);
		expect(html).toContain("Note (optional)");
		expect(html).toMatch(/type="submit"[^>]*disabled/);
		expect(html).toContain('aria-describedby="stempelwerk-billing-exclude-why"');
		expect(html).toContain("Choose a reason.");
	});

	test("a modal sheet below 768 pixels, with the server's refusal", async () => {
		const html = await render(ExcludeForm, {
			store: store_with({ form: { kind: "exclude", references: ["TS-0001"] }, change_error: "Nothing was changed." }),
			props: { layout: "mobile" },
		});
		expect(html).toContain('aria-modal="true"');
		expect(html).toContain("stempelwerk-billing__sheet");
		expect(html).toContain("Exclude 1 entry");
		expect(html).toContain("Nothing was changed.");
	});
});

describe("MappingForm", () => {
	test("names the part, offers the other missing parts and says it cannot map without the Kimai id", async () => {
		const entries = { left_out: [{ ...UNMAPPED, missing: ["Project", "Activity"] }] };
		const html = await render(MappingForm, { store: store_with({ entries, form: { kind: "map", reference: "TS-0001", part: "Activity" } }) });
		expect(html).toContain("Map the Kimai activity");
		expect(html).toContain('aria-pressed="true"');
		expect(html).toContain("Project missing");
		expect(html).toMatch(/type="submit"[^>]*disabled/);
		expect(html).toContain("The server did not say which Kimai record this is");
	});

	test("with the Kimai id the scope sentence names it and only the target is missing", async () => {
		const entries = { left_out: [{ ...UNMAPPED, missing: [{ kind: "Project", kimai_id: 7, kimai_name: "Website" }] }] };
		const html = await render(MappingForm, { store: store_with({ entries, form: { kind: "map", reference: "TS-0001", part: "Project" } }), props: { layout: "mobile" } });
		expect(html).toContain("Applies to all entries of the Kimai project “Website” and to future fetches.");
		expect(html).toContain("Choose a value for Project.");
		expect(html).toContain('aria-modal="true"');
	});

	test("renders nothing for an entry it cannot find", async () => {
		const html = await render(MappingForm, { store: store_with({ form: { kind: "map", reference: "TS-9999", part: "Project" } }) });
		expect(html).not.toContain("<form");
	});
});

describe("OptionsBar", () => {
	test("rounding as a radio group with the current one checked, grouping as a select", async () => {
		const html = await render(OptionsBar, { store: store_with({}) });
		expect(html).toContain('role="radiogroup"');
		expect(count(html, /role="radio"/g)).toBe(3);
		expect(html).toMatch(/aria-checked="true" tabindex="0"[^>]*>15 min</);
		expect(html).toContain("<select");
		expect(html).toContain("Project and activity");
	});
});

describe("InvoicePreview", () => {
	test("a paper-like block with the lines, the net total, the rounding and the report", async () => {
		const html = await render(InvoicePreview, { store: store_with({ preview: PREVIEW }) });
		expect(html).toContain("<table");
		for (const text of ["Position", "Quantity", "Rate", "Amount", "Net total", "12.50 h", "1,250.00", "Muster GmbH", "2026-11"]) {
			expect(html).toContain(text);
		}
		expect(html).toContain("Rounding +0.50 h compared with 12.00 h recorded");
		expect(html).toContain("The activity report (PDF, 6 entries) is attached.");
	});

	test("loading, failed and empty", async () => {
		expect(await render(InvoicePreview, { store: store_with({}) })).toContain("Loading the preview…");
		expect(await render(InvoicePreview, { store: store_with({ customer_error: "No settings." }) })).toContain("No settings.");
		const empty = await render(InvoicePreview, { store: store_with({ preview: { ...PREVIEW, lines: [] }, route: { ...ROUTE, period: { first: "2026-11-03", last: "2026-11-20" } } }) });
		expect(empty).toContain("No line would be on the invoice.");
		expect(empty).toContain("2026-11-03 – 2026-11-20");
	});
});

describe("SummaryBar", () => {
	test("ready: the sums and an enabled Create draft", async () => {
		const html = await render(SummaryBar, { store: store_with({ preview: PREVIEW }) });
		expect(html).toContain("12.50 h");
		expect(html).toContain("+0.50 h rounding");
		expect(html).toContain("1,250.00");
		expect(html).toMatch(/<button type="button" class="btn btn-primary btn-sm stempelwerk-billing__create">/);
	});

	test("blocked: disabled, with the reason beside it by aria-describedby and the way to the first", async () => {
		const preview = { ...PREVIEW, status: "blocked", counts: { billed: 1, unmapped: 1 } };
		const html = await render(SummaryBar, { store: store_with({ preview }) });
		expect(html).toMatch(/disabled[^>]*aria-describedby="stempelwerk-billing-summary-reason"/);
		expect(html).toContain('id="stempelwerk-billing-summary-reason"');
		expect(html).toContain("1 entry is not mapped yet.");
		expect(html).toContain("Go to the first");
	});

	test("busy, refused and done", async () => {
		const busy = await render(SummaryBar, { store: store_with({ preview: PREVIEW, draft: { state: "busy", customer: "Muster GmbH" } }) });
		expect(busy).toContain("Creating the draft…");
		expect(busy).toMatch(/disabled/);
		const refused = await render(SummaryBar, {
			store: store_with({ preview: PREVIEW, draft: { state: "error", customer: "Muster GmbH", message: "No price list.", refusal: null } }),
		});
		expect(refused).toContain('role="alert"');
		expect(refused).toContain("No price list.");
		const done = await render(SummaryBar, {
			store: store_with({ preview: PREVIEW, draft: { state: "done", customer: "Muster GmbH", invoice: "ACC-SINV-2026-00001", report: "/files/report.pdf" } }),
		});
		// The whole sentence, read without the markup, and the invoice name in its own unbreakable piece.
		expect(done.replace(/<!--[\s\S]*?-->|<\/?span[^>]*>/g, "")).toContain("✓ Draft ACC-SINV-2026-00001 created.");
		expect(done).toContain('<span class="stempelwerk-billing__success-name">ACC-SINV-2026-00001</span>');
		expect(done).toContain('href="/app/sales-invoice/ACC-SINV-2026-00001"');
		expect(done).toContain("Open draft ACC-SINV-2026-00001");
		expect(done).toContain('href="/files/report.pdf"');
		expect(done).toContain("Activity report (PDF)");
	});

	test("waiting for the preview", async () => {
		const html = await render(SummaryBar, { store: store_with({}) });
		expect(html).toContain("Waiting for the preview…");
		expect(html).toMatch(/disabled/);
	});
});

// A stale entry, a freed Timesheet that no longer matches Kimai, and an entry of another company than the invoice:
// both are left out, the first never blocks and cannot be selected, the second blocks the draft.
describe("stale entries and entries of another company", () => {
	const STALE = { ...READY, reference: "TS-0004", begin: "2026-11-06T09:00:00+01:00", date: "2026-11-06", reason: "stale", stale: "gone" };
	const OTHER = { ...READY, reference: "TS-0005", begin: "2026-11-07T09:00:00+01:00", date: "2026-11-07", reason: "other_company" };

	test("a stale row reads as left out: its class, its sentence and a pill as text, no checkbox and no menu", async () => {
		const [row] = entry_view({ entries: [], left_out: [STALE] }).rows;
		const html = await render(EntryRow, { props: { row, focusable: true } });
		expect(html).toContain("stempelwerk-billing__entry--stale");
		expect(html).toContain("Not in Kimai any more — not billed.");
		expect(html).toMatch(/indicator-pill[^>]*>\s*Not billed\s*</);
		expect(html).not.toContain('role="checkbox"');
		expect(html).not.toContain("aria-selected");
		expect(html).not.toContain('aria-haspopup="menu"');
		expect(html).toContain('tabindex="0"');
	});

	test("an entry of another company keeps its checkbox and menu and says why it is left out", async () => {
		const [row] = entry_view({ entries: [], left_out: [OTHER] }).rows;
		const html = await render(EntryRow, { props: { row } });
		expect(html).toContain("stempelwerk-billing__entry--other_company");
		expect(html).toContain("Belongs to another company than the invoice — not billed.");
		expect(html).toContain('role="checkbox"');
		expect(html).toContain('aria-haspopup="menu"');
	});

	test("the header counts and selects only what can be selected; a list of stale entries alone has no header", async () => {
		const mixed = await render(EntryList, { store: store_with({ entries: { entries: [READY], left_out: [STALE] } }), props: { layout: "desktop" } });
		expect(mixed).toContain("All (1)");
		expect(mixed).toContain("Not in Kimai any more");
		const only = await render(EntryList, { store: store_with({ entries: { entries: [], left_out: [STALE] } }), props: { layout: "desktop" } });
		expect(only).toContain("Not in Kimai any more");
		expect(only).not.toContain("This customer has no open entries in the period.");
		expect(only).not.toContain('aria-label="Select all entries"');
	});

	test("the preview and the summary bar say why the total is lower than the list", async () => {
		const preview = { ...PREVIEW, counts: { billed: 6, left_out: 2, stale: 2 } };
		const note = "2 entries are not billed because they no longer match Kimai.";
		expect(await render(InvoicePreview, { store: store_with({ preview }) })).toContain(note);
		const bar = await render(SummaryBar, { store: store_with({ preview }) });
		expect(bar).toContain(note);
		expect(bar).not.toMatch(/stempelwerk-billing__create"[^>]*disabled/);
	});

	test("another company blocks the draft with its reason and the way to the first such entry", async () => {
		const preview = { ...PREVIEW, status: "blocked", counts: { billed: 6, left_out: 1, other_company: 1 } };
		const html = await render(SummaryBar, { store: store_with({ preview, entries: { entries: [READY], left_out: [OTHER] } }) });
		expect(html).toContain("1 entry belongs to another company than the invoice.");
		expect(html).toContain("Go to the first");
		expect(html).toMatch(/disabled/);
	});
});
