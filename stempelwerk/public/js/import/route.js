// The state of the import overview that lives in the URL, and the rules that change it. Plain functions on plain
// values without the desk or Vue, so that stempelwerk/tests/page_harness tests them as they are.
//
// A route is { period, customer, state, company }:
// - period: { month: "YYYY-MM" } or { first: "YYYY-MM-DD", last: "YYYY-MM-DD" }, the two forms the server's
//   contract takes (stempelwerk/api_contract.py, read_period), written to the URL as "2026-12" or
//   "2026-12-01..2026-12-14"; null only until the page has named the running month (default_period);
// - customer: the name of an ERPNext Customer, NO_CUSTOMER for the entries without one, or null for all;
// - state: one of STATES, the filter of the list; "all" is no filter;
// - company: the name of an ERPNext Company, or null for all the user may see. The dashboard has this one alone.
//
// Reading is strict: a value that is not exactly one of the accepted forms falls back to its default, so a
// hand-edited or outdated URL never sends the server something the page did not mean.

// StateFilter of the contract, in its order.
export const STATES = ["all", "mapped", "unmapped", "mark_set", "mark_pending", "stale"];
// The value of `customer` that asks for the entries without an ERPNext customer (NO_CUSTOMER of the contract). No
// Customer can have it as its name, since Frappe refuses a document name with < or >.
export const NO_CUSTOMER = "<none>";
// The keys of the URL in the order they are written, so the same state always gives the same URL.
export const QUERY_KEYS = ["period", "customer", "state", "company"];
// The limits of the contract: a document name has at most 140 characters, a custom period at most 366 days.
export const MAX_NAME = 140;
export const MAX_PERIOD_DAYS = 366;

const MONTH = /^[1-9][0-9]{3}-(0[1-9]|1[0-2])$/;
const DAY = /^([1-9][0-9]{3})-([0-9]{2})-([0-9]{2})$/;
const RANGE = "..";
const DAY_MS = 86400000;

// The day as a number of days since 1970, or null when the text is not a real date in the form YYYY-MM-DD.
function day_number(text) {
	const parts = typeof text === "string" ? DAY.exec(text) : null;
	if (!parts) return null;
	const [year, month, day] = [Number(parts[1]), Number(parts[2]), Number(parts[3])];
	const date = new Date(Date.UTC(year, month - 1, day));
	// Date.UTC rolls 2026-02-30 over into March; a date that does not come back unchanged does not exist.
	if (date.getUTCFullYear() !== year || date.getUTCMonth() !== month - 1 || date.getUTCDate() !== day) return null;
	return Math.round(date.getTime() / DAY_MS);
}

function day_text(number) {
	return new Date(number * DAY_MS).toISOString().slice(0, 10);
}

function month_text(year, month) {
	return `${String(year).padStart(4, "0")}-${String(month).padStart(2, "0")}`;
}

function is_period(period) {
	return Boolean(period) && parse_period(period_text(period)) !== null;
}

// A period from its text in the URL, or null.
export function parse_period(text) {
	if (typeof text !== "string") return null;
	if (MONTH.test(text)) return { month: text };
	const parts = text.split(RANGE);
	if (parts.length !== 2) return null;
	const [first, last] = parts.map(day_number);
	if (first === null || last === null || last < first || last - first >= MAX_PERIOD_DAYS) return null;
	return { first: parts[0], last: parts[1] };
}

// The period as the URL and the server's argument `period` write it.
export function period_text(period) {
	if (!period) return "";
	return period.month !== undefined ? period.month : `${period.first}${RANGE}${period.last}`;
}

// The period `step` periods later (or earlier, for a negative step): a month by months, a range by its own
// length. A step beyond the years the contract takes keeps the period as it is.
export function shift_period(period, step) {
	if (!period) return period;
	let shifted;
	if (period.month !== undefined) {
		const [year, month] = period.month.split("-").map(Number);
		const index = year * 12 + (month - 1) + step;
		shifted = { month: month_text(Math.floor(index / 12), (index % 12) + 1) };
	} else {
		const first = day_number(period.first);
		const length = day_number(period.last) - first + 1;
		shifted = { first: day_text(first + step * length), last: day_text(first + step * length + length - 1) };
	}
	return is_period(shifted) ? shifted : period;
}

// Today on the site, "YYYY-MM-DD", or null when the desk does not tell. frappe.datetime.system_datetime() is
// the current time in the system time zone of the site (frappe.boot.time_zone.system, see
// frappe/public/js/frappe/utils/datetime.js at v16.61.0), formatted "YYYY-MM-DD HH:mm:ss" whatever the user's
// date format; the running month is the site's month, not that of the user's time zone.
export function site_today(frappe) {
	try {
		const now = frappe.datetime.system_datetime();
		const today = typeof now === "string" ? now.slice(0, 10) : null;
		return day_number(today) === null ? null : today;
	} catch {
		return null;
	}
}

