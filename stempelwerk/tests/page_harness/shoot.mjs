// Drives the import overview in a real Chromium: index.html with the compiled bundle, the stand-in desk and the
// invented example data. Uses the system's Chromium through playwright-core (no browser is downloaded): CHROMIUM
// names it, else /opt/homebrew/bin/chromium.
//
//   bun shoot.mjs             every scenario × 390/820/1440 × light/dark, in German, as full-page PNGs in shots/,
//                             named <scenario>-<width>-<theme>.png, and the keyboard walk at each width in both
//                             themes in shots/keyboard.md. Needs the desk's stylesheet: `bun fetch_desk_css.mjs`
//                             first.
//   bun shoot.mjs --stand-in  the same with the plain stand-in stylesheet, for a look without the desk's own; the
//                             report and the names of the files say so, and it proves nothing about colours.
//   bun shoot.mjs --check     no screenshots and no desk stylesheet needed: every scenario at the three widths in
//                             the light theme, and the keyboard walk.
//   --only=ready,empty        some scenarios only.
//
// The dashboard is run by dashboard_shoot.mjs after the import overview, in the same browser and modes.
//
// Every mode fails on a console error, an uncaught exception, a failed request, horizontal overflow at 390 pixels,
// a touch target under 44 pixels at 390 and 820, a flaw of the look that can be measured (look_checks), or a step
// of the keyboard walk that does not land where it should, with a focus ring that stands out from its ground,
// uncovered. The period picker shows its months in cells of one height with every name on one line
// (period_checks.mjs). The page keeps its distance to the body of the desk's page, and from 1200 pixels its list does not scroll
// sideways (frame_checks.mjs): at 1200 pixels, the narrowest width of the widest arrangement, the scenarios that show
// the list are looked at as well. Exits 1 when any check fails, after writing shots/report.txt.
import { existsSync } from "node:fs";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { build_page } from "./build.mjs";
import { DASHBOARD_NAMES, shoot_dashboard } from "./dashboard_shoot.mjs";
import { COMPANIES, SCENARIOS } from "./fixtures.js";
import { EDGE, EDGE_SCENARIOS, frame_checks } from "./frame_checks.mjs";
import { period_checks } from "./period_checks.mjs";
import { DESK_CSS, serve } from "./serve.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SHOTS = path.join(HERE, "shots");
const CHECK = process.argv.includes("--check");
const STAND_IN = process.argv.includes("--stand-in");
const ONLY = (process.argv.find((arg) => arg.startsWith("--only=")) || "").slice(7).split(",").filter(Boolean);
const WIDTHS = [390, 820, 1440];
const THEMES = CHECK ? ["light"] : ["light", "dark"];
const styled = existsSync(DESK_CSS);

// Waits until the page has mounted and no call has been in flight for a while.
async function settle(page, quiet = 250) {
	await page.waitForFunction(() => window.__harness && window.__harness.mounted, null, { timeout: 10000 });
	let still = 0;
	const start = Date.now();
	while (still < quiet && Date.now() - start < 8000) {
		const pending = await page.evaluate(() => window.__harness.pending);
		still = pending ? 0 : still + 50;
		await page.waitForTimeout(50);
	}
	// Skeletons show after 300 ms; a state that stays is looked at once they stand.
	await page.waitForTimeout(340);
}

