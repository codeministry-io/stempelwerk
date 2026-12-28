import { describe, expect, test } from "bun:test";
import { NEW_CONNECTION_ROUTE, SETTINGS_ROUTE, SETUP_PROBLEMS, next_announcement, page_state, problem_text, refusal_text } from "../../public/js/import/states.js";
import contract from "./contract.json";
import { COMPANIES, COMPANY, OVERVIEW, OVERVIEW_EMPTY, SETUP_MISSING, SETUP_NONE, SETUP_READY, SETUP_THREE, setup_connection, setup_of } from "./fixtures.js";

const INCOMPLETE = setup_of([setup_connection(COMPANY, ["address_missing", "token_missing"])]);
const SWITCHED_OFF = setup_of([setup_connection(COMPANY, ["disabled"], false)], false);
const EVERYTHING = ["period", "company", "filter", "fetch", "totals"];

function state(extra = {}) {
	return {
		route: { period: { month: "2026-12" }, customer: null, state: "all", company: null },
		status: "ready",
		error: null,
		error_type: null,
		error_refusal: null,
		loading: false,
		overview: OVERVIEW,
		setup: SETUP_READY,
		setup_error: null,
		fetching: false,
		...extra,
	};
}

describe("the contract", () => {
	test("every problem the setup can name has its sentence, and only the four the fetch needs", () => {
		expect(SETUP_PROBLEMS).toEqual(contract.setup_problems);
		expect(SETUP_PROBLEMS).toEqual(["disabled", "address_missing", "token_missing", "start_date_missing"]);
		for (const code of SETUP_PROBLEMS) expect(problem_text(code)).not.toContain(code);
		expect(problem_text("moon_phase")).toBe("Unknown problem: moon_phase");
	});

	test("every refusal of the overview's own arguments has its sentence", () => {
		const own = contract.refusals.filter((code) => ["bad_period", "bad_customer", "bad_company", "bad_state", "bad_page"].includes(code));
		expect(own).toHaveLength(5);
		for (const code of own) expect(refusal_text(code)).not.toBe("");
		expect(new Set(own.map(refusal_text)).size).toBe(5);
		expect(refusal_text("bad_target")).toBe("");
		expect(refusal_text(null)).toBe("");
	});
});

describe("ready", () => {
	test("the page itself, with every region and nothing to say", () => {
		expect(page_state(state())).toEqual({
			kind: "ready",
			replaces: false,
			keeps: EVERYTHING,
			heading: "",
			text: "",
			action: null,
			secondary: null,
			problems: [],
			hint: "",
			notices: [],
			announcement: "",
		});
	});

	test("a failure after data was shown is a notice above the data, with the moment the data is from", () => {
		const shown = page_state(state({ error: "The server could not be reached. Try again." }), { as_of: "08:12" });
		expect(shown.kind).toBe("ready");
		expect(shown.notices).toEqual([
			{
				kind: "stale",
				heading: "The overview could not be updated.",
				text: "The server could not be reached. Try again. As of 08:12.",
				problems: [],
				hint: "",
				action: { kind: "retry", label: "Try again" },
			},
		]);
		expect(shown.announcement).toBe("The overview could not be updated. The server could not be reached. Try again. As of 08:12.");
		expect(page_state(state({ error: "Offline." })).notices[0].text).toBe("Offline.");
	});

	test("an import that is switched off or incomplete leaves what was imported readable and says what is missing", () => {
		const shown = page_state(state({ setup: SETUP_MISSING }));
		expect(shown.kind).toBe("ready");
		expect(shown.notices).toHaveLength(1);
		expect(shown.notices[0]).toMatchObject({
			kind: "setup",
			heading: "The import is not set up completely.",
			text: "What was imported is shown, but nothing new is fetched until these points are settled:",
			action: { kind: "settings", label: "Open the Kimai connections", href: SETTINGS_ROUTE },
			hint: "",
		});
		expect(shown.notices[0].problems.map((problem) => problem.code)).toEqual(contract.setup_problems);
		expect(SETTINGS_ROUTE).toBe("/desk/kimai-connection");
	});

	test("without the right to open the settings the notice names whom to ask", () => {
		const notice = page_state(state({ setup: SWITCHED_OFF })).notices[0];
		expect(notice.action).toBeNull();
		expect(notice.hint).toBe("Ask an administrator to set up a Kimai connection.");
		expect(notice.problems).toEqual([{ code: "disabled", text: "Fetching from Kimai is switched off." }]);
	});

	test("both notices stand together, the failure first", () => {
		const shown = page_state(state({ error: "Offline.", setup: INCOMPLETE }));
		expect(shown.notices.map((notice) => notice.kind)).toEqual(["stale", "setup"]);
	});
});

describe("loading", () => {
	test("keeps every region, which show their own skeletons in their final shape, and is announced by its heading", () => {
		const shown = page_state(state({ status: "loading", overview: null, setup: null }));
		expect(shown).toMatchObject({
			kind: "loading",
			replaces: false,
			keeps: EVERYTHING,
			heading: "Loading the import overview…",
			action: null,
			notices: [],
			announcement: "Loading the import overview…",
		});
	});
});

