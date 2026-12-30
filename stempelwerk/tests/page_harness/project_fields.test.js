// The section "Project fields in Kimai" of a Kimai Connection on the stand-in desk of settings_form.js: a row for the
// period, the hours and the numbers, the plan a person sees before a group goes on, and switching it off again.
import { expect, test } from "bun:test";

import contract from "./contract.json";
import { desk, settled } from "./settings_form.js";

const PLAN = "stempelwerk.api.project_fields_plan";
const ON = "stempelwerk.api.project_fields_on";
const OFF = "stempelwerk.api.project_fields_off";
const COMPANY = "Invented Ltd";
const SENTENCES = [
	"The expected start and end date of a project go to Kimai as its start and end.",
	"The hours budget of a project goes to Kimai, for the whole project or per month.",
	"The number of a project and the number and date of the customer's order go to Kimai.",
];
const NO_PROJECTS = 'Switch "Sync released projects" on first: without it no project goes to Kimai.';

/** The form of a connection that sends projects, with the rows of the section. */
function section(doc = {}, state = {}) {
	const opened = desk({ doc: { sync_projects: 1, ...doc }, ...state });
	const box = opened.frm.fields_dict.project_fields.wrapper;
	return { ...opened, box, rows: () => box.all("button") };
}

function change(values = {}) {
	return { record: "PROJ-0001", name: "Invented Bridge", kimai_id: 7, field: "start", old: null, new: null, clears: false, waits: false, ...values };
}

function blocked(values = {}) {
	return { record: "PROJ-0001", name: "Invented Bridge", kimai_id: 7, field: "number", value: "PROJ-0001", reason: "number_taken", text: "Why.", held: null, ...values };
}

/** A plan in the shape of the contract. */
function plan(values = {}) {
	const { changes = [], blocked = [], group = "period" } = values;
	return {
		plan: "p",
		group,
		projects: 1,
		changed: new Set(changes.map((row) => row.record)).size,
		unchanged: 0,
		values: changes.length,
		cleared: changes.filter((row) => row.clears).length,
		waits: false,
		uncreated: 0,
		dates_beside: 0,
		changes,
		blocked,
		...values,
	};
}

const PLACE = { period: 0, hours: 1, numbers: 2 };

/** Press "Switch on …" of a group and answer with its plan. */
async function open(answer, group = "period", doc) {
	const opened = section(doc);
	opened.rows()[PLACE[group]].fire("click");
	const [dialog] = opened.dialogs;
	if (answer) await opened.answer(opened.calls[0], { ...answer, group });
	return { ...opened, dialog, body: dialog.fields_dict.body.wrapper };
}

test("the rows of the stand-in have the keys of the contract", () => {
	expect(Object.keys(plan())).toEqual(contract.methods.find((one) => one.name === "project_fields_plan").answer);
	expect(Object.keys(change())).toEqual(contract.keys.project_fields_change);
	expect(Object.keys(blocked())).toEqual(contract.keys.project_fields_blocked);
	expect(Object.keys(PLACE)).toEqual(contract.project_field_groups);
	expect(contract.project_fields_methods.map((name) => `stempelwerk.api.${name}`)).toEqual([PLAN, ON, OFF]);
});

test("each group has a row with its state in words, one sentence and one button", () => {
	const { box, calls, rows } = section({ sync_project_hours: 1 });

	expect(box.lines).toEqual([
		"Period", "Off", SENTENCES[0], "Switch on …",
		"Hours Budget", "On", SENTENCES[1], "Switch off",
		"Numbers", "Off", SENTENCES[2], "Switch on …",
	]);
	expect(box.all("span").filter((node) => node.theme).map((node) => node.theme)).toEqual(["gray", "green", "gray"]);
	expect(rows().map((button) => Boolean(button.disabled))).toEqual([false, false, false]);
	// Three buttons read the same, so each says to a screen reader which group it is for.
	expect(rows().map((button) => button.attributes["aria-label"])).toEqual([
		"Switch on …: Period",
		"Switch off: Hours Budget",
		"Switch on …: Numbers",
	]);
	expect(calls).toEqual([]);
});

test("while a group cannot go on its button is locked and the sentence beside it says why", () => {
	const off = section({ sync_projects: 0 });
	const fresh = section({}, { is_new: true });
	const dirty = section({}, { dirty: true });

	for (const [{ box, rows }, reason] of [[off, NO_PROJECTS], [fresh, "Save this connection first."], [dirty, "Save your changes first."]]) {
		expect(rows().map((button) => button.disabled)).toEqual([true, true, true]);
		expect(box.lines.filter((line) => line.includes(reason))).toHaveLength(3);
	}
});

test("a group that is on can go off although no projects are sent", () => {
	const { box, rows } = section({ sync_projects: 0, sync_project_period: 1 });

	expect(rows().map((button) => button.disabled)).toEqual([false, true, true]);
	expect(box.lines.filter((line) => line.includes(NO_PROJECTS))).toHaveLength(3);
});

