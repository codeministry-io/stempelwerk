import { describe, expect, test } from "bun:test";
import {
	columns,
	day_groups,
	empty_list,
	entry_row,
	grid_template,
	list_footer,
	list_summary,
	more_label,
	part_view,
	pending_note,
	timesheet_href,
	unmapped_notice,
} from "../../public/js/import/entry_list.js";
import { NO_CUSTOMER } from "../../public/js/import/route.js";
import contract from "./contract.json";
import { ENTRIES, LIST, OVERVIEW, OVERVIEW_EMPTY, OVERVIEW_WITHOUT_MARK } from "./fixtures.js";

const GERMAN = { decimal: ",", group: "." };
const ROUTE = { period: { month: "2026-12" }, customer: null, state: "all" };
const [UNMAPPED, PENDING, STALE, NOTHING_MAPPED] = ENTRIES;

function row(entry, export_mark = true) {
	return entry_row(entry, { export_mark, locale: "de" });
}

describe("the parts of an entry", () => {
	test("a mapped part shows the ERPNext document", () => {
		expect(part_view({ value: "CUST-0001", label: "Muster GmbH", kimai: { id: 11, name: "Muster" } })).toEqual({
			text: "Muster GmbH",
			from_kimai: false,
		});
		expect(part_view({ value: "PROJ-0001", label: null, kimai: null })).toEqual({ text: "PROJ-0001", from_kimai: false });
	});

	test("a part without a mapping shows the value of Kimai, told apart", () => {
		expect(part_view({ value: null, label: null, kimai: { id: 21, name: "Website Relaunch" } })).toEqual({
			text: "Website Relaunch",
			from_kimai: true,
		});
	});

	test("a part that names nothing says so instead of staying blank", () => {
		expect(part_view({ value: null, label: null, kimai: null })).toEqual({ text: "Unknown", from_kimai: false });
		expect(part_view(undefined)).toEqual({ text: "Unknown", from_kimai: false });
	});
});

describe("a row", () => {
	test("shows date, person, customer, project, activity and duration", () => {
		expect(row(PENDING)).toMatchObject({
			key: "TS-2026-00047",
			date: "2026-12-02",
			day: "Mi 02.12.",
			duration: "2:00",
			description: "",
			user: { text: "J. Brandt", from_kimai: false },
			customer: { text: "Beispiel AG", from_kimai: false },
			project: { text: "Shop", from_kimai: false },
			activity: { text: "Entwicklung", from_kimai: false },
		});
		expect(row(STALE).duration).toBe("1:47");
		expect(row(STALE).description).toBe("Weekly call <b>with</b> the team");
	});

	test("names its company only where the list may hold several", () => {
		expect(row(PENDING).company).toBe("");
		expect(entry_row(PENDING, { export_mark: true, locale: "de", name_company: true }).company).toBe(PENDING.company);
	});

	test("links to its Timesheet in the desk and names its Kimai entry", () => {
		expect(row(UNMAPPED)).toMatchObject({
			timesheet: "TS-2026-00048",
			href: "/desk/timesheet/TS-2026-00048",
			open_label: "Open Timesheet TS-2026-00048",
			kimai: "Kimai 4711",
		});
		expect(timesheet_href("TS/2026 #1?")).toBe("/desk/timesheet/TS%2F2026%20%231%3F");
	});

	test("a mapped entry is quiet and green and cannot be mapped", () => {
		expect(row(PENDING)).toMatchObject({
			state: "mapped",
			state_text: "Mapped",
			state_tone: "green",
			missing: [],
			missing_text: "",
			kimai_value: "",
			can_map: false,
		});
	});

	test("an unmapped entry is orange, names what is missing and the value of Kimai, and can be mapped", () => {
		expect(row(UNMAPPED)).toMatchObject({
			state: "unmapped",
			state_text: "Unmapped",
			state_tone: "orange",
			missing: ["Project"],
			missing_text: "Project missing",
			kimai_value: "Kimai: “Website Relaunch”",
			can_map: true,
		});
		expect(row(UNMAPPED).project).toEqual({ text: "Website Relaunch", from_kimai: true });
	});

	test("every missing kind of the contract has its sentence, in the order of the server", () => {
		expect(NOTHING_MAPPED.missing).toEqual(contract.kinds);
		expect(row(NOTHING_MAPPED).missing_text).toBe("Customer missing · Project missing · Activity missing · Person missing");
		expect(row(NOTHING_MAPPED).kimai_value).toBe("Kimai: “Neukunde”");
		expect(row({ ...NOTHING_MAPPED, missing: ["Project", "Team"] }).missing_text).toBe("Project missing");
		expect(row({ ...NOTHING_MAPPED, missing: ["Project"] }).kimai_value).toBe("");
	});

	test("the export mark is set, pending or nothing to speak of", () => {
		expect(row(UNMAPPED)).toMatchObject({ mark: "set", mark_text: "Mark set", mark_short: "Set", mark_hint: "", mark_tone: "gray" });
		expect(row(PENDING)).toMatchObject({
			mark: "pending",
			mark_text: "Mark pending",
			mark_short: "Pending",
			mark_hint: "with the next fetch",
			mark_tone: "orange",
		});
		expect(row(STALE)).toMatchObject({ mark: "none", mark_text: "", mark_short: "", mark_hint: "", mark_tone: null });
	});

	test("with the export mark switched off no row says anything of the mark", () => {
		for (const entry of ENTRIES) {
			expect(row(entry, false)).toMatchObject({ mark: null, mark_text: "", mark_short: "", mark_hint: "", mark_tone: null });
		}
	});

	test("an entry whose Timesheet no longer matches Kimai carries the gray pill, whatever the width", () => {
		expect(row(STALE)).toMatchObject({ stale: "changed", stale_text: "Outdated" });
		expect(row({ ...STALE, stale: "gone" }).stale_text).toBe("Outdated");
		expect(row(PENDING)).toMatchObject({ stale: null, stale_text: "" });
	});
});