// What a person meets on a small screen: anything wider than the window, and touch targets under 44 px.
async function touch_checks(page) {
	return page.evaluate(() => {
		const width = document.documentElement.clientWidth;
		const visible = (element) => {
			const style = getComputedStyle(element);
			const box = element.getBoundingClientRect();
			return style.visibility !== "hidden" && style.display !== "none" && box.width > 1 && box.height > 1 && style.clip !== "rect(0px, 0px, 0px, 0px)";
		};
		const describe = (element) => `${element.tagName.toLowerCase()}${element.className && typeof element.className === "string" ? `.${element.className.trim().split(/\s+/).join(".")}` : ""} "${(element.getAttribute("aria-label") || element.textContent || "").trim().replace(/\s+/g, " ").slice(0, 40)}"`;
		const wide = [...document.querySelectorAll(".stempelwerk-import *")]
			.filter(visible)
			.filter((element) => element.getBoundingClientRect().right > width + 0.5 && !element.closest('[aria-hidden="true"]'))
			.filter((element, index, all) => !all.some((other) => other !== element && other.contains(element)))
			.map((element) => `${describe(element)} ends at ${Math.round(element.getBoundingClientRect().right)}`);
		const overflow = document.documentElement.scrollWidth > width ? [`the page scrolls sideways: ${document.documentElement.scrollWidth} > ${width}`] : [];
		const targets = [...document.querySelectorAll('.stempelwerk-import button, .stempelwerk-import a[href], .stempelwerk-import input, .stempelwerk-import select, .stempelwerk-import [role="option"]')]
			.filter(visible)
			.map((element) => {
				// Below 768 pixels the first line of an entry is its link, whose area is the whole row (EntryRow.vue).
				const hit = element.closest("label") || (element.matches(".stempelwerk-import__entry-link") ? element.closest("[data-key]") : element);
				return { element, height: Math.max(hit.getBoundingClientRect().height, element.getBoundingClientRect().height) };
			})
			.filter(({ height }) => height < 43.5)
			.map(({ element, height }) => `${describe(element)} is ${Math.round(height)} px high`);
		return { overflow: [...overflow, ...wide], targets };
	});
}

// What the eye would catch and a measure can hold, at every width and in both themes: a dot that is not round, a
// pill cut by its cell, a fetch status of more than two lines, a date broken over two lines, and a line of a row or
// the name of a tile cut by an ellipsis with no title that says it whole.
async function look_checks(page) {
	return page.evaluate(() => {
		const root = document.querySelector(".stempelwerk-import");
		if (!root) return [];
		const found = [];
		const said = (element) => `"${(element.textContent || "").trim().replace(/\s+/g, " ").slice(0, 40)}"`;
		const visible = (element) => {
			const box = element.getBoundingClientRect();
			return box.width > 1 && box.height > 1 && getComputedStyle(element).visibility !== "hidden";
		};
		for (const element of root.querySelectorAll(".indicator, .indicator-pill")) {
			if (!visible(element) && !element.matches(".indicator")) continue;
			const dot = getComputedStyle(element, "::before");
			if (dot.content === "none" || dot.display === "none") continue;
			const [wide, high] = [parseFloat(dot.width), parseFloat(dot.height)];
			if (Math.abs(wide - high) > 0.5) found.push(`the dot of ${said(element.parentElement)} is ${wide} × ${high} pixels`);
		}
		for (const pill of root.querySelectorAll(".indicator-pill")) {
			if (!visible(pill)) {
				found.push(`the pill ${said(pill)} has no room`);
				continue;
			}
			const box = pill.getBoundingClientRect();
			for (let around = pill.parentElement; around && around !== root; around = around.parentElement) {
				if (getComputedStyle(around).overflowX === "visible") continue;
				const frame = around.getBoundingClientRect();
				if (box.right > frame.right + 0.5 || box.left < frame.left - 0.5) found.push(`the pill ${said(pill)} is cut by ${said(around)}`);
			}
		}
		const status = root.querySelector(".stempelwerk-import__fetch-status");
		if (status && visible(status)) {
			const lines = Math.round(status.getBoundingClientRect().height / parseFloat(getComputedStyle(status).lineHeight));
			if (lines > 2) found.push(`the fetch status takes ${lines} lines`);
		}
		for (const cell of root.querySelectorAll('[role="row"][data-key] > [role="gridcell"]:first-child')) {
			const lines = Math.round(cell.getBoundingClientRect().height / parseFloat(getComputedStyle(cell).lineHeight));
			if (lines > 1) found.push(`the date ${said(cell)} breaks over ${lines} lines`);
		}
		for (const line of root.querySelectorAll(".stempelwerk-import__line, .stempelwerk-import__tile-label > span:last-child")) {
			if (!visible(line) || line.scrollWidth <= line.clientWidth + 1) continue;
			if (!line.closest("[title]")) found.push(`${said(line)} is cut and no title says it whole`);
		}
		return [...new Set(found)];
	});
}

