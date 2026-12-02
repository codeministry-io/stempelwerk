// The connection check asks Kimai with the saved settings (check_connection in stempelwerk_settings.py).
const CHECK_CONNECTION =
	"stempelwerk.stempelwerk.doctype.stempelwerk_settings.stempelwerk_settings.check_connection";

frappe.ui.form.on("Stempelwerk Settings", {
	refresh(frm) {
		// The server refuses everyone who may not edit the settings; the button is hidden from them as well.
		if (!frm.perm[0]?.write) return;
		frm.add_custom_button(__("Check Connection"), () => check_connection(frm));
	},
});

function check_connection(frm) {
	// The server checks what is saved, so the result would not speak about unsaved changes.
	if (frm.is_dirty() || frm.is_new()) {
		frappe.confirm(
			__("The check uses the saved Kimai address and API token. Save your changes and check the connection?"),
			() => frm.save().then(() => ask_kimai())
		);
		return;
	}
	ask_kimai();
}

function ask_kimai() {
	// A refusal comes back as an error, which frappe.call shows as a red message with its title.
	frappe.call({
		method: CHECK_CONNECTION,
		freeze: true,
		freeze_message: __("Checking the connection to Kimai …"),
		callback: (r) => {
			if (!r.message) return;
			// A dialog, not a passing alert: the answer names Kimai permissions to grant, which a person reads and
			// acts on. Green only when the token is known to read every user's entries.
			frappe.msgprint({
				title: __("Connection to Kimai"),
				message: r.message.message,
				indicator: r.message.all_entries === "yes" ? "green" : "orange",
			});
		},
	});
}
