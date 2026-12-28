// A stand-in for the desk, to drive the import overview in a browser without a bench: `__` (German from the
// app's own translations with ?lang=de), frappe.call answering from the scenarios of fixtures.js, frappe.realtime,
// frappe.dom.set_style, the day of the site, the page object with its title, its brand mark and its menu, and the
// desk's routing of links. It
// knows only what the page uses; anything else of `frappe` is undefined and fails loudly. The address chooses:
//   ?scenario=<a name of SCENARIOS in fixtures.js or of DASHBOARD_SCENARIOS in dashboard_fixtures.js, which shows
//             the dashboard>                            (default: ready)
//   ?theme=light | dark                                 (default: light)
//   ?lang=en | de                                       (default: en)
//   ?delay=<milliseconds an answer takes>               (default: 120)
// The page's own keys (period, customer, state, company) stand beside them and are left to the page.
//
// The stand-in server keeps state: a mapping changes the entries it answers afterwards, and a fetch ends after a
// moment with the realtime event of each connection asked for and one entry more. With several connections the entries
// are dealt out to their companies. There is no Link control here, so the mapping form shows its
// plain field. window.__harness tells a driver what happens: { mounted, pending, calls, page, query }.
import { DASHBOARD_SCENARIOS, figure_of } from "./dashboard_fixtures.js";
import { ENTRIES, LAST_RUN, PAGE, SCENARIOS as IMPORT_SCENARIOS, many_entries } from "./fixtures.js";

const SCENARIOS = { ...IMPORT_SCENARIOS, ...DASHBOARD_SCENARIOS };
const params = new URLSearchParams(window.location.search);
const query = {
	scenario: SCENARIOS[params.get("scenario")] ? params.get("scenario") : "ready",
	theme: params.get("theme") === "dark" ? "dark" : "light",
	lang: params.get("lang") === "de" ? "de" : "en",
	delay: params.has("delay") ? Number(params.get("delay")) || 0 : 120,
};
const scenario = SCENARIOS[query.scenario];
// The page the scenario belongs to: the name of its bundle and its class, and the end of its route.
const page_name = scenario.page || "import";
document.documentElement.dataset.theme = query.theme;
document.documentElement.lang = query.lang;

const harness = { mounted: false, pending: 0, calls: [], dialogs: [], page: null, query };
window.__harness = harness;

// --- the texts ---------------------------------------------------------------------------------------------------

function parse_csv(text) {
	const rows = [];
	let row = [];
	let cell = "";
	let quoted = false;
	for (let index = 0; index < text.length; index += 1) {
		const sign = text[index];
		if (quoted) {
			if (sign === '"' && text[index + 1] === '"') {
				cell += '"';
				index += 1;
			} else if (sign === '"') quoted = false;
			else cell += sign;
		} else if (sign === '"') quoted = true;
		else if (sign === ",") {
			row.push(cell);
			cell = "";
		} else if (sign === "\n") {
			row.push(cell);
			rows.push(row);
			row = [];
			cell = "";
		} else cell += sign;
	}
	return rows;
}

const german = query.lang === "de" ? new Map(parse_csv(await (await fetch("/translations/de.csv")).text()).map((row) => [row[0], row[1]])) : new Map();

window.__ = (text, replacements = []) =>
	(german.get(text) || text).replace(/\{(\d+)\}/g, (whole, index) => (index in replacements ? String(replacements[index]) : whole));

// --- the server ---------------------------------------------------------------------------------------------------

const STATES = {
	all: () => true,
	mapped: (entry) => entry.state === "mapped",
	unmapped: (entry) => entry.state === "unmapped",
	mark_set: (entry) => entry.mark === "set",
	mark_pending: (entry) => entry.mark === "pending",
	stale: (entry) => entry.stale !== null,
};
const KINDS = ["Customer", "Project", "Activity", "User"];

let entries = scenario.long ? many_entries(scenario.overview.totals.all.entries) : scenario.entries ? structuredClone(ENTRIES) : [];
let connections = structuredClone(scenario.fetch.connections);
if (connections.length > 1) entries = entries.map((entry, index) => ({ ...entry, company: connections[index % connections.length].company }));

const of_company = (args) => entries.filter((entry) => !args.company || entry.company === args.company);

// The overview of a scenario; for one company it names only the customers that company has entries of.
function overview_of(args) {
	const answer = scenario.overviews ? scenario.overviews[figure_of(args.period)] : scenario.overview;
	const known = new Set(of_company(args).map((entry) => entry.customer.value));
	const customers = args.company && entries.length ? answer.customers.filter((each) => known.has(each.customer)) : answer.customers;
	return { ...answer, customer: args.customer || null, company: args.company || null, customers };
}

