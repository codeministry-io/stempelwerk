import { afterAll, beforeAll, describe, expect, test } from "bun:test";
import CustomerList from "../../public/js/billing/components/CustomerList.vue";
import FetchStatus from "../../public/js/billing/components/FetchStatus.vue";
import PeriodPicker from "../../public/js/billing/components/PeriodPicker.vue";
import { fake_store, render } from "./render.js";

// The desk's site date and moment, as far as the components read them; nothing else of the desk is there, so
// the numbers fall back to the plain format and the date fields to none.
beforeAll(() => {
	globalThis.frappe = { datetime: { system_datetime: () => "2026-12-02 10:15:00" } };
	globalThis.moment = (month) => ({ format: () => `Month ${month}` });
});
afterAll(() => {
	delete globalThis.frappe;
	delete globalThis.moment;
});

const count = (html, pattern) => (html.match(pattern) || []).length;

describe("PeriodPicker", () => {
	test("real buttons with labels around the month shown, the list closed", async () => {
		const html = await render(PeriodPicker, { props: { layout: "desktop" } });
		expect(html).toContain('aria-label="Previous month"');
		expect(html).toContain('aria-label="Next month"');
		expect(count(html, /<button type="button"/g)).toBeGreaterThanOrEqual(3);
		expect(html).toMatch(/aria-haspopup="dialog" aria-expanded="false"[^>]*>Month 2026-11</);
		expect(html).toMatch(/role="dialog"[^>]*style="display:none;"/);
	});

	test("a popover from 768 pixels with the months and the custom range", async () => {
		const html = await render(PeriodPicker, { props: { layout: "tablet" } });
		expect(html).toContain('aria-label="Choose a period"');
		expect(html).not.toContain('aria-modal="true"');
		expect(html).toContain("stempelwerk-billing__period-popover");
		expect(count(html, /aria-pressed="true"/g)).toBe(1);
		expect(html).toMatch(/aria-pressed="true"[^>]*>Month 2026-11</);
		expect(count(html, /aria-pressed="false"/g)).toBe(11);
		expect(html).toContain("Custom range");
		expect(html).toContain(">Apply<");
	});

	test("a modal bottom sheet below 768 pixels", async () => {
		const html = await render(PeriodPicker, { props: { layout: "mobile" } });
		expect(html).toContain('aria-modal="true"');
		expect(html).toContain("stempelwerk-billing__period-sheet");
	});

	test("a custom range is shown with its dates and steps by periods", async () => {
		const store = fake_store({ route: { period: { first: "2026-11-03", last: "2026-11-20" }, filter: "all" } });
		const html = await render(PeriodPicker, { store, props: { layout: "desktop" } });
		expect(html).toContain("2026-11-03 to 2026-11-20");
		expect(html).toContain('aria-label="Previous period"');
		expect(count(html, /aria-pressed="true"/g)).toBe(0);
	});
});

