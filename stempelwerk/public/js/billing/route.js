// The state of the billing page that lives in the URL, and the rules that change it. Plain functions on plain
// values without the desk or Vue, so that stempelwerk/tests/billing_harness tests them as they are.
//
// A route is { period, customer, tab, filter, rule, grouping }:
// - period: { month: "YYYY-MM" } or { first: "YYYY-MM-DD", last: "YYYY-MM-DD" }, the two forms the server's
//   contract takes (stempelwerk/api_contract.py, read_period), written to the URL as "2026-11" or
//   "2026-11-03..2026-11-20";
// - period: null while the URL names none and the server has not said yet which period it chose;
// - customer: the name of an ERPNext Customer, UNASSIGNED for the entries without a customer, or null while the
//   list of customers is shown;
// - tab: "entries" or "preview", meaningful only with a customer;
// - filter: which customers the list shows;
// - rule and grouping: the rounding rule and the grouping of the invoice, or null while the URL does not name
//   them and the user's own settings have not been read yet (fill_options).
//
// Reading is strict: a value that is not exactly one of the accepted forms falls back to its default, so a
// hand-edited or outdated URL never sends the server something the page did not mean.

export const TABS = ["entries", "preview"];
export const FILTERS = ["all", "ready", "blocked", "nothing_open", "unassigned"];
// The stored values of stempelwerk.billing.rounding.RoundingRule and stempelwerk.billing.grouping.Grouping.
export const RULES = ["none", "6", "15"];
export const GROUPINGS = ["project", "activity", "project_activity", "entry"];
// What the page uses until the user chooses otherwise. The server applies no default of its own (it requires
// both), so the page must name one: no rounding bills exactly what was recorded, and one line per project is the
// shortest invoice that still says what the work was for.
export const DEFAULT_OPTIONS = Object.freeze({ rule: "none", grouping: "project" });
// The keys of the URL in the order they are written, so the same state always gives the same URL.
export const QUERY_KEYS = ["period", "customer", "tab", "filter", "rule", "grouping"];
// The limits of the contract: a document name has at most 140 characters, a custom period at most 366 days.
export const MAX_NAME = 140;
export const MAX_PERIOD_DAYS = 366;
// The value of `customer` that opens the entries whose Kimai customer has no ERPNext customer yet. It cannot collide
// with a customer: parse_customer trims every name it reads, so no name the page takes has a leading space. In the
// URL it is the same text ("customer=+unassigned"), compared before trimming.
export const UNASSIGNED = " unassigned";

const MONTH = /^[1-9][0-9]{3}-(0[1-9]|1[0-2])$/;
const DAY = /^([0-9]{4})-([0-9]{2})-([0-9]{2})$/;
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

export function period_text(period) {
	if (!period) return "";
	return period.month !== undefined ? period.month : `${period.first}${RANGE}${period.last}`;
}

// The period as the arguments the server's methods take: month, or first and last.
export function period_args(period) {
	return period.month !== undefined ? { month: period.month } : { first: period.first, last: period.last };
}

// The period of a server answer (stempelwerk.billing.preview.period_as_json: { first, last, month: { year, number }
// or null }) as a route period, or null when it is none the contract takes: the page then shows an error rather
// than guess a period.
export function period_of_answer(answer) {
	if (!answer) return null;
	const month = answer.month;
	const period = month ? { month: month_text(month.year, month.number) } : { first: answer.first, last: answer.last };
	return is_period(period) ? period : null;
}

