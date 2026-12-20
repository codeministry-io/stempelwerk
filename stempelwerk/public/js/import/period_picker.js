// The decisions of the period picker that need no page: the months of a year and which of them can be chosen, the
// quick choice, where the keys move, how a custom range is read and what the step buttons are called.
// PeriodPicker.vue only binds them to its markup.
//
// The names of the months come from the browser (Intl) in the language of the user. The desk's moment does not know
// them: the desk sets it to English for everybody (frappe/public/js/frappe/desk.js:639 at v16.61.0).

import { desk_locale, formatter } from "./format.js";
import { MAX_PERIOD_DAYS, parse_period, period_text, shift_period } from "./route.js";

const FIRST_YEAR = 1000;
const LAST_YEAR = 9999;

function first_day(month) {
	const [year, number] = month.split("-").map(Number);
	return new Date(Date.UTC(year, number - 1, 1));
}

function month_of(year, index) {
	return `${year}-${String(index + 1).padStart(2, "0")}`;
}

function year_of(day) {
	return Number(day.slice(0, 4));
}

// The twelve short names, without the dot some languages put behind them.
export function month_names(locale) {
	const short = formatter(locale, { month: "short" });
	return Array.from({ length: 12 }, (_, index) => short.format(first_day(month_of(2000, index))).replace(/\.$/, ""));
}

function month_name(month, locale) {
	return formatter(locale, { month: "long", year: "numeric" }).format(first_day(month));
}

// The months of a year as the grid shows them: the short name, the full one to be read, whether the month is the
// period shown, whether it is the running one of the site (`today`, "YYYY-MM-DD" or null), and whether it lies after
// that and cannot be chosen. A month the address names is never out of reach, whatever the day.
export function year_months(year, period, today, locale) {
	const running = today ? today.slice(0, 7) : null;
	const shown = period && period.month;
	return month_names(locale).map((name, index) => {
		const month = month_of(year, index);
		const selected = month === shown;
		return {
			month,
			name,
			label: month_name(month, locale),
			selected,
			running: month === running,
			disabled: !selected && running !== null && month > running,
		};
	});
}

// The year the period lies in, that of its last day for a range; without a period the running one, or null.
export function shown_year(period, today) {
	const day = period ? period.month || period.last : today;
	return day ? year_of(day) : null;
}

// Whether there is a year before and after `year` to go to: up to the running one, or to that of the period shown.
export function year_steps(year, period, today) {
	const last = today ? Math.max(year_of(today), shown_year(period, today)) : LAST_YEAR;
	return { previous: year > FIRST_YEAR, next: year < last };
}

// The month that is the stop of the Tab key: the one shown, else the running one, else the first.
export function start_month(months) {
	const selected = months.findIndex((month) => month.selected);
	return selected >= 0 ? selected : Math.max(0, months.findIndex((month) => month.running));
}

// Where a key moves to from the month at `index` in a grid of `columns`, or null for another key and for a step out
// of the year or onto a month that cannot be chosen.
export function month_key(key, index, columns, months) {
	if (key === "End") return months.findLastIndex((month) => !month.disabled);
	if (key === "Home") return months.findIndex((month) => !month.disabled);
	const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -columns, ArrowDown: columns }[key];
	const target = step === undefined ? undefined : months[index + step];
	return target && !target.disabled ? index + step : null;
}

// The periods a person asks for most, from the day of the site; none while the desk does not tell it. The quarter is
// the whole one of the calendar, the year ends today.
export function quick_choices(period, today) {
	if (!today) return [];
	const month = { month: today.slice(0, 7) };
	const year = year_of(today);
	const first = Math.floor((Number(today.slice(5, 7)) - 1) / 3) * 3;
	const last_day = new Date(Date.UTC(year, first + 3, 0)).toISOString().slice(0, 10);
	const shown = period_text(period);
	return [
		{ key: "month", label: __("This month"), period: month },
		{ key: "previous_month", label: __("Previous month"), period: shift_period(month, -1) },
		{ key: "quarter", label: __("This quarter"), period: { first: `${month_of(year, first)}-01`, last: last_day } },
		{ key: "year", label: __("This year"), period: { first: `${year}-01-01`, last: today } },
	].map((choice) => ({ ...choice, selected: period_text(choice.period) === shown }));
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

// The names in the language of the desk: a month by the browser, a day by frappe.datetime.str_to_user in the user's
// date format (frappe/public/js/frappe/utils/datetime.js at v16.61.0). Outside the desk the month is English and the
// day stays as it is.
export function desk_names(globals = globalThis) {
	const { frappe } = globals;
	const datetime = frappe && frappe.datetime;
	return {
		month_name: (month) => month_name(month, desk_locale(globals)),
		user_date: (day) => (datetime && datetime.str_to_user ? datetime.str_to_user(day) : day),
	};
}
