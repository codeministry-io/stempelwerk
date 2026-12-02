// A stand-in for the desk, to look at the import overview in a browser without a bench: `__`, frappe.call
// answering from fixtures.js, frappe.realtime, frappe.dom.set_style and the day of the site. It knows only what the
// page uses; anything else of `frappe` is undefined and fails loudly. The address chooses what the server answers:
//   ?scenario=ready | no_mark | empty | not_set_up | error | forbidden | loading     (default: ready)
//   ?theme=light | dark                                                               (default: light)
//   ?delay=<milliseconds>                                                             (default: 0)
//   ?width=<pixels>          the width of the page, for a window that cannot be made narrower (default: the window's)
// The page's own keys (period, customer, state) stand beside them and are left to the page.
import { ENTRIES, LAST_RUN, OVERVIEW, OVERVIEW_EMPTY, OVERVIEW_WITHOUT_MARK, PAGE, SETUP_MISSING, SETUP_READY } from "./fixtures.js";

const params = new URLSearchParams(window.location.search);
const scenario = params.get("scenario") || "ready";
const delay = Number(params.get("delay")) || 0;
document.documentElement.dataset.theme = params.get("theme") === "dark" ? "dark" : "light";
if (Number(params.get("width")) > 0) document.body.style.width = `${Number(params.get("width"))}px`;

const STATES = {
	all: () => true,
	mapped: (entry) => entry.state === "mapped",
	unmapped: (entry) => entry.state === "unmapped",
	mark_set: (entry) => entry.mark === "set",
	mark_pending: (entry) => entry.mark === "pending",
};

function entries_of(args) {
	const wanted = STATES[args.state || "all"];
	const rows = scenario === "empty" ? [] : ENTRIES.filter(wanted).filter((entry) => !args.customer || entry.customer.value === args.customer);
	const page = Number(args.page) || 1;
	// The first page pretends that more follow, so "Load more" can be tried; the second ends the list.
	const unfiltered = (args.state || "all") === "all" && !args.customer;
	const total = rows.length ? rows.length + (page === 1 && unfiltered ? 4 : 0) : 0;
	const days = PAGE.days.filter((day) => rows.some((entry) => entry.date === day.date));
	return { ...PAGE, customer: args.customer || null, state: args.state || "all", page, total, remaining: total - rows.length, more: total > rows.length, entries: rows, days };
}

function refused(type, message, refusal) {
	return { exc_type: type, refusal, _server_messages: JSON.stringify([JSON.stringify({ message })]) };
}

const ANSWERS = {
	overview: () => ({ ready: OVERVIEW, no_mark: OVERVIEW_WITHOUT_MARK, empty: OVERVIEW_EMPTY, not_set_up: OVERVIEW_EMPTY }[scenario] || OVERVIEW),
	entries: (args) => entries_of(args),
	setup_status: () => (scenario === "not_set_up" ? SETUP_MISSING : SETUP_READY),
	fetch_status: () => ({ last_run: scenario === "empty" ? null : LAST_RUN }),
	fetch_now: () => ({ queued: true, job: "job-1" }),
	map: () => ({ mapping: "KM-0001", mapped: 1 }),
};

const listeners = {};

window.__ = (text, replacements = []) =>
	text.replace(/\{(\d+)\}/g, (whole, index) => (index in replacements ? String(replacements[index]) : whole));

window.frappe = {
	boot: { lang: "en", sysdefaults: { number_format: "#,###.##" } },
	datetime: { system_datetime: () => "2026-12-02 08:12:00", str_to_user: (day) => day },
	dom: {
		set_style(css) {
			const style = document.createElement("style");
			style.textContent = css;
			document.head.appendChild(style);
		},
	},
	realtime: {
		on: (event, handler) => (listeners[event] = handler),
		off: (event) => delete listeners[event],
	},
	call(options) {
		const name = options.method.replace("stempelwerk.api.", "");
		if (scenario === "loading") return undefined;
		setTimeout(() => {
			if (scenario === "forbidden") options.error(refused("PermissionError", "Not permitted.", "not_permitted"));
			else if (scenario === "error" && name === "overview") options.error(refused("ValidationError", "The database is busy.", null));
			else options.callback({ message: ANSWERS[name](options.args || {}) });
			// A fetch asked for ends two seconds later, as the realtime event of the server says.
			if (name === "fetch_now") setTimeout(() => listeners.stempelwerk_fetch && listeners.stempelwerk_fetch({ last_run: LAST_RUN }), 2000);
		}, delay);
		return undefined;
	},
};
window.get_number_format = () => window.frappe.boot.sysdefaults.number_format;
window.get_number_format_info = () => ({ decimal_str: ".", group_sep: "," });

// The bundle is a classic script, as the desk loads it; the page is made once it has run.
const bundle = document.createElement("script");
bundle.src = "dist/import.js";
bundle.onload = () => {
	const wrapper = document.getElementById("page");
	const page = { set_title: (title) => (document.getElementById("title").textContent = title) };
	window.harness = new window.stempelwerk.import.Page({ wrapper, page });
};
document.head.appendChild(bundle);