describe("empty", () => {
	test("a period without entries offers to fetch and to look at the month before, and keeps the totals with their zeros", () => {
		const shown = page_state(state({ status: "empty", overview: OVERVIEW_EMPTY }), { period_label: "December 2026" });
		expect(shown).toMatchObject({
			kind: "empty",
			replaces: true,
			keeps: EVERYTHING,
			heading: "No entries in December 2026",
			text: "Nothing was imported for this period. Fetch the latest entries from Kimai or look at the period before.",
			action: { kind: "fetch", label: "Fetch now", disabled: false },
			secondary: { kind: "previous_period", label: "Previous month" },
		});
		expect(shown.announcement).toBe(`${shown.heading} ${shown.text}`);
	});

	test("a custom range steps by its own length, a running fetch is not started twice, and a period without a name still has a heading", () => {
		const range = { period: { first: "2026-12-01", last: "2026-12-14" }, customer: null, state: "all", company: null };
		const shown = page_state(state({ status: "empty", route: range, fetching: true }));
		expect(shown.heading).toBe("No entries in this period");
		expect(shown.secondary).toEqual({ kind: "previous_period", label: "Previous period" });
		expect(shown.action.disabled).toBe(true);
	});

	test("the notices stand above an empty period too", () => {
		const shown = page_state(state({ status: "empty", error: "Offline." }));
		expect(shown.notices.map((notice) => notice.kind)).toEqual(["stale"]);
	});
});

describe("not set up", () => {
	test("without data the page names every problem and links to the settings", () => {
		const shown = page_state(state({ status: "empty", overview: OVERVIEW_EMPTY, setup: INCOMPLETE }));
		expect(shown).toMatchObject({
			kind: "not_set_up",
			replaces: true,
			keeps: ["period", "company", "fetch"],
			heading: "The import is not set up yet.",
			text: "Nothing can be fetched from Kimai until these points are settled:",
			action: { kind: "settings", label: "Open the Kimai connections", href: SETTINGS_ROUTE },
			hint: "",
			notices: [],
		});
		expect(shown.problems).toEqual([
			{ code: "address_missing", text: "The address of the Kimai server is missing." },
			{ code: "token_missing", text: "The API token for Kimai is missing." },
		]);
	});

	test("a fetch that is only switched off counts as not set up as well, and whoever may not open the settings is told whom to ask", () => {
		const shown = page_state(state({ status: "empty", setup: SWITCHED_OFF }));
		expect(shown.kind).toBe("not_set_up");
		expect(shown.action).toBeNull();
		expect(shown.hint).toBe("Ask an administrator to set up a Kimai connection.");
	});

	test("it also takes the place of an error, since nothing can work before the setup", () => {
		expect(page_state(state({ status: "error", overview: null, error: "x", setup: INCOMPLETE })).kind).toBe("not_set_up");
	});
});

describe("no connection", () => {
	test("without data the page leads to a new connection, or names whom to ask", () => {
		const shown = page_state(state({ status: "empty", overview: OVERVIEW_EMPTY, setup: SETUP_NONE }));
		expect(shown).toMatchObject({
			kind: "not_set_up",
			heading: "The import is not set up yet.",
			text: "There is no Kimai connection, so nothing is fetched.",
			action: { kind: "settings", label: "Create a Kimai connection", href: "/desk/kimai-connection/new" },
			hint: "",
			problems: [],
		});
		expect(NEW_CONNECTION_ROUTE).toBe("/desk/kimai-connection/new");
		const asked = page_state(state({ status: "empty", overview: OVERVIEW_EMPTY, setup: setup_of([], false) }));
		expect([asked.action, asked.hint]).toEqual([null, "Ask an administrator to set up a Kimai connection."]);
	});

	test("what was imported before the connection was deleted stays readable, with a notice", () => {
		const shown = page_state(state({ setup: SETUP_NONE }));
		expect(shown.kind).toBe("ready");
		expect(shown.notices[0]).toMatchObject({ kind: "setup", heading: "The import is not set up completely.", text: "There is no Kimai connection, so nothing is fetched." });
	});
});