function entries_of(args) {
	const state = args.state || "all";
	const rows = of_company(args).filter(STATES[state]).filter((entry) => !args.customer || entry.customer.value === args.customer);
	const page = Number(args.page) || 1;
	const days = [...new Set(rows.map((entry) => entry.date))].map((date) => {
		const known = PAGE.days.find((day) => day.date === date);
		const own = rows.filter((entry) => entry.date === date);
		return known && state === "all" && !args.customer && !args.company ? known : { date, entries: own.length, hours: own.reduce((sum, entry) => sum + entry.hours, 0) };
	});
	// The long month is paged as the server pages it.
	if (scenario.long) {
		const shown = rows.slice((page - 1) * PAGE.page_size, page * PAGE.page_size);
		const remaining = Math.max(0, rows.length - page * PAGE.page_size);
		const listed = days.filter((day) => shown.some((entry) => entry.date === day.date));
		return { ...PAGE, customer: args.customer || null, company: args.company || null, state, page, total: rows.length, remaining, more: remaining > 0, entries: shown, days: listed };
	}
	// Unfiltered, the list is as long as the overview says: the first page holds the entries there are, the rest
	// is offered below it and the next page ends the list.
	const all = state === "all" && !args.customer && !args.company && rows.length ? scenario.overview.totals.all.entries : rows.length;
	const shown = page === 1 ? rows : [];
	const remaining = page === 1 ? all - rows.length : 0;
	return { ...PAGE, customer: args.customer || null, company: args.company || null, state, page, total: all, remaining, more: remaining > 0, entries: shown, days: page === 1 ? days : [] };
}

// Saves a mapping as the server does: every entry of the Kimai value takes the document, and the answer names each.
function map(args) {
	const part = String(args.kind).toLowerCase();
	const affected = [];
	for (const entry of entries) {
		const kimai = entry[part] && entry[part].kimai;
		if (entry.company !== args.company || !kimai || kimai.id !== Number(args.kimai_id)) continue;
		const waited = entry.missing.includes(args.kind);
		entry[part] = { ...entry[part], value: args.target, label: args.target };
		entry.missing = KINDS.filter((kind) => entry.missing.includes(kind) && kind !== args.kind);
		entry.state = entry.missing.length ? "unmapped" : "mapped";
		affected.push({ timesheet: entry.timesheet, state: entry.state, missing: entry.missing, stale: entry.stale, waited });
	}
	affected.sort((one, other) => one.timesheet.localeCompare(other.timesheet));
	return {
		mapping: `${args.kind}-${args.kimai_id}`,
		mapped: affected.filter((row) => row.waited && row.state === "mapped").length,
		unmapped: affected.filter((row) => row.state === "unmapped").length,
		not_saved: 0,
		affected: affected.map(({ waited, ...row }) => row),
		affected_total: affected.length,
		affected_more: false,
	};
}

// A fetch asked for ends a moment later, as the realtime event of the server says, and brings one entry.
function fetch_now(args) {
	const asked = connections.filter((one) => one.enabled && (!args.company || one.company === args.company)).map((one) => one.company);
	const change = (company, facts) => (connections = connections.map((one) => (one.company === company ? { ...one, ...facts } : one)));
	for (const company of asked) change(company, { queued: true });
	setTimeout(() => {
		if (scenario.entries && !entries.some((entry) => entry.timesheet === "TS-2026-00049")) {
			entries.unshift({ ...structuredClone(ENTRIES[1]), company: asked[0], timesheet: "TS-2026-00049", kimai_id: 4712, hours: 0.75 });
		}
		for (const company of asked) {
			change(company, { queued: false, last_run: LAST_RUN });
			if (listeners.stempelwerk_fetch) listeners.stempelwerk_fetch(connections.find((one) => one.company === company));
		}
	}, 500);
	return { connections: asked.map((company, index) => ({ company, queued: true, job: `job-${index + 1}` })) };
}

const ANSWERS = {
	overview: overview_of,
	entries: entries_of,
	setup_status: () => scenario.setup,
	fetch_status: () => ({ connections }),
	fetch_now,
	map,
};

function refused({ type, message, refusal }) {
	return { exc_type: type, refusal, _server_messages: JSON.stringify([JSON.stringify({ message })]) };
}

const listeners = {};

