// The scripts the desk loads as they are, on a stand-in desk: the form and the list of the Kimai Connection, the page
// about the app and the release of records (stempelwerk/public/js/release). None of them is a module: Frappe runs
// each in a function of its own, and it reaches the desk through the globals `frappe`, `__`, `document` and `window`.
// Here they run with stand-ins, which keep what a script asks of them: the calls to the server, the dialogs it opens,
// the buttons it adds and the nodes it builds. A node has a text, children and attributes and nothing that reads
// markup, so whatever a script shows in one, it wrote as text.
import { readFileSync } from "node:fs";

const APP = new URL("../../", import.meta.url);
const CONNECTION = "stempelwerk/doctype/kimai_connection/";
export const FORM = `${CONNECTION}kimai_connection.js`;
export const LIST = `${CONNECTION}kimai_connection_list.js`;
export const ABOUT = "stempelwerk/page/stempelwerk_about/stempelwerk_about.js";
export const RELEASE = "public/js/release/release.js";
export const RELEASE_LIST = "public/js/release/list.js";
export const RELEASE_RECORD = "public/js/release/record.js";

class Node {
	constructor(tag, text = "") {
		this.tag = tag;
		this.children = [];
		this.textContent = text;
		this.className = "";
		this.attributes = {};
		this.listeners = {};
		this.parent = null;
		this.hidden = false;
	}

	appendChild(child) {
		child.remove();
		child.parent = this;
		this.children.push(child);
		return child;
	}

	// A text among the nodes becomes a node of its own, as in a document.
	append(...nodes) {
		for (const node of nodes) this.appendChild(typeof node === "string" ? new Node("#text", node) : node);
	}

	prepend(node) {
		node.remove();
		node.parent = this;
		this.children.unshift(node);
	}

	after(node) {
		node.remove();
		node.parent = this.parent;
		this.parent.children.splice(this.parent.children.indexOf(this) + 1, 0, node);
	}

	setAttribute(name, value) {
		this.attributes[name] = value;
	}

	addEventListener(name, listener) {
		this.listeners[name] = listener;
	}

	/** Take the keyboard; `focused` of the stand-in desk says which node has it. */
	focus() {
		Node.focused = this;
	}

	/** Let an event happen at the node, as a person causes it. */
	fire(name) {
		return this.listeners[name]({ target: this, preventDefault() {} });
	}

	// Every node under this one with the tag, in the order of the document.
	all(tag) {
		return this.children.flatMap((child) => [...(child.tag === tag ? [child] : []), ...child.all(tag)]);
	}

	replaceChildren(...nodes) {
		this.children = [];
		this.append(...nodes);
	}

	remove() {
		if (this.parent) this.parent.children = this.parent.children.filter((child) => child !== this);
		this.parent = null;
	}

	// Every text under the node, in the order of the document, one line per node that has one.
	get lines() {
		if (this.hidden) return [];
		return [this.textContent, ...this.children.flatMap((child) => child.lines)].filter(Boolean);
	}

	/** The whole text as one line, as it reads. */
	get text() {
		return this.textContent + this.children.map((child) => child.text).join("");
	}
}

class Button {
	disabled = false;

	prop(name, value) {
		if (value === undefined) return this[name];
		this[name] = value;
		return this;
	}
}

const wrapped = (node) => ({ get: () => node });

/** Let every answer that is there reach whoever waits for it. */
export const settled = () => new Promise((resolve) => setTimeout(resolve, 0));

