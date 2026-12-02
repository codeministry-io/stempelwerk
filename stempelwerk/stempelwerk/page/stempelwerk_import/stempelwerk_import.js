// The page "Import overview" of Stempelwerk. The desk loads this file; the interface itself is the bundle
// import.bundle.js, built by Frappe's own build from stempelwerk/public/js/import/, which gets the element to draw in
// and the page object of the desk. The filters of the overview live in the query string of the page's address, which
// the bundle reads and writes itself; this script sets no route. The menu of the page head is the bundle's too.
// The script runs in the global scope of the desk, so it declares no name of its own there.
// Until that bundle is built on the site, the page shows a notice instead of an empty or broken page.

frappe.pages["stempelwerk-import"].on_page_load = function (wrapper) {
	frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Import overview"),
		single_column: true,
	});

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

// The brand mark stands before the title. The title of a desk page is the last crumb of the trail in its title area,
// and Page.set_title takes the name of an icon to draw before it, which a later set_title without an icon keeps
// (frappe/public/js/frappe/ui/page.js:1086-1108 at v16.61.0; the crumb draws it with frappe.utils.icon, hidden from
// screen readers, frappe/public/js/frappe/ui/components/breadcrumbs.js:38-57 and frappe/public/js/frappe/utils/
// utils.js:1551-1589). The icon is the large symbol of the app's sprite (app_include_icons in hooks.py); its colour
// per theme and its size come from stempelwerk_import.css beside this file.
// It is set here and not in on_page_load, because the desk writes the trail anew right after on_page_load and
// would drop the icon (frappe/public/js/frappe/views/pageview.js:118-119); on_page_show follows on every showing
// of the page, the first included (pageview.js:122-126).
// Shown again, from a link, the sidebar or the history of the browser, the overview reads its address anew.
frappe.pages["stempelwerk-import"].on_page_show = function (wrapper) {
	wrapper.page.set_title(wrapper.page.title, "stempelwerk-lg");
	if (wrapper.overview && wrapper.overview.show) {
		wrapper.overview.show();
	}
};
