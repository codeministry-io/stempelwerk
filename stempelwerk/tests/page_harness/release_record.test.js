// The section "Released for Kimai" on the form of a customer, a project and an activity type
// (stempelwerk/public/js/release/record.js), on the stand-in desk of settings_form.js.
import { expect, test } from "bun:test";

import { RELEASE, RELEASE_RECORD, form, releases, settled, stand_in } from "./settings_form.js";

const API = "stempelwerk.api.";
const ANCHOR = { Customer: "disabled", Project: "is_active", "Activity Type": "disabled" };

/** The form of a record, and what the server answers about its releases. */
async function record(doctype, answer, { roles, ...state } = {}) {
	const desk = stand_in([RELEASE, RELEASE_RECORD], { roles });
	const opened = form(desk, { doctype, doc: { name: "R-1" }, anchor: ANCHOR[doctype], ...state });
	if (answer) await desk.answer(desk.calls[0], answer);
	return { ...desk, ...opened, section: opened.frm.stempelwerk_release };
}

const badges = (section) => section.node.all("span").filter((node) => node.theme).map((node) => [node.textContent, node.theme]);
const button = (section) => section.node.all("button")[0];

test("a customer shows one mark per connection the user may see, each with its state in words", async () => {
	const answer = releases("Customer", ["East Ltd", "North Ltd", ["South Ltd", false]], [{ released: ["North Ltd", "South Ltd"] }]);
	const { calls, section } = await record("Customer", answer);

	expect([calls[0].method, calls[0].args]).toEqual([`${API}releases`, { record_type: "Customer", records: ["R-1"] }]);
	expect(section.visible).toBe(true);
	expect(section.df.label).toBe("Released for Kimai");
	expect(badges(section)).toEqual([
		["East Ltd · not released", "gray"],
		["North Ltd · released", "green"],
		["South Ltd · released, sync switched off", "orange"],
	]);
	expect(button(section).textContent).toBe("Change");
});

test("the section stands behind the section of the field that says whether the record is in use", async () => {
	const answer = releases("Customer", ["North Ltd"], [{}]);
	const placed = await record("Customer", answer);
	expect(placed.page.children.map((node) => node === placed.section.node)).toEqual([false, true, false]);

	// A site may have taken the field off the form.
	const fallen_back = await record("Customer", answer, { anchor: null });
	expect(fallen_back.page.children.at(-1)).toBe(fallen_back.section.node);
});

test("a new record, a user without a role of the app and a site without a connection show no section", async () => {
	const unsaved = await record("Customer", null, { is_new: true });
	expect([unsaved.calls.length, unsaved.section]).toEqual([0, undefined]);

	const stranger = await record("Customer", null, { roles: ["Sales User"] });
	expect([stranger.calls.length, stranger.section]).toEqual([0, undefined]);

	expect((await record("Customer", releases("Customer", [], [{}]))).section.visible).toBe(false);
	expect((await record("Customer", releases("Customer", ["North Ltd"], []))).section.visible).toBe(false);
});

test("a customer restricted to other companies says so per connection and is offered no change there", async () => {
	const answer = releases("Customer", ["East Ltd", "North Ltd"], [{ unavailable: ["East Ltd"] }]);
	const { dialogs, section } = await record("Customer", answer);
	expect(badges(section)).toEqual([
		["East Ltd · restricted to other companies", "gray"],
		["North Ltd · not released", "gray"],
	]);
	button(section).fire("click");
	expect(dialogs[0].options.fields.map((df) => df.label)).toEqual(["North Ltd"]);

	const nowhere = await record("Customer", releases("Customer", ["East Ltd"], [{ unavailable: ["East Ltd"] }]));
	expect(button(nowhere.section)).toBeUndefined();
});

test("who may only read the record sees the marks and no button", async () => {
	const { section } = await record("Customer", releases("Customer", ["North Ltd"], [{}]), { write: 0 });

	expect(badges(section)).toHaveLength(1);
	expect(button(section)).toBeUndefined();
});

