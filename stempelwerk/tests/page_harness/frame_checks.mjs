// What the frame of the desk demands of the import overview, measured in the browser run (shoot.mjs): the distance of
// what the page shows to the body of the desk's page, which has no margin of its own, and from 1200 pixels a list
// that does not scroll sideways.

// The narrowest width of the arrangement with ten columns, where they have the least room, and the scenarios that
// show the list, which the browser run looks at in that width besides the three it looks at all of them in.
export const EDGE = 1200;
export const EDGE_SCENARIOS = ["companies", "companies_chosen", "ready", "no_mark", "unmapped", "customer", "mapping"];

// Runs in the page. Measured is whatever is seen there: a text, a control, an edge or a ground. What lies on top of the
// page (a sheet and what darkens the page behind it) and the live region belong to no margin, and the toolbar that
// sticks below 768 pixels reaches the edge with its ground on purpose, so its content is measured instead of it.
export function frame_checks(width) {
	const body = document.querySelector("#page-stempelwerk-import .page-body");
	const root = document.querySelector(".stempelwerk-import");
	if (!body || !root) return ["there is no page in the body of the desk's page"];
	const [side, above] = width < 768 ? [15, 7] : [20, 15];
	const frame = body.getBoundingClientRect();
	const said = (element) => `${element.className || element.tagName} "${(element.textContent || "").trim().replace(/\s+/g, " ").slice(0, 30)}"`;
	const clear = (colour) => colour === "transparent" || /, 0\)$/.test(colour);
	const on_top = (element) => {
		for (let around = element; around && around !== root; around = around.parentElement) {
			if (getComputedStyle(around).position === "fixed") return true;
		}
		return false;
	};
	const seen = [...root.querySelectorAll("*")].filter((element) => {
		const style = getComputedStyle(element);
		const box = element.getBoundingClientRect();
		if (box.width <= 1 || box.height <= 1 || style.visibility === "hidden" || on_top(element)) return false;
		if (element.matches(".stempelwerk-import__toolbar--sticky, .stempelwerk-import__announcer")) return false;
		const text = [...element.childNodes].some((node) => node.nodeType === Node.TEXT_NODE && node.textContent.trim());
		const edge = ["Top", "Right", "Bottom", "Left"].some((name) => parseFloat(style[`border${name}Width`]) > 0);
		return text || edge || !clear(style.backgroundColor) || element.matches("button, input, select, a");
	});
	if (!seen.length) return ["the page shows nothing"];
	const found = [];
	const nearest = (distance) => seen.map((element) => [distance(element.getBoundingClientRect()), element]).sort((one, other) => one[0] - other[0])[0];
	for (const [name, least, distance] of [
		["left", side, (box) => box.left - frame.left],
		["right", side, (box) => frame.right - box.right],
		["top", above, (box) => box.top - frame.top],
	]) {
		const [value, element] = nearest(distance);
		if (value < least - 0.5) found.push(`${Math.round(value * 10) / 10} px to the ${name} edge instead of ${least}: ${said(element)}`);
	}
	const list = root.querySelector(".stempelwerk-import__list");
	if (width >= 1200 && list && list.scrollWidth > list.clientWidth) {
		found.push(`the list scrolls sideways: ${list.scrollWidth} px in ${list.clientWidth}`);
	}
	// The status of the fetch beside its action: whole in two lines from 768 pixels, one line in its pill from 1200.
	const status = root.querySelector(".stempelwerk-import__fetch-status");
	if (status && width >= 768 && width < 1200 && status.scrollHeight > status.clientHeight + 1) found.push(`the fetch status is cut: ${said(status)}`);
	if (status && width >= 1200) {
		const words = document.createTreeWalker(status, NodeFilter.SHOW_TEXT);
		let lines = 0;
		while (words.nextNode()) {
			const range = document.createRange();
			range.selectNodeContents(words.currentNode);
			// A text cut by an ellipsis has two boxes on its one line, so the heights they stand at are counted.
			const tops = new Set([...range.getClientRects()].map((box) => Math.round(box.top)));
			if (words.currentNode.textContent.trim()) lines = Math.max(lines, tops.size);
		}
		if (lines > 1) found.push(`the fetch status breaks in its pill: ${said(status)}`);
	}
	// The heads of the columns are one word each and never cut.
	for (const head of root.querySelectorAll('[role="columnheader"]')) {
		if (width >= 1200 && head.scrollWidth > head.clientWidth) found.push(`the head ${said(head)} needs ${head.scrollWidth} px and has ${head.clientWidth}`);
	}
	// No button is narrower than its text, and the two parts of the chip of a chosen customer stand edge to edge.
	for (const button of root.querySelectorAll("button.btn")) {
		if (button.scrollWidth > button.clientWidth + 1 && !button.matches(".stempelwerk-import__filter-trigger")) found.push(`the button is narrower than its text: ${said(button)}`);
	}
	const remover = root.querySelector(".stempelwerk-import__filter-clear");
	if (remover) {
		const [name, remove] = [getComputedStyle(remover.previousElementSibling), getComputedStyle(remover)];
		if ([name.borderTopRightRadius, name.borderBottomRightRadius, remove.borderTopLeftRadius, remove.borderBottomLeftRadius].some((radius) => radius !== "0px")) found.push("the two parts of the customer chip do not join");
	}
	if (document.documentElement.scrollWidth > document.documentElement.clientWidth) {
		found.push(`the page scrolls sideways: ${document.documentElement.scrollWidth} > ${document.documentElement.clientWidth}`);
	}
	return found;
}
