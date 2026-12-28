// The browser run of the dashboard, called by shoot.mjs with its browser and its server: every scenario of
// dashboard_fixtures.js at the widths and in the themes of the run, the dashboard in a window of 1280 × 800, the
// address behind each tile, the first fetch and the walk with the Tab key. Answers the failures and the names of the
// screenshots; shoot.mjs reports them with its own.
import path from "node:path";
import { DASHBOARD_SCENARIOS } from "./dashboard_fixtures.js";

const ROOT = ".stempelwerk-dashboard";
// The desk with its sidebar open leaves the page this much of a window of 1280 pixels.
const WINDOW = { width: 1280, height: 800, page: 1048 };
const YEAR = "2025-12-03..2026-12-02";
const SOUTH = "company=Muster+S%C3%BCd+GmbH";
const TARGETS = {
	dashboard_company: [`?period=2026-12&${SOUTH}`, `?period=2026-12&${SOUTH}`, `?period=${YEAR}&state=unmapped&${SOUTH}`, `?period=${YEAR}&state=mark_pending&${SOUTH}`],
	dashboard_ready: ["?period=2026-12", "?period=2026-12", `?period=${YEAR}&state=unmapped`, `?period=${YEAR}&state=mark_pending`],
	dashboard_no_mark: ["?period=2026-12", "?period=2026-12", `?period=${YEAR}&state=unmapped`, `?period=${YEAR}&state=stale`],
};

// What can be measured of the look: nothing wider than the page, the distance from the edge of the page body,
// nothing that reaches out of its card, the touch targets below 1200 pixels, round dots, no cut text, and a contrast of 4.5:1 of every text on its ground.
function measure({ width }) {
	const root = document.querySelector(".stempelwerk-dashboard");
	if (!root) return ["the dashboard is not on the page"];
	const found = [];
	const said = (element) => `"${(element.textContent || "").trim().replace(/\s+/g, " ").slice(0, 40)}"`;
	const shown = [...root.querySelectorAll("*")].filter((element) => {
		const box = element.getBoundingClientRect();
		return box.width > 1 && box.height > 1 && getComputedStyle(element).visibility !== "hidden";
	});
	const page = document.documentElement;
	if (page.scrollWidth > page.clientWidth) found.push(`the page scrolls sideways: ${page.scrollWidth} > ${page.clientWidth}`);
	const body = document.querySelector(".page-body").getBoundingClientRect();
	const [side, top] = width < 768 ? [15, 7] : [20, 15];
	for (const card of shown.filter((element) => element.matches(".stempelwerk-dashboard__card"))) {
		const box = card.getBoundingClientRect();
		const gaps = [box.left - body.left, body.right - box.right];
		if (Math.min(...gaps) < side - 0.5) found.push(`${said(card)} stands ${Math.min(...gaps)} pixels from the edge`);
		if (box.top - body.top < top - 0.5) found.push(`${said(card)} stands ${box.top - body.top} pixels from the top`);
	}
	for (const element of width < 1200 ? shown.filter((each) => each.matches("a[href], button")) : []) {
		const { height } = element.getBoundingClientRect();
		if (height < 43.5) found.push(`touch target ${said(element)} is ${Math.round(height)} pixels high`);
	}
	for (const element of shown) {
		const card = element.parentElement.closest(".stempelwerk-dashboard__card");
		const [box, frame] = [element.getBoundingClientRect(), card && card.getBoundingClientRect()];
		if (frame && (box.right > frame.right + 0.5 || box.bottom > frame.bottom + 0.5)) found.push(`${said(element)} reaches out of its card`);
	}
	for (const element of root.querySelectorAll(".indicator")) {
		const dot = getComputedStyle(element, "::before");
		const [wide, high] = [parseFloat(dot.width), parseFloat(dot.height)];
		if (!(wide > 0) || Math.abs(wide - high) > 0.5) found.push(`the dot of ${said(element.parentElement)} is ${wide} × ${high} pixels`);
	}
	const brush = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
	const colour = (text) => {
		brush.clearRect(0, 0, 1, 1);
		brush.fillStyle = text;
		brush.fillRect(0, 0, 1, 1);
		return [...brush.getImageData(0, 0, 1, 1).data];
	};
	const light = (parts) => parts.slice(0, 3).map((value) => value / 255).map((value) => (value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4)).reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
	for (const element of shown) {
		if (![...element.childNodes].some((node) => node.nodeType === 3 && node.data.trim())) continue;
		if (element.scrollWidth > element.clientWidth + 1 && getComputedStyle(element).display !== "inline") found.push(`${said(element)} is cut`);
		if (element.closest('button[disabled], [aria-disabled="true"]')) continue;
		let ground = [255, 255, 255];
		for (let around = element; around; around = around.parentElement) {
			const parts = colour(getComputedStyle(around).backgroundColor);
			if (parts[3] > 127) {
				ground = parts;
				break;
			}
		}
		const [brighter, darker] = [light(colour(getComputedStyle(element).color)), light(ground)].sort((one, other) => other - one);
		const contrast = (brighter + 0.05) / (darker + 0.05);
		if (contrast < 4.5) found.push(`${said(element)} has a contrast of ${contrast.toFixed(2)}`);
	}
	return [...new Set(found)];
}