describe("days", () => {
	test("the entries of a list are cut into their days, latest first, each with the server's total", () => {
		const groups = day_groups(LIST, { export_mark: true, locale: "de", numbers: GERMAN });
		expect(groups.map((group) => [group.date, group.label, group.total, group.rows.map((each) => each.key)])).toEqual([
			["2026-12-02", "Mi 02.12.", "3,25 h", ["TS-2026-00048", "TS-2026-00047"]],
			["2026-12-01", "Di 01.12.", "7,75 h", ["TS-2026-00046", "TS-2026-00045"]],
		]);
	});

	test("a day the answer gives no total for stands without one, and no list gives no days", () => {
		const groups = day_groups({ ...LIST, days: [] }, { export_mark: true, locale: "de", numbers: GERMAN });
		expect(groups.map((group) => group.total)).toEqual(["", ""]);
		expect(day_groups(null, { export_mark: true, locale: "de", numbers: GERMAN })).toEqual([]);
	});
});

describe("columns", () => {
	const keys = (layout, mark = true) => columns(layout, mark).map((column) => column.key);

	test("from 1200 pixels ten columns", () => {
		expect(columns("desktop", true).map((column) => [column.key, column.label])).toEqual([
			["date", "Date"],
			["user", "Person"],
			["customer", "Customer"],
			["project", "Project"],
			["activity", "Activity"],
			["duration", "Duration"],
			["mapping", "Mapping"],
			["mark", "Export mark"],
			["timesheet", "Timesheet"],
			["action", "Action"],
		]);
	});

	test("from 768 pixels five", () => {
		expect(columns("tablet", true).map((column) => [column.key, column.label])).toEqual([
			["date", "Date"],
			["entry", "Entry"],
			["duration", "Duration"],
			["state", "State"],
			["timesheet", "Timesheet"],
		]);
	});

	test("with the export mark switched off the column of the mark is gone", () => {
		expect(keys("desktop", false)).not.toContain("mark");
		expect(keys("desktop", false)).toHaveLength(9);
		expect(keys("tablet", false)).toEqual(keys("tablet"));
	});

	test("below 768 pixels the list has no columns", () => {
		expect(columns("mobile", true)).toEqual([]);
		expect(columns(null, true)).toEqual([]);
	});

	test("only the duration is set to the right", () => {
		expect(columns("desktop", true).filter((column) => column.numeric).map((column) => column.key)).toEqual(["duration"]);
	});
});

