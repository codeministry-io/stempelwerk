// The one place the period picker touches a control of the desk: a Date control made with
// frappe.ui.form.make_control (frappe/public/js/frappe/form/controls/control.js at v16.61.0), which shows and
// reads dates in the user's date format and hands back "YYYY-MM-DD". The picker gets this function by inject,
// so it renders outside the desk with a stand-in, and the adapter itself is tested with a stand-in desk.

export const DATE_CONTROL_KEY = "stempelwerk.import.date_control";

// Whether an element belongs to the calendar of a Date control. The desk hangs the calendar on the body
// (frappe/public/js/frappe/form/controls/date.js at v16.61.0, air-datepicker), so a click on a day lies outside the
// picker whose field it fills.
export function in_date_picker(element) {
	return Boolean(element && element.closest && element.closest(".datepickers-container, .datepicker"));
}

// Makes the control in `parent` and returns { get, set, destroy }, or null outside the desk.
export function create_date_control(parent, { label, fieldname, value, on_change }, frappe = globalThis.frappe) {
	if (!frappe || !frappe.ui) return null;
	const control = frappe.ui.form.make_control({
		parent,
		df: { fieldtype: "Date", label, fieldname, change: () => on_change(control.get_value() || "") },
		render_input: true,
	});
	// The desk writes the label beside the field and ties it to nothing, so the field carries its name itself.
	control.$input.attr("aria-label", label);
	if (value) control.set_value(value);
	return {
		get: () => control.get_value() || "",
		set: (next) => control.set_value(next),
		destroy: () => control.$wrapper.remove(),
	};
}
