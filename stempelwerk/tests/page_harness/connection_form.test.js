// The form and the list of the Kimai Connection on the stand-in desk of settings_form.js: the check of the opened
// connection, the last failure, the move to a new address and the customers of a shared Kimai. The dialog of the
// reconciliation has its tests in settings_form.test.js.
import { expect, test } from "bun:test";

import { LIST, desk, settled, stand_in } from "./settings_form.js";

const SHARING = "stempelwerk.stempelwerk.doctype.kimai_connection.kimai_connection.sharing";
const SHARED = "Another connection uses this Kimai too. Only entries of the customers listed here are imported.";

test("the actions are understood without their group, which a phone may not show", () => {
	const { buttons, groups, menu } = desk({ doc: { kimai_url: "https://kimai.example.com" } });

	expect(Object.keys(buttons)).toEqual(["Check Connection", "Reconcile master data with Kimai", "Sync master data now"]);
	expect(Object.values(groups)).toEqual([undefined, "Master data sync", "Master data sync"]);
	expect(Object.keys(menu)).toEqual(["Move to a new Kimai address"]);
});

test("the company stays in sight on a saved connection, where the desk hides the field a name is made of", () => {
	expect(desk().frm.shown).toEqual({ company: true });
	expect(desk({ write: 0 }).frm.shown).toEqual({ company: true });
});

test("the company stays in sight after every answer of the document, which draws the fields anew", () => {
	const { answer, buttons, calls, frm } = desk({ doc: { kimai_url: "https://kimai.example.com" } });
	buttons["Check Connection"]();
	expect(calls.map(({ method }) => method)).toEqual([SHARING, "check_connection"]);
	for (const call of calls) {
		answer(call, undefined);
		expect(frm.shown).toEqual({ company: true });
	}
});

test("only a System Manager is offered the sync, and who may only read is offered nothing", () => {
	const manager = desk({ roles: ["Accounts Manager"] });
	expect(Object.keys(manager.buttons)).toEqual(["Check Connection"]);

	const reader = desk({ write: 0, doc: { kimai_url: "https://kimai.example.com" } });
	expect([reader.buttons, reader.menu]).toEqual([{}, {}]);
});

test("the check asks the document that is open and shows the answer in a dialog that stays", () => {
	const { answer, buttons, calls, frm, messages } = desk();
	buttons["Check Connection"]();

	expect([calls[0].method, calls[0].doc]).toEqual(["check_connection", frm.doc]);
	answer(calls[0], { version: "2", all_entries: "yes", export_mark: "yes", message: "Connected." });
	answer(calls[0], { version: "2", all_entries: "no", export_mark: "yes", message: "Connected." });
	expect(messages).toEqual([
		{ title: "Connection to Kimai", message: "Connected.", indicator: "green" },
		{ title: "Connection to Kimai", message: "Connected.", indicator: "orange" },
	]);
});

test("each action saves first what is not saved, because the server reads what is stored", async () => {
	for (const label of ["Check Connection", "Reconcile master data with Kimai", "Sync master data now"]) {
		const { buttons, calls, confirms, frm } = desk({ dirty: true });
		buttons[label]();
		expect([calls.length, confirms.length]).toEqual([0, 1]);
		confirms[0].confirmed();
		await settled();
		expect([frm.saves, calls.length]).toEqual([1, 1]);
	}
});

test("a failed last fetch stands at the top with its reason and the way to its log", async () => {
	const { headlines, lists } = desk({ doc: { name: "A & B", last_outcome: "Failed" } });

	expect(lists.map(({ doctype, filters, order_by, limit }) => ({ doctype, filters, order_by, limit }))).toEqual([
		{ doctype: "Kimai Fetch Log", filters: { company: "A & B", outcome: "Failed" }, order_by: "started desc", limit: 1 },
	]);
	lists[0].answer([{ error_message: "No <b>answer</b>" }]);
	await settled();
	expect(headlines).toEqual([
		{
			html: '<div>The last fetch failed: No &lt;b&gt;answer&lt;/b&gt; <a href="/desk/kimai-fetch-log?company=A%20%26%20B&amp;outcome=Failed">Open the fetch log</a></div>',
			color: "red",
			permanent: true,
		},
	]);
});

test("who may not read the log learns that the fetch failed, without a reason and without a link", () => {
	const { headlines, lists } = desk({ can_read: false, doc: { last_outcome: "Failed" } });

	expect(lists).toEqual([]);
	expect(headlines.map((one) => one.html)).toEqual(["<div>The last fetch failed.</div>"]);
});

test("a fetch that did not fail says nothing, and a reason that comes late is not shown twice", async () => {
	expect(desk({ doc: { last_outcome: "Partial" } }).headlines).toEqual([]);

	const { headlines, lists, refresh } = desk({ doc: { last_outcome: "Failed" } });
	refresh();
	for (const one of lists) one.answer([]);
	await settled();
	expect(headlines).toHaveLength(1);
	expect(headlines[0].html).toContain("The last fetch failed. <a");
});

