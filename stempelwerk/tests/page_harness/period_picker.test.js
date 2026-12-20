import { describe, expect, test } from "bun:test";
import { create_date_control, in_date_picker } from "../../public/js/import/date_control.js";
import { parse_period, period_text } from "../../public/js/import/route.js";
import {
	desk_names,
	month_key,
	month_names,
	parse_range,
	period_label,
	quick_choices,
	shown_year,
	start_month,
	step_labels,
	year_months,
	year_steps,
} from "../../public/js/import/period_picker.js";

describe("the names of the months", () => {
	test("are short, in the language of the user and without a dot", () => {
		expect(month_names("de")).toEqual(["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"]);
		expect(month_names("en")).toEqual(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]);
		expect(month_names("fr").some((name) => name.includes("."))).toBe(false);
	});

	test("a language the browser does not know gives the English ones", () => {
		expect(month_names("no_such-language")[2]).toBe("Mar");
	});
});

describe("the months of a year", () => {
	const months = (year, period, today = "2026-11-18") => year_months(year, period, today, "de");

	test("twelve, each with its short name to show and its full name to read", () => {
		const all = months(2026, { month: "2026-03" });
		expect(all).toHaveLength(12);
		expect(all[2]).toEqual({ month: "2026-03", name: "Mär", label: "März 2026", selected: true, running: false, disabled: false });
		expect(all.filter((month) => month.selected)).toHaveLength(1);
	});

	test("the running month is marked and those after it cannot be chosen", () => {
		const all = months(2026, { month: "2026-10" });
		expect(all.filter((month) => month.running).map((month) => month.month)).toEqual(["2026-11"]);
		expect(all.filter((month) => month.disabled).map((month) => month.month)).toEqual(["2026-12"]);
		expect(months(2025, null).some((month) => month.disabled || month.running)).toBe(false);
	});

	test("a month after the running one that the address names is shown as chosen, not as out of reach", () => {
		const all = months(2027, { month: "2027-02" });
		expect(all[1]).toMatchObject({ selected: true, disabled: false });
		expect(all[0].disabled).toBe(true);
	});

	test("a range chooses no month, and without the day of the site none is out of reach", () => {
		expect(months(2026, { first: "2026-11-03", last: "2026-11-20" }).some((month) => month.selected)).toBe(false);
		expect(months(2026, null, null).some((month) => month.disabled || month.running)).toBe(false);
	});

	test("the picker opens at the year of the period: that of the month, or of the last day of a range", () => {
		expect(shown_year({ month: "2024-03" }, "2026-11-18")).toBe(2024);
		expect(shown_year({ first: "2025-12-20", last: "2026-01-10" }, "2026-11-18")).toBe(2026);
		expect(shown_year(null, "2026-11-18")).toBe(2026);
		expect(shown_year(null, null)).toBeNull();
	});

	test("the years end at the running one, or at the one shown, and at the first the contract takes", () => {
		expect(year_steps(2026, { month: "2026-10" }, "2026-11-18")).toEqual({ previous: true, next: false });
		expect(year_steps(2025, { month: "2026-10" }, "2026-11-18")).toEqual({ previous: true, next: true });
		expect(year_steps(2026, { month: "2027-02" }, "2026-11-18")).toEqual({ previous: true, next: true });
		expect(year_steps(1000, null, "2026-11-18")).toEqual({ previous: false, next: true });
		expect(year_steps(2026, null, null)).toEqual({ previous: true, next: true });
		expect(year_steps(9999, null, null)).toEqual({ previous: true, next: false });
	});
});