test("a change in the form locks the buttons at once, and saving opens them again", async () => {
	const { frm, refresh, rows } = section({ sync_project_period: 1 });
	refresh();

	frm.dirty();
	expect(rows().map((button) => button.disabled)).toEqual([true, true, true]);
	await frm.save();
	refresh();
	expect(rows().map((button) => button.disabled)).toEqual([false, false, false]);
});

test("whom the server refuses sees the state and is offered no button", () => {
	for (const state of [{ roles: ["Accounts Manager"] }, { write: 0 }]) {
		const { box, rows } = section({ sync_projects: 0, sync_project_period: 1 }, state);
		expect(rows()).toEqual([]);
		expect(box.lines).toEqual(["Period", "On", SENTENCES[0], "Hours Budget", "Off", SENTENCES[1], "Numbers", "Off", SENTENCES[2]]);
	}
});

test("the plan is read when the dialog opens, and nothing is switched on by opening or closing it", async () => {
	const { calls, dialog, focused, frm, rows } = await open(plan({ changes: [change({ new: "2026-12-01" })] }));

	expect(calls.map(({ method, args }) => [method, args])).toEqual([[PLAN, { company: COMPANY, group: "period" }]]);
	expect(dialog.options.title).toBe("Switch on: Period");
	expect(dialog.options.primary_action_label).toBe("Switch on and send");
	expect(dialog.primary.disabled).toBe(false);
	dialog.hide();
	expect([calls.length, frm.reloads, frm.saves]).toEqual([1, 0, 0]);
	expect(focused()).toBe(rows()[0]);
});

test("the plan cannot be confirmed before it is read", async () => {
	const { calls, dialog, fail } = await open();

	expect(dialog.primary.disabled).toBe(true);
	dialog.press();
	expect(calls).toHaveLength(1);
	await fail(calls[0]);
	expect(dialog.lines).toEqual(["The plan could not be read. The message says why."]);
	expect([dialog.primary.disabled, dialog.secondary.disabled]).toEqual([true, false]);
});

test("cleared values stand first and say so in words, the others with the old and the new value by project", async () => {
	const { body, dialog } = await open(
		plan({
			projects: 5,
			unchanged: 3,
			changes: [
				change({ record: "PROJ-0002", name: "Invented Tower", field: "end", old: "2027-01-31", clears: true }),
				change({ old: "2026-11-01", new: "2026-12-01" }),
				change({ field: "end", new: "2027-03-31" }),
			],
		})
	);

	expect(dialog.lines).toEqual([
		"Values that change in Kimai: 3, in 2 of 5 projects.",
		"Cleared in Kimai (1)",
		"Project", "Field", "Value in Kimai", "From ERPNext",
		"Invented Tower (PROJ-0002)", "End", "31.01.2027", "will be cleared",
		"Changed in Kimai (2)",
		"Project", "Field", "Value in Kimai", "From ERPNext",
		"Invented Bridge (PROJ-0001)", "Start", "01.11.2026", "01.12.2026",
		"End", "(empty)", "31.03.2027",
		"Projects without a change: 3",
	]);
	// The name of a project stands once, before all its fields.
	const names = body.all("th").filter((cell) => cell.attributes.scope === "rowgroup");
	expect(names.map((cell) => [cell.textContent, cell.attributes.rowspan])).toEqual([
		["Invented Tower (PROJ-0002)", "1"],
		["Invented Bridge (PROJ-0001)", "2"],
	]);
});

test("hours are hours and minutes, and the kind of the budget is said in words", async () => {
	const { dialog } = await open(
		plan({
			changes: [
				change({ field: "timeBudget", old: 3600, new: 0, clears: true }),
				change({ field: "timeBudget", old: 0, new: 45000 }),
				change({ field: "budgetType", new: "month" }),
				change({ record: "PROJ-0002", field: "timeBudget", old: 3601, new: 360000 }),
				change({ record: "PROJ-0002", field: "budgetType", old: "month" }),
			],
		}),
		"hours"
	);
	const text = dialog.lines.join(" | ");

	expect(text).toContain("Hours budget | 1:00 h | will be cleared");
	expect(text).toContain("Hours budget | (empty) | 12:30 h");
	expect(text).toContain("Hours budget counts | for the whole project | per month");
	// A value of Kimai that is no whole minute would otherwise read like the new one.
	expect(text).toContain("Hours budget | 1:00:01 h | 100:00 h");
	expect(text).toContain("Hours budget counts | per month | for the whole project");
	expect(dialog.lines).toContain("In Kimai this also counts for a budget of money someone keeps there by hand.");
});

