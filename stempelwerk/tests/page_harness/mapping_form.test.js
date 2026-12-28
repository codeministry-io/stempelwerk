import { describe, expect, test } from "bun:test";
import { FOCUSABLE, trap_index } from "../../public/js/import/dialog.js";
import { LINK_CONTROL_KEY, create_link_control } from "../../public/js/import/link_control.js";
import {
	TARGET_DOCTYPES,
	applies_to,
	doctype_label,
	form_error,
	kimai_label,
	kind_label,
	mapping_part,
	mapping_request,
	patch_entries,
	saved_text,
} from "../../public/js/import/mapping_form.js";
import contract from "./contract.json";
import { ENTRIES, MAP_RESULT } from "./fixtures.js";

const [MISSES_PROJECT, , , MISSES_ALL] = ENTRIES;

describe("the part a mapping is for", () => {
	test("every kind of the contract has a DocType to link to and a name", () => {
		expect(Object.keys(TARGET_DOCTYPES)).toEqual(contract.kinds);
		expect(TARGET_DOCTYPES).toEqual({ Customer: "Customer", Project: "Project", Activity: "Activity Type", User: "Employee" });
		expect(Object.values(TARGET_DOCTYPES).map(doctype_label)).toEqual(["Customer", "Project", "Activity Type", "Employee"]);
		expect(contract.kinds.map(kind_label)).toEqual(["Customer", "Project", "Activity", "Person"]);
	});

	test("a missing kind is named by the Kimai value of the entry", () => {
		expect(mapping_part(MISSES_PROJECT, "Project")).toEqual({ company: "Muster Nord GmbH", kind: "Project", doctype: "Project", kimai_id: 21, kimai_name: "Website Relaunch" });
		expect(mapping_part(MISSES_ALL, "User")).toEqual({ company: "Muster Nord GmbH", kind: "User", doctype: "Employee", kimai_id: 33, kimai_name: "extern" });
	});

	test("a kind the server could not read stays without an id", () => {
		expect(mapping_part(MISSES_ALL, "Project")).toEqual({ company: "Muster Nord GmbH", kind: "Project", doctype: "Project", kimai_id: null, kimai_name: "" });
	});

	test("a kind the entry does not miss, an unknown kind and no entry give no part", () => {
		expect(mapping_part(MISSES_PROJECT, "Customer")).toBeNull();
		expect(mapping_part(MISSES_ALL, "Company")).toBeNull();
		expect(mapping_part(null, "Project")).toBeNull();
		expect(mapping_part({}, "Project")).toBeNull();
	});
});

describe("the texts of the form", () => {
	test.each([
		["Customer", "Kimai customer"],
		["Project", "Kimai project"],
		["Activity", "Kimai activity"],
		["User", "Kimai user"],
	])("a %s is named with and without its Kimai name", (kind, label) => {
		expect(kimai_label({ kind, kimai_name: "" })).toBe(label);
		expect(kimai_label({ kind, kimai_name: "Alpha" })).toBe(`${label} “Alpha”`);
		expect(applies_to({ kind, kimai_name: "" })).toBe(`Applies to all entries of this ${label} and to future fetches.`);
		expect(applies_to({ kind, kimai_name: "Alpha" })).toBe(`Applies to all entries of the ${label} “Alpha” and to future fetches.`);
	});
});

describe("the request of a mapping", () => {
	const part = { company: "Muster Nord GmbH", kind: "Project", doctype: "Project", kimai_id: 21, kimai_name: "Website Relaunch" };

	test("carries exactly the arguments of the contract", () => {
		const request = mapping_request(part, " PROJ-0001 ");
		expect(request).toEqual({ ok: true, value: { company: "Muster Nord GmbH", kind: "Project", kimai_id: 21, target: "PROJ-0001" } });
		expect(Object.keys(request.value)).toEqual(contract.methods.find((method) => method.name === "map").arguments);
	});

	test("is not sent without a chosen document", () => {
		for (const target of ["", "   ", null, undefined]) {
			expect(mapping_request(part, target)).toEqual({ ok: false, error: "Choose a value for Project." });
		}
	});

	test("is not sent without the company of the entry, whose connection the mapping belongs to", () => {
		expect(mapping_request({ ...part, company: null }, "PROJ-0001").ok).toBe(false);
	});

	test("is not sent for a Kimai value without an id: nothing is mapped on a guess", () => {
		const request = mapping_request({ ...part, kimai_id: null }, "PROJ-0001");
		expect(request.ok).toBe(false);
		expect(request.error).toContain("Kimai Mapping list");
	});
});

describe("a refused mapping", () => {
	test("a user without the right to create a mapping is told so, whatever the server's sentence", () => {
		const text = "You may not create Kimai Mappings, so you cannot map this value here. Ask a person who may.";
		expect(form_error({ message: "Not permitted", type: "PermissionError", refusal: null })).toEqual({ text, blocked: true });
		expect(form_error({ message: "x", type: null, refusal: contract.refusals.find((code) => code === "not_permitted") })).toEqual({ text, blocked: true });
	});

	test("any other failure shows the server's sentence and can be tried again", () => {
		expect(form_error({ message: "Project PROJ-9 not found.", type: "ValidationError", refusal: "bad_target" })).toEqual({
			text: "Project PROJ-9 not found.",
			blocked: false,
		});
		expect(form_error(null)).toEqual({ text: "", blocked: false });
	});
});

