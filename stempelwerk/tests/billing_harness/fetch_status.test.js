import { describe, expect, test } from "bun:test";
import { FETCH_LOG_ROUTE, fetch_line } from "../../public/js/billing/fetch_status.js";

const relative = (time) => `at ${time}`;
const RUN = {
	name: "KFL-0007",
	started: "2026-12-02 08:00:00",
	finished: "2026-12-02 08:01:10",
	status: "success",
	counts: { read: 214, created: 48, unmapped: 0, refused: 0, not_saved: 0 },
	error: null,
};

function line(state) {
	return fetch_line({ fetch: RUN, fetching: false, fetch_error: null, ...state }, relative);
}

describe("the fetch status line", () => {
	test("a finished run: when, what was read, green with nothing unmapped", () => {
		expect(line({})).toEqual({
			state: "done",
			indicator: "green",
			text: "Fetched at 2026-12-02 08:01:10 · 214 read",
			details: true,
			retry: false,
		});
	});

	test("unmapped entries and refused ones are counted and turn it orange", () => {
		const unmapped = line({ fetch: { ...RUN, counts: { ...RUN.counts, unmapped: 3 } } });
		expect(unmapped.text).toBe("Fetched at 2026-12-02 08:01:10 · 214 read · 3 unmapped");
		expect(unmapped.indicator).toBe("orange");
		const partial = line({ fetch: { ...RUN, status: "partial", counts: { read: 5, refused: 1, not_saved: 2 } } });
		expect(partial.text).toBe("Fetched at 2026-12-02 08:01:10 · 5 read · 3 not saved");
		expect(partial.indicator).toBe("orange");
	});

	test("a run that read only the API token's own entries says so in orange, though it succeeded", () => {
		const own = line({ fetch: { ...RUN, counts: { ...RUN.counts, read: 6, users: 1, own_only: 6 } } });
		expect(own).toEqual({
			state: "done",
			indicator: "orange",
			text: "Fetched at 2026-12-02 08:01:10 · 6 read · only the API token's own entries",
			details: true,
			retry: false,
		});
		// One user alone is no warning: the token may well see everyone, and the team is one person.
		expect(line({ fetch: { ...RUN, counts: { ...RUN.counts, users: 1, own_only: 0 } } }).indicator).toBe("green");
	});

	test("missing counts are read as zero", () => {
		expect(line({ fetch: { ...RUN, counts: null } }).text).toBe("Fetched at 2026-12-02 08:01:10 · 0 read");
	});

	test("a failed run names its error, offers the log and a retry", () => {
		const failed = line({ fetch: { ...RUN, status: "failed", error: { code: "auth", message: "Kimai refused the token." } } });
		expect(failed).toEqual({
			state: "failed",
			indicator: "red",
			text: "The last fetch failed: Kimai refused the token.",
			details: true,
			retry: true,
		});
		const silent = line({ fetch: { ...RUN, status: "failed", error: null } });
		expect(silent.text).toBe("The last fetch failed.");
	});

	test("a status the page does not know is shown as failed, never as fine", () => {
		expect(line({ fetch: { ...RUN, status: "odd" } })).toMatchObject({ state: "failed", indicator: "red" });
	});

	test("a run without an end is running", () => {
		expect(line({ fetch: { ...RUN, finished: null } })).toMatchObject({
			state: "running",
			indicator: "blue",
			text: "A fetch from Kimai is running, started at 2026-12-02 08:00:00.",
		});
	});

	test("the page's own fetch is running", () => {
		expect(line({ fetching: true })).toEqual({
			state: "running",
			indicator: "blue",
			text: "Fetching from Kimai…",
			details: false,
			retry: false,
		});
	});

	test("an error of the request comes before an older run", () => {
		expect(line({ fetch_error: "The server did not answer." })).toEqual({
			state: "failed",
			indicator: "red",
			text: "The server did not answer.",
			details: false,
			retry: true,
		});
	});

	test("never fetched, and not known yet", () => {
		expect(line({ fetch: null })).toMatchObject({ state: "never", indicator: "gray", details: false });
		expect(line({ fetch: null }).text).toBe("Nothing has been fetched from Kimai yet.");
		expect(line({ fetch: undefined })).toMatchObject({ state: "unknown", indicator: "gray" });
		expect(line({ fetch: undefined }).text).toBe("The state of the fetch is not known yet.");
	});

	test("the log is the list of fetch runs in the desk", () => {
		expect(FETCH_LOG_ROUTE).toBe("/app/kimai-fetch-log");
	});
});
