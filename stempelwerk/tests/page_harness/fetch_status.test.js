import { describe, expect, test } from "bun:test";
import { FETCH_LOG_ROUTE, details_href, fetch_announcement, fetch_line } from "../../public/js/import/fetch_status.js";
import contract from "./contract.json";
import { FETCH_STATUS, LAST_RUN } from "./fixtures.js";

const relative = (time) => `at ${time}`;
const WHEN = "Fetched at 2026-12-02 08:00:14";
const CLEAN = { ...LAST_RUN, status: "success", counts: { ...LAST_RUN.counts, unmapped: 0, export_pending: 0 } };

function line(state = {}) {
	return fetch_line({ fetch: CLEAN, fetching: false, fetch_error: null, export_mark: true, can_read_fetch_log: true, ...state }, relative);
}

function run(counts, extra = {}) {
	return { ...CLEAN, ...extra, counts: { ...CLEAN.counts, ...counts } };
}

describe("the way to the fetch log", () => {
	const FAILED = { ...CLEAN, status: "failed", error: { code: "network", message: "Kimai did not answer." } };
	const UNDER_WAY = { ...CLEAN, finished: null };

	test("a user who can read the log gets it for a finished, a failed and a running fetch", () => {
		for (const fetch of [CLEAN, FAILED, UNDER_WAY]) {
			expect(line({ fetch }).details).toBe(`${FETCH_LOG_ROUTE}/FETCH-2026-00012`);
		}
	});

	test("a user who cannot read the log gets no way to it, whatever the state of the fetch", () => {
		for (const fetch of [CLEAN, FAILED, UNDER_WAY]) {
			expect(line({ fetch, can_read_fetch_log: false }).details).toBeNull();
		}
	});

	test("without a word about the right there is no way to the log either", () => {
		expect(fetch_line({ fetch: CLEAN, fetching: false, fetch_error: null, export_mark: true }, relative).details).toBeNull();
	});

	test("the line says the same with and without the way to the log", () => {
		const { details, ...without } = line({ can_read_fetch_log: false });
		const { details: href, ...with_it } = line();
		expect(without).toEqual(with_it);
		expect([details, typeof href]).toEqual([null, "string"]);
	});
});

describe("the line of the last fetch", () => {
	test("a finished run with nothing open: when, what was read, green", () => {
		expect(line()).toEqual({
			state: "done",
			indicator: "green",
			headline: WHEN,
			counts: ["214 read"],
			text: `${WHEN} · 214 read`,
			details: `${FETCH_LOG_ROUTE}/FETCH-2026-00012`,
			retry: false,
			reread: false,
			busy: false,
		});
	});

	test("the run of the fixtures: unmapped entries and pending marks are counted and turn it orange", () => {
		const shown = line({ fetch: LAST_RUN });
		expect(shown.counts).toEqual(["214 read", "3 unmapped", "2 marks pending"]);
		expect(shown.text).toBe(`${WHEN} · 214 read · 3 unmapped · 2 marks pending`);
		expect(shown.indicator).toBe("orange");
	});

	test("one pending mark is written in the singular", () => {
		expect(line({ fetch: run({ export_pending: 1 }, { status: "partial" }) }).counts).toEqual(["214 read", "1 mark pending"]);
	});

	test("with the export mark switched off no counter of the mark is shown, whatever the run counted", () => {
		const shown = line({ fetch: run({ export_pending: 2, marked: 5, export_caught_up: 1 }), export_mark: false });
		expect(shown.text).not.toContain("mark");
		expect(shown.counts).toEqual(["214 read"]);
		expect(shown.indicator).toBe("green");
	});

	test("the counters of the mark are those the contract names", () => {
		expect(contract.keys.mark_counts).toContain("export_pending");
		for (const name of ["read", "unmapped", "refused", "not_saved", "export_pending", "own_only"]) expect(contract.keys.counts).toContain(name);
	});

	test("a user who may not read the fetch log gets only the counters of the line and no sentence of an error, and reads the same line", () => {
		const full = run({ unmapped: 3, refused: 1, not_saved: 2, export_pending: 2, own_only: 6 }, { status: "partial" });
		const counts = Object.fromEntries(contract.keys.line_counts.map((name) => [name, full.counts[name]]));
		const reduced = line({ fetch: { ...full, counts }, can_read_fetch_log: false });
		expect(reduced).toEqual(line({ fetch: full, can_read_fetch_log: false }));
		expect(reduced.counts).toHaveLength(5);
		const failed = { ...full, status: "failed", counts, error: { code: "unreachable", message: null } };
		expect(line({ fetch: failed, can_read_fetch_log: false })).toMatchObject({ state: "failed", text: "The last fetch failed.", details: null });
		expect(fetch_announcement({ last_run: failed })).toBe("The last fetch failed.");
		expect(contract.keys.error).toEqual(["code", "message"]);
	});

	test("entries that were refused or not saved are counted together", () => {
		const shown = line({ fetch: run({ refused: 1, not_saved: 2 }, { status: "partial" }) });
		expect(shown.counts).toEqual(["214 read", "3 not saved"]);
		expect(shown.indicator).toBe("orange");
	});

	test("a run that read only the API token's own entries says so in orange, though it succeeded", () => {
		const shown = line({ fetch: run({ own_only: 6 }) });
		expect(shown.counts).toEqual(["214 read", "only the API token's own entries"]);
		expect(shown.indicator).toBe("orange");
	});

	test("a partial run is never green, even when the page can name no reason", () => {
		expect(line({ fetch: run({}, { status: "partial" }) }).indicator).toBe("orange");
	});

	test("a run without counts reads as nothing read", () => {
		expect(line({ fetch: { ...CLEAN, counts: null } }).counts).toEqual(["0 read"]);
	});

	test("every way a run can end is one the line knows", () => {
		expect(contract.run_states).toEqual(["success", "partial", "failed"]);
	});
});

