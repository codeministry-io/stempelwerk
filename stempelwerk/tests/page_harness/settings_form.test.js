// The dialog of the reconciliation in the form of a Kimai Connection, driven on the stand-in desk of
// settings_form.js: what it shows of a plan, row by row; and the page about the app, which the settings once held. No browser is involved; what a real desk does with the
// dialog, its buttons and its styles is not exercised here.
import { expect, test } from "bun:test";

import contract from "./contract.json";
import { ABOUT, desk, kind, row, settled, stand_in } from "./settings_form.js";

const PLAN = "stempelwerk.api.sync_plan";
// Every call names the company of the connection the form shows.
const COMPANY = { company: "Invented Ltd" };

function open(answer) {
	const stand_in = desk();
	stand_in.buttons["Reconcile master data with Kimai"]();
	const [dialog] = stand_in.dialogs;
	if (answer) stand_in.answer(stand_in.calls[0], answer);
	return { ...stand_in, dialog };
}

test("the rows of the stand-in have the keys of the contract", () => {
	expect(Object.keys(row())).toEqual(contract.keys.sync_row);
	expect(Object.keys(kind("Customer"))).toEqual(contract.keys.sync_kind);
});

test("the dialog asks for the plan when it opens and shows its rows as text", () => {
	const { calls, dialog } = open({
		plan: "p",
		writes: 2,
		kinds: [
			kind("Customer", {
				map: [row({ record: "C-1", name: "Invented <b>North</b>", kimai_id: 7, kimai_name: "Invented <b>North</b>" })],
				create: [row({ record: "C-2", name: "Invented South" })],
				open: [row({ kimai_id: 9, kimai_name: "Invented Foreign", hidden: true, reason: "foreign", text: "Why." })],
			}),
		],
	});

	expect(calls.map((call) => [call.method, call.args])).toEqual([[PLAN, COMPANY]]);
	expect(dialog.lines).toEqual([
		"Customers",
		"Map to the record Kimai holds (1)",
		"Invented <b>North</b> (C-1) ↔ Invented <b>North</b> (Kimai ID 7)",
		"Create in Kimai (1)",
		"Invented South (C-2)",
		"Left open (1)",
		"In Kimai: Invented Foreign (Kimai ID 9, hidden in Kimai). Why.",
	]);
	expect(dialog.primary.disabled).toBe(false);
});

test("a project to map or to create names the customer of Kimai it goes under", () => {
	const { dialog } = open({
		plan: "p",
		writes: 3,
		kinds: [
			kind("Project", {
				map: [row({ record: "P-1", name: "Invented One", kimai_id: 21, kimai_name: "Invented One", kimai_customer: 7 })],
				create: [
					row({ record: "P-2", name: "Invented Two", kimai_customer: 8 }),
					row({ record: "P-3", name: "Invented Three" }),
				],
				open: [row({ record: "P-4", name: "Invented Four", reason: "name_too_short", text: "Why." })],
			}),
		],
	});

	expect(dialog.lines).toEqual([
		"Projects",
		"Map to the record Kimai holds (1)",
		"Invented One (P-1) ↔ Invented One (Kimai ID 21), under the customer with Kimai ID 7",
		"Create in Kimai (2)",
		"Invented Two (P-2), under the customer with Kimai ID 8",
		"Invented Three (P-3), under the customer this plan creates",
		"Left open (1)",
		"In ERPNext: Invented Four (P-4). Why.",
	]);
});

test("a plan that holds a part of the records says that the rest is not written now", () => {
	const { dialog } = open({
		plan: "p",
		writes: 3,
		remaining: 7,
		kinds: [
			kind(
				"Customer",
				{
					map: [row({ record: "C-1", kimai_id: 7, kimai_name: "C-1" })],
					create: [row({ record: "C-2" }), row({ record: "C-3" })],
					open: [row({ record: "C-4", reason: "name_too_short", text: "Why." })],
				},
				{ map: 4, create: 3, open: 5 }
			),
		],
	});

	expect(dialog.lines).toEqual([
		"This plan holds a part of the records. 7 more records to map or to create are not in it, and confirming it does not write them: the plan read after it holds them.",
		"Customers",
		// The count of a list to write is what a confirmation writes; the rest is named below the list.
		"Map to the record Kimai holds (1)",
		"C-1 ↔ C-1 (Kimai ID 7)",
		"… and 4 more with a later plan",
		"Create in Kimai (2)",
		"C-2",
		"C-3",
		"… and 3 more with a later plan",
		// Nothing of what is left open is written, so its list counts all of it.
		"Left open (6)",
		"In ERPNext: C-4. Why.",
		"… and 5 more",
	]);
	expect(dialog.primary.disabled).toBe(false);
});