// What a scenario must show: four tiles or the first steps and no tile, and at most one notice.
function content(name) {
	const tiles = [...document.querySelectorAll(".stempelwerk-dashboard__tile")];
	const steps = document.querySelectorAll(".stempelwerk-dashboard__step").length;
	const notices = document.querySelectorAll("[data-notice]").length;
	const wanted = name.startsWith("dashboard_first") ? [0, 3] : [4, 0];
	const found = [];
	if (tiles.length !== wanted[0] || steps !== wanted[1]) found.push(`${tiles.length} tiles and ${steps} steps instead of ${wanted.join(" and ")}`);
	const rows = document.querySelectorAll(".stempelwerk-dashboard [data-company]").length;
	const phone = document.querySelector(".stempelwerk-dashboard--mobile");
	const shown = { dashboard_companies: 3, dashboard_filter: 3, dashboard_six: phone ? 2 : 5 }[name] || 0;
	if (rows !== shown) found.push(`${rows} rows of connections instead of ${shown}`);
	if (Object.keys(window.frappe.route_options || {}).includes("company")) found.push("the page left the company in frappe.route_options");
	if (notices !== (name === "dashboard_partial" ? 1 : 0)) found.push(`${notices} notices`);
	if (window.__harness.dialogs.length) found.push("the desk opened a dialog beside the notice");
	for (const tile of tiles.filter((each) => each.dataset.status !== "ready")) {
		if (/\d/.test(tile.textContent)) found.push(`the tile ${tile.dataset.tile} shows a number it does not have`);
	}
	return found;
}

const address = (page) => page.evaluate(() => window.location.pathname + window.location.search);

// Where the focus stands, and whether its ring can be seen.
function focused() {
	const element = document.activeElement;
	const style = getComputedStyle(element);
	const ring = style.outlineStyle !== "none" && parseFloat(style.outlineWidth) >= 2;
	const name = element.dataset.tile || element.dataset.action || element.getAttribute("href") || element.id || element.tagName.toLowerCase();
	return { name, ring, inside: Boolean(element.closest(".stempelwerk-dashboard")) };
}

