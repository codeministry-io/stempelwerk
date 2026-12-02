// The target field searches the DocType named in target_doctype, so the form fills it as soon as the kind is
// chosen. The server derives the same value on save and never keeps what the form sends
// (stempelwerk.mapping.rules.TARGET_DOCTYPES); this copy only lets the search work before the first save.
const TARGET_DOCTYPES = {
	Customer: "Customer",
	Project: "Project",
	Activity: "Activity Type",
	User: "Employee",
};

frappe.ui.form.on("Kimai Mapping", {
	kind(frm) {
		const doctype = TARGET_DOCTYPES[frm.doc.kind] || "";
		if (frm.doc.target_doctype !== doctype) {
			frm.set_value("target_doctype", doctype);
			// A target picked for another kind is a record of another DocType.
			frm.set_value("target", "");
		}
	},
});