test("a plan that holds every record says nothing about a rest", () => {
	const { dialog } = open({ plan: "p", writes: 1, remaining: 0, kinds: [kind("Activity", { create: [row({ record: "A-1" })] })] });

	expect(dialog.lines).toEqual([
		"Activity types",
		"Map to the record Kimai holds (0)",
		"Create in Kimai (1)",
		"A-1",
		"Left open (0)",
	]);
});

test("a plan that would write nothing cannot be confirmed", () => {
	const { dialog } = open({ plan: "p", writes: 0, remaining: 0, kinds: [{ kind: "Customer", takes_part: false }] });

	expect(dialog.lines).toEqual([
		"Nothing would be written: no record to map and none to create.",
		"Customers",
		"Switched off in the section Master data sync; takes no part.",
	]);
	expect(dialog.primary.disabled).toBe(true);
});

function sync_now(answer) {
	const stand_in = desk();
	stand_in.buttons["Sync master data now"]();
	stand_in.answer(stand_in.calls[0], answer);
	return stand_in;
}

test("the answer of sync now has the keys of the contract", () => {
	const method = contract.methods.find((one) => one.name === "sync_now");

	expect(method.answer).toEqual(["queued", "job", "noted"]);
});

test("sync now says how many records wait and when the sync log gets a record", () => {
	const { calls, alerts } = sync_now({ queued: true, job: "stempelwerk_sync", noted: 4 });

	expect(calls.map((call) => [call.method, call.args])).toEqual([["stempelwerk.api.sync_now", COMPANY]]);
	expect(alerts).toEqual([
		{
			message:
				"The master data sync was queued. 4 records wait for Kimai; the Kimai Sync Log gets a record of the run if it creates, changes or fails to send any of them.",
			indicator: "green",
		},
	]);
});

test("sync now says that a run without a noted record has nothing to do and leaves no record", () => {
	const { alerts } = sync_now({ queued: true, job: "stempelwerk_sync", noted: 0 });

	expect(alerts).toEqual([
		{
			message:
				"The master data sync was queued, but no record waits for Kimai: the run has nothing to do and leaves no record in the Kimai Sync Log.",
			indicator: "blue",
		},
	]);
});

test("sync now says that a run is queued or running already", () => {
	const { alerts } = sync_now({ queued: false, job: "stempelwerk_sync", noted: 4 });

	expect(alerts).toEqual([
		{ message: "A run of the master data sync is queued or running already.", indicator: "blue" },
	]);
});

function plan(name, record) {
	return { plan: name, writes: 1, remaining: 0, kinds: [kind("Activity", { create: [row({ record })] })] };
}

test("while a plan is read it cannot be read again, and afterwards it can", () => {
	const { calls, dialog, answer } = open();

	expect([dialog.primary.disabled, dialog.secondary.disabled]).toEqual([true, true]);
	answer(calls[0], plan("first", "A-1"));

	expect([dialog.primary.disabled, dialog.secondary.disabled]).toEqual([false, false]);
});

test("a plan that could not be read can be read again and not confirmed", () => {
	const { calls, dialog, fail } = open();

	fail(calls[0]);

	expect(dialog.lines).toEqual(["The plan could not be read. The message says why."]);
	expect([dialog.primary.disabled, dialog.secondary.disabled]).toEqual([true, false]);
});

test("of two readings under way only the later one is shown and remembered, whichever answers last", () => {
	for (const order of [
		[0, 1],
		[1, 0],
	]) {
		const { calls, dialog, answer } = open();
		// A second click that got through although the button is off while the first reading is under way.
		dialog.options.secondary_action();
		expect(calls.map((call) => call.method)).toEqual([PLAN, PLAN]);
		const answers = [plan("older", "A-old"), plan("newer", "A-new")];

		for (const index of order) answer(calls[index], answers[index]);

		expect(dialog.lines).toEqual([
			"Activity types",
			"Map to the record Kimai holds (0)",
			"Create in Kimai (1)",
			"A-new",
			"Left open (0)",
		]);
		expect(dialog.secondary.disabled).toBe(false);
		// The confirmation names the plan on the screen.
		dialog.options.primary_action();
		expect(calls[2].args).toEqual({ ...COMPANY, plan: "newer" });
	}
});