// The period the page opens with when the URL names none: the running month of the site. The server requires a
// period and chooses none itself, so outside a desk that tells its day the month of the browser's clock stands in.
export function default_period(frappe, now = new Date()) {
	const today = site_today(frappe);
	return { month: today ? today.slice(0, 7) : month_text(now.getFullYear(), now.getMonth() + 1) };
}

// A customer name as the contract takes it: text, trimmed, not blank, at most MAX_NAME characters.
export function parse_customer(text) {
	if (typeof text !== "string") return null;
	const name = text.trim();
	return name && name.length <= MAX_NAME ? name : null;
}

// The name of a company, by the same rule. NO_CUSTOMER names none.
export function parse_company(text) {
	const name = parse_customer(text);
	return name === NO_CUSTOMER ? null : name;
}

// Whether the route shows the entries without a customer.
export function is_no_customer(route) {
	return route.customer === NO_CUSTOMER;
}

// The route of a query string ("?period=…&…" or without the question mark).
export function parse_query(search) {
	const params = new URLSearchParams(typeof search === "string" ? search : "");
	// A key given twice is ambiguous; it is treated as missing rather than one of its values chosen.
	const one = (key) => {
		const values = params.getAll(key);
		return values.length === 1 ? values[0] : null;
	};
	const state = one("state");
	return {
		period: parse_period(one("period")),
		customer: parse_customer(one("customer")),
		state: STATES.includes(state) ? state : "all",
		company: parse_company(one("company")),
	};
}

// The query string of a route, without the question mark, in the order of QUERY_KEYS; no customer, the
// state "all" and no company are left out.
export function serialise(route) {
	const params = new URLSearchParams();
	if (route.period) params.set("period", period_text(route.period));
	if (route.customer) params.set("customer", route.customer);
	if (route.state !== "all") params.set("state", route.state);
	if (route.company) params.set("company", route.company);
	return params.toString();
}

// Takes the page's own keys out of the desk's route options, each only while it holds what the address holds.
//
// The desk's router copies every query parameter of the address into the global frappe.route_options whenever it
// reads a route: `parse` calls `set_route_options_from_url` (frappe/public/js/frappe/router.js:210-217 and 800-817
// at v16.61.0), and a click on a link inside the desk does the same for the link's query (:58-64). A page never
// takes them out again, and the next list or new document reads what is left as its filters or defaults, so the
// customer of the overview would filter a list elsewhere. A key with another value was set by someone else for
// another view and stays, as does every key that is not the page's. The router's loop keeps the last value of a
// key given twice, hence the last one is compared. The object is changed in place and never replaced: an empty one
// counts as no route options (frappe.has_route_options, :1122-1124).
export function forget_route_options(options, search) {
	if (!options || typeof options !== "object") return options;
	const params = new URLSearchParams(typeof search === "string" ? search : "");
	for (const key of QUERY_KEYS) {
		const values = params.getAll(key);
		if (values.length && options[key] === values[values.length - 1]) delete options[key];
	}
	return options;
}

export function same_route(a, b) {
	return serialise(a) === serialise(b);
}

// Whether going from one route to the other is a step the browser's back button should undo ("push": another
// period), a change of the same view ("replace": the company, the customer or the state the list is filtered by), or nothing.
export function history_mode(before, after) {
	if (same_route(before, after)) return null;
	return period_text(before.period) !== period_text(after.period) ? "push" : "replace";
}

// A new period keeps the customer and the state: a person walks the months of one customer. A customer without
// entries in the new period gives an empty list, which the page shows as such.
export function change_period(route, period) {
	return is_period(period) ? { ...route, period } : route;
}

// Filters by a customer, by NO_CUSTOMER, or by none (null). A name the contract would refuse changes nothing.
export function set_customer(route, name) {
	if (name === null) return { ...route, customer: null };
	const customer = parse_customer(name);
	return customer ? { ...route, customer } : route;
}

// Shows one company, or all of them (null); period, customer and state stay.
export function set_company(route, name) {
	if (name === null) return { ...route, company: null };
	const company = parse_company(name);
	return company ? { ...route, company } : route;
}

export function set_state(route, state) {
	return STATES.includes(state) ? { ...route, state } : route;
}

// What a tile of the totals does: it sets its state, and the tile of the state already set lifts the filter.
export function toggle_state(route, state) {
	return set_state(route, route.state === state ? "all" : state);
}

export function has_filters(route) {
	return Boolean(route.customer) || Boolean(route.company) || route.state !== "all";
}

export function reset_filters(route) {
	return { ...route, customer: null, state: "all", company: null };
}