async function open(browser, server, { scenario, width, theme, check }) {
	const context = await browser.newContext({ viewport: { width, height: 900 }, deviceScaleFactor: 1, reducedMotion: "reduce" });
	const page = await context.newPage();
	const errors = [];
	// The console names a failed load without its URL; the response and the failed request below name it, so that
	// console line would only repeat them.
	page.on("console", (message) => message.type() === "error" && !/^Failed to load resource/.test(message.text()) && errors.push(message.text()));
	page.on("pageerror", (error) => errors.push(`uncaught: ${error.message}`));
	page.on("response", (response) => response.status() >= 400 && errors.push(`HTTP ${response.status()} ${response.request().method()} ${response.url()}`));
	page.on("requestfailed", (request) => errors.push(`request failed: ${request.url()} (${request.failure() ? request.failure().errorText : "no reason"})`));
	await page.goto(`http://127.0.0.1:${server.port}/?scenario=${scenario}&theme=${theme}&lang=de&delay=${check ? 20 : 120}`);
	await settle(page);
	return { context, page, errors };
}

// Widens the window until the page's own element, which decides the arrangement, has the width asked for: where the
// scroll bar of the window takes room, as on Linux, the element is narrower than the window.
async function fit_element(page, width) {
	const missing = await page.evaluate((wanted) => wanted - document.querySelector(".stempelwerk-import").getBoundingClientRect().width, width);
	if (missing <= 0) return;
	await page.setViewportSize({ width: width + Math.ceil(missing), height: 900 });
	await settle(page);
}

const ROWS = ".stempelwerk-import [data-key]";
const PERIOD_BUTTON = '.stempelwerk-import [aria-controls="stempelwerk-import-period-panel"]';

// The scenarios that are a state after an action: the page gets there by its own controls.
async function act(page, action, width) {
	if (action === "map" || action === "map_refused") {
		await page.locator(`${ROWS}[data-state="unmapped"] button`).first().click();
		await page.waitForTimeout(200);
		if (action === "map_refused") {
			await page.locator(".stempelwerk-import__mapping input").first().fill("PROJ-0001");
			await page.keyboard.press("Enter");
		}
	} else if (action === "filter") {
		await page.locator('.stempelwerk-import [data-shortcut="customer-filter"]').click();
	} else if (action === "company" || action === "details") {
		await page.locator(`.stempelwerk-import [data-action="${action}"]`).click();
	} else if (action === "period") {
		await page.locator(PERIOD_BUTTON).click();
	} else if (action === "shortcuts") {
		if (width < 768) {
			await page.locator("#harness-menu-button").click();
			await page.locator("#harness-menu button").first().click();
		} else await page.locator('.stempelwerk-import [data-shortcut="help"]').click();
	}
	await settle(page, 300);
}

// --- the keyboard walk --------------------------------------------------------------------------------------------

const FOCUS = () => {
	const element = document.activeElement;
	const said = (document.querySelector(".stempelwerk-import__announcer") || {}).textContent || "";
	const base = { url: location.pathname + location.search, said: said.trim() };
	if (!element || element === document.body) return { ...base, role: "body", name: "", key: "", state: "", visible: false, covered: false, inside: "" };
	const tag = element.tagName.toLowerCase();
	const type = (element.getAttribute("type") || "").toLowerCase();
	const implicit = { button: "button", a: "link", select: "combobox", textarea: "textbox", li: "listitem", h1: "heading", h2: "heading", h3: "heading" };
	const role = element.getAttribute("role") || (tag === "input" ? ({ search: "searchbox" }[type] || "textbox") : implicit[tag] || tag);
	const labelled = element.getAttribute("aria-labelledby");
	const name = (element.getAttribute("aria-label") || (labelled ? labelled.split(" ").map((id) => document.getElementById(id)?.textContent || "").join(" ") : "") || element.value || element.textContent || "").replace(/\s+/g, " ").trim();
	const style = getComputedStyle(element);
	const outlined = style.outlineStyle !== "none" && parseFloat(style.outlineWidth) >= 2;
	// The ring has to stand out from the ground it lies on, 3:1 at least (WCAG 1.4.11): the first background that
	// is not see-through, from the element outwards. A ring set off from its element lies on what is around that: the
	// chosen month and the primary buttons are filled with the colour of the ring.
	const parts = (colour) => (colour.match(/[\d.]+/g) || []).map(Number);
	const light = ([red, green, blue]) => [red, green, blue].map((value) => value / 255).map((value) => (value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4)).reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
	let ground = [255, 255, 255];
	for (let around = outlined && parseFloat(style.outlineOffset) > 0 ? element.parentElement : element; around; around = around.parentElement) {
		const colour = parts(getComputedStyle(around).backgroundColor);
		if (colour.length >= 3 && (colour.length < 4 || colour[3] > 0.5)) {
			ground = colour;
			break;
		}
	}
	const [brighter, darker] = [light(parts(style.outlineColor)), light(ground)].sort((one, other) => other - one);
	const contrast = (brighter + 0.05) / (darker + 0.05);
	const ring = outlined ? contrast >= 3 : style.boxShadow !== "none";
	// A ring is owed where the browser counts the focus as visible-worthy (:focus-visible, WCAG 2.4.7): always after
	// a key. The walk uses keys only.
	const visible = element.matches(":focus-visible") ? ring : true;
	const box = element.getBoundingClientRect();
	const at = document.elementFromPoint(Math.min(box.left + box.width / 2, innerWidth - 1), Math.min(box.top + Math.min(box.height / 2, 10), innerHeight - 1));
	const covered = Boolean(at && !element.contains(at) && !at.contains(element));
	const row = element.closest("[data-key]");
	const region = element.closest('[role="dialog"], [data-region]');
	const inside = region ? region.dataset.region || region.getAttribute("role") : "";
	return { ...base, role, name: name.slice(0, 80), key: row ? row.dataset.key : "", own_row: row === element, state: row ? row.dataset.state : "", pressed: element.getAttribute("aria-pressed") || "", visible, covered, inside };
};

