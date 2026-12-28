// Renders a component of the import overview to HTML with Vue's server renderer, outside a bench and without a
// DOM: the store is a stand-in with the state the test gives, `__` is the stand-in of setup.js. What a component
// shows in a state (roles, labels, texts, which button is pressed) can be asserted on the HTML; what it does
// on a click or a key is decided in the pure module beside it and tested there.
import { createSSRApp, h, reactive } from "vue";
import { renderToString } from "vue/server-renderer";
import { fetch_state, next_order } from "../../public/js/import/connections.js";
import { STORE_KEY } from "../../public/js/import/store.js";

const ACTIONS = [
	"change_period",
	"shift_period",
	"set_company",
	"set_customer",
	"set_state",
	"toggle_state",
	"reset_filters",
	"load_more",
	"fetch_now",
	"read_fetch",
	"refresh",
	"open_mapping",
	"close_form",
	"save_mapping",
	"request_focus",
	"set_active",
	"resume",
	"announce",
];

export function fake_store(state = {}) {
	const calls = [];
	const store = {
		calls,
		state: reactive({
			route: { period: { month: "2026-12" }, customer: null, state: "all", company: null },
			status: "ready",
			error: null,
			error_type: null,
			error_refusal: null,
			loading: false,
			overview: null,
			loaded_at: null,
			list: null,
			list_loading: false,
			list_error: null,
			loading_more: false,
			setup: null,
			setup_error: null,
			...fetch_state(),
			can_read_fetch_log: true,
			can_read_mappings: true,
			fresh: [],
			form: null,
			form_error: null,
			saving: false,
			focus_request: null,
			active_entry: null,
			announcement: "",
			...state,
		}),
	};
	// The rows stand in the order the store gives them.
	if (!state.order) store.state.order = next_order(store.state);
	for (const name of ACTIONS) store[name] = (...args) => calls.push([name, ...args]);
	return store;
}

export function render(component, { store = fake_store(), props = {}, provide = {}, slots = undefined } = {}) {
	const app = createSSRApp(slots ? { render: () => h(component, props, slots) } : component, slots ? undefined : props);
	app.config.globalProperties.__ = globalThis.__;
	app.provide(STORE_KEY, store);
	for (const [key, value] of Object.entries(provide)) app.provide(key, value);
	return renderToString(app);
}

// The text of a piece of HTML as a person reads it: tags and comments out, entities back, blanks collapsed.
export function text_of(html) {
	return html
		.replace(/<!--[\s\S]*?-->/g, "")
		.replace(/<[^>]*>/g, " ")
		.replace(/&amp;/g, "&")
		.replace(/&lt;/g, "<")
		.replace(/&gt;/g, ">")
		.replace(/&quot;/g, '"')
		.replace(/&#39;/g, "'")
		.replace(/\s+/g, " ")
		.trim();
}

// How often a piece of text is in the HTML.
export function count_of(html, piece) {
	return html.split(piece).length - 1;
}
