// The release of many records at once out of a list of the desk: the two actions, the dialog with its pre-selection
// and the result that stays (stempelwerk/public/js/release), on the stand-in desk of settings_form.js. What a real
// desk draws of it is looked at in a browser.
import { expect, test } from "bun:test";

import contract from "./contract.json";
import { RELEASE, RELEASE_LIST, releases, settled, stand_in } from "./settings_form.js";

const RELEASE_ACTION = "Release for Kimai";
const WITHDRAW_ACTION = "Withdraw release";
const API = "stempelwerk.api.";

/** The list of a DocType as the desk opens it, with these rows ticked. */
function list(doctype, checked, { settings, ...options } = {}) {
	const loaded = stand_in([], options);
	if (settings) loaded.frappe.listview_settings[doctype] = settings;
	loaded.load(RELEASE);
	loaded.load(RELEASE_LIST);
	const actions = {};
	const view = {
		cleared: 0,
		refreshed: 0,
		page: { add_actions_menu_item: (label, action) => (actions[label] = action) },
		get_checked_items: (only_names) => (only_names ? checked : checked.map((name) => ({ name }))),
		clear_checked_items: () => (view.cleared += 1),
		refresh: () => (view.refreshed += 1),
	};
	loaded.frappe.listview_settings[doctype].onload(view);
	return { ...loaded, actions, view };
}

/** Choose an action and answer what the records are released for. */
async function open(action, doctype, checked, answer, options) {
	const opened = list(doctype, checked, options);
	opened.actions[action]();
	await opened.answer(opened.calls[0], answer);
	return { ...opened, dialog: opened.dialogs[0] };
}

const outcome = (counts, waiting_for = []) => ({ record_type: "Customer", company: "North Ltd", counts, records: [], waiting_for });

test("the shapes of this test are those of the contract", () => {
	const answer = releases("Customer", ["North Ltd"], [{}]);
	const keys = (name) => contract.methods.find((method) => method.name === name).answer;

	expect(Object.keys(answer)).toEqual(keys("releases"));
	expect(Object.keys(answer.connections[0])).toEqual(contract.keys.release_connection);
	expect(Object.keys(answer.records[0])).toEqual(contract.keys.release_record);
	expect(Object.keys(outcome({}))).toEqual(keys("release"));
	expect(keys("withdraw")).toEqual(keys("release"));
});

test("the lists of the three kinds get both actions, and what another app set stays and runs first", () => {
	for (const doctype of contract.release_types) {
		const seen = [];
		const settings = { add_fields: ["status"], onload: (view) => seen.push(Object.keys(view).length) };
		const { actions, frappe } = list(doctype, ["R-1"], { settings });

		expect(Object.keys(actions)).toEqual([RELEASE_ACTION, WITHDRAW_ACTION]);
		expect(seen).toHaveLength(1);
		expect(frappe.listview_settings[doctype]).toBe(settings);
		expect(settings.add_fields).toEqual(["status"]);
	}
});

test("the script run again for the list of the next kind adds nothing twice, and extends settings set anew", () => {
	const { frappe, load } = list("Customer", []);
	const { onload } = frappe.listview_settings.Customer;
	let ran = 0;
	// What the list script of ERPNext does when its list is opened: it assigns its settings.
	frappe.listview_settings.Project = { onload: () => (ran += 1) };
	load(RELEASE);
	load(RELEASE_LIST);

	expect(frappe.listview_settings.Customer.onload).toBe(onload);
	const labels = [];
	frappe.listview_settings.Project.onload({ page: { add_actions_menu_item: (label) => labels.push(label) } });
	expect([ran, labels]).toEqual([1, [RELEASE_ACTION, WITHDRAW_ACTION]]);
});

test("who has no role of the app or may not change the records is offered no action", () => {
	expect(list("Customer", [], { roles: ["Sales User"] }).actions).toEqual({});
	expect(list("Customer", [], { can_write: false }).actions).toEqual({});
	for (const role of contract.roles) expect(Object.keys(list("Customer", [], { roles: [role] }).actions)).toHaveLength(2);
});

test("the dialog names how many records it is about and the only connection there is", async () => {
	const { calls, dialog } = await open(RELEASE_ACTION, "Customer", ["C-1", "C-2"], releases("Customer", ["North Ltd"], [{}, {}]));

	expect([calls[0].method, calls[0].args]).toEqual([`${API}releases`, { record_type: "Customer", records: ["C-1", "C-2"] }]);
	expect(dialog.options.title).toBe(RELEASE_ACTION);
	expect(dialog.options.primary_action_label).toBe(RELEASE_ACTION);
	expect(dialog.lines).toEqual(["Customers: 2"]);
	expect(dialog.get_value("company")).toBe("North Ltd");
	expect(dialog.open).toBe(true);
});

