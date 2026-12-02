// The stand-in server of the billing harness: answers each method of the contract (api.js, METHODS) from the
// invented example data in fixtures.json, which stempelwerk/tests/billing_fixtures.py builds with the app's own
// serialisers. The scenarios (`?scenario=`) choose which answers the page gets.
//
// What the stand-in computes itself, it computes in the shape of the data and says so here: excluding and taking back
// moves entries between "entries" and "left_out" of the entries and preview answers, but the amounts and the
// overview stay those of the data; mapping the project "Neubau Halle 3" and creating drafts switch to the states of
// the example that billing_fixtures.py built for them ("mapped", "drafted", "batched").
import data from "./fixtures.json" with { type: "json" };
import { UNASSIGNED } from "../../public/js/billing/route.js";

export const DATA = data;
// The page's own reserved value (" unassigned"), not its spelling in a URL ("+unassigned"): index.html sets it
// through URLSearchParams, which writes the space as "+" itself, whereas "+unassigned" set there would arrive as a
// literal plus and open a customer of that name.
export { UNASSIGNED };

// Each scenario: the setup status, the last fetch, the world of the overview, the billing run's answer, the
// customer the URL opens, and the methods that fail or never answer.
export const SCENARIOS = {
	ready: {},
	loading: { pending: ["overview"] },
	empty: { world: "empty", fetch: "success" },
	not_set_up: { setup: "not_set_up", world: "empty", fetch: null },
	// A failing page opened from a link or reloaded names its month; the loading scenario keeps a URL without one.
	error: { period: "2026-11", fail: { overview: "server" } },
	forbidden: { fail: { overview: "forbidden", setup_status: "forbidden", fetch_status: "forbidden" } },
	unassigned: { customer: UNASSIGNED },
	batch_running: { batch: "running", action: "batch" },
	batch_errors: { batch: "finished_with_errors", action: "batch" },
	draft_created: { customer: "Beispiel Maschinenbau GmbH", action: "draft" },
	// The ready scenario opens the first ready customer; this one opens the customer whose list holds a stale entry
	// of each kind beside an excluded one, so the screenshots show those rows and the line under the totals.
	stale_entries: { customer: "Muster Logistik AG" },
};

const ERRORS = {
	server: { exc_type: "ValidationError", message: "Die Übersicht konnte nicht berechnet werden: der Server ist überlastet." },
	forbidden: { exc_type: "PermissionError", message: "Sie dürfen keine Timesheets lesen." },
	failure: { exc_type: "ValidationError", message: "Der Server hat die Anfrage abgelehnt." },
};

function clock(seconds) {
	const minutes = Math.round(seconds / 60);
	return `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, "0")}`;
}

function clone(value) {
	return JSON.parse(JSON.stringify(value));
}