describe("the keys in the months", () => {
	const year = (period, today = "2026-11-18") => year_months(2026, period, today, "en");

	test("the stop of the Tab key is the chosen month, else the running one, else the first", () => {
		expect(start_month(year({ month: "2026-03" }))).toBe(2);
		expect(start_month(year(null))).toBe(10);
		expect(start_month(year_months(2025, null, "2026-11-18", "en"))).toBe(0);
	});

	test("the arrows move by a month and by a row of the columns shown", () => {
		const months = year(null);
		expect(month_key("ArrowRight", 4, 4, months)).toBe(5);
		expect(month_key("ArrowLeft", 4, 4, months)).toBe(3);
		expect(month_key("ArrowDown", 1, 4, months)).toBe(5);
		expect(month_key("ArrowUp", 5, 4, months)).toBe(1);
		expect(month_key("ArrowDown", 1, 3, months)).toBe(4);
	});

	test("Home and End go to the first and the last month that can be chosen", () => {
		expect(month_key("Home", 5, 4, year(null))).toBe(0);
		expect(month_key("End", 5, 4, year(null))).toBe(10);
	});

	test("no key leaves the year or lands on a month out of reach, and any other key is left alone", () => {
		const months = year(null);
		expect(month_key("ArrowLeft", 0, 4, months)).toBeNull();
		expect(month_key("ArrowUp", 2, 4, months)).toBeNull();
		expect(month_key("ArrowRight", 10, 4, months)).toBeNull();
		expect(month_key("ArrowDown", 9, 4, months)).toBeNull();
		expect(month_key("a", 5, 4, months)).toBeNull();
	});
});

describe("the quick choice", () => {
	const spans = (today) => quick_choices(null, today).map((choice) => [choice.key, choice.period]);

	test("this month, the one before, this quarter and this year up to today", () => {
		expect(spans("2026-11-18")).toEqual([
			["month", { month: "2026-11" }],
			["previous_month", { month: "2026-10" }],
			["quarter", { first: "2026-10-01", last: "2026-12-31" }],
			["year", { first: "2026-01-01", last: "2026-11-18" }],
		]);
		expect(quick_choices(null, "2026-11-18").map((choice) => choice.label)).toEqual(["This month", "Previous month", "This quarter", "This year"]);
	});

	test("every quarter has its own first and last day, and January looks back into the year before", () => {
		const quarter = (today) => quick_choices(null, today)[2].period;
		expect(quarter("2026-01-01")).toEqual({ first: "2026-01-01", last: "2026-03-31" });
		expect(quarter("2026-06-30")).toEqual({ first: "2026-04-01", last: "2026-06-30" });
		expect(quarter("2026-08-15")).toEqual({ first: "2026-07-01", last: "2026-09-30" });
		expect(quick_choices(null, "2027-01-05")[1].period).toEqual({ month: "2026-12" });
	});

	test("every span is a period the contract takes, also at the end of a leap year", () => {
		for (const today of ["2028-12-31", "2026-01-01", "2026-02-28"]) {
			for (const { period } of quick_choices(null, today)) expect(parse_period(period_text(period))).toEqual(period);
		}
	});

	test("the one that is the period shown is pressed, and without the day of the site there is none", () => {
		const pressed = (period) => quick_choices(period, "2026-11-18").filter((choice) => choice.selected).map((choice) => choice.key);
		expect(pressed({ month: "2026-10" })).toEqual(["previous_month"]);
		expect(pressed({ first: "2026-10-01", last: "2026-12-31" })).toEqual(["quarter"]);
		expect(pressed({ month: "2026-01" })).toEqual([]);
		expect(quick_choices(null, null)).toEqual([]);
	});
});

describe("the custom range", () => {
	test("two days in order become a period", () => {
		expect(parse_range("2026-11-03", "2026-11-20")).toEqual({ period: { first: "2026-11-03", last: "2026-11-20" } });
		expect(parse_range(" 2026-11-03 ", "2026-11-03")).toEqual({ period: { first: "2026-11-03", last: "2026-11-03" } });
	});

	test("a missing day, a reversed or too long range is said, not sent", () => {
		expect(parse_range("", "2026-11-20").error).toBe("Enter the first and the last day.");
		expect(parse_range("2026-11-03", undefined).error).toBe("Enter the first and the last day.");
		expect(parse_range("2026-11-20", "2026-11-03").error).toBe("The last day must not be before the first.");
		expect(parse_range("2025-01-01", "2026-11-03").error).toBe("A custom period has at most 366 days.");
		expect(parse_range("2026-13-01", "2026-13-02").error).toBe("Enter the first and the last day.");
	});
});