test("of several connections none is chosen beforehand, and nothing is sent before one is", async () => {
	const answer = releases("Activity Type", ["North Ltd", "South Ltd"], [{}]);
	const { calls, dialog } = await open(RELEASE_ACTION, "Activity Type", ["A-1"], answer);

	expect(dialog.get_value("company")).toBe("");
	expect(dialog.fields_dict.company.df.options.map((option) => option.value)).toEqual(["", "North Ltd", "South Ltd"]);
	dialog.press();
	expect(calls).toHaveLength(1);

	dialog.set_value("company", "South Ltd");
	dialog.press();
	expect([calls[1].method, calls[1].args]).toEqual([
		`${API}release`,
		{ record_type: "Activity Type", records: ["A-1"], company: "South Ltd" },
	]);
});

test("for projects only the connections of their own companies are offered", async () => {
	const connections = ["East Ltd", "North Ltd", "South Ltd"];
	const one = await open(RELEASE_ACTION, "Project", ["P-1", "P-2"], releases("Project", connections, [{ company: "North Ltd" }, { company: null }]));
	expect(one.dialog.get_value("company")).toBe("North Ltd");

	const two = await open(RELEASE_ACTION, "Project", ["P-1", "P-2"], releases("Project", connections, [{ company: "North Ltd" }, { company: "South Ltd" }]));
	expect(two.dialog.fields_dict.company.df.options.map((option) => option.value)).toEqual(["", "North Ltd", "South Ltd"]);
	expect(two.dialog.get_value("company")).toBe("");
});

test("a release is taken back only where there is one, and the dialog says first what that hides in Kimai", async () => {
	const answer = releases("Customer", [["East Ltd"], ["North Ltd", true, 2], ["South Ltd"]], [{ released: ["North Ltd"] }, { released: ["North Ltd", "South Ltd"] }]);
	const { calls, dialog } = await open(WITHDRAW_ACTION, "Customer", ["C-1", "C-2"], answer);

	expect(dialog.fields_dict.company.df.options.map((option) => option.value)).toEqual(["", "North Ltd", "South Ltd"]);
	expect(dialog.lines).toEqual(["Customers: 2"]);
	dialog.set_value("company", "North Ltd");
	expect(dialog.lines).toEqual(["Customers: 2", "Hidden in Kimai with the next run: 2"]);
	dialog.set_value("company", "South Ltd");
	expect(dialog.lines).toEqual(["Customers: 2", "Nothing is hidden in Kimai."]);
	dialog.press();
	expect(calls[1].method).toBe(`${API}withdraw`);
});

test("the note about hiding stands there from the start when the connection is chosen beforehand", async () => {
	const answer = releases("Customer", [["North Ltd", true, 1]], [{ released: ["North Ltd"] }]);
	const { dialog } = await open(WITHDRAW_ACTION, "Customer", ["C-1"], answer);

	expect(dialog.lines).toEqual(["Customers: 1", "Hidden in Kimai with the next run: 1"]);
});

test("a release for a connection that does not send the kind says so", async () => {
	const { dialog } = await open(RELEASE_ACTION, "Customer", ["C-1"], releases("Customer", [["North Ltd", false]], [{}]));

	expect(dialog.lines[1]).toBe("This connection does not send records of this kind at the moment. The release counts once it does.");
});

test("without a connection that comes into question a message says why, and no dialog opens", async () => {
	const cases = [
		[RELEASE_ACTION, "Customer", releases("Customer", [], [{}]), "There is no Kimai connection that you may use."],
		[RELEASE_ACTION, "Project", releases("Project", ["North Ltd"], [{}]), "There is no Kimai connection for the companies of these projects that you may use."],
		[WITHDRAW_ACTION, "Customer", releases("Customer", ["North Ltd"], [{}]), "None of these records is released for Kimai."],
	];
	for (const [action, doctype, answer, message] of cases) {
		const { dialogs, messages } = await open(action, doctype, ["R-1"], answer);
		expect(dialogs).toEqual([]);
		expect(messages).toEqual([{ title: action, message, indicator: "orange" }]);
	}
});

test("a refused reading opens nothing, and a refused release leaves the dialog and the ticks", async () => {
	const refused = list("Customer", ["C-1"]);
	refused.actions[RELEASE_ACTION]();
	await refused.fail(refused.calls[0]);
	expect(refused.dialogs).toEqual([]);

	const { calls, dialog, dialogs, fail, view } = await open(RELEASE_ACTION, "Customer", ["C-1"], releases("Customer", ["North Ltd"], [{}]));
	dialog.press();
	await fail(calls[1]);
	expect([dialog.open, dialogs.length, view.cleared]).toEqual([true, 1, 0]);
});

