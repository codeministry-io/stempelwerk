// The state of a run as a coloured indicator in the list; a click on it filters the list by that state.
// The colours follow the desk: grey waits, blue works, green is done, orange needs a look, red is taken back.
const STATE_COLOURS = {
	Queued: "gray",
	Running: "blue",
	Finished: "green",
	"Finished with errors": "orange",
	Undone: "red",
};

frappe.listview_settings["Billing Run"] = {
	add_fields: ["state"],
	get_indicator(doc) {
		return [__(doc.state), STATE_COLOURS[doc.state] || "gray", `state,=,${doc.state}`];
	},
};