async function focus(page) {
	return page.evaluate(FOCUS);
}

async function press(page, key, wait = 120) {
	await page.keyboard.press(key);
	await page.waitForTimeout(wait);
	return focus(page);
}

const FIRST = "TS-2026-00048";
const LAST = "TS-2026-00045";
const on_row = (key) => (now) => now.own_row && now.key === key;

// The same walk at every width: the keys are one table (keyboard.js), only the arrangement differs.
function walk_steps(width) {
	return [
		{
			text: "Tab from the top of the page reaches its first control, in the toolbar",
			run: async (page) => {
				await page.locator("#harness-menu-button").focus();
				return press(page, "Tab");
			},
			expect: (now) => now.role === "button" && now.inside === "toolbar",
		},
		{ text: "F6 moves on to the totals per state", run: (page) => press(page, "F6"), expect: (now) => now.inside === "totals" && now.pressed !== "" },
		{ text: "F6 moves on to the list, onto its first entry", run: (page) => press(page, "F6"), expect: on_row(FIRST) },
		{ text: "Shift+F6 moves back to the totals", run: (page) => press(page, "Shift+F6"), expect: (now) => now.inside === "totals" },
		{ text: "F6 comes back to the entry that held the focus", run: (page) => press(page, "F6"), expect: on_row(FIRST) },
		{ text: "the down arrow moves to the next entry", run: (page) => press(page, "ArrowDown"), expect: on_row("TS-2026-00047") },
		{ text: "End jumps to the last entry", run: (page) => press(page, "End"), expect: on_row(LAST) },
		{ text: "Home jumps to the first entry", run: (page) => press(page, "Home"), expect: on_row(FIRST) },
		{
			text: "the right arrow moves into the row, onto its first control",
			run: (page) => press(page, "ArrowRight"),
			expect: (now) => (now.role === "link" || now.role === "button") && !now.own_row && now.key === FIRST,
		},
		{ text: "the left arrow comes back to the row", run: (page) => press(page, "ArrowLeft"), expect: on_row(FIRST) },
		{ text: "] moves to the next unmapped entry", run: (page) => press(page, "]"), expect: (now) => on_row(LAST)(now) && now.state === "unmapped" },
		{ text: "[ moves back to the unmapped entry before", run: (page) => press(page, "["), expect: on_row(FIRST) },
		{
			text: "Enter opens the Timesheet of the entry",
			run: (page) => press(page, "Enter", 250),
			expect: (now) => now.url === `/desk/timesheet/${FIRST}`,
			leaves: true,
		},
		{
			text: "back from the Timesheet the entry holds the focus again",
			run: async (page) => {
				await page.goBack();
				await page.waitForTimeout(300);
				return focus(page);
			},
			expect: on_row(FIRST),
		},
		{ text: "M opens the mapping form with the focus in its field", run: (page) => press(page, "m", 350), expect: (now) => now.role === "textbox" && now.inside === "dialog" },
		{
			text: "Escape closes the form and the focus returns to the entry",
			run: (page) => press(page, "Escape", 250),
			expect: on_row(FIRST),
		},
		{
			text: "M again, the document typed, Enter saves: the entry is mapped without a fetch, holds the focus, and the result is announced",
			run: async (page) => {
				await press(page, "m", 350);
				await page.keyboard.type("PROJ-0001");
				await page.keyboard.press("Enter");
				await settle(page);
				const calls = await page.evaluate(() => window.__harness.calls.map(([name]) => name));
				return { ...(await focus(page)), fetched: calls.includes("fetch_now") };
			},
			expect: (now) => on_row(FIRST)(now) && now.state === "mapped" && /Zuordnung gespeichert/.test(now.said) && !now.fetched,
		},
		{
			text: "/ opens the customer filter with the focus inside it",
			run: (page) => press(page, "/", 300),
			expect: (now) => now.inside === "dialog" && (width < 768 ? now.role === "option" : now.role === "searchbox"),
		},
		{
			text: "Escape closes the filter and the focus returns to its button",
			run: (page) => press(page, "Escape", 250),
			expect: (now) => now.role === "button" && now.inside === "toolbar",
		},
		{
			text: "Alt+← shows the month before and says so",
			run: async (page) => {
				await page.keyboard.press("Alt+ArrowLeft");
				await settle(page);
				return focus(page);
			},
			expect: (now) => /period=2026-11/.test(now.url) && /Zeitraum: /.test(now.said),
			unfocused: true,
		},
		{
			text: "Alt+→ comes back to the month",
			run: async (page) => {
				await page.keyboard.press("Alt+ArrowRight");
				await settle(page);
				return focus(page);
			},
			expect: (now) => /period=2026-12/.test(now.url),
			unfocused: true,
		},
		{
			text: "Alt+R fetches: the result arrives without a reload, brings its entry and is announced",
			run: async (page) => {
				await page.keyboard.press("F6");
				await page.keyboard.press("Alt+r");
				await page.waitForTimeout(700);
				await settle(page);
				const rows = await page.locator(ROWS).count();
				return { ...(await focus(page)), rows };
			},
			expect: (now) => /Der Abruf ist beendet/.test(now.said) && now.rows === 5,
			unfocused: true,
		},
		{
			text: "? opens the shortcut help with the focus inside it",
			run: (page) => press(page, "?", 300),
			expect: (now) => now.inside === "dialog" && now.role === "button",
		},
		{
			text: "Escape closes the help and the focus goes back to where it was",
			run: (page) => press(page, "Escape", 250),
			expect: (now) => now.role !== "body" && now.inside !== "dialog",
		},
	];
}

