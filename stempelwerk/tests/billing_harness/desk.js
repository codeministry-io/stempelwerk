// The smallest stand-in for what the billing page uses of Frappe's desk, for the harness only and never shipped:
// frappe.call answering from the stand-in server (fixtures.js) with realistic delays, frappe.realtime, frappe.boot,
// `__` with the German rows of stempelwerk/translations/de.csv, frappe.model.user_settings in memory, the Date and
// Link controls as plain inputs, frappe.datetime, the number format helpers, prettyDate and the part of moment the
// page asks for. Every use was found with `rg 'frappe\.|globalThis\.|window\.'` over public/js/billing.
//
// A property of `frappe` the stand-in does not have fails loudly instead of answering undefined, so a new use of the
// desk shows up here as an error rather than as a page that quietly does less.
import { create_server } from "./fixtures.js";

const NOW = "2026-12-02 08:12:00";
const MONTHS = {
	en: ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"],
	de: ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"],
};

// One row of a CSV file with quoted fields, as de.csv is written.
export function parse_csv(text) {
	const rows = [];
	let row = [];
	let field = "";
	let quoted = false;
	for (let index = 0; index < text.length; index++) {
		const char = text[index];
		if (quoted) {
			if (char === '"' && text[index + 1] === '"') {
				field += '"';
				index++;
			} else if (char === '"') quoted = false;
			else field += char;
		} else if (char === '"') quoted = true;
		else if (char === ",") {
			row.push(field);
			field = "";
		} else if (char === "\n") {
			row.push(field);
			rows.push(row);
			row = [];
			field = "";
		} else if (char !== "\r") field += char;
	}
	if (field || row.length) rows.push([...row, field]);
	return rows;
}

function loud(target, path) {
	return new Proxy(target, {
		get(object, key) {
			if (typeof key === "symbol" || key in object || String(key).startsWith("__v") || key === "toJSON" || key === "then") return object[key];
			const message = `the stand-in desk has no ${path}.${String(key)}`;
			console.error(message);
			throw new Error(message);
		},
	});
}

function control({ parent, df }) {
	const wrapper = document.createElement("div");
	wrapper.className = "frappe-control form-group";
	const label = document.createElement("label");
	label.className = "control-label";
	label.textContent = df.label || "";
	const input = document.createElement("input");
	input.className = "form-control input-sm";
	input.type = "text";
	input.setAttribute("autocomplete", "off");
	if (df.fieldtype === "Link") input.setAttribute("data-doctype", df.options || "");
	if (df.fieldtype === "Date") input.placeholder = "TT.MM.JJJJ";
	const id = `harness-${df.fieldname}-${Math.random().toString(36).slice(2, 8)}`;
	input.id = id;
	label.htmlFor = id;
	wrapper.append(label, input);
	parent.append(wrapper);
	// A Date control shows the user's format and hands back YYYY-MM-DD, as the desk's does.
	const to_value = (text) => {
		const match = /^(\d{2})\.(\d{2})\.(\d{4})$/.exec(text.trim());
		return df.fieldtype === "Date" && match ? `${match[3]}-${match[2]}-${match[1]}` : text.trim();
	};
	const to_text = (value) => (df.fieldtype === "Date" && value ? value.split("-").reverse().join(".") : value || "");
	input.addEventListener("change", () => df.change && df.change());
	return {
		get_value: () => to_value(input.value),
		set_value: (value) => {
			input.value = to_text(value);
			return Promise.resolve();
		},
		$wrapper: { remove: () => wrapper.remove() },
		$input: { focus: () => input.focus() },
	};
}

