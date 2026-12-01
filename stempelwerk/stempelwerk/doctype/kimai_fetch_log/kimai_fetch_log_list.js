// The outcome of a run as a coloured indicator, so that a failed or partial fetch stands out in the list. Each
// label is written out in its own call, so the translation guard and Frappe's extraction both see it.
frappe.listview_settings["Kimai Fetch Log"] = {
	add_fields: ["outcome"],
	get_indicator(doc) {
		if (doc.outcome === "Failed") {
			return [__("Failed"), "red", "outcome,=,Failed"];
		}
		if (doc.outcome === "Partial") {
			return [__("Partial"), "orange", "outcome,=,Partial"];
		}
		return [__("Success"), "green", "outcome,=,Success"];
	},
};
