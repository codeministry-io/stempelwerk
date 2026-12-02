import { expect, test } from "bun:test";
import { SETTINGS_KEY, create_settings, read_saved } from "../../public/js/billing/settings.js";

function fake_frappe(saved, { fail = false } = {}) {
	const saves = [];
	const user_settings = {
		get: (key) => (fail ? Promise.reject(new Error("offline")) : Promise.resolve(saved[key] ?? {})),
		save: (key, name, value) => {
			saves.push([key, name, value]);
			return fail ? Promise.reject(new Error("offline")) : Promise.resolve({});
		},
	};
	return { frappe: { model: { user_settings } }, saves, user_settings };
}

test("only valid choices are taken from the saved settings", () => {
	expect(read_saved({ rule: "6", grouping: "entry", widths: [1, 2] })).toEqual({ rule: "6", grouping: "entry" });
	expect(read_saved({ rule: 6, grouping: "customer" })).toEqual({});
	expect(read_saved(null)).toEqual({});
	expect(read_saved("text")).toEqual({});
});

test("the settings are loaded under the page's key and kept where the desk's save merges them", async () => {
	const { frappe, user_settings } = fake_frappe({ [SETTINGS_KEY]: { rule: "15", grouping: "activity" } });
	expect(SETTINGS_KEY).toBe("stempelwerk-billing");
	expect(await create_settings(frappe).load()).toEqual({ rule: "15", grouping: "activity" });
	expect(user_settings[SETTINGS_KEY]).toEqual({ rule: "15", grouping: "activity" });
});

test("settings that cannot be loaded leave the defaults", async () => {
	const { frappe } = fake_frappe({}, { fail: true });
	expect(await create_settings(frappe).load()).toEqual({});
	expect(await create_settings({}).load()).toEqual({});
});

test("rounding and grouping are saved, nothing else", async () => {
	const { frappe, saves } = fake_frappe({});
	const settings = create_settings(frappe);
	expect(await settings.save("rule", "6")).toBe(true);
	expect(await settings.save("grouping", "entry")).toBe(true);
	expect(await settings.save("filter", "ready")).toBe(false);
	expect(await settings.save("rule", "30")).toBe(false);
	expect(saves).toEqual([
		[SETTINGS_KEY, "rule", "6"],
		[SETTINGS_KEY, "grouping", "entry"],
	]);
});

test("a save that fails is reported, not thrown", async () => {
	const { frappe } = fake_frappe({}, { fail: true });
	expect(await create_settings(frappe).save("rule", "6")).toBe(false);
	expect(await create_settings({}).save("rule", "6")).toBe(false);
});
