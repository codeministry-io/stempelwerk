// The entry of the import overview, built by Frappe's own build (`bench build`): every `*.bundle.js` under
// public/js is an entry, and `vue` resolves to the copy in Frappe's node_modules, which the build puts on its
// node paths (frappe/esbuild/esbuild.js at v16.61.0). The page script loads this file with
// frappe.require("import.bundle.js") and then calls `new window.stempelwerk.import.Page({ wrapper, page })`,
// and `show()` whenever the page is shown again.
//
// The route lives in the query string of the page's own path. The page writes it with history.pushState or
// replaceState and never through frappe.set_route, which would render the page anew; it reads it again on the
// browser's back and forward (popstate) and when the page is shown again. Each time it reads its address it takes its
// keys out of frappe.route_options, where the desk's router has copied them (forget_route_options in route.js).

import { createApp, reactive } from "vue";
import Import from "./Import.vue";
import { create_api } from "./api.js";
import { PAGE_KEY } from "./keyboard.js";
import { default_period, forget_route_options } from "./route.js";
import { STORE_KEY, create_store } from "./store.js";

export { PAGE_KEY };

class ImportPage {
	constructor({ wrapper, page }) {
		this.page = page;
		this.path = window.location.pathname;
		if (page && typeof page.set_title === "function") page.set_title(__("Import overview"));

		this.api = create_api(frappe);
		this.store = create_store({
			reactive,
			api: this.api,
			default_period: () => default_period(frappe),
			write_route: (query, mode) => this.write_route(query, mode),
			// The desk answers from the rights it loaded with the session (frappe.boot.user.can_read,
			// frappe/public/js/frappe/model/model.js:356-360 at v16.61.0).
			can_read: (doctype) => frappe.model.can_read(doctype),
		});

		this.app = createApp(Import);
		// The desk's helper puts `__` and `frappe` on the app's templates (frappe/public/js/libs.bundle.js).
		if (typeof window.SetVueGlobals === "function") window.SetVueGlobals(this.app);
		else this.app.config.globalProperties.__ = window.__;
		this.app.provide(STORE_KEY, this.store);
		this.app.provide(PAGE_KEY, page || null);
		this.app.mount(wrapper);

		// The desk's router hears popstate first, as it listened first, and copies the address into the route options
		// before its first await (router.js:18-22, 172-199 and 210-217 at v16.61.0), so they are taken out here as well.
		this.on_popstate = () => {
			if (window.location.pathname !== this.path) return;
			this.forget_route_options();
			this.store.apply_query(window.location.search);
		};
		window.addEventListener("popstate", this.on_popstate);
		this.unsubscribe = this.api.subscribe({ fetch: (payload) => this.store.on_fetch(payload) });
		this.forget_route_options();
		this.store.start(window.location.search);
	}

	// The filters of the overview are no filters of the next list of the desk.
	forget_route_options() {
		forget_route_options(frappe.route_options, window.location.search);
	}

	// The page is shown again, from a Timesheet, a link, the sidebar or the browser's history: its URL is the
	// truth, and the entry that held the focus takes it back.
	show() {
		this.path = window.location.pathname;
		this.forget_route_options();
		this.store.resume(window.location.search);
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
		this.store.stop();
		this.app.unmount();
	}
}

window.stempelwerk = window.stempelwerk || {};
window.stempelwerk.import = window.stempelwerk.import || {};
window.stempelwerk.import.Page = ImportPage;

export default ImportPage;
