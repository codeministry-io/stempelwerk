// The one place the mapping form touches a control of the desk: a Link control made with
// frappe.ui.form.make_control (frappe/public/js/frappe/form/controls/link.js at v16.61.0), which searches the
// DocType it links to and hands back the name of the chosen document. The form gets this function by inject, so it
// renders outside the desk with a stand-in, and the adapter itself is tested with a stand-in desk.

export const LINK_CONTROL_KEY = "stempelwerk.import.link_control";

// Makes the control in `parent` and returns { get, set, focus, destroy }, or null outside the desk.
export function create_link_control(parent, { label, fieldname, doctype, company, value, on_change }, frappe = globalThis.frappe) {
	if (!frappe || !frappe.ui) return null;
	const control = frappe.ui.form.make_control({
		parent,
		df: {
			fieldtype: "Link",
			label,
			fieldname,
			options: doctype,
			// Only what a mapping of this company may name (stempelwerk/search.py).
			get_query: () => ({ query: "stempelwerk.search.targets", filters: { company } }),
			change: () => on_change(control.get_value() || ""),
		},
		render_input: true,
	});
	if (value) control.set_value(value);
	return {
		get: () => control.get_value() || "",
		set: (next) => control.set_value(next),
		focus: () => control.$input.focus(),
		destroy: () => control.$wrapper.remove(),
	};
}