const in_picker = (name) => (now) => now.inside === "dialog" && now.name === name;

// The period picker by its keys alone; with the date fields of the browser and with those of the desk.
function period_steps(scenario) {
	return [
		{
			text: "Enter on the period opens its picker, on the month shown",
			run: async (page) => {
				await page.locator(PERIOD_BUTTON).focus();
				return press(page, "Enter", 250);
			},
			expect: in_picker("Dezember 2026, aktueller Monat"),
		},
		{ text: "the left arrow moves to the month before", run: (page) => press(page, "ArrowLeft"), expect: in_picker("November 2026") },
		{ text: "the up arrow moves to the row above", run: (page) => press(page, "ArrowUp"), expect: in_picker("Juli 2026") },
		{ text: "Home moves to January", run: (page) => press(page, "Home"), expect: in_picker("Januar 2026") },
		{
			text: "Page Up moves to the same month of the year before and says the year",
			run: (page) => press(page, "PageUp"),
			expect: (now) => in_picker("Januar 2025")(now) && now.said === "2025",
		},
		{ text: "Page Down comes back, End moves to the last month that can be chosen", run: async (page) => (await press(page, "PageDown"), press(page, "End")), expect: in_picker("Dezember 2026, aktueller Monat") },
		{
			text: "Tab leaves the months for the first date field",
			run: (page) => press(page, "Tab"),
			expect: (now) => now.role === "textbox" && now.inside === "dialog" && (scenario === "period" || now.name === "Von"),
		},
		{
			text: "Escape closes the picker and the focus returns to the period",
			run: (page) => press(page, "Escape", 250),
			expect: (now) => now.name === "Dezember 2026" && now.inside === "toolbar",
		},
		{
			text: "two days typed, Enter takes the range",
			run: async (page) => {
				await press(page, "Enter", 250);
				const fields = page.locator(".stempelwerk-import__range-fields input");
				const days = scenario === "period" ? ["2026-11-03", "2026-11-20"] : ["03.11.2026", "20.11.2026"];
				for (const [index, day] of days.entries()) await fields.nth(index).fill(day);
				await fields.nth(1).press("Enter");
				await settle(page);
				return focus(page);
			},
			expect: (now) => /period=2026-11-03(\.\.|%2E%2E|_|\/|%2F)2026-11-20/.test(now.url) && now.inside === "toolbar" && now.name === "03.11.2026 bis 20.11.2026",
		},
		{
			text: "Shift+Tab reaches the quick choice, Enter takes this quarter",
			run: async (page) => {
				await press(page, "Enter", 250);
				await page.locator(".stempelwerk-import__quick button").nth(2).focus();
				await page.keyboard.press("Enter");
				await settle(page);
				return focus(page);
			},
			expect: (now) => /2026-10-01.*2026-12-31/.test(now.url) && now.inside === "toolbar",
		},
	];
}