const MOVE = "Move to a new Kimai address";

test("a move asks for the new address and the token, says what it is for, and loads the document again", async () => {
	const { alerts, answer, calls, dialogs, frm, menu } = desk({ doc: { kimai_url: "https://kimai.example.com" } });
	await answer(calls[0], { shared: false });
	menu[MOVE]();
	const [dialog] = dialogs;

	expect(dialog.lines).toEqual([
		"Only for the same Kimai at another address. Everything imported and mapped stays with this connection. A different Kimai needs a connection of its own.",
		"Current address: https://kimai.example.com",
	]);
	dialog.set_value("kimai_url", "https://time.example.com");
	expect(dialog.press()).toBeNull();
	dialog.set_value("api_token", "invented-token");
	dialog.press();
	expect([calls[1].method, calls[1].doc, calls[1].args]).toEqual([
		"move_address",
		frm.doc,
		{ kimai_url: "https://time.example.com", api_token: "invented-token" },
	]);
	await answer(calls[1], { kimai_url: "https://time.example.com" });

	expect([dialog.open, dialog.get_value("api_token"), frm.reloads]).toEqual([false, "", 1]);
	expect(alerts).toEqual([{ message: "The connection now uses https://time.example.com.", indicator: "green" }]);
});

test("a refused move keeps the dialog open", async () => {
	const { calls, dialogs, fail, frm, menu } = desk({ doc: { kimai_url: "https://kimai.example.com" } });
	menu[MOVE]();
	dialogs[0].set_value("kimai_url", "https://time.example.com");
	dialogs[0].set_value("api_token", "invented-token");
	dialogs[0].press();
	await fail(calls[1]);

	expect([dialogs[0].open, frm.reloads]).toEqual([true, 0]);
});

test("a move is offered only where there is an address, and waits until the form is saved", () => {
	expect(desk().menu).toEqual({});

	const { confirms, dialogs, menu } = desk({ dirty: true, doc: { kimai_url: "https://kimai.example.com" } });
	menu[MOVE]();
	expect([confirms.length, dialogs.length]).toEqual([1, 0]);
});

/** The form of a connection whose Kimai another one uses as well. */
async function shared(doc = {}, answer = { shared: true }, state = {}) {
	const opened = desk({ doc: { kimai_url: "https://kimai.example.com", ...doc }, ...state });
	await opened.answer(opened.calls[0], answer);
	return { ...opened, table: opened.frm.fields_dict.kimai_customers.wrapper };
}

test("a Kimai no other connection uses shows nothing of its customers", async () => {
	const { calls, frm, hidden, table } = await shared({}, { shared: false });

	// Not a method of the document: the desk would take the document of its answer over what was typed meanwhile.
	expect([calls[0].method, calls[0].args, calls[0].doc]).toEqual([SHARING, { connection: frm.doc.name }, undefined]);
	expect(hidden).toEqual({ section_kimai_customers: true });
	expect(table.lines).toEqual([]);
	// Without an address or before the first save there is nothing to ask.
	for (const alone of [desk(), desk({ is_new: true, doc: { kimai_url: "https://kimai.example.com" } })]) {
		expect([alone.calls, alone.hidden]).toEqual([[], { section_kimai_customers: true }]);
	}
});

test("a shared Kimai shows the table with its note, orange while the table is empty", async () => {
	const empty = await shared();
	expect(empty.hidden).toEqual({ section_kimai_customers: false });
	expect(empty.table.lines).toEqual([SHARED, "Choose Kimai customers"]);
	expect(empty.table.all("div").filter((node) => node.className.startsWith("form-message")).map((node) => node.className)).toEqual(["form-message orange"]);

	const filled = await shared({ kimai_customers: [{ kimai_customer_id: 7, kimai_customer_name: "Invented A" }] });
	expect(filled.table.all("div").filter((node) => node.className.startsWith("form-message")).map((node) => node.className)).toEqual(["form-message blue"]);
	filled.refresh();
	await filled.answer(filled.calls[1], { shared: true });
	expect(filled.table.lines).toEqual([SHARED, "Choose Kimai customers"]);
});

test("who may only read the connection sees the note and no button", async () => {
	const { table } = await shared({}, { shared: true }, { write: 0 });
	expect(table.lines).toEqual([SHARED]);
});

const CHOICES = [
	{ id: 7, name: "Invented <b>A</b>", hidden: false, taken: false },
	{ id: 8, name: "Invented B", hidden: true, taken: false },
	{ id: 9, name: "Invented C", hidden: false, taken: true },
];

async function choosing(doc) {
	const opened = await shared(doc);
	opened.table.all("button")[0].fire("click");
	await opened.answer(opened.calls[1], CHOICES);
	const [dialog] = opened.dialogs;
	const body = dialog.fields_dict.body.wrapper;
	const [search, ...boxes] = body.all("input");
	return { ...opened, dialog, body, search, boxes };
}

