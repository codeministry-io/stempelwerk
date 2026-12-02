import { describe, expect, test } from "bun:test";
import {
	DEFAULT_NUMBERS,
	clock,
	currency_text,
	decimal_text,
	desk_numbers,
	duration_text,
	hours_text,
	signed_clock,
} from "../../public/js/billing/format.js";

const GERMAN = { decimal: ",", group: ".", indian: false, precision: 2, symbol: "€", symbol_on_right: true };

// A stand-in for the globals of the desk that format.js reads (frappe/public/js/frappe/utils/number_format.js at
// v16.61.0): the number format of the site or of a currency, its separators, and the currency's symbol.
function desk({ format = "#.###,##", currency = "EUR", symbol = "€", right = 1, precision = 2, hidden = false } = {}) {
	const asked = [];
	const infos = {
		"#.###,##": { decimal_str: ",", group_sep: "." },
		"#,###.##": { decimal_str: ".", group_sep: "," },
		"#,##,###.##": { decimal_str: ".", group_sep: "," },
		"#,###": { decimal_str: "", group_sep: "," },
	};
	return {
		asked,
		frappe: {
			boot: { sysdefaults: { currency, currency_precision: precision, number_format: format } },
			model: {
				get_value: (doctype, name, field) => {
					asked.push([doctype, name, field]);
					return field === "symbol_on_right" ? right : undefined;
				},
			},
		},
		get_number_format: (name) => {
			asked.push(["format", name]);
			return format;
		},
		get_number_format_info: (name) => {
			const info = { ...infos[name] };
			info.precision = info.decimal_str ? name.split(info.decimal_str)[1].length : 0;
			return info;
		},
		get_currency_symbol: (name) => (hidden ? null : name === currency ? symbol : name),
	};
}

describe("clock", () => {
	test("whole minutes as h:mm, hours not wrapped at a day", () => {
		expect(clock(0)).toBe("0:00");
		expect(clock(4500)).toBe("1:15");
		expect(clock(90000)).toBe("25:00");
	});

	test("leftover seconds are shown, not dropped", () => {
		expect(clock(4110)).toBe("1:08:30");
		expect(clock(5)).toBe("0:00:05");
	});

	test("what is not a whole, non-negative number of seconds gives no text", () => {
		for (const value of [-1, 1.5, Number.NaN, "60", null, undefined]) expect(clock(value)).toBe("");
	});

	test("a difference always carries its sign", () => {
		expect(signed_clock(420)).toBe("+0:07");
		expect(signed_clock(0)).toBe("+0:00");
		expect(signed_clock(-4530)).toBe("-1:15:30");
		expect(signed_clock(0.5)).toBe("");
	});
});

describe("duration_text", () => {
	const duration = {
		recorded: 4080,
		billed: 4500,
		difference: 420,
		recorded_text: "1:08",
		billed_text: "1:15",
		difference_text: "+0:07",
	};

	test("prefers the server's own text", () => {
		expect(duration_text(duration)).toBe("1:15");
		expect(duration_text(duration, "recorded")).toBe("1:08");
		expect(duration_text({ ...duration, difference_text: "+0:07:00" }, "difference")).toBe("+0:07:00");
	});

	test("formats the seconds where the answer carries no text", () => {
		expect(duration_text({ billed: 4110 })).toBe("1:08:30");
		expect(duration_text({ difference: -60 }, "difference")).toBe("-0:01");
	});

	test("nothing to show gives no text", () => {
		expect(duration_text(null)).toBe("");
		expect(duration_text({}, "recorded")).toBe("");
	});
});

describe("decimal_text", () => {
	test("groups and separates the fixed-point text exactly as the site's format says", () => {
		expect(decimal_text("1250", 2, GERMAN)).toBe("1.250,00");
		expect(decimal_text("1234567.5", 2, GERMAN)).toBe("1.234.567,50");
		expect(decimal_text("12.5", 2, DEFAULT_NUMBERS)).toBe("12.50");
		expect(decimal_text("999", 0, DEFAULT_NUMBERS)).toBe("999");
	});

	test("rounds half up on the digits, never through a float", () => {
		// 0.1 + 0.2 as a float is 0.30000000000000004; the text stays exact.
		expect(decimal_text("0.305", 2, DEFAULT_NUMBERS)).toBe("0.31");
		expect(decimal_text("9999999999999999.995", 2, DEFAULT_NUMBERS)).toBe("10,000,000,000,000,000.00");
		expect(decimal_text("1.994", 2, DEFAULT_NUMBERS)).toBe("1.99");
		expect(decimal_text("2.5", 0, DEFAULT_NUMBERS)).toBe("3");
		expect(decimal_text("-0.004", 2, DEFAULT_NUMBERS)).toBe("0.00");
		expect(decimal_text("-1234.5", 1, GERMAN)).toBe("-1.234,5");
	});

	test("groups the Indian way when the site's format is #,##,###.##", () => {
		expect(decimal_text("1234567", 2, { ...DEFAULT_NUMBERS, indian: true })).toBe("12,34,567.00");
		expect(decimal_text("999", 2, { ...DEFAULT_NUMBERS, indian: true })).toBe("999.00");
	});

	test("a format without separators shows the bare digits", () => {
		expect(decimal_text("1234.5", 0, { ...DEFAULT_NUMBERS, group: "", decimal: "" })).toBe("1235");
	});

	test("what is not fixed-point text gives no text, so nothing wrong is shown", () => {
		for (const value of ["1e3", "", " 1", "1,5", 12.5, null, "abc", "1."]) {
			expect(decimal_text(value, 2, DEFAULT_NUMBERS)).toBe("");
		}
	});
});

describe("hours and currency", () => {
	test("hours with two places and the unit", () => {
		expect(hours_text("37.5", GERMAN)).toBe("37,50 h");
		expect(hours_text("0.25", DEFAULT_NUMBERS, 1)).toBe("0.3 h");
		expect(hours_text("x", GERMAN)).toBe("");
	});

	test("an amount with the currency's symbol on its side", () => {
		expect(currency_text("1250", GERMAN)).toBe("1.250,00 €");
		expect(currency_text("1250", { ...GERMAN, symbol_on_right: false })).toBe("€ 1.250,00");
		expect(currency_text("1250", { ...GERMAN, symbol: null })).toBe("1.250,00");
		expect(currency_text("12x", GERMAN)).toBe("");
	});
});

describe("desk_numbers", () => {
	test("reads the separators of the site's number format and the symbol of its currency", () => {
		const globals = desk();
		expect(desk_numbers(globals)).toEqual({ ...GERMAN, currency: "EUR" });
		expect(globals.asked).toContainEqual(["format", "EUR"]);
		expect(globals.asked).toContainEqual([":Currency", "EUR", "symbol_on_right"]);
	});

	test("takes a currency named by the caller, the Indian grouping, and a hidden symbol", () => {
		const numbers = desk_numbers(desk({ format: "#,##,###.##", right: 0, hidden: true }), "INR");
		expect(numbers).toMatchObject({ indian: true, currency: "INR", symbol: null, symbol_on_right: false });
	});

	test("the format's own precision when the site names no currency precision", () => {
		expect(desk_numbers(desk({ format: "#,###", precision: 0 })).precision).toBe(0);
		expect(desk_numbers(desk({ format: "#,###.##", precision: undefined })).precision).toBe(2);
	});

	test("without the desk, plain defaults instead of an error", () => {
		expect(desk_numbers({})).toEqual(DEFAULT_NUMBERS);
		expect(desk_numbers({ frappe: {} })).toEqual(DEFAULT_NUMBERS);
	});
});
