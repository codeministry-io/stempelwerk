// Renders a component of the billing page to HTML with Vue's server renderer, outside a bench and without a DOM:
// the store is a stand-in with the state the test gives, `__` is the stand-in of setup.js. What a component
// shows in a state (roles, labels, texts, which button is disabled) can be asserted on the HTML; what it does
// on a click or a key is decided in the pure module beside it and tested there.
import { createSSRApp, reactive } from "vue";
import { renderToString } from "vue/server-renderer";
import { STORE_KEY } from "../../public/js/billing/store.js";

const ACTIONS = ["select_customer", "change_period", "shift_period", "set_filter", "fetch_now", "refresh", "announce"];

export function fake_store(state = {}) {
	const calls = [];
	const store = {
		calls,
		state: reactive({
			route: { period: { month: "2026-11" }, customer: null, tab: "entries", filter: "all", rule: "none", grouping: "project" },
			status: "ready",
			loading: false,
			overview: null,
			fetch: null,
			fetch_error: null,
			fetching: false,
			announcement: "",
			...state,
		}),
	};
	for (const name of ACTIONS) store[name] = (...args) => calls.push([name, ...args]);
	return store;
}

export function render(component, { store = fake_store(), props = {}, provide = {} } = {}) {
	const app = createSSRApp(component, props);
	app.config.globalProperties.__ = globalThis.__;
	app.provide(STORE_KEY, store);
	for (const [key, value] of Object.entries(provide)) app.provide(key, value);
	return renderToString(app);
}
