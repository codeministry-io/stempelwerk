// The form of the connection of one company to Kimai. What it asks the server about the connection itself are methods
// of the document (kimai_connection.py); the master data sync has its methods in stempelwerk/api.py, which the server
// gives the System Manager alone. Every one of them works with what is saved.
const SYNC_PLAN = "stempelwerk.api.sync_plan";
const SYNC_CONFIRM = "stempelwerk.api.sync_confirm";
const SYNC_NOW = "stempelwerk.api.sync_now";
const SHARING = "stempelwerk.stempelwerk.doctype.kimai_connection.kimai_connection.sharing";
// The lists of a kind in a plan, in the order the dialog shows them (SYNC_PARTS in stempelwerk/api_contract.py).
const PARTS = ["map", "create", "open"];
const FETCH_LOG = "Kimai Fetch Log";
const FETCH_LOG_ROUTE = "/desk/kimai-fetch-log";

frappe.ui.form.on("Kimai Connection", {
	refresh(frm) {
		// What a former refresh asked for must not be shown on what the form holds now.
		frm.stempelwerk_request = (frm.stempelwerk_request || 0) + 1;
		show_company(frm);
		show_failure(frm);
		show_sharing(frm);
		// The server refuses everyone who may not change the connection; the buttons are hidden from them as well.
		if (!frm.perm[0]?.write) return;
		frm.add_custom_button(__("Check Connection"), () => check_connection(frm));
		if (!frm.is_new() && frm.doc.kimai_url) {
			frm.page.add_menu_item(__("Move to a new Kimai address"), () => move_address(frm));
		}
		// The server refuses these two to everyone else, so they are not offered to them. A phone lists them in its
		// menu, where the name of the group may be out of sight, so each says on its own what it is about.
		if (!frappe.user.has_role("System Manager")) return;
		const group = __("Master data sync");
		frm.add_custom_button(__("Reconcile master data with Kimai"), () => sync_saved(frm, () => reconcile(frm.doc.name)), group);
		frm.add_custom_button(__("Sync master data now"), () => sync_saved(frm, () => sync_now(frm.doc.name)), group);
	},
});

// The desk hides the field a name is made of once the document is saved, each time it draws the fields
// (frappe/public/js/frappe/form/form.js:826-836 at v16.68.0). Whose connection this is belongs at the top of it.
function show_company(frm) {
	frm.toggle_display("company", true);
}

// Call a method of the document. The desk draws the fields anew before it hands on the answer.
function ask(frm, { callback, ...options }) {
	frm.call({
		...options,
		callback: (r) => {
			show_company(frm);
			callback(r);
		},
	});
}

// Whether an answer still belongs to what the form shows: the form of the desk shows one document after the other.
function still_shown(frm) {
	const request = frm.stempelwerk_request;
	return () => request === frm.stempelwerk_request;
}

// Do something with the document as it is saved, asking first when it is not.
function saved_first(frm, question, then) {
	if (frm.is_dirty() || frm.is_new()) {
		frappe.confirm(question, () => frm.save().then(then));
		return;
	}
	then();
}

function sync_saved(frm, then) {
	saved_first(frm, __("The master data sync uses the saved settings. Save your changes and go on?"), then);
}

// The last fetch failed: said at the top, with the reason for those who may read the log.
function show_failure(frm) {
	if (frm.is_new() || frm.doc.last_outcome !== "Failed") return;
	if (!frappe.model.can_read(FETCH_LOG)) {
		headline(frm, null, null);
		return;
	}
	const current = still_shown(frm);
	const filters = { company: frm.doc.name, outcome: "Failed" };
	frappe.db
		.get_list(FETCH_LOG, { fields: ["error_message"], filters, order_by: "started desc", limit: 1 })
		.then((rows) => {
			if (!current()) return;
			const query = Object.entries(filters).map(([name, value]) => `${name}=${encodeURIComponent(value)}`);
			headline(frm, rows?.[0]?.error_message, `${FETCH_LOG_ROUTE}?${query.join("&")}`);
		});
}

