import { describe, expect, test } from "bun:test";
import { create_date_control } from "../../public/js/import/date_control.js";
import {
	MONTHS_LISTED,
	desk_names,
	month_list,
	parse_range,
	period_label,
	step_labels,
} from "../../public/js/import/period_picker.js";

describe("the month list", () => {
	test("the twelve months up to the site's current one, newest first, the shown one marked", () => {
		const months = month_list({ month: "2026-11" }, "2026-12-02");
		expect(months).toHaveLength(MONTHS_LISTED);
		expect(months[0]).toEqual({ month: "2026-12", current: false });
		expect(months[1]).toEqual({ month: "2026-11", current: true });
		expect(months.at(-1)).toEqual({ month: "2026-01", current: false });
	});

	test("crosses the year and keeps a shown month older than the list at its end", () => {
		const months = month_list({ month: "2024-03" }, "2026-02-10", 3);
		expect(months.map((entry) => entry.month)).toEqual(["2026-02", "2026-01", "2025-12", "2024-03"]);
		expect(months.at(-1).current).toBe(true);
	});

	test("a custom range marks no month, and without the site's date there is no list", () => {
		expect(month_list({ first: "2026-11-03", last: "2026-11-20" }, "2026-12-02", 2).some((m) => m.current)).toBe(
			false
		);
		expect(month_list({ month: "2026-11" }, null)).toEqual([]);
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

	test("the names of the desk come from its own date tools", () => {
		const globals = {
			moment: (month, form) => ({ format: (shape) => `${month}|${form}|${shape}` }),
			frappe: { datetime: { str_to_user: (day) => `user:${day}` } },
		};
		const desk = desk_names(globals);
		expect(desk.month_name("2026-12")).toBe("2026-12|YYYY-MM|MMMM YYYY");
		expect(desk.user_date("2026-12-01")).toBe("user:2026-12-01");
		const bare = desk_names({});
		expect(bare.month_name("2026-12")).toBe("2026-12");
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

	test("an empty start value is not set, and outside the desk there is no control", () => {
		const frappe = fake_frappe();
		create_date_control({}, { label: "To", fieldname: "last", value: "", on_change: () => {} }, frappe);
		expect(frappe.made[0].value).toBe("");
		expect(create_date_control({}, { label: "To", fieldname: "last" }, undefined)).toBeNull();
		expect(create_date_control({}, { label: "To", fieldname: "last" })).toBeNull();
	});
});
