// How the import overview writes the server's numbers and days: the duration of an entry as "h:mm", a sum of hours
// as a decimal, a count, a day with its weekday and a moment as its hour and minute.
//
// The server sends hours as a number (stempelwerk/api_contract.py, Total and Entry) and never an amount: the page
// knows no currency. Only the separators and the language come from the desk, read through desk_numbers and
// desk_locale, the seams to the desk's globals, so the formatting itself is tested without it. A value that is not
// what it should be is written as nothing, so a wrong number is never shown in place of a missing one.

// What the page shows when the desk does not tell: the desk's own fallback format "#,###.##".
export const DEFAULT_NUMBERS = Object.freeze({ decimal: ".", group: "," });

function amount(value) {
	return typeof value === "number" && Number.isFinite(value) && value >= 0;
}

// The duration of an entry as "h:mm", to the minute, hours not wrapped at a day.
export function clock(hours) {
	if (!amount(hours)) return "";
	const minutes = Math.round(hours * 60);
	return `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, "0")}`;
}

function grouped(digits, separator) {
	return separator ? digits.replace(/\B(?=(\d{3})+$)/g, separator) : digits;
}

// A number of entries, whole, with the group separator of the site.
export function count_text(value, numbers) {
	return amount(value) && Number.isInteger(value) ? grouped(String(value), numbers.group) : "";
}

// A sum of hours as a decimal with two places and the unit: "39,25 h". The unit is the symbol of the hour, the
// same in every language, so it is no text to translate.
export function hours_text(value, numbers) {
	if (!amount(value)) return "";
	const [whole, fraction] = value.toFixed(2).split(".");
	return `${grouped(whole, numbers.group)}${numbers.decimal}${fraction} h`;
}

// A number of entries with its word: "1 entry", "48 entries".
export function entries_text(value, numbers) {
	const count = count_text(value, numbers);
	if (!count) return "";
	return value === 1 ? __("1 entry") : __("{0} entries", [count]);
}

// The separators of the site, read from the desk's globals (get_number_format and get_number_format_info in
// frappe/public/js/frappe/utils/number_format.js at v16.61.0, which read frappe.boot.sysdefaults).
export function desk_numbers(globals = globalThis) {
	const { frappe } = globals;
	if (!(frappe && frappe.boot && frappe.boot.sysdefaults)) return DEFAULT_NUMBERS;
	const info = globals.get_number_format_info(globals.get_number_format());
	return { decimal: info.decimal_str, group: info.group_sep };
}

// The language of the desk (frappe.boot.lang), English outside it.
export function desk_locale(globals = globalThis) {
	const { frappe } = globals;
	return (frappe && frappe.boot && frappe.boot.lang) || "en";
}

const DAY = /^([1-9][0-9]{3})-([0-9]{2})-([0-9]{2})$/;

// The browser's own formatter of dates in a language, in UTC, in English for a language it does not know.
export function formatter(locale, options) {
	try {
		return new Intl.DateTimeFormat(locale, { ...options, timeZone: "UTC" });
	} catch {
		return new Intl.DateTimeFormat("en", { ...options, timeZone: "UTC" });
	}
}

// A day ("YYYY-MM-DD") as its short weekday and its day and month in the language given: "Di 01.12.". The day is
// a date of the site, not a moment, so it is formatted in UTC and no time zone can move it. Text that is no day
// is handed back as it is.
export function day_text(day, locale) {
	const parts = typeof day === "string" ? DAY.exec(day) : null;
	const date = parts ? new Date(Date.UTC(Number(parts[1]), Number(parts[2]) - 1, Number(parts[3]))) : null;
	if (!date || date.toISOString().slice(0, 10) !== day) return day === null || day === undefined ? "" : String(day);
	const weekday = formatter(locale, { weekday: "short" }).format(date);
	return `${weekday} ${formatter(locale, { day: "2-digit", month: "2-digit" }).format(date)}`;
}

// A time of the server ("YYYY-MM-DD HH:mm:ss.ffffff", in the zone of the site) in the words of the desk: "12 minutes
// ago". The desk of v16.61.0 holds prettyDate under frappe.datetime and no longer as a global
// (frappe/public/js/frappe/utils/pretty_date.js). Where it has no words, the time is written to the minute.
export function relative_time(time, globals = globalThis) {
	if (typeof time !== "string") return "";
	const { frappe } = globals;
	const pretty = frappe && frappe.datetime && frappe.datetime.prettyDate;
	return (typeof pretty === "function" && pretty(time)) || time.slice(0, 16);
}

// A moment of the browser's clock as "08:12".
export function time_text(date) {
	if (!(date instanceof Date) || Number.isNaN(date.getTime())) return "";
	return `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
}
