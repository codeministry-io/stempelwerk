// Which state the import overview shows: one decision from the store's state, so the precedence between no
// access, loading, not set up, empty, ready and error lives in one place and States.vue only binds it. Every state
// has a heading, a sentence and at most one primary action, and says which regions of the page stay.
//
// The precedence, first match wins:
//   company_refused  the server refused the company of the address alone: another one, or all, is the way out;
//   forbidden   the server refused the overview or the setup status for lack of access: the card stands alone;
//   loading     before the first overview: every region shows its own skeleton in its final shape;
//   not_set_up  no connection of what is chosen can fetch, or there is none, and there is no data to show;
//   empty       the period holds no entry: fetching, or the period before;
//   ready       the page itself, with a notice above it for a failure after data was shown or for an import that
//               is not set up while what was imported stays readable;
//   error       the first overview failed: the server's sentence, or the sentence of its refusal, and a retry.

import { selected_setups } from "./connections.js";
import { step_labels } from "./period_picker.js";

// The list of the connections in the desk, the one place where whatever is missing is filled in, and a new one.
export const SETTINGS_ROUTE = "/desk/kimai-connection";
export const NEW_CONNECTION_ROUTE = `${SETTINGS_ROUTE}/new`;

// The problems setup_status names (stempelwerk.api_contract.SetupProblem), in the order the server lists them:
// only what the fetch needs.
const PROBLEMS = {
	disabled: () => __("Fetching from Kimai is switched off."),
	address_missing: () => __("The address of the Kimai server is missing."),
	token_missing: () => __("The API token for Kimai is missing."),
	start_date_missing: () => __("The day from which time entries are fetched is missing."),
};
export const SETUP_PROBLEMS = Object.freeze(Object.keys(PROBLEMS));

// The refusals of the arguments the overview and its entries take (stempelwerk.api_contract.Refusal), each with what
// a person can do about it. The page reads its URL strictly and sends none of these itself; they are for an
// address the server judges otherwise.
const REFUSALS = {
	bad_period: () => __("The period in the address is not one the overview can show. Choose another period."),
	bad_customer: () => __("The customer in the address cannot be read. Choose a customer from the filter."),
	bad_company: () => __("The company in the address cannot be read. Choose a company from the filter."),
	bad_state: () => __("The state in the address is not one the overview knows. Choose a state from the tiles."),
	bad_page: () => __("This part of the list does not exist. Load the list again."),
};
const NOT_PERMITTED = "not_permitted";
const PERMISSION = "PermissionError";

// The regions of the page besides the list: the period picker, the choice of the company, the customer filter, the fetch and the totals.
const EVERYTHING = Object.freeze(["period", "company", "filter", "fetch", "totals"]);
// Without data there is nothing to filter or to count, but another period, another company or a fetch is the way out.
const WAY_OUT = Object.freeze(["period", "company", "fetch"]);
// What a sentence of the page may not be: a trace of the server, which helps nobody and may say too much.
const TRACE = /Traceback \(most recent call last\)|\n\s+File "/;

export function problem_text(code) {
	return PROBLEMS[code] ? PROBLEMS[code]() : __("Unknown problem: {0}", [code]);
}

// The sentence for a refusal code of the overview's own arguments, or nothing for any other code.
export function refusal_text(code) {
	return REFUSALS[code] ? REFUSALS[code]() : "";
}

// The connections (setup_status items) that keep something from being fetched: while none is ready all of them, else
// those that are switched on and lack something. One that is switched off beside others that work is meant to be.
export function wanting(setups) {
	const lacking = setups.filter((setup) => !setup.ready);
	return lacking.length === setups.length ? lacking : lacking.filter((setup) => setup.enabled);
}

// What they lack, each with its company where there is more than one connection to tell apart.
export function setup_problems(setups) {
	return wanting(setups).flatMap(({ company, problems }) =>
		problems.map((code) => ({ code, text: setups.length > 1 ? `${company}: ${problem_text(code)}` : problem_text(code) }))
	);
}

// The way to what is missing for whoever may take it: the list of the connections, or a new one while there is none.
// Everybody else is told whom to ask.
export function settings_way(setup, setups) {
	const ask = { href: null, label: "", hint: __("Ask an administrator to set up a Kimai connection.") };
	if (!setups.length) {
		return setup.can_create ? { href: NEW_CONNECTION_ROUTE, label: __("Create a Kimai connection"), hint: "" } : ask;
	}
	const may = wanting(setups).some((one) => one.can_open_settings);
	return may ? { href: SETTINGS_ROUTE, label: __("Open the Kimai connections"), hint: "" } : ask;
}

