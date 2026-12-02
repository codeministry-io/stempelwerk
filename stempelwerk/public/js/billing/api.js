// The server methods of the billing page, one function each, and its two realtime events. The table METHODS
// mirrors stempelwerk/api_contract.py (METHODS): the name, the verb and the arguments in order of each method.
// stempelwerk/tests/test_billing_page_contract.py holds this table to the contract, so the two cannot drift.
//
// Every function resolves to a value and never rejects:
//   { ok: true, value }             the answer of the server (`message` of the response),
//   { ok: false, error }            { message, type }: the sentence of the server, or one of the page, to show,
//   { ok: false, stale: true }      a read that a newer read of the same resource has overtaken; the caller drops
//                                   it, so a late answer for the old period never overwrites the new one.

import { period_args } from "./route.js";

export const PATH = "stempelwerk.api.";

const PERIOD = ["month", "first", "last"];
export const METHODS = {
	fetch_now: { verb: "POST", args: [] },
	fetch_status: { verb: "GET", args: [] },
	overview: { verb: "GET", args: ["month", "first", "last", "rule", "grouping"] },
	entries: { verb: "GET", args: ["customer", "month", "first", "last", "rule"] },
	preview: { verb: "GET", args: ["customer", "month", "first", "last", "rule", "grouping"] },
	exclude: { verb: "POST", args: ["timesheets", "reason"] },
	include: { verb: "POST", args: ["timesheets"] },
	map: { verb: "POST", args: ["kind", "kimai_id", "target"] },
	create_draft: { verb: "POST", args: ["customer", "month", "first", "last", "rule", "grouping"] },
	create_batch: { verb: "POST", args: ["month", "first", "last", "rule", "grouping"] },
	undo_batch: { verb: "POST", args: ["run"] },
	batch_status: { verb: "GET", args: ["run"] },
	batch_runs: { verb: "GET", args: [] },
	retry_batch: { verb: "POST", args: ["run"] },
	setup_status: { verb: "GET", args: [] },
	selection_total: { verb: "GET", args: ["timesheets", "rule"] },
};

// FETCH_EVENT and BATCH_EVENT of the contract.
export const EVENTS = { fetch: "stempelwerk_fetch", batch: "stempelwerk_batch" };

function unreachable() {
	return __("The server could not be reached. Try again.");
}

// The arguments of a method from the page's values ({ period, customer, rule, grouping, timesheets, … }):
// exactly the contract's names, and only those with a value. A value the page does not have is left out, and the
// contract refuses the request with the field's name instead of the page sending a guess.
export function arguments_for(name, values) {
	const method = METHODS[name];
	if (!method) throw new Error(`no method ${name} in the contract`);
	const own = values || {};
	const period = own.period ? period_args(own.period) : {};
	const args = {};
	for (const key of method.args) {
		const value = PERIOD.includes(key) ? period[key] : own[key];
		if (value === undefined || value === null || value === "") continue;
		// The contract reads a list of Timesheets as a JSON array (read_timesheets).
		args[key] = Array.isArray(value) ? JSON.stringify(value) : value;
	}
	return args;
}

// The body of a failed response as frappe.call's error callback hands it over (frappe/public/js/frappe/request.js
// at v16.61.0): for a 417, the status of frappe.throw's ValidationError, the parsed body itself (:187-197, which
// reads xhr.responseJSON or parses xhr.responseText); for a status without a handler of its own, the xhr (:351-357);
// for 403, 404, 500, 502, 504 and 508 nothing at all (:125-218), the desk having shown its own message then.
function body_of(response) {
	if (!response || typeof response !== "object") return {};
	if (response.responseJSON && typeof response.responseJSON === "object") return response.responseJSON;
	if (typeof response.responseText === "string") {
		try {
			const parsed = JSON.parse(response.responseText);
			return parsed && typeof parsed === "object" ? parsed : {};
		} catch {
			return {};
		}
	}
	return response;
}

// The stable code of a refusal and, for exclude and include, each refused Timesheet with its code: the keys the
// server adds at the top level of the error response (stempelwerk.api.refusal_codes, api_contract.REFUSAL_KEYS).
function refusal_of(body) {
	const refusal = typeof body.refusal === "string" && body.refusal ? body.refusal : null;
	const refused = body.refused && typeof body.refused === "object" ? body.refused : null;
	return { refusal, refused };
}

// The sentence of a failed request (the messages the server sent with frappe.throw, without markup), its kind and
// its refusal code.
export function error_of(response) {
	const body = body_of(response);
	const type = body.exc_type || null;
	let messages = [];
	try {
		messages = JSON.parse(body._server_messages || "[]").map((text) => {
			try {
				return JSON.parse(text).message || "";
			} catch {
				return text;
			}
		});
	} catch {
		messages = [];
	}
	const message = messages
		.filter(Boolean)
		.map((text) => String(text).replace(/<[^>]*>/g, ""))
		.join(" ");
	return { message: message || unreachable(), type, ...refusal_of(body) };
}

export function create_api(frappe) {
	// The number of the latest request of each read; an answer to an older number is stale.
	const latest = {};

	function send(name, values) {
		const method = METHODS[name];
		const reading = method.verb === "GET";
		const number = (latest[name] || 0) + 1;
		if (reading) latest[name] = number;
		return new Promise((resolve) => {
			let settled = false;
			const settle = (result) => {
				if (settled) return;
				settled = true;
				resolve(reading && latest[name] !== number ? { ok: false, stale: true } : result);
			};
			try {
				const request = frappe.call({
					method: PATH + name,
					args: arguments_for(name, values),
					type: method.verb,
					callback: (response) => settle({ ok: true, value: response.message === undefined ? null : response.message }),
					error: (response) => settle({ ok: false, error: error_of(response) }),
				});
				// frappe.call also returns a promise that rejects on an error; the error callback above has it.
				if (request && typeof request.catch === "function") request.catch(() => {});
			} catch {
				settle({ ok: false, error: { message: unreachable(), type: null } });
			}
		});
	}

	return {
		fetch_now: (values) => send("fetch_now", values),
		fetch_status: (values) => send("fetch_status", values),
		overview: (values) => send("overview", values),
		entries: (values) => send("entries", values),
		preview: (values) => send("preview", values),
		exclude: (values) => send("exclude", values),
		include: (values) => send("include", values),
		map: (values) => send("map", values),
		create_draft: (values) => send("create_draft", values),
		create_batch: (values) => send("create_batch", values),
		undo_batch: (values) => send("undo_batch", values),
		batch_status: (values) => send("batch_status", values),
		batch_runs: (values) => send("batch_runs", values),
		retry_batch: (values) => send("retry_batch", values),
		setup_status: (values) => send("setup_status", values),
		selection_total: (values) => send("selection_total", values),
		// Subscribes the handlers ({ fetch, batch }) to the realtime events; returns the function that lets go.
		subscribe(handlers) {
			const realtime = frappe.realtime;
			const pairs = Object.entries(EVENTS).filter(([kind]) => handlers[kind] && realtime);
			for (const [kind, event] of pairs) realtime.on(event, handlers[kind]);
			return () => {
				for (const [kind, event] of pairs) realtime.off(event, handlers[kind]);
			};
		},
	};
}