// Today on the site, "YYYY-MM-DD", or null when the desk does not tell. frappe.datetime.system_datetime() is
// the current time in the system time zone of the site (frappe.boot.time_zone.system, see
// frappe/public/js/frappe/utils/datetime.js at v16.61.0), formatted "YYYY-MM-DD HH:mm:ss" whatever the user's
// date format; the billing month is the site's month, not that of the browser or the user's time zone.
export function site_today(frappe) {
	try {
		const now = frappe.datetime.system_datetime();
		const today = typeof now === "string" ? now.slice(0, 10) : null;
		return day_number(today) === null ? null : today;
	} catch {
		return null;
	}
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

// Whether the route shows the entries without a customer.
export function is_unassigned(route) {
	return route.customer === UNASSIGNED;
}

// A customer name as the contract takes it: text, trimmed, not blank, at most MAX_NAME characters.
export function parse_customer(text) {
	if (typeof text !== "string") return null;
	const name = text.trim();
	return name && name.length <= MAX_NAME ? name : null;
}

function choice(value, choices) {
	return choices.includes(value) ? value : null;
}

// The route of a query string ("?period=…&…" or without the question mark). Without a valid period in the URL the
// period is null: the page then asks the server without one and takes the period of its answer, so it never
// derives a default from the browser's clock.
export function parse_query(search) {
	const params = new URLSearchParams(typeof search === "string" ? search : "");
	// A key given twice is ambiguous; it is treated as missing rather than one of its values chosen.
	const one = (key) => {
		const values = params.getAll(key);
		return values.length === 1 ? values[0] : null;
	};
	const raw = one("customer");
	const customer = raw === UNASSIGNED ? UNASSIGNED : parse_customer(raw);
	return {
		period: parse_period(one("period")),
		customer,
		// The entries without a customer have no preview: nothing without a customer is ever priced.
		tab: (customer && customer !== UNASSIGNED && choice(one("tab"), TABS)) || "entries",
		filter: choice(one("filter"), FILTERS) || "all",
		rule: choice(one("rule"), RULES),
		grouping: choice(one("grouping"), GROUPINGS),
	};
}

// The query string of a route, without the question mark, in the order of QUERY_KEYS. The defaults of
// customer, tab and filter are left out; rounding and grouping are written whenever they are known, because
// they change the amounts, and a link must show the same invoice to whoever opens it.
export function serialise(route) {
	const params = new URLSearchParams();
	if (route.period) params.set("period", period_text(route.period));
	if (route.customer) params.set("customer", route.customer);
	if (route.customer && route.tab !== "entries") params.set("tab", route.tab);
	if (route.filter !== "all") params.set("filter", route.filter);
	if (route.rule) params.set("rule", route.rule);
	if (route.grouping) params.set("grouping", route.grouping);
	return params.toString();
}

export function same_route(a, b) {
	return serialise(a) === serialise(b);
}

// Whether going from one route to the other is a step the browser's back button should undo ("push": another
// period, customer or tab, which the design's push navigation and the back gesture rely on), a change of the
// same view ("replace": filter, rounding, grouping), or nothing.
export function history_mode(before, after) {
	if (same_route(before, after)) return null;
	const moved =
		before.customer !== after.customer ||
		before.tab !== after.tab ||
		period_text(before.period) !== period_text(after.period);
	return moved ? "push" : "replace";
}

// Opens a customer and keeps the tab, so that a person comparing previews stays on the preview; null goes back
// to the list and to the entries tab. An invalid name changes nothing.
export function select_customer(route, name) {
	if (name === null) return { ...route, customer: null, tab: "entries" };
	if (name === UNASSIGNED) return { ...route, customer: UNASSIGNED, tab: "entries" };
	const customer = parse_customer(name);
	return customer ? { ...route, customer } : route;
}

// A new period keeps the customer, the tab and the filter: a person walks the months of one customer. When the
// customer has nothing open in the new period, the server answers an empty list, which the page shows as such;
// the customer is not dropped behind the person's back.
export function change_period(route, period) {
	return is_period(period) ? { ...route, period } : route;
}

export function switch_tab(route, tab) {
	return route.customer && !is_unassigned(route) && TABS.includes(tab) ? { ...route, tab } : route;
}

export function toggle_tab(route) {
	return switch_tab(route, route.tab === "entries" ? "preview" : "entries");
}

export function set_filter(route, filter) {
	return FILTERS.includes(filter) ? { ...route, filter } : route;
}

export function set_rule(route, rule) {
	return RULES.includes(rule) ? { ...route, rule } : route;
}

export function set_grouping(route, grouping) {
	return GROUPINGS.includes(grouping) ? { ...route, grouping } : route;
}

// Rounding and grouping in order of precedence: the URL, then the user's saved settings, then the defaults.
export function fill_options(route, saved) {
	const own = saved || {};
	return {
		...route,
		rule: route.rule || choice(own.rule, RULES) || DEFAULT_OPTIONS.rule,
		grouping: route.grouping || choice(own.grouping, GROUPINGS) || DEFAULT_OPTIONS.grouping,
	};
}
