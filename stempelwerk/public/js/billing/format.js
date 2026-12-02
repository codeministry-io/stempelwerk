// How the billing page writes the server's numbers: durations as "h:mm", hours as a decimal and amounts in the
// currency of the answer, with the separators and the symbol the desk uses (design.md, "Zahlen").
//
// The server sends every amount and every count of hours as fixed-point text ("1250.00", "37.5"), so that nothing
// is lost on the way. The desk's own format_currency and format_number parse that text into a float first
// (flt in frappe/public/js/frappe/utils/number_format.js at v16.61.0); here the digits are grouped and rounded as
// text instead, so an amount is shown exactly as the server computed it. Only the separators, the precision and
// the symbol come from the desk, read once through desk_numbers, the one seam to the desk's globals, so the
// formatting itself is tested without it.

// What the page shows when the desk does not tell: the desk's own fallback format "#,###.##" and no symbol.
export const DEFAULT_NUMBERS = Object.freeze({
	decimal: ".",
	group: ",",
	indian: false,
	precision: 2,
	currency: null,
	symbol: null,
	symbol_on_right: false,
});

const FIXED_POINT = /^(-?)(\d+)(?:\.(\d+))?$/;
const INDIAN_FORMAT = "#,##,###.##";

function whole_seconds(seconds) {
	return Number.isInteger(seconds) && seconds >= 0;
}

// A duration as "h:mm", hours not wrapped at a day, with ":ss" when seconds are left over: the same rule as
// stempelwerk.billing.rounding.clock on the server, for the answers that carry seconds without their text.
export function clock(seconds) {
	if (!whole_seconds(seconds)) return "";
	const minutes = Math.floor(seconds / 60);
	const rest = seconds % 60;
	const text = `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, "0")}`;
	return rest ? `${text}:${String(rest).padStart(2, "0")}` : text;
}

// A difference as "+h:mm" or "-h:mm", always with its sign, so "+0:07" reads as added time at a glance.
export function signed_clock(seconds) {
	if (!Number.isInteger(seconds)) return "";
	return (seconds < 0 ? "-" : "+") + clock(Math.abs(seconds));
}

// One part of a duration of the server's answer ("recorded", "billed" or "difference"): the server's own text
// where the answer carries it, the formatted seconds where it does not.
export function duration_text(duration, part = "billed") {
	if (!duration) return "";
	const text = duration[`${part}_text`];
	if (typeof text === "string") return text;
	return part === "difference" ? signed_clock(duration[part]) : clock(duration[part]);
}

// Adds one to a string of digits, carrying as on paper.
function increment(digits) {
	const out = digits.split("");
	let index = out.length - 1;
	while (index >= 0 && out[index] === "9") out[index--] = "0";
	if (index < 0) return `1${out.join("")}`;
	out[index] = String(Number(out[index]) + 1);
	return out.join("");
}

function group(integer, separator, indian) {
	if (!separator) return integer;
	// The Indian grouping keeps three digits at the right and pairs before them, as the desk does for its format.
	const head = indian ? integer.slice(0, -3) : integer;
	const size = indian ? 2 : 3;
	const groups = [];
	for (let end = head.length; end > 0; end -= size) groups.unshift(head.slice(Math.max(0, end - size), end));
	if (indian) groups.push(integer.slice(-3));
	return groups.filter(Boolean).join(separator);
}

// Fixed-point text with `places` decimal places in the site's format, rounded half up on the digits; no text for
// a value that is not fixed-point text, so a wrong number is never shown in place of a missing one.
export function decimal_text(text, places, numbers) {
	const match = typeof text === "string" ? FIXED_POINT.exec(text) : null;
	if (!match) return "";
	const [, sign, whole, fraction = ""] = match;
	let digits = whole + fraction.padEnd(places, "0").slice(0, places);
	if (fraction.length > places && fraction[places] >= "5") digits = increment(digits);
	const integer = digits.slice(0, digits.length - places).replace(/^0+(?=\d)/, "") || "0";
	const decimals = digits.slice(digits.length - places);
	const negative = sign && /[1-9]/.test(digits);
	const grouped = group(integer, numbers.group, numbers.indian);
	return `${negative ? "-" : ""}${grouped}${places && numbers.decimal ? numbers.decimal + decimals : ""}`;
}

// Hours as a decimal with the unit, two places unless the caller says otherwise: "37,50 h".
export function hours_text(text, numbers, places = 2) {
	const value = decimal_text(text, places, numbers);
	return value ? __("{0} h", [value]) : "";
}

// An amount in the site's currency, with the symbol on the side the currency names, as format_currency does.
export function currency_text(text, numbers) {
	const value = decimal_text(text, numbers.precision, numbers);
	if (!value || !numbers.symbol) return value;
	return numbers.symbol_on_right ? `${value} ${numbers.symbol}` : `${numbers.symbol} ${value}`;
}

// The separators, precision and currency symbol of the site, read from the desk's globals (number_format.js at
// v16.61.0: get_number_format, get_number_format_info, get_currency_symbol, the Currency's symbol_on_right and
// frappe.boot.sysdefaults). `currency` defaults to the site's default currency.
export function desk_numbers(globals = globalThis, currency) {
	const { frappe } = globals;
	const sysdefaults = frappe && frappe.boot && frappe.boot.sysdefaults;
	if (!sysdefaults) return DEFAULT_NUMBERS;
	const name = currency || sysdefaults.currency;
	const format = globals.get_number_format(name);
	const info = globals.get_number_format_info(format);
	return {
		decimal: info.decimal_str,
		group: info.group_sep,
		indian: format === INDIAN_FORMAT,
		precision: sysdefaults.currency_precision || info.precision,
		currency: name,
		symbol: globals.get_currency_symbol(name),
		symbol_on_right: Boolean(frappe.model.get_value(":Currency", name, "symbol_on_right")),
	};
}

// The numbers for the amounts of one answer, in the currency the answer names (stempelwerk.api_contract.Currency:
// code, symbol, symbol_on_right, precision, number_format). The server says what its amounts are in, so a company
// whose currency is not the site's default is never written in the wrong one. The separators of the currency's
// number format are read by the desk's own get_number_format_info, as desk_numbers reads the site's; without the
// desk the plain ones stand. An answer without a currency keeps the site's numbers.
export function currency_numbers(currency, globals = globalThis) {
	if (!currency) return desk_numbers(globals);
	const format = currency.number_format;
	const info = typeof globals.get_number_format_info === "function" ? globals.get_number_format_info(format) : null;
	return {
		decimal: info ? info.decimal_str : DEFAULT_NUMBERS.decimal,
		group: info ? info.group_sep : DEFAULT_NUMBERS.group,
		indian: format === INDIAN_FORMAT,
		precision: currency.precision,
		currency: currency.code,
		symbol: currency.symbol || currency.code,
		symbol_on_right: Boolean(currency.symbol_on_right),
	};
}