function sentence(error) {
	const text = typeof error === "string" ? error.trim() : "";
	return !text || TRACE.test(text) ? __("The server could not be reached. Try again.") : text;
}

function way_of(setup, setups) {
	const { href, label, hint } = settings_way(setup, setups);
	return { action: href ? { kind: "settings", label, href } : null, hint };
}

function no_connection() {
	return __("There is no Kimai connection, so nothing is fetched.");
}

function shown(kind, { heading = "", text = "", action = null, secondary = null, problems = [], hint = "", keeps = EVERYTHING, notices = [] }) {
	const replaces = kind !== "ready" && kind !== "loading";
	// Loading is announced by its heading alone; the page itself has nothing to announce.
	const own = kind === "ready" ? "" : [heading, text].filter(Boolean).join(" ");
	const announcement = [own, ...notices.map((notice) => `${notice.heading} ${notice.text}`.trim())].filter(Boolean).join(" ");
	return { kind, replaces, keeps, heading, text, action, secondary, problems, hint, notices, announcement };
}

// What the live region says when the state of the page changes: `text` is the sentence of the new state, `before`
// that of the state it follows and `current` what stands in the region. A state with a sentence says it. A state
// that ended without a new sentence takes its own out of the region (""), unless something else was said meanwhile:
// then, and when there is nothing to change, the answer is null.
export function next_announcement(current, before, text) {
	if (text) return text;
	return before && current === before ? "" : null;
}

function retry() {
	return { kind: "retry", label: __("Try again") };
}

// The notices above data the page can still show.
function notices_of(state, as_of) {
	const notices = [];
	if (state.error) {
		const since = as_of ? ` ${__("As of {0}.", [as_of])}` : "";
		notices.push({
			kind: "stale",
			heading: __("The overview could not be updated."),
			text: `${sentence(state.error)}${since}`,
			problems: [],
			hint: "",
			action: retry(),
		});
	}
	const setups = selected_setups(state);
	if (setups && (!setups.length || wanting(setups).length)) {
		const some = setups.some((setup) => setup.ready);
		notices.push({
			kind: "setup",
			heading: __("The import is not set up completely."),
			text: setups.length ? (some ? __("These connections fetch nothing new until the points are settled:") : __("What was imported is shown, but nothing new is fetched until these points are settled:")) : no_connection(),
			problems: setup_problems(setups),
			...way_of(state.setup, setups),
		});
	}
	return notices;
}

// The state the page shows. `period_label` is the period as the picker names it ("December 2026") and `as_of` the
// moment the data shown arrived ("08:12"); the component passes both, since they come from the desk and the clock.
export function page_state(state, { period_label = "", as_of = "" } = {}) {
	const setups = selected_setups(state);
	const no_access = Boolean(state.setup_error && state.setup_error.type === PERMISSION);
	if (state.error_refusal === NOT_PERMITTED && state.route.company && !no_access) {
		return shown("company_refused", {
			heading: __("This company cannot be shown."),
			text: __("There is no Kimai connection of this company that you may use."),
			action: { kind: "all_companies", label: __("All permitted companies") },
			keeps: ["period", "company"],
		});
	}
	if (no_access || state.error_type === PERMISSION || state.error_refusal === NOT_PERMITTED) {
		return shown("forbidden", {
			heading: __("You have no access to the import overview."),
			text: __("Ask an administrator for a role that may open it."),
			keeps: [],
		});
	}
	if (state.status === "loading") return shown("loading", { heading: __("Loading the import overview…") });
	if (setups && !setups.some((setup) => setup.ready) && state.status !== "ready") {
		return shown("not_set_up", {
			heading: __("The import is not set up yet."),
			text: setups.length ? __("Nothing can be fetched from Kimai until these points are settled:") : no_connection(),
			problems: setup_problems(setups),
			keeps: WAY_OUT,
			...way_of(state.setup, setups),
		});
	}
	if (state.status === "empty") {
		return shown("empty", {
			heading: period_label ? __("No entries in {0}", [period_label]) : __("No entries in this period"),
			text: __("Nothing was imported for this period. Fetch the latest entries from Kimai or look at the period before."),
			action: { kind: "fetch", label: __("Fetch now"), disabled: Boolean(state.fetching) },
			secondary: { kind: "previous_period", label: step_labels(state.route.period).previous },
			notices: notices_of(state, as_of),
		});
	}
	if (state.status === "ready") return shown("ready", { notices: notices_of(state, as_of) });
	// The error state, and any status the page does not know: it never looks fine by accident.
	return shown("error", {
		heading: __("The import overview could not be loaded."),
		text: refusal_text(state.error_refusal) || sentence(state.error),
		action: retry(),
		keeps: WAY_OUT,
	});
}
