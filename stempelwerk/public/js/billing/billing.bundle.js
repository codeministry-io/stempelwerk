// The entry of the billing page, built by Frappe's own build (`bench build`): every `*.bundle.js` under
// public/js is an entry, and `vue` resolves to the copy in Frappe's node_modules, which the build puts on its
// node paths (frappe/esbuild/esbuild.js at v16.61.0). The page script loads this file with
// frappe.require("billing.bundle.js") and then calls `new window.stempelwerk.billing.Page({ wrapper, page })`,
// and `show()` whenever the page is shown again.
//
// The route lives in the query string of the page's own path. The page writes it with history.pushState or
// replaceState and never through frappe.set_route, which would render the page anew; it reads it again on the
// browser's back and forward (popstate) and when the page is shown again.

import { createApp, reactive } from "vue";
import Billing from "./Billing.vue";
import { create_api } from "./api.js";
import { create_settings } from "./settings.js";
import { PAGE_KEY } from "./keyboard.js";
import { STORE_KEY, create_store } from "./store.js";

class BillingPage {
	constructor({ wrapper, page }) {
		this.page = page;
		this.path = window.location.pathname;
		if (page && typeof page.set_title === "function") page.set_title(__("Billing"));

		this.api = create_api(frappe);
		this.store = create_store({
			reactive,
			api: this.api,
			settings: create_settings(frappe),
			write_route: (query, mode) => this.write_route(query, mode),
		});

		this.app = createApp(Billing);
		// The desk's helper puts `__` and `frappe` on the app's templates (frappe/public/js/libs.bundle.js).
		if (typeof window.SetVueGlobals === "function") window.SetVueGlobals(this.app);
		else this.app.config.globalProperties.__ = window.__;
		this.app.provide(STORE_KEY, this.store);
		this.app.provide(PAGE_KEY, page || null);
		this.app.mount(wrapper);

		this.on_popstate = () => {
			if (window.location.pathname === this.path) this.store.apply_query(window.location.search);
		};
		window.addEventListener("popstate", this.on_popstate);
		this.unsubscribe = this.api.subscribe({
			fetch: (payload) => this.store.on_fetch(payload),
			batch: (payload) => this.store.on_batch(payload),
		});
		this.store.start(window.location.search);
	}

	// The page is shown again, from a link, the sidebar or the browser's history: its URL is the truth.
	show() {
		this.path = window.location.pathname;
		this.store.apply_query(window.location.search);
	}

	write_route(query, mode) {
		const url = `${window.location.pathname}${query ? `?${query}` : ""}${window.location.hash}`;
		if (mode === "push") window.history.pushState(window.history.state, "", url);
		else window.history.replaceState(window.history.state, "", url);
	}

	// Lets go of everything the page holds outside its element, then the app itself.
	destroy() {
		window.removeEventListener("popstate", this.on_popstate);
		this.unsubscribe();
		this.app.unmount();
	}
}

window.stempelwerk = window.stempelwerk || {};
window.stempelwerk.billing = window.stempelwerk.billing || {};
window.stempelwerk.billing.Page = BillingPage;

export default BillingPage;