test("numbers are named, and what comes from ERPNext or Kimai is only ever text", async () => {
	const hostile = "<img src=x onerror=alert(1)>";
	const { dialog } = await open(
		plan({
			changes: [
				change({ name: hostile, field: "number", old: hostile, new: "PROJ-0001" }),
				change({ name: hostile, field: "orderNumber", new: hostile }),
				change({ name: hostile, field: "orderDate", new: "2026-11-30" }),
			],
			blocked: [blocked({ name: hostile, field: "orderNumber", value: hostile })],
		}),
		"numbers"
	);

	expect(dialog.lines).toEqual([
		"Values that change in Kimai: 3, in 1 of 1 projects.",
		"Changed in Kimai (3)",
		"Project", "Field", "Value in Kimai", "From ERPNext",
		`${hostile} (PROJ-0001)`, "Project number", hostile, "PROJ-0001",
		"Customer's order number", "(empty)", hostile,
		"Customer's order date", "(empty)", "30.11.2026",
		"Does not go to Kimai (1)",
		"Why.",
		`${hostile} (PROJ-0001): Customer's order number ${hostile}`,
	]);
});

test("what cannot go stands under its own heading, each reason once with the projects it holds for", async () => {
	const { dialog } = await open(
		plan({
			projects: 4,
			blocked: [
				blocked({ field: "start", value: "2026-12-01", text: "Correct the dates." }),
				blocked({ field: "end", value: "2026-11-01", text: "Correct the dates." }),
				blocked({ record: "PROJ-0002", name: "PROJ-0002", field: null, value: null, text: "Gone." }),
				blocked({ record: "PROJ-0003", name: "Invented Tunnel", field: "start", value: "2027-05-01", text: "Correct the dates." }),
			],
		})
	);

	expect(dialog.lines).toEqual([
		"Nothing changes in Kimai now.",
		"Does not go to Kimai (4)",
		"Correct the dates.",
		"Invented Bridge (PROJ-0001): Start 01.12.2026, End 01.11.2026",
		"Invented Tunnel (PROJ-0003): Start 01.05.2027",
		"Gone.",
		"PROJ-0002",
	]);
});

test("a plan without a change says so and can be confirmed all the same", async () => {
	const { calls, dialog } = await open(plan({ projects: 2, unchanged: 2 }));

	expect(dialog.lines).toEqual(["Nothing changes in Kimai now.", "Projects without a change: 2"]);
	expect(dialog.primary.disabled).toBe(false);
	dialog.press();
	expect(calls[1].method).toBe(ON);
});

test("the plan says when the values wait and how many projects Kimai does not hold yet", async () => {
	const { dialog } = await open(plan({ waits: true, uncreated: 2 }));

	expect(dialog.lines).toEqual([
		"Nothing changes in Kimai now.",
		"Change in Kimai is switched off in the section Master data sync. Kimai gets these values only once it is on.",
		"Released projects that are not in Kimai yet: 2. Those the sync creates there get the values at once. Where it takes over a project of the same name, they go only once Change in Kimai is on.",
	]);
});

test("with the switch on a project that is not in Kimai yet gets the values however it comes there", async () => {
	const { dialog } = await open(plan({ uncreated: 2 }));

	expect(dialog.lines).toContain(
		"Released projects that are not in Kimai yet: 2. They get the values as soon as the sync creates them there or takes over a project of the same name."
	);
});

test("values that wait for the switch stand apart from those the next run sends", async () => {
	const { dialog } = await open(
		plan({
			projects: 2,
			waits: true,
			changes: [
				change({ record: "P-2", name: "Invented Tunnel", field: "end", old: "2027-01-31", clears: true, waits: true }),
				change({ new: "2026-12-01" }),
				change({ record: "P-2", name: "Invented Tunnel", new: "2026-12-02", waits: true }),
			],
		})
	);

	expect(dialog.lines).toEqual([
		"Values that change in Kimai: 3, in 2 of 2 projects.",
		"Change in Kimai is switched off in the section Master data sync. With the next run Kimai gets only what a project the sync created there did not get yet, 1 of these values. The others go once it is on.",
		"Changed in Kimai (1)",
		"Project", "Field", "Value in Kimai", "From ERPNext",
		"Invented Bridge (PROJ-0001)", "Start", "(empty)", "01.12.2026",
		"Waits for Change in Kimai (2)",
		"Project", "Field", "Value in Kimai", "From ERPNext",
		"Invented Tunnel (P-2)", "End", "31.01.2027", "will be cleared",
		"Start", "(empty)", "02.12.2026",
	]);
});

test("where every value waits the plan says so once and keeps its tables", async () => {
	const { dialog } = await open(plan({ waits: true, changes: [change({ new: "2026-12-01", waits: true })] }));

	expect(dialog.lines).toContain(
		"Change in Kimai is switched off in the section Master data sync. Kimai gets these values only once it is on."
	);
	expect(dialog.lines).toContain("Changed in Kimai (1)");
	expect(dialog.lines.join()).not.toContain("Waits for");
});

