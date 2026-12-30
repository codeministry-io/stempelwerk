// The form of the connection of one company to Kimai. What it asks the server about the connection itself are methods
// of the document (kimai_connection.py); the master data sync has its methods in stempelwerk/api.py, which the server
// gives the System Manager alone. Every one of them works with what is saved.
const SYNC_PLAN = "stempelwerk.api.sync_plan";
const SYNC_CONFIRM = "stempelwerk.api.sync_confirm";
const SYNC_NOW = "stempelwerk.api.sync_now";
const FIELDS_PLAN = "stempelwerk.api.project_fields_plan";
const FIELDS_ON = "stempelwerk.api.project_fields_on";
const FIELDS_OFF = "stempelwerk.api.project_fields_off";
const SHARING = "stempelwerk.stempelwerk.doctype.kimai_connection.kimai_connection.sharing";
// The lists of a kind in a plan, in the order the dialog shows them (SYNC_PARTS in stempelwerk/api_contract.py).
const PARTS = ["map", "create", "open"];
const FETCH_LOG = "Kimai Fetch Log";
const FETCH_LOG_ROUTE = "/desk/kimai-fetch-log";
// The groups of project fields (PROJECT_FIELD_GROUPS in stempelwerk/api_contract.py) with the switch of each.
const FIELD_GROUPS = { period: "sync_project_period", hours: "sync_project_hours", numbers: "sync_project_numbers" };

// The rows of the project fields and their plan follow the room they have, not the window: beside an open sidebar the
// form is narrow on a wide screen too. In a narrow place a button takes the whole width, and the table becomes a block
// per project with "field: old → new" in a line that wraps. Frappe has no hook that adds a stylesheet to the form of a
// DocType, so the script brings the rules itself. The desk takes the outline of a button away; the doubled class
// outweighs it, as on the page about the app.
const FIELDS_STYLE = `
.stempelwerk-fields { container-type: inline-size; overflow-wrap: anywhere; }
.stempelwerk-fields-row { display: flex; align-items: center; gap: 8px 24px; padding: 12px 0; }
.stempelwerk-fields-row + .stempelwerk-fields-row { border-top: 1px solid var(--border-color); }
.stempelwerk-fields-row > div { flex: 1; min-width: 0; }
.stempelwerk-fields-row > button { flex: none; }
.stempelwerk-fields-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.stempelwerk-fields-row p { margin: 4px 0 0; }
.stempelwerk-fields.stempelwerk-fields button:focus-visible { outline: 2px solid var(--ink-gray-9, var(--text-color)); outline-offset: 2px; }
.stempelwerk-fields h5 { margin: 16px 0 8px; }
.stempelwerk-fields table { width: 100%; margin-bottom: 8px; table-layout: fixed; }
.stempelwerk-fields thead th { width: 23%; }
.stempelwerk-fields thead th:first-child { width: 28%; }
.stempelwerk-fields thead th:nth-child(2) { width: 26%; }
.stempelwerk-fields th, .stempelwerk-fields td { padding: 6px 12px 6px 0; text-align: start; vertical-align: top; }
.stempelwerk-fields th { font-weight: 600; }
.stempelwerk-fields tbody { border-top: 1px solid var(--border-color); }
.stempelwerk-fields-cleared { font-weight: 600; color: var(--ink-red-8, var(--text-color)); }
@container (max-width: 480px) {
	.stempelwerk-fields-row { flex-direction: column; align-items: stretch; }
	.stempelwerk-fields-row > button { min-height: 44px; }
	.stempelwerk-fields thead { display: none; }
	.stempelwerk-fields table, .stempelwerk-fields tbody, .stempelwerk-fields tr, .stempelwerk-fields tbody th { display: block; }
	.stempelwerk-fields tbody { padding: 8px 0; }
	.stempelwerk-fields tbody th { padding: 0 0 4px; }
	.stempelwerk-fields td { display: inline; padding: 0; }
	.stempelwerk-fields td:nth-last-child(3)::after { content: ": "; }
	.stempelwerk-fields td:last-child::before { content: " → "; }
}`;

frappe.dom.set_style(FIELDS_STYLE, "stempelwerk-project-fields");