describe("a fetch under way", () => {
	test("is blue, says so, and offers neither details nor another try", () => {
		expect(line({ fetching: true })).toEqual({
			state: "running",
			indicator: "blue",
			headline: "Fetching from Kimai…",
			counts: [],
			text: "Fetching from Kimai…",
			details: null,
			retry: false,
			reread: false,
			busy: true,
		});
	});

	test("wins over a failure and over the run before", () => {
		expect(line({ fetching: true, fetch_error: "Lost." }).state).toBe("running");
		expect(line({ fetching: true, fetch: null }).state).toBe("running");
	});

	test("a run the log shows as not finished is under way as well", () => {
		const shown = line({ fetch: { ...CLEAN, finished: null } });
		expect(shown).toMatchObject({ state: "running", indicator: "blue", busy: true, details: `${FETCH_LOG_ROUTE}/FETCH-2026-00012` });
	});
});

describe("a fetch that failed", () => {
	test("a refused request is red with its sentence and can be tried again", () => {
		expect(line({ fetch_error: "The fetch is switched off." })).toMatchObject({
			state: "failed",
			indicator: "red",
			text: "The fetch is switched off.",
			counts: [],
			retry: true,
			details: null,
		});
	});

	test("a failed run names its reason, leads to the log and can be tried again", () => {
		const failed = { ...CLEAN, status: "failed", error: { code: "unreachable", message: "Kimai did not answer." } };
		expect(line({ fetch: failed })).toMatchObject({
			state: "failed",
			indicator: "red",
			text: "The last fetch failed: Kimai did not answer.",
			retry: true,
			details: `${FETCH_LOG_ROUTE}/FETCH-2026-00012`,
		});
		expect(line({ fetch: { ...failed, error: null } }).text).toBe("The last fetch failed.");
	});

	test("a status the page does not know is shown as a failure: it never looks fine by accident", () => {
		expect(line({ fetch: { ...CLEAN, status: "Success" } }).state).toBe("failed");
	});
});

describe("a state of the fetch that could not be read", () => {
	test("is told apart from a failed fetch: its retry reads the state again and starts no fetch", () => {
		expect(line({ fetch: undefined, fetch_read_error: "The server could not be reached. Try again." })).toMatchObject({
			state: "unread",
			indicator: "red",
			text: "The state of the fetch could not be read: The server could not be reached. Try again.",
			counts: [],
			retry: true,
			reread: true,
			details: null,
			busy: false,
		});
	});

	test("it stands before the last run the page knows, which may be old by now", () => {
		expect(line({ fetch_read_error: "Lost." })).toMatchObject({ state: "unread", reread: true });
	});

	test("a fetch under way and a fetch the server refused come first; their retry is a fetch", () => {
		expect(line({ fetching: true, fetch_read_error: "Lost." }).state).toBe("running");
		expect(line({ fetch_error: "The fetch is switched off.", fetch_read_error: "Lost." })).toMatchObject({ state: "failed", retry: true, reread: false });
		const failed = { ...CLEAN, status: "failed", error: { code: "unreachable", message: "Kimai did not answer." } };
		expect(line({ fetch: failed })).toMatchObject({ retry: true, reread: false });
		expect(line().reread).toBe(false);
	});
});

describe("before any fetch", () => {
	test("never fetched is a gray line", () => {
		expect(line({ fetch: null })).toMatchObject({ state: "never", indicator: "gray", text: "Nothing has been fetched from Kimai yet.", details: null, retry: false });
	});

	test("not read yet is a gray line too", () => {
		expect(line({ fetch: undefined })).toMatchObject({ state: "unknown", indicator: "gray", text: "The state of the fetch is not known yet." });
	});
});

describe("the way to the log", () => {
	test("leads to the run, or to the list for a run without a name", () => {
		expect(details_href({ name: "FETCH 1/2" })).toBe("/desk/kimai-fetch-log/FETCH%201%2F2");
		expect(details_href({})).toBe("/desk/kimai-fetch-log");
		expect(details_href(null)).toBe("/desk/kimai-fetch-log");
	});
});

describe("what is said when a fetch ends", () => {
	test("the counts of the run, and that the overview follows", () => {
		expect(fetch_announcement(FETCH_STATUS)).toBe("The fetch has finished: 214 read, 3 unmapped, 2 marks pending. The overview was updated.");
	});

	test("without the export mark nothing of the mark", () => {
		expect(fetch_announcement({ ...FETCH_STATUS, export_mark: false })).toBe("The fetch has finished: 214 read, 3 unmapped. The overview was updated.");
	});

	test("a failed run says why", () => {
		const failed = { ...FETCH_STATUS, last_run: { ...LAST_RUN, status: "failed", error: { code: "unreachable", message: "Kimai did not answer." } } };
		expect(fetch_announcement(failed)).toBe("The last fetch failed: Kimai did not answer.");
	});

	test("an event without a run only says that the overview was updated", () => {
		for (const payload of [undefined, null, {}, { last_run: null }]) {
			expect(fetch_announcement(payload)).toBe("The fetch has finished. The overview was updated.");
		}
	});
});