describe("the head of the list", () => {
	test("says how many entries and hours the view holds", () => {
		expect(list_summary(OVERVIEW, { ...LIST, total: 48 }, ROUTE, GERMAN)).toBe("48 entries · 41,50 h");
	});

	test("names the state and the customer it is filtered by", () => {
		const route = { ...ROUTE, state: "unmapped", customer: "CUST-0001" };
		expect(list_summary(OVERVIEW, { ...LIST, total: 3 }, route, GERMAN)).toBe("3 entries · 2,25 h · Unmapped · Muster GmbH");
		expect(list_summary(OVERVIEW, { ...LIST, total: 48 }, { ...ROUTE, customer: NO_CUSTOMER }, GERMAN)).toBe(
			"48 entries · 41,50 h · Without customer"
		);
		const single = { ...OVERVIEW, totals: { ...OVERVIEW.totals, all: { entries: 1, hours: 41.5 } } };
		expect(list_summary(single, { ...LIST, total: 1 }, { ...ROUTE, customer: "CUST-0009" }, GERMAN)).toBe(
			"1 entry · 41,50 h · CUST-0009"
		);
	});

	test("without the totals it says the entries alone, and nothing before the list is there", () => {
		expect(list_summary(null, LIST, ROUTE, GERMAN)).toBe("148 entries");
		expect(list_summary(OVERVIEW, null, ROUTE, GERMAN)).toBe("");
	});

	test("more entries are offered with the number left, in the numbers of the site", () => {
		expect(more_label(LIST, GERMAN)).toBe("Load more (48 left)");
		expect(more_label({ ...LIST, remaining: 1480 }, GERMAN)).toBe("Load more (1.480 left)");
	});
});

describe("the foot of the list", () => {
	test("says how many of the entries are shown and the server's hours of all of them", () => {
		const overview = { ...OVERVIEW, totals: { ...OVERVIEW.totals, all: { entries: 1048, hours: 41.5 } } };
		expect(list_footer(overview, { ...LIST, total: 1048 }, ROUTE, GERMAN)).toEqual({
			shown: "4 of 1.048 entries shown",
			total: { label: "Total of all entries · 1.048", hours: "41,50 h", clock: "41:30" },
		});
	});

	test("the total is that of the state the list is filtered by, never a sum of the rows shown", () => {
		const route = { ...ROUTE, state: "unmapped" };
		expect(list_footer(OVERVIEW, { ...LIST, total: 3 }, route, GERMAN).total).toEqual({ label: "Total of all entries · 3", hours: "2,25 h", clock: "2:15" });
	});

	// The list of another customer stands while the totals of the one before are all there is: they are not its own.
	test("totals that count another number of entries are not those of the list, in the foot and in the head", () => {
		const other = { ...LIST, total: OVERVIEW.totals.all.entries + 1 };
		expect(list_footer(OVERVIEW, other, ROUTE, GERMAN).total).toBeNull();
		expect(list_summary(OVERVIEW, other, ROUTE, GERMAN)).not.toContain(" h");
	});

	test("without the totals no total, and no foot without an entry", () => {
		expect(list_footer(null, LIST, ROUTE, GERMAN)).toEqual({ shown: "4 of 148 entries shown", total: null });
		expect(list_footer(OVERVIEW, null, ROUTE, GERMAN)).toBeNull();
		expect(list_footer(OVERVIEW, { ...LIST, entries: [] }, ROUTE, GERMAN)).toBeNull();
	});
});