test("the answer of an older reading does not switch the buttons on while the later one is under way", () => {
	const { calls, dialog, answer, fail } = open();
	dialog.options.secondary_action();

	answer(calls[0], plan("older", "A-old"));

	expect(dialog.lines).toEqual(["Reading the records of ERPNext and of Kimai …"]);
	expect([dialog.primary.disabled, dialog.secondary.disabled]).toEqual([true, true]);
	dialog.options.primary_action();
	expect(calls.length).toBe(2);

	fail(calls[1]);
	expect([dialog.primary.disabled, dialog.secondary.disabled]).toEqual([true, false]);
});

test("a confirmation reads the plan again below what it did", () => {
	const { calls, dialog, answer } = open(plan("first", "A-1"));

	dialog.options.primary_action();
	expect([calls[1].method, calls[1].args]).toEqual(["stempelwerk.api.sync_confirm", { ...COMPANY, plan: "first" }]);
	expect(dialog.primary.disabled).toBe(true);
	answer(calls[1], { status: "done", mapped: 0, created: 1, failed: 0, stopped: null, message: null, failures: [], failures_total: 0, failures_more: false });
	answer(calls[2], { plan: "second", writes: 0, remaining: 0, kinds: [] });

	expect(dialog.lines).toEqual([
		"Mapped: 0. Created in Kimai: 1. Failed: 0.",
		"The Kimai Sync Log holds the record of this reconciliation.",
		"Nothing would be written: no record to map and none to create.",
	]);
	expect([dialog.primary.disabled, dialog.secondary.disabled]).toEqual([true, false]);
});

// What the server sends for the page "About Stempelwerk" (block in stempelwerk/about.py).
const ABOUT_BLOCK = {
	mark: "#icon-stempelwerk-lg",
	title: "Stempelwerk 1",
	sentences: ["Free software.", "No <b>warranty</b>."],
	links: [
		{ label: "Source Code", address: "https://example.com/source" },
		{ label: "Licence", address: "https://example.com/licence" },
	],
	new_tab: "(opens in a new tab)",
};

async function about(answer = ABOUT_BLOCK) {
	const loaded = stand_in([ABOUT]);
	const wrapper = loaded.frappe.ui.make_wrapper();
	loaded.frappe.pages["stempelwerk-about"].on_page_load(wrapper);
	if (answer) await loaded.answer(loaded.calls[0], answer);
	return { ...loaded, wrapper };
}

test("the page about the app asks for its block with a read and shows what the server sent, as text", async () => {
	const { calls, wrapper } = await about();

	expect(calls.map((call) => [call.method, call.type])).toEqual([
		["stempelwerk.stempelwerk.page.stempelwerk_about.stempelwerk_about.content", "GET"],
	]);
	expect(wrapper.page.title).toBe("About Stempelwerk");
	expect(wrapper.lines).toEqual(["Stempelwerk 1", "Free software.", "No <b>warranty</b>.", "Source Code", " ↗", " (opens in a new tab)", "Licence", " ↗", " (opens in a new tab)"]);
});

test("the block about the app is named by its title and draws the mark", async () => {
	const { wrapper } = await about();
	const [section] = wrapper.all("section");

	expect([section.className, section.attributes["aria-labelledby"], section.all("h2")[0].attributes.id]).toEqual(["stempelwerk-about", "stempelwerk-about-title", "stempelwerk-about-title"]);
	expect(section.all("use")[0].attributes).toEqual({ href: "#icon-stempelwerk-lg" });
	expect(section.all("svg")[0].attributes["aria-hidden"]).toBe("true");
});

test("a link about the app opens a tab that cannot reach back nor learn the address, and says so to eye and ear", async () => {
	const links = (await about()).wrapper.all("a");

	expect(links.map((link) => [link.attributes.href, link.attributes.target, link.attributes.rel])).toEqual([
		["https://example.com/source", "_blank", "noopener noreferrer"],
		["https://example.com/licence", "_blank", "noopener noreferrer"],
	]);
	for (const link of links) {
		const [label, drawn, spoken] = link.children;
		expect(label.textContent).toBeTruthy();
		// The space keeps the sign off the label, and the words a screen reader says apart from it.
		expect([drawn.textContent, drawn.attributes["aria-hidden"]]).toEqual([" ↗", "true"]);
		expect([spoken.textContent, spoken.className]).toEqual([" (opens in a new tab)", "sr-only"]);
	}
});

test("a page about the app whose block does not come says so instead of staying empty", async () => {
	const { calls, fail, wrapper } = await about(null);

	fail(calls[0]);
	await settled();
	expect(wrapper.lines).toEqual(["The information about Stempelwerk could not be loaded."]);
});

test("the form of a connection holds nothing about the app any more", () => {
	const { page, calls } = desk();

	expect(page.lines).toEqual([]);
	expect(calls).toEqual([]);
});
