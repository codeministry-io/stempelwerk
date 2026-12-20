// The connection check asks Kimai with the saved settings (check_connection in stempelwerk_settings.py).
const CHECK_CONNECTION =
	"stempelwerk.stempelwerk.doctype.stempelwerk_settings.stempelwerk_settings.check_connection";
// The methods of the master data sync (stempelwerk/api.py), which the server gives the System Manager alone.
const SYNC_PLAN = "stempelwerk.api.sync_plan";
const SYNC_CONFIRM = "stempelwerk.api.sync_confirm";
const SYNC_NOW = "stempelwerk.api.sync_now";
// The lists of a kind in a plan, in the order the dialog shows them (SYNC_PARTS in stempelwerk/api_contract.py).
const PARTS = ["map", "create", "open"];

frappe.ui.form.on("Stempelwerk Settings", {
	refresh(frm) {
		show_about(frm);
		// The server refuses everyone who may not edit the settings; the button is hidden from them as well.
		if (!frm.perm[0]?.write) return;
		frm.add_custom_button(__("Check Connection"), () => check_connection(frm));
		// The server refuses these two to everyone else, so they are not offered to them.
		if (!frappe.user.has_role("System Manager")) return;
		const group = __("Master data sync");
		frm.add_custom_button(__("Reconcile with Kimai"), () => saved_first(frm, () => reconcile()), group);
		frm.add_custom_button(__("Sync now"), () => saved_first(frm, () => sync_now()), group);
	},
});

// What the app says about itself, in the last tab: the server sends texts and addresses with the document when it is
// opened and after a save (block in stempelwerk/about.py), and each text is written as text.
function show_about(frm) {
	const about = frm.doc.__onload?.about;
	if (about) frm.fields_dict.about_html.wrapper.replaceChildren(about_block(about));
}

function about_block(about) {
	const block = styled(
		element("section", null, "stempelwerk-about"),
		"max-width: 720px; margin: 0 0 var(--margin-md); padding: var(--padding-lg); border: 1px solid var(--border-color); " +
			"border-radius: var(--border-radius-lg); background: var(--card-bg); color: var(--text-color);"
	);
	block.setAttribute("aria-labelledby", "stempelwerk-about-title");
	const heading = styled(
		element("h2"),
		"display: flex; align-items: center; gap: 8px; margin: 0 0 8px; font-size: var(--text-lg); font-weight: 600;"
	);
	heading.setAttribute("id", "stempelwerk-about-title");
	heading.append(about_mark(about.mark), element("span", about.title));
	const links = styled(
		element("ul"),
		"display: flex; flex-wrap: wrap; gap: 6px 18px; margin: var(--margin-md) 0 0; padding: var(--padding-md) 0 0; " +
			"border-top: 1px solid var(--border-color); list-style: none;"
	);
	links.append(...about.links.map((link) => about_link(link, about.new_tab)));
	const sentences = about.sentences.map((sentence) => styled(element("p", sentence), "margin: 0 0 8px;"));
	block.append(heading, ...sentences, links);
	return block;
}

// The mark of the app out of the sprite the desk holds; it is drawn beside the name and says nothing of its own.
function about_mark(mark) {
	const space = "http://www.w3.org/2000/svg";
	const icon = styled(document.createElementNS(space, "svg"), "flex: none;");
	for (const [name, value] of [["width", "20"], ["height", "20"], ["aria-hidden", "true"]]) icon.setAttribute(name, value);
	const use = document.createElementNS(space, "use");
	use.setAttribute("href", mark);
	icon.append(use);
	return icon;
}

// A link in a new tab, which can neither reach back to the desk nor learn its address.
function about_link({ label, address }, new_tab) {
	const link = styled(element("a"), "font-weight: 600;");
	for (const [name, value] of [["href", address], ["target", "_blank"], ["rel", "noopener noreferrer"]]) link.setAttribute(name, value);
	const sign = element("span", " ↗");
	sign.setAttribute("aria-hidden", "true");
	link.append(element("span", label), sign, element("span", ` ${new_tab}`, "sr-only"));
	const item = element("li");
	item.append(link);
	return item;
}

function styled(node, style) {
	node.setAttribute("style", style);
	return node;
}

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

function saved_first(frm, then) {
	// The sync reads the settings as they are saved: the modes, the switches and the token.
	if (frm.is_dirty() || frm.is_new()) {
		frappe.confirm(__("The master data sync uses the saved settings. Save your changes and go on?"), () =>
			frm.save().then(then)
		);
		return;
	}
	then();
}

function sync_now() {
	frappe.call({
		method: SYNC_NOW,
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
function reconcile() {
	const dialog = new frappe.ui.Dialog({
		title: __("Reconcile with Kimai"),
		size: "large",
		fields: [{ fieldtype: "HTML", fieldname: "body" }],
		primary_action_label: __("Confirm and write"),
		primary_action: () => confirm_plan(dialog),
		secondary_action_label: __("Read again"),
		secondary_action: () => load_plan(dialog),
	});
	dialog.shown_plan = null;
	dialog.plan_request = 0;
	dialog.show();
	load_plan(dialog);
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

function load_plan(dialog, notice) {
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

function confirm_plan(dialog) {
	if (!dialog.shown_plan) return;
	can_confirm(dialog, false);
	frappe.call({
		method: SYNC_CONFIRM,
		args: { plan: dialog.shown_plan },
		freeze: true,
		freeze_message: __("Writing to Kimai and to the mappings …"),
		callback: (r) => {
			if (!r.message) return;
			// Whatever the answer, the plan on the screen is used up: the plan as it is now is read again, below
			// what the confirmation did or why it did nothing.
			load_plan(dialog, outcome_of(r.message));
		},
		error: () => load_plan(dialog),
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
