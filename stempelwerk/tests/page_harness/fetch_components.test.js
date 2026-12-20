import { describe, expect, test } from "bun:test";
import Import from "../../public/js/import/Import.vue";
import EntryList from "../../public/js/import/components/EntryList.vue";
import FetchStatus from "../../public/js/import/components/FetchStatus.vue";
import { LAST_RUN, LIST, OVERVIEW, OVERVIEW_WITHOUT_MARK, SETUP_READY } from "./fixtures.js";
import { count_of, fake_store, render, text_of } from "./render.js";

const LAYOUTS = ["mobile", "tablet", "desktop"];

function status(layout, state = {}) {
	return render(FetchStatus, { store: fake_store({ overview: OVERVIEW, fetch: LAST_RUN, fetch_mark: true, ...state }), props: { layout } });
}

describe("FetchStatus", () => {
	test.each(LAYOUTS.map((layout) => [layout]))("at the %p width: the last fetch with its pending marks, the way to the log and one action", async (layout) => {
		const html = await status(layout);
		const text = text_of(html);
		expect(text).toContain("214 read");
		expect(text).toContain("3 unmapped");
		expect(text).toContain("2 marks pending");
		expect(text).toContain("Details");
		expect(html).toContain('href="/desk/kimai-fetch-log/FETCH-2026-00012"');
		expect(count_of(html, "<button")).toBe(1);
		expect(text).toContain("Fetch now");
		expect(html).toContain("orange");
		expect(html).not.toContain('aria-live');
	});

	test.each(LAYOUTS.map((layout) => [layout]))("at the %p width: no way to the log for a user who cannot read it", async (layout) => {
		const html = await status(layout, { can_read_fetch_log: false });
		const text = text_of(html);
		expect(text).toContain("214 read");
		expect(text).not.toContain("Details");
		expect(html).not.toContain("kimai-fetch-log");
		expect(html).not.toContain("<a ");
		expect(count_of(html, "<button")).toBe(1);
	});

	test("from 1200 pixels the status is a pill in one line and the action a small primary button", async () => {
		const html = await status("desktop");
		expect(html).toContain("indicator-pill orange");
		// Where the pill has no room for all of it, its words are cut and the title says them whole.
		const words = "214 read";
		expect(html).toMatch(new RegExp(`<p[^>]*title="[^"]*${words}`));
		expect(html).toMatch(new RegExp(`indicator-pill[^>]*>(<!--.*?-->)*<span class="stempelwerk-import__fetch-words">[^<]*${words}`));
		expect(html).toContain("btn btn-primary btn-sm");
	});

	test("from 768 pixels the action is a primary button with its text", async () => {
		const html = await status("tablet");
		expect(html).toContain("btn btn-primary");
		expect(html).not.toContain("indicator-pill");
		expect(html).not.toContain("stempelwerk-import__fetch-label--hidden");
	});

	test("below 768 pixels the action is the symbol alone, its name kept for a screen reader, and the counts stand in a second line", async () => {
		const html = await status("mobile");
		expect(html).toContain("stempelwerk-import__fetch-label--hidden");
		expect(html).toContain("stempelwerk-import__fetch-counts");
		expect(html).toContain("<svg");
	});

	test.each(LAYOUTS.map((layout) => [layout]))("at the %p width no counter of the mark while the export mark is off", async (layout) => {
		const text = text_of(await status(layout, { fetch_mark: false, overview: OVERVIEW_WITHOUT_MARK }));
		expect(text).not.toContain("mark");
		expect(text).toContain("214 read");
	});

	test("before the state of the fetch says so, the overview decides whether the mark is shown", async () => {
		expect(text_of(await status("desktop", { fetch_mark: null, overview: OVERVIEW_WITHOUT_MARK }))).not.toContain("marks pending");
		expect(text_of(await status("desktop", { fetch_mark: null }))).toContain("marks pending");
	});

	test("a fetch under way is blue, the action busy and not offered twice", async () => {
		for (const layout of LAYOUTS) {
			const html = await status(layout, { fetching: true });
			expect(text_of(html)).toContain("Fetching from Kimai…");
			expect(html).toContain("blue");
			expect(html).toMatch(/<button[^>]*disabled/);
			expect(html).toContain('aria-busy="true"');
			expect(text_of(html)).not.toContain("Details");
		}
	});

	test("a failure is red and offers to try again beside the action", async () => {
		for (const layout of LAYOUTS) {
			const html = await status(layout, { fetch_error: "The fetch is switched off." });
			expect(text_of(html)).toContain("The fetch is switched off.");
			expect(html).toContain("red");
			expect(text_of(html)).toContain("Retry");
			expect(count_of(html, "<button")).toBe(2);
		}
	});

	test("the retry of a failed fetch fetches; the retry of a state that could not be read reads it again", async () => {
		const failed = await status("desktop", { fetch_error: "The fetch is switched off." });
		expect(failed).toMatch(/<button[^>]*data-retry="fetch"[^>]*>Retry/);
		const unread = await status("desktop", { fetch: undefined, fetch_read_error: "Lost." });
		expect(text_of(unread)).toContain("The state of the fetch could not be read: Lost.");
		expect(unread).toMatch(/<button[^>]*data-retry="read"[^>]*>Retry/);
		expect(unread).not.toContain('data-retry="fetch"');
	});

	test("never fetched is a gray line without details", async () => {
		const html = await status("mobile", { fetch: null });
		expect(text_of(html)).toContain("Nothing has been fetched from Kimai yet.");
		expect(html).toContain("gray");
		expect(text_of(html)).not.toContain("Details");
	});

	test("the action is described by the line beside it", async () => {
		const html = await status("tablet");
		expect(html).toContain('id="stempelwerk-import-fetch-line"');
		expect(html).toContain('aria-describedby="stempelwerk-import-fetch-line"');
	});
});

describe("the fetch on the page", () => {
	test.each(LAYOUTS.map((layout) => [layout]))("at the %p width the shell shows the status once, and the result goes to the one live region", async (layout) => {
		const store = fake_store({ overview: OVERVIEW, list: LIST, setup: SETUP_READY, fetch: LAST_RUN, fetch_mark: true, announcement: "The fetch has finished." });
		const html = await render(Import, { store, props: { initial_layout: layout } });
		expect(count_of(html, 'id="stempelwerk-import-fetch-line"')).toBe(1);
		expect(count_of(html, "aria-live=")).toBe(1);
		expect(html).not.toContain("toast");
		expect(html).toMatch(/aria-live="polite"[^>]*>\s*The fetch has finished\./);
	});

	test.each(LAYOUTS.map((layout) => [layout]))("at the %p width a row a fetch brought is marked as new", async (layout) => {
		const html = await render(EntryList, { store: fake_store({ overview: OVERVIEW, list: LIST, fresh: ["TS-2026-00047"] }), props: { layout } });
		expect(count_of(html, "stempelwerk-import__entry--fresh")).toBe(1);
		expect(html).toMatch(/stempelwerk-import__entry--fresh[^>]*data-key="TS-2026-00047"/);
		const calm = await render(EntryList, { store: fake_store({ overview: OVERVIEW, list: LIST }), props: { layout } });
		expect(calm).not.toContain("stempelwerk-import__entry--fresh");
	});
});