/** The scripts named, run on a new stand-in desk for a user with these roles and rights. */
export function stand_in(scripts, { roles = ["System Manager", "Accounts Manager"], can_write = true, can_read = true } = {}) {
	const calls = [];
	const dialogs = [];
	const alerts = [];
	const messages = [];
	const confirms = [];
	const routes = [];
	const lists = [];
	const handlers = {};
	const styles = {};
	Node.focused = null;

	class Dialog {
		constructor(options) {
			this.options = options;
			this.open = false;
			this.fields_dict = {};
			for (const df of options.fields ?? []) {
				this.fields_dict[df.fieldname] = { df, wrapper: new Node("div"), value: df.default ?? "" };
			}
			this.primary = new Button();
			this.secondary = new Button();
			dialogs.push(this);
		}

		show() {
			this.open = true;
		}

		// The desk calls the hook however a dialog closes: by a button, the cross or Escape.
		hide() {
			this.open = false;
			this.onhide?.();
		}

		get_primary_btn() {
			return this.primary;
		}

		get_secondary_btn() {
			return this.secondary;
		}

		get_value(fieldname) {
			return this.fields_dict[fieldname].value;
		}

		/** Set a field, as a person or a script does; the desk tells the field about both. */
		set_value(fieldname, value) {
			const field = this.fields_dict[fieldname];
			field.value = value;
			field.df.onchange?.();
		}

		/** Press the primary button: the desk calls the action only once every required field has a value. */
		press() {
			const fields = Object.entries(this.fields_dict).filter(([, { df }]) => df.fieldtype !== "HTML");
			if (fields.some(([, { df, value }]) => df.reqd && !value)) return null;
			return this.options.primary_action(Object.fromEntries(fields.map(([name, { value }]) => [name, value])));
		}

		get lines() {
			return Object.values(this.fields_dict).flatMap((field) => field.wrapper.lines);
		}
	}

	class Section {
		constructor(parent, df) {
			this.df = df;
			this.node = new Node("section");
			this.content = new Node("div");
			this.node.append(this.content);
			parent.get(0).append(this.node);
			this.wrapper = wrapped(this.node);
			this.body = wrapped(this.content);
			this.visible = true;
		}

		show() {
			this.visible = true;
		}

		hide() {
			this.visible = false;
		}
	}

	function call(options) {
		let settle;
		const promise = new Promise((resolve, reject) => {
			settle = { resolve, reject };
		});
		// A script that asks through callbacks leaves the promise alone, which is no fault of it.
		promise.catch(() => {});
		calls.push(Object.assign(options, { settle }));
		return promise;
	}

	const window = {};
	const frappe = {
		provide(path) {
			let place = window;
			for (const part of path.split(".")) place = place[part] ??= {};
		},
		ui: {
			form: {
				on: (doctype, events) => {
					for (const [name, handler] of Object.entries(events)) ((handlers[doctype] ??= {})[name] ??= []).push(handler);
				},
				Section,
			},
			Dialog,
			badge: ({ label, theme }) => {
				const badge = new Node("span", label);
				badge.theme = theme;
				return wrapped(badge);
			},
			// The element the desk hands a page, and the frame it draws in it.
			make_wrapper: () => new Node("div"),
			make_app_page: ({ parent, title }) => {
				parent.page = { title, main: wrapped(parent) };
			},
		},
		pages: { "stempelwerk-about": {} },
		listview_settings: {},
		route_options: null,
		user: { has_role: (named) => [named].flat().some((role) => roles.includes(role)) || undefined },
		model: { can_write: () => can_write, can_read: () => can_read },
		utils: {
			escape_html: (text) =>
				String(text).replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]),
			get_form_link: (doctype, name) =>
				`/desk/${doctype.toLowerCase().replace(/ /g, "-")}/${encodeURIComponent(name)}`,
		},
		db: {
			get_list: (doctype, options) => {
				let answer;
				const promise = new Promise((resolve) => {
					answer = resolve;
				});
				lists.push({ doctype, ...options, answer });
				return promise;
			},
		},
		// A style of the same id takes the place of the one before (frappe/public/js/frappe/dom.js at v16.68.0).
		dom: {
			set_style: (css, id) => {
				styles[id] = css;
			},
		},
		is_mobile: () => false,
		// The date in the format of the user, here that of Germany.
		datetime: { str_to_user: (day) => day.split("-").reverse().join(".") },
		call,
		confirm: (message, confirmed, _rejected, primary_label) => {
			// `confirmed` answers yes as the desk does: the action first, then the dialog closes.
			const asked = { message, primary_label, onhide: null, close: () => asked.onhide?.() };
			asked.confirmed = () => {
				confirmed();
				asked.close();
			};
			confirms.push(asked);
			return asked;
		},
		msgprint: (message) => messages.push(message),
		show_alert: (alert) => alerts.push(alert),
		set_route: (...route) => routes.push({ route, options: frappe.route_options }),
	};
	const document = {
		createElement: (tag) => new Node(tag),
		createElementNS: (_space, tag) => new Node(tag),
		createTextNode: (text) => new Node("#text", text),
	};
	const load = (script) =>
		new Function("frappe", "document", "window", "__", readFileSync(new URL(script, APP), "utf8"))(
			frappe,
			document,
			window,
			globalThis.__
		);
	for (const script of scripts) load(script);
	return {
		frappe,
		window,
		/** Run a script once more, as the desk does for the next DocType it is attached to. */
		load,
		handlers,
		styles,
		/** The node that has the keyboard, if a script gave it to one. */
		focused: () => Node.focused,
		calls,
		dialogs,
		alerts,
		messages,
		confirms,
		routes,
		lists,
		/** Answer a call as the server does: `message` is what the method returned. */
		answer(asked, message) {
			asked.callback?.({ message });
			asked.always?.({ message });
			asked.settle.resolve({ message });
			return settled();
		},
		/** Let a call fail as a refused or broken request does. */
		fail(asked) {
			asked.error?.();
			asked.always?.();
			asked.settle.reject(new Error("refused"));
			return settled();
		},
	};
}

