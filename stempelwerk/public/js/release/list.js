// The actions "Release for Kimai" and "Withdraw release" in the menu "Actions" of the lists of Customer, Project and
// Activity Type, for the rows that are ticked. release.js, attached before this file, holds the dialog.
//
// ERPNext assigns the settings of a list as a whole when the DocType is loaded, and the scripts of the apps run after
// that in the order the apps were installed (add_code in frappe/desk/form/meta.py at v16.68.0). So the settings are
// extended where they stand: an `onload` that is there runs first. The file runs for each of the three DocTypes, and
// settings it extended before are left alone; those of a DocType not loaded yet are assigned anew by ERPNext and
// extended when that DocType is loaded.
(() => {
	const release = window.stempelwerk.release;
	for (const doctype of release.TYPES) extend(doctype);

	function extend(doctype) {
		const settings = (frappe.listview_settings[doctype] = frappe.listview_settings[doctype] || {});
		if (settings.stempelwerk_release) return;
		settings.stempelwerk_release = true;
		const onload = settings.onload;
		settings.onload = function (list) {
			const result = onload ? onload.call(this, list) : undefined;
			add_actions(doctype, list);
			return result;
		};
	}

	function add_actions(doctype, list) {
		if (!release.allowed() || !frappe.model.can_write(doctype)) return;
		for (const withdraw of [false, true]) {
			list.page.add_actions_menu_item(release.action_label(withdraw), () => {
				release.open({
					withdraw,
					record_type: doctype,
					records: list.get_checked_items(true),
					on_done: () => {
						list.clear_checked_items();
						list.refresh();
					},
				});
			});
		}
	}
})();
