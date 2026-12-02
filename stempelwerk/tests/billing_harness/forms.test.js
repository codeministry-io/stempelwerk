import { describe, expect, test } from "bun:test";
import { FOCUSABLE, trap_index } from "../../public/js/billing/dialog.js";
import { MAX_REASON, exclude_title, exclusion, reasons } from "../../public/js/billing/exclude_form.js";
import { LINK_CONTROL_KEY, create_link_control } from "../../public/js/billing/link_control.js";
import {
	TARGET_DOCTYPES,
	applies_to,
	doctype_label,
	kimai_label,
	mapping_part,
	mapping_request,
} from "../../public/js/billing/mapping_form.js";

describe("the reasons of an exclusion", () => {
	test("are the quick choices of design.md and a free text", () => {
		expect(reasons().map((reason) => reason.value)).toEqual(["goodwill", "internal", "later", "other"]);
		expect(reasons().map((reason) => reason.label)).toEqual(["Goodwill", "Internal", "Later period", "Other"]);
	});

	test("a quick choice is the reason, with the note after it", () => {
		expect(exclusion("goodwill", "")).toEqual({ ok: true, reason: "Goodwill" });
		expect(exclusion("later", "  December  ")).toEqual({ ok: true, reason: "Later period: December" });
		expect(exclusion("internal")).toEqual({ ok: true, reason: "Internal" });
	});

	test("other takes the free text, which it needs", () => {
		expect(exclusion("other", " Test run ")).toEqual({ ok: true, reason: "Test run" });
		expect(exclusion("other", "  ")).toEqual({ ok: false, error: "Describe the reason." });
	});

	test("without a reason or with too long a one nothing can be confirmed", () => {
		expect(exclusion(null, "text")).toEqual({ ok: false, error: "Choose a reason." });
		expect(exclusion("unheard_of", "")).toEqual({ ok: false, error: "Choose a reason." });
		expect(exclusion("other", "x".repeat(MAX_REASON))).toEqual({ ok: true, reason: "x".repeat(MAX_REASON) });
		expect(exclusion("other", "x".repeat(MAX_REASON + 1))).toEqual({
			ok: false,
			error: "The reason can be at most 140 characters long.",
		});
	});

	test("the title counts the entries", () => {
		expect(exclude_title(1)).toBe("Exclude 1 entry");
		expect(exclude_title(3)).toBe("Exclude 3 entries");
	});
});

describe("the mapping of a missing part", () => {
	const row = { key: "TS-0001", missing: ["Project", { kind: "Activity", kimai_id: 12, kimai_name: "Design" }] };

	test("asks for the DocType of the part's kind, as the server maps it", () => {
		expect(TARGET_DOCTYPES).toEqual({ Customer: "Customer", Project: "Project", Activity: "Activity Type", User: "Employee" });
		expect(mapping_part(row, "Project")).toEqual({ kind: "Project", doctype: "Project", kimai_id: null, kimai_name: "", entries: 0 });
		expect(mapping_part(row, "Activity")).toEqual({ kind: "Activity", doctype: "Activity Type", kimai_id: 12, kimai_name: "Design", entries: 0 });
		expect(mapping_part({ missing: [{ kind: "User" }] }, "User")).toEqual({ kind: "User", doctype: "Employee", kimai_id: null, kimai_name: "", entries: 0 });
		expect(mapping_part(row, "User")).toBe(null);
		expect(mapping_part({ missing: ["Team"] }, "Team")).toBe(null);
		expect(mapping_part({}, "Project")).toBe(null);
		expect(mapping_part(null, "Project")).toBe(null);
	});

	test("names the Kimai value and the DocType", () => {
		expect(kimai_label({ kind: "Customer", kimai_name: "", entries: 0 })).toBe("Kimai customer");
		expect(kimai_label({ kind: "Project", kimai_name: "Website" })).toBe("Kimai project “Website”");
		expect(kimai_label({ kind: "Activity", kimai_name: "", entries: 0 })).toBe("Kimai activity");
		expect(kimai_label({ kind: "User", kimai_name: "mkeller" })).toBe("Kimai user “mkeller”");
		expect(doctype_label("Activity Type")).toBe("Activity Type");
		expect(doctype_label("Employee")).toBe("Employee");
		expect(doctype_label("Customer")).toBe("Customer");
		expect(doctype_label("Project")).toBe("Project");
	});

	test("says what the mapping applies to: every entry of that Kimai value and future fetches", () => {
		expect(applies_to({ kind: "Customer", kimai_name: "", entries: 0 })).toBe("Applies to all entries of this Kimai customer and to future fetches.");
		expect(applies_to({ kind: "Project", kimai_name: "Website" })).toBe(
			"Applies to all entries of the Kimai project “Website” and to future fetches."
		);
		expect(applies_to({ kind: "Activity", kimai_name: "", entries: 0 })).toBe("Applies to all entries of this Kimai activity and to future fetches.");
		expect(applies_to({ kind: "User", kimai_name: "", entries: 0 })).toBe("Applies to all entries of this Kimai user and to future fetches.");
		expect(applies_to({ kind: "Customer", kimai_name: "Muster" })).toBe("Applies to all entries of the Kimai customer “Muster” and to future fetches.");
		expect(applies_to({ kind: "Activity", kimai_name: "Design", entries: 0 })).toBe("Applies to all entries of the Kimai activity “Design” and to future fetches.");
		expect(applies_to({ kind: "User", kimai_name: "mkeller" })).toBe("Applies to all entries of the Kimai user “mkeller” and to future fetches.");
		expect(kimai_label({ kind: "Customer", kimai_name: "Muster" })).toBe("Kimai customer “Muster”");
		expect(kimai_label({ kind: "Project", kimai_name: "", entries: 0 })).toBe("Kimai project");
		expect(kimai_label({ kind: "User", kimai_name: "", entries: 0 })).toBe("Kimai user");
		expect(kimai_label({ kind: "Activity", kimai_name: "Design", entries: 0 })).toBe("Kimai activity “Design”");
	});

	test("builds the request of the contract, and refuses without a target or without the Kimai id", () => {
		const part = { kind: "Activity", doctype: "Activity Type", kimai_id: 12, kimai_name: "Design" };
		expect(mapping_request(part, " Design work ")).toEqual({ ok: true, value: { kind: "Activity", kimai_id: 12, target: "Design work" } });
		expect(mapping_request(part, "")).toEqual({ ok: false, error: "Choose a value for Activity Type." });
		expect(mapping_request(part, undefined).ok).toBe(false);
		expect(mapping_request({ ...part, kimai_id: null }, "Design work")).toEqual({
			ok: false,
			error: "The server did not say which Kimai record this is, so it cannot be mapped here. Map it in the Kimai Mapping list.",
		});
	});
});