function call(options) {
	const name = options.method.replace("stempelwerk.api.", "");
	harness.calls.push([name, options.args || {}]);
	// A scenario that never answers is not waited for.
	if (scenario.hang) return undefined;
	harness.pending += 1;
	setTimeout(() => {
		// The dashboard asks for three overviews, so a scenario of it names the failing one by its period.
		const failure = scenario.fail && scenario.fail[scenario.overviews && name === "overview" ? figure_of(options.args.period) : name];
		// The desk opens a dialog with the server's message before the error callback, unless the call is silent
		// (frappe.request.cleanup in frappe/public/js/frappe/request.js at v16.61.0).
		if (failure && failure.message && !options.silent) harness.dialogs.push(failure.message);
		if (failure) options.error(refused(failure));
		else options.callback({ message: ANSWERS[name](options.args || {}) });
		harness.pending -= 1;
	}, query.delay);
	return undefined;
}

// --- the date control -----------------------------------------------------------------------------------------------

// A stand-in for the desk's Date control (frappe/public/js/frappe/form/controls/date.js, data.js and base_input.js at
// v16.61.0) as far as the period picker touches it: the markup of a control with its label tied to nothing, the date
// in the user's format, and the calendar, which the desk hangs on the body and not into the control.
const to_day = { de: (text) => text.trim().split(".").reverse().join("-"), en: (text) => text.trim() };
const to_text = { de: (day) => day.split("-").reverse().join("."), en: (day) => day };

function make_date_control(lang) {
	return ({ parent, df }) => {
		const wrapper = document.createElement("div");
		wrapper.className = "frappe-control input-max-width";
		wrapper.dataset.fieldtype = df.fieldtype;
		wrapper.innerHTML =
			'<div class="form-group"><div class="clearfix"><label class="control-label"></label><span class="help"></span></div>' +
			'<div class="control-input-wrapper"><div class="control-input"><input type="text" autocomplete="off" class="input-with-feedback form-control" /></div></div></div>';
		wrapper.querySelector("label").textContent = df.label;
		const input = wrapper.querySelector("input");
		parent.appendChild(wrapper);

		const calendar = document.createElement("div");
		calendar.className = "datepicker";
		calendar.hidden = true;
		document.body.appendChild(calendar);
		input.addEventListener("focus", () => (calendar.hidden = false));
		input.addEventListener("blur", () => (calendar.hidden = true));
		input.addEventListener("change", () => df.change());

		return {
			$input: { attr: (name, value) => input.setAttribute(name, value) },
			$wrapper: {
				remove() {
					wrapper.remove();
					calendar.remove();
				},
			},
			get_value: () => (input.value ? to_day[lang](input.value) : ""),
			set_value: (day) => (input.value = day ? to_text[lang](day) : ""),
		};
	};
}

// --- the desk -----------------------------------------------------------------------------------------------------

window.frappe = {
	boot: { lang: query.lang, sysdefaults: { number_format: query.lang === "de" ? "#.###,##" : "#,###.##" } },
	datetime: { system_datetime: () => "2026-12-02 08:12:00", str_to_user: (day) => (query.lang === "de" ? day.split("-").reverse().join(".") : day) },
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
	call,
	// The rights of the session: every scenario may read the fetch log and the mappings and create Timesheets unless it
	// says otherwise.
	model: {
		can_read: (doctype) => (doctype === "Kimai Fetch Log" && scenario.can_read_fetch_log !== false) || (doctype === "Kimai Mapping" && scenario.can_read_mapping !== false),
		can_create: (doctype) => doctype === "Timesheet" && scenario.can_create !== false,
	},
};
// The controls of the desk come only with the scenario that asks for them: the mapping form would use them as well.
if (scenario.date_control) window.frappe.ui = { form: { make_control: make_date_control(query.lang) } };
window.get_number_format = () => window.frappe.boot.sysdefaults.number_format;
window.get_number_format_info = () => (query.lang === "de" ? { decimal_str: ",", group_sep: "." } : { decimal_str: ".", group_sep: "," });
// The desk says a time in words; the site's clock stands at 08:12 and the last run of the fixtures ended at 08:00.
// Like the desk of v16.61.0, the stand-in offers it under frappe.datetime only and not as a global.
window.frappe.datetime.prettyDate = () => (query.lang === "de" ? "vor 12 Minuten" : "12 minutes ago");

// The menu of the page head: page.add_menu_item puts an item into it.
const menu = document.getElementById("harness-menu");
const menu_button = document.getElementById("harness-menu-button");
function show_menu(open) {
	menu.hidden = !open;
	menu_button.setAttribute("aria-expanded", open ? "true" : "false");
}
menu_button.addEventListener("click", () => show_menu(menu.hidden));

// The sprite of the app, which the desk puts into the document (app_include_icons in hooks.py), so a symbol can be
// drawn by its name.
const sprite = document.createElement("div");
sprite.hidden = true;
sprite.innerHTML = await (await fetch("/assets/stempelwerk/icons/module-icons.svg")).text();
document.body.appendChild(sprite);