export function create_server(name, { fail = [] } = {}) {
	const scenario = SCENARIOS[name];
	if (!scenario) throw new Error(`no scenario ${name}; known: ${Object.keys(SCENARIOS).join(", ")}`);
	const failing = { ...(scenario.fail || {}) };
	for (const method of fail) failing[method] = "failure";

	// What the person changed in this page's life; nothing is kept beyond it.
	const changes = {
		excluded: new Map(),
		included: new Set(),
		mapped: false,
		drafted: new Set(),
		batched: false,
		fetch: scenario.fetch === undefined ? "partial" : scenario.fetch,
	};

	function world() {
		if (scenario.world) return scenario.world;
		if (changes.batched) return "batched";
		if (changes.mapped) return "mapped";
		if (changes.drafted.has("Beispiel Maschinenbau GmbH")) return "drafted";
		return "base";
	}

	function preview_of(customer, rule, grouping) {
		if (customer === UNASSIGNED || customer === undefined) return data.unassigned[rule][grouping];
		const variants = data.previews[customer];
		const done = changes.drafted.has(customer) || (changes.batched && customer !== "Nordlicht Medien KG");
		if (!variants || done || world() === "empty") {
			if (!(customer in variants_or_quiet())) throw new Error(`the example data has no customer ${customer}`);
			return data.nothing_open[rule][grouping];
		}
		const variant = changes.mapped && variants.mapped ? variants.mapped : variants.base;
		return variant[rule][grouping];
	}

	function variants_or_quiet() {
		const names = {};
		for (const row of data.overview.base["15"].customers) names[row.customer] = true;
		return names;
	}

	// The person's exclusions and takings back, applied to the entries of an answer.
	function overlay(answer) {
		const result = clone(answer);
		const moved_out = result.entries.filter((value) => changes.excluded.has(value.reference));
		const moved_in = result.left_out.filter((value) => changes.included.has(value.reference) && value.reason === "excluded");
		result.entries = result.entries.filter((value) => !changes.excluded.has(value.reference));
		result.left_out = result.left_out.filter((value) => !moved_in.includes(value));
		for (const value of moved_out) {
			const { amount, ...rest } = value;
			result.left_out.push({ ...rest, state: "Excluded", reason: "excluded", missing: [], missing_parts: [], exclusion_reason: changes.excluded.get(value.reference) });
		}
		for (const value of moved_in) {
			const { state, reason, missing, missing_parts, exclusion_reason, ...rest } = value;
			const amount = (Number(rest.rate || 0) * rest.duration.billed) / 3600;
			result.entries.push({ ...rest, amount: amount.toFixed(2) });
		}
		result.entries.sort((a, b) => a.begin.localeCompare(b.begin));
		result.left_out.sort((a, b) => a.begin.localeCompare(b.begin));
		const reasons = {};
		for (const value of result.left_out) reasons[value.reason] = (reasons[value.reason] || 0) + 1;
		result.counts = { ...result.counts, billed: result.entries.length, left_out: result.left_out.length };
		for (const reason of ["unmapped", "excluded", "zero_duration", "no_rate"]) result.counts[reason] = reasons[reason] || 0;
		return result;
	}

	function every_entry() {
		const all = [];
		for (const variants of Object.values(data.previews)) {
			for (const variant of Object.values(variants)) all.push(...variant["15"].project.entries, ...variant["15"].project.left_out);
		}
		all.push(...data.unassigned["15"].project.left_out);
		return all;
	}

	function names_of(args) {
		return JSON.parse(args.timesheets || "[]");
	}

	const period = () => data.period;
	const methods = {
		setup_status: () => data.setup_status[scenario.setup || "ready"],
		fetch_status: () => (changes.fetch ? data.fetch_status[changes.fetch] : { last_run: null }),
		fetch_now: () => data.fetch_now,
		overview: (args) => ({ period: period(), ...clone(data.overview[world()][args.rule || "15"]), currency: data.currency }),
		entries: (args) => {
			const customer = args.customer || UNASSIGNED;
			const answer = overlay(preview_of(customer, args.rule || "15", "project"));
			return {
				period: period(),
				customer: customer === UNASSIGNED ? null : customer,
				rule: args.rule || "15",
				entries: answer.entries,
				left_out: answer.left_out,
				missing_values: answer.missing_values,
				counts: answer.counts,
				currency: data.currency,
			};
		},
		preview: (args) => ({ period: period(), customer: args.customer, ...overlay(preview_of(args.customer, args.rule || "15", args.grouping || "project")), currency: data.currency }),
		exclude: (args) => {
			const names = names_of(args);
			for (const value of names) {
				changes.excluded.set(value, args.reason);
				changes.included.delete(value);
			}
			return { timesheets: names.map((value) => ({ name: value, state: "Excluded", exclusion_reason: args.reason })) };
		},
		include: (args) => {
			const names = names_of(args);
			for (const value of names) {
				changes.excluded.delete(value);
				changes.included.add(value);
			}
			return { timesheets: names.map((value) => ({ name: value, state: "Ready", exclusion_reason: null })) };
		},
		map: (args) => {
			if (String(args.kimai_id) === "4711") changes.mapped = true;
			return data.map;
		},
		create_draft: (args) => {
			changes.drafted.add(args.customer);
			return data.create_draft;
		},
		create_batch: () => data.create_batch,
		batch_status: () => {
			const status = data.batch_status[scenario.batch || "finished"];
			if (status.run.state !== "Running") changes.batched = true;
			return status;
		},
		batch_runs: () => data.batch_runs,
		retry_batch: () => data.create_batch,
		undo_batch: () => {
			changes.batched = false;
			return data.undo_batch;
		},
		selection_total: (args) => {
			const names = new Set(names_of(args));
			const chosen = every_entry().filter((value) => names.has(value.reference));
			const recorded = chosen.reduce((sum, value) => sum + value.duration.recorded, 0);
			const billed = chosen.reduce((sum, value) => sum + value.duration.billed, 0);
			return { entries: chosen.length, recorded_seconds: recorded, billed_seconds: billed, recorded_text: clock(recorded), billed_text: clock(billed) };
		},
	};

	return {
		scenario,
		// The answer of a method: { message } or { error } in the body frappe.call hands its error callback, or
		// null for a method that never answers in this scenario.
		answer(method, args) {
			const name = method.replace(/^stempelwerk\.api\./, "");
			if (!methods[name]) throw new Error(`the stand-in server does not know the method ${method}`);
			if ((scenario.pending || []).includes(name)) return null;
			if (failing[name]) {
				const error = ERRORS[failing[name]];
				return { error: { exc_type: error.exc_type, _server_messages: JSON.stringify([JSON.stringify({ message: error.message })]) } };
			}
			return { message: methods[name](args || {}) };
		},
		// After fetch_now, the fetch finishes and its event carries the new status.
		finish_fetch() {
			changes.fetch = "success";
			return data.fetch_status.success;
		},
	};
}
