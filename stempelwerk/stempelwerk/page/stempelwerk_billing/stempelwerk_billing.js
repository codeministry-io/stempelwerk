// The billing page of Stempelwerk. The desk loads this file; the interface itself is the bundle billing.bundle.js,
// built by Frappe's own build from stempelwerk/public/js/billing/, which hands the page its wrapper.
// The script runs in the global scope of the desk, so it declares no name of its own there.
// Until that bundle is built on the site, the page shows a notice instead of an empty or broken page.

frappe.pages["stempelwerk-billing"].on_page_load = function (wrapper) {
	frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Billing"),
		single_column: true,
	});

	const main = $(wrapper).find(".layout-main-section").get(0);
	const unavailable = () => {
		$(main)
			.empty()
			.append(
				$('<div class="text-muted text-center p-5">').text(
					__(
						"The billing page cannot be shown yet because its interface is not built on this site. Ask your administrator to build the assets of Stempelwerk."
					)
				)
			);
	};

	// frappe.require resolves a bundle through the manifest in frappe.boot.assets_json; a bundle missing there would
	// be fetched by its bare name and fail, so it is not asked for at all.
	const manifest = frappe.boot && frappe.boot.assets_json;
	if (manifest && !manifest["billing.bundle.js"]) {
		unavailable();
		return;
	}

	frappe
		.require("billing.bundle.js")
		.then(() => {
			const Page = window.stempelwerk && window.stempelwerk.billing && window.stempelwerk.billing.Page;
			if (!Page) {
				unavailable();
				return;
			}
			wrapper.billing = new Page({ wrapper: main, page: wrapper.page });
		})
		.catch(unavailable);
};

frappe.pages["stempelwerk-billing"].on_page_show = function (wrapper) {
	if (wrapper.billing && wrapper.billing.show) {
		wrapper.billing.show();
	}
};
