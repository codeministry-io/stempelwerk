// The form script of the Stempelwerk Settings on a stand-in desk, for the tests of the dialog of the reconciliation.
// The script is no module: Frappe loads it as it is, and it reaches the desk through the globals `frappe`, `__` and
// `document`. Here it runs with stand-ins for the three, which keep what the script asks of them: the calls to the
// server, the dialog it opens, its two buttons and the nodes it builds. A node has a text and children and nothing
// that reads markup, so whatever the script shows, it wrote as text.
import { readFileSync } from "node:fs";

const SCRIPT = new URL("../../stempelwerk/doctype/stempelwerk_settings/stempelwerk_settings.js", import.meta.url);

class Node {
	constructor(tag) {
		this.tag = tag;
		this.children = [];
		this.textContent = "";
		this.className = "";
		this.parent = null;
	}

	appendChild(child) {
		child.parent = this;
		this.children.push(child);
		return child;
	}

	replaceChildren(...nodes) {
		this.children = [];
		for (const node of nodes) this.appendChild(node);
	}

	remove() {
		if (this.parent) this.parent.children = this.parent.children.filter((child) => child !== this);
	}

	// Every text under the node, in the order of the document, one line per node that has one.
	get lines() {
		return [this.textContent, ...this.children.flatMap((child) => child.lines)].filter(Boolean);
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

/**
 * Load the form script on a new stand-in desk and call its `refresh` as the desk does, for a System Manager unless
 * `write` says the user may only read. `onload` is what the controller sent with the document (`__onload`).
 */
export function desk({ write = 1, onload } = {}) {
	const calls = [];
	const dialogs = [];
	const alerts = [];
	const buttons = {};
	const handlers = {};
	const about = [];

	class Dialog {
		constructor(options) {
			this.options = options;
			this.fields_dict = { body: { wrapper: new Node("div") } };
			this.primary = new Button();
			this.secondary = new Button();
			dialogs.push(this);
		}

		show() {}

		get_primary_btn() {
			return this.primary;
		}

		get_secondary_btn() {
			return this.secondary;
		}

		get lines() {
			return this.fields_dict.body.wrapper.lines;
		}
	}

	const frappe = {
		ui: { form: { on: (_doctype, events) => Object.assign(handlers, events) }, Dialog },
		user: { has_role: () => true },
		call: (options) => calls.push(options),
		show_alert: (alert) => alerts.push(alert),
	};
	const document = { createElement: (tag) => new Node(tag) };
	new Function("frappe", "document", "__", readFileSync(SCRIPT, "utf8"))(frappe, document, globalThis.__);
	const frm = {
		perm: [{ write }],
		doc: onload === undefined ? {} : { __onload: onload },
		// The field of the tab "About Stempelwerk"; a control of the desk holds its element as a jQuery object.
		fields_dict: { about_html: { $wrapper: { html: (markup) => about.push(markup) } } },
		is_dirty: () => false,
		is_new: () => false,
		add_custom_button: (label, action) => {
			buttons[label] = action;
		},
	};
	handlers.refresh(frm);
	return {
		/** The markup the script wrote into the tab "About Stempelwerk", one entry per time. */
		about,
		/** Refresh the form again with what the server sent this time, as the desk does after a save. */
		refresh(sent) {
			frm.doc = sent === undefined ? {} : { __onload: sent };
			handlers.refresh(frm);
		},
		calls,
		dialogs,
		alerts,
		buttons,
		/** Answer a call as the server does: `message` is what the method returned. */
		answer(call, message) {
			call.callback?.({ message });
			call.always?.({ message });
		},
		/** Let a call fail as a refused or broken request does. */
		fail(call) {
			call.error?.();
			call.always?.();
		},
	};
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