test("the result stays as a dialog and names only what happened, in its order", async () => {
	const { answer, calls, dialog, dialogs, view } = await open(RELEASE_ACTION, "Project", ["P-1"], releases("Project", ["North Ltd"], [{ company: "North Ltd" }]));
	dialog.press();
	await answer(calls[1], outcome({ released: 3, already: 1, other_company: 2, not_permitted: 1 }));

	expect(dialog.open).toBe(false);
	const [, result] = dialogs;
	expect(result.open).toBe(true);
	expect(result.fields_dict.body.wrapper.all("li").map((line) => line.text)).toEqual([
		"Released: 3",
		"Already released: 1",
		"Belongs to another company: 2",
		"Without permission: 1",
	]);
	expect(result.lines[0]).toBe("North Ltd");
	expect(result.options.primary_action).toBeUndefined();
	expect([view.cleared, view.refreshed]).toEqual([1, 1]);
});

test("customers that are restricted to other companies have a line of their own", async () => {
	const { answer, calls, dialog, dialogs } = await open(RELEASE_ACTION, "Customer", ["C-1", "C-2"], releases("Customer", ["North Ltd"], [{}]));
	dialog.press();
	await answer(calls[1], outcome({ released: 1, restricted: 1 }));

	expect(dialogs[1].fields_dict.body.wrapper.all("li").map((line) => line.text)).toEqual(["Released: 1", "Restricted to other companies: 1"]);
});

test("a connection none of the chosen customers may go to is not offered", async () => {
	const answer = releases("Customer", ["East Ltd", "North Ltd"], [{ unavailable: ["East Ltd"] }, { unavailable: ["East Ltd", "North Ltd"] }]);
	const { dialog } = await open(RELEASE_ACTION, "Customer", ["C-1", "C-2"], answer);
	expect(dialog.options.fields.find((df) => df.fieldname === "company").options.map(({ value }) => value)).toEqual(["North Ltd"]);

	const nowhere = await open(RELEASE_ACTION, "Customer", ["C-1"], releases("Customer", ["North Ltd"], [{ unavailable: ["North Ltd"] }]));
	expect(nowhere.dialog).toBeUndefined();
	expect(nowhere.messages[0].message).toBe("These customers are restricted to companies without a Kimai connection that you may use.");
});

test("the result of a withdrawal has its own lines, and every state of the contract has one", async () => {
	const { answer, calls, dialog, dialogs } = await open(WITHDRAW_ACTION, "Customer", ["C-1"], releases("Customer", ["North Ltd"], [{ released: ["North Ltd"] }]));
	dialog.press();
	await answer(calls[1], outcome({ withdrawn: 2, not_released: 1 }));
	expect(dialogs[1].fields_dict.body.wrapper.all("li").map((line) => line.text)).toEqual(["Release withdrawn: 2", "Was not released: 1"]);

	const { window } = list("Customer", []);
	expect([...window.stempelwerk.release.STATES].sort()).toEqual([...contract.release_states].sort());
});

test("projects that wait for a customer lead to those customers in their list, and nothing is released by it", async () => {
	const { answer, calls, dialog, dialogs, routes } = await open(RELEASE_ACTION, "Project", ["P-1"], releases("Project", ["North Ltd"], [{ company: "North Ltd" }]));
	dialog.press();
	await answer(calls[1], outcome({ released: 2 }, ["Invented A", "Invented B"]));

	const [, result] = dialogs;
	expect(result.fields_dict.body.wrapper.all("li").map((line) => line.text)).toEqual(["Released: 2", "Waiting for customers that are not released: 2"]);
	expect(result.options.primary_action_label).toBe("Show these customers");
	result.press();
	await settled();
	expect(result.open).toBe(false);
	expect(routes).toEqual([{ route: ["List", "Customer", "List"], options: { name: ["in", ["Invented A", "Invented B"]] } }]);
	expect(calls).toHaveLength(2);
});

test("the name of a company reaches the options of the desk, which take markup, escaped", async () => {
	const { dialog } = await open(RELEASE_ACTION, "Customer", ["C-1"], releases("Customer", ["A <b>&</b> B"], [{}]));

	expect(dialog.fields_dict.company.df.options).toEqual([{ value: "A <b>&</b> B", label: "A &lt;b&gt;&amp;&lt;/b&gt; B" }]);
});
