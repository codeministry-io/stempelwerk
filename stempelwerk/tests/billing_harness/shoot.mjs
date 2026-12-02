// Drives the billing page in a real Chromium: index.html with the compiled bundle, the stand-in desk and the invented
// example data. Uses the system's Chromium through playwright-core (no browser is downloaded): CHROMIUM names it,
// else /opt/homebrew/bin/chromium.
//
//   bun shoot.mjs           every scenario × 390/820/1440 × light/dark, in German, as full-page PNGs in shots/,
//                           named <scenario>-<width>-<theme>.png, and the keyboard walk-through in shots/keyboard.md
//   bun shoot.mjs --check   for CI: no screenshots and no desk stylesheet needed; every scenario at the three widths,
//                           the keyboard walk-through; fails on a console error, an uncaught exception, horizontal
//                           overflow at 390, a touch target under 44 px at 390, or a failed keyboard step.
//                           A CI job needs bun and a Chromium on the runner (CHROMIUM=/path/to/chromium).
//
// Exits 1 when any check fails, after writing everything it found.
import { existsSync } from "node:fs";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { build_page } from "./build.mjs";
import { SCENARIOS } from "./fixtures.js";
import { DESK_CSS, serve } from "./serve.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SHOTS = path.join(HERE, "shots");
const CHECK = process.argv.includes("--check");
const ONLY = (process.argv.find((arg) => arg.startsWith("--only=")) || "").slice(7).split(",").filter(Boolean);
const WIDTHS = [390, 820, 1440];
const THEMES = CHECK ? ["light"] : ["light", "dark"];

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
	await page.waitForTimeout(320);
}