// The long month: what comes with the next page takes the focus, and the foot of the list covers no row.
const LONG_STEPS = [
	{
		text: "Enter on Load more brings the rest, with the focus on the first new entry, and says how many are shown",
		run: async (page) => {
			await page.locator(".stempelwerk-import__list-more button").focus();
			await page.keyboard.press("Enter");
			await settle(page);
			return { ...(await focus(page)), rows: await page.locator(ROWS).count() };
		},
		expect: (now) => now.own_row && now.key === "TS-2026-09900" && now.rows === 148 && now.said === "48 weitere Einträge geladen. 148 von 148 angezeigt.",
	},
	{ text: "the down arrow moves on below it", run: (page) => press(page, "ArrowDown"), expect: on_row("TS-2026-09899") },
	{ text: "End jumps to the last entry, above the foot", run: (page) => press(page, "End"), expect: on_row("TS-2026-09853") },
	{ text: "Home jumps back to the first", run: (page) => press(page, "Home"), expect: on_row(FIRST) },
];

// The company and the connections by their keys. The customer of the address has no entries at the second company.
const COMPANY_BUTTON = '.stempelwerk-import [data-action="company"]';
const DETAILS_BUTTON = '.stempelwerk-import [data-action="details"]';
const COMPANY_STEPS = [
	{
		text: "Enter on the company opens its list, on the chosen one",
		run: async (page) => {
			await page.locator(COMPANY_BUTTON).focus();
			return press(page, "Enter", 250);
		},
		expect: (now) => now.role === "option" && now.inside === "dialog" && now.name === COMPANIES[0],
	},
	{ text: "the down arrow moves to the next company", run: (page) => press(page, "ArrowDown"), expect: (now) => now.role === "option" && now.name === COMPANIES[1] },
	{ text: "Escape closes the list and the focus returns to the company", run: (page) => press(page, "Escape", 250), expect: (now) => now.role === "button" && now.inside === "toolbar" },
	{
		text: "Enter takes another company: period and state stay, a customer it does not have is let go, and that is said",
		run: async (page) => {
			await press(page, "Enter", 250);
			await press(page, "ArrowDown");
			await page.keyboard.press("Enter");
			await settle(page);
			return focus(page);
		},
		expect: (now) => new URLSearchParams(now.url.split("?")[1]).get("company") === COMPANIES[1] && !/customer=/.test(now.url) && now.said.includes(COMPANIES[1]) && now.role === "button",
	},
	{
		text: "Home and Enter come back to all companies",
		run: async (page) => {
			await press(page, "Enter", 250);
			await press(page, "Home");
			await page.keyboard.press("Enter");
			await settle(page);
			return focus(page);
		},
		expect: (now) => !/company=/.test(now.url) && now.inside === "toolbar",
	},
	{
		text: "Enter on Details shows a row for every connection",
		run: async (page) => {
			await page.locator(DETAILS_BUTTON).focus();
			await press(page, "Enter", 250);
			return { ...(await focus(page)), rows: await page.locator(".stempelwerk-import [data-company]").count() };
		},
		expect: (now) => now.role === "dialog" && now.rows === 3,
	},
	{ text: "Tab reaches Retry of the connection that failed", run: (page) => press(page, "Tab"), expect: (now) => now.role === "button" && now.name.includes(COMPANIES[1]) },
	{
		text: "Enter fetches that connection alone, the focus stays inside and no row moved while it ran",
		run: async (page) => {
			await page.keyboard.press("Enter");
			await page.waitForTimeout(200);
			const during = await page.locator(".stempelwerk-import [data-company]").evaluateAll((rows) => rows.map((row) => row.dataset.company));
			const asked = await page.evaluate(() => window.__harness.calls.filter(([name]) => name === "fetch_now").map(([, args]) => args.company));
			return { ...(await focus(page)), during, asked };
		},
		expect: (now) => now.asked.join() === COMPANIES[1] && now.during[0] === COMPANIES[1] && now.inside === "dialog",
	},
	{
		text: "Escape closes the rows once the result is there, and the focus returns to Details",
		run: async (page) => {
			await page.waitForTimeout(700);
			await settle(page);
			return press(page, "Escape", 250);
		},
		expect: (now) => now.role === "button" && now.inside === "toolbar",
		// Below 768 pixels the line of the fetch stands outside the toolbar.
		mobile: (now) => now.role === "button" && now.inside === "",
	},
];