describe("notices above the list", () => {
	test("unmapped entries are pointed out with what they miss", () => {
		expect(unmapped_notice(OVERVIEW, ROUTE)).toEqual({
			text: "3 entries are not mapped: Customer missing, Project missing, Activity missing, Person missing",
		});
		const one = {
			...OVERVIEW,
			totals: { ...OVERVIEW.totals, unmapped: { entries: 1, hours: 1 } },
			missing: { Customer: 0, Project: 1, Activity: 0, User: 0 },
		};
		expect(unmapped_notice(one, ROUTE)).toEqual({ text: "1 entry is not mapped: Project missing" });
	});

	test("no notice when nothing is unmapped, when the list shows only those already, or before the answer", () => {
		expect(unmapped_notice(OVERVIEW_EMPTY, ROUTE)).toBeNull();
		expect(unmapped_notice(OVERVIEW, { ...ROUTE, state: "unmapped" })).toBeNull();
		expect(unmapped_notice(null, ROUTE)).toBeNull();
		expect(unmapped_notice({}, ROUTE)).toBeNull();
	});

	test("under the filter of the pending marks a line says what happens to them", () => {
		expect(pending_note(OVERVIEW, { ...ROUTE, state: "mark_pending" })).toBe(
			"Saved as a Timesheet; the mark in Kimai is retried with the next fetch."
		);
		expect(pending_note(OVERVIEW, ROUTE)).toBe("");
		expect(pending_note(OVERVIEW_WITHOUT_MARK, { ...ROUTE, state: "mark_pending" })).toBe("");
		expect(pending_note(null, { ...ROUTE, state: "mark_pending" })).toBe("");
	});
});

describe("an empty list", () => {
	test("under 'unmapped' it is good news", () => {
		expect(empty_list({ ...ROUTE, state: "unmapped" })).toEqual({
			text: "Everything here is mapped.",
			positive: true,
			reset: true,
		});
	});

	test("under another filter it offers to lift the filters", () => {
		expect(empty_list({ ...ROUTE, state: "mark_pending" })).toEqual({
			text: "No entry matches the filters.",
			positive: false,
			reset: true,
		});
		expect(empty_list({ ...ROUTE, customer: "CUST-0001" }).reset).toBe(true);
	});

	test("without a filter there is nothing to lift", () => {
		expect(empty_list(ROUTE)).toEqual({ text: "No entries in this period.", positive: false, reset: false });
	});
});

describe("the grid", () => {
	// The least width of a column holds what may not be cut in German in the desk's font, as the browser run measured
	// it: "Do 30.12." in the date, "Nicht zugeordnet" with its dot, the heads, the name of a Timesheet and the button.
	test("the head and every row share their widths, wide enough for what stands in them", () => {
		expect(grid_template(columns("desktop", true))).toBe(
			"72px minmax(88px, 112px) minmax(120px, 144px) minmax(130px, 1fr) minmax(100px, 120px) minmax(48px, 56px) minmax(136px, 144px) minmax(112px, 144px) 124px 80px"
		);
		expect(grid_template(columns("desktop", false))).toBe(
			"72px minmax(88px, 112px) minmax(120px, 144px) minmax(130px, 1fr) minmax(100px, 120px) minmax(48px, 56px) minmax(136px, 144px) 124px 80px"
		);
		expect(grid_template(columns("tablet", true))).toBe("72px minmax(0, 1fr) 56px 160px 44px");
	});

	// A page element of 1200 pixels, the narrowest with ten columns, holds them whole: what is left after the margin
	// of the page (2 × 20), the edge of the card (2 × 1), a scroll bar of a system that
	// always shows them (up to 15, thin as the desk asks for it), the padding of a row
	// (2 × 12) and the gap of 12 pixels between two columns.
	test("the least widths fit a page element of 1200 pixels with the gaps, the padding and the scroll bar", () => {
		for (const mark of [true, false]) {
			const shown = columns("desktop", mark);
			const least = shown.map((column) => Number(/(\d+)px/.exec(column.width)[1])).reduce((sum, width) => sum + width, 0);
			expect(least + (shown.length - 1) * 12).toBeLessThanOrEqual(1200 - 40 - 2 - 15 - 24);
		}
	});
});
