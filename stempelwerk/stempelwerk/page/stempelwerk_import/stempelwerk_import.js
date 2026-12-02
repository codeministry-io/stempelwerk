// The page "Import overview" of Stempelwerk. The desk loads this file; the interface itself is the bundle
// import.bundle.js, built by Frappe's own build from stempelwerk/public/js/import/, which gets the element to draw in
// and the page object of the desk. The filters of the overview live in the query string of the page's address, which
// the bundle reads and writes itself; this script never sets a route of the page.
// The script runs in the global scope of the desk, so it declares no name of its own there.
// Until that bundle is built on the site, the page shows a notice instead of an empty or broken page.

frappe.pages["stempelwerk-import"].on_page_load = function (wrapper) {
	frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Import overview"),
		single_column: true,
	});

	// The menu of the page head leads to what stands behind the overview, for those who may read it.
	if (frappe.model.can_read("Kimai Fetch Log")) {
		wrapper.page.add_menu_item(__("Kimai Fetch Log"), () => frappe.set_route("List", "Kimai Fetch Log"));
	}
	if (frappe.model.can_read("Stempelwerk Settings")) {
		wrapper.page.add_menu_item(__("Stempelwerk Settings"), () =>
			frappe.set_route("Form", "Stempelwerk Settings")
		);
	}

	const main = $(wrapper).find(".layout-main-section").get(0);
	const unavailable = () => {
		$(main)
			.empty()
			.append(
				$('<div class="text-muted text-center p-5">').text(
					__(
						"The import overview cannot be shown yet because its interface is not built on this site. Ask your administrator to build the assets of Stempelwerk."
					)
				)
			);
	};

	// frappe.require resolves a bundle through the manifest in frappe.boot.assets_json; a bundle missing there would
	// be fetched by its bare name and fail, so it is not asked for at all.
	const manifest = frappe.boot && frappe.boot.assets_json;
	if (manifest && !manifest["import.bundle.js"]) {
		unavailable();
		return;
	}

	frappe
		.require("import.bundle.js")
		.then(() => {
			const Page = window.stempelwerk && window.stempelwerk.import && window.stempelwerk.import.Page;
			if (!Page) {
				unavailable();
				return;
			}
			wrapper.overview = new Page({ wrapper: main, page: wrapper.page });
		})
		.catch(unavailable);
};

// Shown again, from a link, the sidebar or the history of the browser, the overview reads its address anew.
frappe.pages["stempelwerk-import"].on_page_show = function (wrapper) {
	if (wrapper.overview && wrapper.overview.show) {
		wrapper.overview.show();
	}
};