// What a person meets at 390: anything wider than the window, and touch targets under 44 px.
async function mobile_checks(page) {
	return page.evaluate(() => {
		const width = document.documentElement.clientWidth;
		const visible = (element) => {
			const style = getComputedStyle(element);
			const box = element.getBoundingClientRect();
			return style.visibility !== "hidden" && style.display !== "none" && box.width > 1 && box.height > 1 && style.clip !== "rect(0px, 0px, 0px, 0px)";
		};
		const describe = (element) => `${element.tagName.toLowerCase()}${element.className && typeof element.className === "string" ? `.${element.className.trim().split(/\s+/).join(".")}` : ""} "${(element.getAttribute("aria-label") || element.textContent || "").trim().slice(0, 40)}"`;
		const wide = [...document.querySelectorAll(".stempelwerk-billing *")]
			.filter(visible)
			.filter((element) => element.getBoundingClientRect().right > width + 0.5 && !element.closest('[aria-hidden="true"]'))
			.filter((element, index, all) => !all.some((other) => other !== element && other.contains(element)))
			.map((element) => `${describe(element)} ends at ${Math.round(element.getBoundingClientRect().right)}`);
		const overflow = document.documentElement.scrollWidth > width ? [`the page scrolls sideways: ${document.documentElement.scrollWidth} > ${width}`] : [];
		const targets = [...document.querySelectorAll('.stempelwerk-billing button, .stempelwerk-billing a[href], .stempelwerk-billing input, .stempelwerk-billing select, .stempelwerk-billing [role="option"], .stempelwerk-billing [role="tab"]')]
			.filter(visible)
			.map((element) => {
				const hit = element.closest("label") || element;
				const box = hit.getBoundingClientRect();
				return { element, height: Math.max(box.height, element.getBoundingClientRect().height) };
			})
			.filter(({ height }) => height < 44)
			.map(({ element, height }) => `${describe(element)} is ${Math.round(height)} px high`);
		return { overflow: [...overflow, ...wide], targets };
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
	const delay = check ? 20 : 120;
	await page.goto(`http://${process.env.HARNESS_HOST || "localhost"}:${server.port}/?scenario=${scenario}&theme=${theme}&lang=de&delay=${delay}`);
	await settle(page);
	return { context, page, errors };
}

// The scenarios that are a state after an action: the page gets there by its own buttons.
async function act(page, action) {
	if (action === "draft") {
		await page.getByRole("button", { name: /Entwurf erstellen/ }).first().click();
	} else if (action === "batch") {
		await page.getByRole("button", { name: /Entwürfe für/ }).first().click();
		await settle(page);
		await page.getByRole("dialog").getByRole("button", { name: /Entwürfe erstellen|Stapellauf starten|starten/i }).first().click();
	}
	await settle(page, 400);
}

// --- the keyboard walk-through -----------------------------------------------------------------------------------

const FOCUS = () => {
	const element = document.activeElement;
	if (!element || element === document.body) return { role: "body", name: "", visible: false, covered: false, inside: "" };
	const tag = element.tagName.toLowerCase();
	const type = (element.getAttribute("type") || "").toLowerCase();
	const implicit = { button: "button", a: "link", select: "combobox", textarea: "textbox", h1: "heading", h2: "heading", h3: "heading", h4: "heading" };
	const role = element.getAttribute("role") || (tag === "input" ? ({ checkbox: "checkbox", radio: "radio", search: "searchbox" }[type] || "textbox") : implicit[tag] || tag);
	const labelled = element.getAttribute("aria-labelledby");
	const label = element.labels && element.labels[0] ? element.labels[0].textContent : "";
	const name = (element.getAttribute("aria-label") || (labelled ? labelled.split(" ").map((id) => document.getElementById(id)?.textContent || "").join(" ") : "") || label || element.value || element.textContent || "").replace(/\s+/g, " ").trim();
	const style = getComputedStyle(element);
	const ring = (style.outlineStyle !== "none" && parseFloat(style.outlineWidth) >= 2) || style.boxShadow !== "none";
	// A ring is owed where the browser counts the focus as visible-worthy (:focus-visible, WCAG 2.4.7): always after
	// a key, also for a heading the page focuses by script after a key. After a click the browser shows none on a
	// heading focused by script, rightly, and so need not the page. The walk-through uses keys only.
	const owed = element.matches(":focus-visible");
	const visible = owed ? ring : true;
	const box = element.getBoundingClientRect();
	const at = document.elementFromPoint(Math.min(box.left + box.width / 2, innerWidth - 1), Math.min(box.top + Math.min(box.height / 2, 10), innerHeight - 1));
	const covered = Boolean(at && !element.contains(at) && !at.contains(element) && !(element.labels && [...element.labels].some((value) => value.contains(at))));
	const region = element.closest('[role="dialog"], nav, aside, [role="region"], .stempelwerk-billing__toolbar, .stempelwerk-billing__detail');
	const inside = region ? region.getAttribute("role") || region.tagName.toLowerCase() : "";
	const extra = { checked: element.getAttribute("aria-checked") || element.getAttribute("aria-selected") || element.getAttribute("aria-pressed") || "", value: element.getAttribute("aria-valuenow") || "" };
	return { role, name: name.slice(0, 90), visible, owed, covered, inside, ...extra };
};

async function focus(page) {
	return page.evaluate(FOCUS);
}

// Presses `key` until the focus matches, at most `times` presses: moving through a list with the keyboard only.
async function press_until(page, key, test, times = 20) {
	for (let count = 0; count < times; count++) {
		const now = await focus(page);
		if (test(now)) return now;
		await page.keyboard.press(key);
		await page.waitForTimeout(60);
	}
	return focus(page);
}

const named = (pattern, role) => (now) => pattern.test(now.name) && (!role || now.role === role);

function walk_steps() {
	return [
		{
			text: "F6 moves to the customer list",
			run: (page) => press_until(page, "F6", (now) => now.role === "option", 6),
			expect: (now) => now.role === "option",
		},
		{
			// The list puts the pinned entry and the blocked customers first (customer_list.js), and the roving focus
			// starts on the open customer, which is ready and below them: Home, then down to the blocked one.
			text: "Home and the arrows reach the blocked customer Rheinwerk Bau GmbH",
			run: async (page) => {
				await page.keyboard.press("Home");
				return press_until(page, "ArrowDown", named(/Rheinwerk/), 12);
			},
			expect: named(/Rheinwerk/, "option"),
		},
		{
			text: "Enter opens the customer and moves the focus to its entries",
			run: async (page) => {
				await page.keyboard.press("Enter");
				await settle(page);
				return focus(page);
			},
			expect: (now) => now.role === "row" || now.role === "heading",
		},
		{
			text: "the arrows move through the entries to „Baubesprechung vor Ort“",
			run: async (page) => {
				const now = await focus(page);
				if (now.role !== "row") await press_until(page, "F6", (value) => value.role === "row", 4);
				return press_until(page, "ArrowDown", named(/Baubesprechung/), 12);
			},
			expect: named(/Baubesprechung/, "row"),
		},
		{
			text: "X opens the exclusion with the focus inside it",
			run: async (page) => {
				await page.keyboard.press("x");
				await page.waitForTimeout(300);
				return focus(page);
			},
			expect: (now) => /radio|textbox|combobox|button|radiogroup/.test(now.role) && now.inside !== "nav",
		},
		{
			text: "a reason is chosen and the exclusion confirmed with the keyboard; the focus moves to the next entry",
			run: async (page) => {
				const now = await focus(page);
				if (now.role === "radio") await page.keyboard.press("Space");
				if (now.role === "combobox") await page.keyboard.press("ArrowDown");
				await press_until(page, "Tab", (value) => value.role === "button" && /Ausschließen|Exclude/.test(value.name), 10);
				await page.keyboard.press("Enter");
				await settle(page);
				return focus(page);
			},
			expect: (now) => now.role === "row" && !/Baubesprechung/.test(now.name),
		},
		{
			text: "the excluded entry is reached in its group and U takes it back",
			run: async (page) => {
				let now = await press_until(page, "ArrowDown", named(/Baubesprechung/), 14);
				if (!/Baubesprechung/.test(now.name)) {
					await press_until(page, "Tab", named(/Ausgeschlossen|Excluded/, "button"), 14);
					await page.keyboard.press("Enter");
					await page.waitForTimeout(200);
					await press_until(page, "Tab", named(/Baubesprechung/), 10);
					now = await press_until(page, "ArrowDown", named(/Baubesprechung/), 14);
				}
				await page.keyboard.press("u");
				await settle(page);
				return focus(page);
			},
			expect: (now) => now.role === "row",
		},
		{
			text: "M on the unmapped entry opens the link field for the missing project",
			run: async (page) => {
				await press_until(page, "ArrowUp", (value) => value.role === "row" && /Projekt fehlt|Tragwerk/.test(value.name), 14);
				await press_until(page, "ArrowDown", (value) => value.role === "row" && /Projekt fehlt|Tragwerk/.test(value.name), 14);
				await page.keyboard.press("m");
				await page.waitForTimeout(300);
				return focus(page);
			},
			expect: (now) => now.role === "textbox",
		},
		{
			text: "the project is typed, Enter saves the mapping and the focus returns to the entry",
			run: async (page) => {
				await page.keyboard.type("Neubau Halle 3");
				await page.keyboard.press("Enter");
				await settle(page);
				return focus(page);
			},
			expect: (now) => now.role === "row",
		},
		{
			text: "the rounding is switched to 6 minutes with the keyboard",
			// The way a person goes (design.md, "Tastatur"): F6 to the region that holds the options, Tab to the
			// rounding, the arrows to "6 Min.". The rounding is a radiogroup with a roving tabindex (the ARIA radio
			// pattern): only the checked radio is a tab stop and an arrow both moves and checks. Tabbing for the
			// "6 Min." radio itself, as this step did before, can never arrive.
			run: async (page) => {
				await press_until(page, "F6", (value) => value.inside === "aside", 6);
				await press_until(page, "Tab", (value) => value.role === "radio", 6);
				await press_until(page, "ArrowRight", (value) => value.role === "radio" && /^6\b|6 Min/.test(value.name), 3);
				await settle(page);
				return focus(page);
			},
			expect: (now) => /^6\b|6 Min/.test(now.name) && now.checked === "true",
		},
		{
			text: "the grouping is switched with the arrows in its select",
			run: async (page) => {
				await press_until(page, "Tab", (value) => value.role === "combobox", 12);
				await page.keyboard.press("ArrowDown");
				await settle(page);
				return focus(page);
			},
			expect: (now) => now.role === "combobox",
		},
		{
			text: "the splitter moves with the arrows",
			run: async (page) => {
				const before = await press_until(page, "Tab", (value) => value.role === "separator", 30);
				await page.keyboard.press("ArrowRight");
				await page.waitForTimeout(100);
				const after = await focus(page);
				return { ...after, moved: before.value !== after.value };
			},
			expect: (now) => now.role === "separator" && now.moved,
		},
		{
			text: "F6 reaches the preview",
			run: (page) => press_until(page, "F6", (value) => value.inside === "aside", 6),
			expect: (now) => now.inside === "aside",
		},
		{
			text: "Ctrl+Enter creates the draft and the focus lands on the success heading",
			run: async (page) => {
				await page.keyboard.press("Control+Enter");
				await settle(page, 400);
				return focus(page);
			},
			expect: (now) => /erstellt|created/i.test(now.name),
		},
		{
			text: "the billing run dialog opens from its button with Enter, the focus inside it",
			run: async (page) => {
				await page.keyboard.press("Shift+Tab");
				await press_until(page, "Shift+Tab", named(/Entwürfe für/, "button"), 60);
				await page.keyboard.press("Enter");
				await settle(page);
				return focus(page);
			},
			expect: (now) => now.inside === "dialog",
		},
		{
			text: "the run is confirmed with the keyboard",
			run: async (page) => {
				await press_until(page, "Tab", (value) => value.role === "button" && value.inside === "dialog" && /Entwürfe erstellen|starten/i.test(value.name), 12);
				await page.keyboard.press("Enter");
				await settle(page, 400);
				return focus(page);
			},
			expect: (now) => now.inside === "dialog",
		},
		{
			text: "Escape closes the dialog and the focus returns to its trigger",
			run: async (page) => {
				await page.keyboard.press("Escape");
				await page.waitForTimeout(400);
				return focus(page);
			},
			expect: named(/Entwürfe für|Stapel|Abrechnungsl/, "button"),
		},
	];
}

async function walk(browser, server, check) {
	const { context, page, errors } = await open(browser, server, { scenario: "ready", width: 1440, theme: "light", check });
	const results = [];
	for (const step of walk_steps()) {
		let now;
		let problem = "";
		try {
			now = await step.run(page);
		} catch (error) {
			problem = error.message.split("\n")[0];
			now = await focus(page);
		}
		const passed = !problem && step.expect(now) && now.visible && !now.covered;
		const why = problem || (!step.expect(now) ? "focus is not where expected" : !now.visible ? "no visible focus ring" : now.covered ? "focus is covered" : "");
		results.push({ text: step.text, passed, now, why });
	}
	await context.close();
	return { results, errors };
}

function keyboard_log(results, errors) {
	const lines = ["# Keyboard walk-through", "", "Billing page at 1440 px, light theme, German, scenario `ready`; keyboard only.", "", "| # | Step | Result | Focus (role · name · region) |", "|---|---|---|---|"];
	results.forEach((result, index) => {
		const now = result.now || {};
		lines.push(`| ${index + 1} | ${result.text} | ${result.passed ? "pass" : `FAIL: ${result.why}`} | ${now.role} · ${String(now.name).replace(/\|/g, "/")} · ${now.inside || "–"} |`);
	});
	lines.push("", errors.length ? `Console errors: ${errors.join(" / ")}` : "No console errors.", "");
	return lines.join("\n");
}

const failures = [];
const styled = existsSync(DESK_CSS);
const scenarios = ONLY.length ? ONLY : Object.keys(SCENARIOS);

async function main() {
	await mkdir(SHOTS, { recursive: true });
	if (!CHECK && !styled) throw new Error("the desk stylesheet is not cached: run `bun fetch_desk_css.mjs` first (needs docker)");
	await build_page();
	const server = serve();
	const browser = process.env.CHROMIUM_CDP
		? await chromium.connectOverCDP(process.env.CHROMIUM_CDP)
		: await chromium.launch({ executablePath: process.env.CHROMIUM || "/opt/homebrew/bin/chromium", headless: true });
	for (const scenario of scenarios) {
		for (const width of WIDTHS) {
			for (const theme of THEMES) {
				const { context, page, errors } = await open(browser, server, { scenario, width, theme, check: CHECK });
				const label = `${scenario}-${width}-${theme}`;
				try {
					if (SCENARIOS[scenario].action) await act(page, SCENARIOS[scenario].action);
				} catch (error) {
					failures.push(`${label}: the action ${SCENARIOS[scenario].action} failed: ${error.message.split("\n")[0]}`);
				}
				if (!CHECK) await page.screenshot({ path: path.join(SHOTS, `${label}.png`), fullPage: true });
				if (width === 390) {
					const found = await mobile_checks(page);
					for (const value of found.overflow) failures.push(`${label}: overflow: ${value}`);
					for (const value of found.targets) failures.push(`${label}: touch target: ${value}`);
				}
				for (const error of errors) failures.push(`${label}: console: ${error}`);
				await context.close();
			}
		}
	}
	if (!ONLY.length || ONLY.includes("ready")) {
		const { results, errors } = await walk(browser, server, CHECK);
		await writeFile(path.join(SHOTS, "keyboard.md"), keyboard_log(results, errors));
		for (const result of results.filter((value) => !value.passed)) failures.push(`keyboard: ${result.text}: ${result.why} (${result.now.role} · ${result.now.name})`);
		for (const error of errors) failures.push(`keyboard: console: ${error}`);
	}
	await browser.close();
	server.stop(true);
}

// The report is written however the run ends, so a run that fails early still says why.
try {
	await main();
} catch (error) {
	failures.push(`harness: stopped early: ${String(error && error.message ? error.message : error).split("\n")[0]}`);
}
const report = [`${CHECK ? "check" : "shots"}: ${scenarios.length} scenarios × ${WIDTHS.length} widths × ${THEMES.length} themes, ${styled ? "desk stylesheet of Frappe v16.61.0" : "without the desk stylesheet"}`, ...failures];
await mkdir(SHOTS, { recursive: true });
await writeFile(path.join(SHOTS, "report.txt"), `${report.join("\n")}\n`);
console.log(report.join("\n"));
process.exit(failures.length ? 1 : 0);
