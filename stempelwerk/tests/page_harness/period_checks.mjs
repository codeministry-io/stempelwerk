// What the open period picker owes the eye, measured in the browser run (shoot.mjs): every cell of a month is of one
// height and one width, every name stands on one line and whole, four months stand in a row (three on a screen
// narrower than 360 pixels), and nothing of the picker lies outside the window. Runs in the page.
export function period_checks() {
	const panel = document.getElementById("stempelwerk-import-period-panel");
	if (!panel || !panel.getBoundingClientRect().height) return ["the picker is not open"];
	const found = [];
	const said = (element) => `"${(element.getAttribute("aria-label") || element.textContent || "").trim().replace(/\s+/g, " ")}"`;
	const months = [...panel.querySelectorAll(".stempelwerk-import__month")];
	if (months.length !== 12) found.push(`${months.length} months instead of 12`);
	const boxes = months.map((month) => month.getBoundingClientRect());
	for (const side of ["height", "width"]) {
		const sizes = boxes.map((box) => box[side]);
		if (Math.max(...sizes) - Math.min(...sizes) > 0.5) found.push(`the months differ in ${side}: ${Math.min(...sizes)} to ${Math.max(...sizes)} px`);
	}
	const columns = new Set(boxes.map((box) => Math.round(box.left))).size;
	const expected = window.innerWidth < 360 ? 3 : 4;
	if (columns !== expected) found.push(`${columns} months in a row instead of ${expected}`);
	for (const element of panel.querySelectorAll("button, h3, legend, label")) {
		for (const node of element.childNodes) {
			if (node.nodeType !== Node.TEXT_NODE || !node.textContent.trim()) continue;
			const range = document.createRange();
			range.selectNodeContents(node);
			if (range.getClientRects().length > 1) found.push(`${said(element)} breaks over lines`);
		}
		if (element.scrollWidth > element.clientWidth + 1 && getComputedStyle(element).display !== "inline") found.push(`${said(element)} is cut`);
	}
	const frame = panel.getBoundingClientRect();
	for (const element of panel.querySelectorAll("button, input")) {
		const box = element.getBoundingClientRect();
		if (box.left < frame.left - 0.5 || box.right > frame.right + 0.5) found.push(`${said(element)} reaches over the edge of the picker`);
	}
	if (frame.left < -0.5 || frame.right > window.innerWidth + 0.5) found.push(`the picker reaches from ${frame.left} to ${frame.right} px`);
	return found;
}