// The walks of the run by their scenario, and what the log calls them.
const WALKS = {
	ready: { name: "the whole page", steps: walk_steps },
	period: { name: "the period picker with the date fields of the browser", steps: () => period_steps("period") },
	period_desk: { name: "the period picker with the date fields of the desk", steps: () => period_steps("period_desk") },
	long: { name: "a list of two pages", steps: () => LONG_STEPS },
	companies_chosen: { name: "the company and its connections", steps: (width) => COMPANY_STEPS.map((step) => (step.mobile && width < 768 ? { ...step, expect: step.mobile } : step)) },
};

async function walk(browser, server, scenario, width, theme, check) {
	const { context, page, errors } = await open(browser, server, { scenario, width, theme, check });
	const results = [];
	for (const step of WALKS[scenario].steps(width)) {
		let now;
		let problem = "";
		try {
			now = await step.run(page);
		} catch (error) {
			problem = error.message.split("\n")[0];
			now = await focus(page);
		}
		// A step that leaves the page or only reads what was said owes no focus ring on this page.
		const shown = step.leaves || step.unfocused || (now.visible && !now.covered);
		const landed = !problem && step.expect(now);
		const why = problem || (!landed ? "not where expected" : !now.visible ? "no focus ring that stands out from its ground" : now.covered ? "the focus is covered" : "");
		results.push({ text: step.text, passed: landed && shown, now, why });
	}
	await context.close();
	return { results, errors };
}

function keyboard_log(walks) {
	const lines = ["# Keyboard walk", "", "Import overview, German; keys only, the same steps at every width and in both themes.", ""];
	for (const { scenario, width, theme, results, errors } of walks) {
		lines.push(`## ${WALKS[scenario].name}, ${width} px, ${theme}`, "", "| # | Step | Result | Focus (role · name · entry · region) | Announced |", "|---|---|---|---|---|");
		results.forEach((result, index) => {
			const now = result.now || {};
			const clean = (text) => String(text || "").replace(/\|/g, "/");
			lines.push(`| ${index + 1} | ${result.text} | ${result.passed ? "pass" : `FAIL: ${result.why}`} | ${now.role} · ${clean(now.name)} · ${now.key || "–"} · ${now.inside || "–"} | ${clean(now.said) || "–"} |`);
		});
		lines.push("", errors.length ? `Console errors: ${errors.join(" / ")}` : "No console errors.", "");
	}
	return lines.join("\n");
}

const failures = [];
const of_dashboard = ONLY.length ? ONLY.filter((name) => DASHBOARD_NAMES.includes(name)) : DASHBOARD_NAMES;
const scenarios = ONLY.length ? ONLY.filter((name) => !DASHBOARD_NAMES.includes(name)) : Object.keys(SCENARIOS);
const shot_files = [];

