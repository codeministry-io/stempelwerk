// The list of the connections, one per company: how each stands as a coloured pill with a text, and the way to the
// page about the app. Each label is written out in its own call, so the translation guard and Frappe's extraction
// both see it.
frappe.listview_settings["Kimai Connection"] = {
	add_fields: ["enabled", "last_fetch", "last_outcome"],
	// The document is named like its company, so its name needs no column of its own.
	hide_name_column: true,

	get_indicator(doc) {
		if (!doc.enabled) return [__("Fetching off"), "gray", "enabled,=,0"];
		if (doc.last_outcome === "Failed") return [__("Failed"), "red", "last_outcome,=,Failed|enabled,=,1"];
		if (doc.last_outcome === "Partial") return [__("Partial"), "orange", "last_outcome,=,Partial|enabled,=,1"];
		if (!doc.last_fetch) return [__("Not fetched yet"), "gray", "last_fetch,is,not set|enabled,=,1"];
		return [__("Fetched"), "green", "last_outcome,=,Success|enabled,=,1"];
	},

	formatters: {
		// The box of the desk has no text of its own, and on a phone no heading stands above it.
		enabled: (value) => (value ? __("Fetching on") : __("Fetching off")),
	},

	onload(list) {
		// A phone shows two columns below the company, the third and the fourth of the list (get_mobile_columns in
		// frappe/public/js/frappe/list/list_view.js at v16.68.0), and the order of the columns is that of the form,
		// where the last fetch stands below the address. The desk has made the columns by now and drawn none yet. An
		// order the user saved is theirs.
		if (!list.list_view_settings?.fields) {
			const at = (fieldname) => list.columns.findIndex((column) => column.df?.fieldname === fieldname);
			if (at("kimai_url") >= 0 && at("last_fetch") > at("kimai_url")) {
				const [last_fetch] = list.columns.splice(at("last_fetch"), 1);
				list.columns.splice(at("kimai_url"), 0, last_fetch);
			}
		}
		list.page.add_menu_item(__("About Stempelwerk"), () => frappe.set_route("stempelwerk-about"));
	},
};
