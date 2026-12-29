// The section "Released for Kimai" on the form of a customer, a project and an activity type: for which connections
// the record is released, as far as the user may see them, and the step to change it. release.js, attached before
// this file, holds what it shares with the lists.
//
// A form keeps every handler registered for `refresh`, so nothing of ERPNext or of another app is replaced. The file
// runs once per DocType and registers for all three, so it does that a single time.
(() => {
	const release = window.stempelwerk.release;
	// The field that says whether the record is in use: the section stands behind the one that holds it.
	const ANCHORS = { Customer: "disabled", Project: "is_active", "Activity Type": "disabled" };

	// The desk takes the outline of a link away; the doubled class outweighs it, as on the page about the app. Frappe has
	// no hook that adds a stylesheet to the form of a DocType, so the script brings the one rule itself.
	const STYLE = `.stempelwerk-release.stempelwerk-release a:focus-visible {
	outline: 2px solid var(--ink-gray-9, var(--text-color));
	outline-offset: 2px;
}`;

	if (release.on_forms) return;
	release.on_forms = true;
	frappe.dom.set_style(STYLE, "stempelwerk-release-style");
	for (const doctype of release.TYPES) frappe.ui.form.on(doctype, { refresh });

	function refresh(frm) {
		// A new record has no release, and one the user has no business with is not asked for.
		if (frm.is_new() || !release.allowed()) {
			if (frm.stempelwerk_release) frm.stempelwerk_release.hide();
			// The answer about the record before may still be on its way.
			next_request(frm);
			return;
		}
		load(frm);
	}

	// Only the answer of the latest reading is shown: a form shows one record after the other.
	function next_request(frm) {
		frm.stempelwerk_release_request = (frm.stempelwerk_release_request || 0) + 1;
		return frm.stempelwerk_release_request;
	}

	function load(frm) {
		const name = frm.doc.name;
		const request = next_request(frm);
		const section = section_of(frm);
		section.hide();
		release.read(frm.doctype, [name]).then(
			(answer) => {
				if (request !== frm.stempelwerk_release_request) return;
				const record = answer && answer.records[0];
				if (!record) return;
				const nodes =
					frm.doctype === "Project"
						? project_nodes(frm, answer, record)
						: connection_nodes(frm, answer, record);
				if (!nodes.length) return;
				section.body.get(0).children[0].replaceChildren(...nodes);
				section.show();
			},
			() => {}
		);
	}

	// The section is made once per form and moved behind that of the anchor, or left at the end of the first tab on a
	// site that took the field off the form.
	function section_of(frm) {
		if (frm.stempelwerk_release) return frm.stempelwerk_release;
		const [tab] = frm.layout.tabs || [];
		const section = new frappe.ui.form.Section(
			tab ? tab.wrapper : frm.layout.wrapper,
			{ label: __("Released for Kimai"), fieldname: "stempelwerk_release", css_class: "stempelwerk-release" },
			true
		);
		// The desk hides a section in which it finds no control (refresh_sections in
		// frappe/public/js/frappe/form/layout.js at v16.68.0), so what it holds carries the class of one.
		section.body.get(0).append(release.element("div", null, "frappe-control form-column col-sm-12 pb-4"));
		const anchor = frm.fields_dict[ANCHORS[frm.doctype]];
		if (anchor && anchor.section) anchor.section.wrapper.get(0).after(section.wrapper.get(0));
		frm.stempelwerk_release = section;
		return section;
	}

	function may_change(frm) {
		return Boolean(frm.perm[0] && frm.perm[0].write);
	}

	// A customer or an activity type: a mark for each connection.
	function connection_nodes(frm, { connections }, { released, unavailable }) {
		if (!connections.length) return [];
		const nodes = [marks(connections, released, unavailable)];
		const open = connections.filter(({ company }) => !unavailable.includes(company));
		if (open.length && may_change(frm)) nodes.push(button(__("Change"), () => change(frm, open, released)));
		return nodes;
	}

	// A project: the connection of its company and no other.
	function project_nodes(frm, { connections }, { company, released, waiting_for }) {
		const own = connections.filter((connection) => connection.company === company);
		if (!own.length) {
			return [release.element("p", __("There is no Kimai connection of this project's company that you may use."), "text-muted")];
		}
		const withdraw = released.includes(company);
		const nodes = [marks(own, released)];
		if (withdraw && waiting_for) nodes.push(waiting_notice(waiting_for));
		if (may_change(frm)) {
			nodes.push(
				button(release.action_label(withdraw), () =>
					release.open({
						withdraw,
						record_type: frm.doctype,
						records: [frm.doc.name],
						on_done: () => load(frm),
					})
				)
			);
		}
		return nodes;
	}

	function marks(connections, released, unavailable = []) {
		const box = release.element("div");
		box.setAttribute("style", "display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: var(--margin-sm);");
		box.append(
			...connections.map(({ company, sync }) => {
				const [label, theme] = unavailable.includes(company)
					? [__("{0} · restricted to other companies", [company]), "gray"]
					: mark_of(company, sync, released.includes(company));
				return frappe.ui.badge({ label, theme }).get(0);
			})
		);
		return box;
	}

	function mark_of(company, sync, is_released) {
		if (!is_released) return [__("{0} · not released", [company]), "gray"];
		if (!sync) return [__("{0} · released, sync switched off", [company]), "orange"];
		return [__("{0} · released", [company]), "green"];
	}

	// The sentence with the customer in its place as a link: the text is translated with the place left in it.
	function waiting_notice(customer) {
		const link = release.element("a", customer);
		link.setAttribute("href", frappe.utils.get_form_link("Customer", customer));
		const [before, after = ""] = __("Not synced: the customer {0} is not released for this connection.").split("{0}");
		const notice = release.element("div", null, "form-message orange");
		notice.setAttribute("style", "margin-bottom: var(--margin-sm);");
		notice.append(before, link, after);
		return notice;
	}

	function button(label, action) {
		const node = release.element("button", label, "btn btn-default btn-sm");
		node.setAttribute("type", "button");
		node.addEventListener("click", action);
		return node;
	}

	// One tick per connection. Each change is a call of its own, one after the other, and whatever came of them the
	// record is read again, so the section shows what the server holds.
	function change(frm, connections, released) {
		const { doctype } = frm;
		const { name } = frm.doc;
		const fields = connections.map(({ company, sync, hides }, index) => {
			const field = {
				fieldtype: "Check",
				fieldname: `connection_${index}`,
				label: frappe.utils.escape_html(company),
				default: released.includes(company) ? 1 : 0,
			};
			if (hides) field.description = __("Without the release the record is hidden in Kimai with the next run.");
			else if (!sync) field.description = release.sync_off_text();
			return field;
		});
		const dialog = new frappe.ui.Dialog({
			title: __("Released for Kimai"),
			fields,
			primary_action_label: __("Apply"),
			primary_action: async (values) => {
				try {
					for (const [index, { company }] of connections.entries()) {
						const withdraw = released.includes(company);
						if (Boolean(values[`connection_${index}`]) !== withdraw) {
							const result = await release.send(withdraw, doctype, [name], company);
							if (result && result.counts.not_permitted) release.show_result(withdraw, result);
						}
					}
				} catch {
					// The desk has shown why.
				}
				dialog.hide();
				load(frm);
			},
		});
		dialog.show();
	}
})();
