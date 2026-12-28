// The fetches of the connections as both stores follow them: asking for one, taking what the server says about them,
// from its answers and from the realtime event, and reading their state again while one is under way. It changes the
// part of the store's state that connections.js names (fetch_state) and tells the store when a fetch has ended.
//
// The result of a fetch comes as a realtime event, which may never arrive: the socket is down, or the browser let the
// tab sleep through it. So while a fetch is under way the state is read again every FETCH_POLL_EVERY milliseconds, one
// request at a time. A read that fails is tried again with the next tick; after FETCH_POLL_FAILURES failures in a row
// the reading ends and the failure is shown, as a state that could not be read (`fetch_read_error`).

import { any_under_way, choice_under_way, is_under_way, next_order } from "./connections.js";

export const FETCH_POLL_EVERY = 5000;
export const FETCH_POLL_FAILURES = 12;

function busy(item) {
	return Boolean(item.running || item.queued);
}

// `on_result` takes the items (fetch_status of the contract) of the fetches that ended, or [] for an event that names
// none; `on_lost` the reason why a fetch under way can no longer be followed.
export function follow_fetches({ state, api, every, stop_every, announce, on_result, on_lost }) {
	// The interval, a read of it that is on its way, and how many of them failed in a row.
	let poll = null;
	let polling = false;
	let failures = 0;
	// Counts the fetches asked for here and the events taken: an answer about the state that was asked for before the
	// latest of them knows nothing of it. And how many of the fetches the server has not answered yet.
	let turns = 0;
	let unanswered = 0;
	// The companies whose fetch was under way when the reading gave up: how it ended is not known, and its result is
	// still to be taken.
	let lost = [];
	// Counts how often the page went: an answer that comes after it starts nothing.
	let stops = 0;

	// Brings what follows from the state in step with it: whether a fetch is under way, the interval and the order.
	function settle() {
		const under_way = any_under_way(state);
		state.fetching = choice_under_way(state);
		state.order = next_order(state);
		if (under_way && poll === null) {
			failures = 0;
			poll = every(check, FETCH_POLL_EVERY);
		} else if (!under_way && poll !== null) {
			stop_every(poll);
			poll = null;
		}
	}

	function known(company) {
		return (state.connections || []).find((connection) => connection.company === company);
	}

	// A key an item lacks leaves what is known of its connection.
	function take_all(items) {
		state.connections = items.map((item) => ({ ...known(item.company), ...item }));
	}

	// What an item says ends the fetch asked for here and the failure of the one before.
	function clear(company) {
		state.asked = state.asked.filter((asked) => asked !== company);
		if (state.fetch_error_company === null || state.fetch_error_company === company) {
			state.fetch_error = null;
			state.fetch_error_company = null;
		}
		lost = lost.filter((each) => each !== company);
	}

	// No fetch counts as under way any more, whatever became of it.
	function let_go() {
		state.asked = [];
		state.connections = state.connections && state.connections.map((one) => ({ ...one, running: false, queued: false }));
	}

	function items_of(answer) {
		return (answer.value && answer.value.connections) || [];
	}

	// Takes an answer about every connection as the whole truth.
	function take_answer(items) {
		take_all(items);
		state.asked = [];
		state.fetch_error = null;
		state.fetch_error_company = null;
		state.fetch_read_error = null;
		lost = [];
		settle();
	}

	// One tick of the interval. A fetch that still runs or waits is left alone; one that is over is taken as its event
	// would be. An answer the event or a click has overtaken changes nothing.
	async function check() {
		if (polling || unanswered || !any_under_way(state)) return;
		polling = true;
		const before = turns;
		const answer = await api.fetch_status();
		polling = false;
		if (!any_under_way(state) || answer.stale || turns !== before) return;
		if (!answer.ok) {
			failures += 1;
			if (failures < FETCH_POLL_FAILURES) return;
			lost = (state.connections || []).filter(({ company }) => is_under_way(state, company)).map(({ company }) => company);
			lost.push(...state.asked.filter((company) => !lost.includes(company)));
			let_go();
			state.fetch_read_error = answer.error.message;
			settle();
			on_lost(answer.error.message);
			return;
		}
		failures = 0;
		const items = items_of(answer);
		const ended = items.filter((item) => is_under_way(state, item.company) && !busy(item));
		// A connection that is gone has no fetch to wait for.
		state.asked = state.asked.filter((company) => items.some((item) => item.company === company && busy(item)));
		take_all(items);
		for (const { company } of ended) clear(company);
		settle();
		if (ended.length) await on_result(ended);
	}

	return {
		settle,

		// Reads the state of every connection. With `result`, the retry of a person, a fetch whose reading gave up and
		// that is over by now is taken with its result. Without it the caller reads what depends on it.
		async read({ result = false } = {}) {
			const before = turns;
			const page = stops;
			const runs = new Map((state.connections || []).map((one) => [one.company, one.last_run]));
			const answer = await api.fetch_status();
			if (page !== stops || answer.stale) return;
			// Asked for before the latest click or event: it says nothing about that fetch, but still names the last run,
			// unless an event has named one since.
			if (turns !== before || unanswered) {
				if (!answer.ok) return;
				take_all(
					items_of(answer).map((item) => {
						const now = known(item.company);
						if (!now) return { ...item, running: false, queued: false };
						return now.last_run === runs.get(item.company) ? { ...item, running: now.running, queued: now.queued } : now;
					})
				);
				settle();
				return;
			}
			if (!answer.ok) {
				state.fetch_read_error = answer.error.message;
				return;
			}
			const items = items_of(answer);
			const ended = result ? items.filter((item) => lost.includes(item.company) && !busy(item)) : [];
			take_answer(items);
			if (ended.length) await on_result(ended);
		},

		// Asks for a fetch: of `company`, else of the chosen one, else of all the user may fetch. Its result follows as
		// the realtime event; until then it counts as running, whether this call queued it or one ran already.
		async fetch_now(company = state.route.company) {
			if (company ? is_under_way(state, company) : any_under_way(state)) return false;
			const page = stops;
			turns += 1;
			unanswered += 1;
			state.asked = [...state.asked, company];
			state.fetch_error = null;
			state.fetch_error_company = null;
			settle();
			// Takes the place of what was said about the fetch before.
			announce(__("Fetching from Kimai…"));
			const answer = await api.fetch_now({ company });
			unanswered -= 1;
			if (page !== stops) return answer.ok;
			const others = state.asked.filter((asked) => asked !== company);
			if (!answer.ok) {
				state.asked = others;
				state.fetch_error = answer.error.message;
				state.fetch_error_company = company;
				settle();
				announce(answer.error.message);
				return false;
			}
			// The result of an earlier fetch may have arrived meanwhile; this one is still to come.
			const queued = items_of(answer).map((item) => item.company);
			state.asked = [...others, ...queued.filter((each) => !others.includes(each))];
			settle();
			return true;
		},

		// The realtime event of a fetch that ended, one item. `queued` in it says that another still waits. The server
		// sends it only to users who may see its company, so one the page does not know yet is a new connection.
		async take_event(item) {
			turns += 1;
			state.fetch_read_error = null;
			if (item && item.company) {
				const before = known(item.company);
				const next = { ...before, running: false, queued: false, ...item };
				state.connections = before
					? state.connections.map((one) => (one === before ? next : one))
					: [...(state.connections || []), next];
				clear(item.company);
			} else {
				state.asked = [];
			}
			settle();
			const chosen = state.route.company;
			if (item && item.company && chosen && chosen !== item.company) return;
			await on_result(item && item.company ? [item] : []);
		},

		// The page goes: nothing keeps running.
		stop() {
			turns += 1;
			stops += 1;
			let_go();
			settle();
		},
	};
}