describe("the rows after a mapping", () => {
	const request = { kind: "Project", kimai_id: 21, target: "PROJ-0001" };

	test("every row the answer names takes its state, its missing kinds and its stale reason", () => {
		const patched = patch_entries(ENTRIES, request, MAP_RESULT.affected);
		expect(patched[0]).toMatchObject({ timesheet: "TS-2026-00048", state: "mapped", missing: [], stale: null });
		expect(patched[2]).toMatchObject({ timesheet: "TS-2026-00046", state: "mapped", stale: "changed" });
		expect(patched.map((entry) => entry.timesheet)).toEqual(ENTRIES.map((entry) => entry.timesheet));
	});

	test("the mapped part of those rows shows the chosen document until the list is read again", () => {
		const patched = patch_entries(ENTRIES, request, MAP_RESULT.affected);
		expect(patched[0].project).toEqual({ value: "PROJ-0001", label: "PROJ-0001", kimai: { id: 21, name: "Website Relaunch" } });
		// A row that held a mapping already keeps its label.
		expect(patched[2].project).toBe(ENTRIES[2].project);
	});

	test("rows the answer does not name, and the entries given, stay as they are", () => {
		const patched = patch_entries(ENTRIES, request, MAP_RESULT.affected);
		expect(patched[1]).toBe(ENTRIES[1]);
		expect(patched[3]).toBe(ENTRIES[3]);
		expect(ENTRIES[0].state).toBe("unmapped");
		expect(patch_entries(ENTRIES, request, [])).toEqual(ENTRIES);
		expect(patch_entries(ENTRIES, request, undefined)).toEqual(ENTRIES);
	});

	test("a row that still misses another kind stays unmapped with what is left", () => {
		const affected = [{ timesheet: "TS-2026-00045", state: "unmapped", missing: ["Project", "User"], stale: null }];
		const [, , , patched] = patch_entries(ENTRIES, { kind: "Activity", kimai_id: 43, target: "Support" }, affected);
		expect(patched).toMatchObject({ state: "unmapped", missing: ["Project", "User"] });
		expect(patched.activity.value).toBe("Support");
		expect(patched.customer).toBe(ENTRIES[3].customer);
	});
});

describe("what is said after a mapping", () => {
	test.each([
		[{ mapped: 1, unmapped: 0, not_saved: 0 }, "Mapping saved. 1 entry is mapped now."],
		[{ mapped: 6, unmapped: 0, not_saved: 0 }, "Mapping saved. 6 entries are mapped now."],
		[{ mapped: 0, unmapped: 0, not_saved: 0 }, "Mapping saved. No entry changed."],
		[{ mapped: 2, unmapped: 3, not_saved: 0 }, "Mapping saved. 2 entries are mapped now. 3 still miss another mapping."],
		[{ mapped: 2, unmapped: 1, not_saved: 4 }, "Mapping saved. 2 entries are mapped now. 1 still misses another mapping. 4 could not be changed."],
		[{}, "Mapping saved. No entry changed."],
	])("%j", (result, text) => {
		expect(saved_text(result)).toBe(text);
	});
});

describe("the focus trap of a sheet", () => {
	test("Tab and Shift+Tab wrap inside", () => {
		expect(trap_index(0, 3, false)).toBe(1);
		expect(trap_index(2, 3, false)).toBe(0);
		expect(trap_index(0, 3, true)).toBe(2);
		expect(trap_index(2, 3, true)).toBe(1);
		expect(trap_index(-1, 3, false)).toBe(0);
		expect(trap_index(-1, 3, true)).toBe(2);
		expect(trap_index(0, 0, false)).toBeNull();
		expect(FOCUSABLE).toContain("button:not([disabled])");
	});
});

describe("the Link control of the desk", () => {
	function desk() {
		const made = [];
		const control = {
			value: "",
			focused: 0,
			removed: 0,
			get_value: () => control.value,
			set_value: (next) => (control.value = next),
			$input: { focus: () => (control.focused += 1) },
			$wrapper: { remove: () => (control.removed += 1) },
		};
		return { made, control, ui: { form: { make_control: (options) => (made.push(options), control) } } };
	}

	test("is made for the DocType and reports the chosen document", () => {
		const frappe = desk();
		const seen = [];
		const link = create_link_control("parent", { label: "Project", fieldname: "target", doctype: "Project", on_change: (value) => seen.push(value) }, frappe);
		expect(frappe.made[0]).toMatchObject({ parent: "parent", render_input: true, df: { fieldtype: "Link", label: "Project", fieldname: "target", options: "Project" } });
		frappe.control.value = "PROJ-0001";
		frappe.made[0].df.change();
		frappe.control.value = null;
		frappe.made[0].df.change();
		expect(seen).toEqual(["PROJ-0001", ""]);
		expect(link.get()).toBe("");
		link.set("PROJ-0002");
		expect(link.get()).toBe("PROJ-0002");
		link.focus();
		link.destroy();
		expect([frappe.control.focused, frappe.control.removed]).toEqual([1, 1]);
	});

	test("asks the server for the records the company may use", () => {
		const frappe = desk();
		create_link_control("parent", { label: "Customer", fieldname: "target", doctype: "Customer", company: "North Ltd", on_change: () => {} }, frappe);
		expect(frappe.made[0].df.get_query()).toEqual({ query: "stempelwerk.search.targets", filters: { company: "North Ltd" } });
	});

	test("takes a value to start with, and is null outside the desk", () => {
		const frappe = desk();
		create_link_control("parent", { label: "Project", fieldname: "target", doctype: "Project", value: "PROJ-7", on_change: () => {} }, frappe);
		expect(frappe.control.value).toBe("PROJ-7");
		expect(create_link_control("parent", {}, null)).toBeNull();
		expect(create_link_control("parent", {}, {})).toBeNull();
		expect(LINK_CONTROL_KEY).toBe("stempelwerk.import.link_control");
	});
});