test("a field that waits for Kimai is shown with what Kimai holds, and dates that may move are announced", async () => {
	const { dialog } = await open(plan({ dates_beside: 3, blocked: [blocked({ held: "0815" }), blocked({ record: "P-2", name: "Invented Tunnel", field: "timeBudget", value: 3600, held: 0 })] }), "numbers");

	expect(dialog.lines).toContain("Invented Bridge (PROJ-0001): Project number PROJ-0001 (in Kimai now: 0815)");
	expect(dialog.lines).toContain("Invented Tunnel (P-2): Hours budget 1:00 h");
	expect(dialog.lines).toContain(
		"Projects with a date in Kimai that belongs to a group that is off: 3. Kimai may show that date a day earlier or later afterwards, when the user of the API token has another time zone there than whoever saved the project."
	);
});

test("the confirmation names the plan on the screen, says what follows and gives the keyboard to the new button", async () => {
	const { alerts, answer, calls, dialog, focused, frm, refresh, rows } = await open(plan({ changes: [change({ new: "2026-12-01" })] }));

	dialog.press();
	expect([calls[1].method, calls[1].args]).toEqual([ON, { company: COMPANY, group: "period", plan: "p" }]);
	expect(dialog.primary.disabled).toBe(true);
	await answer(calls[1], { status: "done", group: "period", noted: 3, message: null });

	expect([dialog.open, frm.reloads]).toEqual([false, 1]);
	expect(alerts).toEqual([{ message: "Switched on. Released projects that wait for the next run: 3", indicator: "green" }]);
	frm.doc.sync_project_period = 1;
	refresh();
	expect(rows()[0].textContent).toBe("Switch off");
	expect(focused()).toBe(rows()[0]);
	// Once only: a later refresh takes the keyboard from nobody.
	refresh();
	expect(focused()).not.toBe(rows()[0]);
});

test("a plan that is out of date switches nothing on, is read again and says so", async () => {
	const { answer, calls, dialog, focused, frm } = await open(plan({ changes: [change({ new: "2026-12-01" })] }));

	dialog.press();
	await answer(calls[1], { status: "stale", group: "period", noted: 0, message: "Changed since." });
	expect([calls[2].method, calls[2].args]).toEqual([PLAN, { company: COMPANY, group: "period" }]);
	expect(dialog.lines[0]).toBe("Changed since.");
	expect(focused().text).toBe("Changed since.");
	expect(dialog.primary.disabled).toBe(true);
	await answer(calls[2], plan({ plan: "newer", changes: [change({ new: "2026-12-24" })] }));

	expect(dialog.lines.slice(0, 2)).toEqual(["Changed since.", "Values that change in Kimai: 1, in 1 of 1 projects."]);
	expect([dialog.open, frm.reloads]).toEqual([true, 0]);
	dialog.press();
	expect(calls[3].args.plan).toBe("newer");
});

test("a confirmation the server refuses reads the plan again", async () => {
	const { calls, dialog, fail } = await open(plan());

	dialog.press();
	await fail(calls[1]);
	expect(calls.map((call) => call.method)).toEqual([PLAN, ON, PLAN]);
	expect(dialog.open).toBe(true);
});

test("switching off asks first, says that Kimai keeps its values and calls the server only on a yes", async () => {
	const { alerts, answer, calls, confirms, focused, frm, rows } = section({ sync_project_hours: 1 });

	rows()[1].fire("click");
	expect(calls).toEqual([]);
	expect([confirms[0].message, confirms[0].primary_label]).toEqual([
		"Switch Hours Budget off? Kimai keeps the values it has; later changes in ERPNext no longer go there.",
		"Switch off",
	]);
	confirms[0].close();
	expect([calls.length, focused() === rows()[1]]).toEqual([0, true]);

	rows()[1].fire("click");
	confirms[1].confirmed();
	expect(calls.map(({ method, args }) => [method, args])).toEqual([[OFF, { company: COMPANY, group: "hours" }]]);
	await answer(calls[0], { group: "hours", was_on: true });
	expect(alerts).toEqual([{ message: "Switched off. Kimai keeps the values it has.", indicator: "green" }]);
	expect(frm.reloads).toBe(1);
	await settled();
});

test("the section brings its own look: blocks where it is narrow, and a visible focus", () => {
	const { styles } = section();
	const css = styles["stempelwerk-project-fields"];

	expect(css).toContain("container-type: inline-size");
	expect(css).toContain("@container (max-width: 480px)");
	expect(css).toContain(":focus-visible");
	expect(css).toContain("overflow-wrap: anywhere");
	// Else a long project name takes the room and the words of the other columns break in the middle.
	expect(css).toContain("table-layout: fixed");
});
