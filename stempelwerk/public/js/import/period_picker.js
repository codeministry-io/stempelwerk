// The decisions of the period picker that need no page: which months it lists, how a custom range is read and
// what the step buttons are called. PeriodPicker.vue only binds them to its markup.

import { MAX_PERIOD_DAYS, parse_period, period_text, shift_period } from "./route.js";

// A year of months: enough to look back without making the list a calendar.
export const MONTHS_LISTED = 12;

// The months up to the site's current one ("YYYY-MM-DD"), newest first, the shown one marked. A shown month
// older than the list is added at its end, so the list always contains what the page shows.
export function month_list(period, today, count = MONTHS_LISTED) {
	if (typeof today !== "string" || !parse_period(today.slice(0, 7))) return [];
	const shown = period && period.month;
	const months = [];
	let month = { month: today.slice(0, 7) };
	for (let index = 0; index < count; index += 1) {
		months.push({ month: month.month, current: month.month === shown });
		month = shift_period(month, -1);
	}
	if (shown && !months.some((entry) => entry.current)) months.push({ month: shown, current: true });
	return months;
}

function valid_day(day) {
	return typeof day === "string" && parse_period(period_text({ first: day, last: day })) !== null;
}

// The custom range from the two date fields ("YYYY-MM-DD"): { period } when the contract takes it, otherwise
// { error } with the sentence the picker shows, so nothing the server would refuse is sent.
export function parse_range(first_text, last_text) {
	const first = typeof first_text === "string" ? first_text.trim() : "";
	const last = typeof last_text === "string" ? last_text.trim() : "";
	if (!valid_day(first) || !valid_day(last)) return { error: __("Enter the first and the last day.") };
	if (last < first) return { error: __("The last day must not be before the first.") };
	const period = parse_period(period_text({ first, last }));
	if (!period) return { error: __("A custom period has at most {0} days.", [MAX_PERIOD_DAYS]) };
	return { period };
}

// What the step buttons say to a screen reader: a month steps by months, a range by its own length.
export function step_labels(period) {
	return period && period.month !== undefined
		? { previous: __("Previous month"), next: __("Next month") }
		: { previous: __("Previous period"), next: __("Next period") };
}

// The period as a person reads it: a month by its name, a range by its two days. `desk` gives the name of a month
// in the desk's language and a day in the user's date format (desk_names); without it the period is written as the
// URL writes it.
export function period_label(period, desk = {}) {
	if (!period) return "";
	const month_name = desk.month_name || ((month) => month);
	const user_date = desk.user_date || ((day) => day);
	if (period.month !== undefined) return month_name(period.month);
	return __("{0} to {1}", [user_date(period.first), user_date(period.last)]);
}

// The names the desk gives: moment carries the desk's locale, and frappe.datetime.str_to_user writes a day in the
// user's date format (frappe/public/js/frappe/utils/datetime.js at v16.61.0). Outside the desk both hand their
// value back.
export function desk_names(globals = globalThis) {
	const { moment, frappe } = globals;
	const datetime = frappe && frappe.datetime;
	return {
		month_name: (month) => (moment ? moment(month, "YYYY-MM").format("MMMM YYYY") : month),
		user_date: (day) => (datetime && datetime.str_to_user ? datetime.str_to_user(day) : day),
	};
}
