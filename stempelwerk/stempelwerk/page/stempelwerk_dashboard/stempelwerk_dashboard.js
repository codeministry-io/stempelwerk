// The page "Dashboard" of Stempelwerk, built like the import overview (stempelwerk_import.js): the desk loads this
// file, and the interface itself is the bundle dashboard.bundle.js, built by Frappe's own build from
// stempelwerk/public/js/dashboard/, which gets the element to draw in and the page object of the desk. The menu and
// the primary action of the page head are the bundle's too. The script runs in the global scope of the desk, so it
// declares no name of its own there. Until that bundle is built on the site, the page shows a notice instead of an
// empty or broken page.

frappe.pages["stempelwerk-dashboard"].on_page_load = function (wrapper) {
	frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Dashboard"),
		single_column: true,
	});

	const main = $(wrapper).find(".layout-main-section").get(0);
	const unavailable = () => {
		$(main)
			.empty()
			.append(
				$('<div class="text-muted text-center p-5">').text(
					__(
						"The dashboard cannot be shown yet because its interface is not built on this site. Ask your administrator to build the assets of Stempelwerk."
					)
				)
			);
	};

	// A bundle missing in the manifest would be fetched by its bare name and fail, so it is not asked for at all.
	const manifest = frappe.boot && frappe.boot.assets_json;
	if (manifest && !manifest["dashboard.bundle.js"]) {
		unavailable();
		return;
	}

	frappe
		.require("dashboard.bundle.js")
		.then(() => {
			const Page = window.stempelwerk && window.stempelwerk.dashboard && window.stempelwerk.dashboard.Page;
			if (!Page) {
				unavailable();
				return;
			}
			wrapper.dashboard = new Page({ wrapper: main, page: wrapper.page });
		})
		.catch(unavailable);
};

// The brand mark stands before the title, set here and not in on_page_load because the desk writes the trail anew
// right after on_page_load and would drop it (stempelwerk_import.js says where). Its colour per theme and its size
// come from stempelwerk_dashboard.css beside this file. Shown again, the dashboard reads its numbers anew.
frappe.pages["stempelwerk-dashboard"].on_page_show = function (wrapper) {
	wrapper.page.set_title(wrapper.page.title, "stempelwerk-lg");
	if (wrapper.dashboard && wrapper.dashboard.show) {
		wrapper.dashboard.show();
	}
};