test("the dialog lists the customers of Kimai as text, those of another connection locked and without its name", async () => {
	const { body, boxes, calls, dialog } = await choosing({ kimai_customers: [{ kimai_customer_id: 8, kimai_customer_name: "Invented B" }] });

	expect(calls[1].method).toBe("kimai_customer_choices");
	expect(dialog.options.title).toBe("Choose Kimai customers");
	expect(body.all("li").map((line) => line.text)).toEqual([
		"Invented <b>A</b> (Kimai ID 7)",
		"Invented B (Kimai ID 8, hidden in Kimai)",
		"Invented C (Kimai ID 9) · another connection",
	]);
	expect(boxes.map((box) => [box.checked, box.disabled])).toEqual([
		[false, false],
		[true, false],
		[false, true],
	]);
});

test("the search narrows the list by name and by ID and keeps what is ticked", async () => {
	const { body, boxes, dialog, frm, search } = await choosing();
	const shown = () => body.all("li").filter((line) => !line.hidden).length;
	boxes[0].checked = true;
	boxes[0].fire("change");

	search.value = " invented b ";
	search.fire("input");
	expect(shown()).toBe(1);
	search.value = "9";
	search.fire("input");
	expect(shown()).toBe(1);
	search.value = "nobody";
	search.fire("input");
	expect(shown()).toBe(0);
	expect(body.lines).toContain("No Kimai customer matches the search.");

	dialog.press();
	expect(frm.doc.kimai_customers).toEqual([{ kimai_customer_id: 7, kimai_customer_name: "Invented <b>A</b>" }]);
	expect([dialog.open, frm.is_dirty()]).toEqual([false, true]);
});

test("a customer in the table that Kimai does not name any more stays until it is unticked", async () => {
	const rows = [{ kimai_customer_id: 55, kimai_customer_name: "Invented Z" }];
	const kept = await choosing({ kimai_customers: rows });
	expect(kept.body.all("li").at(-1).text).toBe("Invented Z (Kimai ID 55, not found in Kimai)");
	kept.dialog.press();
	expect(kept.frm.doc.kimai_customers).toEqual(rows);

	const dropped = await choosing({ kimai_customers: rows });
	const box = dropped.boxes.at(-1);
	box.checked = false;
	box.fire("change");
	dropped.dialog.press();
	expect(dropped.frm.doc.kimai_customers).toEqual([]);
	expect(dropped.table.all("div")[1].className).toBe("form-message orange");
});

// The list

function list({ columns = ["company", "enabled", "kimai_url", "last_fetch"], fields } = {}) {
	const loaded = stand_in([LIST]);
	const settings = loaded.frappe.listview_settings["Kimai Connection"];
	const menu = {};
	const view = {
		columns: [{ type: "Subject", df: { fieldname: "name" } }, { type: "Status" }, ...columns.map((fieldname) => ({ type: "Field", df: { fieldname } }))],
		list_view_settings: { fields },
		page: { add_menu_item: (label, action) => (menu[label] = action) },
	};
	settings.onload(view);
	return { ...loaded, settings, menu, columns: view.columns.map((column) => column.df?.fieldname ?? column.type) };
}

test("the pill says in words how the last fetch ended, or that fetching is off", () => {
	const { settings } = list();
	const pill = (doc) => settings.get_indicator({ enabled: 1, last_fetch: "2027-01-01 08:00:00", ...doc });

	expect(pill({ last_outcome: "Failed" })).toEqual(["Failed", "red", "last_outcome,=,Failed|enabled,=,1"]);
	expect(pill({ last_outcome: "Partial" })).toEqual(["Partial", "orange", "last_outcome,=,Partial|enabled,=,1"]);
	expect(pill({ last_outcome: "Success" })).toEqual(["Fetched", "green", "last_outcome,=,Success|enabled,=,1"]);
	expect(pill({ last_fetch: null })).toEqual(["Not fetched yet", "gray", "last_fetch,is,not set|enabled,=,1"]);
	expect(pill({ enabled: 0, last_outcome: "Failed" })).toEqual(["Fetching off", "gray", "enabled,=,0"]);
	expect(settings.add_fields).toEqual(["enabled", "last_fetch", "last_outcome"]);
	expect([1, 0].map((value) => settings.formatters.enabled(value))).toEqual(["Fetching on", "Fetching off"]);
});

test("the last fetch stands before the address, so a phone shows it, unless the user arranged the list", () => {
	expect(list().columns).toEqual(["name", "Status", "company", "enabled", "last_fetch", "kimai_url"]);
	expect(list({ fields: "[]" }).columns.slice(-2)).toEqual(["kimai_url", "last_fetch"]);
	expect(list({ columns: ["company", "last_fetch"] }).columns).toEqual(["name", "Status", "company", "last_fetch"]);
});

test("the menu of the list leads to the page about the app", () => {
	const { menu, routes } = list();
	expect(Object.keys(menu)).toEqual(["About Stempelwerk"]);
	menu["About Stempelwerk"]();
	expect(routes).toEqual([{ route: ["stempelwerk-about"], options: null }]);
});
