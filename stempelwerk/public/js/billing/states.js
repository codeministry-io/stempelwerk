// Which state the billing page shows (design.md, "Zustände"): one decision from the store's state, so the
// precedence between loading, no access, not set up, error, empty and ready lives in one place and States.vue only
// binds it. Every state has a heading, a sentence and at most one primary action, and says what stays usable.
//
// The precedence, first match wins:
//   forbidden   the server refused the overview or the setup status for lack of access: nothing else can work;
//   loading     before the first overview: skeletons, never a spinner;
//   not_set_up  the settings are switched off or incomplete and there is no data to show;
//   error       the first overview failed: the server's sentence and a retry;
//   empty       nothing open in the period: fetching, or another period;
//   ready       the workspace itself, with a notice above it for a failure after data was shown or for a setup that
//               still keeps drafts from being created.

import { error_text } from "./refusals.js";

// The settings in the desk, the one place where whatever is missing is filled in.
export const SETTINGS_ROUTE = "/app/stempelwerk-settings";

// The problems setup_status names (stempelwerk.api_contract.SetupProblem), in the order the server lists them.
const PROBLEMS = {
	disabled: () => __("Fetching from Kimai is switched off."),
	address_missing: () => __("The address of the Kimai server is missing."),
	token_missing: () => __("The API token for Kimai is missing."),
	start_date_missing: () => __("The day from which time entries are fetched is missing."),
	company_missing: () => __("The company the invoices are issued by is missing."),
	default_item_missing: () => __("The default item for the invoice lines is missing."),
	price_list_missing: () => __("No selling price list is set."),
	price_list_currency: () => __("The currency of the selling price list differs from that of the company."),
	fiscal_year_missing: () => __("There is no fiscal year for today."),
};
export const SETUP_PROBLEMS = Object.freeze(Object.keys(PROBLEMS));

// The period picker and the fetch status stay in every state but no access: a person can always go to another
// period or fetch again, which is the way out of an empty or a failed page.
const KEEPS = Object.freeze(["period", "fetch"]);
const PERMISSION = "PermissionError";
// What a sentence of the page may not be: a trace of the server, which helps no bookkeeper and may say too much.
const TRACE = /Traceback \(most recent call last\)|\n\s+File "/;

export function problem_text(code) {
	return PROBLEMS[code] ? PROBLEMS[code]() : __("Unknown problem: {0}", [code]);
}

function problems_of(setup) {
	return (setup.problems || []).map((code) => ({ code, text: problem_text(code) }));
}

function sentence(error) {
	const text = typeof error === "string" ? error.trim() : "";
	return !text || TRACE.test(text) ? error_text({}) : text;
}

// The way to the settings for whoever may open them; everybody else is told whom to ask.
function settings_way(setup) {
	return setup.can_open_settings
		? { action: { kind: "settings", label: __("Open the Stempelwerk Settings"), href: SETTINGS_ROUTE }, hint: "" }
		: { action: null, hint: __("Ask an administrator to complete the Stempelwerk Settings.") };
}

function shown(kind, { heading, text, action = null, secondary = null, problems = [], hint = "", keeps = KEEPS, notices = [] }) {
	const replaces = kind !== "ready";
	// Loading is announced by its heading alone: the sentence adds nothing a listener needs while waiting.
	const own = !replaces ? "" : kind === "loading" ? heading : [heading, text].filter(Boolean).join(" ");
	const announcement = [own, ...notices.map((notice) => `${notice.heading} ${notice.text}`.trim())].filter(Boolean).join(" ");
	return { kind, replaces, keeps, heading, text, action, secondary, problems, hint, notices, announcement };
}

function retry() {
	return { kind: "retry", label: __("Try again") };
}

// The notices above data the page can still show.
function notices_of(state) {
	const notices = [];
	if (state.status === "ready" && state.error) {
		notices.push({
			kind: "stale",
			heading: __("The page could not be updated."),
			text: sentence(state.error),
			problems: [],
			hint: "",
			action: retry(),
		});
	}
	const setup = state.setup;
	if (setup && !setup.ready) {
		const incomplete = !setup.enabled || !setup.complete;
		notices.push({
			kind: "setup",
			heading: incomplete ? __("Billing is not set up completely.") : __("Drafts cannot be created yet."),
			text: __("The entries are shown, but these points need to be settled first:"),
			problems: problems_of(setup),
			...settings_way(setup),
		});
	}
	return notices;
}

// The state the page shows. `period_label` is the period as the picker names it ("November 2026"); the component
// passes it, since the name of a month comes from the desk's locale.
export function page_state(state, period_label = "") {
	const setup = state.setup || null;
	const denied = state.error_type === PERMISSION || (state.setup_error && state.setup_error.type === PERMISSION);
	if (denied) {
		return shown("forbidden", {
			heading: __("You have no access to billing."),
			text: __("Ask an administrator for access to billing."),
			keeps: [],
		});
	}
	if (state.status === "loading") {
		return shown("loading", {
			heading: __("Loading the billing page…"),
			text: __("The open hours of the period are being read."),
		});
	}
	if (setup && (!setup.enabled || !setup.complete) && state.status !== "ready") {
		return shown("not_set_up", {
			heading: __("Billing is not set up yet."),
			text: __("Nothing can be fetched or billed until these points are settled:"),
			problems: problems_of(setup),
			...settings_way(setup),
		});
	}
	if (state.status === "empty") {
		return shown("empty", {
			heading: period_label ? __("No open hours in {0}", [period_label]) : __("No open hours in this period"),
			text: __("Nothing is open in this period. Fetch the latest entries from Kimai or choose another period."),
			action: { kind: "fetch", label: __("Fetch now"), disabled: Boolean(state.fetching) },
			secondary: { kind: "previous_period", label: __("Previous period") },
			notices: notices_of(state),
		});
	}
	if (state.status === "ready") {
		return shown("ready", { heading: "", text: "", notices: notices_of(state) });
	}
	// The error state, and any status the page does not know: it never looks fine by accident.
	return shown("error", {
		heading: __("The billing page could not be loaded."),
		text: sentence(state.error),
		action: retry(),
	});
}

// Whether the state takes the place of the customer list and the detail area (the shell hides them then).
export function replaces_workspace(state) {
	return page_state(state).replaces;
}
