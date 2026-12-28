// Releasing records of ERPNext for the Kimai connection of a company: what the lists (list.js) and the forms
// (record.js) of Customer, Project and Activity Type share, which is the dialog that asks for the connection and the
// result that stays. hooks.py attaches this file before either of them (doctype_list_js, doctype_js).
//
// It is no module: the desk joins the scripts of a DocType, those of ERPNext and of other apps among them, and runs
// them in one function (add_code_via_hook in frappe/desk/form/meta.py and ScriptManager.setup in
// frappe/public/js/frappe/form/script_manager.js at v16.68.0). So each file here keeps its names in a function of its
// own, and shares them under `window.stempelwerk.release`. It runs again for each DocType and has to bear that.
//
// Names of records and companies are written as text. Where the desk takes markup, a label or a title, they are
// escaped.
(() => {
	const RELEASES = "stempelwerk.api.releases";
	const RELEASE = "stempelwerk.api.release";
	const WITHDRAW = "stempelwerk.api.withdraw";
	const TYPES = ["Customer", "Project", "Activity Type"];
	// PAGE_ROLES of stempelwerk/api_contract.py: the server refuses everyone else, so they are not asked for.
	const ROLES = ["Accounts Manager", "Accounts User", "Projects Manager", "Projects User"];
	// ReleaseState of stempelwerk/api_contract.py, in the order the result names them.
	const STATES = ["released", "withdrawn", "already", "not_released", "other_company", "restricted", "not_permitted"];

	frappe.provide("stempelwerk.release");
	Object.assign(window.stempelwerk.release, {
		TYPES,
		STATES,
		allowed,
		action_label,
		element,
		open,
		read,
		send,
		show_result,
		sync_off_text,
	});

	/** Whether the user may release at all; the right to change a record is asked on its own. */
	function allowed() {
		return Boolean(frappe.user.has_role(ROLES));
	}

	function element(tag, text, class_name) {
		const node = document.createElement(tag);
		if (text !== undefined && text !== null) node.textContent = text;
		if (class_name) node.className = class_name;
		return node;
	}

	/** What the records are released for (Releases of the contract). A refusal is shown by the desk. */
	function read(record_type, records, options = {}) {
		return ask_server(RELEASES, { record_type, records }, options);
	}

	/** Release the records for the connection of a company, or take the release back (ReleaseResult). */
	function send(withdraw, record_type, records, company) {
		return ask_server(withdraw ? WITHDRAW : RELEASE, { record_type, records, company }, { freeze: true });
	}

	function ask_server(method, args, options) {
		return Promise.resolve(frappe.call({ method, args, ...options })).then((r) => r && r.message);
	}

	function action_label(withdraw) {
		return withdraw ? __("Withdraw release") : __("Release for Kimai");
	}

	function sync_off_text() {
		return __(
			"This connection does not send records of this kind at the moment. The release counts once it does."
		);
	}

	/**
	 * Ask for the connection and release the records for it, or take their release back. `on_done` is called once
	 * the server has answered; a refusal leaves the dialog open, below the message of the desk.
	 */
	function open({ withdraw, record_type, records, on_done }) {
		return read(record_type, records, { freeze: true }).then(
			(answer) => {
				if (!answer) return;
				const connections = candidates(withdraw, answer);
				if (connections.length) {
					ask({ withdraw, record_type, records, on_done }, connections);
					return;
				}
				frappe.msgprint({
					title: action_label(withdraw),
					message: no_connection_text(withdraw, record_type, answer.connections),
					indicator: "orange",
				});
			},
			() => {}
		);
	}

	// The connections that come into question: where a release is taken back, those that have one; for projects those
	// of their own companies, since a project is released for no other; else every one the user may see, but for those
	// all the customers are kept from by ERPNext (Restrict to Companies).
	function candidates(withdraw, { record_type, connections, records }) {
		if (withdraw) {
			return connections.filter(({ company }) => records.some((record) => record.released.includes(company)));
		}
		if (record_type === "Project") {
			return connections.filter(({ company }) => records.some((record) => record.company === company));
		}
		if (!records.length) return connections;
		return connections.filter(({ company }) => records.some((record) => !record.unavailable.includes(company)));
	}

	function no_connection_text(withdraw, record_type, connections) {
		if (withdraw) return __("None of these records is released for Kimai.");
		if (record_type === "Project") {
			return __("There is no Kimai connection for the companies of these projects that you may use.");
		}
		if (connections.length) {
			return __("These customers are restricted to companies without a Kimai connection that you may use.");
		}
		return __("There is no Kimai connection that you may use.");
	}

	function ask({ withdraw, record_type, records, on_done }, connections) {
		const label = action_label(withdraw);
		const options = connections.map(({ company }) => ({
			value: company,
			label: frappe.utils.escape_html(company),
		}));
		// Chosen beforehand only when there is nothing to choose.
		const only = connections.length === 1 ? connections[0].company : "";
		if (!only) options.unshift({ value: "", label: "" });
		// The desk may report the first value of a field while it still builds the dialog.
		let dialog = null;
		dialog = new frappe.ui.Dialog({
			title: label,
			fields: [
				{ fieldtype: "HTML", fieldname: "count" },
				{
					fieldtype: "Select",
					fieldname: "company",
					label: __("Kimai Connection"),
					options,
					default: only,
					reqd: 1,
					onchange: () => dialog && show_note(dialog.get_value("company")),
				},
				{ fieldtype: "HTML", fieldname: "note" },
			],
			primary_action_label: label,
			primary_action: ({ company }) =>
				send(withdraw, record_type, records, company).then(
					(result) => {
						dialog.hide();
						if (result) show_result(withdraw, result);
						if (on_done) on_done();
					},
					// The desk has shown why; the choice stays for another try.
					() => {}
				),
		});
		const note = dialog.fields_dict.note.wrapper;
		note.setAttribute("role", "status");
		function show_note(company) {
			const chosen = connections.find((connection) => connection.company === company);
			const text = chosen && note_text(withdraw, chosen);
			note.replaceChildren(...(text ? [element("p", text)] : []));
		}
		dialog.fields_dict.count.wrapper.replaceChildren(
			element("p", __("{0}: {1}", [type_label(record_type), records.length]))
		);
		show_note(only);
		dialog.show();
	}

	function note_text(withdraw, { sync, hides }) {
		if (!withdraw) return sync ? null : sync_off_text();
		return hides ? __("Hidden in Kimai with the next run: {0}", [hides]) : __("Nothing is hidden in Kimai.");
	}

	function type_label(record_type) {
		if (record_type === "Customer") return __("Customers");
		if (record_type === "Project") return __("Projects");
		return __("Activity types");
	}

	/** The result as a dialog that stays: one line per count above zero, and the way to the customers projects wait for. */
	function show_result(withdraw, { company, counts, waiting_for }) {
		const lines = STATES.filter((state) => counts[state] > 0).map((state) => [state_label(state), counts[state]]);
		const waiting = waiting_for || [];
		if (waiting.length) lines.push([__("Waiting for customers that are not released"), waiting.length]);
		const actions = waiting.length
			? {
					primary_action_label: __("Show these customers"),
					primary_action: () => {
						dialog.hide();
						frappe.route_options = { name: ["in", waiting] };
						frappe.set_route("List", "Customer", "List");
					},
			  }
			: {};
		const dialog = new frappe.ui.Dialog({
			title: action_label(withdraw),
			fields: [{ fieldtype: "HTML", fieldname: "body" }],
			...actions,
			secondary_action_label: __("Close"),
			secondary_action: () => dialog.hide(),
		});
		const list = element("ul");
		list.append(...lines.map(([label, count]) => element("li", __("{0}: {1}", [label, count]))));
		dialog.fields_dict.body.wrapper.replaceChildren(element("p", company, "bold"), list);
		dialog.show();
	}

	function state_label(state) {
		if (state === "released") return __("Released");
		if (state === "withdrawn") return __("Release withdrawn");
		if (state === "already") return __("Already released");
		if (state === "not_released") return __("Was not released");
		if (state === "other_company") return __("Belongs to another company");
		if (state === "restricted") return __("Restricted to other companies");
		return __("Without permission");
	}
})();