describe("labels and container", () => {
	test("a month steps by months, a range by its own length", () => {
		expect(step_labels({ month: "2026-11" })).toEqual({ previous: "Previous month", next: "Next month" });
		expect(step_labels({ first: "2026-11-01", last: "2026-11-10" })).toEqual({
			previous: "Previous period",
			next: "Next period",
		});
	});

	test("a month is named in the language of the desk, a range by its two days in the user's format", () => {
		const desk = { month_name: (month) => `<${month}>`, user_date: (day) => day.split("-").reverse().join(".") };
		expect(period_label({ month: "2026-12" }, desk)).toBe("<2026-12>");
		expect(period_label({ first: "2026-12-01", last: "2026-12-14" }, desk)).toBe("01.12.2026 to 14.12.2026");
		expect(period_label(null, desk)).toBe("");
	});

	test("outside the desk the period is written as the address writes it", () => {
		expect(period_label({ month: "2026-12" })).toBe("2026-12");
		expect(period_label({ first: "2026-12-01", last: "2026-12-14" })).toBe("2026-12-01 to 2026-12-14");
	});

	test("the months are named in the language of the desk, not by its moment, which speaks English in every desk", () => {
		const globals = {
			moment: () => ({ format: () => "never asked" }),
			frappe: { boot: { lang: "de" }, datetime: { str_to_user: (day) => `user:${day}` } },
		};
		const desk = desk_names(globals);
		expect(desk.month_name("2026-12")).toBe("Dezember 2026");
		expect(desk.month_name("2026-03")).toBe("März 2026");
		expect(desk.user_date("2026-12-01")).toBe("user:2026-12-01");
		const bare = desk_names({});
		expect(bare.month_name("2026-12")).toBe("December 2026");
		expect(bare.user_date("2026-12-01")).toBe("2026-12-01");
		expect(desk_names({ frappe: {} }).user_date("2026-12-01")).toBe("2026-12-01");
	});
});

describe("the date control adapter", () => {
	function fake_frappe() {
		const made = [];
		return {
			made,
			ui: {
				form: {
					make_control(options) {
						const control = {
							options,
							value: "",
							removed: false,
							get_value: () => control.value,
							set_value: (value) => {
								control.value = value;
							},
							$wrapper: { remove: () => (control.removed = true) },
							named: null,
							$input: { attr: (name, value) => (control.named = [name, value]) },
						};
						made.push(control);
						return control;
					},
				},
			},
		};
	}

	test("makes a Date control of the desk and passes its value on", () => {
		const frappe = fake_frappe();
		const changes = [];
		const parent = {};
		const control = create_date_control(
			parent,
			{ label: "From", fieldname: "first", value: "2026-11-03", on_change: (value) => changes.push(value) },
			frappe
		);
		const made = frappe.made[0];
		expect(made.options).toMatchObject({ parent, render_input: true, df: { fieldtype: "Date", label: "From" } });
		// The desk ties its label to no field, so the field is named itself.
		expect(made.named).toEqual(["aria-label", "From"]);
		expect(control.get()).toBe("2026-11-03");
		made.value = "2026-11-05";
		made.options.df.change();
		control.set(null);
		expect(control.get()).toBe("");
		made.options.df.change();
		expect(changes).toEqual(["2026-11-05", ""]);
		control.destroy();
		expect(made.removed).toBe(true);
	});

	// The desk hangs the calendar of a Date control on the body, outside the picker: a click in it is none beside it.
	test("the calendar of the desk is told from the rest of the page", () => {
		const inside = { closest: (selector) => (selector === ".datepickers-container, .datepicker" ? {} : null) };
		expect(in_date_picker(inside)).toBe(true);
		expect(in_date_picker({ closest: () => null })).toBe(false);
		expect(in_date_picker({})).toBe(false);
		expect(in_date_picker(null)).toBe(false);
	});

	test("an empty start value is not set, and outside the desk there is no control", () => {
		const frappe = fake_frappe();
		create_date_control({}, { label: "To", fieldname: "last", value: "", on_change: () => {} }, frappe);
		expect(frappe.made[0].value).toBe("");
		expect(create_date_control({}, { label: "To", fieldname: "last" }, undefined)).toBeNull();
		expect(create_date_control({}, { label: "To", fieldname: "last" })).toBeNull();
	});
});