describe("several connections", () => {
	const route = (company) => ({ period: { month: "2026-12" }, customer: null, state: "all", company });

	test("one that is switched off beside others that work needs no notice", () => {
		expect(page_state(state({ setup: SETUP_THREE })).notices).toEqual([]);
		expect(page_state(state({ status: "empty", setup: SETUP_THREE })).kind).toBe("empty");
	});

	test("one that is incomplete is named with its company", () => {
		const setup = setup_of([setup_connection(COMPANIES[0]), setup_connection(COMPANIES[1], ["token_missing"], false), setup_connection(COMPANIES[2], ["disabled"])]);
		const [notice] = page_state(state({ setup })).notices;
		expect(notice.problems).toEqual([{ code: "token_missing", text: `${COMPANIES[1]}: The API token for Kimai is missing.` }]);
		// Another one may be opened, this one not: the way leads to the list only for whoever may open the one it is about.
		expect([notice.action, notice.hint]).toEqual([null, "Ask an administrator to set up a Kimai connection."]);
	});

	test("the chosen company is judged alone, without its name", () => {
		const [notice] = page_state(state({ route: route(COMPANIES[2]), setup: SETUP_THREE })).notices;
		expect(notice.problems).toEqual([{ code: "disabled", text: "Fetching from Kimai is switched off." }]);
		expect(page_state(state({ status: "empty", route: route(COMPANIES[2]), setup: SETUP_THREE })).kind).toBe("not_set_up");
		expect(page_state(state({ route: route(COMPANIES[0]), setup: SETUP_THREE })).notices).toEqual([]);
	});

	test("where none works every one is named", () => {
		const setup = setup_of([setup_connection(COMPANIES[0], ["disabled"]), setup_connection(COMPANIES[1], ["address_missing"])]);
		expect(page_state(state({ status: "empty", setup })).problems.map((problem) => problem.text)).toEqual([
			`${COMPANIES[0]}: Fetching from Kimai is switched off.`,
			`${COMPANIES[1]}: The address of the Kimai server is missing.`,
		]);
	});

	test("a company the user may not see leaves the page with the way back to all of them", () => {
		const refused = { route: route("Fremd AG"), status: "error", overview: null, error: "x", error_type: "PermissionError", error_refusal: "not_permitted" };
		const shown = page_state(state({ ...refused, setup: SETUP_THREE }));
		expect(shown).toMatchObject({
			kind: "company_refused",
			replaces: true,
			keeps: ["period", "company"],
			heading: "This company cannot be shown.",
			text: "There is no Kimai connection of this company that you may use.",
			action: { kind: "all_companies", label: "All permitted companies" },
		});
		// Whoever may not open the page at all is told that instead.
		expect(page_state(state({ ...refused, setup: null, setup_error: { message: "No.", type: "PermissionError" } })).kind).toBe("forbidden");
		expect(page_state(state({ ...refused, status: "ready", overview: OVERVIEW, setup: SETUP_THREE })).kind).toBe("company_refused");
	});
});

describe("error", () => {
	test("a first overview that fails shows the server's sentence and a retry", () => {
		const shown = page_state(state({ status: "error", overview: null, error: " The database is busy. " }));
		expect(shown).toMatchObject({
			kind: "error",
			replaces: true,
			keeps: ["period", "company", "fetch"],
			heading: "The import overview could not be loaded.",
			text: "The database is busy.",
			action: { kind: "retry", label: "Try again" },
			secondary: null,
		});
	});

	test("a refused argument is explained by its code, whatever the server's sentence", () => {
		const shown = page_state(state({ status: "error", overview: null, error: "bad", error_refusal: "bad_period" }));
		expect(shown.text).toBe("The period in the address is not one the overview can show. Choose another period.");
	});

	test.each([
		[null],
		[""],
		["Traceback (most recent call last)\n  File \"x.py\""],
		["Error\n  File \"app.py\", line 3"],
		[{ message: "x" }],
	])("the sentence %p is never shown as it is", (error) => {
		expect(page_state(state({ status: "error", overview: null, error })).text).toBe("The server could not be reached. Try again.");
	});

	test("a status the page does not know never looks fine by accident", () => {
		expect(page_state(state({ status: "sideways" })).kind).toBe("error");
	});
});

describe("refused for lack of access", () => {
	test.each([
		[{ error_type: "PermissionError" }],
		[{ error_refusal: "not_permitted" }],
		[{ setup_error: { message: "No.", type: "PermissionError" } }],
	])("%p shows the card alone, before everything else", (extra) => {
		const shown = page_state(state({ status: "loading", ...extra }));
		expect(shown).toMatchObject({
			kind: "forbidden",
			replaces: true,
			keeps: [],
			heading: "You have no access to the import overview.",
			text: "Ask an administrator for a role that may open it.",
			action: null,
			secondary: null,
			notices: [],
		});
	});

	test("a setup status that failed for another reason does not lock the page", () => {
		expect(page_state(state({ setup: null, setup_error: { message: "Offline.", type: null } })).kind).toBe("ready");
	});
});

// States.vue says each new state of the page through the live region. A state that ends without a sentence of its
// own takes its sentence with it, unless something else was said meanwhile.
describe("what the live region says when the state of the page changes", () => {
	test("a state with a sentence says it", () => {
		expect(next_announcement("", "", "No entries in December 2026")).toBe("No entries in December 2026");
		expect(next_announcement("3 more entries loaded.", "Loading the import overview…", "No entries in December 2026")).toBe("No entries in December 2026");
	});

	test("a state that is over takes its sentence out of the region", () => {
		expect(next_announcement("No entries in December 2026", "No entries in December 2026", "")).toBe("");
	});

	test("what was said meanwhile stays", () => {
		expect(next_announcement("Period: January 2027", "No entries in December 2026", "")).toBeNull();
		expect(next_announcement("", "No entries in December 2026", "")).toBeNull();
	});

	test("the first state, with nothing before it and nothing to say, changes nothing", () => {
		expect(next_announcement("", undefined, "")).toBeNull();
	});
});