function headline(frm, reason, href) {
	// The desk takes the headline as markup, so what came from Kimai or from a company's name is escaped.
	const escape = frappe.utils.escape_html;
	const text = reason ? __("The last fetch failed: {0}", [reason]) : __("The last fetch failed.");
	const link = href ? ` <a href="${escape(href)}">${escape(__("Open the fetch log"))}</a>` : "";
	frm.dashboard.set_headline(`<div>${escape(text)}${link}</div>`, "red", true);
}

function check_connection(frm) {
	// The server checks what is saved, so the result would not speak about unsaved changes.
	saved_first(
		frm,
		__("The check uses the saved Kimai address and API token. Save your changes and check the connection?"),
		() => ask_kimai(frm)
	);
}

function ask_kimai(frm) {
	// A refusal comes back as an error, which frappe.call shows as a red message with its title.
	ask(frm, {
		method: "check_connection",
		doc: frm.doc,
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

// The same Kimai under another address. A step of its own, because the token goes to the new address and the server
// refuses a changed address on a connection that holds data.
function move_address(frm) {
	saved_first(frm, __("The move uses the saved settings. Save your changes and go on?"), () => {
		const dialog = new frappe.ui.Dialog({
			title: __("Move to a new Kimai address"),
			fields: [
				{ fieldtype: "HTML", fieldname: "body" },
				{ fieldtype: "Data", fieldname: "kimai_url", label: __("New Kimai address"), reqd: 1 },
				{ fieldtype: "Password", fieldname: "api_token", label: __("API token"), reqd: 1 },
			],
			primary_action_label: __("Move connection"),
			primary_action: ({ kimai_url, api_token }) => {
				ask(frm, {
					method: "move_address",
					doc: frm.doc,
					args: { kimai_url, api_token },
					freeze: true,
					freeze_message: __("Checking the connection to Kimai …"),
					callback: (r) => {
						if (!r.message) return;
						// The desk keeps a closed dialog in the page, and the token has no business there.
						dialog.set_value("api_token", "");
						dialog.hide();
						frappe.show_alert({
							message: __("The connection now uses {0}.", [frappe.utils.escape_html(r.message.kimai_url)]),
							indicator: "green",
						});
						frm.reload_doc();
					},
				});
			},
		});
		// The desk would send what is typed here to its check of a new password.
		dialog.fields_dict.api_token.disable_password_checks?.();
		body_of(dialog).replaceChildren(
			element(
				"p",
				__(
					"Only for the same Kimai at another address. Everything imported and mapped stays with this connection. A different Kimai needs a connection of its own."
				)
			),
			element("p", __("Current address: {0}", [frm.doc.kimai_url]), "text-muted")
		);
		dialog.show();
	});
}

// The Kimai customers of a connection count only while another connection leads to the same Kimai, so the section is
// shown only then. The server knows about the other one and says no more than that there is one.
function show_sharing(frm) {
	show_customers(frm, false);
	if (frm.is_new() || !frm.doc.kimai_url) return;
	const current = still_shown(frm);
	// Not a method of the document: its answer would take the place of what is typed meanwhile.
	frappe.call({
		method: SHARING,
		args: { connection: frm.doc.name },
		callback: (r) => {
			if (current() && r.message) show_customers(frm, r.message.shared);
		},
	});
}

function show_customers(frm, shared) {
	frm.set_df_property("section_kimai_customers", "hidden", shared ? 0 : 1);
	frm.stempelwerk_sharing?.remove();
	frm.stempelwerk_sharing = null;
	if (!shared) return;
	const box = element("div");
	// Without a customer in the table nothing is imported, which is worth more than a hint.
	const note = element(
		"div",
		__("Another connection uses this Kimai too. Only entries of the customers listed here are imported."),
		frm.doc.kimai_customers?.length ? "form-message blue" : "form-message orange"
	);
	note.setAttribute("style", "margin-bottom: var(--margin-sm);");
	box.append(note);
	if (frm.perm[0]?.write) {
		const choose = element("button", __("Choose Kimai customers"), "btn btn-default btn-sm");
		choose.setAttribute("type", "button");
		choose.setAttribute("style", "margin-bottom: var(--margin-sm);");
		choose.addEventListener("click", () => choose_customers(frm));
		box.append(choose);
	}
	frm.fields_dict.kimai_customers.wrapper.prepend(box);
	frm.stempelwerk_sharing = box;
}

function choose_customers(frm) {
	ask(frm, {
		method: "kimai_customer_choices",
		doc: frm.doc,
		freeze: true,
		freeze_message: __("Reading the customers of Kimai …"),
		callback: (r) => {
			if (r.message) customer_dialog(frm, r.message);
		},
	});
}

function customer_dialog(frm, choices) {
	const rows = (frm.doc.kimai_customers || []).map((listed) => ({
		id: listed.kimai_customer_id,
		name: listed.kimai_customer_name,
	}));
	const chosen = new Set(rows.map((listed) => listed.id));
	const known = new Set(choices.map((choice) => choice.id));
	// A customer of the table Kimai does not name any more stays until a person takes it out.
	const offered = [...choices, ...rows.filter((listed) => !known.has(listed.id)).map((listed) => ({ ...listed, missing: true }))];
	const dialog = new frappe.ui.Dialog({
		title: __("Choose Kimai customers"),
		fields: [{ fieldtype: "HTML", fieldname: "body" }],
		primary_action_label: __("Apply"),
		primary_action: () => {
			frm.clear_table("kimai_customers");
			for (const { id, name } of offered) {
				if (chosen.has(id)) frm.add_child("kimai_customers", { kimai_customer_id: id, kimai_customer_name: name });
			}
			frm.refresh_field("kimai_customers");
			frm.dirty();
			show_customers(frm, true);
			dialog.hide();
		},
	});
	const search = element("input", null, "form-control");
	for (const [name, value] of [["type", "search"], ["placeholder", __("Search customers")], ["aria-label", __("Search customers")]]) {
		search.setAttribute(name, value);
	}
	const none = element("p", __("No Kimai customer matches the search."), "text-muted");
	none.setAttribute("role", "status");
	none.hidden = offered.length > 0;
	const list = element("ul");
	list.setAttribute("style", "list-style: none; margin: var(--margin-sm) 0; padding: 0; max-height: 50vh; overflow-y: auto;");
	const lines = offered.map((choice) => {
		const line = customer_line(choice, chosen);
		list.append(line);
		return { line, words: `${choice.name} ${choice.id}`.toLowerCase() };
	});
	search.addEventListener("input", () => {
		const wanted = search.value.trim().toLowerCase();
		for (const { line, words } of lines) line.hidden = !words.includes(wanted);
		none.hidden = lines.some(({ line }) => !line.hidden);
	});
	body_of(dialog).replaceChildren(search, list, none);
	dialog.show();
}

function customer_line(choice, chosen) {
	const box = element("input");
	box.setAttribute("type", "checkbox");
	box.checked = chosen.has(choice.id);
	// Locked for another connection, unless this one lists it as well: then it can be taken out here.
	box.disabled = Boolean(choice.taken) && !box.checked;
	box.addEventListener("change", () => {
		if (box.checked) chosen.add(choice.id);
		else chosen.delete(choice.id);
	});
	const label = element("label");
	// A row a finger can hit on a phone.
	label.setAttribute(
		"style",
		`display: flex; align-items: center; gap: 8px; margin: 0; min-height: ${frappe.is_mobile() ? 44 : 32}px;`
	);
	label.append(box, element("span", customer_text(choice)));
	const line = element("li");
	line.append(label);
	return line;
}

function customer_text({ id, name, hidden, taken, missing }) {
	if (missing) return __("{0} (Kimai ID {1}, not found in Kimai)", [name, id]);
	const text = hidden ? __("{0} (Kimai ID {1}, hidden in Kimai)", [name, id]) : __("{0} (Kimai ID {1})", [name, id]);
	return taken ? __("{0} · another connection", [text]) : text;
}

function sync_now(company) {
	frappe.call({
		method: SYNC_NOW,
		args: { company },
		callback: (r) => {
			if (!r.message) return;
			frappe.show_alert(queued_alert(r.message));
		},
	});
}

function queued_alert(answer) {
	if (!answer.queued) {
		return { message: __("A run of the master data sync is queued or running already."), indicator: "blue" };
	}
	// A run works off the records that are noted for Kimai and writes a record in the Kimai Sync Log only when it
	// created, changed or failed something, so the alert promises no record a run with nothing to do never writes.
	if (!answer.noted) {
		return {
			message: __(
				"The master data sync was queued, but no record waits for Kimai: the run has nothing to do and leaves no record in the Kimai Sync Log."
			),
			indicator: "blue",
		};
	}
	return {
		message: __(
			"The master data sync was queued. {0} records wait for Kimai; the Kimai Sync Log gets a record of the run if it creates, changes or fails to send any of them.",
			[answer.noted]
		),
		indicator: "green",
	};
}

// The dialog of the reconciliation: it shows the plan the server made, per kind what would be mapped, created in
// Kimai and left open, and writes only when the plan on the screen is confirmed. The server carries out the rows it
// listed and no other, so on a site with more records than a plan lists the dialog says how many wait. Every name
// of a record comes from ERPNext or from Kimai and is written as text, never as markup: the dialog is built from
// elements and their textContent alone.
function reconcile(company) {
	const dialog = new frappe.ui.Dialog({
		title: __("Reconcile with Kimai"),
		size: "large",
		fields: [{ fieldtype: "HTML", fieldname: "body" }],
		primary_action_label: __("Confirm and write"),
		primary_action: () => confirm_plan(company, dialog),
		secondary_action_label: __("Read again"),
		secondary_action: () => load_plan(company, dialog),
	});
	dialog.shown_plan = null;
	dialog.plan_request = 0;
	dialog.show();
	load_plan(company, dialog);
}

function body_of(dialog) {
	return dialog.fields_dict.body.wrapper;
}

function element(tag, text, class_name) {
	const node = document.createElement(tag);
	if (text !== undefined && text !== null) node.textContent = text;
	if (class_name) node.className = class_name;
	return node;
}

function can_confirm(dialog, enabled) {
	dialog.get_primary_btn().prop("disabled", !enabled);
}

function can_read_again(dialog, enabled) {
	dialog.get_secondary_btn().prop("disabled", !enabled);
}

function load_plan(company, dialog, notice) {
	const body = body_of(dialog);
	// Each reading has its number, and only the answer of the latest one is taken: a second reading started while
	// the first is under way would otherwise add its plan below the first, and the plan the confirmation names
	// would be the one that happened to answer last.
	dialog.plan_request += 1;
	const request = dialog.plan_request;
	dialog.shown_plan = null;
	can_confirm(dialog, false);
	can_read_again(dialog, false);
	body.replaceChildren();
	if (notice) body.appendChild(notice);
	const waiting = element("p", __("Reading the records of ERPNext and of Kimai …"), "text-muted");
	body.appendChild(waiting);
	frappe.call({
		method: SYNC_PLAN,
		args: { company },
		callback: (r) => {
			if (request !== dialog.plan_request) return;
			waiting.remove();
			if (!r.message) return;
			dialog.shown_plan = r.message.plan;
			body.appendChild(plan_of(r.message));
			// Nothing to map and nothing to create: there is nothing to confirm.
			can_confirm(dialog, r.message.writes > 0);
		},
		error: () => {
			if (request !== dialog.plan_request) return;
			waiting.textContent = __("The plan could not be read. The message says why.");
		},
		always: () => {
			if (request !== dialog.plan_request) return;
			can_read_again(dialog, true);
		},
	});
}

function plan_of(plan) {
	const box = element("div");
	if (plan.writes === 0) {
		box.appendChild(element("p", __("Nothing would be written: no record to map and none to create.")));
	}
	if (plan.remaining > 0) {
		// The server writes the rows it listed and no other, so the dialog shows everything a confirmation does.
		box.appendChild(
			element(
				"p",
				__(
					"This plan holds a part of the records. {0} more records to map or to create are not in it, and confirming it does not write them: the plan read after it holds them.",
					[plan.remaining]
				),
				"alert alert-info"
			)
		);
	}
	for (const kind of plan.kinds) {
		box.appendChild(element("h5", kind_label(kind.kind)));
		if (!kind.takes_part) {
			box.appendChild(
				element("p", __("Switched off in the section Master data sync; takes no part."), "text-muted")
			);
			continue;
		}
		for (const part of PARTS) {
			const lines = kind[part].map((row) => row_text(kind.kind, part, row));
			const left_out = kind[`${part}_total`] - lines.length;
			if (part === "open") {
				// Nothing of this list is written, so its count is all of it.
				box.appendChild(element("div", part_label(part, kind[`${part}_total`]), "bold"));
				box.appendChild(list_of(lines, left_out, __("… and {0} more", [left_out])));
			} else {
				// The count is what a confirmation writes: the rows listed here.
				box.appendChild(element("div", part_label(part, lines.length), "bold"));
				box.appendChild(list_of(lines, left_out, __("… and {0} more with a later plan", [left_out])));
			}
		}
	}
	return box;
}

function list_of(lines, left_out, more) {
	const list = element("ul");
	for (const line of lines) list.appendChild(element("li", line));
	if (left_out > 0) list.appendChild(element("li", more, "text-muted"));
	return list;
}

function kind_label(kind) {
	if (kind === "Customer") return __("Customers");
	if (kind === "Project") return __("Projects");
	return __("Activity types");
}

function part_label(part, total) {
	if (part === "map") return __("Map to the record Kimai holds ({0})", [total]);
	if (part === "create") return __("Create in Kimai ({0})", [total]);
	return __("Left open ({0})", [total]);
}

function row_text(kind, part, row) {
	const kimai = row.hidden
		? __("{0} (Kimai ID {1}, hidden in Kimai)", [row.kimai_name, row.kimai_id])
		: __("{0} (Kimai ID {1})", [row.kimai_name, row.kimai_id]);
	if (part === "map") return under(kind, row, __("{0} ↔ {1}", [named(row), kimai]));
	if (part === "create") return under(kind, row, named(row));
	const subject = row.kimai_id ? __("In Kimai: {0}", [kimai]) : __("In ERPNext: {0}", [named(row)]);
	return __("{0}. {1}", [subject, row.text || ""]);
}

function under(kind, row, text) {
	// A project is mapped or created under one customer of Kimai, which the plan names: the server carries the
	// plan out only while the project would still go under that one.
	if (kind !== "Project") return text;
	if (row.kimai_customer === null || row.kimai_customer === undefined) {
		return __("{0}, under the customer this plan creates", [text]);
	}
	return __("{0}, under the customer with Kimai ID {1}", [text, row.kimai_customer]);
}

function named(row) {
	// The name a person reads, and the name of the document when it is another one.
	if (!row.name || row.name === row.record) return row.record;
	return __("{0} ({1})", [row.name, row.record]);
}

function confirm_plan(company, dialog) {
	if (!dialog.shown_plan) return;
	can_confirm(dialog, false);
	frappe.call({
		method: SYNC_CONFIRM,
		args: { company, plan: dialog.shown_plan },
		freeze: true,
		freeze_message: __("Writing to Kimai and to the mappings …"),
		callback: (r) => {
			if (!r.message) return;
			// Whatever the answer, the plan on the screen is used up: the plan as it is now is read again, below
			// what the confirmation did or why it did nothing.
			load_plan(company, dialog, outcome_of(r.message));
		},
		error: () => load_plan(company, dialog),
	});
}

function outcome_of(done) {
	const box = element("div", null, "alert alert-warning");
	if (done.status === "stale" || done.status === "busy") {
		box.appendChild(element("p", done.message));
		return box;
	}
	if (!done.failed && !done.stopped) box.className = "alert alert-success";
	box.appendChild(
		element("p", __("Mapped: {0}. Created in Kimai: {1}. Failed: {2}.", [done.mapped, done.created, done.failed]))
	);
	if (done.message) box.appendChild(element("p", done.message));
	if (done.failures_total) {
		box.appendChild(
			list_of(
				done.failures.map((failure) => __("{0}: {1}", [failure.record, failure.text || failure.code || ""])),
				done.failures_total - done.failures.length,
				__("… and {0} more", [done.failures_total - done.failures.length])
			)
		);
	}
	box.appendChild(element("p", __("The Kimai Sync Log holds the record of this reconciliation."), "text-muted"));
	return box;
}