// The title of a desk page is the last crumb of the trail in its title area; Page.set_title takes the name of an
// icon to draw before it, and a later set_title without one keeps it (frappe/public/js/frappe/ui/page.js:1086-1108
// and frappe/public/js/frappe/ui/components/breadcrumbs.js:38-80 at v16.61.0, the icon as frappe.utils.icon(name,
// "sm") draws it, frappe/public/js/frappe/utils/utils.js:1487-1525).
const crumbs = document.getElementById("harness-crumbs");
const page = {
	title: "",
	icon: null,
	set_title(title, icon = null) {
		this.title = title;
		if (icon) this.icon = icon;
		const item = document.createElement("li");
		item.innerHTML = '<span class="es-breadcrumbs__item" aria-current="page"><span class="es-breadcrumbs__label"></span></span>';
		const crumb = item.firstChild;
		crumb.title = title;
		crumb.lastChild.textContent = title;
		if (this.icon) {
			crumb.insertAdjacentHTML("afterbegin", '<svg class="icon icon-sm" stroke="currentColor" aria-hidden="true"><use></use></svg>');
			crumb.firstChild.firstChild.setAttribute("href", `#icon-${this.icon}`);
		}
		crumbs.replaceChildren(item);
	},
	// The primary action stands at the end of the page head (frappe/public/js/frappe/ui/page.js:369-379 at v16.61.0).
	set_primary_action(label, click) {
		const button = document.createElement("button");
		button.type = "button";
		button.id = "harness-primary";
		button.className = "btn btn-primary btn-sm primary-action";
		button.textContent = label;
		button.addEventListener("click", click);
		document.querySelector(".harness-menu").after(button);
	},
	add_menu_item(label, click) {
		const item = document.createElement("li");
		const button = document.createElement("button");
		button.type = "button";
		button.textContent = label;
		button.addEventListener("click", () => {
			show_menu(false);
			click();
		});
		item.appendChild(button);
		menu.appendChild(item);
		return item;
	},
};

// The desk routes a click on a link into it without loading anew and keeps the page it leaves alive. It does so for
// paths under /desk/ alone (is_app_route in frappe/public/js/frappe/router.js at v16.61.0); one under /app/ is a
// redirect of the server, which loads the whole desk again, and leaves this page here too. Here the page is hidden, a stand-in names the document, and the
// way back shows the page again and tells it so, as the desk does with the page's on_page_show.
const container = document.getElementById("page-stempelwerk-import");
const elsewhere = document.getElementById("harness-document");
const home = `/desk/stempelwerk-${page_name}`;
container.id = `page-stempelwerk-${page_name}`;
document.body.dataset.route = `stempelwerk-${page_name}`;

// The desk's router copies the query parameters of the address into frappe.route_options every time it reads a
// route (frappe/public/js/frappe/router.js:800-817 at v16.61.0, set_route_options_from_url, called by parse,
// :210-217), before the page is made or shown again.
function route_options_from_url() {
	if (!window.frappe.route_options) window.frappe.route_options = {};
	for (const [key, value] of new URLSearchParams(window.location.search)) window.frappe.route_options[key] = value;
}

function show_route() {
	const here = window.location.pathname === home;
	route_options_from_url();
	container.hidden = !here;
	elsewhere.hidden = here;
	document.getElementById("harness-document-name").textContent = decodeURIComponent(window.location.pathname);
	if (here && harness.page) harness.page.show();
}

document.body.addEventListener("click", (event) => {
	const link = event.target.closest("a[href]");
	if (!link || !link.getAttribute("href").startsWith("/desk/") || event.defaultPrevented) return;
	event.preventDefault();
	window.history.pushState(null, "", link.getAttribute("href"));
	show_route();
});
window.addEventListener("popstate", show_route);
document.getElementById("harness-back").addEventListener("click", () => window.history.back());

// The page's own route is the query string of its path: the keys of the harness leave it, and the route of the
// scenario joins it, before the page reads it.
const route = new URLSearchParams(window.location.search);
for (const name of ["scenario", "theme", "lang", "delay"]) route.delete(name);
for (const [key, value] of new URLSearchParams(scenario.route || "")) if (!route.has(key)) route.set(key, value);
window.history.replaceState(null, "", `${home}${route.size ? `?${route}` : ""}`);

// The bundle is a classic script, as the desk loads it; the page is made once it has run.
const bundle = document.createElement("script");
bundle.src = `/dist/${page_name}.js`;
bundle.onload = () => {
	route_options_from_url();
	harness.page = new window.stempelwerk[page_name].Page({ wrapper: document.getElementById("harness-main"), page });
	// The desk shows the page once it is made, and the page script names the brand mark then (on_page_show).
	page.set_title(page.title, "stempelwerk-lg");
	harness.mounted = true;
};
document.head.appendChild(bundle);