test("the dialog of a customer sends what was changed and nothing else, then reads the record again", async () => {
	const answer = releases("Customer", ["East Ltd", ["North Ltd", true, 1], "South Ltd"], [{ released: ["North Ltd", "South Ltd"] }]);
	const { answer: reply, calls, dialogs, section } = await record("Customer", answer);
	button(section).fire("click");
	const [dialog] = dialogs;

	expect(dialog.options.fields.map((df) => [df.fieldtype, df.label, df.default])).toEqual([
		["Check", "East Ltd", 0],
		["Check", "North Ltd", 1],
		["Check", "South Ltd", 1],
	]);
	expect(dialog.options.fields.map((df) => df.description)).toEqual([undefined, "Without the release the record is hidden in Kimai with the next run.", undefined]);
	const [east, north] = dialog.options.fields.map((df) => df.fieldname);
	dialog.set_value(east, 1);
	dialog.set_value(north, 0);
	dialog.press();
	await reply(calls[1], { counts: { released: 1 }, records: [], waiting_for: [] });
	await reply(calls[2], { counts: { withdrawn: 1 }, records: [], waiting_for: [] });

	const args = (company) => ({ record_type: "Customer", records: ["R-1"], company });
	expect(calls.slice(1, 3).map((call) => [call.method, call.args])).toEqual([
		[`${API}release`, args("East Ltd")],
		[`${API}withdraw`, args("North Ltd")],
	]);
	expect(dialog.open).toBe(false);
	expect(calls[3].method).toBe(`${API}releases`);
	await reply(calls[3], releases("Customer", ["East Ltd"], [{ released: ["East Ltd"] }]));
	expect(badges(section)).toEqual([["East Ltd · released", "green"]]);
});

test("a change the server refuses in part is shown as it is on the server", async () => {
	const { calls, dialogs, fail, section } = await record("Activity Type", releases("Activity Type", ["North Ltd"], [{}]));
	button(section).fire("click");
	dialogs[0].set_value(dialogs[0].options.fields[0].fieldname, 1);
	dialogs[0].press();
	await fail(calls[1]);

	expect(dialogs[0].open).toBe(false);
	expect(calls[2].method).toBe(`${API}releases`);
});

test("a record the user may not change after all says so with the result", async () => {
	const { answer, calls, dialogs, section } = await record("Customer", releases("Customer", ["North Ltd"], [{}]));
	button(section).fire("click");
	dialogs[0].set_value(dialogs[0].options.fields[0].fieldname, 1);
	dialogs[0].press();
	await answer(calls[1], { company: "North Ltd", counts: { not_permitted: 1 }, records: [], waiting_for: [] });

	expect(dialogs[1].fields_dict.body.wrapper.all("li").map((line) => line.text)).toEqual(["Without permission: 1"]);
});

test("the name of a company is escaped where the desk takes a label as markup", async () => {
	const { dialogs, section } = await record("Customer", releases("Customer", ["A <b>B</b>"], [{}]));
	button(section).fire("click");

	expect(dialogs[0].options.fields[0].label).toBe("A &lt;b&gt;B&lt;/b&gt;");
	expect(badges(section)[0][0]).toBe("A <b>B</b> · not released");
});

test("a project shows the connection of its company alone and offers the one step that is left", async () => {
	const free = await record("Project", releases("Project", ["East Ltd", "North Ltd"], [{ company: "North Ltd" }]));
	expect(badges(free.section)).toEqual([["North Ltd · not released", "gray"]]);
	expect(button(free.section).textContent).toBe("Release for Kimai");

	const released = await record("Project", releases("Project", ["North Ltd"], [{ company: "North Ltd", released: ["North Ltd"] }]));
	expect(button(released.section).textContent).toBe("Withdraw release");
	button(released.section).fire("click");
	await released.answer(released.calls[1], releases("Project", [["North Ltd", true, 1]], [{ company: "North Ltd", released: ["North Ltd"] }]));
	expect(released.dialogs[0].lines).toEqual(["Projects: 1", "Hidden in Kimai with the next run: 1"]);
	released.dialogs[0].press();
	await released.answer(released.calls[2], { company: "North Ltd", counts: { withdrawn: 1 }, records: [], waiting_for: [] });
	expect(released.calls[3].method).toBe(`${API}releases`);
});

