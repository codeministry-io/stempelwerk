// The entry of the dashboard, built by Frappe's own build like that of the import overview (import.bundle.js). The
// page script loads this file with frappe.require("dashboard.bundle.js") and then calls
// `new window.stempelwerk.dashboard.Page({ wrapper, page })`, and `show()` whenever the page is shown again. The
// address of the dashboard holds the chosen company alone; it is written and read as that of the import overview, whose
// bundle says why its keys are taken out of the desk's route options.

import { createApp, reactive } from "vue";
import { create_api } from "../import/api.js";
import { forget_route_options } from "../import/route.js";
import Dashboard from "./Dashboard.vue";
import { today_of } from "./dashboard.js";
import { PAGE_KEY, STORE_KEY, create_apis, create_store } from "./store.js";

class DashboardPage {
	constructor({ wrapper, page }) {
		if (page && typeof page.set_title === "function") page.set_title(__("Dashboard"));

		this.path = window.location.pathname;
		const apis = create_apis(() => create_api(frappe));
		this.store = create_store({
			reactive,
			apis,
			today: () => today_of(frappe),
			write_route: (query) => this.write_route(query),
			// The desk answers from the rights it loaded with the session (frappe/public/js/frappe/model/model.js:346-360 at
			// v16.61.0).
			can_read: (doctype) => frappe.model.can_read(doctype),
			can_create: (doctype) => frappe.model.can_create(doctype),
		});

		this.app = createApp(Dashboard);
		// The desk's helper puts `__` and `frappe` on the app's templates (frappe/public/js/libs.bundle.js).
		if (typeof window.SetVueGlobals === "function") window.SetVueGlobals(this.app);
		else this.app.config.globalProperties.__ = window.__;
		this.app.provide(STORE_KEY, this.store);
		this.app.provide(PAGE_KEY, page || null);
		this.app.mount(wrapper);

		this.on_popstate = () => {
			if (window.location.pathname !== this.path) return;
			this.forget_route_options();
			this.store.apply_query(window.location.search);
		};
		window.addEventListener("popstate", this.on_popstate);
		this.unsubscribe = apis.state.subscribe({ fetch: (payload) => this.store.on_fetch(payload) });
		this.forget_route_options();
		this.store.start(window.location.search);
	}

	forget_route_options() {
		forget_route_options(frappe.route_options, window.location.search);
	}

	// Choosing a company changes the same view, so it is no step the back button should undo.
	write_route(query) {
		const url = `${window.location.pathname}${query ? `?${query}` : ""}${window.location.hash}`;
		window.history.replaceState(window.history.state, "", url);
	}

	// The page is shown again, from the import overview, the sidebar or the browser's history: what it shows may be old.
	show() {
		this.path = window.location.pathname;
		this.forget_route_options();
		this.store.resume(window.location.search);
	}

	// Lets go of everything the page holds outside its element, then the app itself.
	destroy() {
		window.removeEventListener("popstate", this.on_popstate);
		this.unsubscribe();
		this.store.stop();
		this.app.unmount();
	}
}

window.stempelwerk = window.stempelwerk || {};
window.stempelwerk.dashboard = window.stempelwerk.dashboard || {};
window.stempelwerk.dashboard.Page = DashboardPage;

export default DashboardPage;