async function main() {
	await mkdir(SHOTS, { recursive: true });
	if (!CHECK && !STAND_IN && !styled) throw new Error("the desk stylesheet is not cached: run `bun fetch_desk_css.mjs` first (needs docker), or look with --stand-in");
	await build_page();
	const server = serve();
	const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || "/opt/homebrew/bin/chromium", headless: true });
	for (const scenario of scenarios) {
		for (const width of EDGE_SCENARIOS.includes(scenario) ? [...WIDTHS, EDGE] : WIDTHS) {
			for (const theme of THEMES) {
				const { context, page, errors } = await open(browser, server, { scenario, width, theme, check: CHECK });
				const label = `${scenario}-${width}-${theme}`;
				try {
					if (width === EDGE) await fit_element(page, EDGE);
					if (SCENARIOS[scenario].action) await act(page, SCENARIOS[scenario].action, width);
				} catch (error) {
					failures.push(`${label}: the action ${SCENARIOS[scenario].action} failed: ${error.message.split("\n")[0]}`);
				}
				if (!CHECK) {
					const file = `${label}${styled ? "" : ".stand-in"}.png`;
					await page.screenshot({ path: path.join(SHOTS, file), fullPage: true });
					shot_files.push(file);
				}
				for (const value of await look_checks(page)) failures.push(`${label}: look: ${value}`);
				for (const value of await page.evaluate(frame_checks, width)) failures.push(`${label}: frame: ${value}`);
				if (SCENARIOS[scenario].action === "period") for (const value of await page.evaluate(period_checks)) failures.push(`${label}: period: ${value}`);
				// What the stand-in router copied from the address into frappe.route_options, as the desk's does, the page
				// has taken out again: left there, the next list of the desk would filter by it.
				const left = await page.evaluate(() => Object.keys(window.frappe.route_options || {}).filter((key) => ["period", "customer", "state", "company"].includes(key)));
				if (left.length) failures.push(`${label}: route options: the page left ${left.join(", ")} in frappe.route_options`);
				if (width < 1200) {
					const found = await touch_checks(page);
					if (width === 390) for (const value of found.overflow) failures.push(`${label}: overflow: ${value}`);
					for (const value of found.targets) failures.push(`${label}: touch target: ${value}`);
				}
				for (const error of errors) failures.push(`${label}: console: ${error}`);
				await context.close();
			}
		}
	}
	const walked = scenarios.filter((scenario) => WALKS[scenario]);
	if (walked.length) {
		const walks = [];
		for (const scenario of walked) {
			// The walk is the same in both themes; what differs is whether the focus ring can be seen.
			for (const width of WIDTHS) {
				for (const theme of ["light", "dark"]) {
					const { results, errors } = await walk(browser, server, scenario, width, theme, CHECK);
					walks.push({ scenario, width, theme, results, errors });
					for (const result of results.filter((value) => !value.passed)) failures.push(`keyboard in ${scenario} at ${width} ${theme}: ${result.text}: ${result.why} (${result.now.role} · ${result.now.name} · ${result.now.key})`);
					for (const error of errors) failures.push(`keyboard in ${scenario} at ${width} ${theme}: console: ${error}`);
				}
			}
		}
		await writeFile(path.join(SHOTS, "keyboard.md"), keyboard_log(walks));
	}
	const dashboard = await shoot_dashboard({ browser, server, open, settle, widths: WIDTHS, themes: THEMES, names: of_dashboard, check: CHECK, shots: SHOTS, suffix: styled ? "" : ".stand-in" });
	failures.push(...dashboard.failures);
	shot_files.push(...dashboard.files);
	await browser.close();
	server.stop(true);
}

// The report is written however the run ends, so a run that fails early still says why.
try {
	await main();
} catch (error) {
	failures.push(`harness: stopped early: ${String(error && error.message ? error.message : error).split("\n")[0]}`);
}
const look = styled ? "desk stylesheet of Frappe v16.61.0" : "plain stand-in stylesheet, not the desk's";
const report = [`${CHECK ? "check" : "shots"}: ${scenarios.length + of_dashboard.length} scenarios × ${WIDTHS.length} widths × ${THEMES.length} themes, ${look}; ${shot_files.length} screenshots`, ...failures];
await mkdir(SHOTS, { recursive: true });
await writeFile(path.join(SHOTS, "report.txt"), `${report.join("\n")}\n`);
console.log(report.join("\n"));
process.exit(failures.length ? 1 : 0);