describe("FetchStatus", () => {
	const RUN = {
		name: "KFL-0001",
		started: "2026-12-02 08:00:00",
		finished: "2026-12-02 08:01:00",
		status: "success",
		counts: { read: 12, unmapped: 3 },
		error: null,
	};

	test("the last run with its counts, colour and text, details and the fetch button", async () => {
		const html = await render(FetchStatus, { store: fake_store({ fetch: RUN }), props: { layout: "tablet" } });
		expect(html).toMatch(/class="indicator orange[^"]*"[^>]*>Fetched 2026-12-02 08:01:00 · 12 read · 3 unmapped</);
		expect(html).toContain('href="/app/kimai-fetch-log"');
		expect(html).toContain(">Details<");
		expect(html).toMatch(/<button type="button" class="btn btn-default btn-sm[^"]*"[^>]*>.*Fetch now/s);
		expect(html).not.toContain("disabled");
		expect(html).not.toContain(">Retry<");
	});

	test("while fetching: the spinner, the text and the button disabled", async () => {
		const html = await render(FetchStatus, { store: fake_store({ fetch: RUN, fetching: true }), props: { layout: "desktop" } });
		expect(html).toContain("Fetching from Kimai…");
		expect(html).toContain("stempelwerk-billing__spinner");
		expect(html).toMatch(/<button[^>]*disabled[^>]*aria-busy="true"/);
		expect(html).toContain("indicator-pill blue");
	});

	test("a failed run in red with its message, the log and a retry", async () => {
		const failed = { ...RUN, status: "failed", error: { code: "auth", message: "Kimai refused the token." } };
		const html = await render(FetchStatus, { store: fake_store({ fetch: failed }), props: { layout: "mobile" } });
		expect(html).toContain("The last fetch failed: Kimai refused the token.");
		expect(html).toMatch(/class="indicator red/);
		expect(html).toContain(">Retry<");
		expect(html).toContain(">Details<");
	});

	test("never fetched: the text, no log", async () => {
		const html = await render(FetchStatus, { store: fake_store({ fetch: null }), props: { layout: "desktop" } });
		expect(html).toContain("Nothing has been fetched from Kimai yet.");
		expect(html).not.toContain(">Details<");
	});
});

describe("CustomerList", () => {
	const row = (customer, status, counts = {}) => ({
		customer,
		status,
		amount: "1250.5",
		duration: { billed_hours_display: "12.5" },
		counts: { entries: 18, ...counts },
	});
	const OVERVIEW = {
		customers: [
			row("Alpha AG", "ready"),
			row("Beta GmbH", "nothing_open", { entries: 1 }),
			row("Gamma KG", "blocked", { unmapped: 3 }),
		],
		unassigned: { entries: 4, recorded_text: "2:30", recorded_hours_display: "2.50" },
	};

	function list(state = {}, layout = "desktop") {
		return render(CustomerList, { store: fake_store({ overview: OVERVIEW, ...state }), props: { layout } });
	}

	test("a listbox: the unmapped entry pinned, blocked before ready, with status as text and colour", async () => {
		const html = await list();
		expect(html).toContain('role="listbox"');
		expect(html).toContain('aria-label="Customers"');
		const order = ["Unmapped", "Gamma KG", "Alpha AG"].map((name) => html.indexOf(`>${name}<`));
		expect(order.every((at) => at >= 0)).toBe(true);
		expect([...order].sort((a, b) => a - b)).toEqual(order);
		expect(html).toContain("4 entries without a customer");
		expect(html).toMatch(/class="indicator orange"[^>]*>Blocked: 3 unmapped</);
		expect(html).toMatch(/class="indicator green"[^>]*>Ready</);
		expect(html).toContain("12.50 h · 18 entries");
		expect(html).toContain("1,250.50");
	});

	test("one tab stop: the selected customer, marked as selected", async () => {
		const html = await list({ route: { period: { month: "2026-11" }, customer: "Alpha AG", filter: "all" } });
		expect(count(html, /role="option"/g)).toBe(3);
		expect(count(html, /tabindex="0"/g)).toBe(1);
		expect(html).toMatch(/role="option" aria-selected="true" tabindex="0"[^>]*>.*?Alpha AG/s);
		expect(count(html, /aria-selected="true"/g)).toBe(1);
	});

	test("nothing open is a collapsed group with its count, opened by its filter", async () => {
		const closed = await list();
		expect(closed).toMatch(/aria-expanded="false"[^>]*>Nothing open \(1\)</);
		expect(closed).not.toContain(">Beta GmbH<");
		const open = await list({ route: { period: { month: "2026-11" }, customer: null, filter: "nothing_open" } });
		expect(open).toMatch(/aria-expanded="true"/);
		expect(open).toContain(">Beta GmbH<");
		expect(open).toContain("1 entry");
	});

	test("the filter field and the chips with counts, the active one pressed", async () => {
		const html = await list({ route: { period: { month: "2026-11" }, customer: null, filter: "blocked" } });
		expect(html).toContain('type="search"');
		expect(html).toContain('aria-label="Filter customers"');
		expect(html).toMatch(/aria-pressed="true"[^>]*>.*?Blocked.*?1/s);
		expect(count(html, /aria-pressed=/g)).toBe(5);
		expect(html).not.toContain(">Alpha AG<");
	});

	test("skeleton rows while loading, the empty state when nothing matches", async () => {
		const loading = await list({ loading: true });
		expect(loading).toContain('aria-busy="true"');
		expect(count(loading, /stempelwerk-billing__customer-skeleton"/g)).toBe(5);
		const empty = await list({ overview: { customers: [], unassigned: { entries: 0 } } });
		expect(empty).toContain("No customer matches the filter.");
		expect(empty).toContain(">Show all<");
	});
});
