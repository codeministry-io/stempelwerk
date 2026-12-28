// The page "About Stempelwerk", which the menu of the list of the connections leads to: what the app says about
// itself. The server sends texts and addresses (content in stempelwerk_about.py), and each text is written as text.
// The script runs in the global scope of the desk, so it declares no name of its own there.

frappe.pages["stempelwerk-about"].on_page_load = function (wrapper) {
	frappe.ui.make_app_page({
		parent: wrapper,
		title: __("About Stempelwerk"),
		single_column: true,
	});

	function element(tag, text, attributes = {}) {
		const node = document.createElement(tag);
		if (text) node.textContent = text;
		for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
		return node;
	}

	// The mark of the app out of the sprite the desk holds; it is drawn beside the name and says nothing of its own.
	function mark_of(mark) {
		const space = "http://www.w3.org/2000/svg";
		const icon = document.createElementNS(space, "svg");
		for (const [name, value] of [["width", "20"], ["height", "20"], ["aria-hidden", "true"]]) icon.setAttribute(name, value);
		const use = document.createElementNS(space, "use");
		use.setAttribute("href", mark);
		icon.append(use);
		return icon;
	}

	// A link in a new tab, which can neither reach back to the desk nor learn its address.
	function link_of({ label, address }, new_tab) {
		const link = element("a", null, { href: address, target: "_blank", rel: "noopener noreferrer" });
		const spoken = element("span", ` ${new_tab}`);
		spoken.className = "sr-only";
		link.append(element("span", label), element("span", " ↗", { "aria-hidden": "true" }), spoken);
		const item = element("li");
		item.append(link);
		return item;
	}

	function block_of(about) {
		const block = element("section", null, { "aria-labelledby": "stempelwerk-about-title" });
		block.className = "stempelwerk-about";
		const heading = element("h2", null, { id: "stempelwerk-about-title" });
		heading.append(mark_of(about.mark), element("span", about.title));
		const links = element("ul");
		links.append(...about.links.map((link) => link_of(link, about.new_tab)));
		block.append(heading, ...about.sentences.map((sentence) => element("p", sentence)), links);
		return block;
	}

	const main = wrapper.page.main.get(0);
	frappe.call({
		method: "stempelwerk.stempelwerk.page.stempelwerk_about.stempelwerk_about.content",
		type: "GET",
		callback: (r) => {
			if (r.message) main.replaceChildren(block_of(r.message));
		},
		error: () => {
			main.replaceChildren(element("p", __("The information about Stempelwerk could not be loaded.")));
		},
	});
};
