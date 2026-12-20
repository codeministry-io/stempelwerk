import { describe, expect, test } from "bun:test";
import { DEFAULT_NUMBERS, clock, count_text, day_text, desk_locale, desk_numbers, hours_text, relative_time, time_text } from "../../public/js/import/format.js";

const GERMAN = { decimal: ",", group: "." };

describe("durations of an entry", () => {
	test.each([
		[0, "0:00"],
		[0.5, "0:30"],
		[1.25, "1:15"],
		[1.7833333333, "1:47"],
		[7.9999, "8:00"],
		[26, "26:00"],
		[100.01, "100:01"],
	])("%p hours are written %p", (hours, text) => {
		expect(clock(hours)).toBe(text);
	});

	test.each([[null], [undefined], ["1.5"], [Number.NaN], [Number.POSITIVE_INFINITY], [-1]])(
		"%p is no duration and is never shown as one",
		(hours) => {
			expect(clock(hours)).toBe("");
		}
	);
});

describe("sums", () => {
	test("hours are a decimal with two places and the unit, in the separators of the site", () => {
		expect(hours_text(39.25, GERMAN)).toBe("39,25 h");
		expect(hours_text(41.5, DEFAULT_NUMBERS)).toBe("41.50 h");
		expect(hours_text(0, GERMAN)).toBe("0,00 h");
		expect(hours_text(1234.005, GERMAN)).toBe("1.234,01 h");
		expect(hours_text(1234567.5, DEFAULT_NUMBERS)).toBe("1,234,567.50 h");
		expect(hours_text(2, { decimal: ".", group: "" })).toBe("2.00 h");
	});

	test("a count is a whole number with the group separator of the site", () => {
		expect(count_text(48, GERMAN)).toBe("48");
		expect(count_text(12345, GERMAN)).toBe("12.345");
		expect(count_text(0, DEFAULT_NUMBERS)).toBe("0");
	});

	test.each([[null], [undefined], ["3"], [Number.NaN], [-2]])("%p is no number and stays empty, never zero", (value) => {
		expect(hours_text(value, GERMAN)).toBe("");
		expect(count_text(value, GERMAN)).toBe("");
	});

	test("a count is whole", () => {
		expect(count_text(1.5, GERMAN)).toBe("");
	});
});

describe("the numbers of the desk", () => {
	test("the separators come from the number format of the site", () => {
		const globals = {
			frappe: { boot: { sysdefaults: { number_format: "#.###,##" } } },
			get_number_format: () => "#.###,##",
			get_number_format_info: (format) => (format === "#.###,##" ? { decimal_str: ",", group_sep: "." } : null),
		};
		expect(desk_numbers(globals)).toEqual(GERMAN);
	});

	test("outside the desk the desk's own fallback format stands", () => {
		expect(desk_numbers({})).toBe(DEFAULT_NUMBERS);
		expect(desk_numbers({ frappe: { boot: {} } })).toBe(DEFAULT_NUMBERS);
		expect(DEFAULT_NUMBERS).toEqual({ decimal: ".", group: "," });
	});

	test("the language is that of the desk, English without one", () => {
		expect(desk_locale({ frappe: { boot: { lang: "de" } } })).toBe("de");
		expect(desk_locale({ frappe: { boot: {} } })).toBe("en");
		expect(desk_locale({})).toBe("en");
	});
});

describe("days and times", () => {
	test("a day is its weekday and its day and month in the language of the desk", () => {
		expect(day_text("2026-12-01", "de")).toBe("Di 01.12.");
		expect(day_text("2026-12-02", "de")).toBe("Mi 02.12.");
		expect(day_text("2026-12-01", "en")).toBe("Tue 12/01");
	});

	test("a language the browser does not know falls back to English", () => {
		expect(day_text("2026-12-01", "not a language")).toBe("Tue 12/01");
	});

	test.each([[null], [""], ["01.12.2026"], ["2026-02-30"], [20261201]])("%p is no day and is shown as it is", (day) => {
		expect(day_text(day, "de")).toBe(day === null ? "" : String(day));
	});

	test("a moment is written as its hour and minute", () => {
		expect(time_text(new Date(2026, 11, 2, 8, 12, 59))).toBe("08:12");
		expect(time_text(new Date(2026, 11, 2, 17, 5))).toBe("17:05");
		expect(time_text(null)).toBe("");
		expect(time_text(new Date(Number.NaN))).toBe("");
	});
});

describe("a time of the server in words", () => {
	const TIME = "2026-12-02 08:00:00.123456";

	test("is what the desk says, which holds prettyDate under frappe.datetime and nowhere else", () => {
		const asked = [];
		const frappe = { datetime: { prettyDate: (time) => asked.push(time) && "12 minutes ago" } };
		expect(relative_time(TIME, { frappe })).toBe("12 minutes ago");
		expect(asked).toEqual([TIME]);
	});

	test.each([
		["outside the desk", {}],
		["without the function", { frappe: { datetime: {} } }],
		["when the desk has no words for it, as for a time ahead of its clock", { frappe: { datetime: { prettyDate: () => "" } } }],
	])("is written to the minute %s", (_case, globals) => {
		expect(relative_time(TIME, globals)).toBe("2026-12-02 08:00");
	});

	test("is nothing for no time", () => {
		expect(relative_time(null, {})).toBe("");
	});
});