describe("the Link control of the desk", () => {
	function fake_desk() {
		const made = [];
		const desk = {
			ui: {
				form: {
					make_control(options) {
						let value = "";
						const control = {
							options,
							removed: false,
							focused: false,
							get_value: () => value,
							set_value: (next) => {
								value = next;
							},
							$input: { focus: () => (control.focused = true) },
							$wrapper: { remove: () => (control.removed = true) },
						};
						made.push(control);
						return control;
					},
				},
			},
		};
		return { desk, made };
	}

	test("is a Link control of the DocType that reports its value", () => {
		const { desk, made } = fake_desk();
		const changes = [];
		const control = create_link_control(
			"parent",
			{ label: "Project", fieldname: "target", doctype: "Project", value: "PROJ-0001", on_change: (value) => changes.push(value) },
			desk
		);
		expect(LINK_CONTROL_KEY).toBe("stempelwerk.billing.link_control");
		expect(made[0].options).toMatchObject({ parent: "parent", render_input: true, df: { fieldtype: "Link", options: "Project", label: "Project", fieldname: "target" } });
		expect(control.get()).toBe("PROJ-0001");
		control.set("PROJ-0002");
		made[0].options.df.change();
		control.set("");
		made[0].options.df.change();
		expect(changes).toEqual(["PROJ-0002", ""]);
		expect(control.get()).toBe("");
		control.focus();
		expect(made[0].focused).toBe(true);
		control.destroy();
		expect(made[0].removed).toBe(true);
	});

	test("starts empty without a value and is none outside the desk", () => {
		const { desk, made } = fake_desk();
		create_link_control("parent", { label: "Project", fieldname: "target", doctype: "Project", on_change: () => {} }, desk);
		expect(made[0].get_value()).toBe("");
		expect(create_link_control("parent", {}, undefined)).toBe(null);
		expect(create_link_control("parent", {}, {})).toBe(null);
	});
});

describe("the focus trap of a dialog", () => {
	test("Tab wraps from the last to the first, Shift+Tab from the first to the last", () => {
		expect(trap_index(2, 3, false)).toBe(0);
		expect(trap_index(0, 3, true)).toBe(2);
		expect(trap_index(1, 3, false)).toBe(2);
		expect(trap_index(1, 3, true)).toBe(0);
		expect(trap_index(-1, 3, false)).toBe(0);
		expect(trap_index(0, 0, false)).toBe(null);
		expect(FOCUSABLE).toContain("button:not([disabled])");
	});
});