test("a project whose company has no connection says why it goes nowhere", async () => {
	const { section } = await record("Project", releases("Project", ["East Ltd"], [{ company: null }]));

	expect(section.visible).toBe(true);
	expect(section.node.lines).toEqual(["There is no Kimai connection of this project's company that you may use."]);
	expect(button(section)).toBeUndefined();
});

test("a released project whose customer is not released names the customer and leads to it", async () => {
	const answer = releases("Project", ["North Ltd"], [{ company: "North Ltd", released: ["North Ltd"], waiting_for: "Invented <i>A</i> / B" }]);
	const { section } = await record("Project", answer);
	const [notice] = section.node.all("div").filter((node) => node.className === "form-message orange");

	expect(notice.text).toBe("Not synced: the customer Invented <i>A</i> / B is not released for this connection.");
	const [link] = notice.all("a");
	expect([link.textContent, link.attributes.href]).toEqual(["Invented <i>A</i> / B", "/desk/customer/Invented%20%3Ci%3EA%3C%2Fi%3E%20%2F%20B"]);
});

test("the link to the customer shows that it has the focus", async () => {
	// The desk takes the outline of a link away, so the class of the section is doubled to outweigh it.
	const { section, styles } = await record("Project", releases("Project", ["North Ltd"], [{ company: "North Ltd" }]));
	const css = Object.values(styles).join("\n");
	const [, rule] = css.match(/\.stempelwerk-release\.stempelwerk-release a:focus-visible \{([^}]*)\}/) ?? [];

	expect(section.df.css_class).toBe("stempelwerk-release");
	expect(rule).toContain("outline: 2px solid var(--ink-gray-9, var(--text-color))");
	expect(rule).toContain("outline-offset: 2px");
});

test("the script run again for the form of the next kind adds no second style", () => {
	const { styles } = stand_in([RELEASE, RELEASE_RECORD, RELEASE, RELEASE_RECORD]);

	expect(Object.keys(styles)).toEqual(["stempelwerk-release-style"]);
});

test("the answer about a record the form has left is not shown", async () => {
	const { answer, calls, frm, refresh, section } = await record("Customer", releases("Customer", ["North Ltd"], [{}]));
	refresh();
	frm.doc = { doctype: "Customer", name: "R-2" };
	refresh();
	await answer(calls[2], releases("Customer", ["North Ltd"], [{ record: "R-2", released: ["North Ltd"] }]));
	await answer(calls[1], releases("Customer", ["North Ltd"], [{}]));

	expect(badges(section)).toEqual([["North Ltd · released", "green"]]);
	expect(frm.stempelwerk_release).toBe(section);
});

test("a new record, or a user without a role of the app, does not get the late answer about the record before", async () => {
	const without = {
		"a new record": ({ frm }) => {
			frm.doc = { doctype: "Customer", name: "new-customer-1" };
			frm.is_new = () => true;
		},
		"a user without a role": ({ desk }) => {
			desk.frappe.user.has_role = () => undefined;
		},
	};
	for (const [what, change] of Object.entries(without)) {
		const desk = stand_in([RELEASE, RELEASE_RECORD]);
		const { frm, refresh } = form(desk, { doctype: "Customer", doc: { name: "R-1" }, anchor: ANCHOR.Customer });
		change({ desk, frm });
		refresh();
		await desk.answer(desk.calls[0], releases("Customer", ["North Ltd"], [{ released: ["North Ltd"] }]));

		expect([what, desk.calls.length, frm.stempelwerk_release.visible]).toEqual([what, 1, false]);
	}
});

test("the script run again for the form of the next kind asks the server once per refresh", async () => {
	const desk = stand_in([RELEASE, RELEASE_RECORD, RELEASE, RELEASE_RECORD]);
	form(desk, { doctype: "Project", doc: { name: "P-1" }, anchor: "is_active" });
	await settled();

	expect(desk.calls).toHaveLength(1);
});