frappe.ui.form.on("Kimai Connection", {
	refresh(frm) {
		// What a former refresh asked for must not be shown on what the form holds now.
		frm.stempelwerk_request = (frm.stempelwerk_request || 0) + 1;
		show_company(frm);
		show_failure(frm);
		show_sharing(frm);
		show_project_fields(frm);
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
	read_plan(dialog, {
		method: SYNC_PLAN,
		args: { company },
		draw: plan_of,
		// Nothing to map and nothing to create: there is nothing to confirm.
		confirmable: (plan) => plan.writes > 0,
		notice,
	});
}

// Read a plan and show it below the notice, if there is one: `draw` makes the node of the answer.
function read_plan(dialog, { method, args, draw, confirmable, notice }) {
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
		method,
		args,
		callback: (r) => {
			if (request !== dialog.plan_request) return;
			waiting.remove();
			if (!r.message) return;
			dialog.shown_plan = r.message.plan;
			body.appendChild(draw(r.message));
			can_confirm(dialog, confirmable(r.message));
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

// The section "Project fields in Kimai": a row for the period, the hours and the numbers. Their switches are no boxes to
// tick, because a save would throw one without a look at what it overwrites; the server refuses such a save as well.
function show_project_fields(frm) {
	if (!frm.stempelwerk_watched) {
		frm.stempelwerk_watched = true;
		// The server works with what is saved, so a change locks the buttons until the save, which refreshes the form.
		frm.$wrapper.on("dirty", () => draw_project_fields(frm));
	}
	draw_project_fields(frm);
	// The button that had the keyboard is gone once a group went on or off; the one in its place takes over.
	if (frm.stempelwerk_switched) focus_switch(frm, frm.stempelwerk_switched);
	frm.stempelwerk_switched = null;
}

function draw_project_fields(frm) {
	const box = element("div", null, "stempelwerk-fields");
	// The server refuses everyone else (SYNC_ROLE in stempelwerk/api_contract.py).
	const may_switch = Boolean(frm.perm[0]?.write) && Boolean(frappe.user.has_role("System Manager"));
	frm.stempelwerk_switches = {};
	for (const [group, fieldname] of Object.entries(FIELD_GROUPS)) {
		const on = Boolean(frm.doc[fieldname]);
		const name = group_label(group);
		const head = element("div", null, "stempelwerk-fields-head");
		head.append(
			element("strong", name),
			frappe.ui.badge({ label: on ? __("On") : __("Off"), theme: on ? "green" : "gray" }).get(0)
		);
		const sentence = element("p", group_text(group), "text-muted");
		const text = element("div");
		text.append(head, sentence);
		const row = element("div", null, "stempelwerk-fields-row");
		row.append(text);
		if (may_switch) {
			const reason = locked_text(frm, on);
			if (reason) text.append(element("p", reason.text));
			const button = element("button", on ? __("Switch off") : __("Switch on …"), "btn btn-default btn-sm");
			button.setAttribute("type", "button");
			button.setAttribute("aria-label", __("{0}: {1}", [button.textContent, name]));
			button.disabled = Boolean(reason?.locks);
			button.addEventListener("click", () => (on ? switch_off(frm, group) : switch_on(frm, group)));
			row.append(button);
			frm.stempelwerk_switches[group] = button;
		}
		box.append(row);
	}
	frm.fields_dict.project_fields.wrapper.replaceChildren(box);
}

// What keeps a group from being switched, or from being sent. Going off is possible without the projects: it only
// takes something back.
function locked_text(frm, on) {
	if (frm.is_new()) return { text: __("Save this connection first."), locks: true };
	if (frm.is_dirty()) return { text: __("Save your changes first."), locks: true };
	if (frm.doc.sync_projects) return null;
	return { text: __('Switch "Sync released projects" on first: without it no project goes to Kimai.'), locks: !on };
}

function group_label(group) {
	if (group === "period") return __("Period");
	if (group === "hours") return __("Hours Budget");
	return __("Numbers");
}

function group_text(group) {
	if (group === "period") return __("The expected start and end date of a project go to Kimai as its start and end.");
	if (group === "hours") return __("The hours budget of a project goes to Kimai, for the whole project or per month.");
	return __("The number of a project and the number and date of the customer's order go to Kimai.");
}

function focus_switch(frm, group) {
	frm.stempelwerk_switches[group]?.focus();
}

function switched(frm, group, message) {
	frappe.show_alert({ message, indicator: "green" });
	frm.stempelwerk_switched = group;
	frm.reload_doc();
}

// The dialog that shows what a group changes in Kimai. Only its confirmation switches the group on, and only while the
// plan on the screen is still the one of the server.
function switch_on(frm, group) {
	const dialog = new frappe.ui.Dialog({
		title: __("Switch on: {0}", [group_label(group)]),
		size: "large",
		fields: [{ fieldtype: "HTML", fieldname: "body" }],
		primary_action_label: __("Switch on and send"),
		primary_action: () => confirm_fields(frm, group, dialog),
		secondary_action_label: __("Read again"),
		secondary_action: () => load_fields(frm, group, dialog),
	});
	dialog.shown_plan = null;
	dialog.plan_request = 0;
	dialog.onhide = () => focus_switch(frm, group);
	dialog.show();
	load_fields(frm, group, dialog);
}

function load_fields(frm, group, dialog, notice) {
	read_plan(dialog, {
		method: FIELDS_PLAN,
		args: { company: frm.doc.name, group },
		draw: fields_plan_of,
		// Later changes in ERPNext go to Kimai too, so a group goes on also when nothing changes now.
		confirmable: () => true,
		notice,
	});
}

function confirm_fields(frm, group, dialog) {
	if (!dialog.shown_plan) return;
	can_confirm(dialog, false);
	frappe.call({
		method: FIELDS_ON,
		args: { company: frm.doc.name, group, plan: dialog.shown_plan },
		freeze: true,
		callback: (r) => {
			if (!r.message) return;
			if (r.message.status === "stale") {
				const notice = element("div", null, "alert alert-warning");
				notice.appendChild(element("p", r.message.message));
				// The button that had the keyboard is locked while the plan is read again.
				notice.setAttribute("tabindex", "-1");
				load_fields(frm, group, dialog, notice);
				notice.focus();
				return;
			}
			dialog.hide();
			switched(frm, group, __("Switched on. Released projects that wait for the next run: {0}", [r.message.noted]));
		},
		error: () => load_fields(frm, group, dialog),
	});
}

function switch_off(frm, group) {
	const dialog = frappe.confirm(
		__("Switch {0} off? Kimai keeps the values it has; later changes in ERPNext no longer go there.", [group_label(group)]),
		() =>
			frappe.call({
				method: FIELDS_OFF,
				args: { company: frm.doc.name, group },
				freeze: true,
				callback: (r) => {
					if (r.message) switched(frm, group, __("Switched off. Kimai keeps the values it has."));
				},
			}),
		null,
		__("Switch off")
	);
	dialog.onhide = () => focus_switch(frm, group);
}

function fields_plan_of(plan) {
	const box = element("div", null, "stempelwerk-fields");
	const said = (text, class_name) => box.appendChild(element("p", text, class_name));
	if (plan.values) {
		said(__("Values that change in Kimai: {0}, in {1} of {2} projects.", [plan.values, plan.changed, plan.projects]));
	} else {
		said(__("Nothing changes in Kimai now."));
	}
	// Of a project the sync created, what it did not get yet goes with the switch off as well.
	const at_once = plan.changes.filter((row) => !row.waits);
	const apart = plan.waits && at_once.length > 0;
	if (plan.waits) {
		said(
			apart
				? __(
						"Change in Kimai is switched off in the section Master data sync. With the next run Kimai gets only what a project the sync created there did not get yet, {0} of these values. The others go once it is on.",
						[at_once.length]
					)
				: __("Change in Kimai is switched off in the section Master data sync. Kimai gets these values only once it is on."),
			"alert alert-info"
		);
	}
	if (plan.uncreated) {
		said(
			plan.waits
				? __(
						"Released projects that are not in Kimai yet: {0}. Those the sync creates there get the values at once. Where it takes over a project of the same name, they go only once Change in Kimai is on.",
						[plan.uncreated]
					)
				: __(
						"Released projects that are not in Kimai yet: {0}. They get the values as soon as the sync creates them there or takes over a project of the same name.",
						[plan.uncreated]
					)
		);
	}
	if (plan.dates_beside) {
		said(
			__(
				"Projects with a date in Kimai that belongs to a group that is off: {0}. Kimai may show that date a day earlier or later afterwards, when the user of the API token has another time zone there than whoever saved the project.",
				[plan.dates_beside]
			),
			"alert alert-warning"
		);
	}
	// A value Kimai loses cannot be brought back, so these stand first.
	const shown = apart ? at_once : plan.changes;
	const cleared = shown.filter((row) => row.clears);
	const changed = shown.filter((row) => !row.clears);
	const waiting = apart ? plan.changes.filter((row) => row.waits) : [];
	if (cleared.length) box.append(element("h5", __("Cleared in Kimai ({0})", [cleared.length])), changes_table(cleared));
	if (changed.length) box.append(element("h5", __("Changed in Kimai ({0})", [changed.length])), changes_table(changed));
	if (waiting.length) box.append(element("h5", __("Waits for Change in Kimai ({0})", [waiting.length])), changes_table(waiting));
	if (plan.changes.some((row) => row.field === "budgetType")) {
		said(__("In Kimai this also counts for a budget of money someone keeps there by hand."), "text-muted");
	}
	if (plan.blocked.length) {
		box.appendChild(element("h5", __("Does not go to Kimai ({0})", [plan.blocked.length])));
		for (const [reason, rows] of grouped(plan.blocked, (row) => row.text)) {
			said(reason);
			const list = element("ul");
			for (const fields of grouped(rows, (row) => row.record).values()) {
				list.appendChild(element("li", blocked_text(fields)));
			}
			box.appendChild(list);
		}
	}
	if (plan.unchanged) said(__("Projects without a change: {0}", [plan.unchanged]), "text-muted");
	return box;
}

function grouped(rows, key) {
	const groups = new Map();
	for (const row of rows) groups.set(key(row), [...(groups.get(key(row)) ?? []), row]);
	return groups;
}

function changes_table(changes) {
	const table = element("table");
	const head = element("thead");
	const titles = element("tr");
	for (const title of [__("Project"), __("Field"), __("Value in Kimai"), __("From ERPNext")]) {
		const cell = element("th", title);
		cell.setAttribute("scope", "col");
		titles.appendChild(cell);
	}
	head.appendChild(titles);
	table.appendChild(head);
	for (const rows of grouped(changes, (row) => row.record).values()) {
		const body = element("tbody");
		rows.forEach((row, index) => {
			const line = element("tr");
			if (index === 0) {
				const name = element("th", named(row));
				name.setAttribute("scope", "rowgroup");
				name.setAttribute("rowspan", String(rows.length));
				line.appendChild(name);
			}
			line.append(
				element("td", field_label(row.field)),
				element("td", value_text(row.field, row.old)),
				row.clears
					? element("td", __("will be cleared"), "stempelwerk-fields-cleared")
					: element("td", value_text(row.field, row.new))
			);
			body.appendChild(line);
		});
		table.appendChild(body);
	}
	return table;
}

function blocked_text(rows) {
	const fields = rows
		.filter((row) => row.field)
		.map((row) => {
			const wanted = `${field_label(row.field)} ${value_text(row.field, row.value)}`;
			return row.held ? __("{0} (in Kimai now: {1})", [wanted, value_text(row.field, row.held)]) : wanted;
		});
	return fields.length ? __("{0}: {1}", [named(rows[0]), fields.join(", ")]) : named(rows[0]);
}

function field_label(field) {
	// The desk has these two words with another meaning.
	if (field === "start") return __("Start", null, "Project in Kimai");
	if (field === "end") return __("End", null, "Project in Kimai");
	if (field === "timeBudget") return __("Hours budget");
	if (field === "budgetType") return __("Hours budget counts");
	if (field === "number") return __("Project number");
	if (field === "orderNumber") return __("Customer's order number");
	return __("Customer's order date");
}

// A value of a plan as a person reads it; the forms are those of ProjectFieldChange in stempelwerk/api_contract.py.
function value_text(field, value) {
	if (field === "budgetType") return value ? __("per month") : __("for the whole project");
	if (!value) return __("(empty)");
	if (field === "timeBudget") return hours_text(value);
	if (["start", "end", "orderDate"].includes(field)) return frappe.datetime.str_to_user(value);
	return value;
}

function hours_text(seconds) {
	const two = (number) => String(number).padStart(2, "0");
	const time = `${Math.floor(seconds / 3600)}:${two(Math.floor(seconds / 60) % 60)}`;
	// Kimai may hold hours that are no whole minutes, which would read like the value that replaces them.
	return seconds % 60 ? `${time}:${two(seconds % 60)} h` : `${time} h`;
}
