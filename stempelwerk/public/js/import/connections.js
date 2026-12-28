// The Kimai connections of the companies a user may see, as both pages read them from their stores: which companies
// there are to choose from, what the chosen one leaves, the state of each connection and the order of their rows.
// Plain functions on the store's state without the desk or Vue. What a row says stands in fetch_status.js.
//
// The part of the state they read (fetch_state) is the same in both stores, and connection_fetches.js changes it.
// One connection per company; every answer names only the companies the user may see.

export function fetch_state() {
	return {
		// The connections of the fetch_status answer, null before it was read.
		connections: null,
		// The rows in the order they are shown: { company, state }, the state each had when it was put there.
		order: [],
		// The companies whose fetch was asked for here and has brought no result yet; null stands for all of them
		// until the server has said which it queued.
		asked: [],
		// Why the last fetch asked for here did not start, and the company it was asked for, null for all.
		fetch_error: null,
		fetch_error_company: null,
		// Why the state of the fetches could not be read. Kept apart from `fetch_error`: trying this one again reads
		// the state again and must not start a fetch, which changes Kimai.
		fetch_read_error: null,
		// A fetch of what is chosen is under way: asked for here, or running or queued as the server says.
		fetching: false,
	};
}

// --- the choice ----------------------------------------------------------------------------------------------------

// The companies to choose from: those of the setup, else those of the state of the fetch.
export function companies_of(state) {
	const known = (state.setup && state.setup.connections) || state.connections || [];
	return known.map((connection) => connection.company);
}

// Whether the page offers the choice: with more than one company, or while the address names another one, which
// would otherwise leave no way back.
export function chooses_company(state) {
	const companies = companies_of(state);
	const chosen = state.route.company;
	return companies.length > 1 || Boolean(chosen && !companies.includes(chosen));
}

export function company_options(state) {
	const companies = companies_of(state);
	const chosen = state.route.company;
	const names = chosen && !companies.includes(chosen) ? [...companies, chosen] : companies;
	const options = [{ value: null, label: __("All permitted companies") }, ...names.map((name) => ({ value: name, label: name }))];
	return options.map((option) => ({ ...option, selected: option.value === chosen }));
}

// What the button of the choice says; a narrow one names a chosen company alone.
export function company_label(company, narrow) {
	if (company && narrow) return company;
	return __("Company: {0}", [company || __("All")]);
}

// --- what is chosen ------------------------------------------------------------------------------------------------

function of_choice(state, connections) {
	const chosen = state.route.company;
	return chosen ? connections.filter((connection) => connection.company === chosen) : connections;
}

export function selected(state) {
	return of_choice(state, state.connections || []);
}

// The setups of what is chosen, or null while they are not known.
export function selected_setups(state) {
	return state.setup ? of_choice(state, state.setup.connections) : null;
}

// Whether the export mark is on for any of them; null while that is not known.
export function selected_mark(state) {
	const connections = selected(state);
	return connections.length ? connections.some((connection) => Boolean(connection.export_mark)) : null;
}

// Whether an entry names its company: only where the list may hold those of several, also of one whose connection
// is gone.
export function names_company(state) {
	if (state.route.company) return false;
	const listed = state.list ? state.list.entries.map((entry) => entry.company) : [];
	return new Set([...companies_of(state), ...listed]).size > 1;
}

// --- the state of a connection -------------------------------------------------------------------------------------

function at_work(connection) {
	return Boolean(connection.running || connection.queued);
}

export function is_under_way(state, company) {
	if (state.asked.includes(null) || state.asked.includes(company)) return true;
	return (state.connections || []).some((connection) => connection.company === company && at_work(connection));
}

// Whether a fetch of anything is under way, and whether one of what is chosen is.
export function any_under_way(state) {
	return state.asked.length > 0 || (state.connections || []).some(at_work);
}

export function choice_under_way(state) {
	const chosen = state.route.company;
	return chosen ? is_under_way(state, chosen) : any_under_way(state);
}

export function problems_of(state, company) {
	const setups = (state.setup && state.setup.connections) || [];
	const setup = setups.find((connection) => connection.company === company);
	return setup ? setup.problems.filter((code) => code !== "disabled") : [];
}

export function was_refused(state, company) {
	return Boolean(state.fetch_error) && state.fetch_error_company === company;
}

// Whether a finished run failed. A status the page does not know counts as a failure: it never looks fine by accident.
export function run_failed(run) {
	return run.status !== "success" && run.status !== "partial";
}

// The state of one connection, one of RANKS.
export function state_of(state, connection) {
	const { company, enabled, last_run } = connection;
	if (!enabled && !at_work(connection)) return "off";
	if (is_under_way(state, company)) return "running";
	if (was_refused(state, company)) return "failed";
	if (last_run && !last_run.finished) return "running";
	if (last_run && run_failed(last_run)) return "failed";
	if (problems_of(state, company).length) return "incomplete";
	if (!last_run) return "never";
	return last_run.status === "partial" ? "partial" : "done";
}

// The order of the rows: what needs a look first, then by name.
const RANKS = ["failed", "partial", "incomplete", "running", "done", "never", "off"];

// The rows in their order. While a fetch is under way they stay where they are, so nothing moves under a finger; a
// connection that is new then joins at the end.
export function next_order(state) {
	const connections = state.connections || [];
	const kept = any_under_way(state) ? state.order.filter((row) => connections.some((one) => one.company === row.company)) : [];
	const rows = connections
		.filter((one) => !kept.some((row) => row.company === one.company))
		.map((one) => ({ company: one.company, state: state_of(state, one) }));
	rows.sort((a, b) => RANKS.indexOf(a.state) - RANKS.indexOf(b.state) || a.company.localeCompare(b.company));
	return [...kept, ...rows];
}