/** A form of the desk with what the scripts ask of one. `anchor` names a field the form has. */
export function form(desk, { doctype, doc, write = 1, is_new = false, dirty = false, anchor } = {}) {
	const buttons = {};
	const groups = {};
	const menu = {};
	const headlines = [];
	const hidden = {};
	const listeners = {};
	const page = new Node("div");
	const anchored = new Node("section");
	page.append(anchored, new Node("footer"));
	const frm = {
		doctype,
		doc: { doctype, ...doc },
		perm: [{ write }],
		fields_dict: { kimai_customers: { wrapper: new Node("div") }, project_fields: { wrapper: new Node("div") } },
		$wrapper: { on: (name, listener) => (listeners[name] ??= []).push(listener) },
		layout: { wrapper: wrapped(page) },
		dashboard: { set_headline: (html, color, permanent) => headlines.push({ html, color, permanent }) },
		page: {
			add_menu_item: (label, action) => {
				menu[label] = action;
			},
		},
		dirtied: dirty,
		saves: 0,
		reloads: 0,
		is_dirty: () => frm.dirtied,
		is_new: () => is_new,
		// The desk tells whoever listens about every change (frappe/public/js/frappe/form/form.js:1775 at v16.68.0).
		dirty() {
			frm.dirtied = true;
			for (const listener of listeners.dirty ?? []) listener();
		},
		save() {
			frm.saves += 1;
			frm.dirtied = false;
			return Promise.resolve();
		},
		reload_doc() {
			frm.reloads += 1;
		},
		// The desk draws the fields anew before it hands on the answer of a method of the document, and hides the field
		// its name is made of again (frappe/public/js/frappe/form/form.js:826-836 and 2183-2191 at v16.68.0).
		call: ({ callback, ...options }) =>
			desk.frappe.call({
				...options,
				callback: (r) => {
					frm.shown.company = false;
					callback?.(r);
				},
			}),
		shown: {},
		toggle_display: (field, on) => (frm.shown[field] = on),
		add_custom_button: (label, action, group) => {
			buttons[label] = action;
			groups[label] = group;
		},
		set_df_property: (fieldname, property, value) => {
			if (property === "hidden") hidden[fieldname] = Boolean(value);
		},
		clear_table: (fieldname) => {
			frm.doc[fieldname] = [];
		},
		add_child: (fieldname, values) => {
			frm.doc[fieldname].push(values);
			return values;
		},
		refresh_field() {},
	};
	if (anchor) frm.fields_dict[anchor] = { section: { wrapper: wrapped(anchored) } };
	const refresh = () => {
		for (const handler of desk.handlers[doctype].refresh) handler(frm);
	};
	refresh();
	return { frm, page, buttons, groups, menu, headlines, hidden, refresh };
}

/**
 * The form of a saved Kimai Connection on a new stand-in desk, refreshed as the desk does, for a System Manager unless
 * `write` says the user may only read.
 */
export function desk({ write = 1, roles, can_read, doc, ...state } = {}) {
	const loaded = stand_in([FORM], { roles, can_read });
	const values = { name: "Invented Ltd", company: "Invented Ltd", kimai_customers: [], ...doc };
	return { ...loaded, ...form(loaded, { doctype: "Kimai Connection", doc: values, write, ...state }) };
}

/** A row of a plan in the shape of the contract (`keys.sync_row` of contract.json). */
export function row(values = {}) {
	return {
		record: null,
		name: null,
		kimai_id: null,
		kimai_name: null,
		kimai_customer: null,
		hidden: false,
		reason: null,
		text: null,
		...values,
	};
}

/** A kind of a plan in the shape of the contract, with the three lists given and nothing left out of them. */
export function kind(name, lists = {}, more = {}) {
	const answer = { kind: name, takes_part: true };
	for (const part of ["map", "create", "open"]) {
		const rows = lists[part] ?? [];
		answer[part] = rows;
		answer[`${part}_total`] = rows.length + (more[part] ?? 0);
		answer[`${part}_more`] = (more[part] ?? 0) > 0;
	}
	return answer;
}

/** An answer of `releases` in the shape of the contract: connections as [company, sync, hides] or a company alone. */
export function releases(record_type, connections, records) {
	return {
		record_type,
		connections: connections.map((one) => {
			const [company, sync = true, hides = 0] = [one].flat();
			return { company, sync, hides };
		}),
		records: records.map((one) => ({ record: "R-1", company: null, released: [], waiting_for: null, unavailable: [], ...one })),
	};
}