export async function install({ scenario = "ready", lang = "en", delay = 180, fail = [] } = {}) {
	const server = create_server(scenario, { fail });
	const translations = new Map();
	if (lang === "de") {
		const text = await (await fetch("/translations/de.csv")).text();
		for (const [source, target] of parse_csv(text)) if (source) translations.set(source, target);
	}
	const fill = (text, replacements = []) =>
		String(text).replace(/\{(\d+)\}/g, (whole, index) => (index in replacements ? String(replacements[index]) : whole));
	window.__ = (text, replacements, context) => fill(translations.get(text) ?? text, replacements);

	// The calls in flight, so the shooter can wait until the page has settled.
	const harness = { pending: 0, calls: [], listeners: {} };
	window.__harness = harness;

	const realtime = {
		on(event, handler) {
			(harness.listeners[event] ||= []).push(handler);
		},
		off(event, handler) {
			harness.listeners[event] = (harness.listeners[event] || []).filter((value) => value !== handler);
		},
	};
	const emit = (event, payload) => (harness.listeners[event] || []).forEach((handler) => handler(payload));

	// As frappe.call of the desk (frappe/public/js/frappe/request.js at v16.61.0): `always` gets the parsed body of
	// every response, after the success callback and before the error callback, as jQuery runs `.done`, `.always` and
	// `.fail` in the order they are chained (:282-379, `always` at :300-322); a PermissionError is answered with HTTP
	// 403, whose handler calls the error callback with nothing (:125-151), while a ValidationError's 417 hands over
	// the body (:187-197); the returned request carries the status and rejects with itself, as the jqXHR does.
	function call({ method, args, type, callback, error, always }) {
		harness.calls.push({ method, args, type });
		const reply = server.answer(method, args);
		if (reply === null) return new Promise(() => {});
		harness.pending++;
		// Writes take longer than reads, as they do on a site.
		const wait = delay && type === "POST" ? delay * 2 : delay;
		const request = new Promise((resolve, reject) => {
			setTimeout(() => {
				harness.pending--;
				if (reply.error) {
					request.status = reply.error.exc_type === "PermissionError" ? 403 : 417;
					request.responseJSON = reply.error;
					always && always(reply.error);
					if (error && request.status === 403) error();
					else if (error) error(reply.error);
					reject(request);
					return;
				}
				request.status = 200;
				callback && callback({ message: reply.message });
				always && always({ message: reply.message });
				resolve({ message: reply.message });
				if (method.endsWith(".fetch_now")) setTimeout(() => emit("stempelwerk_fetch", server.finish_fetch()), delay * 4);
			}, wait);
		});
		return request;
	}

	const settings = {};
	const user_settings = {
		get: (name) => Promise.resolve(settings[name] || {}),
		save: (name, key, value) => {
			settings[name] = { ...(settings[name] || {}), [key]: value };
			return Promise.resolve(settings[name]);
		},
	};

	const shortcuts = [];
	const frappe = {
		call,
		realtime,
		boot: {
			lang,
			sysdefaults: { currency: "EUR", currency_precision: 2, number_format: "#.###,##", date_format: "dd.mm.yyyy" },
			time_zone: { system: "Europe/Berlin", user: "Europe/Berlin" },
		},
		model: { user_settings, get_value: (doctype, name, field) => (doctype === ":Currency" && field === "symbol_on_right" ? 1 : null) },
		datetime: {
			system_datetime: () => NOW,
			str_to_user: (day) => (day ? String(day).slice(0, 10).split("-").reverse().join(".") : ""),
		},
		// As frappe.dom.set_style (frappe/public/js/frappe/dom.js:95-115 at v16.61.0): the bundle hands its components'
		// CSS to it before anything else runs (component_styles.js), and it appends a <style> element to <head>.
		dom: {
			set_style(text) {
				if (!text) return undefined;
				const element = document.createElement("style");
				element.appendChild(document.createTextNode(text));
				document.head.appendChild(element);
				return element;
			},
		},
		ui: {
			form: { make_control: control },
			keys: { add_shortcut: (shortcut) => shortcuts.push(shortcut), off: () => {} },
		},
	};
	harness.shortcuts = shortcuts;
	window.frappe = loud(frappe, "frappe");

	window.get_number_format = () => "#.###,##";
	window.get_number_format_info = (format) => {
		const decimals = /[.,](#+)$/.exec(format || "");
		return { decimal_str: decimals ? format.at(-decimals[1].length - 1) : "", group_sep: format && format[1] !== "#" ? format[1] : "", precision: decimals ? decimals[1].length : 0 };
	};
	window.get_currency_symbol = () => "€";
	window.prettyDate = (time) => {
		const minutes = Math.round((Date.parse(NOW.replace(" ", "T")) - Date.parse(String(time).replace(" ", "T"))) / 60000);
		if (lang === "de") return minutes < 60 ? `vor ${minutes} Minuten` : `vor ${Math.round(minutes / 60)} Stunden`;
		return minutes < 60 ? `${minutes} minutes ago` : `${Math.round(minutes / 60)} hours ago`;
	};
	window.moment = (text, format) => {
		if (format !== "YYYY-MM") throw new Error(`the stand-in moment reads only YYYY-MM, not ${format}`);
		const [year, month] = String(text).split("-").map(Number);
		return {
			format(pattern) {
				if (pattern !== "MMMM YYYY") throw new Error(`the stand-in moment writes only MMMM YYYY, not ${pattern}`);
				return `${MONTHS[lang === "de" ? "de" : "en"][month - 1]} ${year}`;
			},
		};
	};
	window.SetVueGlobals = (app) => {
		app.config.globalProperties.__ = window.__;
		app.config.globalProperties.frappe = window.frappe;
	};
	return { server, harness };
}