export async function shoot_dashboard({ browser, server, open, settle, widths, themes, names, check, shots, suffix }) {
	const failures = [];
	const files = [];
	// One page of a scenario, its failures named after it, closed whatever happens on it.
	async function visit(label, options, look) {
		const { context, page, errors } = await open(browser, server, { check, ...options });
		try {
			await look(page, (text) => failures.push(`${label}: ${text}`));
		} catch (error) {
			failures.push(`${label}: stopped: ${String(error.message || error).split("\n")[0]}`);
		}
		for (const error of errors) failures.push(`${label}: console: ${error}`);
		await context.close();
	}
	async function keep(page, label, fullPage) {
		if (check) return;
		files.push(`${label}${suffix}.png`);
		await page.screenshot({ path: path.join(shots, files.at(-1)), fullPage });
	}

	for (const scenario of names) {
		for (const width of widths) {
			for (const theme of themes) {
				const label = `${scenario}-${width}-${theme}`;
				await visit(label, { scenario, width, theme }, async (page, fail) => {
					if (DASHBOARD_SCENARIOS[scenario].action === "company") {
						await page.locator(`${ROOT} [data-action="company"]`).click();
						await settle(page);
					}
					await keep(page, label, true);
					for (const text of await page.evaluate(measure, { width })) fail(text);
					for (const text of await page.evaluate(content, scenario)) fail(text);
				});
			}
		}
	}

	// The filled dashboard needs no scrolling on a small notebook, in either theme.
	for (const [scenario, theme] of ["dashboard_ready", "dashboard_six"].filter((name) => names.includes(name)).flatMap((name) => [[name, "light"], [name, "dark"]])) {
		const label = `${scenario}_window-1280x800-${theme}`;
		await visit(label, { scenario, width: WINDOW.width, theme }, async (page, fail) => {
			await page.setViewportSize({ width: WINDOW.width, height: WINDOW.height });
			await page.addStyleTag({ content: `.main-section { width: ${WINDOW.page}px; margin-left: ${WINDOW.width - WINDOW.page}px; }` });
			await settle(page);
			await keep(page, label, false);
			const seen = await page.evaluate(() => {
				const bottom = Math.max(...[...document.querySelectorAll(".stempelwerk-dashboard__card")].map((card) => card.getBoundingClientRect().bottom));
				const scrollers = [document.documentElement, ...document.querySelectorAll(".main-section, .page-container, .page-body")];
				return {
					page: document.querySelector(".page-body").getBoundingClientRect(),
					layout: document.querySelector(".stempelwerk-dashboard").dataset.layout,
					tiles: document.querySelectorAll('.stempelwerk-dashboard__tile[data-status="ready"]').length,
					bottom,
					scrolling: scrollers.filter((element) => element.scrollHeight > element.clientHeight + 1).map((element) => `${element.className || element.tagName} ${element.scrollHeight} > ${element.clientHeight}`),
				};
			});
			if (seen.page.width > WINDOW.page || seen.page.width < WINDOW.page - 30) fail(`the page is ${seen.page.width} pixels wide, not about ${WINDOW.page}`);
			if (seen.layout !== "tablet" || seen.tiles !== 4) fail(`the filled page is not there: ${seen.layout}, ${seen.tiles} tiles`);
			if (seen.scrolling.length) fail(`scrolls: ${seen.scrolling.join(", ")}`);
			if (seen.page.bottom > WINDOW.height || seen.bottom > WINDOW.height) fail(`ends at ${Math.max(seen.page.bottom, seen.bottom)} of ${WINDOW.height} pixels`);
		});
	}

	// Each tile is followed by a click, and the address it leads to is compared.
	for (const [scenario, targets] of Object.entries(TARGETS).filter(([name]) => names.includes(name))) {
		await visit(`${scenario} links`, { scenario, width: 1440, theme: "light" }, async (page, fail) => {
			for (const [index, target] of targets.entries()) {
				await page.locator(`${ROOT} a.stempelwerk-dashboard__tile`).nth(index).click();
				const now = await address(page);
				if (now !== `/desk/stempelwerk-import${target}`) fail(`tile ${index + 1} leads to ${now}`);
				await page.goBack();
				await settle(page);
			}
		});
	}

	// The company by its keys: chosen, it stands in the address and its connection alone in the card; the rows unfold.
	for (const width of names.includes("dashboard_six") ? widths : []) {
		await visit(`dashboard company at ${width}`, { scenario: "dashboard_six", width, theme: "light" }, async (page, fail) => {
			const more = page.locator(`${ROOT} [aria-expanded]:not([aria-haspopup])`);
			await more.focus();
			await page.keyboard.press("Enter");
			if ((await page.locator(`${ROOT} [data-company]`).count()) !== 6) fail("the rest of the rows does not unfold");
			await page.locator(`${ROOT} [data-action="company"]`).focus();
			for (const key of ["Enter", "ArrowDown", "Enter"]) {
				await page.keyboard.press(key);
				await page.waitForTimeout(100);
			}
			await settle(page);
			const now = await address(page);
			if (now !== "/desk/stempelwerk-dashboard?company=Muster+Nord+GmbH") fail(`the address is ${now}`);
			if (await page.locator(`${ROOT} [data-company]`).count()) fail("one connection still has rows");
			if ((await page.evaluate(focused)).name !== "company") fail("the focus did not return to the company");
		});
	}

	// The first fetch: the tiles take the place of the steps, and the focus does not fall off the page.
	if (names.includes("dashboard_first_fetch")) {
		await visit("dashboard_first_fetch to the figures", { scenario: "dashboard_first_fetch", width: 820, theme: "light" }, async (page, fail) => {
			await page.locator(`${ROOT} [data-action="fetch"]`).focus();
			await page.keyboard.press("Enter");
			await page.locator('.stempelwerk-dashboard__tile[data-status="ready"]').nth(3).waitFor({ timeout: 5000 });
			await settle(page);
			if (!(await page.evaluate(focused)).inside) fail("the focus left the page");
			const said = await page.locator(`${ROOT} [role="status"]`).textContent();
			if (!/Der Abruf ist beendet/.test(said)) fail(`announced: ${said}`);
		});
	}

	// The Tab key goes through the page in the order it is read, with a ring that can be seen.
	for (const width of names.includes("dashboard_ready") ? widths : []) {
		await visit(`dashboard keyboard at ${width}`, { scenario: "dashboard_ready", width, theme: "light" }, async (page, fail) => {
			await page.locator("#harness-primary").focus();
			const walked = [];
			for (let step = 0; step < 6; step += 1) {
				await page.keyboard.press("Tab");
				const now = await page.evaluate(focused);
				walked.push(now.name);
				if (!now.ring) fail(`no focus ring on ${now.name}`);
			}
			const wanted = ["/desk/kimai-fetch-log", "fetch", "hours", "entries", "unmapped", "mark_pending"];
			if (walked.join() !== wanted.join()) fail(`the Tab key goes ${walked.join(", ")}`);
		});
	}
	return { failures, files };
}

export const DASHBOARD_NAMES = Object.keys(DASHBOARD_SCENARIOS);
