// The entry of the dashboard, built by Frappe's own build like that of the import overview (import.bundle.js). The
// page script loads this file with frappe.require("dashboard.bundle.js") and then calls
// `new window.stempelwerk.dashboard.Page({ wrapper, page })`, and `show()` whenever the page is shown again. The
// dashboard has no address of its own beyond its path, so it writes no route.

import { createApp, reactive } from "vue";
import { create_api } from "../import/api.js";
import Dashboard from "./Dashboard.vue";
import { today_of } from "./dashboard.js";
import { PAGE_KEY, STORE_KEY, create_apis, create_store } from "./store.js";

class DashboardPage {
	constructor({ wrapper, page }) {
		if (page && typeof page.set_title === "function") page.set_title(__("Dashboard"));

		const apis = create_apis(() => create_api(frappe));
		this.store = create_store({
			reactive,
			apis,
			today: () => today_of(frappe),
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

		this.unsubscribe = apis.state.subscribe({ fetch: (payload) => this.store.on_fetch(payload) });
		this.store.start();
	}

	// The page is shown again, from the import overview, the sidebar or the browser's history: what it shows may be old.
	show() {
		this.store.resume();
	}

	// Lets go of everything the page holds outside its element, then the app itself.
	destroy() {
		this.unsubscribe();
		this.store.stop();
		this.app.unmount();
	}
}

window.stempelwerk = window.stempelwerk || {};
window.stempelwerk.dashboard = window.stempelwerk.dashboard || {};
window.stempelwerk.dashboard.Page = DashboardPage;

export default DashboardPage;
